"""Client-side retry classes and replica choice (S0; decision 371, pre-mortem classes 2-17)."""

from __future__ import annotations

from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.service_dispatch import (
    AttemptOutcome,
    DispatchChoice,
    EndpointState,
    RetryClass,
    choose_endpoint,
    cooldown_end,
    next_attempt,
    parse_retry_after,
)
from image_correction.service_signals import CapacitySnapshot, ReadyReading

NOW = 1_000.0
TTL = 5.0


def _reading(
    *,
    limit: int = 4,
    active: int = 0,
    queue_limit: int = 8,
    depth: int = 0,
    state: str = "serving",
    ready: bool | None = None,
) -> ReadyReading:
    requests_free = max(0, limit - active)
    queue_free = max(0, queue_limit - depth)
    capacity = CapacitySnapshot.model_validate(
        {
            "state": state,
            "accepting": state == "serving",
            "saturated": requests_free == 0 or queue_free == 0,
            "requests_limit": limit,
            "requests_active": active,
            "requests_free": requests_free,
            "queue_limit": queue_limit,
            "queue_depth": depth,
            "queue_free": queue_free,
            "slots_total": 1,
            "slots_busy": 0,
            "loaded": True,
            "loading": False,
            "unit": "requests",
            "replica_id": "r1",
            "retry_after_seconds": 1,
            "cold_start_seconds_last": None,
            "cold_starts_total": 0,
        }
    )
    return ReadyReading(ready=state == "serving" if ready is None else ready, capacity=capacity)


def _endpoint(
    name: str,
    reading: ReadyReading | None = None,
    *,
    age: float = 1.0,
    cooldown_until: float = 0.0,
    in_flight: int = 0,
    sent: int = 0,
) -> EndpointState:
    read_at = None if reading is None else NOW - age
    return EndpointState(name, reading, read_at, cooldown_until, in_flight, sent)


def _choose(
    endpoints: list[EndpointState], policy: str = "least_loaded", deadline: float = NOW + 60
) -> DispatchChoice:
    return choose_endpoint(
        endpoints, now=NOW, deadline=deadline, policy=policy, capacity_ttl_seconds=TTL
    )


# --- retry classes (classes 2, 8, 9) ------------------------------------------------------


def test_paid_route_never_resends_after_ambiguous_attempt() -> None:
    for history in (["ambiguous"], ["refused_before_start", "ambiguous"]):
        assert (
            next_attempt("paid", history, idempotent=False, max_endpoint_attempts=5)
            == "stop_unknown_outcome"
        )
    assert (
        next_attempt("paid", ["refused_before_start"], idempotent=False, max_endpoint_attempts=5)
        == "resend_same_endpoint"
    )


def test_job_submission_resends_only_to_the_same_endpoint() -> None:
    for history in (["not_sent"], ["ambiguous"], ["refused_before_start", "ambiguous"]):
        decision = next_attempt(
            "job_submission", history, idempotent=False, max_endpoint_attempts=3
        )
        assert decision == "resend_same_endpoint"


def test_pure_compute_moves_endpoints_and_needs_idempotence_after_ambiguity() -> None:
    assert (
        next_attempt("pure_compute", ["not_sent"], idempotent=False, max_endpoint_attempts=3)
        == "resend_any_endpoint"
    )
    assert (
        next_attempt("pure_compute", ["ambiguous"], idempotent=False, max_endpoint_attempts=3)
        == "stop_unknown_outcome"
    )
    assert (
        next_attempt("pure_compute", ["ambiguous"], idempotent=True, max_endpoint_attempts=3)
        == "resend_any_endpoint"
    )


def test_service_starting_is_a_wait_not_a_failure() -> None:
    # A /ready 503 in state starting sets a cooldown from its Retry-After; no attempt outcome is
    # recorded, so the client waits within its deadline instead of failing or using an attempt.
    starting = _reading(state="starting")
    until = cooldown_end(NOW, parse_retry_after("7"), 1.0)
    waiting = _endpoint("a", starting, age=0.0, cooldown_until=until)
    assert _choose([waiting], deadline=NOW + 30) == DispatchChoice(None, NOW + 7, False)
    assert _choose([waiting], deadline=NOW + 5).deadline_exceeded


def test_exhaustion_after_ambiguity_reports_unknown_outcome() -> None:
    assert (
        next_attempt(
            "pure_compute",
            ["ambiguous", "refused_before_start"],
            idempotent=True,
            max_endpoint_attempts=2,
        )
        == "stop_unknown_outcome"
    )
    assert (
        next_attempt(
            "job_submission", ["not_sent", "not_sent"], idempotent=False, max_endpoint_attempts=2
        )
        == "stop_exhausted"
    )
    assert (
        next_attempt("paid", ["not_sent", "completed"], idempotent=False, max_endpoint_attempts=2)
        == "done"
    )


@pytest.mark.parametrize(
    "retry_class, outcomes, idempotent, maximum",
    [
        ("paid", ["not_sent"], True, 3),
        ("job_submission", ["not_sent"], True, 3),
        ("pure_compute", ["not_sent"], 1, 3),
        ("pure_compute", ["not_sent"], False, 0),
        ("pure_compute", ["not_sent"], False, True),
        ("pure_compute", [], False, 3),
        ("pure_compute", ["timeout"], False, 3),
        ("pure_compute", ["completed", "not_sent"], False, 3),
        ("pure_compute", ["not_sent"] * 4, False, 3),
        ("free", ["not_sent"], False, 3),
    ],
)
def test_next_attempt_refuses_invalid_input(
    retry_class: Any, outcomes: Any, idempotent: Any, maximum: Any
) -> None:
    with pytest.raises(ValueError):
        next_attempt(retry_class, outcomes, idempotent=idempotent, max_endpoint_attempts=maximum)


_RESENDS = {"resend_any_endpoint", "resend_same_endpoint"}


@given(
    retry_class=st.sampled_from(get_args(RetryClass)),
    history=st.lists(
        st.sampled_from(["not_sent", "refused_before_start", "ambiguous"]), max_size=5
    ),
    completed=st.booleans(),
    idempotent=st.booleans(),
    slack=st.integers(0, 3),
)
def test_next_attempt_invariants(
    retry_class: RetryClass,
    history: list[AttemptOutcome],
    completed: bool,
    idempotent: bool,
    slack: int,
) -> None:
    outcomes = [*history, "completed"] if completed else history
    if not outcomes:
        return
    idempotent = idempotent and retry_class == "pure_compute"
    maximum = len(outcomes) + slack
    decision = next_attempt(
        retry_class, outcomes, idempotent=idempotent, max_endpoint_attempts=maximum
    )
    ambiguous = "ambiguous" in outcomes
    assert (decision == "done") is completed
    if decision in _RESENDS:
        assert len(outcomes) < maximum
    if retry_class != "pure_compute":
        assert decision != "resend_any_endpoint"
    if ambiguous and (retry_class == "paid" or (retry_class == "pure_compute" and not idempotent)):
        assert decision not in _RESENDS
    if ambiguous:
        assert decision != "stop_exhausted"
    if not completed and not ambiguous and len(outcomes) < maximum:
        assert decision in _RESENDS


# --- Retry-After (class 17) ---------------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        ("5", 5),
        (" 5\t", 5),
        ("0", 0),
        ("9" * 128, int("9" * 128)),
        (None, None),
        ("", None),
        ("  ", None),
        ("-1", None),
        ("+5", None),
        ("5.0", None),
        ("5 5", None),
        ("1e3", None),
        (chr(0x0665), None),  # ARABIC-INDIC DIGIT FIVE: str.isdecimal() accepts it
        (chr(0xFF15), None),  # FULLWIDTH DIGIT FIVE
        ("Wed, 21 Oct 2015 07:28:00 GMT", None),
        ("9" * 129, None),
        ("\n5", None),
    ],
)
def test_parse_retry_after(value: str | None, expected: int | None) -> None:
    assert parse_retry_after(value) == expected


@given(
    seconds=st.integers(0, 10**60),
    left=st.text(" \t", max_size=3),
    right=st.text(" \t", max_size=3),
)
def test_parse_retry_after_round_trips_delay_seconds(seconds: int, left: str, right: str) -> None:
    assert parse_retry_after(f"{left}{seconds}{right}") == seconds


def test_cooldown_never_shortens_advice_and_falls_back_to_profile_value() -> None:
    assert cooldown_end(NOW, None, 2.5) == NOW + 2.5
    assert cooldown_end(NOW, 30, 2.5) == NOW + 30
    assert cooldown_end(NOW, 0, 2.5) == NOW
    for args in ((NOW, -1, 1.0), (NOW, True, 1.0), (NOW, None, 0.0), (float("nan"), None, 1.0)):
        with pytest.raises(ValueError):
            cooldown_end(*args)


# --- endpoint choice (classes 13, 14, 15) -------------------------------------------------


def test_local_in_flight_requests_are_subtracted_from_a_reading() -> None:
    busy = _endpoint("a", _reading(limit=2), sent=2)
    other = _endpoint("b", _reading(limit=4, active=3))
    assert _choose([busy, other]).endpoint == "b"


def test_least_loaded_uses_free_share_and_ordered_uses_first_admitting() -> None:
    quarter = _endpoint("a", _reading(limit=4, active=3))
    half = _endpoint("b", _reading(limit=2, active=1))
    assert _choose([quarter, half]).endpoint == "b"
    assert _choose([quarter, half], policy="ordered").endpoint == "a"
    twin = _endpoint("c", _reading(limit=2, active=1))
    assert _choose([half, twin]).endpoint == "b"


def test_cooling_saturated_unready_and_future_readings_are_never_chosen() -> None:
    cooling = _endpoint("a", _reading(), cooldown_until=NOW + 1)
    saturated = _endpoint("b", _reading(limit=1, active=1))
    stranded = _endpoint("c", _reading(ready=False))
    draining = _endpoint("d", _reading(state="draining"))
    future = _endpoint("e", _reading(), age=-1.0, in_flight=1)
    choice = _choose([cooling, saturated, stranded, draining, future])
    assert choice.endpoint is None
    assert choice.retry_at == NOW + 1


def test_stale_endpoint_is_probed_only_with_nothing_in_flight() -> None:
    fresh = _endpoint("a", _reading())
    stale_idle = _endpoint("b", _reading(), age=TTL + 1)
    stale_busy = _endpoint("c", _reading(), age=TTL + 1, in_flight=1)
    unread = _endpoint("d")
    assert _choose([stale_idle, fresh]).endpoint == "a"
    assert _choose([stale_busy, stale_idle]).endpoint == "b"
    assert _choose([stale_busy, unread]).endpoint == "d"
    assert _choose([stale_busy]).endpoint is None


def test_reading_exactly_ttl_old_is_stale_so_retry_at_is_never_now() -> None:
    # Hypothesis regression: a closed window gave retry_at == now (a busy re-evaluation).
    edge = _endpoint("a", _reading(state="draining"), age=TTL, cooldown_until=NOW - 3)
    assert _choose([edge]).endpoint == "a"
    busy = _endpoint("a", _reading(state="draining"), age=TTL, in_flight=1)
    assert _choose([busy]) == DispatchChoice(None, None, False)


def test_all_saturated_waits_and_reports_deadline() -> None:
    full = _endpoint("a", _reading(limit=1, active=1), age=1.0, in_flight=1)
    advised = _endpoint("b", None, cooldown_until=NOW + int("9" * 20))
    choice = _choose([full, advised], deadline=NOW + 10)
    assert (choice.endpoint, choice.retry_at, choice.deadline_exceeded) == (
        None,
        NOW - 1.0 + TTL,
        False,
    )
    late = _choose([full, advised], deadline=NOW + 2)
    assert late.deadline_exceeded
    assert _choose([full], deadline=NOW).deadline_exceeded


@pytest.mark.parametrize(
    "kwargs",
    [
        {"policy": "random"},
        {"capacity_ttl_seconds": 0.0},
        {"capacity_ttl_seconds": float("inf")},
        {"now": float("nan")},
        {"deadline": float("inf")},
    ],
)
def test_choose_endpoint_refuses_invalid_arguments(kwargs: dict[str, Any]) -> None:
    arguments: dict[str, Any] = {
        "now": NOW,
        "deadline": NOW + 1,
        "policy": "least_loaded",
        "capacity_ttl_seconds": TTL,
    } | kwargs
    with pytest.raises(ValueError):
        choose_endpoint([_endpoint("a")], **arguments)


def test_choose_endpoint_refuses_empty_or_duplicate_endpoints() -> None:
    for endpoints in ([], [_endpoint("a"), _endpoint("a")]):
        with pytest.raises(ValueError):
            _choose(endpoints)


@pytest.mark.parametrize(
    "args",
    [
        ("", None, None, 0.0, 0, 0),
        ("a", _reading(), None, 0.0, 0, 0),
        ("a", None, NOW, 0.0, 0, 0),
        ("a", _reading(), float("nan"), 0.0, 0, 0),
        ("a", None, None, float("inf"), 0, 0),
        ("a", None, None, 0.0, -1, 0),
        ("a", None, None, 0.0, 0, True),
    ],
)
def test_endpoint_state_refusals(args: tuple[Any, ...]) -> None:
    with pytest.raises(ValueError):
        EndpointState(*args)


# --- property: choice equals a brute-force oracle -----------------------------------------


def _oracle_admits(endpoint: EndpointState) -> bool:
    reading = endpoint.reading
    if reading is None or not reading.ready or reading.capacity.state != "serving":
        return False
    capacity = reading.capacity
    return capacity.requests_free - endpoint.sent_since_reading > 0 and capacity.queue_free > 0


def _oracle_fresh(endpoint: EndpointState) -> bool:
    return endpoint.read_at is not None and NOW - TTL < endpoint.read_at <= NOW


def _oracle_better(a: EndpointState, b: EndpointState) -> bool:
    """Whether ``a`` carries strictly less load than ``b`` (cross-multiplied, no floats)."""
    assert a.reading is not None and b.reading is not None
    first, second = a.reading.capacity, b.reading.capacity
    left = (first.requests_free - a.sent_since_reading) * second.requests_limit
    right = (second.requests_free - b.sent_since_reading) * first.requests_limit
    if left != right:
        return left > right
    if first.queue_free != second.queue_free:
        return first.queue_free > second.queue_free
    return a.in_flight < b.in_flight


@st.composite
def _endpoints(draw: st.DrawFn) -> list[EndpointState]:
    count = draw(st.integers(1, 5))
    endpoints = []
    for index in range(count):
        reading = draw(
            st.none()
            | st.builds(
                _reading,
                limit=st.integers(1, 4),
                active=st.integers(0, 5),
                queue_limit=st.integers(0, 4),
                depth=st.integers(0, 5),
                state=st.sampled_from(["serving", "draining", "starting"]),
            )
        )
        if reading is not None and reading.capacity.state == "serving" and draw(st.booleans()):
            reading = ReadyReading(ready=False, capacity=reading.capacity)
        endpoints.append(
            _endpoint(
                f"e{index}",
                reading,
                age=draw(st.sampled_from([-1.0, 0.0, 2.0, TTL, TTL + 1])),
                cooldown_until=NOW + draw(st.sampled_from([-3.0, 0.0, 4.0])),
                in_flight=draw(st.integers(0, 2)),
                sent=draw(st.integers(0, 3)),
            )
        )
    return endpoints


@given(endpoints=_endpoints(), policy=st.sampled_from(["least_loaded", "ordered"]))
def test_choice_matches_brute_force_oracle(endpoints: list[EndpointState], policy: str) -> None:
    choice = _choose(endpoints, policy=policy)
    eligible = [e for e in endpoints if e.cooldown_until <= NOW]
    candidates = [e for e in eligible if _oracle_fresh(e) and _oracle_admits(e)]
    if candidates:
        if policy == "ordered":
            expected = candidates[0]
        else:
            best = [c for c in candidates if not any(_oracle_better(o, c) for o in candidates)]
            expected = best[0]
        assert choice.endpoint == expected.name
        return
    probes = [e for e in eligible if not _oracle_fresh(e) and e.in_flight == 0]
    if probes:
        assert choice.endpoint == probes[0].name
        return
    assert choice.endpoint is None
    wakeups = [
        e.cooldown_until if e.cooldown_until > NOW else e.read_at + TTL
        for e in endpoints
        if e.cooldown_until > NOW or _oracle_fresh(e)
    ]
    assert choice.retry_at == min(wakeups, default=None)
    assert choice.retry_at is None or choice.retry_at > NOW
