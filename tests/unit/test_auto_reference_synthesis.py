"""R3-A3 attempt 2: keyword decisions and pre-freeze plan synthesis (T1, T3, T7, 162b).

Plans are real ``AuditPlan`` payloads assembled by ``observation_audit.assemble_audit_plan``
from real ledgers; the placement transport is the labelled ``ScriptedPlacement`` double,
which validates a scripted reply with the real placement validator. No Qwen, knowledge
service, editor or store runs.
"""

from __future__ import annotations

import json
import string
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any, Literal, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.auto_reference_synthesis as synthesis_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    PlacementPlanData,
    Recommendation,
    RegionKind,
    RegionSelection,
    RequirementStatus,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AutoKeywordOutcome,
    AutoReferenceEvidence,
    cap_reasons_for,
)
from image_correction.auto_reference_keywords import KeywordCandidate, extract_reference_keywords
from image_correction.auto_reference_safety import free_text_is_safe
from image_correction.auto_reference_synthesis import (
    PlacementSupport,
    PlannedKeyword,
    PlannedReferences,
    SynthesisSettings,
    instruction_for,
    plan_reference_edits,
    verify_auto_plan,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.observation_audit import (
    EditProposal,
    PlacementCode,
    assemble_audit_plan,
)
from image_correction.prompts import PromptEnvelope
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.requirement_ledger import (
    LanguageCountRecord,
    RequirementKind,
    RequirementLedger,
)
from tests.support.generation_polarity import required_planner, stated_ledger
from tests.support.model_text import FIXTURE_WRITER, clear_reader, reading_job
from tests.unit.auto_reference_doubles import Ref, ScriptedPlacement, build_bundle, placement_source
from tests.unit.test_missing_object_placement import (
    ABSENT,
    BENCH,
    CAT_PROMPT,
    HIDDEN,
    LIMITS,
    MISSING,
    SAT,
    WRONG,
    add,
    approved,
    cat_ledger,
    decide,
    verdicts,
)
from tests.unit.test_missing_object_placement import (
    cat_reply as base_cat_reply,
)
from tests.unit.test_reviewed_ledger_simulation import _build as _reviewed_build
from tests.unit.test_reviewed_ledger_simulation import _envelope, _settings


def _build(original: PromptEnvelope, requirements: object) -> RequirementLedger:
    """A reviewed ledger plus a labelled planner record: every item states a plain noun phrase.

    Automatic reference authority needs a checked planner item spanning the text (decisions 576,
    589); a ledger without the record grants none, so the fixture states it per requirement.
    """

    return stated_ledger(_reviewed_build(original, requirements))


# Automatic reference authority needs a checked planner item that states a plain noun phrase
# (decisions 576, 589); a ledger without the record grants none.
LEDGER = cat_ledger(stated=True)
BENCH_ID, PARK_ID, CAT_ID, DOG_ID = (item.id for item in LEDGER.requirements)
POLICY = CorrectionPolicy.model_validate(
    {**approved().model_dump(mode="json"), "placement_approval": "review_required"}
)
CONTEXT = AuditPlanValidationContext(original_prompt=CAT_PROMPT, policy=POLICY)
BUNDLE = build_bundle([(BENCH_ID, "bench", [Ref("bench-1")]), (CAT_ID, "cat", [Ref("cat-1")])])
ON_MISMATCH = SynthesisSettings("on_vlm_mismatch", True, EditOperationKind.REPLACE, False)
REPLACE_TEXT = "Replace the a bench so that it meets the requirements listed for this change."
ADD_TEXT = "Add the a cat so that it meets the requirements listed for this change."


def _plan(
    pairs: Sequence[tuple[RequirementStatus, ObservationType]],
    proposals: dict[int, EditProposal] | None = None,
    *,
    ledger: RequirementLedger = LEDGER,
    context: AuditPlanValidationContext = CONTEXT,
) -> AuditPlan:
    return AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts(*pairs), proposals=proposals),
        context=context,
    )


UNCHANGED = _plan((SAT, SAT, SAT, ABSENT))
PARK_EDIT = _plan(
    (SAT, WRONG, SAT, ABSENT),
    {1: EditProposal("whole_image", "", EditOperationKind.GLOBAL, "Make the setting a park.")},
)
BENCH_EDIT = _plan(
    (WRONG, SAT, SAT, ABSENT),
    {
        0: EditProposal(
            "existing_object",
            "bench",
            EditOperationKind.REPLACE,
            "Fix the bench.",
            selection=RegionSelection.ONE,
        )
    },
)


def _keyword(
    keyword_id: str,
    requirement_id: str,
    verdict: str,
    *,
    query: str = "object",
    consistency: str = "consistent",
    resolution: str = "matched",
    status: str = "request",
) -> PlannedKeyword:
    return PlannedKeyword(
        candidate=KeywordCandidate(
            keyword_id,
            requirement_id,
            query,
            status,  # type: ignore[arg-type]
        ),
        resolution=resolution,
        audit_verdict=verdict,  # type: ignore[arg-type]
        consistency=consistency,  # type: ignore[arg-type]
    )


def cat_reply(**changes: Any) -> dict[str, Any]:
    """Labelled model reply: the complete ENTITY subject is preserved, including its article."""
    return base_cat_reply(**{"object": "a cat", **changes})


def _placement(
    transport: ScriptedPlacement | None = None, *, max_extra_calls: int = 1
) -> PlacementSupport:
    return PlacementSupport(
        limits=LIMITS,
        transport=transport or ScriptedPlacement(reply=cat_reply()),
        source=placement_source(),
        original_prompt=CAT_PROMPT,
        owner_run_id="job-1.auto-reference-placement",
        max_extra_calls=max_extra_calls,
        writer_provider_id="local",
    )


def _reader_for_paths(paths: tuple[str, ...]):
    """Declare reader verdicts by structured field paths, never by text."""
    reader = clear_reader()

    def judge(**kwargs):
        fields = json.loads(kwargs["user_text"])["fields"]
        by_path = {item["path"]: item["field_id"] for item in fields}
        assert set(paths) <= by_path.keys()
        return clear_reader(unsafe_field_ids=tuple(by_path[path] for path in paths)).judge(**kwargs)

    return replace(reader, judge=judge)


def _decide(
    keywords: Sequence[PlannedKeyword],
    *,
    plan: AuditPlan = UNCHANGED,
    settings: SynthesisSettings = ON_MISMATCH,
    placement: PlacementSupport | None = None,
    policy: CorrectionPolicy = POLICY,
    ledger: RequirementLedger = LEDGER,
    context: AuditPlanValidationContext = CONTEXT,
    entries: Callable[[str], bool] = lambda _requirement_id: True,
    bundle: Any = BUNDLE.bundle,
    cancelled: Callable[[], bool] = lambda: False,
    unsafe_field_paths: tuple[str, ...] = (),
) -> PlannedReferences:
    with reading_job(context.original_prompt):
        return plan_reference_edits(
            keywords,
            plan=plan,
            ledger=ledger,
            bundle=bundle,
            settings=settings,
            context=context,
            policy=policy,
            has_editor_entries=entries,
            placement=placement,
            cancelled=cancelled,
            model_text_reader=_reader_for_paths(unsafe_field_paths),
            model_writer=FIXTURE_WRITER,
        )


def _evidence(
    result: PlannedReferences,
    *,
    trigger: str = "on_vlm_mismatch",
    ledger: RequirementLedger = LEDGER,
) -> AutoReferenceEvidence:
    bundle = BUNDLE.bundle
    return AutoReferenceEvidence(
        schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
        trigger=trigger,  # type: ignore[arg-type]
        ledger_sha256=ledger.sha256,
        destination="local",
        bundle_id=bundle.bundle_id,
        bundle_sha256=bundle.bundle_sha256,
        threshold_set_digest=bundle.threshold_set_digest,
        request_sha256=bundle.request_sha256,
        keywords=result.outcomes,
        excluded=(),
        audit_calls=0,
        placement_response_sha256s=tuple(item.sha256 for item in result.placement_replies),
        plan_synthesis=result.synthesis,
        model_text_reading=result.model_text_reading,
        cap_reasons=cap_reasons_for(result.outcomes, retrieval_failure=None, excluded=()),
    )


def _outcomes(result: PlannedReferences) -> list[tuple[str, str, str | None]]:
    return [(item.decision, item.decision_reason, item.detail) for item in result.outcomes]


def _requirement(plan: AuditPlan, requirement_id: str) -> Any:
    return next(item for item in plan.requirements if item.id == requirement_id)


def _ids(ledger: RequirementLedger) -> dict[str, str]:
    """Requirement ids by text (a reviewed ledger orders requirements by span)."""

    return {item.text: item.id for item in ledger.requirements}


def _pairs(
    ledger: RequirementLedger, **overrides: tuple[RequirementStatus, ObservationType]
) -> tuple[tuple[RequirementStatus, ObservationType], ...]:
    """A met verdict per requirement (a negative one is met when not observed)."""

    return tuple(
        overrides.get(item.id, ABSENT if item.kind.value == "negative" else SAT)
        for item in ledger.requirements
    )


# T1: a present-wrong object gets one synthesized REPLACE or ATTRIBUTE edit.


def test_a_mismatch_keyword_without_an_edit_gets_one_synthesized_replace_edit_t1() -> None:
    result = _decide([_keyword("K1", BENCH_ID, "mismatch", query="bench")])
    assert _outcomes(result) == [("reference_edit", "synthesized_edit", None)]
    assert result.outcomes[0].edit_ids == ("edit_autoref_k1",)
    plan = result.plan
    assert plan.recommendation is Recommendation.EDIT
    bench = _requirement(plan, BENCH_ID)
    assert (bench.status, bench.observation_type) == (
        RequirementStatus.VIOLATED,
        ObservationType.VISIBLE,
    )
    (edit,) = plan.edits
    assert (edit.id, edit.operation, edit.requirement_ids) == (
        "edit_autoref_k1",
        EditOperationKind.REPLACE,
        (BENCH_ID,),
    )
    # T3: the system template names the article-free subject the A1 compiler uses.
    assert edit.change_instruction == REPLACE_TEXT
    # The edited object is never kept unchanged; the negative requirement never is.
    assert edit.preserve_content == ("in a park", "a cat")
    (region,) = plan.regions
    assert (region.kind, region.sam_text, region.purpose) == (
        RegionKind.EXISTING,
        "a bench",
        "Visible a bench selected for the edit.",
    )
    record = result.synthesis
    assert record is not None and result.placement_replies == ()
    assert record.base_plan_sha256 == canonical_plan_sha256(UNCHANGED)
    assert record.final_plan_sha256 == canonical_plan_sha256(plan)
    assert [item.requirement_id for item in record.requirement_restores] == [BENCH_ID]
    # The bundle validator reverses the record to the audited (receipt-bound) plan.
    assert verify_auto_plan(_evidence(result), plan) == canonical_plan_sha256(UNCHANGED)


def test_the_mismatch_operation_follows_configuration_t1() -> None:
    settings = SynthesisSettings("on_vlm_mismatch", True, EditOperationKind.ATTRIBUTE, False)
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")], settings=settings)
    (edit,) = result.plan.edits
    assert edit.operation is EditOperationKind.ATTRIBUTE
    assert edit.change_instruction == (
        "Change the a bench so that it meets the requirements listed for this change."
    )
    assert verify_auto_plan(_evidence(result), result.plan) == canonical_plan_sha256(UNCHANGED)
    with pytest.raises(ValueError, match="replace or attribute"):
        SynthesisSettings("on_vlm_mismatch", True, EditOperationKind.ADD, False)
    with pytest.raises(ValueError, match="booleans"):
        SynthesisSettings(
            "on_vlm_mismatch",
            cast(bool, 1),
            EditOperationKind.REPLACE,
            False,
        )
    with pytest.raises(ValueError, match="trigger"):
        SynthesisSettings("sometimes", True, EditOperationKind.REPLACE, False)


def test_a_planner_edit_loses_only_the_changed_texts_from_its_preservation_t1() -> None:
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")], plan=PARK_EDIT)
    edits = {edit.id: edit for edit in result.plan.edits}
    assert set(edits) == {"edit_whole_image", "edit_autoref_k1"}
    assert PARK_EDIT.edits[0].preserve_content == ("a bench", "a cat")
    assert edits["edit_whole_image"].preserve_content == ("a cat",)
    assert edits["edit_autoref_k1"].preserve_content == ("a cat",)
    # The planner instruction is not rewritten: it carries no reference.
    assert edits["edit_whole_image"].change_instruction == "Make the setting a park."
    record = result.synthesis
    assert record is not None and record.rewritten_edit_ids == ()
    assert [(item.edit_id, item.preserve_content) for item in record.edit_restores] == [
        ("edit_whole_image", ("a bench", "a cat"))
    ]
    assert verify_auto_plan(_evidence(result), result.plan) == canonical_plan_sha256(PARK_EDIT)


def test_affirmative_dependents_flip_with_their_entity_t1() -> None:
    original = _envelope("Red hat. Cat.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "hat"},
            {"segment": 0, "kind": "attribute", "excerpt": "Red", "depends_on": [0]},
            {"segment": 1, "kind": "entity", "excerpt": "Cat"},
        ],
    )
    context = AuditPlanValidationContext(original_prompt=original.raw_content, policy=POLICY)
    ids = _ids(ledger)
    hat, red = ids["hat"], ids["Red"]
    base = _plan(_pairs(ledger), ledger=ledger, context=context)
    result = _decide([_keyword("K1", hat, "mismatch")], plan=base, ledger=ledger, context=context)
    (edit,) = result.plan.edits
    assert set(edit.requirement_ids) == {hat, red} and edit.requirement_ids[0] == hat
    assert edit.change_instruction == (
        "Replace the hat so that it meets the requirements listed for this change."
    )
    assert edit.preserve_content == ("Cat",)
    assert _requirement(result.plan, red).status is RequirementStatus.VIOLATED
    evidence = _evidence(result, ledger=ledger)
    assert verify_auto_plan(evidence, result.plan) == canonical_plan_sha256(base)


def test_a_covered_edit_keeps_its_id_and_gets_the_system_instruction_t3() -> None:
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")], plan=BENCH_EDIT)
    assert _outcomes(result) == [("reference_edit", "covered_edit", None)]
    (edit,) = result.plan.edits
    assert edit.id == "edit_requirement_0" and edit.change_instruction == REPLACE_TEXT
    record = result.synthesis
    assert record is not None and record.synthesized_edits == ()
    assert record.rewritten_edit_ids == ("edit_requirement_0",)
    assert record.edit_restores[0].change_instruction == "Fix the bench."
    assert verify_auto_plan(_evidence(result), result.plan) == canonical_plan_sha256(BENCH_EDIT)


# Decision 162b: an absent object gets one ADD edit through the existing placement path.


def test_an_absent_keyword_gets_one_add_edit_from_the_placement_pipeline_162b() -> None:
    transport = ScriptedPlacement(reply=cat_reply())
    settings = SynthesisSettings("on_vlm_mismatch", False, EditOperationKind.REPLACE, True)
    result = _decide(
        [_keyword("K1", CAT_ID, "absent", query="cat")],
        settings=settings,
        placement=_placement(transport, max_extra_calls=0),
    )
    assert _outcomes(result) == [("reference_edit", "covered_edit", None)]
    assert result.plan is UNCHANGED and result.synthesis is None
    assert result.placement_proposal is not None
    plan = PlacementPlanData.validate_payload(
        result.placement_proposal.candidate_plan_payload, context=CONTEXT
    )
    cat = _requirement(plan, CAT_ID)
    assert (cat.status, cat.observation_type) == (
        RequirementStatus.VIOLATED,
        ObservationType.NOT_OBSERVED,
    )
    (edit,) = plan.edits
    assert (edit.id, edit.operation, edit.change_instruction) == (
        "edit_add_0",
        EditOperationKind.ADD,
        ADD_TEXT,
    )
    region = next(item for item in plan.regions if item.kind is RegionKind.PLACEMENT)
    assert region.id == "region_place_0_0"
    # The footprint is the validated reply's box, never one the stage invented.
    assert region.box_xyxy_norm == (0.6, 0.55, 0.8, 0.8)
    (call,) = transport.calls
    # The request policy may lower, never raise, the configured repair budget.
    assert call["extra_call_budget"] == 0
    assert call["timeout_seconds"] == LIMITS.request_timeout_seconds
    assert [image.manifest.label for image in call["images"]] == ["SOURCE"]
    assert len(result.placement_replies) == 1
    assert verify_auto_plan(_evidence(result), plan)


@pytest.mark.parametrize("trigger", ["on_vlm_mismatch", "always"])
@pytest.mark.parametrize("mismatch_flag", [True, False])
@pytest.mark.parametrize("absent_flag", [True, False])
def test_both_switches_in_both_triggers(
    trigger: str, mismatch_flag: bool, absent_flag: bool
) -> None:
    settings = SynthesisSettings(trigger, mismatch_flag, EditOperationKind.REPLACE, absent_flag)
    transport = ScriptedPlacement(reply=cat_reply())
    result = _decide(
        [_keyword("K1", BENCH_ID, "mismatch"), _keyword("K2", CAT_ID, "absent")],
        settings=settings,
        placement=_placement(transport),
    )
    expected = [
        ("reference_edit", "synthesized_edit", None)
        if mismatch_flag
        else ("text_only", "edit_unplanned", None),
        ("text_only", "placement_rejected", PlacementCode.LIMIT_EXCEEDED.value)
        if absent_flag and mismatch_flag
        else ("reference_edit", "covered_edit", None)
        if absent_flag
        else ("text_only", "edit_unplanned", None),
    ]
    assert _outcomes(result) == expected
    assert [edit.operation for edit in result.plan.edits] == [
        operation for operation, flag in ((EditOperationKind.REPLACE, mismatch_flag),) if flag
    ]
    assert len(transport.calls) == int(absent_flag and not mismatch_flag)
    if mismatch_flag:
        evidence = _evidence(result, trigger=trigger)
        assert verify_auto_plan(evidence, result.plan) == canonical_plan_sha256(UNCHANGED)
    elif not absent_flag:
        # Off: the audited plan is frozen unchanged, and the job is capped for review.
        assert result.plan is UNCHANGED and result.synthesis is None
        assert cap_reasons_for(result.outcomes, retrieval_failure=None, excluded=()) == (
            "auto_reference_edit_unplanned",
        )


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        ("on_vlm_mismatch", ("no_reference", "audit_matches", None)),
        ("always", ("reference_edit", "covered_edit", None)),
    ],
)
def test_a_matching_object_with_a_planner_edit_follows_the_trigger(
    trigger: str, expected: tuple[str, str, None]
) -> None:
    settings = SynthesisSettings(trigger, True, EditOperationKind.REPLACE, True)
    result = _decide([_keyword("K1", BENCH_ID, "matches")], plan=BENCH_EDIT, settings=settings)
    assert _outcomes(result) == [expected]
    if trigger == "always":
        assert result.plan.edits[0].change_instruction == REPLACE_TEXT
        assert verify_auto_plan(_evidence(result, trigger=trigger), result.plan)
    else:
        assert result.plan is BENCH_EDIT


# Placement refusals cap the job at NEEDS_REVIEW with the placement code (162b).

ADD_ONLY = SynthesisSettings("on_vlm_mismatch", True, EditOperationKind.REPLACE, True)


def _absent(**kwargs: Any) -> PlannedReferences:
    return _decide([_keyword("K1", CAT_ID, "absent")], settings=ADD_ONLY, **kwargs)


def _refused(result: PlannedReferences, reason: str, detail: str | None) -> None:
    assert _outcomes(result) == [("text_only", reason, detail)]
    assert result.plan is UNCHANGED and result.synthesis is None
    caps = cap_reasons_for(result.outcomes, retrieval_failure=None, excluded=())
    assert caps == (f"auto_reference_{reason}",)


def test_no_placement_path_or_permission_refuses_without_a_call_162b() -> None:
    _refused(_absent(placement=None), "placement_not_permitted", "placement_not_configured")
    transport = ScriptedPlacement(reply=cat_reply())
    unapproved = CorrectionPolicy.model_validate(
        {**POLICY.model_dump(mode="json"), "placement_approval": "approved_scope"}
    )
    _refused(
        _absent(placement=_placement(transport), policy=unapproved),
        "placement_not_permitted",
        "placement_not_permitted",
    )
    assert transport.calls == []


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        # The new box lies on the kept bench.
        (cat_reply(new_boxes=[BENCH]), PlacementCode.TOUCHES_PROTECTED),
        (cat_reply(status="unresolved", new_boxes=[]), PlacementCode.UNRESOLVED),
    ],
    ids=["covers-kept-object", "unresolved"],
)
def test_a_refused_placement_caps_and_keeps_its_reply_162b(
    reply: dict[str, Any], code: PlacementCode
) -> None:
    transport = ScriptedPlacement(reply=reply)
    result = _absent(placement=_placement(transport))
    _refused(result, "placement_rejected", code.value)
    # T9: the received reply stays evidence even though the placement was refused.
    assert len(result.placement_replies) == 1 and len(transport.calls) == 1


def test_a_placement_reply_failure_or_transport_failure_caps_162b() -> None:
    invalid = ScriptedPlacement(reply={"object": "cat"})
    result = _absent(placement=_placement(invalid))
    _refused(result, "placement_rejected", PlacementCode.RESPONSE_INVALID.value)
    assert len(result.placement_replies) == 1
    for error in (
        QwenClientError("transport_failed", "x"),
        RuntimeError("test-owned lease failure"),
    ):
        result = _absent(placement=_placement(ScriptedPlacement(error=error)))
        _refused(result, "placement_rejected", "placement_call_failed")
        assert result.placement_replies == ()


def test_one_audit_places_one_object_162b() -> None:
    both = [_keyword("K1", BENCH_ID, "absent"), _keyword("K2", CAT_ID, "absent")]
    transport = ScriptedPlacement(reply=cat_reply())
    result = _decide(both, settings=ADD_ONLY, placement=_placement(transport))
    assert (
        _outcomes(result)
        == [("text_only", "placement_rejected", PlacementCode.TARGET_AMBIGUOUS.value)] * 2
    )
    assert transport.calls == [] and result.plan is UNCHANGED


def test_cancellation_during_placement_retains_reply_but_publishes_no_proposal() -> None:
    cancelled = False
    transport = ScriptedPlacement(reply=cat_reply())

    def cancel_after_reply(**kwargs: Any) -> Any:
        nonlocal cancelled
        result = transport(**kwargs)
        cancelled = True
        return result

    from dataclasses import replace

    result = _absent(
        placement=replace(_placement(transport), transport=cancel_after_reply),
        cancelled=lambda: cancelled,
    )
    assert result.placement_proposal is None and result.plan is UNCHANGED
    assert result.outcomes[0].detail == PlacementCode.NOT_ATTEMPTED.value
    assert len(result.placement_replies) == 1


def test_a_plan_that_already_places_an_object_refuses_another_162b() -> None:

    pairs = verdicts(SAT, SAT, MISSING, ABSENT)
    proposals = {2: add("cat")}
    outcome = decide(LEDGER, pairs, proposals, base_cat_reply())
    placed = PlacementPlanData.validate_payload(
        assemble_audit_plan(ledger=LEDGER, verdicts=pairs, proposals=proposals, placements=outcome),
        context=CONTEXT,
    )
    transport = ScriptedPlacement(reply=cat_reply())
    result = _decide(
        [_keyword("K1", BENCH_ID, "absent")],
        plan=placed,
        settings=ADD_ONLY,
        placement=_placement(transport),
    )
    assert _outcomes(result) == [
        ("text_only", "placement_rejected", PlacementCode.LIMIT_EXCEEDED.value)
    ]
    assert transport.calls == [] and result.plan is placed


def test_a_ledger_that_differs_from_the_plan_refuses_placement_162b() -> None:
    # Same requirement ids and planner record, one requirement fewer than the plan's ledger: the
    # keyword is still proven, so the plan-ledger comparison is what refuses.
    other = LEDGER.model_copy(update={"requirements": LEDGER.requirements[:3]})
    result = _absent(placement=_placement(), ledger=other)
    _refused(result, "synthesis_refused", "plan_ledger_mismatch")


# Eligibility refusals (sibling sweep of the synthesis allowlist).


def test_an_unknown_or_non_entity_requirement_or_a_repeated_one_is_refused() -> None:
    _refused(_decide([_keyword("K1", "req_missing", "mismatch")]), "subject_unsupported", None)
    original = _envelope("Red hat.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "hat"},
            {"segment": 0, "kind": "attribute", "excerpt": "Red", "depends_on": [0]},
        ],
    )
    context = AuditPlanValidationContext(original_prompt=original.raw_content, policy=POLICY)
    base = _plan(_pairs(ledger), ledger=ledger, context=context)
    result = _decide(
        [_keyword("K1", _ids(ledger)["Red"], "mismatch")],
        plan=base,
        ledger=ledger,
        context=context,
    )
    assert _outcomes(result) == [("text_only", "synthesis_refused", "entity_not_in_plan")]
    result = _decide([_keyword("K1", BENCH_ID, "mismatch"), _keyword("K2", BENCH_ID, "mismatch")])
    assert _outcomes(result) == [
        ("reference_edit", "synthesized_edit", None),
        ("text_only", "synthesis_refused", "requirement_already_synthesized"),
    ]


def test_a_negative_or_unsatisfied_dependent_refuses_synthesis() -> None:
    original = _envelope("Hat, no feathers. Red cat.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Hat"},
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "no feathers",
                "depends_on": [0],
                "negative_target": "predicate",
            },
            {"segment": 1, "kind": "entity", "excerpt": "cat"},
            {"segment": 1, "kind": "attribute", "excerpt": "Red", "depends_on": [2]},
        ],
    )
    context = AuditPlanValidationContext(original_prompt=original.raw_content, policy=POLICY)
    ids = _ids(ledger)
    hat, cat, red = ids["Hat"], ids["cat"], ids["Red"]
    red_index = [item.id for item in ledger.requirements].index(red)
    base = _plan(
        _pairs(ledger, **{red: WRONG}),
        {
            red_index: EditProposal(
                "existing_object",
                "cat",
                EditOperationKind.ATTRIBUTE,
                "Make it red.",
                selection=RegionSelection.ONE,
            )
        },
        ledger=ledger,
        context=context,
    )
    result = _decide(
        [_keyword("K1", hat, "mismatch"), _keyword("K2", cat, "mismatch")],
        plan=base,
        ledger=ledger,
        context=context,
    )
    assert _outcomes(result) == [
        ("text_only", "synthesis_refused", "negative_dependent"),
        ("text_only", "synthesis_refused", "requirement_not_satisfied"),
    ]
    assert result.plan is base


def test_a_taken_identifier_refuses_synthesis() -> None:
    payload = PARK_EDIT.model_dump(mode="json")
    payload["edits"][0]["id"] = "edit_autoref_k1"
    taken = AuditPlan.validate_payload(payload, context=CONTEXT)
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")], plan=taken)
    assert _outcomes(result) == [("text_only", "synthesis_refused", "identifier_taken")]
    assert result.plan is taken


def test_a_review_plan_or_a_cancelled_stage_never_changes_the_plan() -> None:

    review = _plan((SAT, HIDDEN, SAT, ABSENT))
    assert review.recommendation is Recommendation.REVIEW
    for plan, cancelled, detail in (
        (review, lambda: False, "plan_not_editable"),
        (UNCHANGED, lambda: True, "stage_cancelled"),
    ):
        result = _decide(
            [_keyword("K1", BENCH_ID, "mismatch")],
            plan=plan,
            cancelled=cancelled,
        )
        assert _outcomes(result) == [("text_only", "synthesis_refused", detail)]
        assert result.plan is plan
    covered = _decide(
        [_keyword("K1", BENCH_ID, "mismatch")], plan=BENCH_EDIT, cancelled=lambda: True
    )
    assert _outcomes(covered) == [("text_only", "instruction_unsupported", "stage_cancelled")]


def test_an_invalid_synthesized_plan_refuses_every_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(synthesis_module, "_validated", lambda *_args: None)
    result = _decide(
        [_keyword("K1", BENCH_ID, "mismatch")],
        plan=BENCH_EDIT,
    )
    assert _outcomes(result) == [("text_only", "instruction_unsupported", "plan_invalid")]
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")])
    assert _outcomes(result) == [("text_only", "synthesis_refused", "plan_invalid")]
    assert result.plan is UNCHANGED


@pytest.mark.parametrize(
    ("keyword", "entries", "bundle", "expected"),
    [
        (_keyword("K1", BENCH_ID, "mismatch"), False, True, ("text_only", "no_editor_reference")),
        (_keyword("K1", BENCH_ID, "mismatch"), True, False, ("text_only", "no_editor_reference")),
        (
            _keyword("K1", BENCH_ID, "mismatch", consistency="contradicts"),
            True,
            True,
            ("no_reference", "reference_contradicts_prompt"),
        ),
        (
            _keyword("K1", BENCH_ID, "mismatch", consistency="unknown"),
            True,
            True,
            ("text_only", "audit_unsupported"),
        ),
        (_keyword("K1", BENCH_ID, "unsupported"), True, True, ("text_only", "audit_unsupported")),
        (_keyword("K1", BENCH_ID, "matches"), True, True, ("no_reference", "audit_matches")),
        (
            _keyword(
                "K1",
                BENCH_ID,
                "not_audited",
                consistency="not_audited",
                resolution="no_match_above_threshold",
            ),
            True,
            True,
            ("no_reference", "no_match_above_threshold"),
        ),
        (
            _keyword(
                "K1",
                BENCH_ID,
                "not_audited",
                consistency="not_audited",
                resolution="retrieval_unavailable",
            ),
            True,
            True,
            ("text_only", "retrieval_unavailable"),
        ),
        (
            _keyword(
                "K1",
                BENCH_ID,
                "not_audited",
                consistency="not_audited",
                resolution="retrieval_unavailable",
                status="query_unsupported",
            ),
            True,
            True,
            ("text_only", "query_unsupported"),
        ),
        (
            _keyword(
                "K1",
                BENCH_ID,
                "not_audited",
                consistency="not_audited",
                resolution="retrieval_unavailable",
                status="keyword_limit_exceeded",
            ),
            True,
            True,
            ("text_only", "keyword_limit_exceeded"),
        ),
    ],
    ids=[
        "no-editor-entry",
        "no-bundle",
        "contradicting-reference-t2",
        "unknown-consistency-t2",
        "audit-unsupported",
        "matches",
        "no-match",
        "retrieval-unavailable",
        "query-unsupported",
        "keyword-limit",
    ],
)
def test_the_decision_table_d13(
    keyword: PlannedKeyword, entries: bool, bundle: bool, expected: tuple[str, str]
) -> None:
    result = _decide(
        [keyword],
        entries=lambda _requirement_id: entries,
        bundle=BUNDLE.bundle if bundle else None,
    )
    assert [(item.decision, item.decision_reason) for item in result.outcomes] == [expected]
    assert result.plan is UNCHANGED and result.synthesis is None


def test_an_unsafe_subject_refuses_every_reference_edit_t3() -> None:
    original = _envelope("Photo frame. Cat.")
    stated = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Photo frame"},
            {"segment": 1, "kind": "entity", "excerpt": "Cat"},
        ],
    )
    # The planner's own statement that the first text is not a plain thing name (no word list
    # reads "photo"); the second text keeps its plain statement.
    record = stated.language_fields
    assert record is not None
    first = record.items[0].model_copy(update={"plain_noun_phrase": False})
    ledger = stated.model_copy(
        update={"language_fields": record.model_copy(update={"items": (first, *record.items[1:])})}
    )
    context = AuditPlanValidationContext(original_prompt=original.raw_content, policy=POLICY)
    frame = _ids(ledger)["Photo frame"]
    base = _plan(_pairs(ledger), ledger=ledger, context=context)
    result = _decide([_keyword("K1", frame, "mismatch")], plan=base, ledger=ledger, context=context)
    assert _outcomes(result) == [("text_only", "subject_unsupported", None)]
    assert result.plan is base


@pytest.mark.parametrize(
    ("instruction", "purpose"),
    [
        # Explicit model labels: code does not classify these natural-language strings.
        ("Match the colour of image 2.", None),
        ("Copy İMAGE 2 exactly.", None),
        ("Make the setting a park.", "The area shown in picture 3."),
        ("as in the second picture", None),
        ("第二張圖一樣", None),
        ("use all images except the last one", None),
    ],
)
def test_plan_text_naming_an_image_refuses_every_reference_edit_i3(
    instruction: str, purpose: str | None
) -> None:
    payload = PARK_EDIT.model_dump(mode="json")
    payload["edits"][0]["change_instruction"] = instruction
    if purpose is not None:
        payload["regions"][0]["purpose"] = purpose
    plan = AuditPlan.validate_payload(payload, context=CONTEXT)
    keywords = [_keyword("K1", BENCH_ID, "mismatch"), _keyword("K2", CAT_ID, "mismatch")]
    result = _decide(
        keywords,
        plan=plan,
        unsafe_field_paths=(
            "regions[0].purpose" if purpose is not None else "edits[0].change_instruction",
        ),
    )
    assert (
        _outcomes(result) == [("text_only", "prompt_names_image", "model_text_reader_unbound")] * 2
    )
    assert result.plan is plan and result.synthesis is None
    assert cap_reasons_for(result.outcomes, retrieval_failure=None, excluded=()) == (
        "auto_reference_prompt_names_image",
    )


# T3 at the plan level: any doubt in an editor-bound text keeps every reference out.

_PLAIN_WORDS = ("make", "the", "setting", "a", "green", "park", "with", "trees", "bright")
_REFERENCE_LIKE_WORDS = ("2", "two", "image", "photo", "second", "left", "ii", "二", "picture")


@given(
    words=st.lists(st.sampled_from(_PLAIN_WORDS + _REFERENCE_LIKE_WORDS), min_size=1, max_size=8),
    casing=st.sampled_from(("lower", "title", "upper")),
    reader_mentions_reference=st.booleans(),
)
def test_a_planner_text_with_any_doubt_keeps_every_reference_out_property(
    words: list[str], casing: str, reader_mentions_reference: bool
) -> None:
    sentence = " ".join(words) + "."
    instruction = {
        "lower": sentence,
        "title": sentence[:1].upper() + sentence[1:],
        "upper": sentence.upper(),
    }[casing]
    plan = _plan(
        (SAT, WRONG, SAT, ABSENT),
        {1: EditProposal("whole_image", "", EditOperationKind.GLOBAL, instruction)},
    )
    # Shape never supplies the semantic answer: the explicit reader label controls it.
    assert free_text_is_safe(instruction)
    result = _decide(
        [_keyword("K1", BENCH_ID, "mismatch")],
        plan=plan,
        unsafe_field_paths=("edits[0].change_instruction",) if reader_mentions_reference else (),
    )
    if not reader_mentions_reference:
        assert _outcomes(result)[0][:2] == ("reference_edit", "synthesized_edit")
        assert verify_auto_plan(_evidence(result), result.plan) == canonical_plan_sha256(plan)
    else:
        assert _outcomes(result) == [
            ("text_only", "prompt_names_image", "model_text_reader_unbound")
        ]
        assert result.plan is plan and result.synthesis is None


# I2: negated, removed and count-untrusted ENTITY requirements never reach synthesis.


def _hat_dog() -> tuple[PromptEnvelope, RequirementLedger]:
    original = _envelope("Hat. No dog.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Hat"},
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": "No dog",
                "depends_on": [2],
                "negative_target": 2,
            },
            {"segment": 1, "kind": "entity", "excerpt": "dog"},
        ],
    )
    entities = tuple(item for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
    return original, stated_ledger(ledger, negative_ids=(entities[1].id,))


def _hat_cats() -> tuple[PromptEnvelope, RequirementLedger]:
    original = _envelope("Hat. 0 cats.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Hat"},
            {"segment": 1, "kind": "entity", "excerpt": "cats"},
            {"segment": 1, "kind": "count", "excerpt": "0 cats", "depends_on": [1]},
        ],
    )
    record = ledger.language_fields
    assert record is not None
    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    reading = LanguageCountRecord(
        basis="total",
        value=0,
        unit="single",
        digit_bound=False,
        noun_quote="cats",
        start=count.source.start,
        end=count.source.end,
    )
    items = tuple(
        item.model_copy(update={"count": reading})
        if (item.start, item.end) == (count.source.start, count.source.end)
        else item
        for item in record.items
    )
    return original, ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": items})}
    )


def _hat_cat_removed() -> tuple[PromptEnvelope, RequirementLedger]:
    original = _envelope("Hat. Cat.")
    return original, _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Hat"},
            {"segment": 1, "kind": "entity", "excerpt": "Cat"},
        ],
    )


_SCENARIOS: dict[str, tuple[Callable[[], tuple[PromptEnvelope, RequirementLedger]], str]] = {
    "negated": (_hat_dog, "negated"),
    "count-zero": (_hat_cats, "count_zero"),
    "removed": (_hat_cat_removed, "removed"),
}


@pytest.mark.parametrize("scenario", sorted(_SCENARIOS))
@pytest.mark.parametrize("trigger", ["on_vlm_mismatch", "always"])
@pytest.mark.parametrize("verdict", ["mismatch", "absent"])
def test_excluded_requirements_are_never_synthesized(
    scenario: str, trigger: str, verdict: Literal["mismatch", "absent"]
) -> None:
    build, reason = _SCENARIOS[scenario]
    original, ledger = build()
    context = AuditPlanValidationContext(original_prompt=original.raw_content, policy=POLICY)
    ids = _ids(ledger)
    if scenario == "removed":
        excluded_id = ids["Cat"]
        index = [item.id for item in ledger.requirements].index(excluded_id)
        plan = _plan(
            _pairs(ledger, **{excluded_id: WRONG}),
            {
                index: EditProposal(
                    "existing_object",
                    "cat",
                    EditOperationKind.REMOVE,
                    "Remove it.",
                    selection=RegionSelection.ONE,
                )
            },
            ledger=ledger,
            context=context,
        )
    else:
        plan = _plan(_pairs(ledger), ledger=ledger, context=context)
        excluded_id = ids["dog" if scenario == "negated" else "cats"]
    extraction = extract_reference_keywords(
        ledger,
        plan,
        original=original,
        planner_settings=required_planner(_settings()),
        max_keywords=8,
    )
    # The fixture declares its planner identity, per-item polarity and count reading explicitly.
    # The excluded requirement keeps its own reason and never becomes a candidate.
    assert (excluded_id, reason) in [
        (item.requirement_id, item.reason) for item in extraction.excluded
    ]
    assert excluded_id not in {item.requirement_id for item in extraction.candidates}
    keywords = [
        PlannedKeyword(
            candidate=item, resolution="matched", audit_verdict=verdict, consistency="consistent"
        )
        for item in extraction.candidates
    ]
    # Both switches on; the placement double refuses, so an ADD attempt is still capped.
    settings = SynthesisSettings(trigger, True, EditOperationKind.REPLACE, True)
    result = _decide(
        keywords,
        plan=plan,
        settings=settings,
        ledger=ledger,
        context=context,
        placement=_placement(ScriptedPlacement(error=RuntimeError("refused"))),
    )
    assert excluded_id not in {item.requirement_id for item in result.outcomes}
    record = result.synthesis
    synthesized = () if record is None else record.synthesized_edits
    assert all(excluded_id not in item.requirement_ids for item in synthesized)
    flipped = () if record is None else record.requirement_restores
    assert all(item.requirement_id != excluded_id for item in flipped)


# T7: a forged binding is refused when the bundle is validated.


def _with_keyword(evidence: AutoReferenceEvidence, **changes: Any) -> AutoReferenceEvidence:
    keyword = evidence.keywords[0].model_copy(update=changes)
    payload = evidence.model_dump(mode="python")
    payload["keywords"] = [AutoKeywordOutcome.model_validate(keyword.model_dump()).model_dump()]
    return AutoReferenceEvidence.model_validate(payload)


def test_a_keyword_bound_to_a_remove_edit_is_refused_t7() -> None:
    original, ledger = _hat_cat_removed()
    context = AuditPlanValidationContext(original_prompt=original.raw_content, policy=POLICY)
    cat = _ids(ledger)["Cat"]
    index = [item.id for item in ledger.requirements].index(cat)
    removing = _plan(
        _pairs(ledger, **{cat: WRONG}),
        {
            index: EditProposal(
                "existing_object",
                "cat",
                EditOperationKind.REMOVE,
                "Remove the cat.",
                selection=RegionSelection.ONE,
            )
        },
        ledger=ledger,
        context=context,
    )
    (edit,) = removing.edits
    forged = AutoReferenceEvidence(
        schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
        trigger="always",
        ledger_sha256=ledger.sha256,
        destination="local",
        bundle_id=BUNDLE.bundle.bundle_id,
        bundle_sha256=BUNDLE.bundle.bundle_sha256,
        threshold_set_digest=BUNDLE.bundle.threshold_set_digest,
        request_sha256=BUNDLE.bundle.request_sha256,
        keywords=(
            AutoKeywordOutcome(
                keyword_id="K1",
                requirement_id=cat,
                query="cat",
                resolution="matched",
                audit_verdict="mismatch",
                reference_consistency="consistent",
                decision="reference_edit",
                decision_reason="covered_edit",
                edit_ids=(edit.id,),
            ),
        ),
        excluded=(),
        audit_calls=0,
        cap_reasons=(),
    )
    with pytest.raises(ValueError, match="operation its decision forbids"):
        verify_auto_plan(forged, removing)
    # The review-bundle validator wraps every binding failure in one refusal.
    from image_correction.correction_gate import _validate_auto_reference_binding

    with pytest.raises(ValueError, match="automatic reference edit binding is invalid"):
        _validate_auto_reference_binding(forged, ledger, removing)
    with pytest.raises(ValueError, match="another ledger"):
        _validate_auto_reference_binding(forged, LEDGER, removing)
    # A keyword moved onto another object no longer names its edit.
    hat = _ids(ledger)["Hat"]
    moved = forged.model_copy(
        update={"keywords": (forged.keywords[0].model_copy(update={"requirement_id": hat}),)}
    )
    with pytest.raises(ValueError, match="edit binding is invalid") as caught:
        _validate_auto_reference_binding(moved, ledger, removing)
    assert "names no edit of its keyword" in str(caught.value.__cause__)
    with pytest.raises(ValueError, match="ENTITY requirements"):
        _validate_auto_reference_binding(
            forged.model_copy(
                update={
                    "keywords": (
                        forged.keywords[0].model_copy(update={"requirement_id": "req_other"}),
                    )
                }
            ),
            ledger,
            removing,
        )


def test_forged_synthesis_records_and_plans_are_refused_t7() -> None:
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")], plan=PARK_EDIT)
    evidence = _evidence(result)
    plan = result.plan
    assert verify_auto_plan(evidence, plan) == canonical_plan_sha256(PARK_EDIT)
    record = evidence.plan_synthesis
    assert record is not None

    def forged_record(**changes: Any) -> AutoReferenceEvidence:
        payload = evidence.model_dump(mode="python")
        payload["plan_synthesis"] = record.model_copy(update=changes).model_dump()
        return AutoReferenceEvidence.model_validate(payload)

    def forged_plan(mutate: Callable[[dict[str, Any]], None]) -> AuditPlan:
        payload = plan.model_dump(mode="json")
        mutate(payload)
        return AuditPlan.validate_payload(payload, context=CONTEXT)

    cases: list[tuple[AutoReferenceEvidence, AuditPlan, str]] = [
        (forged_record(base_plan_sha256="0" * 64), plan, "reverse to the audited plan"),
        (forged_record(final_plan_sha256="0" * 64), plan, "differs from its record"),
    ]

    def wider(payload: dict[str, Any]) -> None:
        synthesized = next(e for e in payload["edits"] if e["id"] == "edit_autoref_k1")
        synthesized["change_instruction"] = "Replace the bench and the cat."

    def keep_bench(payload: dict[str, Any]) -> None:
        planner = next(e for e in payload["edits"] if e["id"] == "edit_whole_image")
        planner["preserve_content"] = ["a bench", "a cat"]
        bench = next(item["id"] for item in payload["requirements"] if item["text"] == "a bench")
        planner["preserve_requirement_ids"] = [[bench], *planner["preserve_requirement_ids"]]

    def relabel_region(payload: dict[str, Any]) -> None:
        region = next(r for r in payload["regions"] if r["id"] == "region_autoref_k1")
        region["sam_text"] = "cat"

    for mutate, message in (
        (wider, "differs from its system template"),
        (keep_bench, "preservation list differs"),
        (relabel_region, "lost its system shape"),
    ):
        tampered = forged_plan(mutate)
        payload = evidence.model_dump(mode="python")
        payload["plan_synthesis"] = record.model_copy(
            update={"final_plan_sha256": canonical_plan_sha256(tampered)}
        ).model_dump()
        cases.append((AutoReferenceEvidence.model_validate(payload), tampered, message))
    for forged, forged_plan_value, message in cases:
        with pytest.raises(ValueError, match=message):
            verify_auto_plan(forged, forged_plan_value)


def test_an_unrecorded_instruction_rewrite_is_refused_t3() -> None:
    result = _decide([_keyword("K1", BENCH_ID, "mismatch")], plan=BENCH_EDIT)
    evidence = _evidence(result)
    # The planner text with no synthesis record: the frozen plan is taken as audited,
    # and its reference edit carries a free-text instruction instead of the template.
    without_record = evidence.model_copy(update={"plan_synthesis": None})
    with pytest.raises(ValueError, match="not system-safe"):
        verify_auto_plan(without_record, BENCH_EDIT)
    assert verify_auto_plan(evidence, result.plan) == canonical_plan_sha256(BENCH_EDIT)


def test_instruction_templates_preserve_the_complete_model_subject() -> None:
    for operation, verb in (
        (EditOperationKind.REPLACE, "Replace"),
        (EditOperationKind.ATTRIBUTE, "Change"),
        (EditOperationKind.ADD, "Add"),
    ):
        for subject, noun in (
            ("a cat", "a cat"),
            ("An owl", "An owl"),
            ("the hat", "the hat"),
            ("hat", "hat"),
            ("B52", "B52"),
            ("東京 101", "東京 101"),
        ):
            text = instruction_for(operation, subject)
            assert text.startswith(f"{verb} the {noun} so that")
            assert text == synthesis_module.INSTRUCTION_TEMPLATES[operation].format(subject=noun)
    assert set(string.digits).isdisjoint("".join(synthesis_module.INSTRUCTION_TEMPLATES.values()))


def test_a_placement_reply_double_is_bound_by_its_digest() -> None:
    result = _absent(placement=_placement())
    (reply,) = result.placement_replies
    assert isinstance(reply, OwnedRawResponse) and reply.stage == "placement"
    assert _evidence(result).placement_response_sha256s == (reply.sha256,)
    assert result.placement_proposal is not None
    assert result.placement_proposal.placement_reply_payloads


def test_absent_proposal_never_changes_the_receipt_bound_observation_plan() -> None:
    result = _absent(placement=_placement())
    assert result.plan is UNCHANGED and result.synthesis is None
    assert result.placement_proposal is not None
    assert canonical_plan_sha256(result.plan) == canonical_plan_sha256(UNCHANGED)
