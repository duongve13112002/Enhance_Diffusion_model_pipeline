"""Tests for reviewed Qwen/Luna evaluation replay boundaries."""

from __future__ import annotations

import hashlib
from copy import deepcopy

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReplayExpectations,
    canonical_plan_sha256,
    import_reviewed_plan_replay,
)

PROMPT = "a person wearing a red cap"
PROMPT_SHA256 = hashlib.sha256(PROMPT.encode()).hexdigest()
SOURCE_SHA256 = "b" * 64
CONFIG_SHA256 = "c" * 64


def context() -> AuditPlanValidationContext:
    return AuditPlanValidationContext.model_validate(
        {
            "original_prompt": PROMPT,
            "user_selection_sources": {},
            "approved_standard_sources": {},
            "system_default_sources": {},
            "knowledge_candidate_ids": [],
            "reference_ids": [],
            "reference_requirement_allowlist": {},
            "policy": {},
        }
    )


def plan_payload(
    *, status: str = "satisfied", recommendation: str = "unchanged"
) -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "attribute",
                "text": "The person wears a red cap.",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "wearing a red cap",
                },
                "depends_on": [],
                "status": status,
                "evidence": "The cap color is visible in the reviewed image.",
                "observation_type": "visible" if status != "unverifiable" else "too_small",
            }
        ],
        "entities": [],
        "knowledge_decisions": [],
        "regions": [],
        "edits": [],
        "retrieval_requests": [],
        "recommendation": recommendation,
        "open_questions": [] if recommendation == "unchanged" else ["The cap is too small."],
        "coverage_notes": "The single prompt requirement is covered.",
    }


def expectations(
    *,
    config_sha256: str = CONFIG_SHA256,
    source: PlannerEvidenceSource = PlannerEvidenceSource.QWEN_LIVE,
) -> ReplayExpectations:
    luna = source is PlannerEvidenceSource.LUNA_AGENT_SIMULATION
    return ReplayExpectations(
        evidence_source=source,
        planner_provider_id="codex" if luna else "qwen",
        planner_model_id="gpt-5.6-luna" if luna else "qwen3.5-2b",
        reviewed_by="reviewer-1",
        prompt_revision="V06",
        prompt_sha256=PROMPT_SHA256,
        source_sha256=SOURCE_SHA256,
        config_sha256=config_sha256,
    )


def artifact(
    plan_data: dict[str, object] | None = None,
    *,
    source: PlannerEvidenceSource = PlannerEvidenceSource.QWEN_LIVE,
    config_sha256: str = CONFIG_SHA256,
) -> dict[str, object]:
    data = plan_data or plan_payload()
    plan = AuditPlan.validate_payload(data, context=context())
    luna = source is PlannerEvidenceSource.LUNA_AGENT_SIMULATION
    return {
        "plan": data,
        "provenance": {
            "replay_id": "replay-1",
            "plan_id": "plan-1",
            "evidence_source": source,
            "planner_provider_id": "codex" if luna else "qwen",
            "planner_model_id": "gpt-5.6-luna" if luna else "qwen3.5-2b",
            "prompt_revision": "V06",
            "prompt_sha256": PROMPT_SHA256,
            "source_sha256": SOURCE_SHA256,
            "config_sha256": config_sha256,
            "plan_sha256": canonical_plan_sha256(plan),
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }


@pytest.mark.parametrize(
    "source",
    [PlannerEvidenceSource.QWEN_LIVE, PlannerEvidenceSource.LUNA_AGENT_SIMULATION],
)
def test_import_accepts_only_context_validated_reviewed_frozen_plans(
    source: PlannerEvidenceSource,
) -> None:
    replay = import_reviewed_plan_replay(
        artifact(source=source),
        context=context(),
        expected=expectations(source=source),
    )

    assert replay.provenance.evidence_source is source
    assert replay.provenance.reviewed
    assert replay.provenance.frozen
    with pytest.raises(ValidationError):
        replay.provenance.reviewed = False  # type: ignore[misc]


@pytest.mark.parametrize("flag", ["reviewed", "frozen"])
def test_import_rejects_missing_review_or_freeze_authority(flag: str) -> None:
    value = artifact()
    value["provenance"][flag] = False  # type: ignore[index]
    with pytest.raises(ValidationError, match="reviewed and frozen"):
        import_reviewed_plan_replay(value, context=context(), expected=expectations())


def test_luna_label_cannot_claim_another_model_or_runtime_service() -> None:
    value = artifact(source=PlannerEvidenceSource.LUNA_AGENT_SIMULATION)
    value["provenance"]["planner_model_id"] = "gpt-5.6-sol"  # type: ignore[index]
    with pytest.raises(ValidationError, match="exact Codex Luna identity"):
        import_reviewed_plan_replay(value, context=context(), expected=expectations())

    value = artifact(source=PlannerEvidenceSource.LUNA_AGENT_SIMULATION)
    value["endpoint"] = "https://fake-luna.invalid"
    with pytest.raises(ValueError, match="unknown or missing"):
        import_reviewed_plan_replay(
            value,
            context=context(),
            expected=expectations(source=PlannerEvidenceSource.LUNA_AGENT_SIMULATION),
        )


@pytest.mark.parametrize(
    ("field", "wrong"),
    [
        ("evidence_source", "luna_agent_simulation"),
        ("planner_provider_id", "other-provider"),
        ("planner_model_id", "other-model"),
        ("reviewed_by", "other-reviewer"),
    ],
)
def test_import_binds_review_authority_outside_the_artifact(field: str, wrong: str) -> None:
    value = artifact()
    value["provenance"][field] = wrong  # type: ignore[index]
    with pytest.raises((ValueError, ValidationError), match=r"stale|exact Codex Luna"):
        import_reviewed_plan_replay(value, context=context(), expected=expectations())


@pytest.mark.parametrize(
    ("field", "wrong"),
    [
        ("prompt_sha256", "d" * 64),
        ("source_sha256", "d" * 64),
        ("config_sha256", "d" * 64),
        ("prompt_revision", "V05"),
    ],
)
def test_import_invalidates_every_stale_external_binding(field: str, wrong: str) -> None:
    value = artifact()
    value["provenance"][field] = wrong  # type: ignore[index]
    with pytest.raises((ValueError, ValidationError), match=r"stale|Input should be 'V06'"):
        import_reviewed_plan_replay(value, context=context(), expected=expectations())


def test_import_rejects_plan_hash_tampering_and_wrong_trusted_prompt() -> None:
    value = artifact()
    tampered = deepcopy(value)
    tampered["plan"]["coverage_notes"] = "Tampered after review."  # type: ignore[index]
    with pytest.raises(ValidationError, match="plan hash"):
        import_reviewed_plan_replay(tampered, context=context(), expected=expectations())

    wrong = ReplayExpectations(
        evidence_source=PlannerEvidenceSource.QWEN_LIVE,
        planner_provider_id="qwen",
        planner_model_id="qwen3.5-2b",
        reviewed_by="reviewer-1",
        prompt_revision="V06",
        prompt_sha256="e" * 64,
        source_sha256=SOURCE_SHA256,
        config_sha256=CONFIG_SHA256,
    )
    with pytest.raises(ValueError, match="trusted prompt text"):
        import_reviewed_plan_replay(value, context=context(), expected=wrong)


@pytest.mark.parametrize(
    "source",
    [PlannerEvidenceSource.REVIEWER_CORRECTED, PlannerEvidenceSource.AGENT_SIMULATION],
)
def test_reviewed_fork_sources_name_their_actual_model_never_historical_luna(
    source: PlannerEvidenceSource,
) -> None:
    value = artifact()
    value["provenance"].update(  # type: ignore[attr-defined]
        evidence_source=source,
        planner_provider_id="anthropic",
        planner_model_id="claude-opus-5-5",
    )
    expected = expectations().model_copy(
        update={
            "evidence_source": source,
            "planner_provider_id": "anthropic",
            "planner_model_id": "claude-opus-5-5",
        }
    )
    replay = import_reviewed_plan_replay(value, context=context(), expected=expected)
    assert replay.provenance.evidence_source is source
    assert replay.provenance.planner_model_id == "claude-opus-5-5"

    value["provenance"]["planner_model_id"] = "gpt-5.6-luna"  # type: ignore[index]
    with pytest.raises(ValidationError, match="historical Luna identity"):
        import_reviewed_plan_replay(value, context=context(), expected=expected)


def test_import_revalidates_plan_semantics_instead_of_trusting_success_shape() -> None:
    invalid = artifact()
    invalid["plan"]["requirements"][0]["source"]["span"] = "invented span"  # type: ignore[index]
    invalid["provenance"]["plan_sha256"] = "f" * 64  # type: ignore[index]
    with pytest.raises(ValidationError, match="occur exactly"):
        import_reviewed_plan_replay(invalid, context=context(), expected=expectations())
