"""Independent local role transport tests with inert, labelled client doubles (decision 1011)."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import shutil
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

import image_correction.requirement_runtime as assembly
from image_correction.audit_receipt import configured_audit_identity
from image_correction.audit_service import AuditExecutionError
from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    resolve_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.count_qualification import sam_translator_identity, vlm_route_identity
from image_correction.count_source_counter import counter_client_context, source_counter_identity
from image_correction.language_fields import LMF_REPORT_KIND, LanguageFieldsAuthorityError
from image_correction.mark_inventory import _local_client_context
from image_correction.merged_vlm_service import QwenMergedTransport
from image_correction.qwen_client import qwen_client_config_from_settings
from image_correction.visual_composition import visual_verifier_settings_from_runtime
from image_correction.visual_verifier import VisualVerifier, VisualVerifierError
from image_correction.vlm_backends import local_backend_override, role_readings
from image_correction.vlm_selection import (
    configured_planner_identity,
    is_configured_planner_model,
    role_settings,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.partial_off import without_partial_results
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.claude_fixtures import ROOT, DummySecretLoader, paths
from tests.unit.merged_vlm_service_doubles import SETTINGS, TARGET
from tests.unit.test_count_local_vlm import verified_raw
from tests.unit.test_count_qualification import bind, passing_report
from tests.unit.test_mark_inventory import _enforce_raw, _inventory
from tests.unit.test_model_memory_config import confirmer, memory_block
from tests.unit.test_observation_audit import _invocation
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context
from tests.unit.test_store_transfer_stamp import StoreReaderDouble, stamp
from tests.unit.test_store_transfer_stamp import source as store_source
from tests.unit.test_visual_verifier import RecordingTransport, valid_output, verification_request
from tests.unit.test_vlm_selection import descriptor, payload

pytestmark = pytest.mark.usefixtures("no_network")


def remote_audit_profile() -> dict[str, Any]:
    raw = payload()
    raw["correction"] = None
    without_partial_results(raw)
    remote = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    raw["vlm"]["connections"]["remote"] = remote
    raw["vlm"]["providers"]["independent-remote"] = descriptor(
        provider_id="independent-remote", endpoint_mode="external", connection="remote"
    ).model_dump()
    raw["vlm_backends"]["remote_vlm"] = {
        **copy.deepcopy(raw["vlm_backends"]["local_vlm"]),
        "connection": "remote",
    }
    raw["vlm_role_backends"]["audit"] = "remote_vlm"
    return raw


def add_distinct_remote(raw: dict[str, Any]) -> None:
    remote = yaml.safe_load(
        (ROOT / "configs/vlm-vllm-served-model.example.yaml").read_text(encoding="utf-8")
    )
    raw["vlm"]["connections"]["remote"] = remote["vision"]
    raw["vlm"]["providers"]["remote"] = {
        **remote["vlm"]["providers"]["qwen-requirement-planner"],
        "provider_id": "remote",
        "connection": "remote",
    }
    raw["vlm_backends"]["remote"] = {
        **remote["vlm_backends"]["local_vlm"],
        "connection": "remote",
    }


def resolved_at(tmp_path: Path, raw: dict[str, Any]) -> Any:
    paths(tmp_path)
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    return resolve_runtime_settings(RuntimeSettings.model_validate(bind_used_roles(raw)), tmp_path)


def build(resolved: Any, *, target: Any = None) -> assembly.RequirementAuditRuntime:
    return assembly.requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        secret_loader=DummySecretLoader(),
        merged_target=target,
    )


def test_audit_dispatch_uses_its_backend_and_keeps_the_audit_prompt_stage(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolved_at(project_tmp, remote_audit_profile())
    calls = []

    @contextmanager
    def fake_client(profile: Any, *, stage: str, backend_role: str | None = None) -> Any:
        calls.append(
            qwen_client_config_from_settings(profile, stage=stage, backend_role=backend_role)
        )
        yield object()

    monkeypatch.setattr(assembly, "qwen_client_from_settings", fake_client)
    runtime = build(resolved)
    try:
        with runtime.auditor._client_context():
            pass
        assert len(calls) == 1
        assert calls[0].stage_role == "audit"
        assert calls[0].base_url != resolved.settings.require_vision().endpoints[0].url
    finally:
        runtime.close()


def test_planner_backend_alone_selects_an_independent_transport_and_identity(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = payload()
    raw["correction"] = None
    without_partial_results(raw)
    add_distinct_remote(raw)
    raw["vlm_role_backends"]["edit_planner"] = "remote"
    resolved = resolved_at(project_tmp, raw)
    assert configured_planner_identity(resolved) == ("local", "qwen3-vl-8b-instruct")
    assert is_configured_planner_model(resolved, "qwen3-vl-8b-instruct")
    assert not is_configured_planner_model(resolved, "qwen35-2b")
    assert configured_audit_identity(resolved).model_id == "qwen35-2b"
    calls = []

    async def close() -> None:
        return None

    def fake_client(profile: Any, **kwargs: Any) -> Any:
        calls.append(qwen_client_config_from_settings(profile, **kwargs))
        return SimpleNamespace(close=close)

    monkeypatch.setattr(assembly, "async_qwen_client_from_settings", fake_client)
    runtime = assembly.requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        secret_loader=DummySecretLoader(),
    )
    try:
        provider = runtime.planner.primary_provider
        assert provider.descriptor.model_id == "qwen3-vl-8b-instruct"

        async def lease() -> None:
            deadline = asyncio.get_running_loop().time() + 30.0
            async with provider._client_context(deadline, deadline):  # type: ignore[attr-defined]
                pass

        asyncio.run(lease())
        assert calls[0].stage_role == "planner"
        assert calls[0].runtime == "vllm"
        assert calls[0].expected_model == provider.descriptor.model_id
    finally:
        runtime.close()


def test_audit_receipt_identity_and_placement_use_the_bound_audit_model() -> None:
    raw = payload()
    add_distinct_remote(raw)
    raw["vlm_role_backends"]["audit"] = "remote"
    automatic = raw["correction"]["review"]["automatic_add"]["post_edit_verification"]
    automatic["verifiers"] = [{"provider_id": "local", "model_id": "qwen35-2b"}]
    settings = RuntimeSettings.model_validate(raw)
    resolved = resolve_runtime_settings(settings, ROOT)
    identity = configured_audit_identity(resolved)
    assert identity.model_id == "qwen3-vl-8b-instruct"
    assert identity.max_response_bytes == raw["vlm"]["connections"]["remote"]["max_response_bytes"]
    assert configured_planner_identity(resolved)[1] == "qwen35-2b"
    automatic["verifiers"] = [{"provider_id": "local", "model_id": identity.model_id}]
    with pytest.raises(ValueError, match="differ from the model that placed"):
        RuntimeSettings.model_validate(raw)


def test_full_audit_refuses_its_backend_image_limit_before_leasing(project_tmp: Path) -> None:
    raw = remote_audit_profile()
    raw["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    raw["placement_planning"]["enabled"] = False
    raw["vlm_backends"]["remote_vlm"]["capabilities"]["max_images"] = 1
    resolved = resolved_at(project_tmp, raw)
    runtime = build(resolved)
    invoked = _invocation(project_tmp, None)
    reference = replace(
        invoked.source_image,
        manifest=replace(invoked.source_image.manifest, image_id="ref", label="REFERENCE:ref"),
    )
    above = replace(
        invoked,
        request=invoked.request.model_copy(update={"explicit_reference_ids": ("ref",)}),
        reference_images=(reference,),
        reference_requirement_allowlist={"ref": frozenset()},
    )
    try:
        runtime.auditor._admit(invoked)
        with pytest.raises(AuditExecutionError) as raised:
            runtime.auditor.audit(above)
        assert raised.value.code == "vlm_backend_capability_missing"
    finally:
        runtime.close()


@pytest.mark.asyncio
async def test_edit_verifier_refuses_its_capability_without_changing_its_budget() -> None:
    raw = payload()
    edit_backend = copy.deepcopy(raw["vlm_backends"]["local_vlm"])
    edit_backend["capabilities"]["max_images"] = 2
    raw["vlm_backends"]["edit_bounded"] = edit_backend
    raw["vlm_role_backends"]["edit_verifier"] = "edit_bounded"
    settings = RuntimeSettings.model_validate(raw)
    configured = visual_verifier_settings_from_runtime(settings, protocol="full_payload_v06")
    assert configured.max_images == raw["verification"]["max_images"]
    assert configured.backend_max_images == 2

    transport = RecordingTransport(valid_output())
    verifier = VisualVerifier(ROOT, configured, transport)
    request = verification_request()
    at_limit = request.model_copy(update={"references": ()})
    await verifier.verify_live(at_limit)
    assert len(transport.calls) == 1 and len(transport.calls[0].images) == 2
    with pytest.raises(VisualVerifierError) as raised:
        await verifier.verify_live(request)
    assert raised.value.code == "visual_image_count_exceeded"
    assert raised.value.reason == "vlm_backend_capability_missing"
    assert len(transport.calls) == 1


def test_role_derivation_keeps_the_source_count_qualification_and_selects_actual_paths(
    tmp_path: Path,
) -> None:
    # Pytest's basetemp is project-contained. The child directory must be deletable with
    # all resolved contexts still in scope, including on Windows where an open handle refuses.
    with TemporaryDirectory(dir=tmp_path, prefix="count-role-") as directory:
        root = Path(directory)
        settings, report = passing_report(root)
        source = bind(settings, root, report)
        raw = runtime_settings_profile_payload(source, mode="python")
        add_distinct_remote(raw)
        raw["vlm_role_backends"]["edit_planner"] = "remote"
        configured = RuntimeSettings.model_validate(raw)
        resolved = resolve_runtime_settings(configured, root)

        selected = role_settings(resolved, "planner", backend_role="edit_planner")
        assert selected.settings.require_vision().model_alias == "qwen3-vl-8b-instruct"
        assert selected.credential_paths["qwen_service"] == (
            root / ".secrets" / "qwen-service.api-key"
        )
        assert "vision_gguf" not in selected.component_paths
        original = role_settings(selected, "verification", backend_role="edit_verifier")
        assert original.settings.require_vision().model_alias == "qwen35-2b"
        assert "vision_gguf" in original.component_paths
        direct = resolve_runtime_settings(
            configured, root, role_vision=selected.settings.require_vision()
        )
        assert direct.vlm_source_config_json is not None
        assert (
            role_settings(direct, "verification", backend_role="edit_verifier")
            .settings.require_vision()
            .model_alias
            == "qwen35-2b"
        )
        invalid = replace(selected, vlm_source_config_json="")
        with pytest.raises(ValueError):
            role_settings(invalid, "verification", backend_role="edit_verifier")

        forged = selected.settings.require_vision().model_copy(
            update={"request_timeout_seconds": 1.0}
        )
        with pytest.raises(ConfigurationError, match="not a configured source connection"):
            resolve_runtime_settings(configured, root, role_vision=forged)
    assert not root.exists()


def test_distinct_connections_of_one_reader_model_still_count_as_same_model(
    project_tmp: Path,
) -> None:
    raw = remote_audit_profile()
    fields = raw["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    fields.update(mixed_span_repair_max_calls=0, mixed_span_repair_timeout_seconds=30.0)
    fields["mixed_span_repair_max_split_items"] = 64
    fields["reviewed_second_reader"].update(
        mode="judge", role="planner", max_calls_per_job=2, require_different_model=True
    )
    raw["vlm_role_backends"]["reviewed_second_reader"] = "remote_vlm"
    resolved = resolved_at(project_tmp, raw)
    with pytest.raises(ValueError, match="require_different_model"):
        build(resolved)


def test_reader_independence_uses_the_merged_author_model(project_tmp: Path) -> None:
    raw = payload()
    raw["correction"] = None
    without_partial_results(raw)
    add_distinct_remote(raw)
    raw["merged_vlm"] = copy.deepcopy(SETTINGS)
    fields = raw["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    fields.update(mixed_span_repair_max_calls=0, mixed_span_repair_timeout_seconds=30.0)
    fields["mixed_span_repair_max_split_items"] = 64
    fields["reviewed_second_reader"].update(
        mode="judge", role="planner", max_calls_per_job=2, require_different_model=True
    )
    raw["vlm_role_backends"].update(merged_vlm="remote", reviewed_second_reader="remote")
    resolved = resolved_at(project_tmp, raw)
    with pytest.raises(ValueError, match="require_different_model"):
        build(resolved, target=TARGET)


def test_authority_report_must_bind_the_actual_merged_writer_artifacts(project_tmp: Path) -> None:
    raw = remote_audit_profile()
    raw["merged_vlm"] = copy.deepcopy(SETTINGS)
    raw["vlm_role_backends"]["merged_vlm"] = "local_vlm"
    fields = raw["requirement_planner"]["language_fields"]
    fields.update(
        mode="required",
        mixed_span_repair_max_calls=0,
        mixed_span_repair_timeout_seconds=30.0,
        mixed_span_repair_max_split_items=64,
    )
    # Synthetic test-only authority: the local planner's exact managed artifact pins.
    vision = raw["vision"]
    report = {
        "kind": LMF_REPORT_KIND,
        "provider_id": "local",
        "model": vision["model_alias"],
        "report_only": False,
        "passed": True,
        "artifacts": {
            "gguf_sha256": vision["gguf_sha256"],
            "gguf_sha256_pinned": vision["gguf_sha256"],
            "mmproj_sha256": vision["mmproj_sha256"],
            "mmproj_sha256_pinned": vision["mmproj_sha256"],
        },
    }
    data = json.dumps(report).encode()
    (project_tmp / "runs").mkdir()
    (project_tmp / "runs" / "authority.json").write_bytes(data)
    fields["authority"] = [
        {
            "provider_id": "local",
            "model": vision["model_alias"],
            "report_path": "runs/authority.json",
            "report_sha256": hashlib.sha256(data).hexdigest(),
        }
    ]
    resolved = resolved_at(project_tmp, raw)
    build(resolved, target=TARGET).close()

    # The external merged writer has the same model alias but no measured artifact pins.
    raw["vlm_role_backends"]["merged_vlm"] = "remote_vlm"
    remote = resolve_runtime_settings(RuntimeSettings.model_validate(raw), project_tmp)
    with pytest.raises(LanguageFieldsAuthorityError, match="not the active runtime's"):
        build(remote, target=TARGET)


def test_merged_local_role_uses_its_own_backend_context(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = remote_audit_profile()
    raw["merged_vlm"] = copy.deepcopy(SETTINGS)
    raw["vlm_role_backends"]["merged_vlm"] = "remote_vlm"
    resolved = resolved_at(project_tmp, raw)
    calls = []

    async def close() -> None:
        return None

    def fake_client(profile: Any, *, stage: str, backend_role: str | None = None) -> Any:
        calls.append(
            qwen_client_config_from_settings(profile, stage=stage, backend_role=backend_role)
        )
        return SimpleNamespace(close=close)

    monkeypatch.setattr(assembly, "async_qwen_client_from_settings", fake_client)
    runtime = build(resolved, target=TARGET)
    try:
        assert runtime.merged_service is not None
        transport = runtime.merged_service._transport
        assert isinstance(transport, QwenMergedTransport)

        async def lease() -> None:
            deadline = asyncio.get_running_loop().time() + 30.0
            async with transport._client_context(deadline, deadline):
                pass

        asyncio.run(lease())
        assert len(calls) == 1
        assert calls[0].stage_role == "planner"
        assert calls[0].base_url != resolved.settings.require_vision().endpoints[0].url
        assert local_backend_override(resolved.settings, "merged_vlm", "planner") == "merged_vlm"
    finally:
        runtime.close()


def test_combined_store_and_consumer_use_the_same_bound_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.model_text_contract import (
        StoreTransferSetupError,
        require_store_reader_policy,
    )
    from image_correction.vast_flow_profile import merge_overlay

    raw = payload()
    add_distinct_remote(raw)
    fields = raw["requirement_planner"]["language_fields"]
    fields.update(
        mode="required",
        mixed_span_repair_max_calls=0,
        mixed_span_repair_timeout_seconds=30.0,
        mixed_span_repair_max_split_items=64,
    )
    fields["model_text_reader"]["mode"] = "judge"
    raw["knowledge"]["index"]["transfer_reader"]["mode"] = "judge"
    raw["vlm_role_backends"]["model_text_reader"] = "local_vlm"
    flow = yaml.safe_load(
        (ROOT / "configs/overlays/demo-8gb-edit-flow.yaml").read_text(encoding="utf-8")
    )
    merge_overlay(
        raw,
        {
            "correction": {"references": flow["correction"]["references"]},
            "knowledge": flow["knowledge"],
        },
    )
    raw["correction"]["references"]["negation_judgement"] = {"mode": "vlm", "timeout_seconds": 30}
    raw["vlm_role_backends"]["reference_judge"] = "local_vlm"
    historical_settings = RuntimeSettings.model_validate(raw)
    raw["vlm_role_backends"]["model_text_reader"] = "remote"
    resolved = resolved_at(tmp_path, raw)
    index_policy = assembly.configured_store_transfer_policy(resolved, index=True)
    consumer_policy = assembly.configured_store_transfer_policy(resolved, index=False)
    expected = raw["vlm_backends"]["remote"]["model_id"]
    assert index_policy is not None and index_policy.reader_model_id == expected
    assert index_policy == consumer_policy
    require_store_reader_policy(index_policy, consumer_policy, has_phrases=True)
    historical = assembly.configured_store_transfer_policy(
        resolve_runtime_settings(historical_settings, tmp_path), index=True
    )
    with pytest.raises(StoreTransferSetupError, match="store_transfer_reader_policy_stale"):
        require_store_reader_policy(historical, consumer_policy, has_phrases=True)

    leases = []

    @contextmanager
    def external_client(profile: Any, *, stage: str, backend_role: str | None = None) -> Any:
        config = qwen_client_config_from_settings(profile, stage=stage, backend_role=backend_role)
        leases.append((config.expected_model, config.base_url))
        yield object()

    def judge_factory(_provider: str, context: Any, **_: Any) -> Any:
        double = StoreReaderDouble()

        def judge(**call: Any) -> Any:
            with context():
                return replace(double(**call), model_identity=expected)

        return judge

    monkeypatch.setattr(assembly, "qwen_client_from_settings", external_client)
    monkeypatch.setattr(assembly, "reader_judge", judge_factory)
    index_reader = assembly.configured_store_transfer_reader(resolved)
    assert leases == [] and index_reader.reader.model_id == expected
    assert stamp(index_reader, [(store_source(), "material")])
    assert leases == [(expected, raw["vlm"]["connections"]["remote"]["endpoints"][0]["url"])]


def fold_profile(planner_backend: str, merged_backend: str) -> dict[str, Any]:
    raw = payload()
    add_distinct_remote(raw)
    raw["merged_vlm"] = copy.deepcopy(SETTINGS)
    raw["vlm_role_backends"]["edit_planner"] = planner_backend
    raw["vlm_role_backends"]["merged_vlm"] = merged_backend
    raw["requirement_planner"]["edit_fold_check"] = {
        "mode": "cross_check",
        "timeout_seconds": 2.0,
    }
    return raw


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("planner_backend", "merged_backend"), [("local_vlm", "remote"), ("remote", "local_vlm")]
)
async def test_merged_fold_checker_leases_the_actual_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, planner_backend: str, merged_backend: str
) -> None:
    raw = fold_profile(planner_backend, merged_backend)
    raw["vlm"]["connections"]["remote"]["request_timeout_seconds"] = 123.0
    raw["requirement_planner"]["cleanup_timeout_seconds"] = 24.0
    resolved = resolved_at(tmp_path, raw)
    seen = []

    class PoolDouble:
        maximum_stop_seconds = 0.0

        @contextmanager
        def lease(self, **_: Any) -> Any:
            yield SimpleNamespace(base_url="http://127.0.0.1:8080/v1")

        def stop(self) -> None:
            pass

    @asynccontextmanager
    async def managed_client(config: Any) -> Any:
        seen.append(config.expected_model)
        yield object()

    async def close() -> None:
        return None

    def external_client(profile: Any, *, stage: str, backend_role: str | None = None) -> Any:
        config = qwen_client_config_from_settings(profile, stage=stage, backend_role=backend_role)
        seen.append(config.expected_model)
        return SimpleNamespace(close=close)

    monkeypatch.setattr(assembly, "async_qwen_client_from_settings", external_client)
    runtime = assembly.requirement_audit_runtime_from_settings(
        resolved,
        managed_pool=PoolDouble(),  # type: ignore[arg-type]
        async_managed_client_context_builder=managed_client,
        secret_loader=DummySecretLoader(),
        merged_target=TARGET,
    )
    try:
        merged = runtime.merged_service
        assert merged is not None and merged._order_check is not None
        transport = merged._transport
        assert isinstance(transport, QwenMergedTransport)
        fold = merged._order_check.provider
        expected = raw["vlm_backends"][merged_backend]["model_id"]
        assert transport.descriptor.model_id == fold.descriptor.model_id == expected
        assert runtime.planner.primary_provider.descriptor.model_id != expected
        assert fold._client_context is transport._client_context
        connection = (
            raw["vision"] if merged_backend == "local_vlm" else raw["vlm"]["connections"]["remote"]
        )
        assert fold._request_timeout_seconds == connection["request_timeout_seconds"]
        assert (
            fold._cleanup_reserve_seconds == raw["requirement_planner"]["cleanup_timeout_seconds"]
        )
        assert (
            merged._order_check.timeout_seconds
            == raw["requirement_planner"]["edit_fold_check"]["timeout_seconds"]
        )
        assert transport._request_timeout_seconds == raw["merged_vlm"]["local_timeout_seconds"]
        deadline = asyncio.get_running_loop().time() + 30.0
        async with fold._client_context(deadline, deadline - 10):
            pass
        assert seen == [expected]
    finally:
        await runtime.aclose()


def test_merged_managed_writer_refuses_a_cleanup_budget_that_cannot_cover_stop(
    tmp_path: Path,
) -> None:
    raw = fold_profile("remote", "local_vlm")
    raw["requirement_planner"]["cleanup_timeout_seconds"] = 24.0
    resolved = resolved_at(tmp_path, raw)
    pool = SimpleNamespace(maximum_stop_seconds=24.0)

    with pytest.raises(ValueError, match="merged cleanup timeout cannot cover managed Qwen"):
        assembly.requirement_audit_runtime_from_settings(
            resolved,
            managed_pool=pool,
            secret_loader=DummySecretLoader(),
            merged_target=TARGET,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", ["planner", "merged"])
async def test_runtime_drains_both_managed_cleanup_views(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner: str
) -> None:
    raw = fold_profile("local_vlm", "local_vlm")
    # Both actual bindings choose the primary managed connection, although the old planner
    # template names an external descriptor. This creates two configured async lease views.
    raw["vlm"]["roles"]["planner"] = "remote"
    raw["requirement_planner"]["provider"] = "remote"
    resolved = resolved_at(tmp_path, raw)
    started, release = Event(), Event()

    class PoolDouble:
        maximum_stop_seconds = 0.0
        active = False
        stops = 0

        @contextmanager
        def lease(self, **_: Any) -> Any:
            self.active = True
            started.set()
            try:
                assert release.wait(10), "test-owned startup was not released"
                yield SimpleNamespace(base_url="http://127.0.0.1:8080/v1")
            finally:
                self.active = False

        def stop(self) -> None:
            assert not self.active, "supervisor stopped with an active cancelled lease"
            self.stops += 1

    pool = PoolDouble()
    runtime = assembly.requirement_audit_runtime_from_settings(
        resolved,
        managed_pool=pool,  # type: ignore[arg-type]
        secret_loader=DummySecretLoader(),
        merged_target=TARGET,
    )
    merged = runtime.merged_service
    assert merged is not None and merged._order_check is not None
    lease = (
        runtime.planner.primary_provider._client_context
        if owner == "planner"
        else merged._order_check.provider._client_context
    )
    view = lease.__self__
    drain_started = asyncio.Event()
    original_drain = view.drain_cleanup

    async def observed_drain() -> None:
        drain_started.set()
        await original_drain()

    monkeypatch.setattr(view, "drain_cleanup", observed_drain)

    async def acquire() -> None:
        deadline = asyncio.get_running_loop().time() + 30.0
        async with lease(deadline, deadline - 10.0):
            pytest.fail("cancelled startup leased a client")

    task = asyncio.create_task(acquire())
    shutdown = None
    drain_waiter = None
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        async with asyncio.timeout(5):
            while not view._cleanup_tasks:
                await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        shutdown = asyncio.create_task(runtime.aclose())
        drain_waiter = asyncio.create_task(drain_started.wait())
        done, _ = await asyncio.wait(
            (shutdown, drain_waiter), timeout=3, return_when=asyncio.FIRST_COMPLETED
        )
        assert drain_waiter in done and not shutdown.done()
        assert pool.active and pool.stops == 0
        release.set()
        await asyncio.wait_for(shutdown, timeout=5)
        assert not pool.active and pool.stops == 1
    finally:
        release.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await original_drain()
        if drain_waiter is not None:
            drain_waiter.cancel()
            await asyncio.gather(drain_waiter, return_exceptions=True)
        if shutdown is not None:
            await asyncio.gather(shutdown, return_exceptions=True)
        await runtime.aclose()


def test_count_source_and_sam_translate_on_independent_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import qwen_client
    from scripts import count_verifier_qualification

    raw = payload()
    add_distinct_remote(raw)
    raw["count_verification"]["route"] = "sam"
    raw["count_verification"]["relative_count"]["source_counter"] = "vlm"
    raw["vlm_role_backends"].update(count_source="local_vlm", sam_concept="remote")
    settings = RuntimeSettings.model_validate(raw)
    source = source_counter_identity(settings)
    assert source is not None
    translator = sam_translator_identity(settings)
    assert translator["verification"]["model_id"] == "qwen3-vl-8b-instruct"
    assert translator["vision"]["runtime"] == "vllm"
    primary = copy.deepcopy(raw)
    primary["vlm_role_backends"]["sam_concept"] = "local_vlm"
    primary_settings = RuntimeSettings.model_validate(primary)
    assert source_counter_identity(primary_settings) == source
    assert sam_translator_identity(primary_settings) != translator
    resolved = resolve_runtime_settings(settings, ROOT)
    calls = []

    @contextmanager
    def client(profile: Any, **kwargs: Any) -> Any:
        calls.append(qwen_client_config_from_settings(profile, **kwargs))
        yield object()

    monkeypatch.setattr(qwen_client, "qwen_client_from_settings", client)
    with counter_client_context(resolved, role="sam_concept")():
        pass
    assert calls[0].expected_model == translator["verification"]["model_id"]
    assert calls[0].runtime == "vllm"
    assert calls[0].stage_role == "verification"
    with count_verifier_qualification._concept_client(resolved)():
        pass
    assert calls[1] == calls[0]


def test_local_source_counter_does_not_require_a_local_candidate_verifier() -> None:
    raw = verified_raw()
    count = raw["count_verification"]
    count.update(route="sam", use="attest")
    count["relative_count"]["source_counter"] = "vlm"
    count["qualification"].update(report_path="runs/test-only.json", report_sha256="a" * 64)
    settings = RuntimeSettings.model_validate(bind_used_roles(raw))
    assert settings.verification.provider_id == "claude"
    assert role_readings(settings)["count_source"].members[0].provider == "local"
    assert "count" not in role_readings(settings)


def test_generation_only_count_qualifies_the_selected_verifier_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import visual_composition

    raw = payload()
    raw["correction"] = None
    without_partial_results(raw)
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    add_distinct_remote(raw)
    raw["verification"]["model_id"] = "qwen3-vl-8b-instruct"
    raw["vlm_role_backends"].update(generation_verifier="remote", count="remote")
    settings = RuntimeSettings.model_validate(bind_used_roles(raw))
    identity = vlm_route_identity(settings)
    assert identity["verification"]["model_id"] == "qwen3-vl-8b-instruct"
    assert identity["vision"]["runtime"] == "vllm"
    reading = role_readings(settings)["count"].members[0]
    assert reading.connection == "remote"
    assert "edit_verifier" not in role_readings(settings)
    underdeclared = copy.deepcopy(raw)
    underdeclared["vlm_backends"]["remote"]["capabilities"]["max_images"] = 1
    with pytest.raises(ValueError, match="role count needs 2 image"):
        RuntimeSettings.model_validate(underdeclared)

    calls = []

    @contextmanager
    def client(profile: Any, **kwargs: Any) -> Any:
        calls.append(qwen_client_config_from_settings(profile, **kwargs))
        yield object()

    monkeypatch.setattr(visual_composition, "qwen_client_from_settings", client)
    resolved = resolve_runtime_settings(settings, ROOT)
    _, transport = visual_composition.qwen_visual_verifier_from_settings(
        resolved, verifier_role="generation_verifier"
    )
    try:
        with transport._client_context():
            pass
        assert calls[0].expected_model == "qwen3-vl-8b-instruct"
        assert calls[0].runtime == "vllm"
    finally:
        transport.close()


def test_identity_judge_remains_bound_when_the_dino_metric_is_off() -> None:
    raw = payload()
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    pipeline["acceptance"].update(identity_metric="off", dino=None)
    pipeline["acceptance"]["identity_judge"]["timeout_seconds"] = 100
    add_distinct_remote(raw)
    raw["vlm_role_backends"]["identity_judge"] = "remote"
    settings = RuntimeSettings.model_validate(bind_used_roles(raw))
    resolved = resolve_runtime_settings(settings, ROOT)
    identity = qwen_client_config_from_settings(
        resolved, stage="audit", backend_role="identity_judge"
    )
    assert identity.expected_model == "qwen3-vl-8b-instruct"
    assert role_readings(settings)["identity_judge"].min_images == 2
    below = copy.deepcopy(raw)
    below["vlm_backends"]["remote"]["capabilities"]["max_images"] = 1
    with pytest.raises(ValueError, match="role identity_judge needs 2 image"):
        RuntimeSettings.model_validate(below)
    del raw["vlm_role_backends"]["identity_judge"]
    with pytest.raises(ValueError, match="vlm_role_backend_missing: role identity_judge"):
        RuntimeSettings.model_validate(raw)


def test_mark_inventory_leases_its_own_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction import qwen_client

    raw = _enforce_raw()
    add_distinct_remote(raw)
    raw["vlm_role_backends"]["mark_inventory"] = "remote"
    del _inventory(raw)["model_id"]
    settings = RuntimeSettings.model_validate(raw)
    resolved = resolve_runtime_settings(settings, ROOT)
    calls = []

    @contextmanager
    def client(profile: Any, **kwargs: Any) -> Any:
        calls.append(qwen_client_config_from_settings(profile, **kwargs))
        yield object()

    monkeypatch.setattr(qwen_client, "qwen_client_from_settings", client)
    with _local_client_context(resolved, 30.0)():
        pass
    assert calls[0].expected_model == "qwen3-vl-8b-instruct"
    assert calls[0].runtime == "vllm"
    insufficient = copy.deepcopy(raw)
    insufficient["vlm_backends"]["remote"]["capabilities"]["max_images"] = 1
    with pytest.raises(ValueError, match="role mark_inventory needs 2 image"):
        RuntimeSettings.model_validate(insufficient)
    refused = copy.deepcopy(raw)
    _inventory(refused)["model_id"] = "qwen35-2b"
    with pytest.raises(ValueError, match="model_id"):
        RuntimeSettings.model_validate(refused)


def test_model_memory_members_use_ordered_backends_on_the_same_prompt_stage() -> None:
    raw = yaml.safe_load(
        (ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text(encoding="utf-8")
    )
    add_distinct_remote(raw)
    raw["generation_pipeline"]["model_memory_pass"] = memory_block(
        confirmers=[
            confirmer("local", "qwen35-2b", "audit"),
            confirmer("local", "qwen3-vl-8b-instruct", "audit"),
        ],
    )
    raw["vlm_role_backends"]["model_memory"] = ["local_vlm", "remote"]
    settings = RuntimeSettings.model_validate(bind_used_roles(raw))
    resolved = resolve_runtime_settings(settings, ROOT)
    clients = [
        qwen_client_config_from_settings(
            resolved, stage="audit", backend_role="model_memory", member_index=index
        )
        for index in range(2)
    ]
    assert [client.expected_model for client in clients] == ["qwen35-2b", "qwen3-vl-8b-instruct"]
    assert clients[0].base_url != clients[1].base_url
    assert clients[0].stage_role == clients[1].stage_role == "audit"
    raw["vlm_role_backends"]["model_memory"] = ["remote", "local_vlm"]
    with pytest.raises(ValueError, match="model_id"):
        RuntimeSettings.model_validate(raw)
