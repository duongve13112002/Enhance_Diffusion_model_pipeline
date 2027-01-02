"""T64 slice F: the bounded retry of an explicit rate-limit reply on the Gemini VLM lane.

Labelled doubles only: a fake SDK client, a frozen loop clock that only a wait moves, a real ledger
file below the project-local temp root and an owned dummy key. No network and no paid call. Each
group names the attack class it closes: what is retried, the provider's advice, the deadline and the
authority during the wait, the reserved budget, the identity of retry rows, and failures between
two attempts.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import closing, suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from google.genai import errors as genai_errors
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction import gemini_client_pin
from image_correction.gemini_vlm_ledger import (
    GeminiVlmBudgetExhaustedError,
    GeminiVlmCallLedger,
    GeminiVlmLedgerError,
)
from image_correction.gemini_vlm_provider import (
    RETRY_STOP_JOB_ENDED,
    RETRY_STOP_NO_ADVICE,
    RETRY_STOP_NOT_AUTHORIZED,
    RETRY_STOP_PAST_DEADLINE,
    RETRY_STOP_SPENT,
    RETRY_STOP_TOO_LONG,
)
from image_correction.gemini_vlm_settings import GEMINI_VLM_STAGE_MODES
from image_correction.gemini_vlm_usd import GeminiUsdCall, price_for, worst_case_cost
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import (
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.gemini_vlm_fixtures import LEDGER_PATH, Clock, job_digest, manifest_for
from tests.unit.test_gemini_vlm_provider import IMAGES, Rig, make_rig, request_for, response

pytestmark = pytest.mark.usefixtures("no_network")

RETRIES = "transport.max_retries"
LONGEST = "transport.max_retry_after_seconds"
RETRY_INFO = "type.googleapis.com/google.rpc.RetryInfo"


# --- doubles ---


class LoopClock:
    """The loop's time: frozen, moved only by a wait. ``during`` runs inside each wait."""

    def __init__(self) -> None:
        self.now = 1_000.0
        self.waits: list[float] = []
        self.during: Callable[[], object] = lambda: None

    def install(self) -> None:
        asyncio.get_running_loop().time = lambda: self.now  # type: ignore[method-assign]

    async def sleep(self, delay: float) -> None:
        self.waits.append(delay)
        self.now += delay
        self.during()
        await asyncio.sleep(0)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> LoopClock:
    """The wait of the Gemini client pin sleeps on the double; the rest of asyncio is real."""

    return clocked(monkeypatch)


def clocked(monkeypatch: pytest.MonkeyPatch) -> LoopClock:
    made = LoopClock()
    names = {name: getattr(asyncio, name) for name in dir(asyncio) if not name.startswith("__")}
    double = SimpleNamespace(**{**names, "sleep": made.sleep})
    monkeypatch.setattr(gemini_client_pin, "asyncio", double)
    return made


def http_error(
    code: int, *retry_after: str, details: list[Any] | None = None
) -> genai_errors.APIError:
    """The SDK's own typed error of an HTTP status, with the raw response it keeps."""

    kind = {4: genai_errors.ClientError, 5: genai_errors.ServerError}[code // 100]
    body = {"error": {"code": code, "message": "test", "status": "TEST", "details": details or []}}
    headers = [(b"retry-after", value.encode()) for value in retry_after]
    return kind(code, body, httpx.Response(code, headers=headers))


def limited(*retry_after: str, **kwargs: Any) -> genai_errors.APIError:
    return http_error(429, *(retry_after or ("2",)), **kwargs)


class Script:
    """One behaviour per send, the last one repeated: an exception is raised, the rest returned."""

    def __init__(self, *steps: Any) -> None:
        self.steps = steps
        self.sends = 0

    async def __call__(self) -> Any:
        step = self.steps[min(self.sends, len(self.steps) - 1)]
        self.sends += 1
        if isinstance(step, BaseException):
            raise step
        return step


async def one_call(
    rig: Any,
    clock: LoopClock,
    *,
    job: int = 0,
    index: int | None = None,
    role_cap: int | None = None,
    deadline_seconds: float = 20.0,
    is_active: Callable[[], bool] | None = None,
    seen: ReplyCapture | None = None,
) -> Any:
    """Request ``index`` (default: the job's own) of registered job ``job``."""

    clock.install()
    provider = rig.provider
    digest = job_digest(job)
    assert provider.admission_refusal(allow_cloud=True, original_prompt_sha256=digest) is None
    return await provider.complete(
        request_for(job if index is None else index),
        lambda payload: payload,
        job_id=f"job-{job}",
        deadline=clock.now + deadline_seconds,
        role_cap=role_cap,
        seen=seen if seen is not None else ReplyCapture(),
        is_active=is_active,
    )


def run(rig: Any, clock: LoopClock, **kwargs: Any) -> Any:
    return asyncio.run(one_call(rig, clock, **kwargs))


def fails(rig: Any, clock: LoopClock, **kwargs: Any) -> PlannerProviderError:
    with pytest.raises(PlannerProviderError) as raised:
        run(rig, clock, **kwargs)
    return raised.value


def stops(rig: Rig) -> list[object]:
    """The closed stop reasons the rows carry, oldest first."""

    return [receipt["retry_stop"] for _, receipt in rig.rows() if "retry_stop" in receipt]


def query(root: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(root / LEDGER_PATH)) as connection:
        return connection.execute(sql).fetchall()


# --- what is retried, how often and how long ---


def test_a_rate_limited_call_waits_as_told_and_succeeds_on_its_second_row(
    project_tmp: Path, clock: LoopClock
) -> None:
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 2})
    seen = ReplyCapture()

    reply = run(rig, clock, seen=seen)

    assert reply.content and seen.sent
    assert script.sends == 2 and clock.waits == [3.0]
    assert rig.states() == ["api_error", "succeeded", "cancelled"]
    (_, refused), (_, answered), _ = rig.rows()
    assert refused["failure_code"] == "rate_limited" and "failure_code" not in answered
    assert stops(rig) == []
    # One pinned client serves every attempt, and every attempt keeps the SDK's own retry off.
    assert len(rig.builds) == 1 and [client.closed for client in rig.clients] == [["aio", "sync"]]
    assert all(
        call["config"].http_options.retry_options.attempts == 1
        and call["config"].http_options.base_url == rig.builds[0]["http_options"].base_url
        for call in rig.calls
    )


@pytest.mark.parametrize("retries", [0, 1, 2, 3])
def test_the_profile_decides_how_often_a_limited_call_is_sent(
    project_tmp: Path, clock: LoopClock, retries: int
) -> None:
    script = Script(limited())
    rig = make_rig(project_tmp, script, **{RETRIES: retries})

    error = fails(rig, clock)

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED and error.request_sent
    assert script.sends == 1 + retries and clock.waits == [2.0] * retries
    assert rig.states() == ["api_error"] * (1 + retries)
    assert stops(rig) == ([RETRY_STOP_SPENT] if retries else [])


@pytest.mark.parametrize(
    ("longest", "advice", "waits"),
    [(5.0, "5", [5.0]), (4.5, "5", []), (9.0, "9", [9.0]), (20.0, "0", [])],
)
def test_the_profile_decides_how_long_a_call_may_wait(
    project_tmp: Path, clock: LoopClock, longest: float, advice: str, waits: list[float]
) -> None:
    script = Script(limited(advice), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1, LONGEST: longest})

    if float(advice) > longest:
        assert fails(rig, clock).outcome is PlannerAttemptOutcome.RATE_LIMITED
        assert script.sends == 1 and rig.states() == ["api_error", "cancelled"]
        assert stops(rig) == [RETRY_STOP_TOO_LONG]
    else:
        run(rig, clock)
        assert script.sends == 2 and rig.states() == ["api_error", "succeeded"]
    assert clock.waits == waits


@pytest.mark.parametrize(
    "step",
    [
        pytest.param(TimeoutError(), id="timeout"),
        pytest.param(httpx.ReadTimeout("test"), id="sdk-timeout"),
        pytest.param(httpx.ConnectError("test"), id="lost-connection"),
        pytest.param(http_error(400, "1"), id="bad-request"),
        pytest.param(http_error(403, "1"), id="forbidden"),
        pytest.param(http_error(408, "1"), id="request-timeout"),
        pytest.param(http_error(500, "1"), id="server-500"),
        pytest.param(http_error(503, "1"), id="server-503"),
        pytest.param(http_error(504, "1"), id="server-504"),
        pytest.param(RuntimeError("429 RESOURCE_EXHAUSTED retry-after: 1"), id="quota-words"),
        pytest.param(response(finish="SAFETY"), id="safety-stop"),
        pytest.param(response(block_reason="SAFETY", candidates=[]), id="blocked-prompt"),
        pytest.param(response("{not json"), id="malformed-reply"),
        pytest.param(response(model_version="gemini-other"), id="another-model"),
    ],
)
def test_no_other_failure_is_ever_sent_again(
    project_tmp: Path, clock: LoopClock, step: object
) -> None:
    script = Script(step, response())
    rig = make_rig(project_tmp, script, **{RETRIES: 3})

    try:
        # A reply of another model comes back, marked as no evidence.
        assert run(rig, clock).identity_verified is False
    except PlannerProviderError as error:
        assert error.outcome is not PlannerAttemptOutcome.RATE_LIMITED

    assert script.sends == 1 and clock.waits == [] and stops(rig) == []
    assert rig.states()[0] != "cancelled" and rig.states()[1:] == ["cancelled"] * 3


def test_a_failure_of_another_kind_ends_a_started_retry(
    project_tmp: Path, clock: LoopClock
) -> None:
    script = Script(limited("1"), http_error(503, "1"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 3})

    fails(rig, clock)

    assert script.sends == 2 and clock.waits == [1.0]
    assert rig.states()[0] == "api_error" and rig.states()[2:] == ["cancelled"] * 2


# --- the provider's advice ---


@pytest.mark.parametrize(
    "error",
    [
        http_error(429),
        limited("soon"),
        limited("-1"),
        limited("1.5"),
        limited("1", "1"),
        limited("\u0663"),  # a digit outside ASCII
        limited("9" * 200),
        limited("1", details=[{"@type": RETRY_INFO, "retryDelay": "-1s"}]),
        limited("1", details=[{"@type": RETRY_INFO, "retryDelay": 1}]),
        limited("1", details=[{"@type": RETRY_INFO}]),
        http_error(429, details=[{"@type": "other", "retryDelay": "1s"}]),
        http_error(429, details=["1s", None]),
        genai_errors.ClientError(429, {"error": "1s"}),
    ],
    ids=lambda _: "",
)
def test_a_missing_or_unclear_wait_is_no_permission_to_retry(
    project_tmp: Path, clock: LoopClock, error: Exception
) -> None:
    script = Script(error, response())
    rig = make_rig(project_tmp, script, **{RETRIES: 2})

    assert fails(rig, clock).outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert script.sends == 1 and clock.waits == []
    assert rig.states() == ["api_error", "cancelled", "cancelled"]
    assert stops(rig) == [RETRY_STOP_NO_ADVICE]


@pytest.mark.parametrize(
    ("error", "waited"),
    [
        (http_error(429, details=[{"@type": RETRY_INFO, "retryDelay": "4s"}]), 4.0),
        (http_error(429, details=[{"@type": RETRY_INFO, "retryDelay": "0.25s"}]), 0.25),
        (limited("2", details=[{"@type": RETRY_INFO, "retryDelay": "6s"}]), 6.0),
        (limited("7", details=[{"@type": RETRY_INFO, "retryDelay": "6s"}]), 7.0),
    ],
    ids=["body", "fraction", "longer-body", "longer-header"],
)
def test_the_longer_of_the_header_and_the_body_advice_holds(
    project_tmp: Path, clock: LoopClock, error: Exception, waited: float
) -> None:
    rig = make_rig(project_tmp, Script(error, response()), **{RETRIES: 1})

    run(rig, clock)

    assert clock.waits == [waited]


# --- the deadline and the authority during the wait ---


@pytest.mark.parametrize("deadline_seconds", [2.0, 3.0])
def test_a_wait_that_reaches_the_job_deadline_is_not_started(
    project_tmp: Path, clock: LoopClock, deadline_seconds: float
) -> None:
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})

    error = fails(rig, clock, deadline_seconds=deadline_seconds)

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert script.sends == 1 and clock.waits == []
    assert rig.states() == ["api_error", "cancelled"]
    assert stops(rig) == [RETRY_STOP_PAST_DEADLINE]


def test_all_attempts_share_one_absolute_deadline(project_tmp: Path, clock: LoopClock) -> None:
    script = Script(limited("4"))
    rig = make_rig(project_tmp, script, **{RETRIES: 3})

    fails(rig, clock, deadline_seconds=10.0)

    # 4 s and 8 s fit; the third wait would end at 12 s.
    assert script.sends == 3 and clock.waits == [4.0, 4.0]
    assert stops(rig) == [RETRY_STOP_PAST_DEADLINE]
    timeouts = [call["config"].http_options.timeout for call in rig.calls]
    assert timeouts == [10_000, 6_000, 2_000]


def test_a_deadline_that_passes_inside_the_wait_ends_the_call(
    project_tmp: Path, clock: LoopClock
) -> None:
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})
    clock.during = lambda: setattr(clock, "now", clock.now + 60)  # the host slept longer

    error = fails(rig, clock)

    assert error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED and error.request_sent
    assert script.sends == 1 and rig.states() == ["api_error", "cancelled"]
    assert stops(rig) == [RETRY_STOP_JOB_ENDED]


def test_a_cancel_inside_the_wait_sends_nothing_more_and_releases_the_rows(
    project_tmp: Path, clock: LoopClock
) -> None:
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 3})

    async def cancelled() -> None:
        task = asyncio.create_task(one_call(rig, clock))
        clock.during = task.cancel
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancelled())

    assert script.sends == 1
    assert rig.states() == ["api_error", "cancelled", "cancelled", "cancelled"]
    assert rig.clients[0].closed == ["aio", "sync"]


def test_a_cancel_that_arrives_with_the_refusal_starts_no_wait(
    project_tmp: Path, clock: LoopClock
) -> None:
    rig = make_rig(project_tmp, None, **{RETRIES: 1})
    sends: list[int] = []

    async def cancelled() -> None:
        task = asyncio.create_task(one_call(rig, clock))

        async def refuse() -> Any:
            sends.append(1)
            task.cancel()
            raise limited("3")

        rig.behaviour = refuse
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancelled())

    assert sends == [1] and clock.waits == []
    assert rig.states() == ["api_error", "cancelled"]


def test_a_job_that_ends_inside_the_wait_is_not_sent_again(
    project_tmp: Path, clock: LoopClock
) -> None:
    active = [True]
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})
    clock.during = lambda: active.__setitem__(0, False)

    error = fails(rig, clock, is_active=lambda: active[0])

    assert error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED and error.request_sent
    assert script.sends == 1 and rig.states() == ["api_error", "cancelled"]
    assert stops(rig) == [RETRY_STOP_JOB_ENDED]


def test_a_job_that_ends_after_the_retry_mark_releases_only_the_unsent_retry(
    project_tmp: Path, clock: LoopClock
) -> None:
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})
    after_wait = iter((True, True, False))  # the dispatch mark asks twice, the send once more

    fails(rig, clock, is_active=lambda: not clock.waits or next(after_wait))

    assert list(after_wait) == [] and script.sends == 1
    # The refused attempt was sent: it stays as it is. The retry never left and costs nothing.
    assert rig.states() == ["api_error", "cancelled"]


@pytest.mark.parametrize("change", ["limit", "window-id", "witness"])
def test_a_window_that_changed_inside_the_wait_authorizes_no_retry(
    project_tmp: Path, clock: LoopClock, change: str
) -> None:
    script = Script(limited("3"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})

    def changed() -> None:
        if change == "limit":
            # Another process runs the same window under a profile with another limit.
            raw = fx.with_changes({RETRIES: 1, "window.max_window_calls": 40})
            settings, manifest = manifest_for(raw)
            other = GeminiVlmCallLedger(
                ProjectPaths(project_tmp), settings, manifest, clock=Clock()
            )
            fx.reserve(other, 5)
        elif change == "window-id":
            with closing(sqlite3.connect(project_tmp / LEDGER_PATH)) as connection, connection:
                connection.execute("UPDATE gemini_vlm_windows SET arm_id='another-window'")
        else:
            (witness,) = (project_tmp / LEDGER_PATH).parent.glob("*.witness")
            witness.write_text("{}", encoding="utf-8")

    clock.during = changed

    error = fails(rig, clock)

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert script.sends == 1 and rig.states()[0] == "api_error"
    if change == "limit":
        assert rig.states()[1] == "cancelled" and stops(rig) == [RETRY_STOP_NOT_AUTHORIZED]


# --- the reserved budget ---


def test_two_jobs_that_race_for_one_window_never_share_a_promised_retry(
    project_tmp: Path, clock: LoopClock
) -> None:
    script = Script(limited("1"))
    rig = make_rig(project_tmp, script, **{RETRIES: 1, "window.max_window_calls": 5}, jobs=2)

    async def three() -> list[Any]:
        calls = [one_call(rig, clock, job=index % 2, index=index) for index in range(3)]
        return await asyncio.gather(*calls, return_exceptions=True)

    codes = [error.escalation_failure_code for error in asyncio.run(three())]

    assert codes.count(PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED) == 1
    assert script.sends == 4 and rig.states() == ["api_error"] * 4
    # The refused reservation left nothing behind: the ledger still works.
    assert rig.ledger.window_status().used == 4  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("changes", "same_job", "role_cap"),
    [
        pytest.param({"max_calls_per_job": 3}, True, None, id="job"),
        pytest.param({"stage_limits.concept_select": 3}, False, None, id="stage"),
        pytest.param(
            {
                "max_calls_per_job": 3,
                "max_calls_per_day": 3,
                "stage_limits.concept_select": 3,
            },
            False,
            None,
            id="day",
        ),
        pytest.param({"window.max_window_calls": 3}, True, None, id="window"),
        pytest.param({"max_api_errors": 3}, False, None, id="error-stop"),
        pytest.param({}, True, 3, id="role"),
    ],
)
def test_a_call_whose_worst_case_does_not_fit_is_refused_before_the_first_send(
    project_tmp: Path,
    clock: LoopClock,
    changes: dict[str, Any],
    same_job: bool,
    role_cap: int | None,
) -> None:
    """Each limit has three places. A limited call holds two; one place is no room for the next."""

    script = Script(limited("1"))
    jobs = 1 if "window.max_window_calls" in changes else 3
    rig = make_rig(project_tmp, script, **{RETRIES: 1, **changes}, jobs=jobs)
    fails(rig, clock, role_cap=role_cap)
    assert script.sends == 2

    later = {"job": 0, "index": 1} if same_job else {"job": 1}
    refused = fails(rig, clock, role_cap=role_cap, **later)

    assert refused.escalation_failure_code is not None
    assert script.sends == 2 and rig.states() == ["api_error", "api_error"]


def worst_case(root: Path) -> float:
    """The USD worst case of one attempt of ``request_for``, from the row it was admitted under."""

    rig = make_rig(root, response())
    clock = LoopClock()
    run(rig, clock)
    ((model, upper, output, thinking),) = query(
        root,
        "SELECT model_id, input_tokens_upper, max_output_tokens, thinking_tokens_upper "
        "FROM gemini_vlm_reservations",
    )
    settings, _ = manifest_for(fx.raw_settings())
    call = GeminiUsdCall(model, upper, output, thinking, 1)
    return float(worst_case_cost(price_for(settings.usd, model), call))


@pytest.mark.parametrize(("attempts_paid", "admitted"), [(1.5, False), (2.5, True)])
def test_the_month_must_hold_the_worst_case_of_every_attempt(
    project_tmp: Path, clock: LoopClock, attempts_paid: float, admitted: bool
) -> None:
    credit = attempts_paid * worst_case(project_tmp / "one")
    script = Script(limited("1"), response())
    rig = make_rig(
        project_tmp / "two",
        script,
        **{RETRIES: 1, "usd.monthly_credit_usd": {"2033-05": credit, "2033-06": credit}},
    )

    if admitted:
        run(rig, clock)
        # The refused attempt stays charged at its worst case: no second call fits.
        script.steps, script.sends = (response(),), 0
        assert fails(rig, clock, job=1).escalation_failure_code is (
            PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
        )
    else:
        assert fails(rig, clock).escalation_failure_code is (
            PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
        )
    assert script.sends == 0 and "reserved" not in rig.states()


@pytest.mark.parametrize(("retries", "later_calls"), [(0, 4), (1, 1)])
def test_a_limited_attempt_holds_its_place_in_the_job_cap_only_with_retries(
    project_tmp: Path, clock: LoopClock, retries: int, later_calls: int
) -> None:
    """``max_retries: 0`` keeps the rule of a refused call; a profile with retries charges it."""

    rig = make_rig(project_tmp, **{RETRIES: retries})
    ledger = rig.ledger
    for row in rows_of(fx.reserve(ledger, 0, job=0)):
        ledger.dispatch(row)
        ledger.settle(row, "api_error")
    admitted = 0
    for index in range(1, 9):
        try:
            fx.reserve(ledger, index, job=0)
        except GeminiVlmBudgetExhaustedError:
            break
        admitted += 1

    assert admitted == later_calls


def rows_of(reservation: Any) -> tuple[Any, ...]:
    return (reservation, *reservation.retries)


# --- the identity of retry rows ---


def test_the_rows_of_one_call_read_as_one_call(project_tmp: Path, clock: LoopClock) -> None:
    changes = {RETRIES: 1, "window.max_window_calls": 9}
    rig = make_rig(project_tmp, Script(limited("1")), jobs=4, **changes)

    fails(rig, clock)

    assert len(query(project_tmp, "SELECT call_id FROM gemini_vlm_reservations")) == 2
    assert rig.ledger.job_calls("job-0") == 1
    assert rig.ledger.job_calls("job-0", stage="concept_select") == 1
    assert rig.ledger.job_calls("job-0", stage="count") == 0
    assert set(rig.ledger.job_call_ids("job-0", stage="concept_select")) == {"gemini-vlm:0"}
    # Seven window places are left: three whole calls of two attempts.
    assert rig.provider.window_remaining() == 3


def test_a_preview_weighs_every_attempt_of_every_planned_call(project_tmp: Path) -> None:
    ledger = fx.build(project_tmp, **{RETRIES: 1, "window.max_window_calls": 5, "jobs": 5})

    fits = ledger.batch_capacity("concept_select", [fx.usd_call()] * 2)
    over = ledger.batch_capacity("concept_select", [fx.usd_call()] * 3)

    assert (fits.calls, fits.attempts, fits.refusal) == (2, 4, None)
    assert fits.usd_worst_case == pytest.approx(4 * fx.CALL_COST_USD)
    assert (over.attempts, over.refusal is None) == (6, False)


def test_a_retry_row_can_be_neither_reserved_nor_sent_by_name(project_tmp: Path) -> None:
    ledger = fx.build(project_tmp, **{RETRIES: 1})
    reservation = fx.reserve(ledger, 0)
    (retry,) = reservation.retries

    with pytest.raises(GeminiVlmLedgerError):
        ledger.reserve(
            retry.call_id,
            retry.request_sha256,
            retry.stage,
            "job-0",
            job_mode=fx.MODE,
            original_sha256=job_digest(0),
            usd_call=fx.usd_call(),
            role_cap=None,
        )
    # A replay of the call names the stored row and hands out neither its token nor a retry.
    replay = fx.reserve(ledger, 0)
    assert replay.created is False and replay.retries == () and replay.commit_token == ""


@pytest.mark.parametrize("before", ["reserved", "dispatch_started", "succeeded", "ambiguous"])
def test_the_ledger_marks_a_retry_only_after_a_recorded_refusal(
    project_tmp: Path, before: str
) -> None:
    ledger = fx.build(project_tmp, **{RETRIES: 1})
    first = fx.reserve(ledger, 0)
    (retry,) = first.retries
    if before != "reserved":
        ledger.dispatch(first)
    if before in {"succeeded", "ambiguous"}:
        ledger.settle(first, before)

    with pytest.raises(GeminiVlmLedgerError):
        ledger.dispatch(retry)

    assert query(
        project_tmp, f"SELECT state FROM gemini_vlm_reservations WHERE call_id='{retry.call_id}'"
    ) == [("reserved",)]


# --- failures between two attempts ---


def test_an_unrecorded_refusal_is_never_followed_by_a_send(
    project_tmp: Path, clock: LoopClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = Script(limited("1"), response())
    rig = make_rig(project_tmp, script, **{RETRIES: 1})
    settle = rig.ledger.settle

    def broken(reservation: Any, state: str, *args: Any, **kwargs: Any) -> Any:
        if state == "api_error":
            raise GeminiVlmLedgerError()
        return settle(reservation, state, *args, **kwargs)

    monkeypatch.setattr(rig.ledger, "settle", broken)

    fails(rig, clock)

    assert script.sends == 1 and clock.waits == []
    # The sent attempt stays counted at its worst case; the unused one is released.
    assert rig.states() == ["dispatch_started", "cancelled"]


def test_a_failed_release_keeps_the_unused_rows_charged(
    project_tmp: Path, clock: LoopClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(project_tmp, Script(response()), **{RETRIES: 2})
    settle = rig.ledger.settle

    def broken(reservation: Any, state: str, *args: Any, **kwargs: Any) -> Any:
        if state == "cancelled":
            raise GeminiVlmLedgerError()
        return settle(reservation, state, *args, **kwargs)

    monkeypatch.setattr(rig.ledger, "settle", broken)

    run(rig, clock)

    assert rig.states() == ["succeeded", "reserved", "reserved"]
    assert rig.clients[0].closed == ["aio", "sync"]


# --- every stage through the one transport ---


@pytest.mark.parametrize(
    "stage",
    [
        "generation_verifier",
        "concept_select",
        "count",
        "mark_inventory",
        "edit_planner",
        "edit_verifier",
    ],
)
def test_every_stage_retries_through_the_one_transport(
    project_tmp: Path, clock: LoopClock, stage: str
) -> None:
    script = Script(limited("2"), response())
    changes = {
        RETRIES: 1,
        "stages": [stage],
        "stage_limits": {stage: 20},
        "send_images": True,
        "images": IMAGES,
    }
    if stage == "edit_planner":
        changes["edit_planner"] = {"repair_attempts": 0}
    mode = GEMINI_VLM_STAGE_MODES[stage]
    rig = make_rig(project_tmp, script, stage=stage, job_mode=mode, overrides=changes)

    run(rig, clock, is_active=lambda: True)

    assert script.sends == 2 and clock.waits == [2.0]
    assert query(
        project_tmp, "SELECT stage, state FROM gemini_vlm_reservations ORDER BY rowid"
    ) == [(stage, "api_error"), (stage, "succeeded")]


# --- the invariant ---


def steps() -> st.SearchStrategy[Any]:
    """What one send can meet: the limited reply that allows a retry, and what ends the call."""

    return st.one_of(
        st.builds(limited, st.just("1")),
        st.builds(limited, st.just("60")),
        st.builds(http_error, st.just(429)),
        st.builds(http_error, st.just(503), st.just("1")),
        st.builds(TimeoutError),
        st.builds(response),
        st.builds(response, st.just("{not json")),
    )


@st.composite
def worlds(draw: st.DrawFn) -> dict[str, Any]:
    retries = draw(st.integers(0, 2))
    attempts = 1 + retries
    day = draw(st.integers(attempts, 9))
    window = draw(st.integers(attempts, 9))
    return {
        "retries": retries,
        "day": day,
        "window": window,
        "stage": draw(st.integers(attempts, day)),
        "job": draw(st.integers(attempts, day)),
        "errors": draw(st.integers(attempts, 9)),
        "role": draw(st.none() | st.integers(1, 9)),
        "credit": draw(st.floats(0.5, 9.5)),
        "jobs": draw(st.lists(st.integers(0, 1), min_size=1, max_size=5)),
        "steps": draw(st.lists(steps(), min_size=1, max_size=8)),
        "together": draw(st.booleans()),
    }


@pytest.fixture(scope="module")
def attempt_cost(tmp_path_factory: pytest.TempPathFactory) -> float:
    return worst_case(tmp_path_factory.mktemp("cost") / "one")


@hypothesis_settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(world=worlds())
def test_no_interleaving_passes_a_cap_or_sends_without_a_row(
    tmp_path_factory: pytest.TempPathFactory, attempt_cost: float, world: dict[str, Any]
) -> None:
    root = tmp_path_factory.mktemp("world") / "root"
    credit = world["credit"] * attempt_cost
    script = Script(*world["steps"])
    registered = fx.job_count(
        {"window.max_window_calls": world["window"], RETRIES: world["retries"]}, 2
    )
    rig = make_rig(
        root,
        script,
        jobs=registered,
        **{
            RETRIES: world["retries"],
            "max_calls_per_job": world["job"],
            "max_calls_per_day": world["day"],
            "max_calls_per_key_per_day": world["day"],
            "stage_limits.concept_select": world["stage"],
            "window.max_window_calls": world["window"],
            "max_api_errors": world["errors"],
            "usd.monthly_credit_usd": {"2033-05": credit, "2033-06": credit},
        },
    )

    async def spend(index: int, job: int, clock: LoopClock) -> None:
        with suppress(PlannerProviderError):
            await one_call(rig, clock, job=job % registered, index=index, role_cap=world["role"])

    with pytest.MonkeyPatch.context() as patch:
        clock = clocked(patch)

        async def all_jobs() -> None:
            calls = [spend(index, job, clock) for index, job in enumerate(world["jobs"])]
            if world["together"]:
                await asyncio.gather(*(asyncio.create_task(item) for item in calls))
            else:
                for item in calls:
                    await item

        asyncio.run(all_jobs())

    rows = query(
        root,
        "SELECT job_id, state, COALESCE(json_extract(receipt_json, '$.failure_code'), '') "
        "FROM gemini_vlm_reservations",
    )
    sent = [row for row in rows if row[1] != "cancelled"]
    charged = [row for row in sent if row[1] != "api_error" or world["retries"]]
    assert script.sends == len(sent) and {row[1] for row in rows} <= {
        "succeeded",
        "ambiguous",
        "api_error",
        "cancelled",
    }
    assert len(sent) <= world["window"]
    assert len(charged) <= min(world["day"], world["stage"])
    assert sum(row[1] == "api_error" for row in sent) <= world["errors"]
    for job in {row[0] for row in rows}:
        held = sum(row[0] == job for row in charged)
        assert held <= world["job"] and (world["role"] is None or held <= world["role"])
    unpriced = sum(row[1] != "succeeded" for row in charged)
    assert unpriced * attempt_cost <= credit
    assert len(rows) <= len(world["jobs"]) * (1 + world["retries"])
