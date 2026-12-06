"""The fold's second key on the merged VLM route (T-FOLD-RISKS, decision 562).

Labelled doubles only (never live evidence): the merged transport is ``TransportDouble`` and the
checker is the scripted ``Checker`` of ``test_fold_order_check``. The local merged provider answers
the check; a cloud route reply has no check (``provider_unsupported``).
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from image_correction.fold_order_check import MergedOrderCheck
from image_correction.merged_vlm_service import MergedVlmService
from image_correction.requirement_ledger import PlannerAttemptKind, RequirementPlannerPayload
from image_correction.requirement_planner import PlannerImage
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.model_ledger_fixtures import declare_all_visual_carriers
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    TransportDouble,
    fast_planning,
    settings,
    step_for,
)
from tests.unit.test_fold_order_check import (
    DEPICTION_TEXT,
    ORDER_TEXT,
    Checker,
)

IMAGE = b"\x89PNG\r\n\x1a\nfold-order-check"
SOURCE = PlannerImage(
    image_id="source-image",
    sha256=hashlib.sha256(IMAGE).hexdigest(),
    media_type="image/png",
    width=8,
    height=8,
    data=IMAGE,
)


# Every word is bound, so the merged plan is complete and trusted either way.
RM = "Remove the hat."


def plan() -> dict[str, Any]:
    flagged: dict[str, Any] = {"requested_edit": True, "change_kind": "object_remove"}
    return {
        "requirements": declare_all_visual_carriers(
            [
                {
                    "segment": 0,
                    "kind": "entity",
                    "excerpt": "the hat",
                    "change_kind": "object_remove",
                    "atomic": True,
                },
                {
                    "segment": 0,
                    "kind": "event",
                    "excerpt": "Remove",
                    "depends_on": [],
                    "negative_target": "none",
                    "atomic": True,
                    **flagged,
                },
                {
                    "segment": 0,
                    "kind": "negative",
                    "excerpt": "the hat",
                    "depends_on": [0],
                    "negative_target": 0,
                    "atomic": True,
                    **flagged,
                },
            ]
        ),
        "non_visual": [],
        "source_selectors": [],
        "coverage_complete": True,
    }


def service(checker: Checker | None, *, timeout: float = 5.0) -> tuple[MergedVlmService, Any]:
    transport = TransportDouble(default=MergedVlmDouble(gold={}, plan=plan()))
    order_check = (
        None if checker is None else MergedOrderCheck(checker, timeout)  # type: ignore[arg-type]
    )
    built = MergedVlmService(
        transport=transport,
        settings=settings(**FAST),
        planning=fast_planning(),
        escalation=None,
        order_check=order_check,
    )
    return built, transport


def edit_step(*, edit: bool = True) -> Any:
    return step_for(
        RM,
        mode="edit" if edit else "generate",
        source_image=SOURCE if edit else None,
        edit_instruction=edit,
    )


def has_event(outcome: Any) -> bool:
    return any(item.kind.value == "event" for item in outcome.ledger.requirements)


@pytest.mark.asyncio
async def test_an_order_reading_folds_the_merged_plan_and_binds_the_evidence() -> None:
    checker = Checker([ORDER_TEXT])
    built, _ = service(checker)
    outcome = await built.run(edit_step())
    assert len(checker.calls) == 1 and checker.calls[0]["attempt"] == "normal"
    assert not has_event(outcome)
    evidence = outcome.attempts[-1].order_check
    assert evidence is not None and (evidence.outcome, evidence.confirmed) == ("completed", 1)
    sha = hashlib.sha256(ORDER_TEXT.encode()).hexdigest()
    assert [f.order_check_sha256 for f in outcome.ledger.folded_fragments] == [sha]


@pytest.mark.asyncio
async def test_a_depiction_reading_keeps_the_event_on_the_merged_route() -> None:
    checker = Checker([DEPICTION_TEXT])
    built, _ = service(checker)
    outcome = await built.run(edit_step())
    assert has_event(outcome) and outcome.ledger.folded_fragments == ()
    assert outcome.attempts[-1].order_check.confirmed == 0  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_a_failed_checker_keeps_the_event_on_the_merged_route() -> None:
    built, _ = service(Checker(["garbage"]))
    outcome = await built.run(edit_step())
    assert has_event(outcome) and outcome.ledger.folded_fragments == ()
    last_check = outcome.attempts[-1].order_check
    assert last_check.outcome == "response_refused"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_without_the_switch_the_merged_route_folds_on_the_flag_alone() -> None:
    built, _ = service(None)
    outcome = await built.run(edit_step())
    assert not has_event(outcome) and outcome.attempts[-1].order_check is None
    assert all(f.order_check_sha256 is None for f in outcome.ledger.folded_fragments)


@pytest.mark.asyncio
async def test_a_generation_step_never_calls_the_checker() -> None:
    checker = Checker([ORDER_TEXT])
    built, _ = service(checker)
    outcome = await built.run(edit_step(edit=False))
    assert checker.calls == [] and outcome.ledger.folded_fragments == ()
    assert outcome.attempts[-1].order_check is None


@pytest.mark.asyncio
async def test_a_cloud_route_reply_is_not_checked_and_keeps_the_event() -> None:
    checker = Checker([ORDER_TEXT])
    built, _ = service(checker)
    payload = RequirementPlannerPayload.model_validate(
        {"contract_version": "5", "stage": "requirement_planning", **plan()}
    )
    # The cloud route needs a whole Claude stack; the private method is the unit under test.
    run = await built._order_check_run(
        edit_step(), payload, PlannerAttemptKind.NORMAL, False, 10_000_000_000.0
    )
    assert run is not None
    assert checker.calls == []
    assert run.verdicts.verdicts == {}
    assert (run.evidence.outcome, run.evidence.candidates) == ("provider_unsupported", 1)


@pytest.mark.asyncio
async def test_a_slow_checker_is_cut_by_its_own_timeout_on_the_merged_route() -> None:
    checker = Checker([ORDER_TEXT], delay=5.0)
    built, _ = service(checker, timeout=0.05)
    outcome = await built.run(edit_step())
    assert has_event(outcome) and outcome.ledger.folded_fragments == ()
    last_check = outcome.attempts[-1].order_check
    assert last_check.outcome == "deadline_exceeded"  # type: ignore[union-attr]
