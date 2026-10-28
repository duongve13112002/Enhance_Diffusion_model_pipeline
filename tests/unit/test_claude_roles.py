"""Planner and visual role integration, with labelled CPU doubles only."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    render_requirement_planner_prompt,
)
from image_correction.verification_contracts import VerificationProvenance
from image_correction.visual_verifier import VisualVerifier, VisualVerifierSettings
from tests.config_factories import make_requirement_planner_service
from tests.support.partial_off import without_partial_results
from tests.unit.claude_fixtures import ROOT, FakeClient, client, image, message, profile, settings
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload
from tests.unit.test_visual_verifier import valid_output
from tests.unit.test_visual_verifier import verification_request as _verification_request


def verification_request():
    return _verification_request().model_copy(update={"allow_cloud": True})


def service(primary, fallback=None, *, fallback_enabled=False):
    return make_requirement_planner_service(
        qwen=primary,
        fallback=fallback,
        fallback_enabled=fallback_enabled,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=2,
        max_uncovered_unit_fraction=0.1,
        primary_repair_attempts=0,
        max_attempts=4,
    )


@pytest.mark.asyncio
async def test_claude_primary_uses_strict_ledger_and_sdk_identity(tmp_path: Path) -> None:
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(valid_payload())))
    planned = await service(ClaudeRequirementPlannerProvider(transport)).plan(
        invocation(allow_cloud=True)
    )
    assert planned.decision == "complete" and not planned.fallback_used
    assert planned.ledger.planner_attempts[0].provider_id == "claude"
    assert planned.ledger.planner_attempts[0].runtime_revision == CLAUDE_RUNTIME_REVISION
    assert {item.kind.value for item in planned.ledger.requirements}.issuperset(
        {"count", "negative"}
    )
    assert ledger.counts()["successful"] == 1


@pytest.mark.asyncio
async def test_claude_primary_gets_no_speculative_repair(tmp_path: Path) -> None:
    transport, ledger, factory = client(tmp_path, fake=FakeClient(message("{")))
    result = await service(ClaudeRequirementPlannerProvider(transport)).plan(
        invocation(allow_cloud=True)
    )
    assert result.decision == "needs_review" and len(factory.client.calls) == 1
    assert len(result.ledger.planner_attempts) == 1 and ledger.counts()["successful"] == 1


@pytest.mark.asyncio
async def test_claude_fallback_after_bounded_qwen_attempts(tmp_path: Path) -> None:
    raw = profile()
    raw["roles"]["planner_primary"]["enabled"] = False
    raw["roles"]["planner_fallback"]["enabled"] = True
    transport, ledger, _ = client(
        tmp_path, configured=settings(**raw), fake=FakeClient(message(valid_payload()))
    )
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await service(
        qwen, ClaudeRequirementPlannerProvider(transport), fallback_enabled=True
    ).plan(invocation(allow_cloud=True))
    assert result.decision == "complete" and result.fallback_used
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert (
        result.ledger.planner_attempts[-1].provider_id == "claude"
        and ledger.counts()["successful"] == 1
    )


@pytest.mark.asyncio
async def test_cloud_denial_and_unknown_attempt_never_spend(tmp_path: Path) -> None:
    transport, ledger, factory = client(tmp_path)
    provider = ClaudeRequirementPlannerProvider(transport)
    invoked = invocation(allow_cloud=False)
    prompt = render_requirement_planner_prompt(
        invoked,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
        max_atomic_excerpt_units=4,
    )
    with pytest.raises(PlannerProviderError):
        await provider.complete(
            invocation=invoked, prompt=prompt, attempt=PlannerAttemptKind.NORMAL
        )
    with pytest.raises(PlannerProviderError):
        await provider.complete(
            invocation=invocation(), prompt=prompt, attempt=PlannerAttemptKind.REPAIR
        )
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.parametrize("planner", ["qwen", "gemini", "claude"])
@pytest.mark.parametrize("verifier", ["qwen", "gemini", "claude"])
@pytest.mark.parametrize("same_model", [False, True])
@pytest.mark.parametrize("scope", ["trust_all", "model", "provider"])
def test_configured_independence_table(
    planner: str, verifier: str, same_model: bool, scope: str
) -> None:
    provenance = VerificationProvenance(
        independence_scope=scope,
        verifier_provider_id=verifier,
        verifier_model_id="configured-verifier",
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION if verifier == "claude" else None,
        planner_provider_id=planner,
        planner_model_id="configured-verifier" if same_model else "configured-planner",
        evidence_source="live_service",
        prompt_revision="V06",
        prompt_sha256="a" * 64,
        source_sha256="b" * 64,
        candidate_sha256="c" * 64,
    )
    relation = (
        "different_provider"
        if planner != verifier
        else "same_model"
        if same_model
        else "same_provider_different_model"
    )
    assert provenance.relation == relation
    assert provenance.model_dump()["relation"] == relation
    assert provenance.is_independent_from_planner == (
        relation != "same_model" and (scope != "provider" or relation == "different_provider")
    )
    expected = (
        scope == "trust_all"
        or (scope == "model" and relation != "same_model")
        or (scope == "provider" and relation == "different_provider")
    )
    assert provenance.is_trusted_verifier == expected


@pytest.mark.parametrize(
    "planner,verifier",
    [
        ("qwen-requirement-planner", "qwen"),
        ("gemini-flash-lite-planner", "gemini"),
        ("claude-api-planner", "claude"),
    ],
)
def test_explicit_role_aliases_share_lineage(planner: str, verifier: str) -> None:
    provenance = VerificationProvenance(
        independence_scope="model",
        verifier_provider_id=verifier,
        verifier_model_id="other-model",
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION if verifier == "claude" else None,
        planner_provider_id=planner,
        planner_model_id="planner-model",
        evidence_source="live_service",
        prompt_revision="V06",
        prompt_sha256="a" * 64,
        source_sha256="b" * 64,
        candidate_sha256="c" * 64,
    )
    assert provenance.is_independent_from_planner
    assert provenance.relation == "same_provider_different_model"


@pytest.mark.asyncio
async def test_claude_verifier_uses_existing_strict_full_payload_validator(tmp_path: Path) -> None:
    import json

    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(json.dumps(valid_output()))))
    cloud = ClaudeVisualVerifierTransport(transport, allow_cloud=True)
    verifier = VisualVerifier(
        ROOT,
        VisualVerifierSettings(
            timeout_seconds=90.0,
            independence_scope="model",
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
            protocol="full_payload_v06",
        ),
        cloud,
    )
    result = await verifier.verify_live(verification_request())
    assert result.provenance.verifier_provider_id == "claude"
    assert result.provenance.verifier_runtime_revision == CLAUDE_RUNTIME_REVISION
    assert (
        result.provenance.evidence_source == "live_service"
        and result.provenance.is_independent_from_planner
    )
    assert ledger.counts()["successful"] == 1
    assert cloud.evidence_store.for_request("verify-1") is not None
    cloud.close()
    with pytest.raises(ValueError, match="closed"):
        await cloud(verifier.build_call(verification_request()))


def test_claude_observation_audit_uses_real_validator_and_no_qwen_receipt(tmp_path: Path) -> None:
    import json

    from image_correction.claude_audit import ClaudeAuditService
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.test_observation_audit import _invocation, observations
    from tests.unit.test_observation_audit import ledger as trusted_ledger

    invoked = _invocation(tmp_path, trusted_ledger())
    real_image = image(size=(64, 64))
    Path(invoked.source_image.path).write_bytes(real_image.data)
    invoked = replace(
        invoked,
        source_image=replace(
            invoked.source_image,
            manifest=replace(invoked.source_image.manifest, sha256=real_image.sha256),
        ),
        request=invoked.request.model_copy(
            update={
                "source_sha256": real_image.sha256,
                "policy": invoked.request.policy.model_copy(update={"allow_cloud": True}),
            }
        ),
    )
    transport, budget, _ = client(
        tmp_path,
        fake=FakeClient(
            message(
                json.dumps(
                    observations(
                        "yes - clearly shown",
                        "yes - clearly shown",
                        "yes - it is absent",
                        "yes - clearly shown",
                    )
                )
            )
        ),
    )
    auditor = ClaudeAuditService(
        transport._paths, transport, VlmPromptRenderer(ROOT), "observation_first_v1"
    )
    from image_correction.claude_audit import ClaudeAuditExecutionError

    with pytest.raises(ClaudeAuditExecutionError, match="provider-neutral audit receipt"):
        auditor.audit(invoked)
    assert budget.counts()["consumed_or_held"] == 0
    auditor.close()


def test_claude_audit_requests_carry_the_revision_of_their_own_stage(tmp_path: Path) -> None:
    from image_correction.claude_audit import ClaudeAuditService
    from image_correction.observation_audit import (
        OBSERVATION_AUDIT_OBSERVE_REVISION,
        OBSERVATION_AUDIT_REVISION,
        render_observation_prompt,
    )
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.test_observation_audit import _invocation
    from tests.unit.test_observation_audit import ledger as trusted_ledger

    invoked = _invocation(tmp_path, trusted_ledger())
    prompt, schema = render_observation_prompt(
        ledger=trusted_ledger(),
        original_prompt=invoked.request.original_prompt,
        source=invoked.source_image.manifest,
    )
    transport, _, _ = client(tmp_path, fake=FakeClient(message("{}")))
    observation = ClaudeAuditService(
        transport._paths, transport, VlmPromptRenderer(ROOT), "observation_first_v1"
    )
    full = ClaudeAuditService(
        transport._paths, transport, VlmPromptRenderer(ROOT), "full_audit_plan_v06"
    )

    def label(service: ClaudeAuditService, stage: str) -> str:
        return service._request(invoked, prompt, schema, (), stage).prompt_revision

    # The verdict stage is V02 (the fragment-row sentence); the edit stage keeps V01; the full
    # plan keeps V06. A revert of any one label changes the request identity and must fail here.
    assert label(observation, "observations") == OBSERVATION_AUDIT_OBSERVE_REVISION
    assert label(observation, "edit-proposals") == OBSERVATION_AUDIT_REVISION
    assert label(full, "audit-plan") == "V06"
    assert OBSERVATION_AUDIT_OBSERVE_REVISION != OBSERVATION_AUDIT_REVISION
    for service in (observation, full):
        service.close()


def test_claude_audit_cloud_policy_refuses_before_budget(tmp_path: Path) -> None:
    from image_correction.audit_service import AuditExecutionError
    from image_correction.claude_audit import ClaudeAuditService
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.test_observation_audit import _invocation
    from tests.unit.test_observation_audit import ledger as trusted_ledger

    transport, budget, factory = client(tmp_path)
    auditor = ClaudeAuditService(
        transport._paths, transport, VlmPromptRenderer(ROOT), "observation_first_v1"
    )
    with pytest.raises(AuditExecutionError) as refused:
        auditor.audit(_invocation(tmp_path, trusted_ledger()))
    assert refused.value.code == "claude-cloud-not-allowed"
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0
    auditor.close()


def test_provenance_relation_cannot_be_spoofed() -> None:
    from pydantic import ValidationError

    raw = {
        "independence_scope": "trust_all",
        "relation": "different_provider",
        "planner_provider_id": "qwen",
        "verifier_provider_id": "qwen",
        "planner_model_id": "same",
        "verifier_model_id": "same",
        "evidence_source": "live_service",
        "prompt_revision": "V06",
        "prompt_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "candidate_sha256": "c" * 64,
    }
    with pytest.raises(ValidationError, match="relation"):
        VerificationProvenance.model_validate(raw)


@pytest.mark.parametrize("orientation", [None, *range(1, 9)])
def test_public_audit_exif_acceptance_and_precise_refusal(
    tmp_path: Path, orientation: int | None
) -> None:
    import json

    from image_correction.audit_service import AuditExecutionError
    from image_correction.claude_audit import ClaudeAuditService
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.test_observation_audit import _invocation, observations
    from tests.unit.test_observation_audit import ledger as trusted_ledger

    invoked = _invocation(tmp_path, trusted_ledger())
    supplied = image(size=(64, 64), orientation=orientation)
    Path(invoked.source_image.path).write_bytes(supplied.data)
    invoked = replace(
        invoked,
        source_image=replace(
            invoked.source_image,
            manifest=replace(
                invoked.source_image.manifest,
                sha256=supplied.sha256,
            ),
        ),
        request=invoked.request.model_copy(
            update={
                "source_sha256": supplied.sha256,
                "policy": invoked.request.policy.model_copy(update={"allow_cloud": True}),
            }
        ),
    )
    reply = json.dumps(
        observations(
            "yes - clearly shown",
            "yes - clearly shown",
            "yes - it is absent",
            "yes - clearly shown",
        )
    )
    transport, budget, factory = client(tmp_path, fake=FakeClient(message(reply)))
    auditor = ClaudeAuditService(
        transport._paths, transport, VlmPromptRenderer(ROOT), "observation_first_v1"
    )
    try:
        if orientation not in (None, 1):
            with pytest.raises(
                AuditExecutionError, match="canonicalize the source upstream"
            ) as refusal:
                auditor.audit(invoked)
            assert refusal.value.code == "claude-spatial-exif-not-canonical"
            assert not factory.calls and budget.counts()["consumed_or_held"] == 0
        else:
            with pytest.raises(AuditExecutionError, match="provider-neutral audit receipt"):
                auditor.audit(invoked)
            assert not factory.calls and budget.counts()["consumed_or_held"] == 0
    finally:
        auditor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", [None, *range(1, 9)])
async def test_public_verifier_exif_acceptance_and_precise_refusal(
    tmp_path: Path, orientation: int | None
) -> None:
    import json

    from image_correction.editor_contracts import ImageDescriptor, ImagePayload
    from image_correction.visual_verifier import VisualVerifierError

    invoked = verification_request()
    if orientation is not None:
        supplied = image(size=(5, 3), orientation=orientation)
        descriptor = ImageDescriptor.model_validate(
            invoked.source.descriptor.model_dump()
            | {
                "sha256": supplied.sha256,
                "media_type": supplied.media_type,
                "byte_count": len(supplied.data),
            }
        )
        source = ImagePayload(descriptor=descriptor, data=supplied.data)
        invoked = invoked.model_copy(update={"source": source})
    transport, budget, factory = client(
        tmp_path, fake=FakeClient(message(json.dumps(valid_output())))
    )
    cloud = ClaudeVisualVerifierTransport(transport, allow_cloud=True)
    verifier = VisualVerifier(
        ROOT,
        VisualVerifierSettings(
            timeout_seconds=90.0,
            independence_scope="trust_all",
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
            protocol="full_payload_v06",
        ),
        cloud,
    )
    try:
        if orientation not in (None, 1):
            with pytest.raises(
                VisualVerifierError, match="canonicalize the source upstream"
            ) as refusal:
                await verifier.verify_live(invoked)
            assert refusal.value.code == "claude_spatial_exif_not_canonical"
            assert not factory.calls and budget.counts()["consumed_or_held"] == 0
        else:
            report = await verifier.verify_live(invoked)
            assert report.provenance.is_trusted_verifier and budget.counts()["successful"] == 1
    finally:
        cloud.close()


def test_inline_visual_close_cancels_owned_call_and_closes_client(tmp_path: Path) -> None:
    import asyncio
    import threading

    started = threading.Event()
    errors: list[BaseException] = []

    class LabelledBlockingClient(FakeClient):
        loop = None
        task = None

        async def create(self, **kwargs):
            self.calls.append(kwargs)
            self.loop = asyncio.get_running_loop()
            self.task = asyncio.current_task()
            started.set()
            await asyncio.Future()

    fake = LabelledBlockingClient()
    transport, budget, _ = client(tmp_path, fake=fake)
    cloud = ClaudeVisualVerifierTransport(transport, allow_cloud=True)

    def run():
        try:
            cloud.complete_inline(
                system_text="JSON only",
                user_text="Return an answer",
                images=(),
                owner_run_id="inline-lifecycle",
                response_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"answer": {"type": "string"}},
                    "required": ["answer"],
                },
            )
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=run, name="claude-inline-test-owned")
    worker.start()
    graceful = False
    try:
        assert started.wait(30), "owned inline dispatch did not start"
        cloud.close()
        worker.join(30)
        graceful = not worker.is_alive()
    finally:
        cloud.close()
        if worker.is_alive() and fake.loop is not None and fake.task is not None:
            fake.loop.call_soon_threadsafe(fake.task.cancel)
        worker.join(30)
    assert graceful and not worker.is_alive(), "inline close failed to cancel its owned task"
    assert len(errors) == 1 and isinstance(errors[0], asyncio.CancelledError)
    assert fake.closed and budget.counts()["ambiguous"] == 1


@pytest.mark.parametrize("position", ["primary", "fallback"])
def test_runtime_composes_claude_selected_roles_without_reading_key_or_starting_qwen(
    tmp_path: Path, position: str
) -> None:
    import shutil

    import yaml

    from image_correction.claude_audit import ClaudeAuditService
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from tests.unit.claude_fixtures import DummySecretLoader, FakeFactory, paths
    from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

    paths(tmp_path)
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["policy"]["allow_cloud"] = True
    raw["correction"] = None
    without_partial_results(raw)
    raw["claude"] = profile()
    raw["claude"]["roles"]["audit"]["enabled"] = False
    # The planner is Claude; the verifier stays the Qwen self-check (selection qwen).
    raw["claude"]["roles"]["verification"]["enabled"] = False
    raw["claude"]["roles"]["planner_primary"]["enabled"] = position == "primary"
    raw["claude"]["roles"]["planner_fallback"]["enabled"] = position == "fallback"
    # The chain is the only order source; it names the Claude member where the switches do.
    raw["requirement_planner"]["chain"] = (
        [{"member": "claude"}]
        if position == "primary"
        else [{"member": "local_vlm", "attempts": 2}, {"member": "claude"}]
    )
    loader = DummySecretLoader()
    factory = FakeFactory(FakeClient())
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        claude_client_factory=factory,
        secret_loader=loader,
    )
    try:
        assert not isinstance(runtime.auditor, ClaudeAuditService)
        provider = runtime.planner._primary if position == "primary" else runtime.planner._fallback
        assert isinstance(provider, ClaudeRequirementPlannerProvider)
        assert provider._client._ledger is runtime.claude_call_ledger
        assert loader.calls == 0 and not factory.calls
        assert runtime.claude_call_ledger.counts()["consumed_or_held"] == 0
    finally:
        runtime.close()


def test_claude_full_audit_role_uses_existing_strict_audit_plan_schema(tmp_path: Path) -> None:
    import json

    from image_correction.claude_audit import ClaudeAuditService
    from image_correction.observation_audit import assemble_audit_plan, parse_observations
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.test_observation_audit import _invocation, observations
    from tests.unit.test_observation_audit import ledger as trusted_ledger

    ledger = trusted_ledger()
    supplied = image(size=(64, 64))
    invoked = _invocation(tmp_path, ledger)
    Path(invoked.source_image.path).write_bytes(supplied.data)
    invoked = replace(
        invoked,
        source_image=replace(
            invoked.source_image,
            manifest=replace(invoked.source_image.manifest, sha256=supplied.sha256),
        ),
        request=invoked.request.model_copy(
            update={
                "source_sha256": supplied.sha256,
                "policy": invoked.request.policy.model_copy(update={"allow_cloud": True}),
            }
        ),
    )
    observed = parse_observations(
        ledger,
        observations(
            "yes - clearly shown",
            "yes - clearly shown",
            "yes - it is absent",
            "yes - clearly shown",
        ),
    )
    payload = assemble_audit_plan(ledger=ledger, verdicts=observed, proposals=None)
    transport, budget, _ = client(tmp_path, fake=FakeClient(message(json.dumps(payload))))
    auditor = ClaudeAuditService(
        transport._paths, transport, VlmPromptRenderer(ROOT), "full_audit_plan_v06"
    )
    try:
        from image_correction.claude_audit import ClaudeAuditExecutionError

        with pytest.raises(ClaudeAuditExecutionError, match="provider-neutral audit receipt"):
            auditor.audit(invoked)
        assert budget.counts()["consumed_or_held"] == 0
    finally:
        auditor.close()
