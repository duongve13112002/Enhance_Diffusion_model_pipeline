"""T64 slice F repair: a retry leaves only while everything its reservation was admitted on holds.

Labelled doubles only, as in ``test_gemini_vlm_retry``: a fake SDK client, a frozen loop clock, a
real ledger file below the project-local temp root. No network and no paid call. The groups are the
bug classes of the review: the spend period that ends during a wait, the ownership of a row, the
live grant (also at the handoff), the unit of a cap, the footprint of a ledger without retries, and
the room of a window.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction.config import ConfigurationError, RuntimeSettings
from image_correction.gemini_vlm_ledger import (
    GeminiVlmBudgetExhaustedError,
    GeminiVlmCallLedger,
    GeminiVlmLedgerError,
    GeminiVlmPeriodEndedError,
    GeminiVlmReservation,
)
from image_correction.gemini_vlm_manifest import gemini_manifest_document, parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import (
    RETRY_STOP_NOT_AUTHORIZED,
    RETRY_STOP_PERIOD_ENDED,
    gemini_provider_from_settings,
)
from image_correction.gemini_vlm_usd import GeminiVlmError
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.vlm_providers import ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.gemini_vlm_fixtures import LEDGER_PATH, Clock, job_digest, manifest_for
from tests.unit.test_gemini_edit_profiles import composed, edit_overlay_raw, with_path
from tests.unit.test_gemini_vlm_provider import (
    IMAGES,
    FakeClient,
    SpyLoader,
    make_rig,
    resolved_for,
    response,
    write_key,
)
from tests.unit.test_gemini_vlm_retry import (
    RETRIES,
    LoopClock,
    Script,
    clocked,
    fails,
    limited,
    one_call,
    query,
    run,
    stops,
)
from tests.unit.test_vlm_gaps_1a_count import count_raw

pytestmark = pytest.mark.usefixtures("no_network")

CREDIT = "usd.monthly_credit_usd"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> LoopClock:
    return clocked(monkeypatch)


def follow(rig: Any, clock: LoopClock, start: float) -> None:
    """The ledger's wall clock reads ``start`` now and moves with the loop's waits."""

    origin = clock.now
    rig.ledger._clock = lambda: start + clock.now - origin


def wall(*moment: int) -> float:
    return datetime(*moment, tzinfo=UTC).timestamp()  # type: ignore[arg-type, misc]


def retry_stopped(rig: Any, clock: LoopClock, reason: str, **kwargs: Any) -> None:
    """One send, the retry refused for ``reason``, its row released and the refusal charged."""

    error = fails(rig, clock, **kwargs)
    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED and error.request_sent
    assert rig.behaviour.sends == 1 and len(clock.waits) == 1
    assert rig.states() == ["api_error", "cancelled"] and stops(rig) == [reason]


# --- finding 1: the period the hold was priced in ends during the wait ---


@pytest.mark.parametrize("june", [0.0, 10.0], ids=["no-june-credit", "june-credit"])
@pytest.mark.parametrize(
    ("zone", "start"),
    [("UTC", (2033, 5, 31, 23, 59, 59)), ("Etc/GMT-7", (2033, 5, 31, 16, 59, 59))],
    ids=["utc", "profile-zone"],
)
def test_a_hold_of_a_past_month_is_not_sent(
    project_tmp: Path,
    clock: LoopClock,
    zone: str,
    start: tuple[int, ...],
    june: float,
) -> None:
    script = Script(limited("2"), response())
    changes = {RETRIES: 1, CREDIT: {"2033-05": 10.0, "2033-06": june}, "usd.time_zone": zone}
    rig = make_rig(project_tmp, script, **changes)
    follow(rig, clock, wall(*start))

    retry_stopped(rig, clock, RETRY_STOP_PERIOD_ENDED)


@pytest.mark.parametrize(("pacing", "sends"), [("even_daily", 1), ("off", 2)])
def test_a_new_day_ends_a_retry_only_when_the_credit_is_paced_by_the_day(
    project_tmp: Path,
    clock: LoopClock,
    pacing: str,
    sends: int,
) -> None:
    script = Script(limited("2"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1, "usd.pacing": pacing})
    follow(rig, clock, wall(2033, 5, 18, 23, 59, 59))

    if sends == 1:
        retry_stopped(rig, clock, RETRY_STOP_PERIOD_ENDED)
    else:
        run(rig, clock)
        assert script.sends == 2 and rig.states() == ["api_error", "succeeded"]


@pytest.mark.parametrize(("wait", "sent"), [(1, True), (2, False), (3, False)])
def test_a_hold_that_left_the_rolling_window_is_not_sent(
    project_tmp: Path,
    clock: LoopClock,
    wait: int,
    sent: bool,
) -> None:
    script = Script(limited(str(wait)), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1, "day_window_seconds": 2})
    follow(rig, clock, wall(2033, 5, 18))

    if sent:
        run(rig, clock)
        assert script.sends == 2
    else:
        retry_stopped(rig, clock, RETRY_STOP_PERIOD_ENDED)


def test_a_clock_that_stepped_back_to_an_unfunded_month_sends_no_retry(
    project_tmp: Path,
    clock: LoopClock,
) -> None:
    rig = make_rig(project_tmp, Script(limited("2"), response()), **{RETRIES: 1})
    follow(rig, clock, wall(2033, 5, 1))
    clock.during = lambda: setattr(rig.ledger, "_clock", lambda: wall(2033, 4, 30))

    retry_stopped(rig, clock, RETRY_STOP_PERIOD_ENDED)


def test_a_retry_counts_in_the_rolling_window_from_its_own_send(
    project_tmp: Path, clock: LoopClock
) -> None:
    """Sends at 0 s and 6 s: at 11 s only the first has left a window of ten seconds."""

    limits = {"max_calls_per_day": 2, "max_calls_per_key_per_day": 2, "max_calls_per_job": 2}
    changes = {RETRIES: 1, "day_window_seconds": 10, "stage_limits.concept_select": 2}
    rig = make_rig(project_tmp, Script(limited("6"), response()), **changes, **limits)
    follow(rig, clock, wall(2033, 5, 18))
    run(rig, clock)
    clock.now += 5

    assert fails(rig, clock, job=1).escalation_failure_code is not None
    assert rig.behaviour.sends == 2

    clock.now += 5  # The retry's own send is ten seconds old now.
    run(rig, clock, job=1)


@example(window=10, cap=2, calls=[(0, [6]), (5, [1])])
@hypothesis_settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    window=st.integers(1, 12),
    cap=st.integers(2, 4),
    calls=st.lists(
        st.tuples(st.integers(0, 12), st.lists(st.integers(0, 12), max_size=2)),
        min_size=2,
        max_size=5,
    ),
)
def test_no_rolling_window_ever_holds_more_sends_than_its_cap(
    tmp_path_factory: pytest.TempPathFactory,
    window: int,
    cap: int,
    calls: list[tuple[int, list[int]]],
) -> None:
    """Calls after any pause, each refused with any advised waits and then answered."""

    root = tmp_path_factory.mktemp("rolling") / "root"
    limits = {"max_calls_per_day": cap, "max_calls_per_key_per_day": cap, "max_calls_per_job": cap}
    changes = {RETRIES: 1, "day_window_seconds": window, "stage_limits.concept_select": cap}
    rig = make_rig(root, None, **changes, **limits)
    sent: list[float] = []
    with pytest.MonkeyPatch.context() as patch:
        clock = clocked(patch)
        follow(rig, clock, wall(2033, 5, 18))
        for index, (pause, waits) in enumerate(calls):
            clock.now += pause
            script = Script(*(limited(str(wait)) for wait in waits), response())

            async def send(script: Script = script) -> Any:
                sent.append(clock.now)
                return await script()

            rig.behaviour = send
            with suppress(PlannerProviderError):
                run(rig, clock, job=index, deadline_seconds=60.0)

    assert sent and all(sum(at <= other < at + window for other in sent) <= cap for at in sent)


# --- the clock: no date in the ledger is ever behind an earlier one ---


def capped(cap: int, *, retries: int, window: int = 10) -> dict[str, Any]:
    """A rolling window of ``window`` seconds that holds ``cap`` sends."""

    return {
        RETRIES: retries,
        "day_window_seconds": window,
        "max_calls_per_job": cap,
        "max_calls_per_day": cap,
        "max_calls_per_key_per_day": cap,
        "stage_limits.concept_select": cap,
    }


def charged_offsets(root: Path, start: float) -> list[float]:
    """The dates of the rows that stay charged, in seconds after ``start``."""

    sql = "SELECT reserved_at FROM gemini_vlm_reservations WHERE state != 'cancelled'"
    return sorted(at - start for (at,) in query(root, sql))


def test_a_retry_behind_the_latest_send_is_refused(project_tmp: Path, clock: LoopClock) -> None:
    """Sends at 0, 1 and 11 s fill the window; the last retry would leave at 9 s."""

    script = Script(limited("1"), response(), limited("1"), response())
    rig = make_rig(project_tmp, script, **capped(2, retries=1))
    wall_clock = rig.ledger._clock = Clock()
    start = wall_clock.now
    clock.during = lambda: setattr(wall_clock, "now", start + 1)
    run(rig, clock)
    wall_clock.now = start + 11
    clock.during = lambda: setattr(wall_clock, "now", start + 9)

    error = fails(rig, clock, job=1)

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED and script.sends == 3
    assert rig.states() == ["api_error", "succeeded", "api_error", "cancelled"]
    assert stops(rig) == [RETRY_STOP_PERIOD_ENDED]
    assert charged_offsets(project_tmp, start) == [0, 1, 11]


def test_a_retry_behind_the_sends_of_another_job_is_refused(
    project_tmp: Path, clock: LoopClock
) -> None:
    """The first job sends at 0 s and waits; another sends twice at 11 s; the retry would leave at
    9 s, later than its own hold and behind both."""

    script = Script(limited("9"), limited("0"), response(), response())
    rig = make_rig(project_tmp, script, **capped(2, retries=1))
    wall_clock = rig.ledger._clock = Clock()
    start = wall_clock.now

    def other_job() -> None:
        clock.during = lambda: None
        wall_clock.now = start + 11
        with ThreadPoolExecutor(1) as pool:
            pool.submit(run, rig, clock, job=1).result()
        wall_clock.now = start + 9

    clock.during = other_job
    error = fails(rig, clock)

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED and script.sends == 3
    assert rig.states() == ["api_error", "cancelled", "api_error", "succeeded"]
    assert stops(rig) == [RETRY_STOP_PERIOD_ENDED]
    assert charged_offsets(project_tmp, start) == [0, 11, 11]


@pytest.mark.parametrize("moment", ["reservation", "mark"])
def test_a_first_attempt_behind_the_latest_send_is_refused(
    project_tmp: Path, clock: LoopClock, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    script = Script(response())
    rig = make_rig(project_tmp, script)
    wall_clock = rig.ledger._clock = Clock()
    run(rig, clock)
    spent = rig.ledger.usd_status().month_spend

    if moment == "reservation":
        wall_clock.now -= 1
        with pytest.raises(ProviderSetupError):
            run(rig, clock, job=1)
        assert rig.states() == ["succeeded"]
    else:
        reserve = rig.ledger.reserve

        def reserved(*args: Any, **kwargs: Any) -> Any:
            result = reserve(*args, **kwargs)
            wall_clock.now -= 1
            return result

        monkeypatch.setattr(rig.ledger, "reserve", reserved)
        assert fails(rig, clock, job=1).outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
        assert rig.states() == ["succeeded", "cancelled"]

    assert script.sends == 1 and rig.ledger.usd_status().month_spend == spent


def test_a_late_first_mark_counts_from_the_mark(project_tmp: Path) -> None:
    wall_clock = Clock()
    ledger = fx.build(project_tmp, wall_clock, **capped(1, retries=0))
    first = fx.reserve(ledger, 0)
    wall_clock.now += 9
    ledger.dispatch(first)

    wall_clock.now += 1  # Ten seconds after the reservation, one after the mark.
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        fx.reserve(ledger, 1)
    wall_clock.now += 9
    assert fx.reserve(ledger, 1).created


def test_a_first_attempt_whose_hold_left_the_window_is_not_marked(project_tmp: Path) -> None:
    wall_clock = Clock()
    ledger = fx.build(project_tmp, wall_clock, **capped(1, retries=0))
    first = fx.reserve(ledger, 0)
    wall_clock.now += 10

    with pytest.raises(GeminiVlmPeriodEndedError):
        ledger.dispatch(first)

    assert ledger.counts() == {"reserved": 1}


@pytest.mark.parametrize(("june", "sent"), [(0.0, False), (10.0, True)])
def test_a_first_attempt_marked_in_a_new_month_is_weighed_in_that_month(
    project_tmp: Path, june: float, sent: bool
) -> None:
    wall_clock = Clock(wall(2033, 5, 31, 23, 59, 59))
    ledger = fx.build(project_tmp, wall_clock, **{CREDIT: {"2033-05": 10.0, "2033-06": june}})
    first = fx.reserve(ledger, 0)
    wall_clock.now += 1

    if sent:
        ledger.dispatch(first)
        assert ledger.usd_status().month_spend > 0
    else:
        with pytest.raises(GeminiVlmPeriodEndedError):
            ledger.dispatch(first)
        assert ledger.counts() == {"reserved": 1}


def test_a_reservation_that_waited_for_the_lock_is_dated_after_the_wait(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another caller reserves a second later while this one waits: no clock stepped back."""

    wall_clock = Clock()
    ahead, waiting = (fx.build(project_tmp, wall_clock) for _ in range(2))
    transaction = waiting._transaction

    @contextmanager
    def waited() -> Iterator[Any]:
        wall_clock.now += 1
        fx.reserve(ahead, 0)
        with transaction() as connection:
            yield connection

    monkeypatch.setattr(waiting, "_transaction", waited)

    assert fx.reserve(waiting, 1).created


@example(  # Sends at 0, 1, 11 and, refused, 9.
    retries=1,
    cap=2,
    window=10,
    steps=[(0, None), (0, 0), (1, 0), (10, None), (0, 0), (-2, 0)],
)
@example(  # Sends at 0, 11, 11 and, refused, 9.
    retries=1,
    cap=2,
    window=10,
    steps=[(0, None), (0, 0), (11, None), (0, 1), (0, 1), (-2, 0)],
)
@example(  # A first mark nine seconds after its reservation.
    retries=0, cap=1, window=10, steps=[(0, None), (9, 0), (1, None), (0, 0)]
)
@hypothesis_settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    retries=st.integers(0, 1),
    cap=st.integers(2, 4),
    window=st.integers(1, 12),
    steps=st.lists(
        st.tuples(st.integers(-12, 12), st.none() | st.integers(0, 3)), min_size=4, max_size=14
    ),
)
def test_no_clock_sequence_puts_more_sends_in_a_window_than_its_cap(
    tmp_path_factory: pytest.TempPathFactory,
    retries: int,
    cap: int,
    window: int,
    steps: list[tuple[int, int | None]],
) -> None:
    """Each step moves the clock, also back, then reserves a call (``None``) or marks the next
    attempt of an open one. A refused step leaves every row as it was."""

    root = tmp_path_factory.mktemp("clock") / "root"
    wall_clock = Clock()
    ledger = fx.build(root, wall_clock, **capped(cap, retries=retries, window=window))
    waiting: list[list[Any]] = []
    sent: list[float] = []
    for index, (move, pick) in enumerate(steps):
        wall_clock.now += move
        before = ledger.counts()
        try:
            if pick is None:
                first = fx.reserve(ledger, index)
                waiting.append([first, *first.retries])
                continue
            if not waiting:
                continue
            attempts = waiting[pick % len(waiting)]
            ledger.dispatch(attempts[0])
        except GeminiVlmLedgerError:
            assert ledger.counts() == before
            continue
        sent.append(wall_clock.now)
        ledger.settle(attempts.pop(0), "api_error" if attempts else "succeeded")
        waiting = [rows for rows in waiting if rows]

    assert sent == sorted(sent)
    assert all(sum(at <= other < at + window for other in sent) <= cap for at in sent)


# --- the interval between the mark of a retry and the transport ---


def charged(rig: Any) -> int:
    """The places a call holds in the day cap; each one is charged in USD too."""

    with rig.ledger._transaction() as connection:
        spends = rig.ledger._usd_spends(connection)
    capacity = rig.ledger.batch_capacity("concept_select", [fx.usd_call()])
    assert len(spends) == capacity.day_attempts_used and all(item.cost > 0 for item in spends)
    return len(spends)


@pytest.mark.parametrize(
    ("ending", "step", "guarded"),
    [
        *(
            (ending, step, guarded)
            for ending in ("deadline", "cancel", "withdrawn")
            for step in ("dispatch", "recheck")
            for guarded in (False, True)
        ),
        # The request is built before the handoff.
        ("late-request", "dispatch", False),
        ("late-request", "dispatch", True),
        ("broken-request", "dispatch", False),
        ("broken-request", "dispatch", True),
        # An unguarded caller has no stop but a cancel or its admission.
        ("stop", "dispatch", True),
        ("stop", "recheck", True),
    ],
)
def test_a_marked_retry_that_never_reached_the_transport_is_released(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
    step: str,
    guarded: bool,
) -> None:
    """The ending arrives while the ledger ``step`` of the retry returns."""

    script = Script(limited("1"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})
    real, contents = getattr(rig.ledger, step), rig.provider._contents
    deadline = clock.now + 5
    active, marked = [True], []

    async def ended() -> BaseException | None:
        context = contextvars.copy_context()
        loop = asyncio.get_running_loop()

        def mark(reservation: Any, *args: Any) -> None:
            real(reservation, *args)
            if reservation.follows is None:
                return
            marked.append(reservation)
            if ending == "deadline":
                clock.now = deadline
            elif ending == "cancel":
                loop.call_soon_threadsafe(task.cancel)
            elif ending == "stop":
                active[0] = False
            elif ending == "withdrawn":
                context.run(withdraw, rig, "cleared")

        def build(*args: Any) -> Any:
            if marked and ending == "late-request":
                clock.now = deadline
            if marked and ending == "broken-request":
                raise RuntimeError("test")
            return contents(*args)

        monkeypatch.setattr(rig.ledger, step, mark)
        monkeypatch.setattr(rig.provider, "_contents", build)
        guard = (lambda: active[0]) if guarded else None
        call = one_call(rig, clock, deadline_seconds=5.0, is_active=guard)
        task = asyncio.create_task(call, context=context)
        (result,) = await asyncio.gather(task, return_exceptions=True)
        return result

    error = asyncio.run(ended())

    expected = asyncio.CancelledError if ending == "cancel" else PlannerProviderError
    assert isinstance(error, expected) and len(marked) == 1
    assert script.sends == 1 and rig.states() == ["api_error", "cancelled"]
    assert charged(rig) == 1


@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize("ending", ["deadline", "cancel"])
def test_a_retry_that_reached_the_transport_stays_charged(
    project_tmp: Path, clock: LoopClock, ending: str, guarded: bool
) -> None:
    rig = make_rig(project_tmp, None, **{RETRIES: 1})
    sends: list[int] = []

    async def ended() -> BaseException | None:
        async def answer() -> Any:
            sends.append(1)
            if len(sends) == 1:
                raise limited("1")
            if ending == "cancel":
                task.cancel()
            else:
                clock.now += 60
            await asyncio.sleep(3600)

        rig.behaviour = answer
        guard = (lambda: True) if guarded else None
        task = asyncio.create_task(one_call(rig, clock, is_active=guard))
        (result,) = await asyncio.gather(task, return_exceptions=True)
        return result

    error = asyncio.run(ended())

    expected = asyncio.CancelledError if ending == "cancel" else PlannerProviderError
    assert isinstance(error, expected)
    assert len(sends) == 2 and rig.states() == ["api_error", "ambiguous"] and charged(rig) == 2


# --- the handoff: the durable grant is read again after the mark ---

# The worst case of one call of the rig, and the price of the usage its reply reports.
WORST_USD, REPLY_USD = 0.00212, 0.00015
HANDOFF_TEST_WAIT_SECONDS = 30


def spent_usd(rig: Any) -> float:
    with rig.ledger._transaction() as connection:
        return float(sum(item.cost for item in rig.ledger._usd_spends(connection)))


def regrant(root: Path, changes: dict[str, Any], jobs: list[int]) -> GeminiVlmCallLedger:
    """A second handle on the ledger, opened with other registered jobs, from its own thread."""

    def opened() -> GeminiVlmCallLedger:
        listed = other_manifest({RETRIES: 1, **changes}, jobs)
        return GeminiVlmCallLedger(ProjectPaths(root), *listed, clock=Clock())

    with ThreadPoolExecutor(1) as pool:
        return pool.submit(opened).result()


def replace_grant(rig: Any, how: str) -> None:
    """Withdraw the running job's grant the way another process can."""

    sql = "SELECT event, manifest_sha256 FROM gemini_vlm_window_limits ORDER BY seq DESC LIMIT 1"
    before = query(rig.root, sql)
    if how == "pinned-file":  # The ledger keeps its record; only the file it pins has changed.
        rig.ledger._reload_manifest = lambda: other_manifest({RETRIES: 1}, [1, 2])[1]
        return
    regrant(rig.root, {"max_calls_per_job": 3} if how == "other-limits" else {}, [1, 2])
    after = query(rig.root, sql)
    assert after[0][0] == "granted" and after != before


def interrupt(
    rig: Any,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    attempt: int,
    act: Any,
) -> list[str]:
    """Run ``act`` once at ``moment`` of the given attempt (0: the first) of the next call."""

    step = "dispatch" if moment == "after-mark" else "recheck"
    real = getattr(rig.ledger, step)
    acted: list[str] = []

    def interrupted(reservation: Any, *args: Any) -> None:
        mine = (reservation.follows is not None) == bool(attempt)
        if mine and moment == "before-handoff":
            acted.append(moment)
            act()
        real(reservation, *args)
        if mine and moment != "before-handoff":
            acted.append(moment)
            act()

    monkeypatch.setattr(rig.ledger, step, interrupted)
    return acted


def guard_of(guarded: bool) -> Any:
    return (lambda: True) if guarded else None


@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize("how", ["other-jobs", "other-limits", "pinned-file"])
@pytest.mark.parametrize("moment", ["after-mark", "before-handoff", "after-handoff"])
def test_a_grant_replaced_after_the_retry_mark_is_seen_at_the_handoff(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    how: str,
    guarded: bool,
) -> None:
    """A replacement under the same ceiling refuses the retry up to the handoff; after it the send
    is final and stays charged."""

    rig = make_rig(project_tmp, Script(limited("1"), response()), **{RETRIES: 1})
    acted = interrupt(rig, monkeypatch, moment, 1, lambda: replace_grant(rig, how))

    if moment == "after-handoff":
        run(rig, clock, is_active=guard_of(guarded))
        assert rig.behaviour.sends == 2 and rig.states() == ["api_error", "succeeded"]
        assert charged(rig) == 2 and spent_usd(rig) == pytest.approx(WORST_USD + REPLY_USD)
    else:
        retry_stopped(rig, clock, RETRY_STOP_NOT_AUTHORIZED, is_active=guard_of(guarded))
        assert charged(rig) == 1 and spent_usd(rig) == pytest.approx(WORST_USD)
    assert acted == [moment]


@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize("how", ["other-jobs", "other-limits", "pinned-file"])
@pytest.mark.parametrize("moment", ["after-mark", "before-handoff", "after-handoff"])
def test_a_grant_replaced_after_the_first_mark_is_seen_at_the_handoff(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    how: str,
    guarded: bool,
) -> None:
    """A first attempt that is refused left nothing behind: both rows of the call are released."""

    rig = make_rig(project_tmp, Script(response()), **{RETRIES: 1})
    acted = interrupt(rig, monkeypatch, moment, 0, lambda: replace_grant(rig, how))

    if moment == "after-handoff":
        run(rig, clock, is_active=guard_of(guarded))
        assert rig.behaviour.sends == 1 and rig.states() == ["succeeded", "cancelled"]
        assert charged(rig) == 1 and spent_usd(rig) == pytest.approx(REPLY_USD)
    else:
        error = fails(rig, clock, is_active=guard_of(guarded))
        assert error.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE and not error.request_sent
        assert rig.behaviour.sends == 0 and rig.states() == ["cancelled", "cancelled"]
        assert charged(rig) == 0 and spent_usd(rig) == 0
    assert acted == [moment]


@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize("moment", ["after-mark", "before-handoff"])
def test_the_same_grant_opened_again_at_the_handoff_keeps_the_retry(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    guarded: bool,
) -> None:
    rig = make_rig(project_tmp, Script(limited("1"), response()), **{RETRIES: 1})
    same_jobs = list(range(8))
    acted = interrupt(rig, monkeypatch, moment, 1, lambda: regrant(project_tmp, {}, same_jobs))

    run(rig, clock, is_active=guard_of(guarded))

    assert acted == [moment] and rig.behaviour.sends == 2
    assert rig.states() == ["api_error", "succeeded"] and charged(rig) == 2


@pytest.mark.parametrize("attempt", [0, 1])
def test_a_withdrawal_that_holds_the_lock_first_is_seen_by_the_waiting_handoff(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    attempt: int,
) -> None:
    """The other handle has written its grant but not committed it when the handoff starts."""

    other = regrant(project_tmp, {}, [1, 2])
    rig = make_rig(project_tmp, Script(limited("1"), response()), **{RETRIES: 1})
    written = threading.Event()

    def withdrawn() -> None:
        with other._transaction() as connection:
            other._record_grant(connection, other._now())
            written.set()
            time.sleep(0.3)  # The handoff starts and waits for the lock.

    with ThreadPoolExecutor(1) as pool:
        pending: list[Any] = []

        def started() -> None:
            pending.append(pool.submit(withdrawn))
            assert written.wait(20)

        interrupt(rig, monkeypatch, "before-handoff", attempt, started)
        fails(rig, clock)
        pending[0].result()

    assert rig.behaviour.sends == attempt and charged(rig) == attempt
    assert rig.states()[-1] == "cancelled"


@pytest.mark.parametrize("attempt", [0, 1], ids=["first", "retry"])
@pytest.mark.parametrize(
    ("ending", "guarded"),
    [
        pytest.param("cancel", False, id="cancel-unguarded"),
        pytest.param("cancel", True, id="cancel-guarded"),
        pytest.param("deadline", False, id="deadline-unguarded"),
        pytest.param("deadline", True, id="deadline-guarded"),
        pytest.param("stop", True, id="stop-guarded"),
    ],
)
def test_an_attempt_ending_while_recheck_waits_for_a_writer_is_released(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    attempt: int,
    ending: str,
    guarded: bool,
) -> None:
    """Interrupt the provider at BEGIN IMMEDIATE while a second handle owns the write lock."""

    script = Script(limited("1"), response()) if attempt else Script(response())
    retry_settings: dict[str, Any] = {RETRIES: 1}
    rig = make_rig(project_tmp, script, **retry_settings)
    other = regrant(project_tmp, {}, list(range(8)))
    ready, locked, beginning = (threading.Event() for _ in range(3))
    recheck, connect = rig.ledger.recheck, rig.ledger._sqlite.connect

    def trace(sql: str) -> None:
        if sql == "BEGIN IMMEDIATE":
            beginning.set()

    def traced_connect(*args: Any, **kwargs: Any) -> Any:
        connection = connect(*args, **kwargs)
        if locked.is_set():
            connection.set_trace_callback(trace)
        return connection

    def paused_recheck(reservation: GeminiVlmReservation) -> None:
        if (reservation.follows is not None) == bool(attempt):
            ready.set()
            assert locked.wait(HANDOFF_TEST_WAIT_SECONDS)
        recheck(reservation)

    monkeypatch.setattr(rig.ledger._sqlite, "connect", traced_connect)
    monkeypatch.setattr(rig.ledger, "recheck", paused_recheck)

    async def end_at_the_lock() -> BaseException:
        active = True
        guard = (lambda: active) if guarded else None
        deadline_seconds = 10.0
        task = asyncio.create_task(
            one_call(rig, clock, deadline_seconds=deadline_seconds, is_active=guard)
        )
        assert await asyncio.to_thread(ready.wait, HANDOFF_TEST_WAIT_SECONDS)
        with other._transaction():
            locked.set()
            assert await asyncio.to_thread(beginning.wait, HANDOFF_TEST_WAIT_SECONDS)
            assert not task.done() and script.sends == attempt
            if ending == "cancel":
                task.cancel()
            elif ending == "deadline":
                clock.now += deadline_seconds
                wait_until = time.monotonic() + HANDOFF_TEST_WAIT_SECONDS
                while not task.cancelling():
                    assert time.monotonic() < wait_until
                    await asyncio.sleep(0)
            else:
                active = False
        try:
            await task
        except (asyncio.CancelledError, PlannerProviderError) as error:
            return error
        pytest.fail("the attempt completed after it was interrupted")

    error = asyncio.run(end_at_the_lock())

    if ending == "cancel":
        assert isinstance(error, asyncio.CancelledError)
    else:
        assert isinstance(error, PlannerProviderError)
        assert error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    expected = (
        (1, 1, WORST_USD, ["api_error", "cancelled"])
        if attempt
        else (0, 0, 0.0, ["cancelled", "cancelled"])
    )
    observed = (script.sends, charged(rig), spent_usd(rig), rig.states())
    assert observed == expected, repr(observed)


def test_only_a_row_this_ledger_object_marked_is_handed_off(project_tmp: Path) -> None:
    ledger, elsewhere = (fx.build(project_tmp, **{RETRIES: 1}) for _ in range(2))
    unmarked, mine, foreign, settled = (fx.reserve(ledger, index) for index in range(4))
    for row in (mine, settled):
        ledger.dispatch(row)
    elsewhere.dispatch(foreign)
    ledger.settle(settled, "succeeded")
    before = ledger.counts()

    ledger.recheck(mine)
    for row in (unmarked, foreign, settled, fx.reserve(ledger, 1)):
        with pytest.raises(GeminiVlmLedgerError):
            ledger.recheck(row)

    assert ledger.counts() == before


def test_a_ledger_without_retries_has_no_handoff_step(
    project_tmp: Path, clock: LoopClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its limit history records no job list, so there is no durable grant to compare."""

    rig = make_rig(project_tmp, Script(response()))
    acted = interrupt(rig, monkeypatch, "before-handoff", 0, lambda: None)

    run(rig, clock)

    assert acted == [] and rig.states() == ["succeeded"]


# --- finding 2: a row belongs to the caller that created it ---


@pytest.mark.parametrize("retries", [0, 1])
@pytest.mark.parametrize("moment", ["reserve", "dispatch"])
@pytest.mark.parametrize("guarded", ["creator", "duplicate", "both", "none"])
def test_a_duplicate_of_an_admitted_call_never_sends_settles_or_releases_it(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
    retries: int,
    moment: str,
    guarded: str,
) -> None:
    """The duplicate runs to its end just after the creator's reservation or its mark."""

    script = Script(response())
    rig = make_rig(project_tmp, script, **{RETRIES: retries})
    real = getattr(rig.ledger, moment)
    duplicates: list[PlannerProviderError] = []

    def guard(caller: str) -> Any:
        return (lambda: True) if guarded in (caller, "both") else None

    def interleaved(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        if not duplicates:
            monkeypatch.setattr(rig.ledger, moment, real)
            duplicates.append(fails(rig, clock, is_active=guard("duplicate")))
        return result

    monkeypatch.setattr(rig.ledger, moment, interleaved)
    reply = run(rig, clock, is_active=guard("creator"))

    assert reply.content and script.sends == 1
    assert duplicates[0].outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert rig.states() == ["succeeded", *["cancelled"] * retries]
    with rig.ledger._transaction() as connection:
        (spend,) = rig.ledger._usd_spends(connection)
    assert spend.cost > 0


@pytest.mark.parametrize("marked", [False, True])
def test_only_the_creator_can_mark_settle_or_release_a_row(project_tmp: Path, marked: bool) -> None:
    ledger = fx.build(project_tmp)
    owner = fx.reserve(ledger, 0)
    other = fx.reserve(ledger, 0)
    if marked:
        ledger.dispatch(owner)
    before = ledger.counts()

    with pytest.raises(GeminiVlmLedgerError):
        ledger.dispatch(other)
    for state in ("succeeded", "ambiguous", "api_error", "cancelled"):
        with pytest.raises(GeminiVlmLedgerError):
            ledger.settle(other, state, unsent_after_mark=True)

    assert other.commit_token == "" and ledger.counts() == before


def test_a_release_after_the_mark_needs_the_mark_of_the_same_ledger_object(
    project_tmp: Path,
) -> None:
    """A mark made elsewhere, or used twice, may stand for a request that left."""

    ledger = fx.build(project_tmp)
    mine, foreign, twice = (fx.reserve(ledger, index) for index in range(3))
    ledger.dispatch(mine)
    fx.build(project_tmp).dispatch(foreign)
    ledger.dispatch(twice)
    with pytest.raises(GeminiVlmLedgerError):
        ledger.dispatch(foreign)
    with pytest.raises(GeminiVlmLedgerError):
        ledger.dispatch(twice)

    ledger.settle(mine, "cancelled", unsent_after_mark=True)
    for row in (foreign, twice):
        with pytest.raises(GeminiVlmLedgerError):
            ledger.settle(row, "cancelled", unsent_after_mark=True)

    assert query(project_tmp, "SELECT state FROM gemini_vlm_reservations ORDER BY rowid") == [
        ("cancelled",),
        ("dispatch_started",),
        ("dispatch_started",),
    ]


# --- finding 3: the live grant ---


def other_manifest(changes: dict[str, Any], jobs: list[int]) -> Any:
    """Settings and job list of the same window and limits with other registered jobs."""

    listed = [(fx.MODE, job_digest(index)) for index in jobs]
    settings, data = fx.bound(fx.with_changes(changes), listed)
    return settings, parse_gemini_job_manifest(data, settings)


def withdraw(rig: Any, how: str) -> None:
    """What the same task can do to its own admission."""

    cloud, job = {"cleared": (False, 0), "other-job": (True, 1)}[how]
    rig.provider.admission_refusal(allow_cloud=cloud, original_prompt_sha256=job_digest(job))


@pytest.mark.parametrize("how", ["cleared", "other-job"])
@pytest.mark.parametrize("guarded", [False, True])
def test_an_admission_withdrawn_during_the_wait_sends_no_retry(
    project_tmp: Path,
    clock: LoopClock,
    how: str,
    guarded: bool,
) -> None:
    rig = make_rig(project_tmp, Script(limited("2"), response()), **{RETRIES: 1})
    clock.during = lambda: withdraw(rig, how)

    guard = {"is_active": lambda: True} if guarded else {}
    retry_stopped(rig, clock, RETRY_STOP_NOT_AUTHORIZED, **guard)


def test_an_admission_withdrawn_at_the_retry_mark_sends_no_retry(
    project_tmp: Path,
    clock: LoopClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = make_rig(project_tmp, Script(limited("2"), response()), **{RETRIES: 1})
    context = contextvars.copy_context()
    dispatch = rig.ledger.dispatch

    def marked(reservation: Any, *args: Any) -> None:
        dispatch(reservation, *args)
        if reservation.follows is not None:
            context.run(withdraw, rig, "cleared")

    monkeypatch.setattr(rig.ledger, "dispatch", marked)

    async def call() -> None:
        coroutine = one_call(rig, clock, is_active=lambda: True)
        await asyncio.create_task(coroutine, context=context)

    with pytest.raises(PlannerProviderError) as raised:
        asyncio.run(call())

    assert raised.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert rig.behaviour.sends == 1 and rig.states() == ["api_error", "cancelled"]
    assert stops(rig) == [RETRY_STOP_NOT_AUTHORIZED]


@pytest.mark.parametrize("returns", [False, True], ids=["replaced", "replaced-and-back"])
@pytest.mark.parametrize("step", ["open", "reserve"])
def test_another_manifest_under_the_same_ceiling_ends_a_waiting_retry(
    project_tmp: Path,
    clock: LoopClock,
    step: str,
    returns: bool,
) -> None:
    """The replacement list drops the waiting job and keeps every limit."""

    changes = {RETRIES: 1}
    rig = make_rig(project_tmp, Script(limited("2"), response()), **changes)
    paths = ProjectPaths(project_tmp)
    settings, manifest = other_manifest(changes, [1, 2])
    early = GeminiVlmCallLedger(paths, settings, manifest, clock=Clock())
    # The rig's own grant is the latest again before its call starts.
    own = GeminiVlmCallLedger(paths, *manifest_for(fx.with_changes(changes)), clock=Clock())

    def replaced() -> None:
        if step == "open":
            GeminiVlmCallLedger(paths, settings, manifest, clock=Clock())
        else:
            fx.reserve(early, 5, job=1)
        if returns:
            fx.reserve(own, 6, job=3)

    clock.during = replaced
    error = fails(rig, clock)

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED and rig.behaviour.sends == 1
    assert rig.states()[:2] == ["api_error", "cancelled"]
    assert stops(rig) == [RETRY_STOP_NOT_AUTHORIZED]


@pytest.mark.parametrize("change", ["none", "job-removed", "unreadable", "missing"])
def test_the_pinned_job_list_is_read_again_before_a_retry(
    project_tmp: Path,
    clock: LoopClock,
    change: str,
) -> None:
    """Through the production factory, on the real file it pins."""

    resolved = resolved_for(project_tmp, **{RETRIES: 1})
    write_key(project_tmp, "test-dummy-gemini-key-0123456789abcdef\n")
    script = Script(limited("2"), response())
    provider = gemini_provider_from_settings(
        resolved,
        stage="concept_select",
        model_id=fx.MODEL,
        call_prefix="gv",
        client_factory=lambda **_: FakeClient(script),
        secret_loader=SpyLoader(ProjectPaths(project_tmp)),
    )
    ledger = provider._ledger
    ledger._clock = Clock()
    block = resolved.settings.gemini_vlm
    path = project_tmp / block.window.job_manifest_path

    def changed() -> None:
        if change == "job-removed":
            jobs = [(fx.MODE, job_digest(1))]
            path.write_bytes(gemini_manifest_document(fx.DECISION, jobs, block.arm_limits()))
        elif change == "unreadable":
            path.write_bytes(b"{")
        elif change == "missing":
            path.unlink()

    clock.during = changed
    with suppress(PlannerProviderError):
        asyncio.run(one_call(type("R", (), {"provider": provider}), clock))

    assert script.sends == (2 if change == "none" else 1)
    states = [state for (state,) in query(project_tmp, "SELECT state FROM gemini_vlm_reservations")]
    assert states == ["api_error", "succeeded" if change == "none" else "cancelled"]


def test_the_same_grant_opened_again_keeps_a_waiting_retry(
    project_tmp: Path,
    clock: LoopClock,
) -> None:
    rig = make_rig(project_tmp, Script(limited("2"), response()), **{RETRIES: 1})

    def reopened() -> None:
        settings, manifest = manifest_for(fx.with_changes({RETRIES: 1}))
        again = GeminiVlmCallLedger(ProjectPaths(project_tmp), settings, manifest, clock=Clock())
        fx.reserve(again, 5)

    clock.during = reopened
    run(rig, clock)

    assert rig.behaviour.sends == 2


# --- finding 4: a cap that counts attempts is used once ---


def test_the_followups_of_a_rewrite_check_count_attempts() -> None:
    raw = with_path(edit_overlay_raw(), "gemini_vlm.transport.max_retries", 2)
    raw = with_path(raw, "gemini_vlm.max_calls_per_job", 15)
    settings = RuntimeSettings.model_validate(
        with_path(raw, "count_verification.sam.concept_max_calls_per_job", 3)
    )
    assert settings.gemini_edit_check_followups() == {"edit_verifier": 3, "sam_concept": 3}

    counted = with_path(count_raw(), "count_verification.gemini.max_calls_per_job", 3)
    counted = with_path(counted, "gemini_vlm.transport.max_retries", 2)
    counted = with_path(counted, "gemini_vlm.max_calls_per_job", 12)
    followups = RuntimeSettings.model_validate(counted).gemini_edit_check_followups()
    assert followups["count"] == 3


@pytest.mark.parametrize(("room", "fits"), [(15, True), (14, False)])
@pytest.mark.parametrize("limit", ["max_calls_per_job", "window.max_window_calls"])
def test_a_job_with_exactly_enough_room_is_not_refused(
    project_tmp: Path, limit: str, room: int, fits: bool
) -> None:
    """Three attempts each: the plan (charged), two checks, one verification, one SAM call."""

    changes = {
        RETRIES: 2,
        "max_calls_per_job": 20,
        "stages": ["concept_select", "count"],
        "stage_limits": {"concept_select": 20, "count": 20},
        "send_images": True,
        "images": IMAGES,
        limit: room,
    }
    ledger = fx.build(project_tmp, jobs=1, **changes)
    plan = fx.reserve(ledger, 0)
    ledger.dispatch(plan)
    ledger.settle(plan, "succeeded")
    job = ("job-0", fx.MODE, job_digest(0))
    call = fx.usd_call()

    # The plan's two retry rows are still held, so the job has three rows on its account.
    capacity = ledger.batch_capacity(
        "concept_select", [call] * 2, job=job, followups={"count": (call, 6)}
    )

    assert (capacity.calls, capacity.attempts) == (4, 12)
    assert (capacity.refusal is None) is fits


def test_a_rest_smaller_than_one_call_reserves_nothing(project_tmp: Path) -> None:
    """A cap of four attempts admits one call of three; the rest of one is no later call."""

    ledger = fx.build(project_tmp, **{RETRIES: 2})
    job = ("job-0", fx.MODE, job_digest(0))
    call = fx.usd_call()

    capacity = ledger.batch_capacity(
        "concept_select", [call], job=job, followups={"concept_select": (call, 2)}
    )

    assert (capacity.calls, capacity.attempts) == (1, 3)


@pytest.mark.parametrize(("window", "fits"), [(18, True), (17, False)])
def test_the_registered_edits_count_the_sam_cap_once(
    project_tmp: Path, window: int, fits: bool
) -> None:
    """Two edits, each with three attempts for the plan and for the verifier and a SAM cap of
    three attempts."""

    raw = with_path(edit_overlay_raw(), "gemini_vlm.transport.max_retries", 2)
    raw = with_path(raw, "count_verification.sam.concept_max_calls_per_job", 3)
    # A job cap of twelve holds the planned calls but not the optional check beside the SAM cap.
    options: dict[str, Any] = {
        "raw": raw,
        "job_modes": ("edit", "edit"),
        "max_calls_per_job": 12,
        "window": {**raw["gemini_vlm"]["window"], "max_window_calls": window},
    }

    if fits:
        composed(project_tmp, 0, **options)
    else:
        with pytest.raises(ConfigurationError, match="manifest needs 18 calls, window allows 17"):
            composed(project_tmp, 0, **options)


# --- finding 5: a ledger without retries keeps its file ---


def schema(root: Path) -> set[str]:
    return {name for (name,) in query(root, "SELECT name FROM sqlite_master WHERE type='table'")}


def file_digest(root: Path) -> str:
    return hashlib.sha256((root / LEDGER_PATH).read_bytes()).hexdigest()


def test_a_profile_without_retries_never_gains_the_retry_table(
    project_tmp: Path,
    clock: LoopClock,
) -> None:
    """The file of a ledger without the table is read, reopened and used, and stays as it was."""

    rig = make_rig(project_tmp, Script(limited("2"), response()))
    fails(rig, clock)
    run(rig, clock, job=1)
    before, tables = file_digest(project_tmp), schema(project_tmp)
    history = query(project_tmp, "SELECT event FROM gemini_vlm_window_limits")

    for listed in ([0, 1], [0, 1, 2]):
        again = GeminiVlmCallLedger(
            ProjectPaths(project_tmp), *other_manifest({}, listed), clock=Clock()
        )
        assert again.job_calls("job-1") == 1
        assert set(again.job_call_ids("job-1", stage="concept_select")) == {"gemini-vlm:1"}
        again.batch_capacity("concept_select", [fx.usd_call()])

    assert "gemini_vlm_attempts" not in tables
    assert file_digest(project_tmp) == before and schema(project_tmp) == tables
    fx.reserve(again, 2)
    assert schema(project_tmp) == tables
    assert query(project_tmp, "SELECT event FROM gemini_vlm_window_limits") == history


def test_the_first_retry_hold_creates_the_table_and_a_refused_one_does_not(
    project_tmp: Path,
) -> None:
    old = fx.build(project_tmp)
    done = fx.reserve(old, 0)
    old.dispatch(done)
    old.settle(done, "api_error")

    ledger = fx.build(project_tmp, **{RETRIES: 1})
    with pytest.raises(GeminiVlmLedgerError):
        fx.reserve(ledger, 1, role_cap=1)
    assert "gemini_vlm_attempts" not in schema(project_tmp)

    fx.reserve(ledger, 1)
    assert "gemini_vlm_attempts" in schema(project_tmp)
    # The refused call of the time without retries keeps its old rule: it holds no place.
    assert len(query(project_tmp, "SELECT call_id FROM gemini_vlm_attempts")) == 2
    assert ledger.job_calls("job-0") == old.job_calls("job-0")


# --- finding 6: the window holds one whole call of every registered job ---


@pytest.mark.parametrize(
    ("retries", "window", "jobs", "loads"),
    [(2, 3, 2, False), (2, 5, 2, False), (2, 6, 2, True), (0, 2, 2, True), (1, None, 9, True)],
)
def test_a_manifest_must_hold_one_whole_call_of_each_job(
    retries: int, window: int | None, jobs: int, loads: bool
) -> None:
    raw = fx.with_changes({RETRIES: retries, "window.max_window_calls": window})
    settings, data = fx.bound(raw, fx.registered_jobs(jobs))

    if loads:
        assert len(parse_gemini_job_manifest(data, settings).jobs) == jobs
    else:
        with pytest.raises(GeminiVlmError, match=f"needs 6 calls .* window allows {window}"):
            parse_gemini_job_manifest(data, settings)


def test_every_job_of_a_full_window_can_still_start(
    project_tmp: Path,
    clock: LoopClock,
) -> None:
    rig = make_rig(
        project_tmp, Script(limited("1")), jobs=2, **{RETRIES: 2, "window.max_window_calls": 6}
    )

    for job in range(2):
        fails(rig, clock, job=job)

    assert rig.behaviour.sends == 6
