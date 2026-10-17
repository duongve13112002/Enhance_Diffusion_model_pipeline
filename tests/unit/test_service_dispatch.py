"""Client-side retry classes and replica choice (S0; decision 371, pre-mortem classes 2-17)."""

from __future__ import annotations

from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.service_dispatch import (
    AttemptOutcome,
    DispatchChoice,
    DispatchPolicy,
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
POLL = 2.0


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
            # An unqueued service (queue_limit 0) fills up only by its request slots.
            "saturated": requests_free == 0 or (queue_limit > 0 and queue_free == 0),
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
    endpoints: list[EndpointState],
    policy: DispatchPolicy = "least_loaded",
    deadline: float = NOW + 60,
) -> DispatchChoice:
    return choose_endpoint(
        endpoints,
        now=NOW,
        deadline=deadline,
        policy=policy,
        capacity_poll_seconds=POLL,
        capacity_ttl_seconds=TTL,
    )


# --- retry classes (classes 2, 8, 9) ------------------------------------------------------


def test_paid_route_never_resends_after_ambiguous_attempt() -> None:
    histories: list[list[AttemptOutcome]] = [["ambiguous"], ["refused_before_start", "ambiguous"]]
    for history in histories:
        assert (
            next_attempt("paid", history, idempotent=False, max_endpoint_attempts=5)
            == "stop_unknown_outcome"
        )
    assert (
        next_attempt("paid", ["refused_before_start"], idempotent=False, max_endpoint_attempts=5)
        == "resend_same_endpoint"
    )


def test_job_submission_resends_only_to_the_same_endpoint() -> None:
    histories: list[list[AttemptOutcome]] = [
        ["not_sent"],
        ["ambiguous"],
        ["refused_before_start", "ambiguous"],
    ]
    for history in histories:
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
        == "resend_other_endpoint"
    )


def test_idempotent_pure_compute_resends_a_possibly_run_call_up_to_the_profile_total() -> None:
    # R3 S3 polish (decision 315): no source cap on ambiguous re-sends; the profile's
    # max_endpoint_attempts is the only bound of an idempotent call.
    def decide(outcomes: list[AttemptOutcome], maximum: int = 9) -> str:
        return next_attempt(
            "pure_compute", outcomes, idempotent=True, max_endpoint_attempts=maximum
        )

    assert decide(["not_sent", "ambiguous"]) == "resend_other_endpoint"
    assert decide(["ambiguous", "refused_before_start"]) == "resend_other_endpoint"
    assert decide(["ambiguous", "not_sent", "not_sent"]) == "resend_other_endpoint"
    assert decide(["ambiguous", "ambiguous"]) == "resend_other_endpoint"
    assert decide(["ambiguous", "not_sent", "ambiguous"]) == "resend_other_endpoint"
    assert decide(["ambiguous"] * 8) == "resend_other_endpoint"
    assert decide(["ambiguous", "ambiguous", "completed"]) == "done"
    # The total, not a constant, ends it; an unknown outcome is reported as such.
    assert decide(["ambiguous"] * 4, maximum=4) == "stop_unknown_outcome"
    assert decide(["ambiguous"] * 3, maximum=4) == "resend_other_endpoint"
    assert decide(["ambiguous", "ambiguous"], maximum=2) == "stop_unknown_outcome"


def test_a_call_that_is_not_idempotent_stops_at_its_first_ambiguous_attempt() -> None:
    # Safety-bound rule that survives the cap's removal: paid and non-idempotent calls are
    # never repeated after an attempt that may have run, however large the profile total.
    histories: list[list[AttemptOutcome]] = [
        ["ambiguous"],
        ["not_sent", "ambiguous"],
        ["ambiguous", "refused_before_start"],
    ]
    classes: tuple[RetryClass, ...] = ("paid", "pure_compute")
    for history in histories:
        for retry_class in classes:
            assert (
                next_attempt(retry_class, history, idempotent=False, max_endpoint_attempts=50)
                == "stop_unknown_outcome"
            )


def test_service_starting_is_a_wait_not_a_failure() -> None:
    # A /ready 503 in state starting sets a cooldown from its Retry-After; no attempt outcome is
    # recorded, so the client waits within its deadline instead of failing or using an attempt.
    starting = _reading(state="starting")
    until = cooldown_end(NOW, parse_retry_after("7"), 1.0)
    waiting = _endpoint("a", starting, age=0.0, cooldown_until=until)
    assert _choose([waiting], deadline=NOW + 30) == DispatchChoice(None, NOW + 7, False)
    assert _choose([waiting], deadline=NOW + 5).deadline_exceeded
    # Usable exactly at the deadline is too late: the deadline is exclusive.
    assert _choose([waiting], deadline=NOW + 7) == DispatchChoice(None, NOW + 7, True)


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


_RESENDS = {"resend_any_endpoint", "resend_other_endpoint", "resend_same_endpoint"}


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
    possibly_run = outcomes.count("ambiguous")
    assert (decision == "done") is completed
    if decision in _RESENDS:
        assert len(outcomes) < maximum
    if retry_class != "pure_compute":
        assert decision not in {"resend_any_endpoint", "resend_other_endpoint"}
    if ambiguous and (retry_class == "paid" or (retry_class == "pure_compute" and not idempotent)):
        assert decision not in _RESENDS
    if ambiguous:
        assert decision != "stop_exhausted"
    # Decision 315: an idempotent pure_compute call that may have run is re-sent as long as the
    # profile total has room, however many of its attempts were ambiguous.
    if (
        retry_class == "pure_compute"
        and idempotent
        and ambiguous
        and not completed
        and len(outcomes) < maximum
    ):
        assert decision == "resend_other_endpoint"
    if retry_class == "pure_compute" and ambiguous:
        assert decision != "resend_any_endpoint"
    if decision == "resend_other_endpoint":
        assert retry_class == "pure_compute" and idempotent and possibly_run >= 1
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
    assert _choose([busy]) == DispatchChoice(None, NOW + 60, False)


def test_an_endpoint_awaiting_its_in_flight_requests_is_not_past_the_deadline() -> None:
    # Review F1 input: the only clock-driven change is after the deadline, but e_live becomes a
    # probe as soon as its request completes, which may be before the deadline.
    cooling = EndpointState("e_cool", None, None, 2_000.0, 0, 0)
    live = EndpointState("e_live", None, None, 0.0, 1, 0)
    choice = _choose([cooling, live], policy="ordered", deadline=1_030.0)
    assert choice == DispatchChoice(None, 1_030.0, False)
    alone = _choose([cooling], policy="ordered", deadline=1_030.0)
    assert alone == DispatchChoice(None, 2_000.0, True)


@pytest.mark.parametrize(
    "reading, sent",
    [
        (_reading(limit=1, active=1), 0),  # saturated
        (_reading(ready=False), 0),  # serving but not ready
        (_reading(limit=2, active=1), 1),  # its free slot used by a local send
    ],
)
def test_a_fresh_refusal_can_be_replaced_at_the_next_poll(reading: ReadyReading, sent: int) -> None:
    # Review S4 F2 input: a refusal read at 100 with a 6 s TTL and a 2 s poll; the next poll
    # at 102 may admit, so a 103 deadline is not yet lost (it gave up until expiry at 106).
    endpoint = EndpointState("a", reading, 100.0, 0.0, 1, sent)

    def choose(deadline: float) -> DispatchChoice:
        return choose_endpoint(
            [endpoint],
            now=100.5,
            deadline=deadline,
            policy="least_loaded",
            capacity_poll_seconds=2.0,
            capacity_ttl_seconds=6.0,
        )

    assert choose(103.0) == DispatchChoice(None, 103.0, False)
    # Usable exactly at the deadline is too late; the poll time is inclusive.
    assert choose(102.0) == DispatchChoice(None, 106.0, True)
    assert choose(102.0 + 1e-9) == DispatchChoice(None, 102.0 + 1e-9, False)


def test_a_fresh_refusal_outliving_the_cooldown_holds_until_its_poll_or_expiry() -> None:
    # Leaving cooldown is not enough when the reading still says "not admitting" then; the
    # earlier of its next poll and its expiry is when that can change.
    starting = _endpoint("a", _reading(state="starting"), age=0.0, cooldown_until=NOW + 7)

    def choose(deadline: float, poll: float) -> DispatchChoice:
        return choose_endpoint(
            [starting],
            now=NOW,
            deadline=deadline,
            policy="ordered",
            capacity_poll_seconds=poll,
            capacity_ttl_seconds=30.0,
        )

    assert choose(NOW + 7, 2.0) == DispatchChoice(None, NOW + 7, True)
    assert choose(NOW + 8, 2.0) == DispatchChoice(None, NOW + 7, False)
    assert choose(NOW + 12, 12.0) == DispatchChoice(None, NOW + 7, True)
    assert choose(NOW + 12.5, 12.0) == DispatchChoice(None, NOW + 7, False)
    # A poll interval beyond the TTL never waits past the expiry.
    assert choose(NOW + 30, 40.0) == DispatchChoice(None, NOW + 7, True)
    assert choose(NOW + 31, 40.0) == DispatchChoice(None, NOW + 7, False)


def test_a_wait_is_always_bounded_and_never_zero() -> None:
    # F5: with no endpoint and no give-up, the caller sleeps until retry_at (or a completion).
    for endpoints in (
        [_endpoint("a", _reading(), age=TTL + 1, in_flight=2)],
        [_endpoint("a", in_flight=1)],
        [_endpoint("a", _reading(limit=1, active=1), age=TTL - 1, in_flight=1)],
    ):
        choice = _choose(endpoints, deadline=NOW + 3)
        assert choice.endpoint is None and not choice.deadline_exceeded
        assert choice.retry_at is not None and NOW < choice.retry_at <= NOW + 3


def test_all_saturated_waits_and_reports_deadline() -> None:
    full = _endpoint("a", _reading(limit=1, active=1), age=1.0, in_flight=1)
    advised = _endpoint("b", None, cooldown_until=NOW + int("9" * 20))
    choice = _choose([full, advised], deadline=NOW + 10)
    assert (choice.endpoint, choice.retry_at, choice.deadline_exceeded) == (
        None,
        NOW - 1.0 + TTL,
        False,
    )
    # The saturated reading's next poll is at NOW + 1, so only a deadline at or before it is
    # lost.
    assert not _choose([full, advised], deadline=NOW + 1.5).deadline_exceeded
    late = _choose([full, advised], deadline=NOW + 1)
    assert late.deadline_exceeded
    assert _choose([full], deadline=NOW).deadline_exceeded


@pytest.mark.parametrize(
    "kwargs",
    [
        {"policy": "random"},
        {"capacity_ttl_seconds": 0.0},
        {"capacity_ttl_seconds": float("inf")},
        {"capacity_poll_seconds": 0.0},
        {"capacity_poll_seconds": -1.0},
        {"capacity_poll_seconds": float("nan")},
        {"capacity_poll_seconds": float("inf")},
        {"now": float("nan")},
        {"deadline": float("inf")},
    ],
)
def test_choose_endpoint_refuses_invalid_arguments(kwargs: dict[str, Any]) -> None:
    arguments: dict[str, Any] = {
        "now": NOW,
        "deadline": NOW + 1,
        "policy": "least_loaded",
        "capacity_poll_seconds": POLL,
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
    # Domain rule, not the snapshot's ``saturated`` flag: a request slot must be free after the
    # local sends, and a queued service also needs a queue place (an unqueued one has none).
    reading = endpoint.reading
    if reading is None or not reading.ready or reading.capacity.state != "serving":
        return False
    capacity = reading.capacity
    has_queue_place = capacity.queue_limit == 0 or capacity.queue_depth < capacity.queue_limit
    slots = capacity.requests_limit - capacity.requests_active - endpoint.sent_since_reading
    return slots > 0 and has_queue_place


def _oracle_fresh(endpoint: EndpointState, at: float = NOW) -> bool:
    return endpoint.read_at is not None and at - TTL < endpoint.read_at <= at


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


def _oracle_pick(endpoints: list[EndpointState], policy: str, at: float) -> str | None:
    """Brute-force choice at time ``at`` from the stated rules alone."""
    eligible = [e for e in endpoints if e.cooldown_until <= at]
    candidates = [e for e in eligible if _oracle_fresh(e, at) and _oracle_admits(e)]
    if candidates:
        if policy == "ordered":
            return candidates[0].name
        best = [c for c in candidates if not any(_oracle_better(o, c) for o in candidates)]
        return best[0].name
    probes = [e for e in eligible if not _oracle_fresh(e, at) and e.in_flight == 0]
    return probes[0].name if probes else None


def _completed(endpoint: EndpointState) -> EndpointState:
    """The same endpoint after its requests in flight completed (no new reading)."""
    return EndpointState(
        endpoint.name,
        endpoint.reading,
        endpoint.read_at,
        endpoint.cooldown_until,
        0,
        endpoint.sent_since_reading,
    )


def _admitting(endpoint: EndpointState) -> EndpointState:
    """The same endpoint holding an admitting reading with the same timestamp."""
    if endpoint.reading is None:
        return endpoint
    return EndpointState(
        endpoint.name, _reading(), endpoint.read_at, endpoint.cooldown_until, endpoint.in_flight, 0
    )


@given(
    endpoints=_endpoints(),
    policy=st.sampled_from(["least_loaded", "ordered"]),
    offset=st.sampled_from([-1.0, 0.0, 1.0, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 60.0]),
)
def test_choice_matches_brute_force_oracle(
    endpoints: list[EndpointState], policy: DispatchPolicy, offset: float
) -> None:
    deadline = NOW + offset
    choice = _choose(endpoints, policy=policy, deadline=deadline)
    if deadline <= NOW:
        assert choice == DispatchChoice(None, None, True)
        return
    pick = _oracle_pick(endpoints, policy, NOW)
    if pick is not None:
        assert choice == DispatchChoice(pick, None, False)
        return
    # Times at which a choice can change without new information; in-flight requests may
    # complete at any moment, so the future is checked as if they all had.
    wakeups: list[float] = []
    for e in endpoints:
        if e.cooldown_until > NOW:
            wakeups.append(e.cooldown_until)
        elif e.read_at is not None and _oracle_fresh(e):
            wakeups.append(e.read_at + TTL)
    # Every instant at which eligibility or freshness flips, including a cooling endpoint's
    # expiry and a reading stamped in the future.
    flips = [e.cooldown_until for e in endpoints]
    for e in endpoints:
        if e.read_at is not None:
            flips += [e.read_at, e.read_at + POLL, e.read_at + TTL]
    checkpoints = sorted({NOW, *(at for at in flips if at > NOW)})
    completed = [_completed(e) for e in endpoints]
    # From its next poll on, a reading may be replaced by one that admits (S4 F2).
    polled = [_completed(_admitting(e)) for e in endpoints]
    reachable = any(
        _oracle_pick(completed, policy, at) is not None
        or any(
            e.read_at is not None and at >= e.read_at + POLL and _oracle_pick([p], policy, at)
            for e, p in zip(endpoints, polled, strict=True)
        )
        for at in checkpoints
        if at < deadline
    )
    if reachable:
        expected_retry = min((w for w in wakeups if w < deadline), default=deadline)
        assert choice == DispatchChoice(None, expected_retry, False)
        assert NOW < expected_retry <= deadline
    else:
        assert choice == DispatchChoice(None, min(wakeups, default=None), True)
