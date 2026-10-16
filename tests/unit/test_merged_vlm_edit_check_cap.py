"""The rewrite check is cut at ``edit_check_timeout_seconds`` (M3c review note N1, closed in M4).

Before this test, the hang cases only bounded the elapsed time by a loose constant, so a session
opened with a longer deadline (``cap * 3``) still ended in ``candidate_check_deadline``, only
later. Here the work deadline the transport receives and the real elapsed time are both bounded
by the cap plus the planner cleanup reserve. The judge is a labelled double that never answers.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.unit.test_edit_model_check import Run, good, refusal

CAP = 0.3
RESERVE = 0.05  # fast_planning's cleanup reserve
# Scheduler jitter allowed on top of the exact bound (Windows timers tick at about 15 ms).
SLACK = 0.2


@pytest.mark.parametrize(
    ("steps", "calls"), [(["hang"], 1), ([good(), "hang"], 2)], ids=["first_call", "judge_call"]
)
def test_a_hanging_model_check_is_cut_at_the_cap_not_later(
    tmp_path: Path, steps: list[object], calls: int
) -> None:
    run = Run(tmp_path, steps=steps, edit_check_timeout_seconds=CAP)

    started = time.monotonic()
    outcome = run.run()
    elapsed = time.monotonic() - started

    assert refusal(outcome) == ("candidate_check_deadline", calls)
    deadline, work_deadline = run.transport.deadlines[-1]
    # The work deadline the transport was given is the cap from the start of the check.
    assert work_deadline - started == pytest.approx(CAP, abs=SLACK)
    assert work_deadline - started < 2 * CAP
    assert deadline - work_deadline == pytest.approx(RESERVE)
    assert elapsed < CAP + RESERVE + SLACK
    assert run.transport.open_calls == 0


def test_the_cap_is_a_profile_value_not_a_constant(tmp_path: Path) -> None:
    for name in ("short", "long"):
        (tmp_path / name).mkdir()
    short = Run(tmp_path / "short", steps=["hang"], edit_check_timeout_seconds=0.2)
    longer = Run(tmp_path / "long", steps=["hang"], edit_check_timeout_seconds=0.5)

    t0 = time.monotonic()
    short.run()
    short_elapsed = time.monotonic() - t0
    t1 = time.monotonic()
    longer.run()
    long_elapsed = time.monotonic() - t1

    assert short_elapsed < 0.2 + RESERVE + SLACK
    assert 0.5 <= long_elapsed < 0.5 + RESERVE + SLACK
