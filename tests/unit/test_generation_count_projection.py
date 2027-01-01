"""Offline scoped count projection over rich planner ledgers."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationCountProjectionSettings,
    VisionSettings,
)
from image_correction.generation_acceptance import (
    GenerationCountGate,
    accept_generation_candidates,
    build_generation_verification_request,
)
from image_correction.generation_count_projection import (
    local_count_candidate_fits,
    project_generation_count,
)
from image_correction.generation_count_reader import QualifiedGenerationRoute, _request
from image_correction.generation_pipeline import StageContext
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_verifier_route import LocalGenerationVerifierSource
from image_correction.language_fields import CountReading
from image_correction.observation_verify import GEN_SCOPED_REVISION
from tests.config_factories import generation_acceptance_payload, managed_vision_payload
from tests.unit.generation_acceptance_doubles import (
    MISSING,
    ScriptedJudge,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    observation_reply,
    real_verifier,
    reference_item,
)
from tests.unit.test_generation_count_qualification import picture


def rich_case(rows, *, with_reference=False, scope="main_subject"):
    other_items = (
        "shelf",
        "table",
        "floor",
        "door",
        "lamp",
        "window",
        "wall",
        "plate",
        "bench",
        "vase",
        "mirror",
    )[: rows - 2]
    items = (
        ("entity", "cups"),
        ("count", "two cups"),
        *tuple(("entity", word) for word in other_items),
    )
    prompt = ", ".join(("two cups", *other_items))
    text, ledger = count_ledger(
        prompt,
        items,
        readings={1: CountReading("total", 2, None, "single", False, "cups", scope)},
        tags=("en",),
    )
    candidate = generation_candidate()
    references = (
        (reference_item("ref", "blue", (ledger.requirements[0].id,)),) if with_reference else ()
    )
    request = build_generation_verification_request(
        job_id="rich",
        candidate=candidate,
        ledger=ledger,
        original_prompt=text,
        references=references,
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        scoped_counts=True,
    )
    return ledger, request, candidate, references


@pytest.mark.parametrize(("rows", "reference"), [(8, True), (13, False)])
def test_projected_rich_count_has_the_qualification_wire_shape(rows, reference):
    ledger, rich, _, _ = rich_case(rows, with_reference=reference)
    assert len(rich.requirements) == rows
    assert bool(rich.references) == reference
    projection = project_generation_count(ledger, rich, job_id="rich")
    assert projection is not None
    request = projection.request
    assert request.ledger_sha256 != rich.ledger_sha256
    assert request.request_id != rich.request_id
    assert request.candidate == rich.candidate
    assert request.references == request.predicate_ids == ()
    assert [item.requirement_id for item in request.requirements] == [
        projection.entity_id,
        projection.requirement.id,
    ]
    verifier = real_verifier(ScriptedTransport())
    production = verifier.build_generation_call(request)
    case = picture()
    trial = _request(case, case.claims[1], request.candidate, ("qwen", "qwen-planner"), "trial")
    measured = verifier.build_generation_call(trial)
    assert production.prompt_revision == measured.prompt_revision == GEN_SCOPED_REVISION
    assert production.system_text == measured.system_text
    assert production.user_text == measured.user_text
    assert production.response_schema == measured.response_schema
    assert len(production.images) == 1
    assert production.images[0].sha256 == rich.candidate.descriptor.sha256
    assert "two cups" not in production.user_text
    assert "shelf" not in production.user_text


def test_projection_refuses_unresolved_scope_multiple_counts_or_another_job():
    ledger, request, _, _ = rich_case(8, scope="unresolved")
    assert project_generation_count(ledger, request, job_id="rich") is None
    ledger, request, _, _ = rich_case(8)
    assert project_generation_count(ledger, request, job_id="other") is None
    assert (
        project_generation_count(
            ledger, request.model_copy(update={"request_id": "rich-child-c0"}), job_id="rich"
        )
        is None
    )
    assert (
        project_generation_count(
            ledger, request.model_copy(update={"ledger_sha256": "e" * 64}), job_id="rich"
        )
        is None
    )
    assert (
        project_generation_count(
            ledger, request.model_copy(update={"original_prompt": "other"}), job_id="rich"
        )
        is None
    )
    (count,) = [row for row in ledger.requirements if row.kind.value == "count"]
    two_counts = ledger.model_copy(
        update={"requirements": (*ledger.requirements, count.model_copy(update={"id": "second"}))}
    )
    request = request.model_copy(update={"ledger_sha256": two_counts.sha256})
    assert project_generation_count(two_counts, request, job_id="rich") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rows", "reference", "ordinary_count", "blind_count", "obstruction", "expected", "calls"),
    [
        (8, True, 2, 2, None, "passed_automated_checks", 1),
        (13, False, 2, 2, None, "passed_automated_checks", 1),
        (8, True, 2, 2, "requirement", "not_completed", 0),
        (8, True, 2, 2, "identity", "not_completed", 0),
        (13, False, 2, 1, None, "completed_unverified", 1),
        (13, False, 2, 2, "foreign", "completed_unverified", 1),
        (13, False, 2, 2, "foreign-candidate", "completed_unverified", 1),
        (13, False, 2, 2, "unmeasured", "completed_unverified", 0),
        (13, False, 3, 2, "unmeasured", "not_completed", 0),
        (13, False, 3, 2, "observed-unmeasured", "not_completed", 0),
        (13, False, 1, 1, None, "not_completed", 1),
        (13, False, 1, 2, None, "not_completed", 1),
        (13, False, 1, 3, None, "not_completed", 1),
        (2, False, 2, 2, "qualified-inline", "passed_automated_checks", 0),
    ],
)
async def test_rich_verdict_keeps_other_obligations_and_requires_agreement(
    rows, reference, ordinary_count, blind_count, obstruction, expected, calls
):
    ledger, request, candidate, references = rich_case(rows, with_reference=reference)
    count_index = next(index for index, row in enumerate(request.requirements) if row.count_fields)
    answers = {f"r{count_index + 1}": MISSING} if obstruction == "requirement" else None
    rich_transport = ScriptedTransport(
        per_call=lambda call: observation_reply(
            call, answers, counts={f"r{count_index}": {"counted": ordinary_count}}
        )
    )
    blind_transport = ScriptedTransport(counts={"r1": {"counted": blind_count}})
    projection_calls = []

    async def read_blind(projected, rich_request_id):
        assert rich_request_id == request.request_id
        projection_calls.append(projected)
        if obstruction == "foreign":
            projected = projected.model_copy(update={"request_id": "another-job"})
        if obstruction == "foreign-candidate":
            projected = projected.model_copy(
                update={"candidate": generation_candidate(color="blue").image}
            )
        return await real_verifier(blind_transport).verify_generation_live(projected)

    cells = frozenset(
        ("main_subject" if obstruction != "unmeasured" else "whole_scene", frozenset({"en"}), total)
        for total in (1, 2, 3)
    )
    if obstruction == "observed-unmeasured":
        cells = frozenset(cell for cell in cells if cell[2] != ordinary_count)
    qualification = QualifiedGenerationRoute(
        "a" * 64,
        "b" * 64,
        "vlm",
        "local",
        "qwen-model",
        ("qwen", "qwen-planner"),
        cells,
        "generation",
    )
    gate = GenerationCountGate(
        "qualified_route",
        "vlm",
        qualification,
        projection_qualification=qualification,
        attesting_providers=("local",),
        scoped_counts=True,
    )
    settings = GenerationAcceptanceSettings.model_validate(generation_acceptance_payload())
    kwargs = {
        "job_id": "rich",
        "original_prompt": request.original_prompt,
        "ledger": ledger,
        "candidates": (candidate,),
        "references": references,
        "cap_reasons": (),
        "settings": settings,
        "verifier": real_verifier(rich_transport),
        "judge": ScriptedJudge(
            {"ref": ("mismatch" if obstruction == "identity" else "match", "consistent")}
        ),
        "dino_client": None,
        "planner_provider_id": "qwen",
        "planner_model_id": "qwen-planner",
        "max_identity_references_per_call": 1,
        "max_identity_extra_calls": 0,
        "count_gate": gate,
        "verification_requests": {request.request_id: request},
    }
    inline = await accept_generation_candidates(**kwargs)
    assert (inline.best.status.value == "passed_automated_checks") == (
        obstruction == "qualified-inline"
    )
    result = await accept_generation_candidates(**kwargs, count_reader=read_blind)
    assert result.best.status.value == expected
    assert len(projection_calls) == calls
    assert result.best.verification == inline.best.verification
    assert bool(result.best.count_wrong) == (ordinary_count == blind_count == 1 and calls == 1)


@pytest.mark.parametrize("field", ["enabled", "max_calls_per_job", "provider_id"])
def test_generation_projection_profile_requires_all_fields(field):
    profile = {"enabled": True, "provider_id": "local", "max_calls_per_job": 1}
    assert GenerationCountProjectionSettings.model_validate(profile).enabled
    del profile[field]
    with pytest.raises(ValueError):
        GenerationCountProjectionSettings.model_validate(profile)


@pytest.mark.parametrize(
    "override", [{"enabled": False}, {"max_calls_per_job": -1}, {"provider_id": "gemini"}]
)
def test_generation_projection_profile_refuses_invalid_activation_budget_or_provider(override):
    profile = {"enabled": True, "provider_id": "claude", "max_calls_per_job": 1}
    assert GenerationCountProjectionSettings.model_validate(profile).provider_id == "claude"
    with pytest.raises(ValueError):
        GenerationCountProjectionSettings.model_validate(profile | override)


@pytest.mark.parametrize("provider", ["local", "claude", "openai"])
def test_generation_projection_profile_refuses_a_second_call(provider: str) -> None:
    profile = {"enabled": True, "provider_id": provider, "max_calls_per_job": 1}
    assert GenerationCountProjectionSettings.model_validate(profile).max_calls_per_job == 1
    with pytest.raises(ValueError, match=r"max_calls_per_job.*\n.*less than or equal to 1"):
        GenerationCountProjectionSettings.model_validate(profile | {"max_calls_per_job": 2})


def test_local_projection_requires_the_original_image_to_fit_transfer_limits():
    candidate = generation_candidate().image
    raw = managed_vision_payload()
    raw["image_transfer"]["max_transfer_bytes"] = len(candidate.data)
    assert local_count_candidate_fits(candidate, VisionSettings.model_validate(raw))
    raw["image_transfer"]["max_transfer_bytes"] -= 1
    assert not local_count_candidate_fits(candidate, VisionSettings.model_validate(raw))


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["ready", "cancelled", "stale", "expired", "resumed"])
async def test_runtime_projection_owns_one_slot_and_checks_activity_and_time(state):
    ledger, rich, _, _ = rich_case(8, with_reference=True)
    projection = project_generation_count(ledger, rich, job_id="rich")
    assert projection is not None
    transport = ScriptedTransport(counts={"r1": {"counted": 2}})
    source = LocalGenerationVerifierSource(
        real_verifier(transport),
        provider_id="local",
        model_id="qwen-model",
        attesting_providers=("local",),
    )
    settings = GenerationCountProjectionSettings.model_validate(
        {"enabled": True, "provider_id": "local", "max_calls_per_job": 1}
    )
    runtime = SimpleNamespace(
        _count_projection=settings,
        _count_projection_source=source,
        _count_projection_timeout=10.0,
        _count_projection_media=None,
        _count_projection_resumed={"rich"} if state == "resumed" else set(),
    )
    deadline = time.monotonic() + (1.0 if state == "expired" else 20.0)
    context = StageContext(
        "rich",
        SimpleNamespace(input_image=None),
        deadline,
        lambda: state == "cancelled",
        stopped=lambda: state == "stale",
    )
    record = source.new_record()

    async def read():
        return await ProductionGenerationStages._read_count_projection(
            runtime, context, record, projection.request, rich.request_id, deadline
        )

    first, second = await asyncio.gather(read(), read())
    assert sum(answer is not None for answer in (first, second)) == int(state == "ready")
    if state == "ready":
        evidence = record.as_record()["count_projection"]
        assert evidence["rich_request_id"] == rich.request_id
        assert evidence["request_id"] == projection.request.request_id
        assert evidence["verifier"]["calls_ok"] == 1
    else:
        assert record.count_projection is None
