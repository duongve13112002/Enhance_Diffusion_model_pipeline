"""INTENT-1038 QA1: request image numbering and mandatory edit admission.

Only the planner, reader and correction transports are labelled fixture doubles.
The configured role selection, preflight, number reader and job writer are real.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_pipeline_runtime as runtime
from image_correction.audit_service import audit_image_admission_refusal
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationSubmission,
    PlanOutcome,
    StageFailureError,
    StageReviewError,
)
from image_correction.generation_request_images import EditSourceEnvelope, prepare_edit_source
from image_correction.image_references import IMAGE_READER_FAILED
from image_correction.requirement_ledger import LanguageImageRecord, LanguageItemRecord
from image_correction.user_supplied_references import (
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserSuppliedReference,
)
from image_correction.vlm_backends import CODE_CAPABILITY, VlmBackendDefinition
from tests.support.vlm_backend_profiles import (
    bind_role_to_cloud,
    bind_used_roles,
    with_claude_planner,
)
from tests.unit.claude_fixtures import paths as claude_paths
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.generation_pipeline_doubles import ROOT, make_service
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
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_input_edit_intent import planning_source
from tests.unit.test_generation_pipeline_runtime import context, stages
from tests.unit.test_image_references import IDENTITY, JUDGE_ON, Reader, ledger_for
from tests.unit.test_language_fields_image_carrier import _ledger_with

SECOND = png(8, 16, (4, 5, 6))


@given(
    provider=st.sampled_from(["local", "claude"]),
    allow_cloud=st.booleans(),
    consent=st.booleans(),
    count=st.integers(min_value=1, max_value=5),
    image_limit=st.integers(min_value=0, max_value=7),
    reference_limit=st.integers(min_value=0, max_value=5),
    full=st.booleans(),
)
def test_mandatory_audit_admission_is_the_exact_allowlist(
    provider: str,
    allow_cloud: bool,
    consent: bool,
    count: int,
    image_limit: int,
    reference_limit: int,
    full: bool,
) -> None:
    backend = VlmBackendDefinition.model_validate(
        {
            "provider": provider,
            "model_id": "test-model",
            "connection": "vision" if provider == "local" else None,
            "capabilities": {
                "image_input": image_limit > 0,
                "structured_output": "json_schema",
                "max_images": image_limit,
            },
        }
    )
    refusal = audit_image_admission_refusal(
        provider_id=provider,
        protocol="full_audit_plan_v06" if full else "observation_first_v1",
        backend=backend,
        policy=CorrectionPolicy(
            allow_cloud=allow_cloud, max_reference_images=reference_limit, max_extra_vlm_calls=0
        ),
        comparison_count=count,
        comparison_cloud_allowed=consent,
        legacy_reference_count=0,
        typed_or_unproven_edit=True,
    )
    expected = (
        (provider == "local" or (allow_cloud and consent))
        and count <= reference_limit
        and 1 + count <= image_limit
        and not full
    )
    assert (refusal is None) is expected


def numbered_context(number: int, *, source: bool, references: int):
    text = f"Use image {number} for the clasp."
    start = text.index("image")
    end = text.index(" for")
    # The model's declared number is a labelled fixture, not inferred from input text.
    language = _ledger_with([(start, end)], [(start, end, number)]).language_fields
    assert language is not None
    item = LanguageItemRecord(
        item=0,
        segment=0,
        status="ok",
        image_index=LanguageImageRecord(index=number, start=start, end=end),
    )
    ledger = ledger_for(text).model_copy(
        update={
            "language_fields": language.model_copy(update={"items": (item,), "shapes": ()}),
            "edit_job": "edit-v1" if source else None,
        }
    )
    material = (USER, SECOND)[:references]
    admitted = tuple(
        UserSuppliedReference(sha(data), "image/png", "sample", data, required=source)
        for data in material
    )
    # The source in the immutable request is deliberately different from the already
    # admitted prepared source. Number 1 names the latter, as correction actually sees it.
    request_source = image(png(96, 48)) if source else None
    requested = GenerationSubmission(
        text, input_image=request_source, user_references=tuple(image(data) for data in material)
    )
    initial = context(text)
    submission = replace(
        initial.submission,
        input_image=request_source,
        user_references=requested.user_references,
        requested=requested,
    )
    return replace(
        initial,
        submission=submission,
        planning_source=planning_source() if source else None,
        user_references=admitted,
    ), ledger


def numbered_reader(number: int):
    built, _, _ = stages()
    settings = built._planner_settings
    built._planner_settings = settings.model_copy(
        update={
            "language_fields": settings.language_fields.model_copy(
                update={"image_reader": JUDGE_ON}
            )
        }
    )
    reader = Reader({f"image-{number}": "affirmed"}, default="negated")
    built._image_reader = reader
    built._image_reader_identity = IDENTITY
    return built, reader


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "references", "number", "expected_count"),
    [(True, 0, 1, 1), (True, 1, 2, 2), (True, 2, 3, 3), (False, 2, 2, 2)],
)
async def test_image_number_reader_uses_the_admitted_order_and_actual_source(
    monkeypatch: pytest.MonkeyPatch, source: bool, references: int, number: int, expected_count: int
) -> None:
    ctx, ledger = numbered_context(number, source=source, references=references)
    built, reader = numbered_reader(number)
    observed: list[tuple[str, ...]] = []
    actual = runtime.run_image_reader

    def trace(*args: Any, **kwargs: Any):
        observed.append(kwargs["reference_roster"])
        return actual(*args, **kwargs)

    monkeypatch.setattr(runtime, "run_image_reader", trace)
    evidence = await built._read_image_numbers(ctx, ledger)
    roster = tuple(item.sha256 for item in ctx.user_references)
    if source:
        assert ctx.planning_source is not None and ctx.submission.input_image is not None
        assert ctx.planning_source.sha256 != ctx.submission.input_image.sha256
        roster = (ctx.planning_source.sha256, *roster)
    assert observed == [roster]
    assert evidence is not None
    assert evidence["attached_images"] == expected_count
    assert evidence["stated"] == evidence["confirmed"] == [number]
    assert evidence["review"] is None and len(reader.calls) == 1
    assert reader.calls[0]["payload"]["fields"][0]["image_indexes"] == list(
        range(1, expected_count + 1)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["reverse", "missing", "source_missing", "optional"])
async def test_image_number_reader_refuses_inconsistent_admitted_material(change: str) -> None:
    ctx, ledger = numbered_context(2, source=True, references=2)
    built, reader = numbered_reader(2)
    if change == "reverse":
        ctx = replace(ctx, user_references=tuple(reversed(ctx.user_references)))
    elif change == "missing":
        ctx = replace(ctx, user_references=ctx.user_references[1:])
    elif change == "source_missing":
        ctx = replace(ctx, planning_source=None)
    else:
        ctx = replace(
            ctx,
            user_references=tuple(replace(item, required=False) for item in ctx.user_references),
        )
    reason = (
        "planner_source_binding_mismatch"
        if change == "source_missing"
        else "edit_comparison_binding_mismatch"
    )
    with pytest.raises(StageFailureError, match=reason):
        await built._read_image_numbers(ctx, ledger)
    assert reader.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("source", [False, True])
async def test_image_number_reader_still_refuses_an_index_beyond_the_actual_roster(
    source: bool,
) -> None:
    ctx, ledger = numbered_context(3, source=source, references=1)
    built, reader = numbered_reader(3)
    with pytest.raises(StageReviewError, match=IMAGE_READER_FAILED):
        await built._read_image_numbers(ctx, ledger)
    assert reader.calls == []


@pytest.mark.asyncio
async def test_prepared_source_cannot_alias_a_required_sample_before_planning(
    project_tmp: Path,
) -> None:
    settings = edit_settings(request_images=request_settings(edit_source_long_side=24))
    stages = self_hosted(settings)
    corrector = StubCorrector()
    prompt = "entity:lamp"
    _, ledger = tags_ledger(prompt)
    stages.plan_override = PlanOutcome(
        ledger.model_copy(update={"edit_job": "edit-v1"}), None, "qwen", "qwen-planner"
    )
    prepared = prepare_edit_source(
        INPUT,
        image(INPUT),
        settings.request_images,
        max_decode_pixels=settings.reference_send.max_decode_pixels,
        max_pixels=stages.limits(settings.default_generator).candidate_max_pixels,
    )
    assert prepared.sha256 != sha(INPUT)
    service, _, _ = make_service(project_tmp, stages, settings=settings, corrector=corrector)
    try:
        job = await finish(
            service,
            GenerationSubmission(
                prompt,
                input_image=image(INPUT),
                user_references=(image(prepared.data),),
            ),
            (INPUT, prepared.data),
        )
        assert "plan" not in stages.names() and not corrector.calls
        assert job.state is GenerationJobState.FAILED
        assert job.record["failure"] == "edit_comparison_binding_mismatch"
    finally:
        await service.aclose()


def edit_profile(case: str) -> RuntimeSettings:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    pipeline["correction"].update(
        mode="after_generation", provider_profile_id="profile-1", correct_when="always"
    )
    if case == "cloud_planner_local_audit":
        raw = with_claude_planner(raw)
    if case in {"audit_cloud", "both_cloud"}:
        raw["policy"]["allow_cloud"] = True
        raw["claude"]["enabled"] = True
        raw["claude"]["roles"]["audit"]["enabled"] = True
        raw["requirement_planner"]["audit_provider_id"] = "claude"
        bind_role_to_cloud(raw, "audit")
        raw["correction"]["review"]["automatic_add"]["post_edit_verification"]["verifiers"] = [
            {"provider_id": "local", "model_id": raw["vlm_backends"]["local_vlm"]["model_id"]}
        ]
    if case in {"post_cloud", "both_cloud"}:
        raw["policy"]["allow_cloud"] = True
        raw["claude"]["enabled"] = True
        raw["claude"]["roles"]["verification"]["enabled"] = True
        raw["verification"].update(
            provider_id="claude",
            model_id=raw["claude"]["model_id"],
            attesting_providers=["local", "claude"],
            timeout_seconds=max(
                raw["verification"]["timeout_seconds"], raw["claude"]["request_timeout_seconds"]
            ),
        )
        raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
        bind_role_to_cloud(raw, "edit_verifier")
    if case == "full_protocol":
        raw["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
        raw["placement_planning"] = None
        raw["correction"]["review"]["automatic_add"]["enabled"] = False
        raw["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    if case in {"audit_capacity", "post_backend_capacity"}:
        role = "audit" if case == "audit_capacity" else "edit_verifier"
        name = raw["vlm_role_backends"][role]
        backend = deepcopy(raw["vlm_backends"][name])
        backend["capabilities"]["max_images"] = 2 if role == "audit" else 3
        raw["vlm_backends"][f"test-{role}"] = backend
        raw["vlm_role_backends"][role] = f"test-{role}"
    if case == "post_profile_capacity":
        raw["verification"]["max_images"] = 3
    return RuntimeSettings.model_validate(bind_used_roles(raw))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "allow_cloud", "consent", "expected"),
    [
        ("local", False, False, None),
        ("cloud_planner_local_audit", True, False, None),
        ("audit_cloud", False, False, "audit-cloud-not-allowed"),
        ("audit_cloud", True, False, USER_REFERENCES_CLOUD_NOT_ALLOWED),
        ("audit_cloud", True, True, None),
        ("full_protocol", False, False, "audit-user-reference-full-edit-unsupported"),
        ("audit_capacity", False, False, CODE_CAPABILITY),
        ("post_cloud", True, False, USER_REFERENCES_CLOUD_NOT_ALLOWED),
        ("post_cloud", True, True, None),
        ("both_cloud", True, True, None),
        ("post_backend_capacity", False, False, "visual_image_count_exceeded"),
        ("post_profile_capacity", False, False, "visual_image_count_exceeded"),
    ],
)
async def test_required_edit_samples_admit_actual_mandatory_roles_before_planning(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    allow_cloud: bool,
    consent: bool,
    expected: str | None,
) -> None:
    settings = edit_profile(case)
    if settings.claude is not None and settings.claude.enabled:
        claude_paths(project_tmp)
    resolved = resolve_runtime_settings(settings, project_tmp)
    pipeline = settings.generation_pipeline
    assert pipeline is not None
    scripted = self_hosted(pipeline)
    prompt = "entity:lamp"
    _, ledger = tags_ledger(prompt)
    scripted.plan_override = PlanOutcome(
        ledger.model_copy(update={"edit_job": "edit-v1"}), None, "qwen", "qwen-planner"
    )
    corrector = StubCorrector(state="needs_review")
    envelope = EditSourceEnvelope(
        route_id="test-editor",
        edit_source_orientation="preserve_bytes",
        geometry=SourceGeometryBounds(min_side=4, max_side=128, max_pixels=128**2, size_multiple=4),
        max_aspect_error=0.02,
        reference_family="flux2",
        reference_settings=pipeline.reference_send.model_copy(
            update={
                "reference_long_side": None,
                "max_pixels": 128**2,
                "size_multiple": 4,
                "size_policy": "per_reference",
            }
        ),
        max_reference_images=2,
        max_total_reference_pixels=128**2,
    )
    # Labelled doubles for the planner/acceptor and editor envelope, no client factory.
    monkeypatch.setattr(runtime, "build_production_stages", lambda *_args, **_kwargs: scripted)
    monkeypatch.setattr(runtime, "_edit_source_envelope", lambda _: envelope)
    service = runtime.generation_service_from_runtime(
        resolved, requirement_runtime=object(), config_sha256="c" * 64, corrector=corrector
    )
    assert service is not None
    try:
        job = await finish(
            service,
            GenerationSubmission(
                prompt,
                n=1,
                allow_cloud=allow_cloud,
                input_image=image(INPUT),
                user_references=tuple(
                    replace(image(data), allow_cloud_comparison=consent) for data in (USER, SECOND)
                ),
            ),
            (INPUT, USER, SECOND),
        )
        if expected is not None:
            assert job.state is GenerationJobState.FAILED
            assert job.record["failure"] == expected
            assert "plan" not in scripted.names() and not corrector.calls
        else:
            assert scripted.names().count("plan") == 1, job.record
            assert len(corrector.calls) == 1, job.record
            handoff = corrector.calls[0]
            assert handoff.candidate_sha256 == sha(INPUT)
            assert tuple(item.sha256 for item in handoff.user_references) == (
                sha(USER),
                sha(SECOND),
            )
    finally:
        await service.aclose()
