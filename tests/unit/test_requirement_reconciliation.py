"""Qwen observation binding and deterministic reconciliation tests."""

from __future__ import annotations

import hashlib

import pytest

from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    RequirementLedger,
)
from image_correction.requirement_reconciliation import (
    NEGATIVE_CARRIER_EVIDENCE,
    ReconciliationOutcome,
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
