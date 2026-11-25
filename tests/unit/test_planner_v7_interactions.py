"""Planner wire-v7 carries two parallel v6 drafts: how they behave together (MERGE-1029c).

F-REMOVAL (``requested_edit`` on a negative item, decisions 516, 522) and R-260 (root
``clarification``, decisions 512, 515) were built apart. Fail-closed invariants under test: a reply
that carries a clarification can never set a flag on a repair (the F-REMOVAL repair hold does not
look at the question), a flag a repair keeps must have been in the first reply whatever either
reply asked, and a flagged negative never gets past an honoured ``none`` question. Replies are
scripted wire text and the planner/auditor are labelled doubles; nothing here is live evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_clarification_flow import NONE, QUESTION, USABLE, ClarifyingPlanner
from test_correction_gate import ScriptedAuditor, UnusedQwenProvider, _gate_invocation

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.correction_gate import PreEditorStatus, RequirementAuditCoordinator
from image_correction.deliverable_label import REASON_REQUEST_AMBIGUOUS
from image_correction.merged_vlm_repair import REPAIR_RAISED_EDIT_FLAG
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerClarification,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PlannerAttemptKind,
    PlannerServiceDecision,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
    _trusted,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_merged_vlm_escalation_service import run as merged_run
from tests.unit.test_merged_vlm_repair_edit_flag import (
    CONFLICT,
    NO_ENTITY,
    negatives,
)
from tests.unit.test_merged_vlm_repair_edit_flag import RUNNERS as MERGED_RUNNERS
from tests.unit.test_merged_vlm_repair_edit_flag import item as merged_item
from tests.unit.test_merged_vlm_repair_edit_flag import reply as merged_reply
from tests.unit.test_merged_vlm_repair_edit_flag import route_for as merged_route
from tests.unit.test_planner_binding_invariants import (
    PROVIDERS,
    VASE_FAN,
    VASE_ITEMS,
    dropped_code,
    flag_negative,
    plan_with_raw_repair,
    wire,
)
from tests.unit.test_planner_contract_v3 import VASE
from tests.unit.test_planner_contract_v3 import invocation as planner_invocation

PROVIDER_IDS = sorted(PROVIDERS)
pytestmark = pytest.mark.usefixtures("no_network")


def asking(body: dict[str, Any], clarification: PlannerClarification | None) -> dict[str, Any]:
    """The wire reply with the root ``clarification`` object, when one is chosen."""

    if clarification is not None:
        body["clarification"] = clarification.model_dump(mode="json")
    return body


def reply_pair(
    *,
    first_on: bool,
    second_on: bool,
    first_asks: PlannerClarification | None,
    second_asks: PlannerClarification | None,
) -> tuple[str, dict[str, Any]]:
    first = asking(flag_negative(wire(VASE_FAN), on=first_on), first_asks)
    second = asking(flag_negative(wire(VASE_ITEMS), on=second_on), second_asks)
    return json.dumps(first), second


def flagged(result: Any) -> list[bool]:
    return [
        item.requested_edit
        for item in result.ledger.requirements
        if item.kind is RequirementKind.NEGATIVE
    ]


@pytest.mark.parametrize("provider", PROVIDER_IDS)
@pytest.mark.parametrize("first_asks", [None, NONE, USABLE], ids=["clear", "none", "usable"])
@pytest.mark.parametrize("second_asks", [None, NONE, USABLE], ids=["clear", "none", "usable"])
def test_a_repair_cannot_turn_the_flag_on_whatever_either_reply_asked(
    provider: str, first_asks: PlannerClarification | None, second_asks: PlannerClarification | None
) -> None:
    first, second = reply_pair(
        first_on=False, second_on=True, first_asks=first_asks, second_asks=second_asks
    )
    result = plan_with_raw_repair(first, second, provider)
    assert not _trusted(result.ledger) and dropped_code(result)
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("provider", PROVIDER_IDS)
@pytest.mark.parametrize("second_asks", [None, NONE, USABLE], ids=["clear", "none", "usable"])
def test_a_clarifying_repair_after_an_unreadable_first_reply_cannot_flag(
    provider: str, second_asks: PlannerClarification | None
) -> None:
    second = asking(flag_negative(wire(VASE_ITEMS), on=True), second_asks)
    result = plan_with_raw_repair("{not json", second, provider)
    assert not _trusted(result.ledger) and dropped_code(result)
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


@pytest.mark.parametrize("provider", PROVIDER_IDS)
def test_a_flag_the_first_reply_set_survives_a_clarifying_repair_with_its_question(
    provider: str,
) -> None:
    # The question changes neither the hold nor the flag: the repair keeps what the first reply
    # flagged and its own question is stored on the ledger beside it.
    first, second = reply_pair(first_on=True, second_on=True, first_asks=NONE, second_asks=USABLE)
    result = plan_with_raw_repair(first, second, provider)
    assert _trusted(result.ledger) and not dropped_code(result)
    assert flagged(result) == [True]
    assert result.ledger.clarification == USABLE


@pytest.mark.parametrize("provider", PROVIDER_IDS)
def test_a_repair_that_drops_the_flag_is_not_rescued_by_a_question(provider: str) -> None:
    first, second = reply_pair(first_on=True, second_on=False, first_asks=None, second_asks=NONE)
    result = plan_with_raw_repair(first, second, provider)
    assert not _trusted(result.ledger) and dropped_code(result)


class FlaggedPlanner(ClarifyingPlanner):
    """Labelled double: every requirement of the structured ledger is a flagged removal."""

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        ledger = annotated_model_ledger(invocation.original_prompt)
        removal = {
            "kind": RequirementKind.NEGATIVE,
            "change_kind": ChangeKind.OBJECT_REMOVE,
            "requested_edit": True,
        }
        flagged_items = tuple(item.model_copy(update=removal) for item in ledger.requirements)
        ledger = ledger.model_copy(
            update={"requirements": flagged_items, "clarification": type(self).clarification}
        )
        return RequirementPlanningResult(
            ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
        )


def flagged_gate(
    clarification: PlannerClarification | None,
) -> tuple[RequirementAuditCoordinator, ScriptedAuditor]:
    auditor = ScriptedAuditor(mode="edit")
    planner = make_requirement_planner_service(
        type("ScriptedFlaggedPlanner", (FlaggedPlanner,), {"clarification": clarification}),
        qwen=UnusedQwenProvider(),
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    coordinator = RequirementAuditCoordinator(
        planner=planner, auditor=auditor, clarification_max_characters=200
    )
    return coordinator, auditor


def has_flagged_negative(ledger: RequirementLedger | None) -> bool:
    if ledger is None:
        return False
    return any(
        item.kind is RequirementKind.NEGATIVE and item.requested_edit
        for item in ledger.requirements
    )


@pytest.mark.asyncio
async def test_a_flagged_negative_never_bypasses_request_ambiguous(tmp_path: Path) -> None:
    coordinator, auditor = flagged_gate(NONE)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert has_flagged_negative(outcome.ledger)
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (REASON_REQUEST_AMBIGUOUS,)
    assert outcome.clarification == NONE and QUESTION in outcome.clarification.question
    assert auditor.calls == 0 and outcome.review_bundle is None


@pytest.mark.asyncio
async def test_a_flagged_negative_with_a_usable_question_still_reaches_the_audit_unasked(
    tmp_path: Path,
) -> None:
    # ``usable`` is advisory: the audit runs and the flag is untouched; the runtime holds the
    # delivered result back as unverified (``test_clarification_flow``), not by dropping the flag.
    coordinator, auditor = flagged_gate(USABLE)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert has_flagged_negative(outcome.ledger)
    assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert outcome.clarification == USABLE and auditor.calls == 1


def asking_reply(question: PlannerClarification | None, *items: dict[str, Any]) -> Any:
    """A merged-VLM reply whose plan carries ``question`` as the wire-v7 root object."""

    base = merged_reply(*items)

    def step(call: Any) -> str:
        body = json.loads(base(call))
        if question is not None:
            body["plan"]["clarification"] = question.model_dump(mode="json")
        return json.dumps(body)

    return step


@MERGED_RUNNERS
@pytest.mark.parametrize("first_asks", [None, NONE], ids=["clear", "none"])
@pytest.mark.parametrize("second_asks", [None, NONE, USABLE], ids=["clear", "none", "usable"])
def test_a_clarifying_merged_repair_cannot_turn_the_flag_on(
    runner: Any, first_asks: PlannerClarification | None, second_asks: PlannerClarification | None
) -> None:
    route = merged_route(
        runner,
        asking_reply(
            first_asks,
            merged_item("no hat", "negative", flag=False, depends_on=NO_ENTITY),
            *CONFLICT,
        ),
        asking_reply(
            second_asks, merged_item("no hat", "negative", flag=True, depends_on=NO_ENTITY)
        ),
    )
    outcome = merged_run(runner(route, "no hat"))
    assert outcome.failure == REPAIR_RAISED_EDIT_FLAG and not outcome.ledger_trusted
    assert outcome.reply is None and len(route.calls) == 2
    assert all(not flag for _text, flag in negatives(outcome))


@MERGED_RUNNERS
def test_a_merged_repair_keeps_a_first_reply_flag_beside_its_own_question(runner: Any) -> None:
    route = merged_route(
        runner,
        asking_reply(
            NONE, merged_item("no hat", "negative", flag=True, depends_on=NO_ENTITY), *CONFLICT
        ),
        asking_reply(USABLE, merged_item("no hat", "negative", flag=True, depends_on=NO_ENTITY)),
    )
    outcome = merged_run(runner(route, "no hat"))
    assert outcome.failure is None and outcome.ledger_trusted
    assert negatives(outcome) == [("no hat", True)]
    assert outcome.ledger.clarification == USABLE


def test_the_one_v17_prompt_carries_both_instructions_in_the_agreed_order() -> None:
    rendered = render_requirement_planner_prompt(
        planner_invocation(raw=VASE, allow_cloud=True),
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
    )
    text = rendered.system_text
    instructions = (
        "Set requested_edit true only on a removal/swap's negative and command event",
        "Each command event (requested_edit true) supplies covered_by",
        "Only if truly unclear add clarification: interpretation usable if one best reading "
        "is executable, none if no reading is; question is one short line in the prompt's "
        "language.",
        "Never merely from caution.",
    )
    offsets = [text.index(instruction) for instruction in instructions]
    assert offsets == sorted(offsets)
    assert rendered.prompt_revision == "REQUIREMENT_LEDGER_V28"
    assert (
        json.loads(rendered.user_text)["output_schema_revision"] == "requirement-planner-wire-v13"
    )

    schema = rendered.response_schema
    clarification = schema["properties"]["clarification"]
    assert "clarification" not in schema["required"]
    assert set(clarification["required"]) == {"interpretation", "question"}
    assert clarification["properties"]["interpretation"] == {
        "type": "string",
        "enum": ["usable", "none"],
    }
    assert clarification["properties"]["question"] == {"type": "string"}
    independent, dependent = schema["properties"]["requirements"]["items"]["anyOf"]
    assert {"requested_edit", "covered_by"}.isdisjoint(independent["properties"])
    assert dependent["properties"]["requested_edit"] == {"type": "boolean"}
    assert {"negative", "event"} <= set(dependent["properties"]["kind"]["enum"])
    assert dependent["properties"]["covered_by"]["items"]["type"] == "integer"
    assert {"requested_edit", "covered_by"}.isdisjoint(dependent["required"])
