"""R3-SERVICE-RESOURCES S5: the VLM gateway in front of an attached vLLM or SGLang server.

The backend is a labelled double (``tests/support/vlm_backend_doubles.py``): these tests prove
the adapter wiring, readiness and capacity mapping, inline-only media and drain behaviour, never
that a real vLLM or SGLang server works (live qualification is ``not_run``).
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.vlm_gateway as gateway_module
from image_correction.config import RuntimeSettings, load_service_settings
from image_correction.qwen_service import QwenServiceError
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_drain import (
    DRAIN_CLOSE_FAILED,
    DRAIN_FAILED_EXIT_STATUS,
    DRAIN_STOPPED_RESIDENT_EXIT_STATUS,
    DrainController,
    counters_released,
    serve_listener,
)
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from image_correction.vlm_backend import (
    AttachedAdapter,
    AttachedBackend,
    AttachedBackendPool,
    AttachedBackendSpec,
    AttachedPoolError,
    LlamaCppAdapter,
    attached_pool,
    attached_spec,
)
from image_correction.vlm_gateway import (
    GatewayRequestPolicy,
    VlmGatewayError,
    create_vlm_gateway_app,
    gateway_request_policy,
    serve_vlm_gateway,
    validate_gateway_request,
)
from image_correction.vlm_runtime import runtime_adapter
from tests.config_factories import plaintext_loopback_tls
from tests.support.drain_checks import assert_draining_refusal, drain_finished
from tests.support.vlm_backend_doubles import (
    ALIAS,
    ScriptedTransport,
    chat_reply,
    good_routes,
)

KINDS = ("vllm", "sglang", "llama_cpp")
ATTACHED = ("vllm", "sglang")
RELEASES = {"vllm": "v0.30.0", "sglang": "v0.5.20"}
VERSION_PATHS = {"vllm": "/version", "sglang": "/server_info"}
EXAMPLES = {
    "vllm": "configs/services/vlm-attached-vllm.example.yaml",
    "sglang": "configs/services/vlm-attached-sglang.example.yaml",
}
DUMMY_KEY = "dummy-gateway-key-for-tests"
AUTH = {"Authorization": f"Bearer {DUMMY_KEY}"}
RETRY_AFTER_SECONDS = 7
CHAT = "/v1/chat/completions"


def settings(**overrides: object) -> Any:
    values: dict[str, object] = {
        "max_concurrent_requests": 2,
        "max_request_bytes": 8_192,
        "max_response_bytes": 4_096,
        "request_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return dataclasses.make_dataclass("S", list(values))(**values)


def policy(kind: str, **overrides: Any) -> GatewayRequestPolicy:
    adapter = runtime_adapter(kind)
    values: dict[str, Any] = {
        "model_alias": ALIAS,
        "max_output_tokens": 256,
        "max_image_bytes": 256,
        "max_total_image_bytes": 512,
        "max_images_per_request": 4,
        "max_image_pixels": 64,
        "max_json_schema_bytes": 2_048,
        "max_json_schema_depth": 8,
        "sampling_temperature_max": 2.0,
        "max_tokens_field": adapter.max_tokens_field,
        "thinking_budget_field": adapter.thinking_budget_field,
        "repetition_penalty_field": adapter.repetition_penalty_field,
        "allowed_fields": frozenset({"model", "messages", "n", "stream", "response_format"})
        | adapter.documented_wire_fields(),
    }
    values.update(overrides)
    return GatewayRequestPolicy(**values)


def chat(kind: str = "vllm", **extra: object) -> dict[str, object]:
    return {
        "model": ALIAS,
        "messages": [{"role": "user", "content": "hi"}],
        runtime_adapter(kind).max_tokens_field: 64,
        **extra,
    }


def png_url(size: tuple[int, int] = (1, 1)) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def with_image(url: object, kind: str = "vllm") -> dict[str, object]:
    body = chat(kind)
    body["messages"] = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "look"},
                {"type": "image_url", "image_url": {"url": url}},
            ],
        }
    ]
    return body


class Attached:
    """One attached gateway under test: pool, double transport, upstream log, app."""

    def __init__(
        self,
        kind: str = "vllm",
        *,
        capacity: int = 2,
        upstream: Any = None,
        drain: DrainController | None = None,
        poll_interval: float = 0.01,
        transport: ScriptedTransport | None = None,
        metrics_enabled: bool = False,
        ready_public: bool = False,
        **overrides: object,
    ) -> None:
        self.kind = kind
        self.transport = transport or ScriptedTransport(good_routes(kind))
        spec = AttachedBackendSpec(
            kind=kind,  # type: ignore[arg-type]
            alias=ALIAS,
            reported_root=None,
            release=RELEASES[kind],
            base_url="http://127.0.0.1:8000/v1",
            probe_timeout_seconds=0.5,
            poll_interval_seconds=poll_interval,
        )
        self.backend = AttachedBackend(spec, transport=self.transport)
        self.pool = AttachedBackendPool(self.backend, capacity=capacity, max_queue_requests=4)
        self.urls: list[str] = []
        self.bodies: list[bytes] = []
        self._reply: Any = upstream
        self.drain = drain
        context = SignalContext(
            SignalPolicy(RETRY_AFTER_SECONDS, metrics_enabled, ready_public),
            Replication(True, ()),
            drain,
        )
        app = create_vlm_gateway_app(
            self.pool,
            settings(**overrides),
            policy=policy(kind),
            upstream_post=self._post,
            signals=context,
            adapter=AttachedAdapter(kind, ALIAS),  # type: ignore[arg-type]
        )
        self.app = wrap_inbound_app(
            app,
            InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY)),
            bearer=True,
            public_paths=context.policy.public_paths,
        )

    def _post(self, url: str, body: bytes, **_kwargs: Any) -> tuple[int, bytes]:
        self.urls.append(url)
        self.bodies.append(body)
        if self._reply is None:
            return 200, chat_reply()
        return self._reply(url, body)

    def wait_ready(self, client: TestClient, ready: bool = True) -> dict[str, Any]:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            body = client.get("/ready", headers=AUTH).json()
            if body["ready"] is ready:
                return body  # type: ignore[no-any-return]
            time.sleep(0.01)
        raise AssertionError("readiness did not settle")


def poller_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "vlm-backend-poller" and t.is_alive()]


# ---- readiness through the real app lifespan ----


@pytest.mark.parametrize("kind", ATTACHED)
def test_the_gateway_is_not_ready_and_refuses_chats_until_the_first_good_poll(kind: str) -> None:
    gate = threading.Event()
    transport = ScriptedTransport(good_routes(kind))
    transport.routes["/health"] = lambda: (gate.wait(10), (200, b""))[1]
    gateway = Attached(kind, transport=transport)
    try:
        with TestClient(gateway.app) as client:
            starting = client.get("/ready", headers=AUTH)
            assert starting.status_code == 503
            body = starting.json()
            assert body["ready"] is False and body["state"] == "starting"
            assert body["reason"] == "service_starting"
            assert starting.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            refused = client.post(CHAT, json=chat(kind), headers=AUTH)
            assert refused.status_code == 503
            assert refused.json() == {"error": {"code": "service_starting"}}
            assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            assert gateway.urls == []
            gate.set()
            ready = gateway.wait_ready(client)
            assert ready["state"] == "serving" and ready["loaded"] is True
            assert client.post(CHAT, json=chat(kind), headers=AUTH).status_code == 200
    finally:
        gate.set()
    assert poller_threads() == []


@pytest.mark.parametrize("kind", ATTACHED)
def test_a_chat_is_forwarded_to_the_attached_server_and_the_answer_passes(kind: str) -> None:
    gateway = Attached(kind)
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        answer = client.post(CHAT, json=chat(kind), headers=AUTH)
    assert answer.status_code == 200 and answer.json()["model"] == ALIAS
    assert gateway.urls == ["http://127.0.0.1:8000/v1/chat/completions"]
    forwarded = json.loads(gateway.bodies[0])
    assert forwarded["model"] == ALIAS and forwarded["n"] == 1
    assert runtime_adapter(kind).max_tokens_field in forwarded


@pytest.mark.parametrize("kind", ATTACHED)
def test_service_info_and_ready_carry_the_backend_block_and_signal_mapping(kind: str) -> None:
    gateway = Attached(kind, capacity=8, max_concurrent_requests=8)
    with TestClient(gateway.app) as client:
        ready = gateway.wait_ready(client)
        info = client.get("/v1/service-info", headers=AUTH).json()
    block = info["backend"]
    assert block["kind"] == kind and block["identity"] == "declared"
    assert block["version_declared"] == RELEASES[kind]
    assert block["version_reported"] == RELEASES[kind].removeprefix("v")
    assert block["gpu"] == "operator_owned" and block["capacity_source"] == "backend"
    assert info["gpu_lease"] == [{"mode": "operator_owned", "held": False}]
    assert info["signals"]["protocol"] == "service-signals/1"
    assert ready["slots_total"] == 8 and ready["requests_limit"] == 8
    assert ready["unit"] == "requests" and ready["loaded"] is True
    assert ready["backend"] == block == info["signals"]["capacity"]["backend"]
    running, waiting = (2, 1) if kind == "vllm" else (3, 0)
    assert ready["queue_limit"] == 4 and ready["queue_depth"] == waiting
    assert ready["slots_busy"] == running


@pytest.mark.parametrize("kind", ATTACHED)
def test_a_swapped_backend_is_refused_between_polls_and_recovers(kind: str) -> None:
    gateway = Attached(kind)
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        good = good_routes(kind)
        gateway.transport.routes["/v1/models"] = (
            200,
            json.dumps({"data": [{"id": "some-other-model"}]}).encode(),
        )
        gateway.wait_ready(client, ready=False)
        refused = client.post(CHAT, json=chat(kind), headers=AUTH)
        assert refused.status_code == 503
        assert refused.json() == {"error": {"code": "backend_identity_mismatch"}}
        assert "retry-after" not in refused.headers  # an operator fixes a swapped backend
        calls = len(gateway.urls)
        gateway.transport.routes["/v1/models"] = good["/v1/models"]
        gateway.transport.routes[VERSION_PATHS[kind]] = (200, b'{"version":"0.0.1"}')
        gateway.wait_ready(client, ready=False)
        assert client.post(CHAT, json=chat(kind), headers=AUTH).status_code == 503
        gateway.transport.routes[VERSION_PATHS[kind]] = good[VERSION_PATHS[kind]]
        gateway.wait_ready(client)
        assert client.post(CHAT, json=chat(kind), headers=AUTH).status_code == 200
    assert len(gateway.urls) == calls + 1  # a refused chat never reached the backend


MISMATCHES = {
    "identity": ("backend_identity_mismatch", "SECRET-OTHER-MODEL"),
    "version": ("backend_version_mismatch", "SECRET-0.0.1"),
    # Review P3-2: a 200 answer the pinned protocol refuses (here a models route that is not JSON)
    # is the same operator-visible configuration fault as a mismatch, not a silent ``starting``.
    "protocol": ("backend_protocol_error", "SECRET-HTML-PAGE"),
}
MISMATCH_CODE = "backend_identity_mismatch"
FAULT_GAUGE = f'service_ready_fault{{service="qwen-vlm-gateway",reason="{MISMATCH_CODE}"}} 1'


def break_backend(gateway: Attached, kind: str, mismatch: str) -> None:
    if mismatch == "identity":
        body = json.dumps({"data": [{"id": "SECRET-OTHER-MODEL"}]}).encode()
        gateway.transport.routes["/v1/models"] = (200, body)
    elif mismatch == "protocol":
        gateway.transport.routes["/v1/models"] = (200, b"<html>SECRET-HTML-PAGE</html>")
    else:
        gateway.transport.routes[VERSION_PATHS[kind]] = (200, b'{"version":"SECRET-0.0.1"}')


def wait_for_reason(client: TestClient, reason: str | None) -> Any:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        answer = client.get("/ready", headers=AUTH)
        if answer.json().get("reason") == reason:
            return answer
        time.sleep(0.01)
    raise AssertionError("the ready reason did not settle")


@pytest.mark.parametrize("kind", ATTACHED)
@pytest.mark.parametrize("mismatch", sorted(MISMATCHES))
def test_a_permanent_mismatch_is_named_on_ready_and_metrics_and_advises_no_retry(
    kind: str, mismatch: str
) -> None:
    gateway = Attached(kind, metrics_enabled=True)
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        assert FAULT_GAUGE not in client.get("/metrics", headers=AUTH).text
        break_backend(gateway, kind, mismatch)
        answer = wait_for_reason(client, MISMATCH_CODE)
        body = answer.json()
        assert answer.status_code == 503 and body["state"] == "starting"
        assert body["backend"]["reason"] == MISMATCHES[mismatch][0]
        assert "retry-after" not in answer.headers  # waiting cannot fix a wrong backend
        metrics = client.get("/metrics", headers=AUTH).text
        assert FAULT_GAUGE in metrics and 'service_ready{service="qwen-vlm-gateway"} 0' in metrics
        # ``/metrics`` carries only the fixed code; the keyed block already shows the bounded
        # reported version (S5), but never a listed model id.
        assert "SECRET" not in metrics and "SECRET-OTHER-MODEL" not in answer.text
        good = good_routes(kind)
        gateway.transport.routes["/v1/models"] = good["/v1/models"]
        gateway.transport.routes[VERSION_PATHS[kind]] = good[VERSION_PATHS[kind]]
        gateway.wait_ready(client)
        recovered = client.get("/metrics", headers=AUTH).text
        assert FAULT_GAUGE not in recovered


@pytest.mark.parametrize("kind", ATTACHED)
def test_the_public_ready_route_advises_no_retry_for_a_mismatch_but_still_for_a_slow_start(
    kind: str,
) -> None:
    gateway = Attached(kind, ready_public=True)
    gate = threading.Event()
    gateway.transport.routes["/health"] = lambda: (gate.wait(10), (200, b""))[1]
    try:
        with TestClient(gateway.app) as client:
            starting = client.get("/ready")
            assert starting.status_code == 503 and starting.json() == {"ready": False}
            assert starting.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            gate.set()
            deadline = time.monotonic() + 10
            while client.get("/ready").status_code != 200 and time.monotonic() < deadline:
                time.sleep(0.01)
            break_backend(gateway, kind, "identity")
            deadline = time.monotonic() + 10
            mismatched = client.get("/ready")
            while mismatched.status_code == 200 and time.monotonic() < deadline:
                time.sleep(0.01)
                mismatched = client.get("/ready")
            assert mismatched.status_code == 503 and mismatched.json() == {"ready": False}
            assert "retry-after" not in mismatched.headers
    finally:
        gate.set()


@pytest.mark.parametrize("kind", ATTACHED)
@pytest.mark.parametrize("mismatch", sorted(MISMATCHES))
def test_a_mismatch_is_logged_once_per_episode_without_backend_content(
    kind: str, mismatch: str, caplog: pytest.LogCaptureFixture
) -> None:
    gateway = Attached(kind)
    caplog.set_level("WARNING", logger="image_correction.vlm_backend")
    break_backend(gateway, kind, mismatch)
    for _ in range(5):
        gateway.backend.poll_once()
    (record,) = [r for r in caplog.records if r.name == "image_correction.vlm_backend"]
    text = record.getMessage()
    assert MISMATCHES[mismatch][0] in text and kind in text and RELEASES[kind] in text
    assert "SECRET" not in text and "127.0.0.1" not in text
    # A recovery ends the episode; the next mismatch is announced again.
    good = good_routes(kind)
    gateway.transport.routes["/v1/models"] = good["/v1/models"]
    gateway.transport.routes[VERSION_PATHS[kind]] = good[VERSION_PATHS[kind]]
    assert gateway.backend.poll_once().ready
    break_backend(gateway, kind, mismatch)
    gateway.backend.poll_once()
    assert len([r for r in caplog.records if r.name == "image_correction.vlm_backend"]) == 2


def test_other_unready_reasons_are_not_logged_as_mismatches(
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway = Attached("vllm")
    caplog.set_level("WARNING", logger="image_correction.vlm_backend")
    gateway.transport.routes["/health"] = httpx.ConnectError("refused")
    for _ in range(3):
        gateway.backend.poll_once()
    gateway.transport.routes["/health"] = (503, b"")
    gateway.backend.poll_once()
    assert [r for r in caplog.records if r.name == "image_correction.vlm_backend"] == []


@pytest.mark.parametrize("kind", ATTACHED)
def test_a_version_route_that_does_not_answer_is_transient_not_a_mismatch(
    kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Review P3-2: one non-200 from the version route says nothing about the release. It reads
    # like any outage: ``Retry-After``, chat code ``upstream_unavailable``, no fault code, no
    # WARNING; the next good cycle serves again.
    gateway = Attached(kind, metrics_enabled=True)
    caplog.set_level("WARNING", logger="image_correction.vlm_backend")
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        gateway.transport.routes[VERSION_PATHS[kind]] = (404, b"")
        answer = wait_for_reason(client, "service_starting")
        assert answer.status_code == 503 and answer.json()["backend"]["reason"] == (
            "backend_unhealthy"
        )
        assert answer.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        assert FAULT_GAUGE not in client.get("/metrics", headers=AUTH).text
        refused = client.post(CHAT, json=chat(kind), headers=AUTH)
        assert refused.status_code == 503
        assert refused.json() == {"error": {"code": "upstream_unavailable"}}
        assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        gateway.transport.routes[VERSION_PATHS[kind]] = good_routes(kind)[VERSION_PATHS[kind]]
        gateway.wait_ready(client)
    assert [r for r in caplog.records if r.name == "image_correction.vlm_backend"] == []


@pytest.mark.parametrize("kind", ATTACHED)
def test_an_unreachable_backend_makes_the_gateway_unready_without_a_restart_signal(
    kind: str,
) -> None:
    gateway = Attached(kind)
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        gateway.transport.routes["/health"] = httpx.ConnectError("refused")
        down = gateway.wait_ready(client, ready=False)
        assert down["state"] == "starting"  # not failed: restarting the gateway cannot help
        assert client.get("/health").status_code == 200
        refused = client.post(CHAT, json=chat(kind), headers=AUTH)
        assert refused.status_code == 503
        assert refused.json() == {"error": {"code": "upstream_unavailable"}}


def test_a_metrics_failure_never_changes_gateway_readiness() -> None:
    gateway = Attached("vllm")
    gateway.transport.routes["/metrics"] = (500, b"")
    with TestClient(gateway.app) as client:
        ready = gateway.wait_ready(client)
        assert ready["ready"] is True
        assert (
            client.get("/v1/service-info", headers=AUTH).json()["backend"]["capacity_source"]
            == "local"
        )


# ---- answers ----


def reply_with(status: int, payload: bytes) -> Any:
    return lambda _url, _body: (status, payload)


@pytest.mark.parametrize("kind", ATTACHED)
@pytest.mark.parametrize(
    ("status", "payload", "expected_status", "code"),
    [
        (400, b'{"error":{"message":"SECRET-PROMPT-TEXT"}}', 502, "upstream_rejected"),
        (404, b"SECRET-PROMPT-TEXT", 502, "upstream_rejected"),
        (422, b'{"detail":"SECRET-PROMPT-TEXT"}', 502, "upstream_rejected"),
        (429, b'{"error":"SECRET-PROMPT-TEXT"}', 503, "upstream_unavailable"),
        (500, b"Traceback SECRET-PROMPT-TEXT", 503, "upstream_unavailable"),
        (503, b'{"error":"SECRET-PROMPT-TEXT"}', 503, "upstream_unavailable"),
        (200, b"SECRET-PROMPT-TEXT", 502, "invalid_upstream_response"),
        (200, b"[]", 502, "invalid_upstream_response"),
        (200, chat_reply("SECRET-PROMPT-TEXT"), 502, "backend_identity_mismatch"),
        (200, b'{"choices": []}', 502, "backend_identity_mismatch"),
    ],
)
def test_a_backend_answer_outside_the_contract_becomes_a_fixed_error_without_its_body(
    kind: str, status: int, payload: bytes, expected_status: int, code: str
) -> None:
    gateway = Attached(kind, upstream=reply_with(status, payload))
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        answer = client.post(CHAT, json=chat(kind), headers=AUTH)
    assert answer.status_code == expected_status
    assert answer.json() == {"error": {"code": code}}
    assert "SECRET-PROMPT-TEXT" not in answer.text


def test_the_supervised_llama_cpp_path_still_passes_every_answer_through() -> None:
    class Pool:
        class Replica:
            base_url = "http://127.0.0.1:18080/v1"
            stranded = False
            loaded = True

            def gpu_lease_snapshot(self) -> dict[str, Any]:
                return {"mode": "host_lease", "gpu_ids": [0], "replica_holds_lease": False}

        supervisors = (Replica(),)
        closed = False
        busy_replicas = 0

        def lease(self, **_kwargs: object) -> Any:
            replica = self.Replica()

            class Context:
                def __enter__(self) -> Any:
                    return replica

                def __exit__(self, *_: object) -> None:
                    return None

            return Context()

        def stop(self) -> None:
            self.closed = True

    for status, payload in ((503, b'{"error":"busy"}'), (418, b"teapot"), (400, b"{}")):
        app = create_vlm_gateway_app(
            Pool(),  # type: ignore[arg-type]
            settings(),
            policy=policy("llama_cpp"),
            upstream_post=lambda *_a, status=status, payload=payload, **_k: (status, payload),
        )
        security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
        with TestClient(wrap_inbound_app(app, security, bearer=True)) as client:
            answer = client.post(CHAT, json=chat("llama_cpp"), headers=AUTH)
        assert answer.status_code == status and answer.content == payload
    assert isinstance(LlamaCppAdapter(), LlamaCppAdapter)


# ---- concurrency ----


@pytest.mark.asyncio
async def test_overlapping_chats_run_concurrently_up_to_the_cap_and_the_next_is_refused() -> None:
    lock = threading.Lock()
    entered: list[int] = []
    release = threading.Event()

    def held(_url: str, _body: bytes) -> tuple[int, bytes]:
        with lock:
            entered.append(1)
        release.wait(timeout=10)
        return 200, chat_reply()

    gateway = Attached("vllm", capacity=2, upstream=held, request_timeout_seconds=20.0)
    gateway.backend.poll_once()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway.app), base_url="http://gateway"
        ) as client:
            posts = [
                asyncio.create_task(client.post(CHAT, json=chat(), headers=AUTH)) for _ in range(2)
            ]
            for _ in range(500):
                with lock:
                    if len(entered) == 2:
                        break
                await asyncio.sleep(0.01)
            assert len(entered) == 2, "the two requests did not overlap"
            assert gateway.pool.busy_replicas == 2
            refused = await client.post(CHAT, json=chat(), headers=AUTH)
            assert refused.status_code == 429
            assert refused.json() == {"error": {"code": "overloaded"}}
            full = (await client.get("/ready", headers=AUTH)).json()
            assert full["saturated"] is True and full["requests_active"] == 2
            release.set()
            results = await asyncio.gather(*posts)
    finally:
        release.set()
    assert [item.status_code for item in results] == [200, 200]
    assert gateway.pool.busy_replicas == 0


@pytest.mark.asyncio
async def test_the_backend_sequence_capacity_refuses_before_the_gateway_cap() -> None:
    entered = threading.Event()
    release = threading.Event()

    def held(_url: str, _body: bytes) -> tuple[int, bytes]:
        entered.set()
        release.wait(timeout=10)
        return 200, chat_reply()

    gateway = Attached(
        "sglang", capacity=1, upstream=held, max_concurrent_requests=2, request_timeout_seconds=20.0
    )
    gateway.backend.poll_once()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway.app), base_url="http://gateway"
        ) as client:
            first = asyncio.create_task(client.post(CHAT, json=chat("sglang"), headers=AUTH))
            assert await asyncio.to_thread(entered.wait, 10)
            second = await client.post(CHAT, json=chat("sglang"), headers=AUTH)
            assert second.status_code == 429
            assert second.json() == {"error": {"code": "overloaded"}}
            release.set()
            assert (await first).status_code == 200
    finally:
        release.set()


# ---- lifecycle and drain ----


def test_the_poller_starts_with_the_app_and_nothing_survives_it() -> None:
    gateway = Attached("vllm")
    assert poller_threads() == []
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        assert len(poller_threads()) == 1
    assert poller_threads() == []
    assert gateway.pool.closed
    calls = len(gateway.transport.calls)
    time.sleep(0.05)
    assert len(gateway.transport.calls) == calls


@pytest.mark.asyncio
async def test_a_drain_cancels_the_chat_closes_the_pool_and_never_touches_the_backend() -> None:
    entered = threading.Event()
    release = threading.Event()

    def held(_url: str, _body: bytes) -> tuple[int, bytes]:
        entered.set()
        release.wait(timeout=10)
        return 200, chat_reply()

    drain = DrainController(deadline_seconds=0)
    gateway = Attached("vllm", upstream=held, drain=drain, request_timeout_seconds=30.0)
    gateway.backend.poll_once()
    calls = len(gateway.transport.calls)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway.app), base_url="http://gateway"
        ) as client:
            task = asyncio.create_task(client.post(CHAT, json=chat(), headers=AUTH))
            assert await asyncio.to_thread(entered.wait, 10)
            assert (await client.post("/v1/drain", headers=AUTH)).status_code == 202
            cut = await asyncio.wait_for(task, 20)
            release.set()
            await drain_finished(drain)
    finally:
        release.set()
    assert cut.status_code == 503 and cut.json()["error"]["code"] == "drain_cancelled"
    # The gateway stopped cleanly (pool closed, poller gone, backend untouched) but the drain
    # does not claim a release: the operator's model still holds its VRAM (S5 fix round 1 F1),
    # so it is ``stopped_resident``, neither ``closed`` nor ``failed``.
    assert gateway.pool.closed and drain.state == "stopped_resident"
    assert drain.failure_code is None
    assert gateway.pool.busy_replicas == 0
    assert len(gateway.transport.calls) == calls
    closed = gateway.pool.signal_counters(2, 0)
    assert closed.state == "closed" and closed.slots_busy == 0 and closed.loaded is True


@pytest.mark.parametrize("kind", ATTACHED)
@pytest.mark.parametrize("trigger", ["http", "sigterm"])
def test_an_idle_attached_gateway_never_ends_a_drain_in_the_released_outcome(
    kind: str, trigger: str
) -> None:
    drain = DrainController(deadline_seconds=0)
    gateway = Attached(kind, drain=drain)
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        drain.request(trigger)  # type: ignore[arg-type]
    # The lifespan close ran the drain's close once and read its proof.
    assert gateway.pool.closed and poller_threads() == []
    assert drain.state == "stopped_resident" and drain.failure_code is None
    assert drain.state != "closed"


@pytest.mark.asyncio
async def test_a_stopped_resident_attached_gateway_reads_closed_and_never_released() -> None:
    drain = DrainController(deadline_seconds=0)
    gateway = Attached("vllm", drain=drain)
    gateway.backend.poll_once()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=gateway.app), base_url="http://gateway"
    ) as client:
        assert (await client.post("/v1/drain", headers=AUTH)).status_code == 202
        await drain_finished(drain)
        health = await client.get("/health")
        ready = await client.get("/ready", headers=AUTH)
    assert drain.state == "stopped_resident" and drain.finished
    assert health.status_code == 503 and health.json()["reason"] == "closed"
    assert ready.status_code == 503 and ready.json()["reason"] == "service_closed"
    assert counters_released(gateway.pool.signal_counters(2, 0)) is False


def test_the_attached_listener_exits_with_the_stopped_resident_status_not_zero_or_four() -> None:
    drain = DrainController(deadline_seconds=0)
    drain.request("sigterm")
    gateway = Attached("sglang", drain=drain)
    outcome: list[BaseException | None] = []

    def run() -> None:
        try:
            serve_listener(gateway.app, drain=drain, host="127.0.0.1", port=0, log_level="warning")
            outcome.append(None)
        except BaseException as error:  # the test reads the exit
            outcome.append(error)

    thread = threading.Thread(target=run, name="attached-listener-test")
    thread.start()
    thread.join(30)
    assert not thread.is_alive()
    (result,) = outcome
    assert isinstance(result, SystemExit) and result.code == DRAIN_STOPPED_RESIDENT_EXIT_STATUS
    assert result.code not in {0, DRAIN_FAILED_EXIT_STATUS}
    assert poller_threads() == []


@pytest.mark.asyncio
async def test_a_failed_close_of_an_attached_gateway_still_fails_the_drain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drain = DrainController(deadline_seconds=0)
    gateway = Attached("vllm", drain=drain)
    gateway.backend.poll_once()

    def refuse() -> None:
        raise AttachedPoolError("labelled stop failure")

    monkeypatch.setattr(gateway.pool, "stop", refuse)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=gateway.app), base_url="http://gateway"
    ) as client:
        assert (await client.post("/v1/drain", headers=AUTH)).status_code == 202
        await drain_finished(drain)
    assert drain.state == "failed" and drain.failure_code == DRAIN_CLOSE_FAILED


def test_a_drained_attached_gateway_refuses_new_chats_with_retry_after() -> None:
    drain = DrainController(deadline_seconds=30)
    gateway = Attached("sglang", drain=drain)
    drain.request("sigterm")
    with TestClient(gateway.app) as client:
        refused = client.post(CHAT, json=chat("sglang"), headers=AUTH)
    assert_draining_refusal(refused, RETRY_AFTER_SECONDS)
    assert gateway.urls == []


# ---- inline-only media (safety-bound source rule, no profile key) ----

REMOTE_MEDIA = [
    "http://example.com/a.png",
    "https://example.com/a.png",
    "HTTP://EXAMPLE.COM/A.PNG",
    "file:///etc/passwd",
    "file://localhost/etc/passwd",
    "/etc/passwd",
    "C:\\Windows\\win.ini",
    "../secret.png",
    "ftp://example.com/a.png",
    "gopher://127.0.0.1:6379/_PING",
    "http://127.0.0.1:8000/metrics",
    "http://169.254.169.254/latest/meta-data/",
    "s3://bucket/key.png",
    "data:text/plain;base64,aGVsbG8=",
    "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
    "data:image/gif;base64,R0lGODlhAQABAAAAACw=",
    "data:image/png,rawbytes",
    "data:image/png;charset=utf-8;base64,AAAA",
    "DATA:image/png;base64,AAAA",
    " data:image/png;base64,AAAA",
    "data:image/png;base64,AAAA\n",
    "data://image/png;base64,AAAA",
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEA"
    "HVD8bAAAAABJRU5ErkJggg==",
    "",
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("url", REMOTE_MEDIA)
def test_remote_local_and_non_inline_media_are_refused_for_every_backend_kind(
    kind: str, url: str
) -> None:
    with pytest.raises(gateway_module._RejectedRequestError) as raised:
        validate_gateway_request(json.dumps(with_image(url, kind)).encode(), policy(kind))
    assert raised.value.code in {"unsupported_image_url", "invalid_image"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "image_url",
    ["http://example.com/a.png", {"url": "http://example.com/a.png", "detail": "high"}, {}, None],
)
def test_non_object_or_extended_image_parts_are_refused(kind: str, image_url: object) -> None:
    body = with_image("x", kind)
    body["messages"][0]["content"][1]["image_url"] = image_url  # type: ignore[index]
    with pytest.raises(gateway_module._RejectedRequestError):
        validate_gateway_request(json.dumps(body).encode(), policy(kind))


@pytest.mark.parametrize("kind", KINDS)
def test_an_inline_image_is_accepted_for_every_backend_kind(kind: str) -> None:
    forwarded = validate_gateway_request(
        json.dumps(with_image(png_url(), kind)).encode(), policy(kind)
    )
    assert json.loads(forwarded)["messages"][0]["content"][1]["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )


@pytest.mark.parametrize("kind", ATTACHED)
def test_a_refused_media_request_never_reaches_the_attached_server(kind: str) -> None:
    gateway = Attached(kind)
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        refused = client.post(
            CHAT, json=with_image("http://127.0.0.1:8000/metrics", kind), headers=AUTH
        )
    assert refused.status_code == 400
    assert refused.json() == {"error": {"code": "unsupported_image_url"}}
    assert gateway.urls == []


@given(st.text(max_size=60).filter(lambda text: not text.startswith("data:image/")))
def test_property_only_a_data_image_url_can_pass_the_media_gate(url: str) -> None:
    for kind in KINDS:
        with pytest.raises(gateway_module._RejectedRequestError):
            validate_gateway_request(json.dumps(with_image(url, kind)).encode(), policy(kind))


# ---- unsupported parameters ----

KIND_FIELDS = {
    "llama_cpp": {"max_tokens": 64, "repeat_penalty": 1.0, "reasoning_budget_tokens": 8},
    "vllm": {"max_completion_tokens": 64, "repetition_penalty": 1.0, "thinking_token_budget": 8},
    "sglang": {"max_completion_tokens": 64, "repetition_penalty": 1.0},
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other", KINDS)
def test_a_field_documented_only_for_another_kind_is_refused(kind: str, other: str) -> None:
    for field, value in KIND_FIELDS[other].items():
        body = chat(kind) | {field: value}
        mine = runtime_adapter(kind).documented_wire_fields()
        if field in mine:
            validate_gateway_request(json.dumps(body).encode(), policy(kind))
        else:
            with pytest.raises(gateway_module._RejectedRequestError) as raised:
                validate_gateway_request(json.dumps(body).encode(), policy(kind))
            assert raised.value.code == "unsupported_field"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "field",
    [
        "logit_bias",
        "tools",
        "tool_choice",
        "guided_json",
        "guided_regex",
        "extra_body",
        "logprobs",
        "user",
        "stream_options",
        "best_of",
        "use_beam_search",
        "echo",
        "prompt",
        "cache_prompt",
        "grammar",
        "json_schema",
        "regex",
        "ebnf",
        "continue_final_message",
        "documents",
    ],
)
def test_undocumented_backend_parameters_are_refused_for_every_kind(kind: str, field: str) -> None:
    body = chat(kind, **{field: {"x": 1}})
    with pytest.raises(gateway_module._RejectedRequestError) as raised:
        validate_gateway_request(json.dumps(body).encode(), policy(kind))
    assert raised.value.code == "unsupported_field"


# ---- composition from the profile ----


@pytest.mark.parametrize("kind", ATTACHED)
def test_the_factory_builds_pool_spec_and_adapter_from_the_validated_profile(
    project_root: Path, kind: str
) -> None:
    vision = load_service_settings(EXAMPLES[kind], project_root, "vlm").settings.require_vision()
    spec = attached_spec(vision)
    assert (spec.kind, spec.alias, spec.release) == (kind, ALIAS, RELEASES[kind])
    assert spec.base_url == "http://127.0.0.1:8000/v1"
    assert spec.probe_timeout_seconds == vision.readiness_probe_timeout_seconds
    assert spec.poll_interval_seconds == vision.readiness_poll_interval_seconds
    pool, adapter = attached_pool(vision, transport=ScriptedTransport(good_routes(kind)))
    assert pool.capacity == 8 and pool.max_queue_requests == 16
    assert adapter.kind == kind
    assert pool.closed is False and poller_threads() == []
    policy_ = gateway_request_policy(vision)
    assert policy_.max_tokens_field == runtime_adapter(kind).max_tokens_field


def test_the_pool_capacity_is_the_slots_times_the_data_parallel_degree(project_root: Path) -> None:
    payload = load_service_settings(EXAMPLES["vllm"], project_root, "vlm").settings.model_dump(
        mode="python"
    )
    payload["vision"]["resources"]["gpu_ids"] = [0, 1]
    payload["vision"]["resources"]["gpu_vram_budget_bytes"] = {0: 41_000_000_000, 1: 41_000_000_000}
    payload["vision"]["backend"]["parallelism"] = {"tensor": 1, "pipeline": 1, "data": 2}
    payload["vision"]["backend"]["max_queue_requests"] = None
    vision = RuntimeSettings.model_validate(payload).require_vision()
    pool, _ = attached_pool(vision)
    assert pool.capacity == 16 and pool.max_queue_requests is None
    assert pool.signal_counters(16, 0).queue_limit == 0


def test_the_factory_refuses_a_profile_that_is_not_attached(project_root: Path) -> None:
    vision = load_service_settings(
        "configs/services/vlm.example.yaml", project_root, "vlm"
    ).settings.require_vision()
    with pytest.raises(ValueError, match="attached vision profile"):
        attached_spec(vision)


def attached_resolved(project_root: Path, kind: str) -> Any:
    resolved = load_service_settings(EXAMPLES[kind], project_root, "vlm")
    payload = resolved.settings.model_dump(mode="python")
    service = payload["vision"]["service"]
    service.update(
        bind_host="127.0.0.1",
        port=18443,
        allow_remote_bind=False,
        inbound_api_key_file=None,
        tls=plaintext_loopback_tls().model_dump(mode="python"),
    )
    return dataclasses.replace(resolved, settings=RuntimeSettings.model_validate(payload))


@pytest.mark.parametrize("kind", ATTACHED)
def test_serve_builds_the_attached_pool_with_its_adapter_and_never_the_supervised_one(
    project_root: Path, kind: str
) -> None:
    resolved = attached_resolved(project_root, kind)
    built: list[Any] = []
    pool = AttachedBackendPool(
        AttachedBackend(
            attached_spec(resolved.settings.require_vision()),
            transport=ScriptedTransport(good_routes(kind)),
        ),
        capacity=8,
        max_queue_requests=16,
    )
    served: list[Any] = []

    def factory(vision: Any) -> Any:
        built.append(vision)
        return pool, AttachedAdapter(kind, ALIAS)  # type: ignore[arg-type]

    def record(app: Any, **kwargs: object) -> None:
        served.append((app, kwargs))

    def never(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("the supervised llama.cpp pool must not be built")

    serve_vlm_gateway(resolved, run_server=record, pool_factory=never, attached_factory=factory)
    assert len(built) == 1 and len(served) == 1
    assert served[0][1]["port"] == 18443
    assert pool.closed and poller_threads() == []


def test_serve_still_refuses_an_external_vision_profile(project_root: Path) -> None:
    resolved = attached_resolved(project_root, "vllm")
    vision = resolved.settings.require_vision().model_copy(
        update={"deployment_mode": "external", "service": None}
    )
    external = dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"vision": vision})
    )
    with pytest.raises(VlmGatewayError, match="managed vision profile with a gateway"):
        serve_vlm_gateway(external, run_server=lambda *_a, **_k: None)


def test_a_failed_listener_still_stops_the_attached_pool(project_root: Path) -> None:
    resolved = attached_resolved(project_root, "vllm")
    pool = AttachedBackendPool(
        AttachedBackend(
            attached_spec(resolved.settings.require_vision()),
            transport=ScriptedTransport(good_routes("vllm")),
        ),
        capacity=8,
        max_queue_requests=None,
    )

    def fail(_app: object, **_kwargs: object) -> None:
        raise OSError("runner failed")

    with pytest.raises(OSError, match="runner failed"):
        serve_vlm_gateway(
            resolved,
            run_server=fail,
            attached_factory=lambda _vision: (pool, AttachedAdapter("vllm", ALIAS)),
        )
    assert pool.closed


def test_an_upstream_service_error_maps_to_upstream_unavailable() -> None:
    gateway = Attached("vllm", upstream=lambda *_a: (_ for _ in ()).throw(QwenServiceError("x")))
    gateway.backend.poll_once()
    with TestClient(gateway.app) as client:
        gateway.wait_ready(client)
        answer = client.post(CHAT, json=chat(), headers=AUTH)
    assert answer.status_code == 503
    assert answer.json() == {"error": {"code": "upstream_unavailable"}}


# ---- the real HTTP transport (loopback server double) ----


def test_the_real_transport_reads_bounded_bodies_without_proxy_or_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import http.server

    from image_correction.vlm_backend import _ProbeTooLargeError, get_from_backend

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/elsewhere")
                self.end_headers()
                return
            payload = b"x" * 5000 if self.path == "/big" else b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args: object) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    try:
        assert get_from_backend(f"{base}/ok", timeout_seconds=5, max_bytes=100) == (
            200,
            b'{"ok": true}',
        )
        status, _ = get_from_backend(f"{base}/redirect", timeout_seconds=5, max_bytes=100)
        assert status == 302  # never followed
        with pytest.raises(_ProbeTooLargeError):
            get_from_backend(f"{base}/big", timeout_seconds=5, max_bytes=4096)
        assert get_from_backend(f"{base}/big", timeout_seconds=5, max_bytes=5000)[0] == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    assert not thread.is_alive()
    with pytest.raises(httpx.HTTPError):
        get_from_backend(f"{base}/ok", timeout_seconds=1, max_bytes=100)


def test_the_real_transport_cuts_a_slow_drip_body_at_the_total_deadline() -> None:
    """Every read returns within the per-operation timeout; only the total deadline can stop it."""

    import http.server

    from image_correction.vlm_backend import get_from_backend

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "60")
            self.end_headers()
            try:
                for _ in range(60):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.05)
            except (BrokenPipeError, ConnectionError):
                return

        def log_message(self, *_args: object) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        began = time.monotonic()
        with pytest.raises(httpx.ReadTimeout, match="total deadline"):
            get_from_backend(f"{base}/drip", timeout_seconds=0.4, max_bytes=1_000)
        assert time.monotonic() - began < 2.0  # the body alone would take 3 s
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    assert not thread.is_alive()
