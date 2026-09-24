"""Qwen observation binding and deterministic reconciliation tests."""

from __future__ import annotations

import hashlib

from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import build_structured_requirement_ledger
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    reconcile_qwen_observations,
)


def ledger():  # type: ignore[no-untyped-def]
    prompt = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content="entity:cat, negative:no hat",
        declared_format=PromptFormat.TAGS,
    )
    return build_structured_requirement_ledger(prompt, max_atomic_excerpt_units=4)


def payload(
    statuses: tuple[tuple[str, str], ...] = (
        ("satisfied", "visible"),
        ("satisfied", "not_observed"),
    ),
):  # type: ignore[no-untyped-def]
    trusted = ledger()
    return {
        "contract_version": "1",
        "stage": "requirement_observation",
        "ledger_sha256": trusted.sha256,
        "observations": [
            {
                "requirement_id": requirement.id,
                "status": status,
                "observation_type": observation,
                "evidence": f"Evidence for {requirement.id}",
                "boxes_xyxy_norm": [],
            }
            for requirement, (status, observation) in zip(
                trusted.requirements,
                statuses,
                strict=True,
            )
        ],
        "recommendation": "unchanged",
        "edit_requirement_ids": [],
        "coverage_notes": "Every mandatory requirement was checked once.",
    }


def test_complete_satisfied_bindings_produce_no_op_without_edit_authorization() -> None:
    result = reconcile_qwen_observations(ledger(), payload())

    assert result.outcome is ReconciliationOutcome.NO_OP
    assert result.edit_authorized is False
    assert len(result.covered_requirement_ids) == 2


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
