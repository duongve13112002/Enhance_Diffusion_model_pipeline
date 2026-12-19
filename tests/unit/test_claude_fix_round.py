"""Fix-round CPU regressions: explicit identities, authorization and owned results."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from image_correction.audit_service import AuditExecutionError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.result_gate import apply_result_gate
from image_correction.verification_contracts import VerificationProvenance
from image_correction.visual_composition import visual_pipeline_verifier_from_settings
from image_correction.visual_verifier import (
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.support.vlm_backend_profiles import bind_role_to_cloud, bind_used_roles
from tests.unit.audit_provider_rig import claude_audit, cloud_invocation
from tests.unit.claude_fixtures import ROOT, DummySecretLoader, client, request
from tests.unit.test_observation_audit import _invocation, observations
from tests.unit.test_observation_audit import ledger as trusted_ledger
from tests.unit.test_result_gate import gate, visual_report
from tests.unit.test_visual_verifier import verification_request as visual_request


def provenance(planner: str, verifier: str, same: bool, scope: str) -> VerificationProvenance:
    return VerificationProvenance.model_validate(
        {
            "planner_provider_id": planner,
            "verifier_provider_id": verifier,
            "planner_model_id": "model",
            "verifier_model_id": "model" if same else "other-model",
            "independence_scope": scope,
            "verifier_runtime_revision": "anthropic-1.12.1" if verifier == "claude" else None,
            "evidence_source": "live_service",
            "prompt_revision": "V06",
            "prompt_sha256": "a" * 64,
            "source_sha256": "b" * 64,
            "candidate_sha256": "c" * 64,
        }
    )


@pytest.mark.parametrize("scope", ["trust_all", "model", "provider"])
@pytest.mark.parametrize(
    "planner,verifier",
    [
        ("qwen-requirement-planner", "qwen"),
        ("gemini-flash-lite-planner", "gemini"),
        ("claude", "claude"),
        ("qwen-requirement-planner", "claude"),
    ],
)
@pytest.mark.parametrize("same", [False, True])
def test_real_producer_identity_policy_table(
    planner: str, verifier: str, same: bool, scope: str
) -> None:
    p = provenance(planner, verifier, same, scope)
    cross = planner == "qwen-requirement-planner" and verifier == "claude"
    relation = (
        "different_provider" if cross else "same_model" if same else "same_provider_different_model"
    )
    trust = (
        scope == "trust_all"
        or (scope == "model" and relation != "same_model")
        or (scope == "provider" and cross)
    )
    assert p.relation == relation and p.model_dump()["relation"] == relation
    assert p.is_trusted_verifier == trust
    assert p.is_independent_from_planner == (trust and relation != "same_model")


@pytest.mark.parametrize(
    "unknown", ["configured_vision", "openai_compatible", "unknown", "qwen2", "qwen\u200b"]
)
@pytest.mark.parametrize("side", ["planner", "verifier"])
def test_unknown_and_transport_provider_ids_refuse(unknown: str, side: str) -> None:
    with pytest.raises(ValueError, match="provider"):
        provenance(
            unknown if side == "planner" else "qwen",
            unknown if side == "verifier" else "qwen",
            True,
            "trust_all",
        )


def test_provider_scope_final_decision_has_consistent_facts() -> None:
    report = visual_report(same_model=True)
    raw = report.provenance.model_dump() | {
        "independence_scope": "provider",
        "verifier_model_id": "other",
        "relation": "same_provider_different_model",
    }
    p = VerificationProvenance.model_validate(raw)
    decision = apply_result_gate(gate(report.model_copy(update={"provenance": p})))
    assert not decision.independent_visual_evidence and not decision.trusted_visual_evidence


@pytest.mark.asyncio
async def test_cancellation_during_reservation_releases_committed_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport, budget, factory = client(tmp_path)
    entered, release = Event(), Event()
    reserve = budget.reserve

    def held(*args):
        entered.set()
        assert release.wait(10)
        return reserve(*args)

    monkeypatch.setattr(budget, "reserve", held)
    task = asyncio.create_task(transport.complete(request(), dict))
    try:
        assert await asyncio.to_thread(entered.wait, 10)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert budget.counts()["consumed_or_held"] == 0
    assert budget.counts()["in_flight"] == 0
    assert factory.client.closed and not factory.client.calls


@pytest.mark.asyncio
async def test_dispatch_environment_change_after_prepare_with_injected_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport, budget, factory = client(tmp_path)

    class InjectingLoader(DummySecretLoader):
        def load(self, configured_path):
            result = super().load(configured_path)
            monkeypatch.setenv("ANTHROPIC_BASE_URL", "")
            return result

    transport._secret_loader = InjectingLoader()
    with pytest.raises(ClaudeSetupError, match="environment"):
        await transport.complete(request(), dict)
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0


@pytest.mark.parametrize("field", ["gemini_call_ledger_path", "diagnostic"])
def test_claude_ledger_separation_is_required(field: str) -> None:
    import yaml

    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["claude"]["ledger"]["path"] = "./runs/shared-ledger.sqlite3"
    if field == "diagnostic":
        raw["vlm_diagnostic"]["call_ledger_path"] = "./runs/shared-ledger.sqlite3"
    else:
        raw["requirement_planner"]["gemini_call_ledger_path"] = "./runs/shared-ledger.sqlite3"
    with pytest.raises(ValidationError, match="own durable call ledger"):
        RuntimeSettings.model_validate(raw)


def test_claude_example_loads() -> None:
    configured = load_runtime_settings("configs/claude-vlm.example.yaml", ROOT)
    assert configured.settings.verification.independence_scope == "trust_all"
    assert configured.settings.claude is not None and not configured.settings.claude.enabled


def test_claude_audit_configuration_loads_and_the_job_policy_refuses_before_spend(
    tmp_path: Path,
) -> None:
    import yaml

    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["policy"]["allow_cloud"] = True
    raw["claude"]["enabled"] = True
    raw["claude"]["roles"]["audit"]["enabled"] = True
    raw["requirement_planner"]["audit_provider_id"] = "claude"
    bind_role_to_cloud(raw, "audit", "claude")
    raw["correction"]["review"]["automatic_add"]["post_edit_verification"]["verifiers"] = [
        {"provider_id": "local", "model_id": raw["verification"]["model_id"]}
    ]
    loaded = RuntimeSettings.model_validate(bind_used_roles(raw))
    assert loaded.requirement_planner is not None
    assert loaded.requirement_planner.audit_provider_id == "claude"

    invoked = cloud_invocation(tmp_path, allow_cloud=False)
    audit = claude_audit(tmp_path, ['{"answer":"ok"}'])
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit-cloud-not-allowed"
    assert not audit.sdk_calls() and audit.ledger_rows() == []


def test_audit_persist_is_identical_only_idempotent(tmp_path: Path) -> None:
    invoked = cloud_invocation(tmp_path)
    reply = json.dumps(
        observations(
            "yes - clearly shown",
            "yes - clearly shown",
            "yes - it is absent",
            "yes - clearly shown",
        )
    )
    first = claude_audit(tmp_path, [reply]).service.audit(invoked)
    stored = tmp_path / first.raw_response_artifacts[0].relative_path
    assert stored.read_bytes() == reply.encode()

    # A fresh service (a retried run) writing the same bytes to the same name is idempotent ...
    again = claude_audit(tmp_path, [reply]).service.audit(invoked)
    assert again.raw_response_artifacts[0].sha256 == first.raw_response_artifacts[0].sha256
    # ... but different bytes planted at that name are a conflict and are never overwritten.
    stored.write_bytes(b"different")
    with pytest.raises(AuditExecutionError) as refused:
        claude_audit(tmp_path, [reply]).service.audit(invoked)
    assert refused.value.code == "raw-response-path-conflict"
    assert stored.read_bytes() == b"different"


def test_claude_composition_denies_job_cloud_before_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.claude_runtime as module

    calls = []
    monkeypatch.setattr(
        module, "claude_stage_client_from_settings", lambda *args: calls.append(args)
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            named_edit_verification=None, verification=SimpleNamespace(provider_id="claude")
        )
    )
    with pytest.raises(ValueError, match="cloud"):
        visual_pipeline_verifier_from_settings(
            resolved,
            context=object(),
            reviewed_plan=object(),
            authority=object(),
            allow_cloud=False,
        )
    assert not calls


@pytest.mark.asyncio
async def test_claude_public_verifier_denies_job_cloud_before_spend(tmp_path: Path) -> None:
    from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport

    transport, budget, factory = client(tmp_path)
    verifier = VisualVerifier(
        ROOT,
        VisualVerifierSettings(
            timeout_seconds=90.0,
            independence_scope="trust_all",
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision="anthropic-1.12.1",
            protocol="full_payload_v06",
            max_response_bytes=1048576,
            max_prompt_bytes=294912,
            max_images=66,
        ),
        ClaudeVisualVerifierTransport(transport),
    )
    with pytest.raises(VisualVerifierError, match="cloud"):
        await verifier.verify_live(visual_request())
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0


def test_claude_inline_denies_unbound_request_policy_before_images(tmp_path: Path) -> None:
    from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport

    transport, budget, factory = client(tmp_path)
    cloud = ClaudeVisualVerifierTransport(transport)
    with pytest.raises(ValueError, match="cloud"):
        cloud.complete_inline(
            system_text="x", user_text="x", images=(), owner_run_id="no-cloud", response_schema={}
        )
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
async def test_http_timeout_keeps_typed_timeout_without_raw_exception() -> None:
    import httpx2

    from image_correction.claude_client import safe_claude_http_transport

    async def fail(request):
        raise httpx2.ReadTimeout("test-only-sensitive-error", request=request)

    boundary = safe_claude_http_transport("dummy", 4096, httpx2.MockTransport(fail))
    try:
        with pytest.raises(httpx2.TimeoutException) as refused:
            await boundary.handle_async_request(httpx2.Request("POST", "https://test.invalid"))
        assert "test-only-sensitive-error" not in str(refused.value)
    finally:
        await boundary.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["ledger", "setup", "credential"])
async def test_planner_setup_ledger_refusal_is_typed_and_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    from image_correction.claude_call_ledger import ClaudeLedgerError
    from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
    from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
    from image_correction.requirement_planner import (
        PlannerProviderError,
        render_requirement_planner_prompt,
    )
    from tests.unit.test_requirement_planner import invocation

    transport, budget, factory = client(tmp_path)

    def refuse(*args):
        raise ClaudeLedgerError()

    if failure == "ledger":
        monkeypatch.setattr(budget, "reserve", refuse)
    elif failure == "setup":
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "")
    else:
        from image_correction.secrets import SecretLoadError

        transport._secret_loader = DummySecretLoader(SecretLoadError())
    provider = ClaudeRequirementPlannerProvider(transport)
    invoked = invocation(allow_cloud=True)
    prompt = render_requirement_planner_prompt(
        invoked,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
    )
    with pytest.raises(PlannerProviderError) as refused:
        await provider.complete(
            invocation=invoked, prompt=prompt, attempt=PlannerAttemptKind.NORMAL
        )
    assert refused.value.outcome == PlannerAttemptOutcome.PROVIDER_FAILURE
    if failure == "ledger":
        assert factory.client.closed and not factory.client.calls
    else:
        assert not factory.calls


def test_local_images_route_denies_cloud_verifier_before_factory(tmp_path: Path) -> None:
    from image_correction.openai_images_correction_route import (
        OpenAIImagesCorrectionRouteError,
        OpenAIImagesCorrectionRouteExecutor,
    )

    _transport, budget, factory = client(tmp_path)
    invoked = _invocation(tmp_path, trusted_ledger())
    source = b"test-source"
    capabilities = object()
    authorization = SimpleNamespace(
        job_id="job",
        support_request=SimpleNamespace(policy=invoked.request.policy, capabilities=capabilities),
    )
    route = object.__new__(OpenAIImagesCorrectionRouteExecutor)
    route._cloud_editor = False
    route._capabilities = capabilities
    route._resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=None, verification=SimpleNamespace(provider_id="claude")
        )
    )
    route._runtime_loader = lambda: SimpleNamespace(
        load_request_assets=lambda *args, **kwargs: SimpleNamespace(
            request=invoked.request,
            source_bytes=source,
            references=(),
            user_mask=None,
            user_references=(),
        )
    )
    route._registry = SimpleNamespace(validate_destination_now=lambda *args, **kwargs: None)
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="cloud verification"):
        route._revalidate(authorization, source_sha256=hashlib.sha256(source).hexdigest())
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0


def test_example_declares_existing_common_sections_explicitly() -> None:
    import yaml

    import image_correction

    source_root = Path(image_correction.__file__).resolve().parents[2]
    raw = yaml.safe_load(
        (source_root / "configs/claude-vlm.example.yaml").read_text(encoding="utf-8")
    )
    assert {"paths", "model_setup", "loopback_test_security"} <= raw.keys()


@pytest.mark.parametrize("section", ["paths", "model_setup", "loopback_test_security"])
def test_existing_common_section_override_and_refusal(section: str) -> None:
    from image_correction.config import (
        LoopbackTestSecuritySettings,
        ModelSetupSettings,
        PathSettings,
    )

    if section == "paths":
        assert (
            PathSettings.model_validate(
                {"cache_root": "./.cache", "temp_root": "./.tmp/x", "output_root": "./runs"}
            ).temp_root
            == "./.tmp/x"
        )
        with pytest.raises(ValidationError):
            PathSettings.model_validate({"project_root": "."})
    elif section == "model_setup":
        value = ModelSetupSettings.model_validate(
            {
                "bootstrap_stale_lock_seconds": 17.0,
                "bootstrap_lock_timeout_seconds": 23.0,
                "hf_token_file": None,
                "download_missing": False,
                "allow_network": False,
                "bootstrap_lock_poll_seconds": 0.5,
                "bootstrap_max_extracted_bytes": 1024,
                "release_download_timeout_seconds": 30.0,
            }
        )
        assert (
            value.bootstrap_stale_lock_seconds == 17.0
            and value.bootstrap_lock_timeout_seconds == 23.0
        )
        with pytest.raises(ValidationError, match="bootstrap_stale_lock_seconds"):
            ModelSetupSettings.model_validate(
                {**value.model_dump(), "bootstrap_stale_lock_seconds": 0.0}
            )
    else:
        value = LoopbackTestSecuritySettings.model_validate(
            {
                "mode": "temporary_credentials_v1",
                "credential_project_root": ".tmp/test-owned-override",
            }
        )
        assert value.credential_project_root == ".tmp/test-owned-override"
        with pytest.raises(ValidationError):
            LoopbackTestSecuritySettings.model_validate(
                {"mode": "temporary_credentials_v1", "credential_project_root": "outside"}
            )
