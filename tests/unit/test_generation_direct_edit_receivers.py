"""Typed source edits use correction receiver constraints (CPU contract doubles)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import ValidationError

from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationPipelineError, GenerationSubmission
from image_correction.generation_pipeline_runtime import _edit_source_envelope
from image_correction.generation_registry import (
    GeminiGeneratorSettings,
    GeneratorBatchSettings,
    GeneratorSettings,
    batch_measurement_binding,
)
from image_correction.generation_request_images import EditSourceEnvelope
from image_correction.vast_flow_profile import merge_overlay
from tests.config_factories import gemini_generator_payload
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_pipeline_doubles import GENERATOR, ScriptedStages, make_service
from tests.unit.test_candidate_leak_check import (
    PROMPT,
    ScriptedOcrReader,
    _after_gen_settings,
    _ForwardingLeakStages,
    _ocr_response,
    _ScriptedCorrector,
)
from tests.unit.test_generation_batch_e1_pipeline import (
    ACTOR,
    INPUT,
    PAIR,
    PROMPT_TAGS,
    USER,
    dated,
    edit_settings,
    finish,
    image,
    png,
    request_settings,
    retrieval_setup,
    sha,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_runtime import stages as runtime_stages
from tests.unit.test_generation_planner import EchoProvider
from tests.unit.test_generation_planner import make_service as planner_service
from tests.unit.test_generation_retrieval import _keyword_set

pytestmark = pytest.mark.usefixtures("no_network")


def envelope(settings: Any, *, references: int = 2) -> EditSourceEnvelope:
    return EditSourceEnvelope(
        route_id="primary",
        edit_source_orientation="preserve_bytes",
        geometry=SourceGeometryBounds(min_side=4, max_side=64, max_pixels=4096, size_multiple=4),
        max_aspect_error=0.02,
        reference_family="flux2",
        reference_settings=settings.reference_send.model_copy(
            update={
                "max_pixels": 4096,
                "max_decode_pixels": 4096,
                "size_multiple": 4,
                "reference_long_side": None,
                "size_policy": "per_reference",
            }
        ),
        max_reference_images=references,
        max_total_reference_pixels=8192,
        host_max_image_pixels=4096,
        host_max_image_bytes=len(INPUT) + len(USER),
        host_max_request_bytes=2048,
        editor_max_input_image_bytes=len(INPUT) + len(USER),
        editor_max_total_input_bytes=2048,
        corrected_max_image_pixels=4096,
    )


class ReceiverProbeStages(ScriptedStages):
    """Record all generator-specific stage requests while using its real admission helpers."""

    def __init__(
        self, settings: Any, *, over_limit_pixels: int | None = None, budget_remaining: int = 0
    ) -> None:
        super().__init__(settings)
        self.reference_family = "qwen_image"
        provider = EchoProvider(((0, PROMPT_TAGS),))
        self.runtime, _, _ = runtime_stages(
            settings=settings, planner=planner_service(provider, include_source_image=True)
        )
        self.on_plan = self.actual_plan
        self.generator_queries: list[tuple[str, str]] = []
        self.over_limit_pixels = over_limit_pixels
        self.budget_remaining = budget_remaining

    async def actual_plan(self, context: Any) -> None:
        self.plan_override = await self.runtime.plan(context)

    def limits(self, generator_id: str) -> Any:
        self.generator_queries.append(("limits", generator_id))
        limits = self.runtime.limits(generator_id)
        return (
            limits
            if self.over_limit_pixels is None
            else replace(limits, candidate_max_pixels=self.over_limit_pixels)
        )

    def plan_calls(self, generator_id: str, n: int, seed: int | None) -> Any:
        self.generator_queries.append(("plan_calls", generator_id))
        return self.runtime.plan_calls(generator_id, n, seed)

    async def remaining_cloud_calls(self, generator_id: str) -> int:
        self.generator_queries.append(("remaining_cloud_calls", generator_id))
        return self.budget_remaining  # Test-owned value; no provider/ledger access.


def hosted_settings() -> Any:
    settings = edit_settings()
    hosted = GeminiGeneratorSettings.model_validate(gemini_generator_payload())
    return settings.model_copy(update={"generators": {**settings.generators, "gemini": hosted}})


def test_production_edit_envelope_uses_validated_host_and_editor_configuration() -> None:
    root = Path(__file__).resolve().parents[2]
    raw = load_profile_yaml((root / "configs/dev.yaml").read_text(encoding="utf-8"))
    fragment = load_profile_yaml(
        (root / "configs/overlays/flux-ref-laptop.yaml").read_text(encoding="utf-8")
    )
    merge_overlay(raw, fragment)
    for name in ("local_services", "openai_images_routes"):
        for route_settings in raw["editor"].get(name, {}).values():
            route_settings["edit_source_orientation"] = "upright"
    for name in ("local", "openai_images"):
        if raw["editor"].get(name) is not None:
            raw["editor"][name]["edit_source_orientation"] = "upright"
    pipeline = raw["generation_pipeline"]
    # This generation-only decode setting is lower than the actual qualified editor's raw limit.
    pipeline["reference_send"]["max_decode_pixels"] = pipeline["reference_send"]["max_pixels"]
    host = raw["correction"]["service"]
    host["max_image_pixels"] = 1_200_000
    host["max_image_bytes"] = 1_000_000
    configured = RuntimeSettings.model_validate(raw)
    resolved = cast(ResolvedRuntimeSettings, SimpleNamespace(settings=configured))
    actual = _edit_source_envelope(resolved)
    assert actual is not None and actual.reference_settings is not None
    route = configured.editor.openai_images_for_route(actual.route_id)
    assert route is not None and route.max_raw_reference_pixels is not None
    assert actual.edit_source_orientation == route.edit_source_orientation == "upright"
    assert actual.host_max_image_pixels == host["max_image_pixels"]
    assert actual.host_max_image_bytes == host["max_image_bytes"]
    assert actual.editor_max_input_image_bytes == route.max_input_image_bytes
    assert actual.editor_max_total_input_bytes == route.max_total_input_bytes
    assert actual.reference_settings.max_decode_pixels == route.max_raw_reference_pixels
    assert (
        actual.reference_settings.max_decode_pixels
        > pipeline["reference_send"]["max_decode_pixels"]
    )
    assert configured.correction is not None
    assert (
        actual.corrected_max_image_pixels
        == configured.correction.technical_verification[actual.route_id].max_image_pixels
    )
    host["max_image_pixels"] = 0
    with pytest.raises(ValidationError, match="max_image_pixels"):
        RuntimeSettings.model_validate(raw)
    with pytest.raises(ValueError, match="edit receiving image bounds"):
        replace(actual, host_max_image_pixels=0)


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [False, True])
async def test_typed_edit_uses_neither_hosted_generator_admission_nor_ledger(
    tmp_path: Path, allow_cloud: bool
) -> None:
    settings = hosted_settings()
    stages = ReceiverProbeStages(settings, budget_remaining=0 if allow_cloud else 3)
    corrector = StubCorrector()
    service, _, _ = make_service(
        tmp_path,
        settings=settings,
        stages=stages,
        corrector=corrector,
        edit_source_envelope=envelope(settings),
        require_edit_source_envelope=True,
    )
    try:
        submission = GenerationSubmission(
            PROMPT_TAGS,
            n=1,
            generator_id="gemini",
            allow_cloud=allow_cloud,
            input_image=image(INPUT),
        )
        job = await finish(service, submission, (INPUT,), key="edit")
        assert job.state is GenerationJobState.COMPLETED, job.record
        assert stages.generator_queries == []
        assert stages.calls.get("generate_args") is None
        assert "prepare" not in stages.names()
        assert job.record["request"]["generator_id"] == "gemini"
        assert job.record["generation"]["source"] == "input_image"
        assert job.record["generation"]["seed_kind"] == "none"
        assert "generator_route" not in job.record and "generator_identity" not in job.record
        (handoff,) = corrector.calls
        assert handoff.edit_instruction and handoff.ledger.edit_job == "edit-v1"
        assert handoff.generator_identity == {} and handoff.candidate_bytes == INPUT
        assert handoff.candidate_sha256 == sha(INPUT)
        assert handoff.allow_cloud is allow_cloud
        original, replay_created = await service.submit(
            actor_id=ACTOR, idempotency_key="edit", submission=submission, images=(INPUT,)
        )
        assert original.job_id == job.job_id and not replay_created
        assert stages.generator_queries == []

        # The identical selected provider really is used by a non-edit generation request.
        ordinary = replace(submission, input_image=None)
        reason = "cloud_budget_exhausted" if allow_cloud else "cloud_not_allowed"
        with pytest.raises(GenerationPipelineError, match=reason):
            await service.submit(actor_id=ACTOR, idempotency_key="generation", submission=ordinary)
        assert stages.generator_queries == (
            [("plan_calls", "gemini"), ("remaining_cloud_calls", "gemini")]
            if allow_cloud
            else [("plan_calls", "gemini")]
        )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_edit_ignores_generation_feasibility_but_keeps_explicit_generator_metadata(
    tmp_path: Path,
) -> None:
    settings = edit_settings()
    generator = settings.generators[GENERATOR]
    assert isinstance(generator, GeneratorSettings) and generator.client is not None
    request = generator.client.request
    measured = GeneratorBatchSettings(
        status="measured",
        measurement_sha256="a" * 64,
        measured_binding_sha256=batch_measurement_binding(generator.client),
        parallel_calls=1,
        seconds_per_call=float(settings.deadlines.generation_seconds + 1),
    )
    settings = settings.model_copy(
        update={
            "generators": {
                **settings.generators,
                GENERATOR: generator.model_copy(update={"batch": measured}),
            }
        }
    )
    stages = ReceiverProbeStages(settings, over_limit_pixels=1024)
    corrector = StubCorrector()
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=envelope(settings),
        require_edit_source_envelope=True,
    )
    sub = GenerationSubmission(
        PROMPT_TAGS,
        n=1,
        input_image=image(INPUT),
        generator_id=GENERATOR,
        seed=request.seed_minimum(),
        size=request.size,
    )
    try:
        job = await finish(service, sub, (INPUT,))
        assert job.state is GenerationJobState.COMPLETED, job.record
        assert stages.generator_queries == []
        assert job.record["request"]["seed"] == sub.seed
        assert job.record["request"]["size"] == sub.size
        assert job.record["generation"]["candidates"][0]["seed"] is None
        assert (corrector.calls[0].width, corrector.calls[0].height) == (48, 24)
        for change, code in (
            ({"seed": request.max_seed + 1}, "inference_setting_out_of_bounds"),
            ({"aspect_ratio": "1:1"}, "output_geometry_conflict"),
            ({"generator_id": "absent"}, "generator_unknown"),
        ):
            with pytest.raises(GenerationPipelineError, match=code):
                service.validate_submission(replace(sub, **change))
        assert stages.generator_queries == []
        with pytest.raises(GenerationPipelineError, match="generation_deadline_infeasible"):
            service.validate_submission(replace(sub, input_image=None))
        assert stages.generator_queries == [("plan_calls", GENERATOR)]
    finally:
        await service.aclose()


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"seed": 1}, "seed_unsupported"),
        ({"size": "1024x1024"}, "size_unsupported_by_generator"),
        ({"aspect_ratio": "7:11"}, "aspect_ratio_unsupported_by_generator"),
    ],
)
@pytest.mark.asyncio
async def test_direct_edit_keeps_explicit_hosted_metadata_refusals(
    tmp_path: Path, fields: dict[str, Any], code: str
) -> None:
    settings = hosted_settings()
    stages = ReceiverProbeStages(settings)
    service, _, _ = make_service(tmp_path, stages, settings=settings, corrector=StubCorrector())
    try:
        with pytest.raises(GenerationPipelineError, match=code):
            service.validate_submission(
                GenerationSubmission(
                    PROMPT_TAGS, n=1, generator_id="gemini", input_image=image(INPUT), **fields
                )
            )
        assert stages.generator_queries == []
    finally:
        await service.aclose()


@pytest.mark.parametrize(
    ("limits", "failure"),
    [
        ({}, None),
        ({"geometry": SourceGeometryBounds(4, 64, 1024, 4)}, "edit_source_too_large"),
        ({"host_max_image_pixels": 1024}, "input_image_invalid"),
        ({"host_max_image_bytes": len(INPUT) - 1}, "request_image_too_large"),
        ({"host_max_request_bytes": len(INPUT) - 1}, "generation_request_too_large"),
        ({"editor_max_input_image_bytes": len(INPUT) - 1}, "edit_source_too_large"),
        ({"editor_max_total_input_bytes": len(INPUT) - 1}, "edit_source_too_large"),
    ],
)
@pytest.mark.asyncio
async def test_true_source_and_upload_limits_still_refuse_before_planning(
    tmp_path: Path, limits: dict[str, Any], failure: str | None
) -> None:
    settings = edit_settings()
    # The generation-only raw decode profile is smaller than the direct upload.
    settings = settings.model_copy(
        update={
            "reference_send": settings.reference_send.model_copy(
                update={"max_pixels": 64, "max_decode_pixels": 1024, "size_multiple": 4}
            )
        }
    )
    stages = ReceiverProbeStages(settings, over_limit_pixels=1024)
    corrector = StubCorrector()
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=replace(envelope(settings), **limits),
        require_edit_source_envelope=True,
    )
    try:
        job = await finish(
            service, GenerationSubmission(PROMPT_TAGS, n=1, input_image=image(INPUT)), (INPUT,)
        )
        assert stages.generator_queries == []
        if failure is None:
            assert job.state is GenerationJobState.COMPLETED
            assert corrector.calls[0].candidate_bytes == INPUT
            assert job.record["edit_source"]["original_sha256"] == sha(INPUT)
            assert stages.calls["plan"][0].edit_request_max_image_pixels == 4096
            assert stages.calls["accept"][0].edit_request_max_image_pixels == 4096
        else:
            assert job.state is GenerationJobState.FAILED and job.record["failure"] == failure
            assert "plan" not in stages.names() and not corrector.calls
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("long_side", [24, 64])
async def test_prepared_editor_geometry_can_resize_but_keeps_source_custody(
    tmp_path: Path, long_side: int
) -> None:
    settings = edit_settings(request_images=request_settings(edit_source_long_side=long_side))
    stages = ReceiverProbeStages(settings, over_limit_pixels=1024)
    corrector = StubCorrector()
    service, _, store = make_service(
        tmp_path,
        stages,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=envelope(settings),
        require_edit_source_envelope=True,
    )
    try:
        job = await finish(
            service, GenerationSubmission(PROMPT_TAGS, n=1, input_image=image(INPUT)), (INPUT,)
        )
        assert job.state is GenerationJobState.COMPLETED, job.record
        (handoff,) = corrector.calls
        prepared = job.record["edit_source"]
        assert prepared["original_sha256"] == sha(INPUT)
        assert prepared["sent_sha256"] == sha(handoff.candidate_bytes) != sha(INPUT)
        assert (handoff.width, handoff.height) == (long_side, long_side // 2)
        candidate, artifact = store.read_artifact(job.job_id, "candidate", 0)
        assert candidate == handoff.candidate_bytes and artifact.sha256 == handoff.candidate_sha256
        assert stages.generator_queries == []
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("receiver_limit", "with_user", "expected"), [(2, False, 2), (2, True, 1), (0, False, 0)]
)
async def test_direct_edit_reference_allocation_uses_editor_slots_and_holds_user_first(
    tmp_path: Path, receiver_limit: int, with_user: bool, expected: int
) -> None:
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    settings, stages, _ = retrieval_setup(
        {
            cat: [Ref("cat", raw=0.9, width=16, height=8)],
            hat: [Ref("hat", raw=0.85, width=8, height=8)],
        }
    )
    settings = settings.model_copy(update={"correction": edit_settings().correction})
    stages.settings = settings
    stages.reference_limit = 0  # No slots on the unused generator, irrespective of editor slots.
    corrector = StubCorrector()
    service, _, _ = dated(
        tmp_path,
        settings,
        stages,
        corrector=corrector,
        edit_source_envelope=envelope(settings, references=receiver_limit),
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PAIR,
                n=1,
                input_image=image(INPUT),
                user_references=(image(USER),) if with_user else None,
            ),
            (INPUT, USER) if with_user else (INPUT,),
        )
        actual = stages.calls["accept_args"][0]["references"]
        assert len(actual) == expected
        assert stages.calls.get("generate_args") is None
        if expected < 2:
            assert (
                job.record["reference_payload"]["dropped"]["dropped_editor_reference_limit"]
                == 2 - expected
            )
            assert "editor_reference_limit" in job.record["caps"]
            assert "generator_reference_limit" not in job.record["caps"]
        (handoff,) = corrector.calls
        plan = handoff.edit_reference_plan
        assert plan is not None and len(plan.references) == expected + with_user
        if with_user:
            assert (
                plan.references[0].original_sha256 == sha(USER) and not plan.references[0].automatic
            )
            assert handoff.user_references[0].data == USER
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_actual_editor_total_input_bound_refuses_mandatory_sample(tmp_path: Path) -> None:
    settings = edit_settings()
    stages = ReceiverProbeStages(settings)
    corrector = StubCorrector()
    bound = replace(envelope(settings), editor_max_total_input_bytes=len(INPUT) + len(USER) - 1)
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=bound,
        require_edit_source_envelope=True,
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PROMPT_TAGS, n=1, input_image=image(INPUT), user_references=(image(USER),)
            ),
            (INPUT, USER),
        )
        assert job.state is GenerationJobState.FAILED
        assert job.record["failure"] == "edit_reference_envelope_exceeded"
        assert (
            not corrector.calls and stages.generator_queries == [] and "plan" not in stages.names()
        )
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("corrected_pixels", [1024, 4096])
async def test_corrected_candidate_decode_uses_the_actual_verification_limit(
    tmp_path: Path, corrected_pixels: int
) -> None:
    settings = _after_gen_settings()
    result = png(48, 24, (1, 2, 3))
    reader = ScriptedOcrReader(
        "surya",
        {
            sha(INPUT): _ocr_response("surya", ()),
            sha(USER): _ocr_response("surya", ()),
            sha(result): _ocr_response("surya", ()),
        },
    )

    class Stages(_ForwardingLeakStages):
        def limits(self, generator_id: str) -> Any:
            pytest.fail("direct source edit consulted the unused generator's candidate limits")

        def plan_calls(self, generator_id: str, n: int, seed: int | None) -> Any:
            pytest.fail("direct source edit planned generator calls")

    stages = Stages(settings, leak_readers=(reader,))
    provider = EchoProvider(((0, PROMPT),))
    runtime, _, _ = runtime_stages(
        settings=settings, planner=planner_service(provider, include_source_image=True)
    )

    async def actual_plan(context: Any) -> None:
        stages.plan_override = await runtime.plan(context)

    stages.on_plan = actual_plan
    corrector = _ScriptedCorrector(
        corrected_bytes=result,
        passed=True,
        delivered_label={"label": "passed", "reason_codes": [], "unmet_requirement_ids": []},
    )
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=replace(
            envelope(settings), corrected_max_image_pixels=corrected_pixels
        ),
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PROMPT, n=1, input_image=image(INPUT), user_references=(image(USER),)
            ),
            (INPUT, USER),
        )
        evidence = job.record["corrected_candidate_leak"]
        if corrected_pixels == 4096:
            assert evidence["status"] == "passed" and reader.calls.count(sha(result)) == 1
            assert job.state is GenerationJobState.COMPLETED
            delivered, _ = await service.deliverable_bytes(ACTOR, job.job_id)
            assert delivered == result
        else:
            assert evidence["status"] == "unavailable" and sha(result) not in reader.calls
            assert job.state is not GenerationJobState.COMPLETED
        assert stages.calls.get("generate_args") is None
    finally:
        await service.aclose()
