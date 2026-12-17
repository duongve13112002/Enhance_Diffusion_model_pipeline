"""n7fix6 (R-261, R-259, decision 999): the planner prompt agrees with its validators.

Fix 1: the generation offer drops the edit vocabulary, and every illustration is a valid reply.
Fix 3: the removal-negative retag repair keeps entities and spans and never raises authority.
Fix 5: the reconciliation catch-all names the stage reason the plan carries.
The prompts here are code-owned text; no word list is read and no language gets a rule.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from typing import Any

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
from image_correction.audit_plan import AuditPlan
from image_correction.change_kinds import ChangeKind
from image_correction.language_fields import attach_language_record, ledger_count_readings
from image_correction.planner_wire_schema import (
    SOURCE_EDIT_CHANGE_KINDS,
    offered_change_kinds,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    RequirementPlannerPayload,
    admit_operation_retag,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
    operation_retag_baseline,
)
from image_correction.requirement_planner import (
    _PLANNER_GENERATION_TEXT,
    _PLANNER_V15_STRUCTURE_TEXT,
    OPERATION_RETAG_REPAIR_TEXT,
    PLANNER_ILLUSTRATIONS,
    PLANNER_V16_RETAG_REPAIR_REVISION,
    PlannerProviderKind,
    PlannerServiceDecision,
    render_requirement_planner_prompt_for_envelopes,
)
from image_correction.requirement_reconciliation import (
    EDIT_WITHOUT_VIOLATION_REASON,
    PLAN_OPEN_QUESTIONS_REASON,
    PLAN_RETRIEVAL_PENDING_REASON,
    RECOMMENDATION_CONFLICT_REASON,
    VIOLATION_WITHOUT_EDIT_REASON,
    ReconciliationOutcome,
    audit_plan_stage_reasons,
    reconcile_qwen_observations,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_ledger_fold import PHO, WRONG, _bindings, reconciliation_ledger
from tests.unit.test_planner_binding_invariants import typed_wire
from tests.unit.test_planner_contract_v3 import blocking, is_trusted
from tests.unit.test_planner_v16_binding import _v49_captured_cases, _v49_original_envelope
from tests.unit.test_requirement_planner import ScriptedProvider
from tests.unit.test_typed_negative_scope import bind

REMOVE = ChangeKind.OBJECT_REMOVE.value
REPLACE = ChangeKind.OBJECT_REPLACE.value


def _envelope(raw: str) -> Any:
    return build_prompt_envelope(
        prompt_id="n7fix6",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _render(wire: str, *, edit: bool, attempt: PlannerAttemptKind = PlannerAttemptKind.NORMAL):
    return render_requirement_planner_prompt_for_envelopes(
        _envelope("A red vase on a table, no flowers."),
        None,
        source_image=None,
        edit_instruction=edit,
        attempt=attempt,
        previous_content=None if attempt is PlannerAttemptKind.NORMAL else "{}",
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision=wire,  # type: ignore[arg-type]
    )


def _selector_limit(schema: dict[str, Any]) -> int:
    return int(schema["properties"]["source_selectors"]["maxItems"])


# ----------------------------------------------------------------------------- fix 1: the offer


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_a_generation_offer_has_no_edit_vocabulary_and_says_it_is_not_an_edit(
    wire: str, attempt: PlannerAttemptKind
) -> None:
    generation = _render(wire, edit=False, attempt=attempt)
    schema_text = json.dumps(generation.response_schema)
    for kind in SOURCE_EDIT_CHANGE_KINDS:
        assert f'"{kind.value}"' not in schema_text
    assert _selector_limit(generation.response_schema) == 0
    assert _PLANNER_GENERATION_TEXT in generation.system_text
    assert "Not an edit" in _PLANNER_GENERATION_TEXT
    # The edit-only passages are gone from a generation job and present in an edit job.
    assert "covered_by only for flagged command events" not in generation.system_text
    assert "removal/swap targets" not in generation.system_text
    assert "source_selectors: []." in generation.system_text
    assert "no X, without X, not X but Y" in _PLANNER_GENERATION_TEXT
    assert SOURCE_EDIT_CHANGE_KINDS.isdisjoint(offered_change_kinds(edit_instruction=False))


@pytest.mark.parametrize("wire", ["v15", "v16"])
def test_an_edit_offer_keeps_the_edit_vocabulary_and_never_gets_the_generation_text(
    wire: str,
) -> None:
    edit = _render(wire, edit=True)
    schema_text = json.dumps(edit.response_schema)
    assert all(f'"{kind.value}"' in schema_text for kind in SOURCE_EDIT_CHANGE_KINDS)
    assert _selector_limit(edit.response_schema) > 0
    assert _PLANNER_GENERATION_TEXT not in edit.system_text
    assert set(offered_change_kinds(edit_instruction=True)) >= SOURCE_EDIT_CHANGE_KINDS


@pytest.mark.parametrize("edit", [False, True])
def test_the_structure_text_is_the_v15_wire_only(edit: bool) -> None:
    assert _PLANNER_V15_STRUCTURE_TEXT in _render("v15", edit=edit).system_text
    assert _PLANNER_V15_STRUCTURE_TEXT not in _render("v16", edit=edit).system_text


def test_the_v16_edit_prompt_keeps_its_revision_and_the_retag_repair_has_its_own() -> None:
    assert _render("v16", edit=True).prompt_revision == "REQUIREMENT_LEDGER_V50"
    assert _render("v16", edit=False).prompt_revision == "REQUIREMENT_LEDGER_V51"
    assert PLANNER_V16_RETAG_REPAIR_REVISION == "REQUIREMENT_LEDGER_RETAG_REPAIR_V53"
    assert "disagree on whether the edit is a removal or a swap" in OPERATION_RETAG_REPAIR_TEXT


# --------------------------------------------------------------- fix 1: the illustrations replay


def _language_body(index: int) -> tuple[str, dict[str, Any]]:
    _segment, sentence, rows = PLANNER_ILLUSTRATIONS[index]
    items = [
        (excerpt, kind, None if depends is None else list(depends))
        for excerpt, kind, depends in rows
    ]
    body = typed_wire(items)
    body["language"] = ["zh" if index == 1 else "en"]
    for row, (excerpt, kind, depends) in zip(body["requirements"], rows, strict=True):
        row["polarity"] = "affirmative"
        if kind != "count":
            continue
        (target,) = depends or (0,)
        noun = rows[target][0]
        # The noun is the entity's own excerpt; the quantity is what is left of the count excerpt.
        assert excerpt.endswith(noun), excerpt
        row.update(
            count_basis="total",
            count_value=3 if index == 0 else 1,
            count_unit="single",
            count_quote=excerpt[: -len(noun)].strip(),
            count_noun_quote=noun,
        )
    return sentence, body


@pytest.mark.parametrize("index", [0, 1], ids=["vase", "cat-chair"])
def test_every_illustration_replays_as_a_valid_reply_with_a_counted_noun(index: int) -> None:
    sentence, body = _language_body(index)
    payload = RequirementPlannerPayload.model_validate(body)
    source = _envelope(sentence)
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=source,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="n7fix6",
        attempts=(),
        order_verdicts=None,
    )
    ledger = attach_language_record(ledger, payload, source, max_quote_characters=64)
    assert is_trusted(ledger)
    assert ledger.language_fields is not None
    reasons = {reason for item in ledger.language_fields.items for reason in item.reasons}
    assert not {reason for reason in reasons if reason.startswith("count_")}, reasons
    readings = ledger_count_readings(ledger)
    assert len(readings) == 1 and all(reading.noun for reading in readings.values())


@pytest.mark.parametrize("index", [0, 1], ids=["vase", "cat-chair"])
def test_no_illustration_counts_a_bare_quantifier(index: int) -> None:
    rows = PLANNER_ILLUSTRATIONS[index][2]
    for excerpt, kind, depends in rows:
        if kind == "count":
            assert depends is not None and excerpt.endswith(rows[depends[0]][0])
            assert excerpt != rows[depends[0]][0]


def test_the_negation_shape_the_generation_text_teaches_is_a_trusted_reply() -> None:
    # "No X but Y": a negative for X and Y as its own entity (the shape, not a rule per language).
    sentence = "No flowers but a red vase."
    items: list[tuple[str, str, list[int] | None]] = [
        ("flowers", "entity", None),
        ("No flowers", "negative", [0]),
        ("a red vase", "entity", None),
        ("red", "attribute", [2]),
    ]
    assert blocking(sentence, items) == []
    body = typed_wire(items)
    assert is_trusted(bind(sentence, RequirementPlannerPayload.model_validate(body)))
    negative = body["requirements"][1]
    assert negative["negative_target"] == 0
    assert negative["excerpt"].count("flowers") == 1


# --------------------------------------------------------------- fix 3: the removal-negative retag


def _vn02() -> tuple[str, str, dict[str, Any], dict[str, Any]]:
    """The captured vn-02 prompt, its conforming reply and the removal-form first reply.

    The captured reply also carries a separate refused identity row (R-259, kept refused); this
    first reply is the clean synthetic case where the removal negative's tag is the one defect.
    """

    case_id, prompt, _broken, _code, conforming, _count_review = _v49_captured_cases()[-1]
    first = copy.deepcopy(conforming)
    first["requirements"][2]["change_kind"] = REMOVE
    return case_id, prompt, first, conforming


class _Recorder(ScriptedProvider):
    def __init__(self, outputs: list[str]) -> None:
        super().__init__(PlannerProviderKind.LOCAL, list(outputs))
        self.revisions: list[str] = []

    async def complete(self, **kwargs: Any) -> Any:
        self.revisions.append(kwargs["prompt"].prompt_revision)
        return await super().complete(**kwargs)


def _plan(prompt: str, replies: list[dict[str, Any]]) -> tuple[Any, _Recorder]:
    from image_correction.requirement_planner import RequirementPlanningInvocation

    provider = _Recorder([json.dumps(reply, ensure_ascii=False) for reply in replies])
    service = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        wire_revision="v16",
        language_fields_mode="required",
        language_fields_max_quote_characters=128,
        stage_count_review=True,
    )
    result = asyncio.run(
        service.plan(
            RequirementPlanningInvocation(
                request_id="n7fix6-vn02",
                allow_cloud=False,
                original_prompt=_v49_original_envelope("n7fix6-vn02", prompt),
                enhanced_prompt=None,
                source_image=None,
                edit_instruction=True,
            )
        )
    )
    return result, provider


def _first_issue_codes(prompt: str, reply: dict[str, Any]) -> list[str]:
    analysis = analyse_planner_reply(
        _v49_original_envelope("n7fix6-codes", prompt),
        decode_planner_reply(reply, "v16"),
        edit_instruction=True,
    )
    return [issue.code for issue in analysis.detail.issues]


def test_the_removal_form_first_reply_has_exactly_the_one_attachment_conflict() -> None:
    _case, prompt, first, conforming = _vn02()
    assert _first_issue_codes(prompt, first) == ["operation_attachment_conflict"]
    assert _first_issue_codes(prompt, conforming) == []


def test_a_removal_negative_retag_is_admitted_and_bound_to_its_own_form() -> None:
    _case, prompt, first, conforming = _vn02()
    result, provider = _plan(prompt, [first, conforming])
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert provider.revisions[-1] == PLANNER_V16_RETAG_REPAIR_REVISION
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    proof = result.ledger.operation_retag
    assert proof is not None and proof.form == "removal_negative" and proof.first_item == 2
    dumped = json.loads(proof.model_dump_json())
    assert dumped["form"] == "removal_negative"


def test_a_stored_attribute_retag_proof_keeps_its_bytes_without_the_form_field() -> None:
    from tests.unit.test_operation_retag import ATTR_02, _jacket, _standalone

    ledger, _calls = _standalone(ATTR_02, _jacket(), _jacket("attribute"))
    proof = ledger.operation_retag
    assert proof is not None and proof.form == "entity_attribute"
    assert "form" not in json.loads(proof.model_dump_json())


_REFUSED_DELTAS = (
    "entity_to_remove",
    "negative_kind_other",
    "entity_kind_other",
    "dropped_row",
    "extra_row",
    "span_moved",
    "requested_edit_flipped",
    "polarity_flipped",
    "unchanged",
)


def _repaired(conforming: dict[str, Any], delta: str) -> dict[str, Any]:
    reply = copy.deepcopy(conforming)
    rows = reply["requirements"]
    if delta == "entity_to_remove":
        rows[0]["change_kind"] = REMOVE
        rows[2]["change_kind"] = REMOVE
    elif delta == "negative_kind_other":
        rows[2]["change_kind"] = "layout"
    elif delta == "entity_kind_other":
        rows[0]["change_kind"] = "layout"
    elif delta == "dropped_row":
        rows.pop(1)
    elif delta == "extra_row":
        rows.append(copy.deepcopy(rows[1]))
    elif delta == "span_moved":
        rows[2]["excerpt"] = "bàn"
    elif delta == "requested_edit_flipped":
        rows[2]["requested_edit"] = False
    elif delta == "polarity_flipped":
        rows[2]["polarity"] = "negated"
    elif delta == "unchanged":
        rows[2]["change_kind"] = REMOVE
    return reply


@pytest.mark.parametrize("delta", _REFUSED_DELTAS)
def test_a_removal_negative_repair_that_changes_anything_else_is_refused(delta: str) -> None:
    _case, prompt, first, conforming = _vn02()
    repaired = _repaired(conforming, delta)
    result, provider = _plan(prompt, [first, repaired, repaired, repaired])
    assert provider.calls[:2] == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.operation_retag is None
    assert result.ledger.coverage_verdict is not CoverageVerdict.TRUSTED


def _attempt(analysis: Any, reply: dict[str, Any]) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="test-double",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=analysis.outcome,
        response_sha256=hashlib.sha256(json.dumps(reply).encode()).hexdigest(),
        **analysis.evidence_fields(),
    )


def _admit(prompt: str, first: dict[str, Any], repaired: dict[str, Any]) -> Any:
    original = _v49_original_envelope("n7fix6-admit", prompt)
    first_payload = decode_planner_reply(first, "v16")
    first_analysis = analyse_planner_reply(original, first_payload, edit_instruction=True)
    attempts = (_attempt(first_analysis, first),)
    first_ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=first_payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen",
        attempts=attempts,
        edit_instruction=True,
        order_verdicts=None,
        analysis=first_analysis,
        stage_count_review=True,
    )
    baseline = operation_retag_baseline(first_analysis, first_ledger, attempts)
    if baseline is None:
        return None
    repaired_payload = decode_planner_reply(repaired, "v16")
    analysis = analyse_planner_reply(original, repaired_payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=repaired_payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        analysis=analysis,
        stage_count_review=True,
    )
    return admit_operation_retag(baseline, analysis, ledger)


_KINDS = tuple(kind.value for kind in ChangeKind)


def test_the_exact_removal_retag_is_admitted_at_the_graph_level() -> None:
    # Keeps the property below from passing vacuously: the exact reply is admitted.
    _case, prompt, first, conforming = _vn02()
    proof = _admit(prompt, first, conforming)
    assert proof is not None and proof.form == "removal_negative" and proof.first_item == 2


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(
    negative_kind=st.one_of(st.just(REPLACE), st.sampled_from(_KINDS)),
    entity_kind=st.one_of(st.just(REPLACE), st.sampled_from(_KINDS)),
    anchor_kind=st.one_of(st.just("layout"), st.sampled_from(_KINDS)),
    flip_requested=st.sampled_from([False, False, False, True]),
)
def test_the_removal_retag_never_gains_authority_and_never_moves_a_span(
    negative_kind: str, entity_kind: str, anchor_kind: str, flip_requested: bool
) -> None:
    _case, prompt, first, conforming = _vn02()
    repaired = copy.deepcopy(conforming)
    rows = repaired["requirements"]
    rows[2]["change_kind"] = negative_kind
    rows[0]["change_kind"] = entity_kind
    rows[1]["change_kind"] = anchor_kind
    if flip_requested:
        rows[2]["requested_edit"] = not rows[2].get("requested_edit", False)
    try:
        proof = _admit(prompt, first, repaired)
    except ValidationError:
        assume(False)
        return
    exact = (
        negative_kind == REPLACE
        and entity_kind == REPLACE
        and anchor_kind == first["requirements"][1]["change_kind"]
        and not flip_requested
    )
    assert (proof is not None) == exact
    if proof is None:
        return
    # Admitted: the only difference from the first reply is the negative's tag, and it moved
    # toward the entity's own tag (never toward more authority).
    for before, after in zip(first["requirements"], repaired["requirements"], strict=True):
        assert {k: v for k, v in before.items() if k != "change_kind"} == {
            k: v for k, v in after.items() if k != "change_kind"
        }
    assert [row["change_kind"] for row in first["requirements"]] == [
        row["change_kind"] if index != 2 else REMOVE
        for index, row in enumerate(repaired["requirements"])
    ]
    assert repaired["requirements"][2]["change_kind"] == repaired["requirements"][0]["change_kind"]


# --------------------------------------------------------------- fix 5: the reconciliation reason


def _plan_with(**fields: Any) -> AuditPlan:
    return AuditPlan.model_construct(**{"open_questions": (), "retrieval_requests": (), **fields})


def test_the_stage_reasons_of_a_plan_name_what_it_carries() -> None:
    assert audit_plan_stage_reasons(_plan_with()) == ()
    assert audit_plan_stage_reasons(_plan_with(open_questions=("which one?",))) == (
        PLAN_OPEN_QUESTIONS_REASON,
    )
    assert audit_plan_stage_reasons(_plan_with(open_questions=(EDIT_COUNT_VERDICT_REQUIRED,))) == (
        EDIT_COUNT_VERDICT_REQUIRED,
    )
    assert audit_plan_stage_reasons(_plan_with(retrieval_requests=("one",))) == (
        PLAN_RETRIEVAL_PENDING_REASON,
    )
    # The free text of an open question is never copied into a reason code.
    reasons = audit_plan_stage_reasons(_plan_with(open_questions=("a user-visible sentence",)))
    assert all("sentence" not in reason for reason in reasons)


def _conflict(
    *,
    answers: dict[tuple[str, str], Any],
    recommendation: str,
    edit_texts: tuple[tuple[str, str], ...] = (),
    stage_reasons: tuple[str, ...] = (),
) -> Any:
    ledger = reconciliation_ledger()
    report = _bindings(ledger, answers, edit_texts)
    report["recommendation"] = recommendation
    return reconcile_qwen_observations(ledger, report, stage_reasons=stage_reasons)


@pytest.mark.parametrize(
    ("answers", "recommendation", "edit_texts", "expected"),
    [
        ({PHO: WRONG}, "unchanged", (PHO,), VIOLATION_WITHOUT_EDIT_REASON),
        ({}, "edit", (), EDIT_WITHOUT_VIOLATION_REASON),
        ({}, "unchanged", (PHO,), RECOMMENDATION_CONFLICT_REASON),
    ],
    ids=["violation-no-edit", "edit-no-violation", "nothing-more-specific"],
)
def test_the_catch_all_stays_only_when_nothing_more_specific_exists(
    answers: dict[tuple[str, str], Any],
    recommendation: str,
    edit_texts: tuple[tuple[str, str], ...],
    expected: str,
) -> None:
    result = _conflict(answers=answers, recommendation=recommendation, edit_texts=edit_texts)
    assert result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert result.reason_codes == (expected,)


@pytest.mark.parametrize(
    ("answers", "recommendation", "edit_texts"),
    [({PHO: WRONG}, "unchanged", (PHO,)), ({}, "edit", ()), ({}, "unchanged", (PHO,))],
)
def test_a_stage_reason_of_the_plan_replaces_the_catch_all_and_never_the_outcome(
    answers: dict[tuple[str, str], Any],
    recommendation: str,
    edit_texts: tuple[tuple[str, str], ...],
) -> None:
    plain = _conflict(answers=answers, recommendation=recommendation, edit_texts=edit_texts)
    staged = _conflict(
        answers=answers,
        recommendation=recommendation,
        edit_texts=edit_texts,
        stage_reasons=(EDIT_COUNT_VERDICT_REQUIRED, PLAN_OPEN_QUESTIONS_REASON),
    )
    assert staged.outcome is plain.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert staged.reason_codes == (EDIT_COUNT_VERDICT_REQUIRED, PLAN_OPEN_QUESTIONS_REASON)
    assert RECOMMENDATION_CONFLICT_REASON not in staged.reason_codes
    assert staged.covered_requirement_ids == plain.covered_requirement_ids


def test_stage_reasons_change_nothing_when_the_observations_agree() -> None:
    plain = _conflict(answers={PHO: WRONG}, recommendation="edit", edit_texts=(PHO,))
    staged = _conflict(
        answers={PHO: WRONG},
        recommendation="edit",
        edit_texts=(PHO,),
        stage_reasons=(PLAN_OPEN_QUESTIONS_REASON,),
    )
    assert staged.outcome is plain.outcome is ReconciliationOutcome.EDIT
    assert staged.reason_codes == plain.reason_codes
