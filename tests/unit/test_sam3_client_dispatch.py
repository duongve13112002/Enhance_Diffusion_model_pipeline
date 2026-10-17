"""SAM 3 client dispatch loop: outcome classification, re-send rules and probes (R3 S3 F2).

A scripted transport stands in for the network (a labelled double; nothing opens a socket) and a
fake clock only moves when the client sleeps. Fail-closed invariant: a request goes only to an
endpoint a step named; a non-idempotent segmentation request is never re-sent after a failure
that may have followed the upload (a read timeout, a reset, a 502); only a failed connect
(``connect_failed``: connect error or connect timeout, raised before any request byte is
written) and a 429/503 refusal move it on.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from image_correction.endpoint_settings import DispatchSettings
from image_correction.sam3_client import (
    MultipartPart,
    MultipartResponse,
    Sam3ClientError,
    Sam3ExternalClient,
)
from image_correction.service_signals import ready_body
from tests.config_factories import endpoint_dispatch_payload, make_sam3_external_client_config
from tests.unit.test_sam3_client import response as sam_response
from tests.unit.test_sam3_client import work_item
from tests.unit.test_service_dispatch import _reading

A = "https://a.sam.example:443/v1"
B = "https://b.sam.example:443/v1"
JSON = "application/json"
SERVICE_INFO = {"service": "sam3-segmentation", "provenance": "revision-1"}


class Clock:
    def __init__(self) -> None:
        self.t = 1_000.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def _failure(cause: BaseException) -> Sam3ClientError:
    error = Sam3ClientError("transport_failed", "External SAM 3 transport failed.")
    error.__cause__ = cause
    return error


def _ok() -> MultipartResponse:
    item = work_item()
    return MultipartResponse(200, JSON, sam_response(item).model_dump_json().encode("utf-8"))


def _status(code: int, retry_after: str | None = None) -> MultipartResponse:
    body = b'{"error":{"code":"service_busy","message":"busy"}}'
    return MultipartResponse(code, JSON, body, retry_after)


@dataclass
class Node:
    """One scripted replica: what its POSTs do in turn and what its probes answer."""

    posts: list[Callable[[], MultipartResponse] | MultipartResponse | BaseException] = field(
        default_factory=list
    )
    info: dict[str, Any] | None = field(default_factory=lambda: dict(SERVICE_INFO))
    info_status: int = 200
    ready_status: int | None = None
    received: int = 0
    probes: list[str] = field(default_factory=list)


class Transport:
    def __init__(self, nodes: Mapping[str, Node]) -> None:
        self.nodes = nodes
        self.closed = False

    def _node(self, url: str) -> Node:
        for base, node in self.nodes.items():
            if url.startswith(base.split("/v1")[0]):
                return node
        raise AssertionError(f"request to an unscripted endpoint {url}")

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        node = self._node(url)
        node.received += 1
        step = node.posts.pop(0) if node.posts else _ok()
        if isinstance(step, BaseException):
            raise step
        return step() if callable(step) else step

    def get(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        node = self._node(url)
        if url.endswith("/v1/service-info"):
            node.probes.append("info")
            if node.info is None:
                return MultipartResponse(node.info_status, JSON, b"{}")
            import json

            return MultipartResponse(node.info_status, JSON, json.dumps(node.info).encode())
        node.probes.append("ready")
        if node.ready_status is not None and node.ready_status != 200:
            return MultipartResponse(node.ready_status, JSON, b"{}")
        reading = _reading(limit=4, active=0)
        status, body = ready_body(reading.ready, reading.capacity)
        import json

        return MultipartResponse(status, JSON, json.dumps(body).encode())

    def close(self) -> None:
        self.closed = True


def _client(
    nodes: Mapping[str, Node],
    *,
    idempotent: bool = False,
    attempts: int = 3,
    endpoints: tuple[str, ...] | None = None,
) -> tuple[Sam3ExternalClient, Clock]:
    urls = endpoints or tuple(nodes)
    clock = Clock()
    dispatch = DispatchSettings.model_validate(
        endpoint_dispatch_payload(
            idempotent=idempotent,
            max_endpoint_attempts=attempts,
            policy="ordered",
            readings="service_signals" if len(urls) > 1 else "none",
            capacity_poll_seconds=2.0,
            capacity_ttl_seconds=5.0,
            cooldown_seconds=4.0,
        )
    )
    config = make_sam3_external_client_config(
        base_url=urls[0],
        endpoints=urls,
        dispatch=dispatch,
        authorization_value="opaque-test-authorization",
    )
    client = Sam3ExternalClient(config, transport=Transport(nodes), clock=clock, sleep=clock.sleep)
    return client, clock


READ_TIMEOUT = httpx.ReadTimeout("slow reply")
CONNECT_ERROR = httpx.ConnectError("refused")
CONNECT_TIMEOUT = httpx.ConnectTimeout("black hole")


@pytest.mark.parametrize("cause", [httpx.ReadTimeout("slow"), httpx.ReadError("reset")])
def test_a_lost_reply_is_never_re_sent_when_the_call_is_not_idempotent(cause: Exception) -> None:
    nodes = {A: Node(posts=[_failure(cause)]), B: Node()}
    client, _ = _client(nodes)
    with pytest.raises(Sam3ClientError) as caught:
        client.segment(work_item())
    assert caught.value.code == "transport_failed"
    assert nodes[A].received == 1 and nodes[B].received == 0

    lone = {A: Node(posts=[_failure(cause)])}
    client, _ = _client(lone, attempts=3)
    with pytest.raises(Sam3ClientError):
        client.segment(work_item())
    assert lone[A].received == 1


@pytest.mark.parametrize("failure", [CONNECT_ERROR, CONNECT_TIMEOUT])
def test_a_failed_connect_moves_on_even_when_the_call_is_not_idempotent(
    failure: Exception,
) -> None:
    nodes = {A: Node(posts=[_failure(failure)]), B: Node()}
    client, _ = _client(nodes)
    assert client.segment(work_item()).request_id == "request-1"
    assert nodes[A].received == 1 and nodes[B].received == 1

    lone = {A: Node(posts=[_failure(failure), _failure(failure)])}
    client, _ = _client(lone, attempts=3)
    assert client.segment(work_item()).request_id == "request-1"
    assert lone[A].received == 3


def test_an_idempotent_lost_reply_goes_to_the_other_endpoint_first() -> None:
    nodes = {A: Node(posts=[_failure(READ_TIMEOUT)]), B: Node()}
    client, _ = _client(nodes, idempotent=True)
    assert client.segment(work_item()).request_id == "request-1"
    assert nodes[A].received == 1 and nodes[B].received == 1


def test_an_idempotent_lone_endpoint_is_retried_up_to_the_profile_total() -> None:
    lone = {A: Node(posts=[_failure(READ_TIMEOUT), _failure(READ_TIMEOUT)])}
    client, _ = _client(lone, idempotent=True, attempts=4)
    assert client.segment(work_item()).request_id == "request-1"
    assert lone[A].received == 3
    always = {A: Node(posts=[_failure(READ_TIMEOUT)] * 6)}
    client, _ = _client(always, idempotent=True, attempts=4)
    with pytest.raises(Sam3ClientError) as caught:
        client.segment(work_item())
    assert caught.value.code == "transport_failed" and always[A].received == 4


def test_a_refusal_with_retry_after_moves_to_the_other_endpoint() -> None:
    nodes = {A: Node(posts=[_status(503, "7")]), B: Node()}
    client, _ = _client(nodes)
    assert client.segment(work_item()).request_id == "request-1"
    assert nodes[A].received == 1 and nodes[B].received == 1


def test_a_gateway_answer_is_surfaced_and_not_re_sent_for_a_non_idempotent_call() -> None:
    nodes = {A: Node(posts=[_status(502)]), B: Node()}
    client, _ = _client(nodes)
    with pytest.raises(Sam3ClientError):
        client.segment(work_item())
    assert nodes[A].received == 1 and nodes[B].received == 0


def test_a_refusal_on_a_lone_endpoint_waits_for_retry_after_then_retries() -> None:
    lone = {A: Node(posts=[_status(429, "3")])}
    client, clock = _client(lone, attempts=2)
    start = clock.t
    assert client.segment(work_item()).request_id == "request-1"
    assert lone[A].received == 2 and clock.t - start == pytest.approx(3.0)


def test_an_endpoint_whose_service_info_is_refused_or_foreign_is_never_sent_to() -> None:
    for broken in (
        Node(info_status=401, info=None),
        Node(info={"service": "other-service", "provenance": "revision-1"}),
        Node(info={"service": "sam3-segmentation", "provenance": "revision-2"}),
    ):
        nodes = {A: Node(), B: broken}
        client, _ = _client(nodes)
        assert client.segment(work_item()).request_id == "request-1"
        assert nodes[A].received == 1 and nodes[B].received == 0


def test_a_ready_answer_that_is_not_a_reading_leaves_the_endpoint_without_a_send() -> None:
    nodes = {A: Node(ready_status=401), B: Node()}
    client, _ = _client(nodes)
    assert client.segment(work_item()).request_id == "request-1"
    assert nodes[A].received == 0 and nodes[B].received == 1


def test_a_probe_without_an_answer_cools_the_endpoint_down() -> None:
    class Dead(Transport):
        def get(self, **kwargs: Any) -> MultipartResponse:
            if kwargs["url"].startswith("https://a.sam.example"):
                raise _failure(CONNECT_ERROR)
            return super().get(**kwargs)

    nodes = {A: Node(), B: Node()}
    clock = Clock()
    dispatch = DispatchSettings.model_validate(
        endpoint_dispatch_payload(
            readings="service_signals",
            policy="ordered",
            capacity_poll_seconds=2.0,
            capacity_ttl_seconds=5.0,
            cooldown_seconds=4.0,
            max_endpoint_attempts=3,
        )
    )
    config = make_sam3_external_client_config(
        base_url=A,
        endpoints=(A, B),
        dispatch=dispatch,
        authorization_value="opaque-test-authorization",
    )
    client = Sam3ExternalClient(config, transport=Dead(nodes), clock=clock, sleep=clock.sleep)
    assert client.segment(work_item()).request_id == "request-1"
    assert nodes[A].received == 0 and nodes[B].received == 1


def test_a_cancelled_probe_frees_the_probe_slot_without_judging_the_endpoint() -> None:
    # D3 (mutant B3: `_probe` without `abandon_probe`): a caller cancelled inside the probe
    # leaves nothing marked as probing and no cooldown, so the next call probes at once.
    class Cancelled(BaseException):
        pass

    class Cancelling(Transport):
        def get(self, **kwargs: Any) -> MultipartResponse:
            raise Cancelled

    nodes = {A: Node(), B: Node()}
    client, _ = _client(nodes)
    client._transport = Cancelling(nodes)
    with pytest.raises(Cancelled):
        client.segment(work_item())
    slots = list(client._pool._slots.values())
    assert slots and all(not s.probing and s.cooldown_until == 0.0 for s in slots)
    assert all(s.in_flight == 0 for s in slots)
    assert nodes[A].received == 0 and nodes[B].received == 0
