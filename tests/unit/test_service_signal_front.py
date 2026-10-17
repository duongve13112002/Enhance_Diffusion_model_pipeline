"""S1: the shared ``service-signals/1`` front (routes, readiness mapping, ``Retry-After``).

A labelled in-memory ``SignalSource`` stands in for a service, so every state is reachable
(including ``starting``, which no real listener can serve: uvicorn runs the lifespan startup
before it opens the socket). Each served service has its own wiring tests beside its harness.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from hypothesis import given
from hypothesis import strategies as st
from starlette.testclient import TestClient

from image_correction.service_boundary import InboundKeyMiddleware
from image_correction.service_signal_front import (
    ADVISED_READY_REASONS,
    PERMANENT_429_CODES,
    READY_REASONS,
    RETRY_AFTER_PEEK_BYTES,
    TRANSIENT_503_CODES,
    ActiveRequests,
    RetryAfterMiddleware,
    SignalContext,
    SignalCounters,
    SignalPolicy,
    is_signal_request,
    merged_active,
    with_signal_front,
)
from image_correction.service_signals import (
    SERVICE_SIGNALS_PROTOCOL,
    SERVICE_STARTING_CODE,
    SIGNAL_PATHS,
    Replication,
    parse_ready_reading,
)

KEY = b"Bearer TEST_ONLY_front_key"
HEADERS = {"Authorization": KEY.decode()}
STATES = ("starting", "serving", "draining", "closed", "failed")


class Source:
    """Mutable test double of a service's counters."""

    def __init__(self, **changes: Any) -> None:
        self.counters_value = SignalCounters(
            state="serving",
            requests_limit=4,
            requests_active=1,
            queue_limit=2,
            queue_depth=0,
            slots_total=1,
            slots_busy=1,
            loaded=True,
            unit="requests",
        )
        self.update(**changes)
        self.fail = False

    def update(self, **changes: Any) -> None:
        self.counters_value = replace(self.counters_value, **changes)

    def counters(self) -> SignalCounters:
        if self.fail:
            raise RuntimeError("source unreadable")
        return self.counters_value


def policy(**changes: Any) -> SignalPolicy:
    values: dict[str, Any] = {
        "retry_after_seconds": 7,
        "metrics_enabled": False,
        "ready_public": False,
    }
    values.update(changes)
    return SignalPolicy(**values)


def app_for(source: Source, **policy_changes: Any) -> tuple[FastAPI, SignalPolicy]:
    chosen = policy(**policy_changes)
    context = SignalContext(chosen, Replication(True, ()))
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    with_signal_front(app, context.front("test-service", source), drain=None)
    return app, chosen


def keyed(app: FastAPI, chosen: SignalPolicy) -> TestClient:
    return TestClient(
        InboundKeyMiddleware(app, expected_authorization=KEY, public_paths=chosen.public_paths)
    )


def test_a_serving_replica_answers_ready_with_a_capacity_block_the_shared_parser_accepts() -> None:
    app, chosen = app_for(Source())
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert response.status_code == 200
    reading = parse_ready_reading(response.status_code, response.json())
    assert reading is not None and reading.ready
    capacity = reading.capacity
    assert (capacity.requests_limit, capacity.requests_active, capacity.requests_free) == (4, 1, 3)
    assert capacity.retry_after_seconds == 7 and capacity.accepting and not capacity.saturated
    # Cold starts are not measured by any service in S1: the fields say so truthfully.
    assert capacity.cold_start_seconds_last is None and capacity.cold_starts_total == 0


@pytest.mark.parametrize("state", [state for state in STATES if state != "serving"])
def test_a_replica_that_is_not_serving_answers_503_with_a_named_reason(state: str) -> None:
    app, chosen = app_for(Source(state=state))
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert response.status_code == 503
    body = response.json()
    assert body["ready"] is False and body["reason"] in READY_REASONS
    reading = parse_ready_reading(response.status_code, body)
    assert reading is not None and not reading.ready and not reading.capacity.accepting
    # Only a state that clears without a restart carries the profile's Retry-After.
    if body["reason"] in ADVISED_READY_REASONS:
        assert response.headers["retry-after"] == "7"
    else:
        assert "retry-after" not in response.headers


@pytest.mark.parametrize(
    ("state", "advised"),
    [("starting", True), ("draining", True), ("closed", False), ("failed", False)],
)
@pytest.mark.parametrize("ready_public", [False, True])
def test_only_a_transient_not_ready_state_advises_waiting_even_on_the_public_route(
    state: str, advised: bool, ready_public: bool
) -> None:
    app, chosen = app_for(Source(state=state), ready_public=ready_public)
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert response.status_code == 503
    assert ("retry-after" in response.headers) is advised
    if advised:
        assert response.headers["retry-after"] == "7"
    if ready_public:
        assert response.json() == {"ready": False}


@pytest.mark.parametrize("ready_public", [False, True])
def test_a_starting_source_with_a_fixed_fault_code_names_it_and_advises_no_retry(
    ready_public: bool,
) -> None:
    source = Source(state="starting", fault_code="backend_identity_mismatch", loaded=True)
    app, chosen = app_for(source, ready_public=ready_public, metrics_enabled=True)
    client = keyed(app, chosen)
    response = client.get("/ready", headers=HEADERS)
    assert response.status_code == 503 and "retry-after" not in response.headers
    if ready_public:
        assert response.json() == {"ready": False}
    else:
        body = response.json()
        assert body["reason"] == "backend_identity_mismatch" and body["state"] == "starting"
        assert body["reason"] in READY_REASONS
    gauge = 'service_ready_fault{service="test-service",reason="backend_identity_mismatch"} 1'
    assert gauge in client.get("/metrics", headers=HEADERS).text


@pytest.mark.parametrize(
    ("state", "fault", "expected_reason"),
    [
        ("starting", "some_service_chosen_code", "service_starting"),
        ("starting", None, "service_starting"),
        ("failed", "backend_identity_mismatch", "service_failed"),
        ("closed", "backend_identity_mismatch", "service_closed"),
        ("draining", "backend_identity_mismatch", "service_draining"),
    ],
)
def test_only_a_starting_source_with_a_listed_fault_changes_the_ready_reason(
    state: str, fault: str | None, expected_reason: str
) -> None:
    app, chosen = app_for(Source(state=state, fault_code=fault), metrics_enabled=True)
    client = keyed(app, chosen)
    response = client.get("/ready", headers=HEADERS)
    assert response.json()["reason"] == expected_reason
    assert "service_ready_fault" not in client.get("/metrics", headers=HEADERS).text
    assert ("retry-after" in response.headers) is (expected_reason in ADVISED_READY_REASONS)


def test_a_serving_source_ignores_a_listed_fault_code() -> None:
    app, chosen = app_for(Source(fault_code="backend_identity_mismatch"), metrics_enabled=True)
    client = keyed(app, chosen)
    assert client.get("/ready", headers=HEADERS).status_code == 200
    assert "service_ready_fault" not in client.get("/metrics", headers=HEADERS).text


def test_a_stranded_resource_and_an_unreadable_source_need_a_restart_and_advise_nothing() -> None:
    app, chosen = app_for(Source(stranded=True), ready_public=True)
    assert "retry-after" not in keyed(app, chosen).get("/ready").headers
    source = Source()
    source.fail = True
    app, chosen = app_for(source)
    assert "retry-after" not in keyed(app, chosen).get("/ready", headers=HEADERS).headers


def test_a_ready_answer_of_every_state_is_far_below_the_body_peek_limit() -> None:
    """Every 503 the service builds itself is small, so the peek bound never hides advice."""
    for state in STATES:
        extra = {"image_limits": {"max_pixels": 10_000_000}, "line_features": {"boxes": "none"}}
        app, chosen = app_for(Source(state=state, extra=extra))
        response = keyed(app, chosen).get("/ready", headers=HEADERS)
        assert len(response.content) < RETRY_AFTER_PEEK_BYTES // 2


def test_the_starting_reason_is_the_shared_code() -> None:
    app, chosen = app_for(Source(state="starting"))
    body = keyed(app, chosen).get("/ready", headers=HEADERS).json()
    assert body["reason"] == SERVICE_STARTING_CODE


def test_a_saturated_replica_is_still_ready_and_says_so() -> None:
    app, chosen = app_for(Source(requests_active=4))
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True and body["saturated"] is True and body["requests_free"] == 0
    assert "retry-after" not in response.headers


def test_a_full_queue_saturates_a_service_with_free_request_slots() -> None:
    app, chosen = app_for(Source(queue_depth=2))
    body = keyed(app, chosen).get("/ready", headers=HEADERS).json()
    assert body["saturated"] is True and body["queue_free"] == 0 and body["requests_free"] == 3


def test_a_stranded_resource_is_not_ready_even_while_serving() -> None:
    app, chosen = app_for(Source(stranded=True))
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert response.status_code == 503 and response.json()["reason"] == "cleanup_failed"


def test_an_unreadable_source_fails_closed_without_a_capacity_block() -> None:
    source = Source()
    source.fail = True
    app, chosen = app_for(source)
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert response.status_code == 503
    assert response.json() == {"ready": False, "reason": "service_failed"}


@given(
    state=st.sampled_from(STATES),
    active=st.integers(0, 4),
    depth=st.integers(0, 2),
    stranded=st.booleans(),
)
def test_ready_status_is_200_exactly_for_a_serving_replica_without_a_stranded_resource(
    state: str, active: int, depth: int, stranded: bool
) -> None:
    source = Source(state=state, requests_active=active, queue_depth=depth, stranded=stranded)
    app, chosen = app_for(source)
    response = keyed(app, chosen).get("/ready", headers=HEADERS)
    assert (response.status_code == 200) == (state == "serving" and not stranded)
    assert response.json()["ready"] is (response.status_code == 200)
    # Saturation never changes readiness.
    if state == "serving" and not stranded:
        assert response.json()["saturated"] is (active == 4 or depth == 2)


def test_ready_and_metrics_need_the_key_and_health_does_not() -> None:
    source = Source()
    app, chosen = app_for(source, metrics_enabled=True)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    client = keyed(app, chosen)
    assert client.get("/health").status_code == 200
    for path in ("/ready", "/metrics"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get(path, headers=HEADERS).status_code == 200
    # Only GET and HEAD reach a public path: a POST to /health is a keyed request.
    assert client.post("/health").status_code == 401


def test_ready_public_answers_a_body_with_only_the_boolean_and_no_key() -> None:
    source = Source(requests_active=4)
    app, chosen = app_for(source, ready_public=True)
    assert chosen.public_paths == {"/health", "/ready"}
    client = keyed(app, chosen)
    ok = client.get("/ready")
    assert (ok.status_code, ok.json()) == (200, {"ready": True})
    source.update(state="draining")
    down = client.get("/ready")
    # A load balancer reads the status; the body has neither a reason nor a capacity.
    assert (down.status_code, down.json()) == (503, {"ready": False})
    # parse_ready_reading cannot read a body-less answer: S3 reads it from the keyed block.
    assert parse_ready_reading(ok.status_code, ok.json()) is None


def test_the_default_public_set_is_health_alone() -> None:
    assert policy().public_paths == {"/health"}
    assert "/v1/service-info" not in policy(ready_public=True).public_paths
    assert "/metrics" not in policy(ready_public=True, metrics_enabled=True).public_paths


def test_metrics_is_absent_unless_enabled_and_then_exposes_gauges_only() -> None:
    app, chosen = app_for(Source())
    assert keyed(app, chosen).get("/metrics", headers=HEADERS).status_code == 404
    app, chosen = app_for(Source(requests_active=4), metrics_enabled=True)
    response = keyed(app, chosen).get("/metrics", headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert 'service_saturated{service="test-service"} 1' in text
    assert 'service_ready{service="test-service"} 1' in text
    assert "# TYPE service_requests_active gauge" in text
    # Gauges only: no replica identifier, no key, no path.
    assert "replica" not in text and "Bearer" not in text


def test_metrics_report_a_closed_service_as_not_ready() -> None:
    app, chosen = app_for(Source(state="closed"), metrics_enabled=True)
    text = keyed(app, chosen).get("/metrics", headers=HEADERS).text
    assert 'service_ready{service="test-service"} 0' in text


def test_the_replica_identifier_is_stable_within_a_process_and_opaque() -> None:
    app, chosen = app_for(Source())
    client = keyed(app, chosen)
    first = client.get("/ready", headers=HEADERS).json()["replica_id"]
    second = client.get("/ready", headers=HEADERS).json()["replica_id"]
    assert first == second and len(first) == 16
    other, other_policy = app_for(Source())
    assert keyed(other, other_policy).get("/ready", headers=HEADERS).json()["replica_id"] != first


# --- Retry-After ----------------------------------------------------------------------------


def retry_app(status: int, content: object, *, headers: dict[str, str] | None = None) -> TestClient:
    inner = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @inner.get("/probe")
    async def probe() -> JSONResponse:
        return JSONResponse(content, status_code=status, headers=headers)

    return TestClient(RetryAfterMiddleware(inner, seconds=9))


def test_a_429_always_carries_the_profile_value() -> None:
    response = retry_app(429, {"error": {"code": "overloaded"}}).get("/probe")
    assert response.headers["retry-after"] == "9"
    assert retry_app(429, {"unrelated": 1}).get("/probe").headers["retry-after"] == "9"


@pytest.mark.parametrize("code", sorted(TRANSIENT_503_CODES))
def test_a_503_with_a_transient_code_carries_the_profile_value(code: str) -> None:
    response = retry_app(503, {"error": {"code": code}}).get("/probe")
    assert response.headers["retry-after"] == "9"


@pytest.mark.parametrize(
    "content",
    [
        {"error": {"code": "gpu_lease_stranded"}},
        {"error": {"code": "unsupported_runtime"}},
        {"error": {"code": ""}},
        {"error": {"code": 5}},
        # Correction's string shape is read by the same allowlist (S2): a restart code is not.
        {"error": "gpu_lease_stranded"},
        {"error": ""},
        {"detail": "service_busy"},
        {"status": "unavailable", "reason": "gpu_lease_stranded"},
        ["service_busy"],
        "service_busy",
        None,
    ],
)
def test_a_503_that_needs_a_restart_or_is_unparsable_gets_no_advice(content: object) -> None:
    assert "retry-after" not in retry_app(503, content).get("/probe").headers


@pytest.mark.parametrize("code", ["service_draining", "drain_cancelled", "service_busy"])
def test_a_503_with_a_transient_string_code_is_advised(code: str) -> None:
    """S2: correction answers ``{"error": "<code>"}``; a transient code advises waiting."""
    assert retry_app(503, {"error": code}).get("/probe").headers["retry-after"] == "9"


def test_the_middleware_leaves_a_not_ready_body_to_the_ready_handler() -> None:
    # The ready handler sets its own advice (the public body has no reason to read).
    for reason in ("service_draining", "service_failed", "gpu_lease_stranded"):
        refused = retry_app(503, {"ready": False, "reason": reason}).get("/probe")
        assert "retry-after" not in refused.headers


def test_a_429_with_a_permanent_code_gets_no_advice() -> None:
    for code in PERMANENT_429_CODES:
        assert "retry-after" not in retry_app(429, {"error": {"code": code}}).get("/probe").headers
    # The editor marks every error "retryable": false, so the code decides, not that flag.
    overloaded = retry_app(429, {"error": {"code": "overloaded", "retryable": False}}).get("/probe")
    assert overloaded.headers["retry-after"] == "9"


def test_a_large_429_body_is_still_advised_by_its_status() -> None:
    padding = "x" * (RETRY_AFTER_PEEK_BYTES + 1)
    response = retry_app(429, {"error": {"code": "overloaded"}, "padding": padding}).get("/probe")
    assert response.headers["retry-after"] == "9" and response.json()["padding"] == padding


def test_a_success_or_another_error_gets_no_advice() -> None:
    for status in (200, 400, 401, 404, 500):
        assert (
            "retry-after"
            not in retry_app(status, {"error": {"code": "service_busy"}}).get("/probe").headers
        )


def test_an_existing_header_is_never_overwritten() -> None:
    response = retry_app(429, {"error": {"code": "overloaded"}}, headers={"Retry-After": "30"}).get(
        "/probe"
    )
    assert response.headers.get_list("retry-after") == ["30"]


def test_a_503_body_over_the_peek_limit_is_passed_through_without_advice() -> None:
    padding = "x" * (RETRY_AFTER_PEEK_BYTES + 1)
    response = retry_app(503, {"error": {"code": "service_busy"}, "padding": padding}).get("/probe")
    assert response.status_code == 503 and "retry-after" not in response.headers
    assert response.json()["padding"] == padding


def test_deeply_nested_503_body_is_refused_not_crashed() -> None:
    nested = "[" * 400 + "]" * 400
    inner = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @inner.get("/probe")
    async def probe() -> Any:
        from starlette.responses import Response

        return Response(nested, status_code=503, media_type="application/json")

    response = TestClient(RetryAfterMiddleware(inner, seconds=9)).get("/probe")
    assert response.status_code == 503 and "retry-after" not in response.headers


@pytest.mark.parametrize("seconds", [-1, 1.5, True, "5", None])
def test_the_retry_after_middleware_refuses_a_bad_value(seconds: object) -> None:
    with pytest.raises(ValueError):
        RetryAfterMiddleware(FastAPI(), seconds=seconds)  # type: ignore[arg-type]


def test_a_zero_value_is_a_valid_header() -> None:
    inner = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @inner.get("/probe")
    async def probe() -> JSONResponse:
        return JSONResponse({"error": {"code": "overloaded"}}, status_code=429)

    assert (
        TestClient(RetryAfterMiddleware(inner, seconds=0)).get("/probe").headers["retry-after"]
        == "0"
    )


def test_only_the_transient_ready_reasons_advise_waiting() -> None:
    assert {SERVICE_STARTING_CODE, "service_draining"} == ADVISED_READY_REASONS
    assert ADVISED_READY_REASONS <= READY_REASONS
    assert ADVISED_READY_REASONS <= TRANSIENT_503_CODES
    # A state that needs a restart is never advised, on any route.
    needs_restart = READY_REASONS - ADVISED_READY_REASONS
    # ``backend_identity_mismatch`` (S5 fix round 1): a ``starting`` source whose fault no wait
    # clears; it needs an operator change, not a retry.
    assert needs_restart == {
        "service_closed",
        "service_failed",
        "cleanup_failed",
        "backend_identity_mismatch",
    }
    assert not needs_restart & TRANSIENT_503_CODES


# --- boundary helpers ----------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(SIGNAL_PATHS))
def test_get_and_head_on_an_exact_signal_path_are_not_counted(path: str) -> None:
    for method in ("GET", "HEAD"):
        assert is_signal_request({"method": method, "path": path})


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/ready"),
        ("PUT", "/health"),
        ("DELETE", "/metrics"),
        ("GET", "/Ready"),
        ("GET", "/ready/"),
        ("GET", "/READY"),
        ("GET", "/ready%20"),
        ("GET", "//ready"),
        ("GET", "/v1/service-info/"),
        ("GET", "/v1/embeddings"),
        ("GET", ""),
        (None, "/ready"),
    ],
)
def test_anything_else_is_a_counted_request(method: str | None, path: str) -> None:
    assert not is_signal_request({"method": method, "path": path})


def test_the_larger_of_the_two_counts_is_reported() -> None:
    boundary = ActiveRequests()
    assert merged_active(2, boundary) == 2 and merged_active(2, None) == 2
    boundary.count = 5
    assert merged_active(2, boundary) == 5
    assert boundary.closing is False


def test_the_info_block_names_the_protocol_and_the_replication() -> None:
    source = Source()
    context = SignalContext(policy(), Replication(False, ("JobStore", "BudgetLedger")))
    front = context.front("test-service", source)
    block = front.info_block()
    assert block["protocol"] == SERVICE_SIGNALS_PROTOCOL and block["replicable"] is False
    assert block["local_stores"] == ["JobStore", "BudgetLedger"]
    assert block["capacity"]["requests_limit"] == 4
    source.fail = True
    assert front.info_block()["capacity"] is None


def test_health_failure_names_the_reason_for_a_failed_or_closed_service() -> None:
    source = Source()
    front = SignalContext(policy(), Replication(True, ())).front("t", source)
    assert front.health_failure() is None
    source.update(state="draining")
    assert front.health_failure() is None  # draining is alive: it only stops being ready
    source.update(state="failed", fault_code="gpu_lease_stranded")
    assert front.health_failure() == "gpu_lease_stranded"
    source.update(state="closed", fault_code=None)
    assert front.health_failure() == "closed"
    source.update(state="serving", stranded=True)
    assert front.health_failure() == "cleanup_failed"
    source.fail = True
    assert front.health_failure() == "service_failed"


@pytest.mark.parametrize(
    "changes",
    [
        {"retry_after_seconds": -1},
        {"retry_after_seconds": 1.5},
        {"retry_after_seconds": True},
        {"metrics_enabled": 1},
        {"ready_public": "false"},
    ],
)
def test_a_signal_policy_refuses_a_bad_value(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        policy(**changes)
