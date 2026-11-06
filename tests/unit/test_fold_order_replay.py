"""CPU replay of the stored planner replies through the fold's second key (T-FOLD-RISKS).

The stored replies available in the repository are the real Haiku 5.5 reply of demo-2 edit8
(``tests/fixtures/planner_flag/edit8_reply.json``) and the shapes of the saved demo-2 edit9 and
edit10 replies (rebuilt from their attempt detail, V21, no flag on an event) plus a generation
shape. ``runs/`` is not part of this checkout, so no other stored reply exists to replay. The
checker is a labelled scripted double; the V22 flags of edit9/edit10 are SIMULATED (decision 561).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from image_correction.fold_order_types import OrderCheckVerdicts
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_order_candidates,
)
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_fold_order_check import EMPTY, verdicts
from tests.unit.test_ledger_fold import BASELINE

ROOT = Path(__file__).resolve().parents[2]
E = shapes.EDIT_PROMPT


def edit8(check: OrderCheckVerdicts | None) -> tuple[RequirementLedger, int]:
    saved = json.loads(
        (ROOT / "tests" / "fixtures" / "planner_flag" / "edit8_reply.json").read_text("utf-8")
    )
    reply = json.loads(saved["response_text"])
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "stage": "requirement_planning",
            "requirements": reply["plan"]["requirements"],
        }
    )
    ledger = ledger_from_planner_payload(
        original=shapes.envelope(E),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="claude-primary-merged",
        attempts=shapes.attempts_for(check),
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        edit_instruction=True,
        order_verdicts=check,
    )
    candidates = planner_order_candidates(shapes.envelope(E), payload, max_atomic_excerpt_units=4)
    return ledger, len(candidates)


@pytest.mark.parametrize(
    "check",
    [
        None,
        EMPTY,
        verdicts(E, ("Đổi", "order", ())),
        verdicts(E, ("Đổi", "order", ("bát mì",))),
        verdicts(E, ("Đổi", "depiction", ())),
        verdicts(E, ("Đổi", "unsure", ())),
    ],
    ids=["absent", "empty", "order-nothing", "order-takes-entity", "depiction", "unsure"],
)
def test_edit8_keeps_its_event_and_its_ledger_bytes_under_every_checker_answer(
    check: OrderCheckVerdicts | None,
) -> None:
    flag_only, count = edit8(None)
    checked, _ = edit8(check)
    assert count == 1 and ("event", "Đổi") in [
        (i.kind.value, i.text) for i in flag_only.requirements
    ]
    assert checked.folded_fragments == () and checked.sha256 == flag_only.sha256


def test_the_unflagged_saved_shapes_ask_the_checker_nothing_and_keep_their_digests() -> None:
    for rows in (shapes.EDIT10, shapes.EDIT9):
        payload = shapes.payload(E, rows)
        assert (
            planner_order_candidates(shapes.envelope(E), payload, max_atomic_excerpt_units=4) == ()
        )
        flag_only = shapes.ledger(E, rows, edit_instruction=True)
        checked = shapes.ledger(E, rows, edit_instruction=True, order_verdicts=EMPTY)
        assert checked.sha256 == flag_only.sha256 and flag_only.folded_fragments == ()


def test_a_non_edit_job_keeps_the_pinned_digests_whatever_the_verdicts_say() -> None:
    everything = verdicts(E, ("Đổi", "order", ("bát mì",)), ("thành", "order", ("bát mì",)))
    for name, rows in (("edit10", shapes.EDIT10_V22), ("edit9", shapes.EDIT9_V22)):
        ledger = shapes.ledger(E, rows, edit_instruction=False, order_verdicts=everything)
        assert ledger.sha256 == BASELINE[name] and ledger.folded_fragments == ()
    generated = shapes.ledger(
        shapes.GENERATION_PROMPT, shapes.GENERATION, edit_instruction=False, order_verdicts=EMPTY
    )
    assert generated.sha256 == BASELINE["generation"]


@pytest.mark.parametrize(
    ("rows", "expected_candidates"),
    [(shapes.EDIT10_V22_VERB, 2), (shapes.EDIT9_V22, 2)],
    ids=["edit10-simulated-v22", "edit9-simulated-v22"],
)
def test_the_simulated_v22_shapes_fold_only_when_every_flagged_event_reads_as_an_order(
    rows: tuple[shapes.Row, ...], expected_candidates: int
) -> None:
    payload = shapes.payload(E, rows)
    candidates = planner_order_candidates(shapes.envelope(E), payload, max_atomic_excerpt_units=4)
    assert len(candidates) == expected_candidates
    flag_only = shapes.ledger(E, rows, edit_instruction=True)
    assert flag_only.folded_fragments
    order = verdicts(E, ("Đổi", "order", ("bát mì",)), ("thành", "order", ("bát mì",)))
    folded = shapes.ledger(E, rows, edit_instruction=True, order_verdicts=order)
    assert [f.model_dump(exclude={"order_check_sha256"}) for f in folded.folded_fragments] == [
        f.model_dump(exclude={"order_check_sha256"}) for f in flag_only.folded_fragments
    ]
    for role in ("depiction", "unsure"):
        answer = verdicts(E, ("Đổi", role, ()), ("thành", role, ()))
        assert (
            shapes.ledger(E, rows, edit_instruction=True, order_verdicts=answer).folded_fragments
            == ()
        )
    assert (
        shapes.ledger(E, rows, edit_instruction=True, order_verdicts=EMPTY).folded_fragments == ()
    )
