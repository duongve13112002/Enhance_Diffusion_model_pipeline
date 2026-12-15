"""Qwen observation binding and deterministic reconciliation tests."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    Recommendation,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind, ChangeKindGate, ChangeScope, grants_from_pairs
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    assemble_audit_plan,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
    replacement_sources,
)
from image_correction.requirement_reconciliation import (
    NEGATIVE_CARRIER_EVIDENCE,
    NEGATIVE_EDIT_CARRIER_PREFIX,
    ReconciliationOutcome,
    plan_negative_carrier_ids,
    reconcile_audit_plan,
    reconcile_qwen_observations,
)
from tests.support.model_ledger_fixtures import annotated_model_ledger


def ledger():  # type: ignore[no-untyped-def]
    prompt = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content="entity:cat, negative:no hat",
        declared_format=PromptFormat.TAGS,
    )
    return annotated_model_ledger(prompt)


def payload(
    statuses: tuple[tuple[str, str], ...] = (
        ("satisfied", "visible"),
        ("satisfied", "not_observed"),
    ),
    *,
    requirement_ledger: RequirementLedger | None = None,
):  # type: ignore[no-untyped-def]
    bound = ledger() if requirement_ledger is None else requirement_ledger
    carriers = bound.negative_carrier_ids(include_edit_targets=False)
    observed = {
        requirement.id: pair
        for requirement, pair in zip(
            (item for item in bound.requirements if item.id not in carriers),
            statuses,
            strict=True,
        )
    }
    observed.update(dict.fromkeys(carriers, ("not_applicable", "not_applicable")))
    return {
        "contract_version": "1",
        "stage": "requirement_observation",
        "ledger_sha256": bound.sha256,
        "observations": [
            {
                "requirement_id": requirement.id,
                "status": observed[requirement.id][0],
                "observation_type": observed[requirement.id][1],
                "evidence": NEGATIVE_CARRIER_EVIDENCE
                if requirement.id in carriers
                else f"Evidence for {requirement.id}",
                "boxes_xyxy_norm": [],
            }
            for requirement in bound.requirements
        ],
        "recommendation": "unchanged",
        "edit_requirement_ids": [],
        "coverage_notes": "Every mandatory requirement was checked once.",
    }


def test_complete_satisfied_bindings_produce_no_op_without_edit_authorization() -> None:
    trusted = ledger()
    result = reconcile_qwen_observations(trusted, payload())

    assert result.outcome is ReconciliationOutcome.NO_OP
    assert result.edit_authorized is False
    assert result.covered_requirement_ids == tuple(item.id for item in trusted.requirements)
    assert len(result.covered_requirement_ids) == 3


def test_upgraded_ledger_stays_at_review_even_with_new_hash_observations() -> None:
    prompt = build_prompt_envelope(
        prompt_id="legacy-original",
        role=PromptRole.ORIGINAL,
        raw_content="entity:cat, negative:no hat",
        declared_format=PromptFormat.TAGS,
    )
    legacy_items = []
    for index, (kind, excerpt) in enumerate((("entity", "cat"), ("negative", "no hat"))):
        start = prompt.raw_content.index(excerpt)
        end = start + len(excerpt)
        legacy_items.append(
            {
                "id": f"legacy-{kind}",
                "kind": kind,
                "text": excerpt,
                "source": {
                    "prompt_id": prompt.prompt_id,
                    "prompt_sha256": prompt.sha256,
                    "locator": f"tags[{index}][{start}:{end}]",
                    "start": start,
                    "end": end,
                    "excerpt": excerpt,
                    "excerpt_sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                    "extraction_method": "structured",
                },
            }
        )
    upgraded = RequirementLedger.model_validate(
        {
            "contract_version": "1",
            "stage": "requirement_ledger",
            "ledger_id": "legacy-ledger",
            "original_prompt_id": prompt.prompt_id,
            "original_prompt_sha256": prompt.sha256,
            "status": "complete",
            "requirements": legacy_items,
        }
    )
    assert upgraded.upgraded_from_version == "1"
    assert upgraded.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    observation = payload(requirement_ledger=upgraded)
    result = reconcile_qwen_observations(upgraded, observation)
    assert result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert result.edit_authorized is False
    forged = upgraded.model_copy(update={"coverage_verdict": CoverageVerdict.TRUSTED})
    observation["ledger_sha256"] = forged.sha256
    assert (
        reconcile_qwen_observations(forged, observation).outcome
        is ReconciliationOutcome.NEEDS_REVIEW
    )
    with pytest.raises(ValueError, match="upgraded ledger coverage requires review"):
        # Forge the newer evidence as well, so the upgrade marker itself must refuse trust.
        forged_wire = upgraded.model_dump(mode="json")
        forged_wire.update(coverage_verdict="trusted", model_coverage_complete=True)
        for item in forged_wire["requirements"]:
            item["model_atomic"] = True
        RequirementLedger.model_validate(forged_wire)


def test_complete_violated_binding_authorizes_only_exact_edit_coverage() -> None:
    trusted = ledger()
    data = payload((("violated", "visible"), ("satisfied", "not_observed")))
    data["recommendation"] = "edit"
    data["edit_requirement_ids"] = [trusted.requirements[0].id]

    result = reconcile_qwen_observations(trusted, data)

    assert result.outcome is ReconciliationOutcome.EDIT
    assert result.edit_authorized is True


def test_missing_duplicate_invented_and_conflicting_bindings_stop_for_review() -> None:
    trusted = ledger()

    missing = payload()
    missing["observations"] = missing["observations"][:1]
    missing_result = reconcile_qwen_observations(trusted, missing)
    assert missing_result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_requirement_missing" in missing_result.reason_codes

    duplicate = payload()
    duplicate["observations"].append(duplicate["observations"][0])
    duplicate_result = reconcile_qwen_observations(trusted, duplicate)
    assert "observation_requirement_duplicate" in duplicate_result.reason_codes

    invented = payload()
    invented["observations"][0]["requirement_id"] = "req_invented"
    invented_result = reconcile_qwen_observations(trusted, invented)
    assert "observation_requirement_invented" in invented_result.reason_codes

    conflict = payload((("satisfied", "not_observed"), ("satisfied", "not_observed")))
    conflict_result = reconcile_qwen_observations(trusted, conflict)
    assert "observation_semantic_conflict" in conflict_result.reason_codes
    assert conflict_result.edit_authorized is False


def test_stale_ledger_and_schema_failures_stop_for_review() -> None:
    stale = payload()
    stale["ledger_sha256"] = hashlib.sha256(b"stale").hexdigest()
    stale_result = reconcile_qwen_observations(ledger(), stale)
    assert stale_result.reason_codes == ("observation_ledger_mismatch",)

    malformed = payload()
    malformed["observations"][0]["status"] = "invented-status"
    malformed_result = reconcile_qwen_observations(ledger(), malformed)
    assert malformed_result.reason_codes == ("observation_schema_invalid",)


def test_unverifiable_mandatory_evidence_never_authorizes_an_edit() -> None:
    result = reconcile_qwen_observations(
        ledger(),
        payload((("unverifiable", "too_small"), ("satisfied", "not_observed"))),
    )

    assert result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_unresolved" in result.reason_codes
    assert result.edit_authorized is False


@pytest.mark.parametrize("connector_kind", ["relation", "event"])
def test_swap_connector_passes_carrier_reconciliation_and_refuses_tampering(
    connector_kind: str,
) -> None:
    prompt = "Replace bowl of noodles with pho."
    original = build_prompt_envelope(
        prompt_id="swap-connector-reconcile",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload_dict: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["en"],
        "clarification": {"interpretation": "clear", "question": "No clarification needed."},
        "requirements": [
            {
                "segment": 0,
                "excerpt": "bowl of noodles",
                "kind": "entity",
                "change_kind": "object_replace",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Replace ",
                "right_context": " with pho.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "Replace bowl of noodles",
                "kind": "negative",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "negation_quote": "Replace",
                "polarity": "negative",
                "left_context": "",
                "right_context": " with pho.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "pho",
                "kind": "entity",
                "change_kind": "object_add",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "with ",
                "right_context": ".",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "with",
                "kind": connector_kind,
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [0, 2],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "noodles ",
                "right_context": " pho.",
                "role": "swap",
                **(
                    {"relation_type": "other", "relation_anchor": 2}
                    if connector_kind == "relation"
                    else {}
                ),
            },
            {
                "segment": 0,
                "excerpt": "Replace",
                "kind": "event",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [0, 1, 2, 3],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " bowl of noodles with pho.",
                "role": "command",
            },
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [],
    }
    raw_payload = decode_planner_reply(payload_dict, "v16")
    analysis = analyse_planner_reply(original, raw_payload, edit_instruction=True)
    swap_ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=raw_payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        analysis=analysis,
    )
    src_idx = next(
        i
        for i, row in enumerate(swap_ledger.requirements)
        if row.text == "bowl of noodles" and row.kind is RequirementKind.ENTITY
    )
    neg_idx = next(
        i for i, row in enumerate(swap_ledger.requirements) if row.kind is RequirementKind.NEGATIVE
    )
    rel_idx = next(i for i, row in enumerate(swap_ledger.requirements) if row.text == "with")
    dest_idx = next(i for i, row in enumerate(swap_ledger.requirements) if row.text == "pho")
    src_id = swap_ledger.requirements[src_idx].id
    dest_id = swap_ledger.requirements[dest_idx].id

    assert swap_ledger.negative_carrier_ids() == {src_id}
    assert swap_ledger.negative_carrier_ids(include_edit_targets=False) == frozenset()

    verdicts = tuple(
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Source visible.")
        if idx in {src_idx, neg_idx}
        else ObservationVerdict(
            RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Target missing."
        )
        for idx in range(len(swap_ledger.requirements))
    )
    proposals = {
        idx: EditProposal(
            "existing_object",
            "bowl of noodles",
            EditOperationKind.REPLACE,
            "Replace bowl of noodles with pho.",
            selection=RegionSelection.ONE,
        )
        for idx in range(len(swap_ledger.requirements))
    }
    plan_payload = assemble_audit_plan(ledger=swap_ledger, verdicts=verdicts, proposals=proposals)
    grants = grants_from_pairs({(ChangeKind.OBJECT_REPLACE, ChangeScope.TARGET)})
    gate = ChangeKindGate(
        requested=grants,
        ceiling=grants,
        requirement_kinds={row.id: row.change_kind for row in swap_ledger.requirements},
        negative_requirement_ids=frozenset(
            row.id for row in swap_ledger.requirements if row.kind is RequirementKind.NEGATIVE
        ),
        requested_edit_requirement_ids=frozenset(
            row.id for row in swap_ledger.requirements if row.requested_edit
        ),
        replacement_source_ids={
            key: value
            for key, value in replacement_sources(swap_ledger).items()
            if value is not None
        },
    )
    plan = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(
            original_prompt=prompt, policy=CorrectionPolicy(), change_kind_gate=gate
        ),
    )

    assert plan_negative_carrier_ids(plan) == {src_id}
    reconciled = reconcile_audit_plan(swap_ledger, plan)
    assert reconciled.outcome is ReconciliationOutcome.EDIT
    assert reconciled.edit_authorized is True

    # Honest REVIEW plans on a swap ledger (empty edits) must not raise carrier-tampering errors.
    review_payload = assemble_audit_plan(
        ledger=swap_ledger,
        verdicts=verdicts,
        proposals={
            idx: EditProposal("needs_human", "bowl of noodles", None, "Needs review.")
            for idx in range(len(swap_ledger.requirements))
        },
    )
    review_plan = AuditPlan.validate_payload(
        review_payload,
        context=AuditPlanValidationContext(
            original_prompt=prompt, policy=CorrectionPolicy(), change_kind_gate=gate
        ),
    )
    assert review_plan.recommendation is Recommendation.REVIEW and not review_plan.edits
    review_reconciled = reconcile_audit_plan(swap_ledger, review_plan)
    assert review_reconciled.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "audit_requirement_semantics_changed" not in review_reconciled.reason_codes

    # Real tampered carrier semantics remain refused with audit_requirement_semantics_changed.
    forged_dest_reqs = tuple(
        item.model_copy(update={"evidence": f"{NEGATIVE_EDIT_CARRIER_PREFIX}{item.evidence}"})
        if item.id == dest_id
        else item
        for item in plan.requirements
    )
    forged_dest_plan = plan.model_copy(update={"requirements": forged_dest_reqs})
    assert reconcile_audit_plan(swap_ledger, forged_dest_plan).reason_codes == (
        "audit_requirement_semantics_changed",
    )

    # Dropping the swap destination from edit.requirement_ids leaves the connector unstripped.
    unstripped_edits = (
        plan.edits[0].model_copy(
            update={
                "requirement_ids": tuple(
                    rid for rid in plan.edits[0].requirement_ids if rid != dest_id
                )
            }
        ),
    )
    unstripped_plan = plan.model_copy(update={"edits": unstripped_edits})
    assert reconcile_audit_plan(swap_ledger, unstripped_plan).reason_codes == (
        "audit_requirement_semantics_changed",
    )

    # Removing NEGATIVE_CARRIER_EVIDENCE / forging non-edit carrier on positive entity is refused.
    forged_non_edit_reqs = tuple(
        item.model_copy(
            update={
                "evidence": NEGATIVE_CARRIER_EVIDENCE,
                "status": RequirementStatus.NOT_APPLICABLE,
                "observation_type": ObservationType.NOT_APPLICABLE,
            }
        )
        if item.id == swap_ledger.requirements[rel_idx].id
        else item
        for item in plan.requirements
    )
    forged_non_edit_plan = plan.model_copy(update={"requirements": forged_non_edit_reqs})
    assert reconcile_audit_plan(swap_ledger, forged_non_edit_plan).reason_codes == (
        "audit_requirement_semantics_changed",
    )


def test_reconcile_audit_plan_refuses_dropped_carriers_on_review_and_edit_job_mismatch() -> None:
    # 1. Generation ledger (edit_job=None) with a non-edit negative carrier.
    gen_original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content="No hat.",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    gen_payload_dict: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["en"],
        "clarification": {"interpretation": "clear", "question": "No clarification needed."},
        "requirements": [
            {
                "segment": 0,
                "excerpt": "hat",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "No ",
                "right_context": ".",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "No hat",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": False,
                "negation_quote": "No",
                "polarity": "negative",
                "left_context": "",
                "right_context": ".",
                "role": "negative",
            },
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [],
    }
    gen_raw = decode_planner_reply(gen_payload_dict, "v16")
    gen_analysis = analyse_planner_reply(gen_original, gen_raw, edit_instruction=False)
    gen_ledger = ledger_from_planner_payload(
        original=gen_original,
        enhanced=None,
        payload=gen_raw,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
        analysis=gen_analysis,
    )
    assert gen_ledger.edit_job is None
    carrier_id = next(iter(gen_ledger.negative_carrier_ids(include_edit_targets=False)))

    gen_verdicts = (
        ObservationVerdict(RequirementStatus.NOT_APPLICABLE, ObservationType.NOT_APPLICABLE, "C"),
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Hat visible."),
    )
    gen_review_payload = assemble_audit_plan(
        ledger=gen_ledger,
        verdicts=gen_verdicts,
        proposals={1: EditProposal("needs_human", "No hat", None, "Needs human review.")},
    )
    gen_review = AuditPlan.validate_payload(
        gen_review_payload,
        context=AuditPlanValidationContext(
            original_prompt="No hat.", policy=CorrectionPolicy(), change_kind_gate=None
        ),
    )
    assert gen_review.recommendation is Recommendation.REVIEW and not gen_review.edits
    assert gen_review.edit_job is None
    assert (
        reconcile_audit_plan(gen_ledger, gen_review).outcome is ReconciliationOutcome.NEEDS_REVIEW
    )

    # Dropping NEGATIVE_CARRIER_EVIDENCE on a REVIEW + empty edits plan must be refused.
    dropped_non_edit_reqs = tuple(
        item.model_copy(update={"evidence": "Carrier omitted."}) if item.id == carrier_id else item
        for item in gen_review.requirements
    )
    dropped_non_edit_plan = gen_review.model_copy(update={"requirements": dropped_non_edit_reqs})
    assert reconcile_audit_plan(gen_ledger, dropped_non_edit_plan).reason_codes == (
        "audit_requirement_semantics_changed",
    )

    # plan.edit_job ("edit-v1") != ledger.edit_job (None) must be refused.
    assert reconcile_audit_plan(
        gen_ledger, gen_review.model_copy(update={"edit_job": "edit-v1"})
    ).reason_codes == ("audit_requirement_semantics_changed",)

    # 2. Edit ledger (edit_job="edit-v1") with NEGATIVE_EDIT_CARRIER_PREFIX on REVIEW + empty edits.
    edit_original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content="Remove the hat.",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    edit_payload_dict: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["en"],
        "clarification": {"interpretation": "clear", "question": "No clarification needed."},
        "requirements": [
            {
                "segment": 0,
                "excerpt": "hat",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Remove the ",
                "right_context": ".",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "Remove the hat",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "negation_quote": "Remove",
                "polarity": "negative",
                "left_context": "",
                "right_context": ".",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "Remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [0, 1],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " the hat.",
                "role": "command",
            },
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [],
    }
    edit_raw = decode_planner_reply(edit_payload_dict, "v16")
    edit_analysis = analyse_planner_reply(edit_original, edit_raw, edit_instruction=True)
    edit_ledger = ledger_from_planner_payload(
        original=edit_original,
        enhanced=None,
        payload=edit_raw,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        analysis=edit_analysis,
    )
    assert edit_ledger.edit_job == "edit-v1"
    edit_carrier_id = next(iter(edit_ledger.negative_carrier_ids(include_edit_targets=True)))

    edit_verdicts = tuple(
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Hat present.")
        for _ in edit_ledger.requirements
    )
    edit_review_payload = assemble_audit_plan(
        ledger=edit_ledger,
        verdicts=edit_verdicts,
        proposals={
            idx: EditProposal("needs_human", "hat", None, "Needs review.")
            for idx in range(len(edit_ledger.requirements))
        },
    )
    edit_grants = grants_from_pairs({(ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET)})
    edit_gate = ChangeKindGate(
        requested=edit_grants,
        ceiling=edit_grants,
        requirement_kinds={row.id: row.change_kind for row in edit_ledger.requirements},
        negative_requirement_ids=frozenset(
            row.id for row in edit_ledger.requirements if row.kind is RequirementKind.NEGATIVE
        ),
        requested_edit_requirement_ids=frozenset(
            row.id for row in edit_ledger.requirements if row.requested_edit
        ),
    )
    edit_review = AuditPlan.validate_payload(
        edit_review_payload,
        context=AuditPlanValidationContext(
            original_prompt="Remove the hat.", policy=CorrectionPolicy(), change_kind_gate=edit_gate
        ),
    )
    assert edit_review.recommendation is Recommendation.REVIEW and not edit_review.edits
    assert edit_review.edit_job == "edit-v1"
    assert (
        reconcile_audit_plan(edit_ledger, edit_review).outcome is ReconciliationOutcome.NEEDS_REVIEW
    )

    # Dropping NEGATIVE_EDIT_CARRIER_PREFIX on a REVIEW + empty edits plan must be refused.
    dropped_prefix_reqs = tuple(
        item.model_copy(
            update={"evidence": item.evidence.removeprefix(NEGATIVE_EDIT_CARRIER_PREFIX)}
        )
        if item.id == edit_carrier_id
        else item
        for item in edit_review.requirements
    )
    dropped_prefix_plan = edit_review.model_copy(update={"requirements": dropped_prefix_reqs})
    assert reconcile_audit_plan(edit_ledger, dropped_prefix_plan).reason_codes == (
        "audit_requirement_semantics_changed",
    )

    # plan.edit_job (None) != ledger.edit_job ("edit-v1") must be refused.
    assert reconcile_audit_plan(
        edit_ledger, edit_review.model_copy(update={"edit_job": None})
    ).reason_codes == ("audit_requirement_semantics_changed",)
