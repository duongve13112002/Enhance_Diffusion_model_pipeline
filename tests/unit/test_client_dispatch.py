"""Client-side endpoint pool: pre-mortem classes 2, 9, 13-17 and 27 (labelled doubles only).

A scripted network answers the pool's probes and sends; nothing here opens a socket. The clock is
a fake one that only moves when a step asks the caller to wait, so every wait is observable.
Fail-closed invariant: a request goes only to an endpoint a step named, that endpoint was
verified, is not cooling down, holds no fresh reading that refuses it, and a second attempt exists
only when ``next_attempt`` allows it (a paid call is never re-sent after an ambiguous attempt).
"""

from __future__ import annotations

from collections.abc import Callable, Container
from dataclasses import dataclass, field
from typing import Any

import httpx
import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.client_dispatch import (
    DispatchError,
    EndpointPool,
    ProbeKind,
    connect_failed,
    ready_url,
    service_info_url,
)
from image_correction.endpoint_identity import vlm_identity_of
from image_correction.service_dispatch import AttemptOutcome, RetryClass
from image_correction.service_signals import ready_body
from tests.unit.test_service_dispatch import _reading

A = "https://a.example:8443/v1"
B = "https://b.example:8443/v1"
C = "https://c.example:8443/v1"
POLL = 2.0
TTL = 5.0
COOLDOWN = 4.0


class Clock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t


def info_doc(model: str = "m") -> dict[str, Any]:
    return {"service": "qwen-vlm-gateway", "model": model}


@dataclass
class Node:
    """One scripted replica: its probe answers and the outcomes of the sends it receives."""

    info: dict[str, Any] | None = field(default_factory=info_doc)
    info_status: int = 200
    ready: dict[str, Any] = field(default_factory=dict)
    ready_public: bool = False
    ready_down: bool = False
    sends: list[tuple[AttemptOutcome, str | None]] = field(default_factory=list)
    probes: list[ProbeKind] = field(default_factory=list)
    received: int = 0

    def free(self, *, limit: int = 4, active: int = 0, state: str = "serving") -> None:
        self.ready = {"limit": limit, "active": active, "state": state}


def make_pool(
    urls: tuple[str, ...] = (A, B),
    *,
    clock: Clock,
    retry_class: RetryClass = "pure_compute",
    idempotent: bool = False,
    readings: Any = "service_signals",
    policy: Any = "least_loaded",
    attempts: int = 3,
    identity: Any = vlm_identity_of,
) -> EndpointPool:
    return EndpointPool(
        urls,
        retry_class=retry_class,
        idempotent=idempotent,
        policy=policy,
        readings=readings,
        capacity_poll_seconds=POLL,
        capacity_ttl_seconds=TTL,
        cooldown_seconds=COOLDOWN,
        max_endpoint_attempts=attempts,
        identity_of=identity,
        clock=clock,
    )


def probe_answer(node: Node, kind: ProbeKind) -> tuple[int, object] | None:
    """The scripted answer of ``/ready`` or service-info, ``None`` for no HTTP answer at all."""
    node.probes.append(kind)
    if node.ready_down:
        return None
    reading = _reading(**(node.ready or {"limit": 4, "active": 0, "state": "serving"}))
    status, body = ready_body(reading.ready, reading.capacity)
    if kind == "info":
        document = dict(node.info) if node.info is not None else {"unrelated": True}
        if node.ready_public:
            document["signals"] = {"capacity": {k: v for k, v in body.items() if k != "ready"}}
        return node.info_status, document
    if node.ready_public:
        return status, {"ready": reading.ready}
    return status, body


@dataclass
class Log:
    events: list[tuple[Any, ...]] = field(default_factory=list)

    def sends(self) -> list[tuple[str, AttemptOutcome]]:
        return [(e[1], e[2]) for e in self.events if e[0] == "send"]

    def stop(self) -> str | None:
        stops = [e[1] for e in self.events if e[0] == "stop"]
        return stops[-1] if stops else None


def drive(
    pool: EndpointPool,
    nodes: dict[str, Node],
    clock: Clock,
    *,
    deadline_in: float = 60.0,
    pin: str | None = None,
    max_steps: int = 400,
    after_send: Callable[[str], None] | None = None,
    exclude: Container[str] = (),
) -> Log:
    """Run one call to its end; waits advance the fake clock to the step's ``until``.

    ``after_send`` runs after each attempt is recorded, so a test can change a replica's
    reading between two attempts of the same call. An attempt on an endpoint in ``exclude`` is
    finished with ``exclude_for_call`` (the gateway said its backend serves another model).
    """
    log = Log()
    deadline = clock.t + deadline_in
    run = pool.run(deadline, pin=pin)
    for _ in range(max_steps):
        step = run.step()
        if step.kind == "wait":
            assert step.until is not None
            assert clock.t < step.until <= deadline, (
                "a wait must move forward and end by the deadline"
            )
            assert step.until - clock.t <= POLL + 1e-9, "a wait never exceeds one poll interval"
            log.events.append(("wait", step.until))
            clock.t = step.until
        elif step.kind == "probe":
            assert step.url is not None and step.probe is not None and step.timeout is not None
            assert 0 < step.timeout <= POLL
            log.events.append(("probe", step.url, step.probe))
            answer = probe_answer(nodes[step.url], step.probe)
            if answer is None:
                run.probe_failed(step)
            else:
                run.probe_done(step, answer[0], answer[1], None)
        elif step.kind == "send":
            assert step.url is not None
            node = nodes[step.url]
            node.received += 1
            outcome, advice = node.sends.pop(0) if node.sends else ("completed", None)
            log.events.append(("send", step.url, outcome))
            run.finish(step.url, outcome, advice, exclude_for_call=step.url in exclude)
            if after_send is not None:
                after_send(step.url)
            if outcome == "completed":
                return log
        else:
            log.events.append(("stop", step.reason))
            return log
    raise AssertionError("the run did not end")


# --- construction refusals ------------------------------------------------------------------


def test_the_pool_refuses_a_contract_it_cannot_keep() -> None:
    clock = Clock()
    with pytest.raises(DispatchError, match="unique"):
        make_pool((A, A), clock=clock)
    with pytest.raises(DispatchError, match="service-signals"):
        make_pool((A, B), clock=clock, readings="none")
    with pytest.raises(DispatchError, match="identity"):
        make_pool((A, B), clock=clock, identity=None)
    with pytest.raises(DispatchError, match="cannot exceed"):
        EndpointPool(
            (A,),
            retry_class="pure_compute",
            idempotent=False,
            policy="ordered",
            readings="none",
            capacity_poll_seconds=6.0,
            capacity_ttl_seconds=5.0,
            cooldown_seconds=1.0,
            max_endpoint_attempts=1,
        )
    with pytest.raises(ValueError, match="idempotent"):
        make_pool((A,), clock=clock, retry_class="paid", idempotent=True, readings="none")
    with pytest.raises(DispatchError, match="pinned"):
        make_pool((A,), clock=clock, readings="none").run(2_000.0, pin=B)


# --- one endpoint: no polling (D2) --------------------------------------------------------


@pytest.mark.parametrize("readings", ["none", "service_signals"])
def test_a_single_endpoint_never_polls_and_sends_at_once(readings: str) -> None:
    clock = Clock()
    node = Node()
    log = drive(make_pool((A,), clock=clock, readings=readings), {A: node}, clock)
    assert log.events == [("send", A, "completed")]
    assert node.probes == []


def test_a_lone_endpoint_honours_retry_after_but_not_the_default_cooldown() -> None:
    clock = Clock()
    pool = make_pool((A,), clock=clock, readings="none", attempts=3)
    plain = Node(sends=[("refused_before_start", None)])
    log = drive(pool, {A: plain}, clock)
    assert log.events == [("send", A, "refused_before_start"), ("send", A, "completed")]
    advised = Node(sends=[("refused_before_start", "3")])
    start = clock.t
    log = drive(pool, {A: advised}, clock)
    assert [e[0] for e in log.events].count("wait") >= 1
    assert clock.t - start == pytest.approx(3.0)
    assert log.sends() == [(A, "refused_before_start"), (A, "completed")]


# --- identity (class 16, class 27) ------------------------------------------------------------


def test_several_endpoints_are_probed_for_identity_before_any_send() -> None:
    clock = Clock()
    nodes = {A: Node(), B: Node()}
    log = drive(make_pool(clock=clock), nodes, clock)
    first_send = next(i for i, e in enumerate(log.events) if e[0] == "send")
    assert {("probe", A, "info"), ("probe", B, "info")} <= set(log.events[:first_send])
    assert log.sends()[-1][1] == "completed"


def test_an_endpoint_serving_another_identity_is_never_sent_to() -> None:
    clock = Clock()
    nodes = {A: Node(), B: Node(info=info_doc("other-model"))}
    nodes[A].free(limit=1, active=1)  # A is full, so only B could take work
    pool = make_pool(clock=clock)
    log = drive(pool, nodes, clock, deadline_in=20.0)
    assert nodes[B].received == 0
    assert log.stop() == "deadline_exceeded"
    assert pool.run(clock.t + 1).excluded() == (B,)


@pytest.mark.parametrize(
    "bad", [{"service": "another-service", "model": "m"}, {"service": "qwen-vlm-gateway"}]
)
def test_an_endpoint_whose_service_info_names_no_expected_identity_is_never_verified(
    bad: dict[str, Any],
) -> None:
    clock = Clock()
    nodes = {A: Node(), B: Node(info=bad)}
    log = drive(make_pool(clock=clock), nodes, clock)
    assert nodes[B].received == 0 and nodes[A].received == 1
    assert log.stop() is None


def test_a_service_info_that_is_not_a_200_leaves_the_endpoint_unverified() -> None:
    clock = Clock()
    nodes = {A: Node(), B: Node(info_status=503)}
    drive(make_pool(clock=clock), nodes, clock)
    assert nodes[B].received == 0


def test_the_first_identified_endpoint_is_the_baseline_and_a_later_one_must_agree() -> None:
    clock = Clock()
    nodes = {A: Node(info=info_doc("m")), B: Node(info=info_doc("n")), C: Node(info=info_doc("m"))}
    nodes[A].free(limit=1, active=1)
    pool = make_pool((A, B, C), clock=clock)
    drive(pool, nodes, clock)
    assert (nodes[B].received, nodes[C].received) == (0, 1)


# --- capacity choice (classes 13, 14) ------------------------------------------------------------


def test_least_loaded_takes_the_largest_free_share_and_ordered_the_first_admitting() -> None:
    for policy, expected in (("least_loaded", B), ("ordered", A)):
        clock = Clock()
        nodes = {A: Node(), B: Node()}
        nodes[A].free(limit=4, active=3)
        nodes[B].free(limit=4, active=0)
        log = drive(make_pool(clock=clock, policy=policy), nodes, clock)
        assert log.sends() == [(expected, "completed")]


def test_requests_in_flight_locally_are_subtracted_from_a_reading() -> None:
    # Class 13: two concurrent calls on one pool must not both take the last free slot.
    clock = Clock()
    nodes = {A: Node(), B: Node()}
    nodes[A].free(limit=1)
    nodes[B].free(limit=1)
    pool = make_pool(clock=clock, policy="ordered")
    deadline = clock.t + 30
    first, second, third = (pool.run(deadline) for _ in range(3))

    def next_send(run: Any) -> Any:
        for _ in range(50):
            step = run.step()
            if step.kind == "probe":
                answer = probe_answer(nodes[step.url], step.probe)
                run.probe_done(step, answer[0], answer[1], None)
            else:
                return step
        raise AssertionError

    one = next_send(first)
    two = next_send(second)
    three = next_send(third)
    assert (one.kind, one.url) == ("send", A)
    assert (two.kind, two.url) == ("send", B)
    assert three.kind == "wait" and three.until is not None and three.until <= clock.t + POLL
    first.finish(A, "completed")
    second.finish(B, "completed")


def test_all_saturated_waits_in_bounded_steps_and_ends_at_the_deadline() -> None:
    # Class 14: nothing admits; every wait is at most one poll and the run ends at its deadline.
    clock = Clock()
    nodes = {A: Node(), B: Node()}
    nodes[A].free(limit=2, active=2)
    nodes[B].free(limit=2, active=2)
    start = clock.t
    log = drive(make_pool(clock=clock), nodes, clock, deadline_in=15.0)
    assert log.sends() == []
    assert log.stop() == "deadline_exceeded"
    assert clock.t <= start + 15.0 + 1e-9
    assert nodes[A].probes.count("ready") >= 2  # it re-reads while it waits


def test_a_freed_slot_is_noticed_within_one_poll() -> None:
    clock = Clock()
    nodes = {A: Node(), B: Node()}
    nodes[A].free(limit=2, active=2)
    nodes[B].free(limit=2, active=2)
    pool = make_pool(clock=clock)
    run = pool.run(clock.t + 60)
    freed_at = clock.t + 7.0
    sent_at = None
    for _ in range(200):
        step = run.step()
        if step.kind == "wait":
            clock.t = step.until
        elif step.kind == "probe":
            if clock.t >= freed_at:
                nodes[B].free(limit=2, active=0)
            answer = probe_answer(nodes[step.url], step.probe)
            run.probe_done(step, answer[0], answer[1], None)
        elif step.kind == "send":
            sent_at = clock.t
            assert step.url == B
            run.finish(B, "completed")
            break
    assert sent_at is not None and sent_at - freed_at <= POLL + 1e-9


# --- cooldown and Retry-After (classes 15, 17) ------------------------------------------


def test_a_refusal_cools_the_endpoint_down_and_it_is_probed_before_it_is_sent_again() -> None:
    # Class 15 (slow start): after a cooldown the endpoint gets one probe, not a request.
    clock = Clock()
    nodes = {A: Node(sends=[("refused_before_start", None)]), B: Node()}
    nodes[B].free(limit=4, active=4)  # B is full, so only A can serve the retry
    pool = make_pool(clock=clock, policy="ordered", attempts=3)
    log = drive(pool, nodes, clock, deadline_in=60.0)
    sends = log.sends()
    assert sends == [(A, "refused_before_start"), (A, "completed")]
    refusal = next(
        i for i, e in enumerate(log.events) if e[:3] == ("send", A, "refused_before_start")
    )
    after = log.events[refusal + 1 :]
    again = next(i for i, e in enumerate(after) if e[0] == "send")
    assert ("probe", A, "ready") in after[:again]
    waited = sum(1 for e in after[:again] if e[0] == "wait")
    assert waited >= 1


def test_retry_after_is_honoured_and_never_shortened_by_the_cooldown() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("refused_before_start", "30")]), B: Node()}
    nodes[B].free(limit=4, active=4)
    start = clock.t
    drive(make_pool(clock=clock, policy="ordered"), nodes, clock, deadline_in=120.0)
    assert clock.t - start >= 30.0


@pytest.mark.parametrize("advice", [None, "soon", "Wed, 21 Oct 2026 07:28:00 GMT", "-1", "1" * 200])
def test_unusable_retry_after_falls_back_to_the_profile_cooldown(advice: str | None) -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("refused_before_start", advice)]), B: Node()}
    nodes[B].free(limit=4, active=4)
    start = clock.t
    drive(make_pool(clock=clock, policy="ordered"), nodes, clock, deadline_in=120.0)
    assert COOLDOWN <= clock.t - start < COOLDOWN + 2 * POLL + 1


def test_a_connect_failure_moves_to_another_endpoint_without_waiting_for_the_first() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("not_sent", None)]), B: Node()}
    log = drive(make_pool(clock=clock, policy="ordered"), nodes, clock)
    assert log.sends() == [(A, "not_sent"), (B, "completed")]


def test_a_probe_without_any_answer_cools_the_endpoint_and_it_is_not_used() -> None:
    clock = Clock()
    nodes = {A: Node(ready_down=True), B: Node()}
    log = drive(make_pool(clock=clock, policy="ordered"), nodes, clock)
    assert log.sends() == [(B, "completed")]


def test_a_refusal_keeps_the_verified_identity_but_a_failed_connect_drops_it() -> None:
    # A refusal proves the replica answered as the same service; a failed connect proves
    # nothing, so the endpoint is asked for its service-info again before it is trusted.
    def info_probes(first: tuple[AttemptOutcome, str | None]) -> int:
        clock = Clock()
        nodes = {A: Node(sends=[first]), B: Node()}
        nodes[B].free(limit=4, active=4)
        log = drive(make_pool(clock=clock, policy="ordered"), nodes, clock, deadline_in=60.0)
        assert log.sends() == [(A, first[0]), (A, "completed")]
        return nodes[A].probes.count("info")

    assert info_probes(("refused_before_start", None)) == 1
    assert info_probes(("not_sent", None)) == 2


def test_the_stop_reason_after_the_deadline_depends_on_whether_a_request_may_have_run() -> None:
    def stop_after(outcome: AttemptOutcome) -> str | None:
        clock = Clock()
        pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=4)
        nodes = {A: Node(), B: Node()}
        run = pool.run(clock.t + 10.0)
        for _ in range(20):
            step = run.step()
            if step.kind == "probe":
                assert step.url is not None and step.probe is not None
                answer = probe_answer(nodes[step.url], step.probe)
                assert answer is not None
                run.probe_done(step, answer[0], answer[1], None)
            elif step.kind == "send":
                assert step.url is not None
                run.finish(step.url, outcome, None)
                clock.t += 60.0  # the call outlived its deadline
                return run.step().reason
        raise AssertionError("no send step")

    assert stop_after("ambiguous") == "unknown_outcome"
    assert stop_after("refused_before_start") == "deadline_exceeded"


# --- retry classes (classes 2, 9) -------------------------------------------------------


@pytest.mark.parametrize("polling", [True, False])
def test_a_paid_call_is_never_re_sent_after_an_ambiguous_attempt(polling: bool) -> None:
    clock = Clock()
    urls = (A, B) if polling else (A,)
    nodes = {A: Node(sends=[("ambiguous", None)]), B: Node()}
    pool = make_pool(
        urls,
        clock=clock,
        retry_class="paid",
        readings="service_signals" if polling else "none",
        policy="ordered",
    )
    log = drive(pool, nodes, clock)
    assert log.sends() == [(A, "ambiguous")]
    assert log.stop() == "unknown_outcome"
    assert nodes[B].received == 0


def test_a_paid_call_is_re_sent_after_a_proven_refusal_to_the_same_endpoint_only() -> None:
    # next_attempt: a non-pure class goes back to the endpoint that refused it, never elsewhere.
    clock = Clock()
    nodes = {A: Node(sends=[("refused_before_start", None)]), B: Node()}
    pool = make_pool(clock=clock, retry_class="paid", policy="ordered")
    log = drive(pool, nodes, clock, deadline_in=120.0)
    assert log.sends() == [(A, "refused_before_start"), (A, "completed")]
    assert nodes[B].received == 0


def test_a_job_submission_is_re_sent_to_the_same_endpoint_only() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("ambiguous", None), ("ambiguous", None)]), B: Node()}
    pool = make_pool(clock=clock, retry_class="job_submission", policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, deadline_in=120.0)
    sent = log.sends()
    assert sent[0] == (A, "ambiguous")
    assert all(url == A for url, _ in sent)
    assert nodes[B].received == 0


def test_a_pinned_run_never_leaves_its_endpoint_even_when_it_is_the_worse_one() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("refused_before_start", None)]), B: Node()}
    nodes[A].free(limit=4, active=3)
    pool = make_pool(clock=clock, retry_class="job_submission", attempts=3)
    log = drive(pool, nodes, clock, pin=A, deadline_in=120.0)
    assert [url for url, _ in log.sends()] == [A, A]
    assert nodes[B].received == 0


def test_a_pinned_run_verifies_the_identity_of_its_endpoint_before_any_send() -> None:
    # F5: the pinned path used to go straight to the endpoint. Here B already set the baseline
    # and A serves another model: a pinned run to A must probe it and send nothing.
    clock = Clock()
    nodes = {B: Node(), A: Node(info=info_doc("other-model"))}
    pool = make_pool((B, A), clock=clock, retry_class="job_submission")
    first = pool.run(clock.t + 60.0)
    step = first.step()
    assert (step.kind, step.url) == ("probe", B)
    first.probe_done(step, 200, info_doc("m"), None)
    log = drive(pool, nodes, clock, pin=A, deadline_in=60.0)
    assert ("probe", A, "info") in log.events and nodes[A].received == 0
    assert log.stop() == "no_endpoint"
    # An agreeing endpoint is probed once for identity and then sent to whatever its reading
    # says: a saturated pinned endpoint still takes the poll or cancel.
    agreeing = {B: Node(), A: Node()}
    agreeing[A].free(limit=4, active=4)
    pool = make_pool((B, A), clock=clock, retry_class="job_submission")
    log = drive(pool, agreeing, clock, pin=A, deadline_in=60.0)
    assert log.events[0] == ("probe", A, "info") and log.sends() == [(A, "completed")]
    assert agreeing[B].probes == [] and agreeing[B].received == 0


def test_a_non_idempotent_pure_compute_call_is_not_re_sent_after_an_ambiguous_attempt() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("ambiguous", None)]), B: Node()}
    log = drive(make_pool(clock=clock, policy="ordered"), nodes, clock)
    assert log.sends() == [(A, "ambiguous")] and log.stop() == "unknown_outcome"


@pytest.mark.parametrize("family", [httpx, httpx2], ids=["httpx", "httpx2"])
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ConnectError", True),
        ("ConnectTimeout", True),
        ("ReadTimeout", False),
        ("WriteTimeout", False),
        ("PoolTimeout", False),
        ("ReadError", False),
        ("WriteError", False),
        ("RemoteProtocolError", False),
        ("ProxyError", False),
    ],
)
def test_only_a_connect_error_or_connect_timeout_of_either_transport_family_failed_to_connect(
    family: Any, name: str, expected: bool
) -> None:
    # D1: openai 3.13.0 raises httpx2 classes, the SAM 3 and DINO transports raise httpx ones;
    # the two packages share no classes, and the SDKs wrap the transport error as ``__cause__``.
    cause = getattr(family, name)("failed")
    assert connect_failed(cause) is expected
    wrapper = RuntimeError("wrapped")
    wrapper.__cause__ = cause
    assert connect_failed(wrapper) is expected


def test_a_failure_without_a_transport_cause_did_not_fail_to_connect() -> None:
    wrapper = RuntimeError("wrapped")
    wrapper.__cause__ = OSError("connection refused")
    assert not connect_failed(wrapper) and not connect_failed(OSError("refused"))
    assert not connect_failed(RuntimeError("no cause"))


def test_an_idempotent_call_prefers_an_untried_endpoint_then_the_profile_total_rules() -> None:
    # Several endpoints: the first re-send leaves the ambiguous endpoint; once every endpoint
    # was ambiguous the call goes back to one, and only max_endpoint_attempts ends it.
    amb = ("ambiguous", None)
    clock = Clock()
    nodes = {A: Node(sends=[amb] * 4), B: Node(sends=[amb] * 4)}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, deadline_in=300.0)
    sent = log.sends()
    assert [url for url, _ in sent[:2]] == [A, B]
    assert len(sent) == 4 and all(outcome == "ambiguous" for _, outcome in sent)
    assert log.stop() == "unknown_outcome"
    # A non-default total is honoured: one more attempt recovers.
    nodes = {A: Node(sends=[amb] * 2), B: Node(sends=[amb] * 2)}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=5)
    log = drive(pool, nodes, clock, deadline_in=300.0)
    assert len(log.sends()) == 5 and log.sends()[-1][1] == "completed"


def test_an_idempotent_re_send_waits_for_an_untried_endpoint_instead_of_going_back() -> None:
    # D2 (mutant B2: `others or slots` -> `slots`). A is untried but saturated, B is free and
    # takes the first send, which is ambiguous. The rule is "untried first, a tried endpoint
    # only when every endpoint was tried": B is free again but the call waits for A, up to the
    # deadline, and ends unknown. It never re-sends to B while an untried replica exists.
    amb = ("ambiguous", None)
    clock = Clock()
    nodes = {A: Node(), B: Node(sends=[amb])}
    nodes[A].free(limit=4, active=4)
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=3)
    log = drive(pool, nodes, clock, deadline_in=30.0)
    assert log.sends() == [(B, "ambiguous")] and log.stop() == "unknown_outcome"
    assert nodes[A].received == 0 and nodes[B].received == 1


def test_an_idempotent_re_send_goes_to_the_untried_endpoint_once_it_has_room() -> None:
    amb = ("ambiguous", None)
    clock = Clock()
    nodes = {A: Node(), B: Node(sends=[amb])}
    nodes[A].free(limit=4, active=4)
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=3)

    def a_frees_up(url: str) -> None:
        if url == B:
            nodes[A].free(limit=4, active=0)

    log = drive(pool, nodes, clock, deadline_in=30.0, after_send=a_frees_up)
    assert log.sends() == [(B, "ambiguous"), (A, "completed")]


def test_an_idempotent_call_goes_back_to_a_tried_endpoint_only_after_all_were_tried() -> None:
    # Both endpoints were ambiguous once: the preference is exhausted and the (free) tried
    # endpoint takes the next attempt, bounded by the profile total.
    amb = ("ambiguous", None)
    clock = Clock()
    nodes = {A: Node(sends=[amb]), B: Node(sends=[amb])}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=3)
    log = drive(pool, nodes, clock, deadline_in=60.0)
    assert [url for url, _ in log.sends()][:2] == [A, B] and len(log.sends()) == 3
    assert log.sends()[-1][1] == "completed"


def test_an_idempotent_call_with_a_lone_usable_endpoint_retries_it_up_to_the_total() -> None:
    # The excluded replica (another identity) is never sent to, so the remaining endpoint is
    # re-sent to for every ambiguous attempt the profile total allows (F6: the guard itself).
    amb = ("ambiguous", None)
    clock = Clock()
    nodes = {A: Node(sends=[amb, amb]), B: Node(info=info_doc("other-model"))}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, deadline_in=300.0)
    assert log.sends() == [(A, "ambiguous"), (A, "ambiguous"), (A, "completed")]
    assert nodes[B].received == 0
    nodes = {A: Node(sends=[amb] * 9), B: Node(info=info_doc("other-model"))}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, deadline_in=300.0)
    assert [url for url, _ in log.sends()] == [A] * 4 and log.stop() == "unknown_outcome"
    assert nodes[B].received == 0


def test_a_lone_endpoint_retries_an_idempotent_call_up_to_the_profile_total() -> None:
    # The single-endpoint DINO retry of a lost reply or a 502/504 that existed before S3: the
    # profile's max_endpoint_attempts alone bounds it. A non-idempotent call is not re-sent.
    amb = ("ambiguous", None)
    clock = Clock()
    pool = make_pool((A,), clock=clock, idempotent=True, readings="none", attempts=4)
    three = {A: Node(sends=[amb, amb, amb])}
    log = drive(pool, three, clock)
    assert [outcome for _, outcome in log.sends()] == ["ambiguous"] * 3 + ["completed"]
    four = {A: Node(sends=[amb] * 4)}
    log = drive(
        make_pool((A,), clock=clock, idempotent=True, readings="none", attempts=4), four, clock
    )
    assert len(log.sends()) == 4 and log.stop() == "unknown_outcome"
    default = {A: Node(sends=[amb])}
    log = drive(
        make_pool((A,), clock=clock, idempotent=True, readings="none", attempts=1), default, clock
    )
    assert log.sends() == [(A, "ambiguous")] and log.stop() == "unknown_outcome"
    once = {A: Node(sends=[amb])}
    log = drive(make_pool((A,), clock=clock, readings="none", attempts=4), once, clock)
    assert log.sends() == [(A, "ambiguous")] and log.stop() == "unknown_outcome"


@pytest.mark.parametrize("retry_class", ["paid", "job_submission"])
def test_a_large_profile_total_never_re_sends_a_paid_call_and_pins_a_job(retry_class: Any) -> None:
    # The source cap on ambiguous re-sends is gone; paid and job calls stay safe by class.
    amb = ("ambiguous", None)
    clock = Clock()
    nodes = {A: Node(sends=[amb] * 8), B: Node()}
    pool = make_pool(clock=clock, retry_class=retry_class, policy="ordered", attempts=9)
    log = drive(pool, nodes, clock, deadline_in=300.0)
    assert nodes[B].received == 0
    if retry_class == "paid":
        assert log.sends() == [(A, "ambiguous")] and log.stop() == "unknown_outcome"
    else:
        assert all(url == A for url, _ in log.sends())


def test_an_abandoned_attempt_releases_its_slot_and_records_no_outcome() -> None:
    # F4: a caller cancelled between the send step and the transport gives the slot back.
    clock = Clock()
    pool = make_pool((A,), clock=clock, readings="none")
    run = pool.run(clock.t + 30.0)
    step = run.step()
    assert step.kind == "send" and step.url == A
    assert pool._slots[A].in_flight == 1
    run.abandon(A)
    assert pool._slots[A].in_flight == 0 and pool._slots[A].sent_since_reading == 0
    assert run.outcomes == ()
    with pytest.raises(DispatchError, match="no attempt"):
        run.abandon(A)
    again = run.step()
    assert again.kind == "send" and again.url == A


def test_an_abandoned_probe_frees_the_probe_slot_at_once() -> None:
    clock = Clock()
    pool = make_pool(clock=clock)
    run = pool.run(clock.t + 30.0)
    step = run.step()
    assert step.kind == "probe" and step.url is not None
    assert pool._slots[step.url].probing
    run.abandon_probe(step)
    assert not pool._slots[step.url].probing


# --- an endpoint excluded for the call (S5 integration: backend_identity_mismatch) ---------


@pytest.mark.parametrize("outcome", ["refused_before_start", "ambiguous"])
def test_a_lone_endpoint_excluded_for_the_call_is_never_sent_to_again(outcome: Any) -> None:
    clock = Clock()
    pool = make_pool((A,), clock=clock, readings="none", idempotent=True, attempts=4)
    excluded = Node(sends=[(outcome, None)] * 4)
    log = drive(pool, {A: excluded}, clock, exclude={A})
    assert log.sends() == [(A, outcome)] and excluded.received == 1
    assert log.stop() == ("unknown_outcome" if outcome == "ambiguous" else "no_endpoint")
    # The control: the same script without the exclusion is retried up to the profile total.
    control = Node(sends=[(outcome, None)] * 4)
    assert len(drive(pool, {A: control}, clock).sends()) == 4


@pytest.mark.parametrize("outcome", ["refused_before_start", "ambiguous"])
def test_a_call_moves_on_from_an_excluded_endpoint_to_another_one(outcome: Any) -> None:
    clock = Clock()
    nodes = {A: Node(sends=[(outcome, None)] * 3), B: Node()}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, exclude={A})
    assert log.sends() == [(A, outcome), (B, "completed")]
    assert nodes[A].received == 1


def test_a_call_whose_every_endpoint_is_excluded_stops_instead_of_waiting() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("ambiguous", None)] * 3), B: Node(sends=[("ambiguous", None)] * 3)}
    pool = make_pool(clock=clock, idempotent=True, policy="ordered", attempts=6)
    start = clock.t
    log = drive(pool, nodes, clock, exclude={A, B})
    assert log.sends() == [(A, "ambiguous"), (B, "ambiguous")]
    assert log.stop() == "unknown_outcome" and clock.t - start < COOLDOWN


def test_the_exclusion_belongs_to_one_call_and_the_endpoint_serves_the_next() -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("refused_before_start", None)]), B: Node(sends=[("not_sent", None)])}
    pool = make_pool(clock=clock, policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, exclude={A, B})
    assert log.sends() == [(A, "refused_before_start"), (B, "not_sent")]
    assert log.stop() == "no_endpoint"
    # The pool did not mark either endpoint excluded: after their cooldown the next call uses A.
    assert drive(pool, nodes, clock).sends() == [(A, "completed")]


@pytest.mark.parametrize("retry_class", ["paid", "job_submission"])
def test_an_exclusion_never_widens_what_a_paid_call_or_a_job_may_do(retry_class: Any) -> None:
    clock = Clock()
    nodes = {A: Node(sends=[("not_sent", None)]), B: Node()}
    pool = make_pool(clock=clock, retry_class=retry_class, policy="ordered", attempts=4)
    log = drive(pool, nodes, clock, exclude={A})
    # Both classes go back only to the endpoint that took the proven-unsent attempt; once that
    # one is excluded nothing is left, and the other endpoint is never offered the call.
    assert log.sends() == [(A, "not_sent")] and log.stop() == "no_endpoint"
    assert nodes[B].received == 0


# --- public ready (service-info carries the capacity) -----------------------------------


def test_a_public_ready_answer_takes_its_capacity_from_the_keyed_service_info() -> None:
    clock = Clock()
    nodes = {A: Node(ready_public=True), B: Node(ready_public=True)}
    nodes[A].free(limit=4, active=4)
    nodes[B].free(limit=4, active=0)
    log = drive(make_pool(clock=clock), nodes, clock)
    assert log.sends() == [(B, "completed")]
    assert "info" in nodes[B].probes and "ready" in nodes[B].probes


def test_probe_urls_are_the_origin_routes() -> None:
    assert ready_url(A) == "https://a.example:8443/ready"
    assert service_info_url(A) == "https://a.example:8443/v1/service-info"


# --- property: the dispatch choice and the retry invariants (classes 2, 9, 13-17) -----------------


@dataclass
class Scenario:
    urls: tuple[str, ...]
    retry_class: RetryClass
    idempotent: bool
    attempts: int
    frees: tuple[int, ...]
    outcomes: tuple[tuple[AttemptOutcome, str | None], ...]
    bad_identity: tuple[bool, ...]
    pinned: bool
    # S5 integration: a failed attempt on these endpoints is finished ``exclude_for_call`` (the
    # gateway's ``backend_identity_mismatch``): no later send of the call goes to them.
    mismatch: tuple[bool, ...]


@st.composite
def scenarios(draw: st.DrawFn) -> Scenario:
    count = draw(st.integers(1, 3))
    urls = (A, B, C)[:count]
    retry_class: RetryClass = draw(st.sampled_from(["pure_compute", "job_submission", "paid"]))
    idempotent = retry_class == "pure_compute" and draw(st.booleans())
    outcome = st.tuples(
        st.sampled_from(["not_sent", "refused_before_start", "ambiguous", "completed"]),
        st.sampled_from([None, "0", "3", "soon"]),
    )
    return Scenario(
        urls=urls,
        retry_class=retry_class,
        idempotent=idempotent,
        attempts=draw(st.integers(1, 4)),
        frees=tuple(draw(st.integers(0, 3)) for _ in urls),
        outcomes=tuple(draw(st.lists(outcome, min_size=0, max_size=6))),
        bad_identity=tuple(draw(st.booleans()) for _ in urls),
        pinned=retry_class == "job_submission" and draw(st.booleans()),
        mismatch=tuple(draw(st.booleans()) for _ in urls),
    )


# The example count comes from the active Hypothesis profile (``ci`` derandomized, ``explore``
# larger), never from this decorator.
@given(scenarios())
def test_property_no_run_breaks_a_dispatch_invariant(scenario: Scenario) -> None:
    clock = Clock()
    nodes: dict[str, Node] = {}
    for url, free, bad in zip(scenario.urls, scenario.frees, scenario.bad_identity, strict=True):
        node = Node(info=info_doc("x") if bad else info_doc("m"))
        node.free(limit=3, active=3 - free)
        nodes[url] = node
    script = list(scenario.outcomes)
    pool = make_pool(
        scenario.urls,
        clock=clock,
        retry_class=scenario.retry_class,
        idempotent=scenario.idempotent,
        attempts=scenario.attempts,
        readings="service_signals" if len(scenario.urls) > 1 else "none",
        policy="ordered",
    )
    pin = scenario.urls[0] if scenario.pinned else None
    deadline = clock.t + 40.0
    run = pool.run(deadline, pin=pin)
    sends: list[tuple[str, AttemptOutcome, float]] = []
    cooling: dict[str, float] = {}
    read_at: dict[str, float] = {}
    sent_since: dict[str, int] = {}
    excluded_urls: set[str] = set()
    completed = stopped = False
    for _ in range(600):
        step = run.step()
        if step.kind == "wait":
            assert step.until is not None and clock.t < step.until <= deadline
            assert step.until - clock.t <= POLL + 1e-9
            clock.t = step.until
        elif step.kind == "probe":
            assert step.url is not None and step.probe is not None
            answer = probe_answer(nodes[step.url], step.probe)
            assert answer is not None
            if step.probe == "ready":
                read_at[step.url] = clock.t
                sent_since[step.url] = 0
            run.probe_done(step, answer[0], answer[1], None)
        elif step.kind == "send":
            assert step.url is not None
            url = step.url
            assert url in scenario.urls
            if pin is not None:
                assert url == pin  # a pinned run never leaves its endpoint
            assert url not in excluded_urls, "sent to an endpoint the call excluded"
            assert clock.t >= cooling.get(url, 0.0), "sent to an endpoint that is cooling down"
            if len(scenario.urls) > 1:
                assert url not in run.excluded()
                if url in read_at and clock.t - read_at[url] < TTL:
                    free = scenario.frees[scenario.urls.index(url)] - sent_since.get(url, 0)
                    assert free > 0, "sent to an endpoint whose fresh reading refuses it"
            if scenario.idempotent and url in {u for u, o, _ in sends if o == "ambiguous"}:
                # An idempotent call goes back to an endpoint that was ambiguous for it only
                # when every endpoint that may still be used has been (one rule for one or
                # many endpoints; the profile total is the only other bound).
                tried = {u for u, o, _ in sends if o == "ambiguous"}
                usable = [
                    u for u in scenario.urls if u not in run.excluded() and u not in excluded_urls
                ]
                assert all(u in tried for u in usable), "re-sent to a tried endpoint early"
            sent_since[url] = sent_since.get(url, 0) + 1
            outcome, advice = script.pop(0) if script else ("completed", None)
            sends.append((url, outcome, clock.t))
            advised = (
                int(advice)
                if outcome == "refused_before_start" and advice is not None and advice.isdigit()
                else None
            )
            if outcome != "completed" and (len(scenario.urls) > 1 or advised is not None):
                cooling[url] = clock.t + (COOLDOWN if advised is None else advised)
            if outcome != "completed":
                read_at.pop(url, None)  # the pool drops a reading the endpoint just contradicted
            exclude = outcome != "completed" and scenario.mismatch[scenario.urls.index(url)]
            if exclude:
                excluded_urls.add(url)
            run.finish(
                url,
                outcome,
                advice if outcome == "refused_before_start" else None,
                exclude_for_call=exclude,
            )
            if outcome == "completed":
                completed = True
                break
        else:
            stopped = True
            break
    else:
        raise AssertionError("the run did not end")
    assert completed != stopped
    assert set(run.excluded_for_call) == excluded_urls
    assert len(sends) <= scenario.attempts
    ambiguous_at = [i for i, (_, outcome, _) in enumerate(sends) if outcome == "ambiguous"]
    if ambiguous_at:
        later = sends[ambiguous_at[0] + 1 :]
        if scenario.retry_class == "paid" or (
            scenario.retry_class == "pure_compute" and not scenario.idempotent
        ):
            assert later == [], "re-sent after an ambiguous attempt"
        elif scenario.retry_class == "job_submission":
            assert all(url == sends[ambiguous_at[0]][0] for url, _, _ in later)
        # Idempotent pure_compute: how many sends follow an ambiguous one is the profile
        # total's business alone (``len(sends) <= attempts`` above); the preference for
        # untried endpoints was checked at every send.
    assert clock.t <= deadline + 1e-9


@pytest.mark.parametrize("late", ["answer", "failure", "abandon"])
def test_expired_probe_cannot_complete_the_replacement(late: str) -> None:
    clock = Clock()
    pool = make_pool(clock=clock)
    first = pool.run(clock.t + 60, pin=A)
    old = first.step()
    assert (old.kind, old.url, old.probe) == ("probe", A, "info")
    clock.t += TTL
    second = pool.run(clock.t + 60, pin=A)
    replacement = second.step()
    assert (replacement.kind, replacement.url, replacement.probe) == ("probe", A, "info")

    if late == "answer":
        first.probe_done(old, 200, info_doc("stale"))
    elif late == "failure":
        first.probe_failed(old)
    else:
        first.abandon_probe(old)

    assert pool._slots[A].probing, "late probe completion released the replacement's slot"
    assert not pool._slots[A].verified and pool._slots[A].cooldown_until == 0
    second.probe_done(replacement, 200, info_doc())
    send = second.step()
    assert (send.kind, send.url) == ("send", A)
    second.finish(A, "completed")


def test_late_ready_probe_without_replacement_preserves_the_prior_reading() -> None:
    clock = Clock()
    pool = make_pool(clock=clock)
    node = Node()
    seed = pool.run(clock.t + 60)
    info = seed.step()
    assert (info.kind, info.url, info.probe) == ("probe", A, "info")
    seed.probe_done(info, 200, info_doc())
    other = seed.step()
    assert (other.kind, other.url, other.probe) == ("probe", B, "info")
    seed.probe_done(other, 200, info_doc())
    ready = seed.step()
    assert (ready.kind, ready.url, ready.probe) == ("probe", A, "ready")
    answer = probe_answer(node, "ready")
    assert answer is not None
    seed.probe_done(ready, *answer)
    slot = pool._slots[A]
    prior = (slot.reading, slot.read_at)
    assert prior[0] is not None

    clock.t += POLL
    run = pool.run(clock.t + 60)
    late = run.step()
    assert (late.kind, late.url, late.probe) == ("probe", A, "ready")
    clock.t += TTL
    node.free(active=3)
    answer = probe_answer(node, "ready")
    assert answer is not None
    run.probe_done(late, *answer)

    assert (slot.reading, slot.read_at) == prior, "expired readiness replaced the reading"
    assert not slot.probing
