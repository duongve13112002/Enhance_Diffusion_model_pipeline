"""Replay and typed-intent contracts for the recorded redacted edit audit."""

import json
from pathlib import Path

import pytest

from image_correction.audit_plan import RequirementStatus
from image_correction.change_kinds import ChangeKind
from image_correction.observation_audit import (
    ObservationAuditError,
    edit_schema,
    parse_edit_proposals,
    parse_observations,
    render_edit_prompt,
    render_observation_prompt,
)
from image_correction.requirement_ledger import CoverageVerdict, RequirementLedger
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.unit.test_observation_audit import ledger, policy

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def typed_add() -> RequirementLedger:
    trusted = ledger()
    items = list(trusted.requirements)
    items[1] = items[1].model_copy(update={"change_kind": ChangeKind.OBJECT_ADD})
    return trusted.model_copy(update={"requirements": tuple(items)})


def test_audit_renders_typed_intent_and_binding(tmp_path: Path) -> None:
    trusted = typed_add()
    _, source = request_and_source(tmp_path)
    prompt, _ = render_observation_prompt(
        ledger=trusted,
        original_prompt="a red fox, no hat, twilight",
        source=source.manifest,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    rows = {row["key"]: row for row in json.loads(prompt.user_text)["requirements"]}
    assert rows["r1"]["change_kind"] == "object_add"
    assert rows["r0"]["depends_on"] == [trusted.requirements[1].id]
    assert rows["r1"]["requirement_id"] == trusted.requirements[1].id


def test_add_schema_refuses_existing_action_even_when_visually_claimed() -> None:
    trusted = typed_add()
    actions = edit_schema(trusted, (1,), policy())["properties"]["r1"]["properties"]["action"]
    assert "add_missing_object" in actions["enum"]
    assert "existing_object:attribute" not in actions["enum"]
    reply = {
        "r1": {
            "requirement": "fox",
            "instruction": "Change the visible fox.",
            "target": "fox",
            "target_requirement_id": trusted.requirements[1].id,
            "action": "existing_object:attribute",
        }
    }
    with pytest.raises(ObservationAuditError, match="intent"):
        parse_edit_proposals(trusted, reply, (1,), policy())
    reply["r1"]["action"] = "add_missing_object"
    assert parse_edit_proposals(trusted, reply, (1,), policy())[1].scope == "add_missing_object"


def test_untrusted_ledger_refuses_before_rendering(tmp_path: Path) -> None:
    trusted = typed_add().model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    _, source = request_and_source(tmp_path)
    with pytest.raises(ObservationAuditError, match="complete ledger"):
        render_observation_prompt(
            ledger=trusted,
            original_prompt="a red fox, no hat, twilight",
            source=source.manifest,
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        )


def test_recorded_qwen_replies_cannot_retarget_the_trusted_add(tmp_path: Path) -> None:
    trusted = RequirementLedger.model_validate_json((FIXTURES / "ed809-ledger.json").read_bytes())
    observed = json.loads((FIXTURES / "ed809-audit-01.json").read_bytes())
    original_reply = json.loads((FIXTURES / "ed809-audit-02.json").read_bytes())
    verdicts = parse_observations(trusted, observed, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)
    assert verdicts[1].status is RequirementStatus.VIOLATED
    violated = (0, 1, 2)
    with pytest.raises(ObservationAuditError, match="shape"):
        parse_edit_proposals(trusted, original_reply, violated, policy())

    _, source = request_and_source(tmp_path)
    proposed_prompt, schema = render_edit_prompt(
        ledger=trusted,
        verdicts=verdicts,
        violated_indices=violated,
        original_prompt="Add a small potted plant on the windowsill.",
        policy=policy(),
        source=source.manifest,
    )
    rows = json.loads(proposed_prompt.user_text)["violated_requirements"]
    assert rows[1]["change_kind"] == "object_add"
    assert rows[2]["depends_on"] == [trusted.requirements[1].id]
    choices = schema["properties"]["r2"]["properties"]["action"]["enum"]
    assert "existing_object:attribute" not in choices
    assert schema["properties"]["r1"]["properties"]["target"]["const"] == "a small potted plant"
    assert schema["properties"]["r2"]["properties"]["target"]["const"] == "a small potted plant"

    # A structurally valid candidate can still contradict the exact recorded binding.
    candidate = {
        key: {
            "requirement": row["requirement"],
            "instruction": "Add a small potted plant on the windowsill.",
            "target": "a small potted plant",
            "action": "add_missing_object",
            "target_requirement_id": trusted.requirements[1].id,
        }
        for key, row in original_reply.items()
    }
    drifted_target = {**candidate, "r1": {**candidate["r1"], "target": "potted plant"}}
    with pytest.raises(ObservationAuditError, match="different target entity"):
        parse_edit_proposals(trusted, drifted_target, violated, policy())
    candidate["r2"]["action"] = "existing_object:attribute"
    with pytest.raises(ObservationAuditError, match="trusted planner intent"):
        parse_edit_proposals(trusted, candidate, violated, policy())
    candidate["r2"]["action"] = "add_missing_object"
    candidate["r2"]["target_requirement_id"] = trusted.requirements[5].id
    with pytest.raises(ObservationAuditError, match="trusted target binding"):
        parse_edit_proposals(trusted, candidate, violated, policy())
    candidate["r2"]["target_requirement_id"] = trusted.requirements[1].id
    accepted = parse_edit_proposals(trusted, candidate, violated, policy())
    assert {proposal.scope for proposal in accepted.values()} == {"add_missing_object"}
