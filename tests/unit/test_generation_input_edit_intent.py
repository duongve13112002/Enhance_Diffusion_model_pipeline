"""Decision 1038 E1c intent, visual consent and pass-gate regressions.

All images and providers in these tests are synthetic. The orchestration, planner
renderers, request API, evidence bindings and correction request builder are real.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import generation_pipeline as pipeline_module
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.generation_http_client import _encode_submission
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_jobs_api import GenerationJobRequest
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    RequestImage,
    StageFailureError,
    submission_from_document,
)
from image_correction.generation_planning import generation_prompt_envelope, plan_generation_prompt
from image_correction.generation_request_images import EditSourceEnvelope
from image_correction.generation_resume import ResumeRefusedError, parse_request
from image_correction.merged_vlm_generation import MergedGenerationStep
from image_correction.prompts import PromptRole
from image_correction.qwen_client import AsyncQwenClient, OwnedRawResponse
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.requirement_ledger import LedgerStatus, PlannerAttemptKind
from image_correction.requirement_planner import (
    PlannerImage,
    PlannerProviderKind,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
    render_requirement_planner_prompt_for_envelopes,
)
from image_correction.user_supplied_references import (
    USER_REFERENCE_CLOUD_DIGESTS_KEY,
    UserSuppliedReference,
)
from tests.unit.claude_fixtures import FakeClient, client, message
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service, resolved_submission
from tests.unit.merged_vlm_escalation_doubles import RouteDouble, answering
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    TARGET,
    TransportDouble,
    fast_planning,
    service_for,
)
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    USER,
    edit_settings,
    finish,
    image,
    png,
    request_settings,
    self_hosted,
    sha,
)
from tests.unit.test_generation_correction_adapter import (
    FakeDispatcher,
    FakeStore,
    adapter,
    handoff,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_jobs_api import ACTOR, CONTRACT, build_app, client_for
from tests.unit.test_generation_pipeline_attempt2 import NOW
from tests.unit.test_generation_pipeline_runtime import GENERATOR, context, stages
from tests.unit.test_generation_planner import EchoProvider, entity_reply
from tests.unit.test_generation_planner import make_service as planner_service
from tests.unit.test_generation_request_images import declare, metadata, send
from tests.unit.test_requirement_planner import ScriptedProvider, descriptor

EDIT_TEXT = "Replace the lamp with a lantern."


def planning_source() -> PlannerImage:
    return PlannerImage(
        image_id="source-1",
        sha256=sha(INPUT),
        media_type="image/png",
        width=48,
        height=24,
        data=INPUT,
    )


@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
@pytest.mark.parametrize("edit_instruction", [False, True])
@pytest.mark.parametrize("wire", ["v15", "v16"])
def test_segment_coverage_guidance_changes_only_standalone_v15_edit_prompt(
    wire: Any, edit_instruction: bool, attempt: PlannerAttemptKind
) -> None:
    raw = "Paint the chair cobalt. Keep the vase unchanged. Leave the rest as is."
    original = generation_prompt_envelope("prompt-coverage", PromptRole.ORIGINAL, raw)
    source = planning_source() if edit_instruction else None
    work = RequirementPlanningInvocation(
        request_id="prompt-coverage",
        original_prompt=original,
        enhanced_prompt=None,
        source_image=source,
        edit_instruction=edit_instruction,
        allow_cloud=False,
    )
    common = {
        "attempt": attempt,
        "previous_content": "{}" if attempt is PlannerAttemptKind.REPAIR else None,
        "wire_revision": wire,
    }
    standalone = render_requirement_planner_prompt(
        work, include_source_image=edit_instruction, **common
    )
    shared = render_requirement_planner_prompt_for_envelopes(
        original, None, source_image=source, edit_instruction=edit_instruction, **common
    )
    if wire != "v15" or not edit_instruction:
        assert standalone == shared
        return
    assert standalone.prompt_revision == "REQUIREMENT_LEDGER_V62"
    assert shared.prompt_revision == "REQUIREMENT_LEDGER_V54"
    assert standalone.response_schema == shared.response_schema
    assert standalone.user_text == shared.user_text
    assert (
        "Represent every SEGMENT with requirement or non_visual evidence." in standalone.system_text
    )
    assert (
        "Keep named preservation, exclusions and every visual obligation" in standalone.system_text
    )
    assert "without a named visual participant belongs in non_visual" in standalone.system_text
    assert "Represent every SEGMENT" not in shared.system_text
    revision = standalone.prompt_revision
    message = f"{revision}\n{standalone.system_text}\n{standalone.user_text}"
    assert standalone.sha256 == hashlib.sha256(message.encode()).hexdigest()


@pytest.mark.asyncio
@pytest.mark.parametrize("include_source", [False, True])
async def test_local_edit_planning_has_edit_schema_and_configured_source(
    include_source: bool,
) -> None:
    calls: list[dict[str, Any]] = []
    events: list[str] = []

    class LocalClientDouble:
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            calls.append(kwargs)
            content = entity_reply(((0, EDIT_TEXT),))
            return OwnedRawResponse(
                owner_run_id=kwargs["owner_run_id"],
                stage=kwargs["stage"],
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
                utf8_bytes=len(content.encode()),
                response_id="double-response",
                model=descriptor(PlannerProviderKind.LOCAL).model_id,
                finish_reason="stop",
            )

    @asynccontextmanager
    async def lease(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        events.append("enter")
        try:
            yield cast(AsyncQwenClient, LocalClientDouble())
        finally:
            events.append("exit")

    provider = QwenRequirementPlannerProvider(
        descriptor=descriptor(PlannerProviderKind.LOCAL),
        client_context=lease,
        request_timeout_seconds=30.0,
    )
    actual = planner_service(provider, include_source_image=include_source)
    runtime, _, _ = stages(planner=actual)
    original = context(EDIT_TEXT)
    resolved = replace(original.submission, input_image=image(INPUT))
    outcome = await runtime.plan(
        replace(original, submission=resolved, planning_source=planning_source())
    )
    assert outcome.ledger.status is LedgerStatus.COMPLETE
    assert outcome.ledger.edit_job == "edit-v1"
    assert outcome.ledger.original_prompt_sha256 == hashlib.sha256(EDIT_TEXT.encode()).hexdigest()
    assert events == ["enter", "exit"]
    (call,) = calls
    assert "object_replace" in json.dumps(call["response_schema"])
    payload = json.loads(call["user_text"])
    if include_source:
        assert payload["source_image"]["sha256"] == sha(INPUT)
        (attached,) = call["images"]
        assert attached.label == "SOURCE" and attached.data == INPUT
    else:
        assert "source_image" not in payload and call["images"] == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("has_source", [False, True])
async def test_runtime_refuses_a_source_role_mismatch_before_model(has_source: bool) -> None:
    provider = EchoProvider(((0, EDIT_TEXT),))
    built, _, _ = stages(planner=planner_service(provider))
    base = context(EDIT_TEXT)
    with pytest.raises(StageFailureError, match="planner_source_binding_mismatch"):
        await built.plan(
            replace(
                base,
                planning_source=planning_source() if has_source else None,
                submission=replace(
                    base.submission, input_image=None if has_source else image(INPUT)
                ),
            )
        )
    assert provider.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw", "operation"),
    [
        ("Rendre le rideau vert", "attribute"),
        ("Một chiếc bình mới trên kệ", "object_add"),
        ("把窗框改成深棕色", "attribute"),
        ("Añade un florero", "object_add"),
    ],
)
async def test_edit_ledger_keeps_model_chosen_existing_or_new_operation(
    raw: str, operation: str
) -> None:
    payload = json.loads(entity_reply(((0, raw),)))
    payload["requirements"][0]["change_kind"] = operation
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(payload, ensure_ascii=False)]
    )
    ledger = await plan_generation_prompt(
        planner_service(provider, include_source_image=True),
        request_id="direct-edit-1",
        original_prompt=raw,
        allow_cloud=False,
        source_image=planning_source(),
    )
    assert ledger.status is LedgerStatus.COMPLETE and ledger.edit_job == "edit-v1"
    (requirement,) = ledger.requirements
    assert requirement.change_kind is not None and requirement.change_kind.value == operation
    assert ledger.original_prompt_sha256 == hashlib.sha256(raw.encode()).hexdigest()


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [False, True])
async def test_named_haiku_planner_source_follows_request_cloud_grant(
    project_tmp: Path, allow_cloud: bool
) -> None:
    fake = FakeClient(message(entity_reply(((0, EDIT_TEXT),))))
    route, _, factory = client(project_tmp, fake=fake)
    service = planner_service(ClaudeRequirementPlannerProvider(route), include_source_image=True)
    ledger = await plan_generation_prompt(
        service,
        request_id="direct-edit-1",
        original_prompt=EDIT_TEXT,
        allow_cloud=allow_cloud,
        source_image=planning_source(),
    )
    if not allow_cloud:
        assert factory.client.calls == [] and ledger.status is LedgerStatus.NEEDS_REVIEW
        return
    assert ledger.status is LedgerStatus.COMPLETE and ledger.edit_job == "edit-v1"
    (call,) = factory.client.calls
    blocks = call["messages"][0]["content"]
    assert [block["type"] for block in blocks].count("image") == 1
    assert blocks[0] == {"type": "text", "text": "IMAGE_LABEL: SOURCE"}
    transfer = base64.b64decode(blocks[1]["source"]["data"], validate=True)
    with Image.open(io.BytesIO(INPUT)) as source, Image.open(io.BytesIO(transfer)) as attached:
        assert source.size == attached.size
        assert source.convert("RGB").tobytes() == attached.convert("RGB").tobytes()
    assert json.loads(blocks[-1]["text"])["source_image"]["sha256"] == sha(INPUT)


@pytest.mark.asyncio
@pytest.mark.parametrize("registered_mode", ["generate", "edit"])
async def test_merged_input_edit_requires_the_edit_manifest_mode(registered_mode: str) -> None:
    class ModeRouteDouble(RouteDouble):
        def admits(self, *, mode: str, original_sha256: str) -> bool:
            self.admission_asks.append((mode, original_sha256))
            return mode == registered_mode

    route = ModeRouteDouble(default=answering({}), repair_attempts=0)
    local = TransportDouble()
    merged = MergedGenerationStep(
        service=service_for(local, planning=fast_planning(), escalation=route, **FAST),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    original = generation_prompt_envelope("job-1", PromptRole.ORIGINAL, EDIT_TEXT)
    result = await merged.plan(
        job_id="job-1",
        original=original,
        target=TARGET,
        allow_cloud=True,
        escalation_job_id="job-1",
        source_image=planning_source(),
    )
    assert route.admission_asks == [("edit", original.sha256)]
    assert local.attempts == []
    if registered_mode == "generate":
        assert route.calls == [] and not result.outcome.ledger_trusted
        assert result.outcome.failure == "claude_job_not_registered"
    else:
        (call,) = route.calls
        assert call.image == planning_source()
        assert call.request["mode"] == "edit"
        assert "object_replace" in json.dumps(call.response_schema)
        assert result.outcome.ledger_trusted and result.outcome.ledger.edit_job == "edit-v1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    ["source_geometry", "required_reference_capacity", "reference_media", "reference_derivative"],
)
async def test_impossible_edit_material_refuses_before_any_planner(
    project_tmp: Path, failure: str
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    script = self_hosted(settings)
    source_geometry = SourceGeometryBounds(
        min_side=4,
        max_side=16 if failure == "source_geometry" else 64,
        max_pixels=64**2,
        size_multiple=4,
    )
    derivative = failure == "reference_derivative"
    envelope = EditSourceEnvelope(
        route_id="route-1",
        edit_source_orientation="preserve_bytes",
        geometry=source_geometry,
        max_aspect_error=0.02,
        reference_family="flux2" if derivative else None,
        reference_settings=(
            settings.reference_send.model_copy(
                update={
                    "reference_long_side": 8,
                    "max_pixels": 64,
                    "size_multiple": 4,
                    "size_policy": "per_reference",
                }
            )
            if derivative
            else None
        ),
        max_reference_images=2 if derivative else 0,
        max_total_reference_pixels=64 if derivative else 0,
    )
    reference = (
        RequestImage(sha(USER), "image/jpeg") if failure == "reference_media" else image(USER)
    )
    service, _, _ = make_service(
        project_tmp,
        script,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=envelope,
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PROMPT_TAGS,
                input_image=image(INPUT),
                user_references=(reference,),
                allow_cloud=derivative,
            ),
            (INPUT, USER),
        )
        expected = {
            "source_geometry": "edit_source_not_fittable",
            "required_reference_capacity": "edit_reference_envelope_exceeded",
            "reference_media": "user_reference_media_type_mismatch",
            "reference_derivative": "edit_reference_derivative_rights_unproven",
        }[failure]
        assert job.state is GenerationJobState.FAILED
        assert job.record["failure"] == expected
        assert script.calls.get("plan") is None and not corrector.calls
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_cancel_during_source_preflight_does_not_enter_planner(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = edit_settings()
    script = self_hosted(settings)
    service, _, store = make_service(
        project_tmp, script, settings=settings, corrector=StubCorrector()
    )
    entered, release = threading.Event(), threading.Event()
    committed = asyncio.Event()
    loop = asyncio.get_running_loop()
    real_prepare = pipeline_module.prepare_edit_source
    real_cancel = store.request_cancel

    def prepare(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        if not release.wait(timeout=10):
            raise RuntimeError("test preparation wait expired")
        return real_prepare(*args, **kwargs)

    def request_cancel(*args: Any, **kwargs: Any) -> Any:
        result = real_cancel(*args, **kwargs)
        loop.call_soon_threadsafe(committed.set)
        return result

    monkeypatch.setattr(pipeline_module, "prepare_edit_source", prepare)
    monkeypatch.setattr(store, "request_cancel", request_cancel)
    cancellation = None
    try:
        async with asyncio.timeout(15):
            job, _ = await service.submit(
                actor_id="cancel-edit-actor",
                idempotency_key="cancel-preflight",
                submission=GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)),
                images=(INPUT,),
            )
            assert await asyncio.to_thread(entered.wait, 5)
            cancellation = asyncio.create_task(service.cancel(job.actor_id, job.job_id))
            await committed.wait()
            release.set()
            final = await cancellation
        assert final.state is GenerationJobState.CANCELLED
        assert script.calls.get("plan") is None
    finally:
        release.set()
        if cancellation is not None:
            await asyncio.gather(cancellation, return_exceptions=True)
        await service.aclose()


@pytest.mark.asyncio
async def test_direct_edit_api_prepares_source_once_and_binds_ordered_consent_to_handoff(
    project_tmp: Path,
) -> None:
    settings = edit_settings(request_images=request_settings(edit_source_long_side=24))
    script = self_hosted(settings)
    corrector = StubCorrector()
    provider = EchoProvider(((0, PROMPT_TAGS),))
    runtime, _, _ = stages(
        settings=settings, planner=planner_service(provider, include_source_image=True)
    )

    async def actual_plan(ctx: Any) -> None:
        script.plan_override = await runtime.plan(ctx)

    script.on_plan = actual_plan
    service, _, _ = make_service(project_tmp, script, settings=settings, corrector=corrector)
    second = png(8, 16, (4, 5, 6))
    fields = {
        "allow_cloud": True,
        "input_image": declare(INPUT),
        "user_references": [
            declare(USER, allow_cloud_comparison=True),
            declare(second, allow_cloud_comparison=True),
        ],
    }
    parts = [
        ("user_reference-1", "image/png", second),
        metadata(fields),
        ("input_image", "image/png", INPUT),
        ("user_reference-0", "image/png", USER),
    ]
    try:
        async with client_for(build_app(service)) as caller:
            response = await send(caller, parts)
        assert response.status_code == 202, response.json()
        await service.wait_idle()
        job = await service.get(ACTOR, response.json()["job_id"])
        assert job.state is GenerationJobState.COMPLETED, job.record.get("failure")
        (plan_context,) = script.calls["plan"]
        (accept_context,) = script.calls["accept"]
        (prior,) = corrector.calls
        (attempt, included, available) = provider.calls[0]
        assert attempt.value == "normal" and included and available and len(provider.calls) == 1
        assert script.calls.get("generate_args") is None
        assert plan_context.planning_source.data == prior.candidate_bytes
        assert plan_context.planning_source.sha256 == prior.candidate_sha256 != sha(INPUT)
        assert (plan_context.planning_source.width, plan_context.planning_source.height) == (24, 12)
        assert accept_context.user_references == prior.user_references
        assert [item.data for item in prior.user_references] == [USER, second]
        assert prior.edit_instruction and prior.ledger.edit_job == "edit-v1"
        assert prior.ledger is script.plan_override.ledger
        assert prior.user_reference_cloud_sha256s == (sha(USER), sha(second))
        assert job.record["request"]["request_sha256"] == response.json()["request_sha256"]
        assert job.record["result"]["generation_passed"] is False
        assert job.record["deliverable"]["kind"] == "correction"
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_unchanged_direct_reference_edit_never_passes_even_with_a_pass_claim(
    project_tmp: Path,
) -> None:
    settings = edit_settings()
    script = self_hosted(settings)
    corrector = StubCorrector()
    corrector.echo["result_sha256"] = sha(INPUT)
    service, _, _ = make_service(project_tmp, script, settings=settings, corrector=corrector)
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PROMPT_TAGS, input_image=image(INPUT), user_references=(image(USER),)
            ),
            (INPUT, USER),
        )
        assert len(corrector.calls) == 1
        assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
        assert job.reason_code == "input_reference_edit_unverified"
        assert job.record["result"]["passed"] is False
        assert job.record["measurement"]["automatic_passes"] == 0
        assert job.record["deliverable"]["kind"] == "generation"
        assert job.record["deliverable"]["sha256"] == sha(INPUT)
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_source_only_edit_can_keep_the_verified_unchanged_candidate(
    project_tmp: Path,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    corrector.echo["result_sha256"] = sha(INPUT)
    service, _, _ = make_service(
        project_tmp, self_hosted(settings), settings=settings, corrector=corrector
    )
    try:
        job = await finish(
            service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
        )
        assert job.state is GenerationJobState.COMPLETED
        assert job.record["result"]["generation_passed"] is True
        assert job.record["deliverable"]["kind"] == "generation"
        assert job.record["deliverable"]["sha256"] == sha(INPUT)
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_restored_manual_selection_cannot_pass_the_adopted_reference_edit_source(
    project_tmp: Path,
) -> None:
    settings = edit_settings()
    settings = settings.model_copy(
        update={"acceptance": settings.acceptance.model_copy(update={"selection": "manual"})}
    )

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    first, _, store = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=StubCorrector(),
        clock=lambda: NOW,
        sleep=never,
    )
    try:
        waiting = await finish(
            first,
            GenerationSubmission(
                PROMPT_TAGS, input_image=image(INPUT), user_references=(image(USER),)
            ),
            (INPUT, USER),
        )
        assert waiting.state is GenerationJobState.AWAITING_SELECTION
    finally:
        await first.aclose()
    second, _, _ = make_service(
        project_tmp,
        self_hosted(settings),
        store=store,
        settings=settings,
        corrector=StubCorrector(),
        clock=lambda: NOW,
        sleep=never,
    )
    try:
        await second.start()
        final = await second.select(waiting.actor_id, waiting.job_id, 0)
        assert final.state is GenerationJobState.COMPLETED_UNVERIFIED
        assert final.reason_code == "input_reference_edit_unverified"
        assert final.record["restored_recheck"] == "verified"
        assert "pass_proof" not in final.record
    finally:
        await second.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("grant", "refs", "has_source", "code"),
    [
        (None, (True, True), True, "user_reference_cloud_comparison_not_allowed"),
        (False, (True, True), True, "user_reference_cloud_comparison_not_allowed"),
        (True, (True, False), True, "user_reference_cloud_comparison_incomplete"),
        (True, (True, True), False, "user_reference_cloud_comparison_not_allowed"),
    ],
)
async def test_comparison_consent_refuses_inherited_partial_or_wrong_request_kind(
    project_tmp: Path, grant: bool | None, refs: tuple[bool, bool], has_source: bool, code: str
) -> None:
    settings = edit_settings()
    settings = settings.model_copy(
        update={"admission": settings.admission.model_copy(update={"default_allow_cloud": True})}
    )
    service, _, _ = make_service(
        project_tmp, self_hosted(settings), settings=settings, corrector=StubCorrector()
    )
    second = png(8, 16, (4, 5, 6))
    try:
        with pytest.raises(GenerationPipelineError, match=code):
            service.validate_submission(
                GenerationSubmission(
                    PROMPT_TAGS,
                    allow_cloud=grant,
                    input_image=image(INPUT) if has_source else None,
                    user_references=tuple(
                        replace(image(data), allow_cloud_comparison=allowed)
                        for data, allowed in zip((USER, second), refs, strict=True)
                    ),
                )
            )
        with pytest.raises(GenerationPipelineError, match="input_image_invalid"):
            service.validate_submission(
                GenerationSubmission(
                    PROMPT_TAGS,
                    allow_cloud=True,
                    input_image=replace(image(INPUT), allow_cloud_comparison=True),
                )
            )
    finally:
        await service.aclose()


def request_document() -> dict[str, Any]:
    base = resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, True)
    source = image(INPUT)
    refs = (replace(image(USER), allow_cloud_comparison=True),)
    resolved = replace(
        base,
        input_image=source,
        user_references=refs,
        requested=replace(base.requested, input_image=source, user_references=refs),
    )
    return resolved.document()


@given(st.one_of(st.none(), st.integers(), st.text(), st.just(False)))
def test_comparison_consent_requires_canonical_true_in_persisted_image(ambiguous: Any) -> None:
    document = request_document()
    document["user_references"][0]["allow_cloud_comparison"] = ambiguous
    with pytest.raises(ResumeRefusedError):
        parse_request({"submission": document})


def test_comparison_consent_roundtrips_and_old_document_keeps_absence() -> None:
    document = request_document()
    restored = submission_from_document(parse_request({"submission": document}))
    assert restored.user_references and restored.user_references[0].allow_cloud_comparison is True
    assert restored.user_references[0].document() == document["user_references"][0]
    del document["user_references"][0]["allow_cloud_comparison"]
    restored = submission_from_document(parse_request({"submission": document}))
    assert restored.user_references and restored.user_references[0].allow_cloud_comparison is False
    assert restored.user_references[0].document() == document["user_references"][0]


@pytest.mark.parametrize(
    "fault", ["source_flag", "missing_source", "partial", "request", "resolved"]
)
def test_stored_comparison_grant_refuses_scope_and_role_corruption(fault: str) -> None:
    document = request_document()
    if fault == "source_flag":
        document["input_image"]["allow_cloud_comparison"] = True
    elif fault == "missing_source":
        document["input_image"] = None
    elif fault == "partial":
        document["user_references"].append(image(png(8, 8, (1, 2, 3))).document())
    else:
        document["requested" if fault == "request" else "resolved"]["allow_cloud"] = False
    with pytest.raises(ResumeRefusedError):
        parse_request({"submission": document})


@pytest.mark.parametrize("value", [True, False, None, "true", 1, 0])
def test_api_strict_comparison_flag_is_reference_only(value: Any) -> None:
    payload = {"schema_version": CONTRACT, "prompt": EDIT_TEXT}
    reference = declare(USER, allow_cloud_comparison=value)
    if type(value) is bool:
        request = GenerationJobRequest.model_validate({**payload, "user_references": [reference]})
        assert request.submission().user_references[0].allow_cloud_comparison is value
    else:
        with pytest.raises(ValidationError):
            GenerationJobRequest.model_validate({**payload, "user_references": [reference]})
    with pytest.raises(ValidationError):
        GenerationJobRequest.model_validate({**payload, "input_image": reference})


@pytest.mark.parametrize("invalid", [None, "true", 1, 0])
def test_python_client_and_request_document_refuse_non_boolean_consent(invalid: Any) -> None:
    reference = replace(image(USER), allow_cloud_comparison=invalid)
    with pytest.raises(GenerationPipelineError, match="user_references_invalid"):
        reference.document()
    with pytest.raises(GenerationPipelineError, match="user_references_invalid"):
        _encode_submission(GenerationSubmission(EDIT_TEXT, user_references=(reference,)))
    with pytest.raises(GenerationPipelineError, match="input_image_invalid"):
        _encode_submission(GenerationSubmission(EDIT_TEXT, input_image=reference))


def test_python_client_preserves_explicit_reference_consent_and_refuses_source_consent() -> None:
    reference = replace(image(USER), allow_cloud_comparison=True)
    submission = GenerationSubmission(
        EDIT_TEXT, allow_cloud=True, input_image=image(INPUT), user_references=(reference,)
    )
    actual = GenerationJobRequest.model_validate_json(_encode_submission(submission))
    assert actual.submission().user_references == (reference,)
    with pytest.raises(GenerationPipelineError, match="input_image_invalid"):
        _encode_submission(replace(submission, input_image=reference))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "variant", ["grant", "absent", "reverse", "no_cloud", "not_required", "false_edit"]
)
async def test_correction_metadata_binds_exact_required_visual_consent(variant: str) -> None:
    second = png(8, 16, (4, 5, 6))
    refs = tuple(
        UserSuppliedReference(sha(data), "image/png", "sample", data) for data in (USER, second)
    )
    ledger = handoff().ledger.model_copy(update={"edit_job": "edit-v1"})
    digests: tuple[str, ...] = tuple(item.sha256 for item in refs)
    if variant == "absent":
        digests = ()
    elif variant == "reverse":
        digests = tuple(reversed(digests))
    elif variant == "not_required":
        refs = tuple(replace(item, required=False) for item in refs)
    material = handoff(
        ledger=ledger,
        edit_instruction=variant != "false_edit",
        allow_cloud=variant != "no_cloud",
        user_references=refs,
        user_reference_cloud_sha256s=digests,
    )
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    corrector = adapter(dispatcher, store)
    if variant in {"grant", "absent"}:
        envelope, prior = corrector._build(material, "correction-1")
        assert envelope.request.edit_job == "edit-v1" and prior.ledger is ledger
        assert envelope.request.upstream_metadata.get(USER_REFERENCE_CLOUD_DIGESTS_KEY) == (
            ",".join(digests) if digests else None
        )
    else:
        from image_correction.generation_correction import GenerationCorrectionError

        reason = (
            "edit_instruction_binding_mismatch"
            if variant == "false_edit"
            else ("user_reference_cloud_comparison_binding_mismatch")
        )
        with pytest.raises(GenerationCorrectionError, match=reason):
            corrector._build(material, "correction-1")
