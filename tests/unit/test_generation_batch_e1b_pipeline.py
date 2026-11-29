"""R3 batch E1b through the pipeline (labelled doubles, no model): the edit flow's acceptance
references, the place label under negation and concept kinds, and a resume with a changed
user-reference plan.

Fail-closed invariants: the edit flow's acceptance judges the same retrieved references as
generation acceptance (never fewer, never a user's own); a landmark the prompt denies, or whose
negative scope is unproven, never removes the place label; a stored user-reference send plan
that no longer re-derives ends the resumed job before any generator call.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from image_correction.config import GenerationPlaceIdentitySettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationSubmission, PlanOutcome
from image_correction.generation_retrieval import build_generation_keyword_set
from image_correction.references import BindingStrength, ConceptKind, ReferenceRole
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_pipeline_doubles import ScriptedStages
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    USER,
    edit_settings,
    finish,
    image,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_failures import dated
from tests.unit.test_generation_pipeline_runtime import JOB
from tests.unit.test_generation_pipeline_runtime import context as runtime_context
from tests.unit.test_generation_pipeline_runtime import stages as runtime_stages
from tests.unit.test_generation_reference_send import (
    _family_clone,
    _resume_setup,
    send_settings,
)
from tests.unit.test_generation_resume_pipeline import DATED, crash, job_of, restart
from tests.unit.test_generation_retrieval import (
    PLANNER,
    Service,
    _client,
    _tags,
    retrieval_settings,
)
from tests.unit.test_generation_retrieval_attacks import _prose

State = GenerationJobState
IDENTITY_TEXT = "Nike cap"
STREET = "A street at the harbor without Landmark 81"
STREET_ITEMS = (
    ("entity", "A street at the harbor", None),
    ("negative", "without Landmark 81", [2]),
    ("entity", "Landmark 81", None),
)
# The negative excludes the landmark entity it contains (item 2); the street stays mandatory.
STREET_TARGETS: dict[int, int | str] = {1: 2}
NIKE = [("entity", "cap", None), ("identity", "Nike", [0])]
NAMED = "A street at the harbor, Landmark 81"
NAMED_ITEMS = (("entity", "A street at the harbor", None), ("entity", "Landmark 81", None))
GUIDE = {"role": ReferenceRole.PLACEMENT_GUIDE, "strength": BindingStrength.SHOULD_GUIDE}


# --- item 2: the edit flow's acceptance gets the retrieved references ---------------------------


def edit_with_identity(references: bool, tmp_path: Path) -> Any:
    base = edit_settings()
    settings = base.model_copy(update={"retrieval": retrieval_settings()})
    original, ledger = _prose(IDENTITY_TEXT, NIKE)
    keyword_set = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=settings.retrieval
    )
    entity = next(item.requirement_id for item in keyword_set.keywords)
    knowledge = Service({entity: [Ref("cap-1")]} if references else {entity: []})
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(knowledge))
    stages.reference_family = "qwen_image"
    stages.plan_text = IDENTITY_TEXT
    stages.plan_override = PlanOutcome(ledger, keyword_set, "qwen", "qwen-planner")
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    return service, stages, corrector


@pytest.mark.asyncio
async def test_the_edit_flow_acceptance_judges_the_retrieved_reference(tmp_path: Path) -> None:
    service, stages, corrector = edit_with_identity(True, tmp_path)
    job = await finish(
        service, GenerationSubmission(IDENTITY_TEXT, n=1, input_image=image(INPUT)), (INPUT,)
    )
    assert stages.calls.get("generate_args") is None and len(corrector.calls) == 1
    assert "identity_unreferenced" not in job.record["caps"], job.record
    assert job.record["acceptance_references"] == {"source": "retrieved", "count": 1}
    judged = stages.calls["accept_args"][0]["references"]
    assert len(judged) == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_the_edit_flow_without_a_retrieved_reference_keeps_the_identity_cap(
    tmp_path: Path,
) -> None:
    service, stages, _corrector = edit_with_identity(False, tmp_path)
    job = await finish(
        service, GenerationSubmission(IDENTITY_TEXT, n=1, input_image=image(INPUT)), (INPUT,)
    )
    assert "identity_unreferenced" in job.record["caps"]
    assert "acceptance_references" not in job.record
    assert stages.calls["accept_args"][0]["references"] == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_the_generation_flow_still_judges_only_the_sent_references(tmp_path: Path) -> None:
    service, stages, _corrector = edit_with_identity(True, tmp_path)
    job = await finish(service, GenerationSubmission(IDENTITY_TEXT, n=1))
    assert "acceptance_references" not in job.record
    assert "identity_unreferenced" not in job.record["caps"]
    sent = stages.calls["generate_args"][0][2]
    assert len(stages.calls["accept_args"][0]["references"]) == len(sent) == 1
    await service.aclose()


# --- items 4 and 5: the place label under negation and concept kinds -----------------------------


class PlaceStages(ScriptedStages):
    """Expose a fixture setup failure before testing the place annotation."""

    def retrieve(self, *args, **kwargs):
        try:
            outcome = super().retrieve(*args, **kwargs)
            context, plan = args
            assert (
                outcome.bundle.job_id,
                outcome.bundle.original_prompt_sha256,
                outcome.bundle.ledger_sha256,
            ) == (
                context.job_id,
                plan.ledger.original_prompt_sha256,
                plan.keyword_set.ledger_sha256,
            )
            assert outcome.bundle.retrieval_failure is None, (
                outcome.bundle.retrieval_failure,
                outcome.bundle.cap_reasons,
            )
            return outcome
        except Exception as error:
            self.fixture_retrieval_errors.append((type(error).__name__, str(error)))
            raise


def place_job(
    text: str,
    items: Any,
    *,
    kind: str | None = None,
    place: dict[str, Any] | None = None,
    denied: Any = "ledger",
    negation_quotes: dict[int, str] | None = None,
    negative_targets: dict[int, int | str] | None = None,
):
    base = edit_settings()
    configured = {
        "mode": "label",
        "reference_roles": (ReferenceRole.PLACEMENT_GUIDE,),
        **(place or {}),
    }
    settings = base.model_copy(
        update={
            "retrieval": retrieval_settings(),
            "place_identity": GenerationPlaceIdentitySettings.model_validate(configured),
        }
    )
    original, ledger = _prose(
        text, items, negation_quotes=negation_quotes, negative_targets=negative_targets
    )
    keyword_set = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=settings.retrieval
    )
    entity = keyword_set.keywords[0].requirement_id
    knowledge = Service({entity: [Ref("place-1", raw=0.9, concept_kind=kind, **GUIDE)]})
    stages = PlaceStages(settings, retrieval_client_factory=lambda: _client(knowledge))
    stages.fixture_retrieval_errors = []
    stages.reference_family = "qwen_image"
    stages.plan_text = text
    stages.denied = denied
    stages.plan_override = PlanOutcome(ledger, keyword_set, "qwen", "qwen-planner")
    return settings, stages


async def run_place(tmp_path: Path, text: str, items: Any, **fields: Any) -> Any:
    settings, stages = place_job(text, items, **fields)
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector())
    job = await finish(service, GenerationSubmission(text, n=1))
    await service.aclose()
    assert stages.fixture_retrieval_errors == []
    assert job.record.get("retrieval", {}).get("status") != "unavailable", (
        job.record.get("retrieval"),
        stages.calls,
    )
    return job


@pytest.mark.asyncio
async def test_a_landmark_in_a_negative_requirement_is_not_named(tmp_path: Path) -> None:
    job = await run_place(
        tmp_path,
        STREET,
        STREET_ITEMS,
        negation_quotes={1: "without Landmark 81"},
        negative_targets=STREET_TARGETS,
    )
    document = job.record["place_identity"]
    assert document["label"] == "place_identity_unverified", job.record
    assert (document["landmarks_named"], document["landmarks_denied"]) == (0, 0)
    assert document["reading_status"] == "unverified"
    assert "place_identity_unverified" in job.record["labels"]


@pytest.mark.asyncio
async def test_a_raw_landmark_name_cannot_replace_a_missing_model_field(tmp_path: Path) -> None:
    job = await run_place(tmp_path, NAMED, NAMED_ITEMS)
    assert job.record.get("retrieval", {}).get("status") != "unavailable", job.record.get(
        "retrieval"
    )
    assert "place_identity" in job.record, job.record
    document = job.record["place_identity"]
    assert document["label"] == "place_identity_unverified" and document["named_by"] is None
    assert "place_identity_unverified" in job.record["caps"]


@pytest.mark.asyncio
async def test_an_unproven_negative_scope_keeps_the_label_on_a_mentioned_landmark(
    tmp_path: Path,
) -> None:
    job = await run_place(tmp_path, NAMED, NAMED_ITEMS, denied=None)
    document = job.record["place_identity"]
    assert document["label"] == "place_identity_unverified"
    assert (document["landmarks_named"], document["landmarks_denied"]) == (0, 0)


@pytest.mark.asyncio
async def test_the_stage_is_asked_for_denied_texts_only_when_a_landmark_is_mentioned(
    tmp_path: Path,
) -> None:
    asked: list[str] = []
    settings, stages = place_job("A quiet street", (("entity", "A quiet street", None),))
    original = stages.denied_texts
    stages.denied_texts = (  # type: ignore[method-assign]
        lambda context, plan: asked.append("x") or original(context, plan)
    )
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector())
    job = await finish(service, GenerationSubmission("A quiet street", n=1))
    assert asked == [] and job.record["place_identity"]["label"] == "place_identity_unverified"
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "label", "named_by"),
    [
        ("landmark", "place_identity_unverified", None),
        ("place", "place_identity_unverified", None),
        (None, "place_identity_unverified", None),
    ],
    ids=["landmark-kind", "place-kind", "no-kind"],
)
async def test_reference_kind_cannot_supply_missing_model_identity(
    tmp_path: Path, kind: str | None, label: str | None, named_by: str | None
) -> None:
    job = await run_place(
        tmp_path,
        "A quiet street",
        (("entity", "A quiet street", None),),
        kind=kind,
        place={
            "place_kinds": (ConceptKind.PLACE,),
            "landmark_kinds": (ConceptKind.LANDMARK,),
        },
    )
    document = job.record["place_identity"]
    assert (document["label"], document["named_by"]) == (label, named_by), job.record


@pytest.mark.asyncio
async def test_a_kind_alone_makes_a_place_reference_without_a_configured_role(
    tmp_path: Path,
) -> None:
    settings, stages = place_job(
        "A quiet street",
        (("entity", "A quiet street", None),),
        kind="place",
        place={"reference_roles": (), "place_kinds": (ConceptKind.PLACE,)},
    )
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector())
    job = await finish(service, GenerationSubmission("A quiet street", n=1))
    assert job.record["place_identity"]["reference_asset_ids"]
    await service.aclose()


# --- item 6: a resume with a changed user-reference plan ------------------------------------------


async def crashed_with_user_reference(tmp_path: Path) -> tuple[Any, Any, ScriptedStages]:
    settings, stages, _sizes = _resume_setup("qwen_image")
    original, ledger = _tags(stages.plan_text)
    keywords = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=settings.retrieval
    )
    assert keywords.requested and keywords.failure is None
    stages.plan_override = PlanOutcome(ledger, keywords, "qwen", "qwen-planner")
    submission = GenerationSubmission(
        stages.plan_text, n=4, seed=7, user_references=(image(USER, "mine"),)
    )
    crashed = await crash(
        tmp_path,
        at="generate2",
        settings=settings,
        stages=stages,
        submission=submission,
        images=(USER,),
        service_kwargs=DATED,
    )
    return crashed, settings, stages


@pytest.mark.asyncio
async def test_a_resume_whose_user_reference_plan_changed_ends_before_any_generator_call(
    tmp_path: Path,
) -> None:
    crashed, settings, stages = await crashed_with_user_reference(tmp_path)
    stored = job_of(crashed).record["reference_send"]
    assert stored["sent"][0]["reference_asset_id"].startswith("user-ref-")
    changed = settings.model_copy(update={"reference_send": send_settings(max_pixels=262_144)})
    again = _family_clone(stages, changed, "qwen_image")
    crashed.settings = changed
    service, _second, _recovered = await restart(crashed, tmp_path, stages=again, **DATED)
    job = job_of(crashed)
    assert job.state is State.FAILED and job.reason_code == "reference_send_changed", job.record
    assert "generate_call" not in again.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resume_with_the_same_user_reference_plan_sends_the_same_bytes(
    tmp_path: Path,
) -> None:
    crashed, settings, stages = await crashed_with_user_reference(tmp_path)
    first_sent = stages.calls["generate_args"][0][2]
    again = _family_clone(stages, settings, "qwen_image")
    service, second, _recovered = await restart(crashed, tmp_path, stages=again, **DATED)
    assert job_of(crashed).state in (State.COMPLETED, State.COMPLETED_UNVERIFIED)
    assert second.calls["generate_args"][0][2] == first_sent and first_sent[0] == USER
    await service.aclose()


# --- the production stage answers with what the ORIGINAL prompt denies ---------------------------


def runtime_plan(
    text: str,
    items: Any,
    *,
    negation_quotes: dict[int, str] | None = None,
    negative_targets: dict[int, int | str] | None = None,
) -> Any:
    from image_correction.generation_retrieval import original_prompt_envelope

    prompt_id = original_prompt_envelope(JOB, text).prompt_id
    _original, ledger = _prose(
        text,
        items,
        prompt_id=prompt_id,
        negation_quotes=negation_quotes,
        negative_targets=negative_targets,
    )
    return PlanOutcome(ledger, None, "qwen", "qwen-planner")


def test_the_production_stage_returns_the_denied_texts_of_the_original_prompt() -> None:
    built, _text, _reference = runtime_stages()
    plan = runtime_plan(
        STREET,
        STREET_ITEMS,
        negation_quotes={1: "without Landmark 81"},
        negative_targets=STREET_TARGETS,
    )
    denied = built.denied_texts(runtime_context(STREET), plan)
    assert denied is not None and any("Landmark 81" in item for item in denied)
    assert not any(item == "A street at the harbor" for item in denied)


def test_the_production_stage_returns_none_when_the_negative_scope_is_unproven() -> None:
    built, _text, _reference = runtime_stages()
    plan = runtime_plan(
        STREET,
        STREET_ITEMS,
        negation_quotes={1: "without Landmark 81"},
        negative_targets=STREET_TARGETS,
    )
    # The ledger is bound to another prompt than the one asked about: nothing is proven.
    assert built.denied_texts(runtime_context("A different prompt entirely"), plan) is None
