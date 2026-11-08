"""R-261: connective meaning comes from the model's command declaration.

The saved V22 reply remains historical evidence. Newly declared replies below are
labelled doubles; no word or shape decides which obligation disappears.
"""

import asyncio
import json
from pathlib import Path

import pytest

from image_correction.requirement_ledger import LedgerStatus
from image_correction.requirement_planner import PlannerProviderKind, RequirementPlanningInvocation
from tests.config_factories import make_requirement_planner_service
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_requirement_planner import ScriptedProvider

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/fold_relation_live_v22_reply.json"


def test_saved_v22_reply_keeps_its_provenance_and_cannot_attest_v27():
    stored = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert stored["prompt_revision"] == "REQUIREMENT_LEDGER_V22"
    assert stored["model"] == "claude-haiku-5-5" and stored["calls"] == 1
    reply = stored["planner_payload"]
    assert "coverage_complete" not in reply
    assert all("atomic" not in item for item in reply["requirements"])
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(reply)])
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    work = RequirementPlanningInvocation(
        edit_instruction=True,
        request_id="historical-connective",
        allow_cloud=False,
        original_prompt=shapes.envelope(shapes.EDIT_PROMPT),
        source_image=None,
    )
    result = asyncio.run(service.plan(work))
    assert result.ledger.status is LedgerStatus.NEEDS_REVIEW
    assert result.ledger.coverage_verdict.value == "needs_review"
    assert result.ledger.folded_fragments == ()
    assert len(provider.calls) == 1


@pytest.mark.parametrize("marker", ["into", "thành", "durch", "إلى", "東京15→"])
@pytest.mark.parametrize("kind,command", [("relation", False), ("event", False), ("event", True)])
def test_identical_source_obeys_the_explicit_model_role(marker, kind, command):
    raw = "Ωsubject " + marker + " Ψtarget"
    first, target = "Ωsubject", "Ψtarget"
    rows = (
        ("entity", 0, len(first), "object_replace", False, None),
        ("entity", raw.index(target), len(raw), "object_add", False, None),
        (
            kind,
            raw.index(marker),
            raw.index(marker) + len(marker),
            "object_replace",
            command,
            (0, 1),
        ),
    )
    ledger = shapes.ledger(raw, rows, edit_instruction=True)
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.coverage_verdict.value == "trusted"
    assert (
        (kind, marker) not in [(item.kind.value, item.text) for item in ledger.requirements]
    ) is command
    assert len(ledger.folded_fragments) == int(command)
    assert all(item.reason == "edit_verb_event" for item in ledger.folded_fragments)


def test_model_command_without_entity_participants_can_fold():
    raw = "Make brighter"
    rows = (
        ("event", 0, 4, "lighting_or_time", True, ()),
        ("global", 5, len(raw), "lighting_or_time", False, None),
    )
    ledger = shapes.ledger(raw, rows, edit_instruction=True)
    assert [(item.kind.value, item.text) for item in ledger.requirements] == [
        ("global", "brighter")
    ]
    assert ledger.coverage_verdict.value == "trusted"
    assert len(ledger.folded_fragments) == 1
