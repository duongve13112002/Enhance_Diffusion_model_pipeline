"""Decision 789 catalogue checks with planner, audit and verifier doubles."""

from __future__ import annotations

import json
import unicodedata
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import (
    ObservationType,
    Requirement,
    RequirementKind,
    RequirementStatus,
)
from image_correction.generation_acceptance import (
    build_generation_verification_request,
    judge_candidate,
    ledger_requirements_sha256,
)
from image_correction.generation_resume import historical_ledger_sha256
from image_correction.merged_vlm_repair import repair_flag_refusal
from image_correction.observation_audit import ObservationVerdict, _requirement_payload
from image_correction.planner_schema_diagnostics import (
    classify_failed_planner_text,
    planner_field_problems_of_text,
)
from image_correction.requirement_ledger import (
    CarrierRow,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    ledger_carrier_row,
    ledger_from_planner_payload,
    negative_carrier_rows,
    negative_scope_baseline,
    repair_changes_negative_scope,
)
from image_correction.requirement_planner import _reply_negative_scopes
from image_correction.requirement_reconciliation import (
    plan_replaced_entity_ids,
    predicate_only_participants,
    replaced_entity_ids,
)
from tests.support.model_ledger_fixtures import PlanEditDouble
from tests.support.planner_payload import prompt_envelope
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    generation_candidate,
    report_for_request,
)


def entity(text, *, segment=0, **fields):
    return {"kind": "entity", "excerpt": text, "atomic": True, "segment": segment, **fields}


def dependent(text, kind, target, *participants, segment=0, **fields):
    return {
        "kind": kind,
        "excerpt": text,
        "atomic": True,
        "segment": segment,
        "depends_on": list(participants),
        "negative_target": target,
        **fields,
    }


def reply(*items, version="4"):
    return RequirementPlannerPayload.model_validate(
        {"contract_version": version, "coverage_complete": True, "requirements": items}
    )


def bind(text, payload, *, edit=False):
    return ledger_from_planner_payload(
        original=prompt_envelope(text),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=edit,
        order_verdicts=None,
    )


def folded(ledger):
    return {item.text for item in ledger.requirements if item.id in ledger.negative_carrier_ids()}


def test_c1_nfc_and_nfd_fold_same_semantic_entity():
    text = "không có nón lá"
    payload = reply(entity("nón lá"), dependent(text, "negative", 0, 0))
    first = bind(text, payload)
    second = bind(unicodedata.normalize("NFD", text), payload)
    assert first.coverage_verdict is second.coverage_verdict is CoverageVerdict.TRUSTED
    assert folded(first) == {unicodedata.normalize("NFC", value) for value in folded(second)}
    cut = bind("no a\u034f", reply(entity("a"), dependent("no a\u034f", "negative", 0, 0)))
    assert cut.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


def test_c2_repeated_target_quote_is_refused_until_disambiguated():
    text = "a blue hat and no red hat"
    exclusion = dependent("no red hat", "negative", 0, 0)
    assert bind(text, reply(entity("hat"), exclusion)).status is LedgerStatus.NEEDS_REVIEW
    assert folded(bind(text, reply(entity("red hat"), exclusion))) == {"red hat"}


@pytest.mark.parametrize(
    "target",
    [
        "Predicate",
        "predicate ",
        "\uff50\uff52\uff45\uff44\uff49\uff43\uff41\uff54\uff45",
        "pred\u0456cate",
        "0",
        True,
        0.0,
        -1,
        512,
        10**30,
    ],
)
@pytest.mark.parametrize("language", [False, True])
def test_c3_negative_target_rejects_nonexact_values(target, language):
    item = dependent("no cat", "negative", target, 0)
    if language:
        item["polarity"] = "negative"
    with pytest.raises(ValidationError):
        reply(entity("cat"), item)


@pytest.mark.parametrize(
    "text,items",
    [
        (
            "no more than two cats",
            (
                entity("cats"),
                dependent("no more than two cats", "negative", 0, 0),
                dependent("no more than two cats", "count", "none", 0),
            ),
        ),
        (
            "no cats. three cats",
            (
                entity("cats"),
                dependent("no cats", "negative", 0, 0),
                dependent("three", "count", "none", 0, segment=1),
            ),
        ),
        (
            "not without a hat",
            (
                entity("hat"),
                dependent("not without a hat", "negative", 0, 0),
                dependent("without a hat", "negative", 0, 0),
            ),
        ),
        (
            "no cats or dogs",
            (
                entity("cats"),
                entity("dogs"),
                dependent("no cats or dogs", "negative", 0, 0),
            ),
        ),
        (
            "no cats or dogs",
            (
                entity("cats"),
                entity("dogs"),
                dependent("no cats or dogs", "negative", 0, 0, 1),
            ),
        ),
    ],
    ids=["C4-count", "C5-protected", "C6-repeat-owner", "C8-orphan", "C10-context-inside"],
)
def test_ambiguous_scopes_review_without_a_fold(text, items):
    ledger = bind(text, reply(*items))
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert not folded(ledger)


def test_c7_qualified_exclusion_folds_its_exclusive_attribute():
    ledger = bind(
        "no red cats",
        reply(
            entity("cats"),
            dependent("red", "attribute", "none", 0),
            dependent("no red cats", "negative", 0, 0),
        ),
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert folded(ledger) == {"cats", "red"}


def coordinated(text="no cats or dogs"):
    return reply(
        entity("cats"),
        entity("dogs"),
        dependent(text, "negative", 0, 0),
        dependent(text, "negative", 1, 1),
    )


def test_c9_shared_clause_dedup_ids_detail_and_order():
    text = "no cats or dogs"
    payload = coordinated(text)
    permuted = reply(
        entity("dogs"),
        entity("cats"),
        dependent(text, "negative", 0, 0),
        dependent(text, "negative", 1, 1),
        dependent(text, "negative", 1, 1),
    )
    first, second = bind(text, payload), bind(text, permuted)
    assert first.requirements == second.requirements
    assert (
        len({item.id for item in first.requirements if item.kind is RequirementKind.NEGATIVE}) == 2
    )
    detail = analyse_planner_reply(prompt_envelope(text), permuted).detail
    assert detail.entity_negative_target_count == 3
    assert detail.items[-1].duplicate_of == 3
    conflict = reply(
        entity("cats"),
        dependent("no cats", "negative", 0, 0),
        dependent("no cats", "negative", "predicate", 0),
    )
    assert bind("no cats", conflict).coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("target,participants", [(1, ()), (2, (0,)), (3, (0,)), (0, (1,))])
def test_c11_invalid_target_roles_are_refused(target, participants):
    with pytest.raises(ValidationError):
        reply(
            entity("cat"),
            dependent("red", "attribute", "none", 0),
            dependent("no cat", "negative", target, *participants),
        )


def test_c12_both_lineage_holds_compare_exact_scope():
    text = "no cats or dogs"
    original = prompt_envelope(text)
    payload = coordinated(text)
    baseline = negative_scope_baseline(original, payload)
    assert not repair_changes_negative_scope(baseline, bind(text, payload).requirements)
    moved = reply(
        entity("cats"),
        entity("dogs"),
        dependent("no cats", "negative", 0, 0),
        dependent("dogs", "negative", 1, 1),
    )
    ledger = bind(text, moved)
    assert repair_changes_negative_scope(baseline, ledger.requirements)
    assert repair_flag_refusal(original, SimpleNamespace(plan=payload), ledger) == (
        "repair_changed_negative_scope"
    )


def test_c13_unreadable_reply_permits_fresh_typed_scope():
    text = "no cats or dogs"
    ledger = bind(text, coordinated())
    original = prompt_envelope(text)
    scope = _reply_negative_scopes(original, "{", 1000)
    assert scope.state == "absent"
    assert not repair_changes_negative_scope(scope, ledger.requirements)
    assert repair_flag_refusal(original, None, ledger, negative_scopes=scope) is None
    assert repair_flag_refusal(original, None, ledger) == "repair_changed_negative_scope"


def test_c14_edit_exemption_uses_the_target_and_preserves_context():
    text = "cat with removal of hat"
    payload = reply(
        entity("cat"),
        entity("hat"),
        dependent(
            "removal of hat", "negative", 1, 0, 1, requested_edit=True, change_kind="object_remove"
        ),
    )
    ledger = bind(text, payload, edit=True)
    negative = next(item for item in ledger.requirements if item.negative_target)
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if item.id == negative.id else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Visible.",
        )
        for item in ledger.requirements
    )
    edits = {negative.id}
    expected = {negative.negative_target}
    rows = [
        (ledger_carrier_row(item), verdict.status)
        for item, verdict in zip(ledger.requirements, verdicts, strict=True)
    ]
    assert replaced_entity_ids(rows, edits, edit_job=True) == expected
    assert not replaced_entity_ids(rows, edits, edit_job=False)
    plan_rows = tuple(
        Requirement.model_validate(row) for row in _requirement_payload(ledger, verdicts)
    )
    plan = SimpleNamespace(
        requirements=plan_rows, edits=[PlanEditDouble((negative.id,))], edit_job="edit-v1"
    )
    assert plan_replaced_entity_ids(plan) == expected


def test_c15_unobserved_predicate_participant_cannot_supply_add_authority():
    text = "a cat not sleeping"
    payload = reply(entity("a cat"), dependent(text, "negative", "predicate", 0))
    ledger = bind(text, payload, edit=True)
    cat = next(item for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
    assert predicate_only_participants(ledger) == {cat.id}
    assert not folded(ledger)


def test_c17_cross_segment_entity_target_is_refused():
    text = "mũ. No hat."
    ledger = bind(text, reply(entity("mũ"), dependent("No hat", "negative", 0, 0, segment=1)))
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


def test_c21_truncated_json_has_no_partial_scope():
    assert classify_failed_planner_text('{"requirements":[{"negative_target":', 1000).category == (
        "json_structure"
    )


def test_c22_missing_target_is_named_and_refused():
    raw = json.dumps(
        {
            "contract_version": "4",
            "requirements": [
                entity("cat"),
                {"kind": "negative", "excerpt": "no cat", "segment": 0, "depends_on": [0]},
            ],
        }
    )
    assert "negative_target_binding" in classify_failed_planner_text(raw, 1000).codes
    assert any(
        "requirements[1].negative_target" in issue
        for issue in planner_field_problems_of_text(raw, 1000)
    )


def test_c23_legacy_scope_keeps_positive_rows_and_stales_old_verdict_binding():
    text = "no cat"
    legacy = reply(
        entity("cat"),
        {"kind": "negative", "excerpt": text, "segment": 0, "atomic": True, "depends_on": [0]},
        version="3",
    )
    ledger = bind(text, legacy)
    raw = json.dumps({**ledger.model_dump(mode="json"), "coverage_verdict": "trusted"})
    restored = RequirementLedger.model_validate_json(raw)
    assert restored.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert restored.has_untyped_model_negative
    assert historical_ledger_sha256(raw) != restored.sha256
    assert not folded(restored) and len(restored.requirements) == 2
    current = bind(text, reply(entity("cat"), dependent(text, "negative", 0, 0)))
    assert ledger_requirements_sha256(restored) != ledger_requirements_sha256(current)


@pytest.mark.parametrize("answer", ["no - missing", "cannot tell - hidden or unclear"])
def test_c16_c24_missing_or_hidden_subject_cannot_pass(answer):
    text = "a cat not sleeping"
    ledger = bind(text, reply(entity("a cat"), dependent(text, "negative", "predicate", 0)))
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    candidate = generation_candidate(0)
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        original_prompt=text,
        references=(),
        planner_provider_id="local",
        planner_model_id="qwen-planner",
    )
    index = next(
        i for i, item in enumerate(request.requirements) if item.kind is RequirementKind.ENTITY
    )
    report = report_for_request(request, statuses={f"r{index}": answer})
    result = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=LISTED_GATE
    )
    assert not result.passed


def test_c24_one_present_target_fails_independent_shared_verdict():
    text = "no cats or dogs"
    ledger = bind(text, coordinated(text))
    candidate = generation_candidate(0)
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        original_prompt=text,
        references=(),
        planner_provider_id="local",
        planner_model_id="qwen-planner",
    )
    assert len(request.requirements) == 2
    report = report_for_request(request, statuses={"r1": "no - forbidden item present"})
    assert not judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=LISTED_GATE
    ).passed


def test_c25_digest_binds_scope_and_label_names_context_separately():
    text = "cat with no hat"
    exclusion = dependent("no hat", "negative", 1, 0, 1)
    ledger = bind(text, reply(entity("cat"), entity("hat"), exclusion))
    predicate = bind(
        text, reply(entity("cat"), entity("hat"), {**exclusion, "negative_target": "predicate"})
    )
    assert ledger_requirements_sha256(ledger) != ledger_requirements_sha256(predicate)
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=text,
        references=(),
        planner_provider_id="local",
        planner_model_id="qwen-planner",
    )
    label = next(
        item.text for item in request.requirements if item.kind is RequirementKind.NEGATIVE
    )
    target, context = label.split("Required visible context:")
    assert "Excluded entity:" in target and "(hat)" in target and "(cat)" in context


def test_c26_negative_polarity_without_negative_kind_never_seeds_fold():
    payload = reply(
        entity("cat"),
        dependent("not sleeping", "event", "none", 0, polarity="negative", negation_quote="not"),
    )
    assert not folded(bind("cat not sleeping", payload))


@given(
    width=st.integers(4, 30),
    positions=st.lists(st.integers(0, 31), max_size=8),
    ordering=st.integers(),
    outside=st.booleans(),
)
def test_fold_invariant_survives_row_permutations_and_new_predicates(
    width, positions, ordering, outside
):
    kind = RequirementKind
    target = CarrierRow("target", kind.ENTITY, 1, 2, (), False)
    host = CarrierRow("host", kind.ENTITY, width + 1, width + 2, (), False)
    exclusion = CarrierRow(
        "exclusion", kind.NEGATIVE, 0, width, ("target", "host"), False, "target"
    )
    rows = [target, host, exclusion]
    for i, start in enumerate(positions):
        dependency = "target" if i == 0 else f"dependent-{i - 1}"
        rows.append(
            CarrierRow(f"dependent-{i}", kind.ATTRIBUTE, start, start + 1, (dependency,), False)
        )
    if outside:
        rows.append(CarrierRow("keep", kind.RELATION, width, width + 3, ("target",), False))
    result = negative_carrier_rows(rows, include_edit_targets=True)
    assert not result & {"host", "exclusion"}
    for row in rows:
        if row.id in result:
            assert 0 <= row.start < row.end <= width
            assert set(row.depends_on) <= result
        elif row.kind is not kind.NEGATIVE:
            assert not set(row.depends_on) & result
    pivot = ordering % len(rows)
    reordered = [*rows[pivot:], *rows[:pivot]]
    assert negative_carrier_rows(reordered, include_edit_targets=True) == result
    predicate = CarrierRow("predicate", kind.NEGATIVE, 0, width, ("target",), False, "predicate")
    assert not negative_carrier_rows([*rows, predicate], include_edit_targets=True)
    assert not negative_carrier_rows(
        [row._replace(negative_target=None) for row in rows], include_edit_targets=True
    )
