"""CPU tests for the R2 WP12-A1 VLM gateway and managed Qwen replica GPU leases."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image
from test_qwen_service import FakeProcess, project_paths, service_config
from wp12_tls_material import loopback_server

import image_correction.qwen_service as service_module
import image_correction.vlm_gateway as gateway_module
from image_correction.concurrency import ServiceBusyError
from image_correction.config import (
    RuntimeSettings,
    VisionServiceSettings,
    VisionStageOverrides,
    resolve_runtime_settings,
)
from image_correction.gpu_lease import (
    GpuLeaseConflictError,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
)
from image_correction.observation_audit import AUDIT_ALWAYS_VISUAL_KINDS, observation_schema
from image_correction.observation_verify import verification_schema
from image_correction.qwen_service import (
    QwenLeaseStrandedError,
    QwenServerSupervisor,
    QwenServiceError,
    QwenSupervisorPool,
    managed_qwen_supervisor_pool,
)
from image_correction.requirement_ledger import (
    MAX_LEDGER_REQUIREMENTS,
    MAX_LEDGER_TEXT,
    CoverageVerdict,
    LedgerStatus,
    RequirementKind,
)
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_cold_start import LoadReading
from image_correction.service_drain import DrainController
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from image_correction.vlm_gateway import (
    GatewayRequestPolicy,
    VlmGatewayError,
    create_vlm_gateway_app,
    gateway_request_policy,
    post_to_replica,
    serve_vlm_gateway,
    validate_gateway_request,
)
from image_correction.vlm_runtime import MAX_SEED, MAX_TOP_K, runtime_adapter
from tests.config_factories import (
    make_execution_settings,
    managed_segmentation_settings,
    managed_vision_on_gpus,
    managed_vision_payload,
    plaintext_loopback_tls,
    verification_settings,
)
from tests.support.drain_checks import assert_draining_refusal, drain_finished
from tests.support.runtime_settings_dicts import required_service_keys

DUMMY_KEY = "test-owned-dummy-key-" + "k" * 24
ALIAS = "qwen35-2b"


def vlm_selection_payload() -> dict[str, Any]:
    return cast(
        dict[str, Any],
        yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "configs/dev.yaml").read_text(encoding="utf-8")
        )["vlm"],
    )


def host_lease(directory: Path, timeout: float = 5.0) -> GpuLeaseManager:
    return GpuLeaseManager(GpuLeasePolicy("host_lease", directory, timeout))


def supervisor(
    project_tmp: Path, manager: GpuLeaseManager, fake: FakeProcess
) -> QwenServerSupervisor:
    config = service_config(project_tmp)
    return QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
        gpu_lease=(manager, (2,)),
    )


def test_replica_holds_its_gpu_lease_from_spawn_until_reaped(project_tmp: Path) -> None:
    manager = host_lease(project_tmp / "leases")
    fake = FakeProcess()
    owned = supervisor(project_tmp, manager, fake)
    assert owned.gpu_lease_snapshot()["replica_holds_lease"] is False  # type: ignore[index]
    with owned.lease():
        assert manager.snapshot()["held_gpu_ids"] == [2]
        info = owned.gpu_lease_snapshot()
        assert info is not None and info["gpu_ids"] == [2] and info["replica_holds_lease"]
    assert not owned.running
    assert manager.snapshot()["held_gpu_ids"] == []


def test_replica_start_failure_releases_and_timeout_spawns_nothing(project_tmp: Path) -> None:
    leases = project_tmp / "leases"
    manager = host_lease(leases, timeout=0.2)
    config = service_config(project_tmp)
    spawned: list[FakeProcess] = []

    def factory(*_args: object, **_kwargs: object) -> FakeProcess:
        spawned.append(FakeProcess(running=False))
        return spawned[-1]

    failing = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=factory,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: False,
        gpu_lease=(manager, (2,)),
    )
    with pytest.raises(QwenServiceError, match="exited before readiness"):
        failing.start()
    assert manager.snapshot()["held_gpu_ids"] == []
    holder = host_lease(leases).acquire((2,))
    with pytest.raises(GpuLeaseTimeoutError):
        failing.start()
    assert len(spawned) == 1
    holder.release()


def test_failed_replica_stop_keeps_the_lease_until_it_is_reaped(project_tmp: Path) -> None:
    manager = host_lease(project_tmp / "leases")
    fake = FakeProcess(require_kill=True, survive_kill=True)
    owned = supervisor(project_tmp, manager, fake)
    owned.start()
    with pytest.raises(QwenServiceError):
        owned.stop()
    assert manager.snapshot()["held_gpu_ids"] == [2]
    with pytest.raises(QwenLeaseStrandedError, match="gpu_lease_stranded"):
        owned.start()
    # A late process exit does not prove cleanup or release of the held lease.
    fake.return_code = 0
    with pytest.raises(QwenLeaseStrandedError, match="gpu_lease_stranded"):
        owned.start()
    fake.survive_kill = False
    owned.stop()
    assert manager.snapshot()["held_gpu_ids"] == []


def test_managed_pool_binds_each_replica_to_its_device_group(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project_tmp / "managed-lease-pool"
    root.mkdir()
    settings = RuntimeSettings.model_validate(
        {
            **required_service_keys(),
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "profile": "managed-replica-leases",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": vlm_selection_payload(),
            "vision": managed_vision_on_gpus((0, 1)),
            "execution": make_execution_settings(gpu_ids=(0, 1), max_gpu_workers=2).model_dump(
                mode="python"
            ),
        }
    )
    resolved = resolve_runtime_settings(settings, root)
    for name in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")
    pool = managed_qwen_supervisor_pool(resolved)
    snapshots = [item.gpu_lease_snapshot() for item in pool.supervisors]
    assert [item["gpu_ids"] for item in snapshots if item is not None] == [[0], [1]]
    assert all(item is not None and item["mode"] == "host_lease" for item in snapshots)


class _FakeReplica:
    base_url = "http://127.0.0.1:18080/v1"
    # The lock-free readiness reads of ``QwenServerSupervisor`` (S1).
    stranded = False
    loaded = True

    def gpu_lease_snapshot(self) -> dict[str, Any]:
        return {"mode": "host_lease", "gpu_ids": [0], "replica_holds_lease": False}


class _FakePool:
    def __init__(self, error: BaseException | None = None) -> None:
        self.supervisors = (_FakeReplica(),)
        self.error = error
        self.leases = 0
        self.in_flight = 0
        self.closed = False
        self.stops = 0

    @property
    def busy_replicas(self) -> int:
        return min(self.in_flight, len(self.supervisors))

    def load_reading(self) -> LoadReading:
        # The lock-free start count the gateway signal front reads (S6); this pool never starts.
        return LoadReading(0, None, "server_spawn_to_ready")

    def lease(self, **_kwargs: object) -> Any:
        pool = self

        class _Context:
            def __enter__(self) -> _FakeReplica:
                if pool.error is not None:
                    raise pool.error
                pool.leases += 1
                pool.in_flight += 1
                return pool.supervisors[0]

            def __exit__(self, *_: object) -> None:
                pool.in_flight -= 1

        return _Context()

    def stop(self) -> None:
        self.closed = True
        self.stops += 1


def gateway_settings(**overrides: object) -> Any:
    values: dict[str, object] = {
        "max_concurrent_requests": 2,
        "max_request_bytes": 4_096,
        "max_response_bytes": 4_096,
        "request_timeout_seconds": 2.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def chat(model: str = ALIAS, **extra: object) -> dict[str, object]:
    return {
        "model": model,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 64,
        **extra,
    }


def reply(model: str = ALIAS) -> bytes:
    return json.dumps({"model": model, "choices": []}).encode()


def request_policy(**overrides: Any) -> GatewayRequestPolicy:
    """The llama.cpp gateway contract with small test budgets."""

    adapter = runtime_adapter("llama_cpp")
    values: dict[str, Any] = {
        "model_alias": ALIAS,
        "max_output_tokens": 256,
        "max_image_bytes": 128,
        "max_total_image_bytes": 192,
        "max_images_per_request": 8,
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


def keyed_gateway(pool: Any, upstream: Any, **overrides: object) -> Any:
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
    app = create_vlm_gateway_app(
        pool, gateway_settings(**overrides), policy=request_policy(), upstream_post=upstream
    )
    return wrap_inbound_app(app, security, bearer=True)


AUTH = {"Authorization": f"Bearer {DUMMY_KEY}"}


def test_gateway_depth_64_schema_remains_reachable_with_derived_body_bound() -> None:
    policy = request_policy(max_json_schema_depth=64, max_json_schema_bytes=100_000)
    schema: dict[str, object] = {}
    for _ in range(63):
        schema = {"child": schema}
    body = chat(
        response_format={"type": "json_schema", "json_schema": {"name": "r3", "schema": schema}}
    )
    assert validate_gateway_request(json.dumps(body).encode(), policy)
    body["response_format"]["json_schema"]["schema"] = {"child": schema}
    with pytest.raises(gateway_module._RejectedRequestError, match="json_schema_too_deep"):
        validate_gateway_request(json.dumps(body).encode(), policy)


def test_gateway_depth_refusal_and_upstream_mapping_are_not_500() -> None:
    deep = b"[" * 80 + b"0" + b"]" * 80

    def upstream(*_args: object, **_kwargs: object) -> tuple[int, bytes]:
        return 200, deep

    with TestClient(keyed_gateway(_FakePool(), upstream)) as client:
        request_refusal = client.post("/v1/chat/completions", content=deep, headers=AUTH)
        assert request_refusal.status_code == 400  # Existing OpenAI-compatible gateway code.
        assert request_refusal.json() == {"error": {"code": "invalid_request"}}
        upstream_refusal = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
        assert upstream_refusal.status_code == 502
        assert upstream_refusal.json() == {"error": {"code": "invalid_upstream_response"}}


def test_gateway_requires_the_bearer_key_except_for_health() -> None:
    calls: list[str] = []

    def upstream(url: str, body: bytes, **_kwargs: Any) -> tuple[int, bytes]:
        calls.append(url)
        return 200, reply()

    with TestClient(keyed_gateway(_FakePool(), upstream)) as client:
        assert client.get("/health").status_code == 200
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": DUMMY_KEY}):
            denied = client.post("/v1/chat/completions", json=chat(), headers=headers)
            assert denied.status_code == 401
            assert denied.json() == {"error": {"code": "unauthorized"}}
            assert DUMMY_KEY not in denied.text
            assert client.get("/v1/service-info", headers=headers).status_code == 401
        accepted = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
        assert accepted.status_code == 200 and accepted.json()["model"] == ALIAS
        models = client.get("/v1/models", headers=AUTH).json()
        assert models["data"][0]["id"] == ALIAS
        info = client.get("/v1/service-info", headers=AUTH).json()
        assert info["gpu_lease"][0]["gpu_ids"] == [0]
        assert info["capacity"]["max_concurrent_requests"] == 2
    assert calls == ["http://127.0.0.1:18080/v1/chat/completions"]


def test_gateway_validates_payload_bounds_and_upstream_responses() -> None:
    responses: list[tuple[int, bytes]] = [(200, b"[]"), (503, b'{"error":"busy"}')]

    def upstream(_url: str, _body: bytes, **_kwargs: Any) -> tuple[int, bytes]:
        return responses.pop(0)

    with TestClient(keyed_gateway(_FakePool(), upstream, max_request_bytes=1_024)) as client:
        post = client.post
        assert post("/v1/chat/completions", json=chat(stream=True), headers=AUTH).json() == {
            "error": {"code": "streaming_unsupported"}
        }
        mismatch = post("/v1/chat/completions", json=chat(model="other"), headers=AUTH)
        assert mismatch.status_code == 400
        assert post("/v1/chat/completions", content=b"[1]", headers=AUTH).status_code == 400
        assert post("/v1/chat/completions", content=b"{", headers=AUTH).status_code == 400
        large = post("/v1/chat/completions", json=chat(pad="x" * 2_000), headers=AUTH)
        assert large.status_code == 413
        assert post("/v1/chat/completions", json=chat(), headers=AUTH).status_code == 502
        passthrough = post("/v1/chat/completions", json=chat(), headers=AUTH)
        assert passthrough.status_code == 503


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (GpuLeaseTimeoutError("lease wait exceeded"), 429, "overloaded"),
        # QA P3-5: a dedicated-GPU conflict is the documented 503, not an unmapped 500.
        (GpuLeaseConflictError("dedicated GPU held"), 503, "gpu_lease_conflict"),
        (ServiceBusyError("busy"), 429, "overloaded"),
        (QwenServiceError("replica failed"), 503, "upstream_unavailable"),
        (QwenLeaseStrandedError("gpu_lease_stranded"), 503, "gpu_lease_stranded"),
    ],
)
def test_gateway_maps_replica_and_lease_failures(
    error: BaseException, status: int, code: str
) -> None:
    def upstream(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        raise AssertionError("no upstream call after a lease failure")

    with TestClient(keyed_gateway(_FakePool(error), upstream)) as client:
        response = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
    assert response.status_code == status and response.json()["error"]["code"] == code


def test_gateway_maps_oversized_upstream_and_deadline() -> None:
    def too_large(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        raise gateway_module._ResponseTooLargeError

    with TestClient(keyed_gateway(_FakePool(), too_large)) as client:
        response = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
    assert response.status_code == 502

    release = threading.Event()

    def slow(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        release.wait(timeout=5)
        return 200, reply()

    try:
        with TestClient(keyed_gateway(_FakePool(), slow, request_timeout_seconds=0.2)) as client:
            started = time.monotonic()
            response = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            assert response.status_code == 504
            assert time.monotonic() - started < 3.0
    finally:
        release.set()


@pytest.mark.asyncio
async def test_gateway_overlaps_admitted_requests_and_rejects_beyond_admission() -> None:
    """Non-sequential execution: two admitted requests are in flight at once."""

    lock = threading.Lock()
    in_flight: list[int] = []
    release = threading.Event()

    def overlapping(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        with lock:
            in_flight.append(1)
        release.wait(timeout=5)
        return 200, reply()

    app = keyed_gateway(_FakePool(), overlapping, request_timeout_seconds=10.0)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            first = asyncio.create_task(
                client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            )
            second = asyncio.create_task(
                client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            )
            for _ in range(250):
                with lock:
                    if len(in_flight) == 2:
                        break
                await asyncio.sleep(0.02)
            # Both admitted requests are upstream at the same time before either returns.
            assert len(in_flight) == 2 and not release.is_set()
            third = await client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            assert third.status_code == 429 and third.json()["error"]["code"] == "overloaded"
            release.set()
            results = await asyncio.gather(first, second)
    finally:
        release.set()
    assert [item.status_code for item in results] == [200, 200]


RETRY_AFTER_SECONDS = 7


def signalled_gateway(
    pool: Any,
    upstream: Any,
    *,
    ready_public: bool = False,
    drain: DrainController | None = None,
    **overrides: object,
) -> Any:
    """The gateway composed as ``serve_vlm_gateway`` does: signals plus the key middleware."""

    context = SignalContext(
        SignalPolicy(RETRY_AFTER_SECONDS, False, ready_public), Replication(True, ()), drain
    )
    app = create_vlm_gateway_app(
        pool,
        gateway_settings(**overrides),
        policy=request_policy(),
        upstream_post=upstream,
        signals=context,
    )
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
    return wrap_inbound_app(app, security, bearer=True, public_paths=context.policy.public_paths)


@pytest.mark.asyncio
async def test_signals_stay_outside_the_admission_cap_and_refusals_carry_retry_after() -> None:
    lock = threading.Lock()
    entered: list[int] = []
    release = threading.Event()

    def held(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        with lock:
            entered.append(1)
        release.wait(timeout=5)
        return 200, reply()

    pool = _FakePool()
    app = signalled_gateway(pool, held, request_timeout_seconds=10.0)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
            idle = (await client.get("/ready", headers=AUTH)).json()
            assert idle["ready"] is True and idle["saturated"] is False
            assert idle["requests_limit"] == 2 and idle["unit"] == "requests"
            posts = [
                asyncio.create_task(client.post("/v1/chat/completions", json=chat(), headers=AUTH))
                for _ in range(2)
            ]
            for _ in range(250):
                with lock:
                    if len(entered) == 2:
                        break
                await asyncio.sleep(0.02)
            assert len(entered) == 2
            refused = await client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            assert refused.status_code == 429
            assert refused.json() == {"error": {"code": "overloaded"}}
            assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            # Signals are answered while the cap is full: ready, saturated, not counted.
            for _ in range(5):
                full = await client.get("/ready", headers=AUTH)
                assert full.status_code == 200
                body = full.json()
                assert body["ready"] is True and body["saturated"] is True
                assert body["requests_active"] == 2 and body["requests_free"] == 0
                assert body["slots_total"] == 1 and body["slots_busy"] == 1
                assert body["queue_limit"] == 0 and body["loaded"] is True
                assert (await client.get("/health")).status_code == 200
            info = (await client.get("/v1/service-info", headers=AUTH)).json()
            assert info["signals"]["protocol"] == "service-signals/1"
            assert info["signals"]["replicable"] is True
            assert info["signals"]["capacity"]["requests_active"] == 2
            assert info["capacity"]["max_concurrent_requests"] == 2
            release.set()
            results = await asyncio.gather(*posts)
            after = (await client.get("/ready", headers=AUTH)).json()
    finally:
        release.set()
    assert [item.status_code for item in results] == [200, 200]
    assert after["saturated"] is False and after["requests_active"] == 0


class _CancelSeeingPool(_FakePool):
    """Labelled double that keeps the cancel event the gateway hands its lease."""

    def __init__(self) -> None:
        super().__init__()
        self.cancel_events: list[threading.Event] = []

    def lease(self, **kwargs: object) -> Any:
        self.cancel_events.append(kwargs["cancel_event"])  # type: ignore[arg-type]
        return super().lease(**kwargs)

    def stop(self) -> None:
        # As the real supervisors: a stopped replica no longer reports a loaded model.
        super().stop()
        for replica in self.supervisors:
            replica.loaded = False  # type: ignore[misc]


@pytest.mark.asyncio
async def test_a_drain_deadline_cancels_the_chat_its_thread_and_stops_after_the_lease() -> None:
    """S2: the cancelled chat sets its cancel event, so the replica call stops; the close waits
    for the returned lease before stopping the pool, then the release is proven."""
    pool = _CancelSeeingPool()
    entered = threading.Event()
    returned: list[bool] = []

    def held(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        entered.set()
        returned.append(pool.cancel_events[-1].wait(timeout=10))
        return 200, reply()

    drain = DrainController(deadline_seconds=0)
    app = signalled_gateway(pool, held, drain=drain, request_timeout_seconds=30.0)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        chat_task = asyncio.create_task(
            client.post("/v1/chat/completions", json=chat(), headers=AUTH)
        )
        assert await asyncio.to_thread(entered.wait, 10)
        assert (await client.post("/v1/drain", headers=AUTH)).status_code == 202
        cut = await asyncio.wait_for(chat_task, 20)
        await drain_finished(drain)
    assert cut.status_code == 503 and cut.json()["error"]["code"] == "drain_cancelled"
    assert cut.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
    # The worker thread saw the cancel event (not its 10 s timeout) and returned the lease.
    assert returned == [True] and pool.in_flight == 0
    assert pool.stops == 1 and drain.state == "closed"


def test_a_drained_gateway_refuses_new_chats_with_retry_after() -> None:
    drain = DrainController(deadline_seconds=30)
    app = signalled_gateway(_FakePool(), lambda *_a, **_k: (200, reply()), drain=drain)
    drain.request("sigterm")
    with TestClient(app) as client:
        refused = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
        # An unkeyed caller still gets the key refusal, never the drain state.
        assert client.post("/v1/chat/completions", json=chat()).status_code == 401
    assert_draining_refusal(refused, RETRY_AFTER_SECONDS)


def test_gateway_admission_is_returned_by_every_ending_of_a_chat_request() -> None:
    """S1 fix round 1 (class 13): a refusal, a success, an upstream fault and a deadline."""

    modes = ["ok", "fault", "slow"]
    release = threading.Event()

    def upstream(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        mode = modes.pop(0)
        if mode == "fault":
            raise QwenServiceError("replica failed")
        if mode == "slow":
            release.wait(timeout=5)
        return 200, reply()

    app = signalled_gateway(_FakePool(), upstream, request_timeout_seconds=0.3)
    try:
        with TestClient(app) as client:

            def active() -> int:
                return int(client.get("/ready", headers=AUTH).json()["requests_active"])

            def post(**kwargs: Any) -> int:
                return client.post("/v1/chat/completions", headers=AUTH, **kwargs).status_code

            assert post(content=b"{") == 400 and active() == 0
            assert post(json=chat()) == 200 and active() == 0
            assert post(json=chat()) == 503 and active() == 0
            # The upstream thread cannot be interrupted: it keeps the slot until it ends.
            assert post(json=chat()) == 504 and active() == 1
            release.set()
            for _ in range(100):
                if active() == 0:
                    break
                time.sleep(0.02)
            assert active() == 0
    finally:
        release.set()


@pytest.mark.asyncio
async def test_a_cancelled_caller_does_not_free_the_slot_of_a_running_upstream_call() -> None:
    """S1 fix round 2 (class 13): the cap counts running work, not waiting handlers."""

    entered = threading.Event()
    release = threading.Event()

    def held(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        entered.set()
        release.wait(timeout=5)
        return 200, reply()

    app = signalled_gateway(_FakePool(), held, request_timeout_seconds=10.0)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client:
            post = asyncio.create_task(
                client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            )
            for _ in range(250):
                if entered.is_set():
                    break
                await asyncio.sleep(0.02)
            assert entered.is_set()
            post.cancel()
            await asyncio.gather(post, return_exceptions=True)
            held_ready = (await client.get("/ready", headers=AUTH)).json()
            assert held_ready["requests_active"] == 1
            release.set()
            for _ in range(250):
                ready = (await client.get("/ready", headers=AUTH)).json()
                if ready["requests_active"] == 0:
                    break
                await asyncio.sleep(0.02)
            assert ready["requests_active"] == 0
    finally:
        release.set()


def test_gateway_admission_is_not_taken_before_the_deadline_is_computed() -> None:
    """A clock that fails must not leave the count raised: the slot is taken last."""

    def broken_clock() -> float:
        raise RuntimeError("clock failed")

    context = SignalContext(SignalPolicy(RETRY_AFTER_SECONDS, False, False), Replication(True, ()))
    app = create_vlm_gateway_app(
        _FakePool(),
        gateway_settings(),
        policy=request_policy(),
        upstream_post=lambda *_a, **_k: (200, reply()),
        clock=broken_clock,
        signals=context,
    )
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
    keyed = wrap_inbound_app(app, security, bearer=True, public_paths=context.policy.public_paths)
    with TestClient(keyed, raise_server_exceptions=False) as client:
        failed = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
        assert failed.status_code == 500
        assert client.get("/ready", headers=AUTH).json()["requests_active"] == 0


def test_gateway_ready_is_keyed_and_health_stays_public() -> None:
    with TestClient(signalled_gateway(_FakePool(), lambda *_a, **_k: (200, reply()))) as client:
        assert client.get("/health").status_code == 200
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            denied = client.get("/ready", headers=headers)
            assert denied.status_code == 401
            assert denied.json() == {"error": {"code": "unauthorized"}}
        assert client.get("/ready", headers=AUTH).json()["ready"] is True


def test_gateway_public_ready_answers_only_the_boolean() -> None:
    pool = _FakePool()
    with TestClient(
        signalled_gateway(pool, lambda *_a, **_k: (200, reply()), ready_public=True)
    ) as client:
        ready = client.get("/ready")
        assert ready.status_code == 200 and ready.json() == {"ready": True}
        # The capacity stays behind the key.
        assert client.get("/v1/service-info").status_code == 401
        pool.closed = True
        closed = client.get("/ready")
        assert closed.status_code == 503 and closed.json() == {"ready": False}


def test_gateway_closed_pool_is_not_ready_and_not_healthy() -> None:
    pool = _FakePool()
    with TestClient(signalled_gateway(pool, lambda *_a, **_k: (200, reply()))) as client:
        pool.closed = True
        ready = client.get("/ready", headers=AUTH)
        assert ready.status_code == 503
        assert ready.json()["ready"] is False and ready.json()["reason"] == "service_closed"
        health = client.get("/health")
        assert health.status_code == 503
        assert health.json()["status"] == "unhealthy" and health.json()["reason"] == "closed"
        pool.closed = False


def test_gateway_stranded_replica_is_failed_not_ready_and_unhealthy() -> None:
    pool = _FakePool()
    with TestClient(signalled_gateway(pool, lambda *_a, **_k: (200, reply()))) as client:
        pool.supervisors[0].stranded = True
        try:
            ready = client.get("/ready", headers=AUTH)
            assert ready.status_code == 503 and ready.json()["reason"] == "service_failed"
            health = client.get("/health")
            assert health.status_code == 503 and health.json()["reason"] == "gpu_lease_stranded"
            # A stranded lease is not transient: the lease refusal carries no retry advice.
            pool.error = QwenLeaseStrandedError("gpu_lease_stranded")
            refused = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            assert refused.status_code == 503 and "retry-after" not in refused.headers
        finally:
            pool.supervisors[0].stranded = False


def test_gateway_without_a_loaded_replica_stays_ready_and_healthy() -> None:
    pool = _FakePool()
    pool.supervisors[0].loaded = False
    try:
        with TestClient(signalled_gateway(pool, lambda *_a, **_k: (200, reply()))) as client:
            body = client.get("/ready", headers=AUTH).json()
            assert body["ready"] is True and body["loaded"] is False
            assert client.get("/health").status_code == 200
    finally:
        pool.supervisors[0].loaded = True


def test_gateway_transient_lease_refusals_advise_retry_after() -> None:
    for error in (
        GpuLeaseConflictError("dedicated GPU held"),
        QwenServiceError("replica failed"),
        GpuLeaseTimeoutError("lease wait exceeded"),
    ):
        pool = _FakePool(error)
        with TestClient(signalled_gateway(pool, lambda *_a, **_k: (200, b""))) as client:
            response = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
            assert response.status_code in {429, 503}
            assert response.headers["retry-after"] == str(RETRY_AFTER_SECONDS)


@pytest.mark.parametrize("beyond_the_c_int", [False, True], ids=["configured", "beyond-c-int"])
def test_serve_gateway_passes_every_listener_value_and_stops_the_pool(
    project_root: Path, monkeypatch: pytest.MonkeyPatch, beyond_the_c_int: bool
) -> None:
    import contextlib

    import image_correction.managed_service_server as server_module
    from image_correction.wait_limits import INT32_MAX

    # Labelled double of the managed cache/temp scope: records which service it scopes
    # and whether the listener runs inside it, without creating directories.
    scopes: list[str] = []
    active: list[bool] = [False]

    @contextlib.contextmanager
    def scope(_resolved: object, service_id: str) -> Any:
        scopes.append(service_id)
        active[0] = True
        try:
            yield
        finally:
            active[0] = False

    monkeypatch.setattr(server_module, "managed_runtime_environment", scope)
    payload = managed_vision_payload()
    slots = int(str(payload["server_parallel_slots"]))
    example = yaml.safe_load(
        (project_root / "configs" / "services" / "vlm.example.yaml").read_text(encoding="utf-8")
    )
    # Non-default listener values over the example gateway, on plaintext loopback.
    payload["service"] = example["vision"]["service"] | {
        "service_id": "vlm-gateway.b",
        "bind_host": "127.0.0.1",
        "port": 18443,
        "allow_remote_bind": False,
        "inbound_api_key_file": None,
        "tls": plaintext_loopback_tls().model_dump(mode="python"),
        "server_backlog": 64,
        "keep_alive_timeout_seconds": 3,
        "graceful_shutdown_seconds": 37,
        "access_log_enabled": False,
        "max_concurrent_requests": payload["server_parallel_slots"],
        "max_open_connections": 10**18 if beyond_the_c_int else slots + 7,
    }
    settings = RuntimeSettings.model_validate(
        {
            **required_service_keys(),
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "execution": make_execution_settings(),
            "profile": "vlm-gateway-serve",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": vlm_selection_payload(),
            "vision": payload,
        }
    )
    resolved = resolve_runtime_settings(settings, project_root)
    pool = _FakePool()
    calls: list[dict[str, object]] = []

    def record(_app: object, **kwargs: object) -> None:
        assert active[0], "the listener must run inside the service cache/temp scope"
        calls.append(kwargs)

    serve_vlm_gateway(
        resolved,
        run_server=record,
        pool_factory=lambda _resolved: pool,  # type: ignore[arg-type,return-value]
    )
    assert scopes == ["vlm-gateway.b"] and not active[0]
    assert calls == [
        {
            "host": "127.0.0.1",
            "port": 18443,
            "workers": 1,
            "backlog": 64,
            # The configured connection guard, not the admission bound (QA P3-10).
            # A profile value past the listener's C int is capped at the bind (I32).
            "limit_concurrency": INT32_MAX if beyond_the_c_int else slots + 7,
            "timeout_keep_alive": 3,
            "timeout_graceful_shutdown": 37,
            "access_log": False,
            "server_header": False,
            "reload": False,
            "factory": False,
            "ws": "none",
            "ssl_certfile": None,
            "ssl_keyfile": None,
            "proxy_headers": False,
        }
    ]
    assert pool.stops == 1

    def fail(_app: object, **_kwargs: object) -> None:
        raise OSError("runner failed")

    failing_pool = _FakePool()
    with pytest.raises(OSError, match="runner failed"):
        serve_vlm_gateway(
            resolved,
            run_server=fail,
            pool_factory=lambda _resolved: failing_pool,  # type: ignore[arg-type,return-value]
        )
    assert failing_pool.stops == 1

    def unavailable(_resolved: object, _service_id: str) -> Any:
        raise server_module.ManagedServiceServerError("managed cache or temporary path is invalid")

    monkeypatch.setattr(server_module, "managed_runtime_environment", unavailable)
    with pytest.raises(VlmGatewayError, match="managed cache"):
        serve_vlm_gateway(resolved, run_server=_never_called, pool_factory=_never_called)


def _never_called(*_args: object, **_kwargs: object) -> Any:
    raise AssertionError("must not be reached")


def test_serve_gateway_requires_a_managed_gateway_profile(project_root: Path) -> None:
    settings = RuntimeSettings.model_validate(
        {
            **required_service_keys(),
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "execution": make_execution_settings(),
            "profile": "vlm-without-gateway",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": vlm_selection_payload(),
            "vision": managed_vision_payload(),
        }
    )
    resolved = resolve_runtime_settings(settings, project_root)
    with pytest.raises(VlmGatewayError, match="managed vision profile with a gateway"):
        serve_vlm_gateway(resolved, run_server=lambda *_a, **_k: None)


def test_replica_post_reads_a_bounded_response_without_environment_proxies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 64)

    original = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        seen.append(kwargs)
        return original(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(gateway_module.httpx, "AsyncClient", client)
    status, body = post_to_replica(
        "http://127.0.0.1:1/v1/chat/completions", b"{}", timeout_seconds=1.0, max_response_bytes=64
    )
    assert status == 200 and len(body) == 64
    assert seen[0]["trust_env"] is False
    assert seen[0]["follow_redirects"] is False
    with pytest.raises(gateway_module._ResponseTooLargeError):
        post_to_replica(
            "http://127.0.0.1:1/v1/chat/completions",
            b"{}",
            timeout_seconds=1.0,
            max_response_bytes=63,
        )


def test_supervisor_pool_type_is_the_gateway_dependency() -> None:
    # S5: the gateway depends on the pool union (supervised llama.cpp or an attached backend).
    assert gateway_module.create_vlm_gateway_app.__annotations__["pool"] == "GatewayPool"
    assert QwenSupervisorPool.__name__ in str(gateway_module.GatewayPool)


def encoded_image(image_format: str, size: tuple[int, int] = (1, 1)) -> str:
    """A real, tiny test-owned image as base64 (PNG and WebP 1x1 are under 128 bytes)."""

    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(buffer, format=image_format)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


PNG_1X1 = encoded_image("PNG")
WEBP_1X1 = encoded_image("WEBP")
NOT_AN_IMAGE = base64.b64encode(b"RIFF\x00\x00\x00\x00WAVEfmt ").decode("ascii")


def image_part(url: str) -> dict[str, object]:
    return {"type": "image_url", "image_url": {"url": url}}


def vision_chat(*urls: str, **extra: object) -> dict[str, object]:
    content: list[dict[str, object]] = [{"type": "text", "text": "describe"}]
    content.extend(image_part(url) for url in urls)
    return chat(
        messages=[
            {"role": "system", "content": "rules"},
            {"role": "user", "content": content},
        ],
        **extra,
    )


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        # QA P2-1: a replica must never fetch a URL on the gateway's behalf.
        (vision_chat("http://169.254.169.254/latest/meta-data"), "unsupported_image_url"),
        (vision_chat("https://example.test/a.png"), "unsupported_image_url"),
        (vision_chat("file:///etc/passwd"), "unsupported_image_url"),
        (vision_chat(f"data:image/gif;base64,{PNG_1X1}"), "unsupported_image_url"),
        (vision_chat(f"data:image/svg+xml;base64,{PNG_1X1}"), "unsupported_image_url"),
        (vision_chat(f"data:text/plain;base64,{PNG_1X1}"), "unsupported_image_url"),
        (vision_chat("data:image/png;base64,@@@@"), "unsupported_image_url"),
        (vision_chat("data:image/png;base64,QUJD"[:-1]), "invalid_image"),
        (vision_chat("data:image/png;base64,"), "invalid_image"),
        (vision_chat("data:image/png;base64," + "A" * 176), "image_budget_exceeded"),
        (vision_chat(*[f"data:image/png;base64,{PNG_1X1}"] * 3), "image_budget_exceeded"),
        # QA round 2 item 2: the magic bytes must match the declared subtype.
        (vision_chat(f"data:image/jpeg;base64,{PNG_1X1}"), "image_type_mismatch"),
        (vision_chat(f"data:image/webp;base64,{PNG_1X1}"), "image_type_mismatch"),
        (vision_chat(f"data:image/png;base64,{WEBP_1X1}"), "image_type_mismatch"),
        (vision_chat(f"data:image/png;base64,{NOT_AN_IMAGE}"), "invalid_image"),
        # Over the 64-pixel test bound.
        (vision_chat(f"data:image/png;base64,{encoded_image('PNG', (9, 8))}"), "invalid_image"),
        (chat(tools=[{"type": "function"}]), "unsupported_field"),
        (chat(max_completion_tokens=8), "unsupported_field"),
        (chat(logprobs=True), "unsupported_field"),
        (chat(n=2), "unsupported_choice_count"),
        (chat(n=0), "unsupported_choice_count"),
        (chat(n=True), "unsupported_choice_count"),
        (chat(max_tokens=257), "max_tokens_exceeded"),
        (chat(max_tokens=0), "max_tokens_exceeded"),
        (chat(max_tokens=64.0), "max_tokens_exceeded"),
        (chat(reasoning_budget_tokens=257), "max_tokens_exceeded"),
        ({"model": ALIAS, "messages": [{"role": "user", "content": "hi"}]}, "max_tokens_exceeded"),
        (
            chat(messages=[{"role": "user", "content": [{"type": "input_audio"}]}]),
            "unsupported_content",
        ),
        (
            chat(
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": "x", "detail": "high"}}
                        ],
                    }
                ]
            ),
            "unsupported_content",
        ),
        (chat(messages=[{"role": "tool", "content": "x"}]), "invalid_request"),
        (chat(messages=[{"role": "user", "content": "x", "name": "n"}]), "invalid_request"),
        (chat(messages=[]), "invalid_request"),
        (chat(temperature="hot"), "invalid_request"),
        (chat(seed=-1), "invalid_request"),
        # QA round 2 item 4: the WP10 sampler, seed and stop bounds.
        (chat(seed=MAX_SEED + 1), "invalid_request"),
        (chat(seed=2**32), "invalid_request"),
        (chat(seed=10**40), "invalid_request"),
        (chat(top_k=MAX_TOP_K + 1), "invalid_request"),
        (chat(temperature=2.5), "invalid_request"),
        (chat(temperature=1e308), "invalid_request"),
        (chat(temperature=True), "invalid_request"),
        # QA round 3 P3-A: an integer beyond the float range is a 400, not a 500.
        (chat(temperature=10**400), "invalid_request"),
        (chat(top_p=10**400), "invalid_request"),
        (chat(min_p=-(10**400)), "invalid_request"),
        (chat(presence_penalty=10**400), "invalid_request"),
        (chat(repeat_penalty=10**400), "invalid_request"),
        (chat(top_p=0.0), "invalid_request"),
        (chat(top_p=1.01), "invalid_request"),
        (chat(min_p=-0.1), "invalid_request"),
        (chat(presence_penalty=2.01), "invalid_request"),
        (chat(frequency_penalty=-2.01), "invalid_request"),
        (chat(repeat_penalty=0.0), "invalid_request"),
        (chat(repeat_penalty=0.0), "invalid_request"),
        (chat(stop=["x" * 65]), "invalid_request"),
        (chat(stop=["a", "b", "c", "d", "e"]), "invalid_request"),
        (chat(stop=["a", "a"]), "invalid_request"),
        (chat(stop=[""]), "invalid_request"),
        (chat(stop="END"), "invalid_request"),
        (chat(chat_template_kwargs={"enable_thinking": True, "extra": 1}), "invalid_request"),
        (chat(response_format={"type": "text"}), "invalid_request"),
        (chat(stream=True), "streaming_unsupported"),
        (chat(model="other"), "model_not_supported"),
    ],
)
def test_gateway_accepts_only_the_wp10_request_contract(
    payload: dict[str, object], code: str
) -> None:
    def upstream(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        raise AssertionError("a rejected request must never reach a replica")

    with TestClient(keyed_gateway(_FakePool(), upstream, max_request_bytes=65_536)) as client:
        response = client.post("/v1/chat/completions", json=payload, headers=AUTH)
    assert response.status_code == 400
    assert response.json() == {"error": {"code": code}}


@pytest.mark.parametrize(
    "raw",
    [
        b'{"model":"qwen35-2b","model":"other","messages":[],"max_tokens":1}',
        b'{"model":"qwen35-2b","messages":[{"role":"user","content":"x"}],'
        b'"max_tokens":1,"temperature":NaN}',
    ],
)
def test_gateway_rejects_duplicate_keys_and_non_finite_constants(raw: bytes) -> None:
    with pytest.raises(gateway_module._RejectedRequestError, match="invalid_request"):
        validate_gateway_request(raw, request_policy())


def test_gateway_forwards_a_canonical_single_choice_body() -> None:
    forwarded: list[bytes] = []

    def upstream(_url: str, body: bytes, **_kwargs: Any) -> tuple[int, bytes]:
        forwarded.append(body)
        return 200, reply()

    payload = vision_chat(
        f"data:image/png;base64,{PNG_1X1}",
        f"data:image/webp;base64,{WEBP_1X1}",
        n=1,
        stream=False,
        max_tokens=256,
        temperature=0.0,
        top_p=0.95,
        top_k=40,
        min_p=0.05,
        presence_penalty=0.0,
        frequency_penalty=0.0,
        repeat_penalty=1.0,
        seed=7,
        stop=["END"],
        reasoning_budget_tokens=0,
        chat_template_kwargs={"enable_thinking": False},
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "validated_response", "strict": True, "schema": {}},
        },
    )
    with TestClient(keyed_gateway(_FakePool(), upstream, max_request_bytes=65_536)) as client:
        accepted = client.post("/v1/chat/completions", json=payload, headers=AUTH)
        # Omitted ``n`` and ``stream`` are forwarded explicitly as 1 and false.
        minimal = client.post("/v1/chat/completions", json=chat(), headers=AUTH)
    assert accepted.status_code == 200 and minimal.status_code == 200
    first = json.loads(forwarded[0])
    assert first == payload
    assert json.loads(forwarded[1]) == chat() | {"n": 1, "stream": False}


def test_gateway_accepts_the_inclusive_wp10_sampler_bounds_and_every_image_type() -> None:
    body = vision_chat(
        f"data:image/png;base64,{PNG_1X1}",
        f"data:image/jpeg;base64,{encoded_image('JPEG')}",
        f"data:image/webp;base64,{WEBP_1X1}",
        temperature=2,
        top_p=1.0,
        top_k=MAX_TOP_K,
        min_p=0.0,
        presence_penalty=-2.0,
        frequency_penalty=2.0,
        repeat_penalty=2.0,
        seed=MAX_SEED,
        stop=["a", "b", "c", "d" * 64],
    )
    policy = request_policy(max_image_bytes=1_024, max_total_image_bytes=2_048)
    assert json.loads(validate_gateway_request(json.dumps(body).encode(), policy))["seed"] == (
        MAX_SEED
    )


def test_gateway_sampler_ranges_match_the_wp10_configuration_bounds() -> None:
    """The mirrored gateway ranges stay pinned to ``VisionStageOverrides`` (QA round 2)."""

    fields = VisionStageOverrides.model_fields

    def bounds(name: str) -> tuple[float, float, bool]:
        metadata = {type(item).__name__: item for item in fields[f"sampling_{name}"].metadata}
        inclusive = "Ge" in metadata
        minimum = metadata["Ge"].ge if inclusive else metadata["Gt"].gt
        maximum = float(metadata["Le"].le) if "Le" in metadata else math.inf
        return (float(minimum), maximum, inclusive)

    for name, expected in gateway_module._FLOAT_SAMPLER_RANGES.items():
        assert bounds(name) == expected, name
    # The repetition penalty has no documented ceiling: neither side carries one.
    assert (
        bounds("repetition_penalty")
        == gateway_module._REPETITION_PENALTY_RANGE
        == (
            0.0,
            math.inf,
            False,
        )
    )
    for name, (minimum, maximum) in gateway_module._INTEGER_SAMPLER_RANGES.items():
        assert bounds(name) == (float(minimum), float(maximum), True), name


def test_gateway_caps_the_image_count_before_decoding() -> None:
    url = f"data:image/png;base64,{PNG_1X1}"
    policy = request_policy(max_images_per_request=2, max_total_image_bytes=1_024)
    assert validate_gateway_request(json.dumps(vision_chat(url, url)).encode(), policy)
    # Images are counted across messages; the third is refused before it is decoded.
    three = chat(
        messages=[
            {"role": "user", "content": [image_part(url), image_part(url)]},
            {"role": "user", "content": [image_part("data:image/png;base64,@@@@")]},
        ]
    )
    with pytest.raises(gateway_module._RejectedRequestError, match="image_count_exceeded"):
        validate_gateway_request(json.dumps(three).encode(), policy)


def nested_schema(depth: int) -> dict[str, object]:
    """A JSON schema whose containers nest ``depth`` levels (the root is level 1)."""

    schema: dict[str, object] = {"type": "string"}
    for _ in range(depth - 1):
        schema = {"type": "object", "properties": schema}
    return schema


def schema_chat(schema: dict[str, object], **extra: object) -> bytes:
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "validated_response", "strict": True, "schema": schema, **extra},
    }
    return json.dumps(chat(response_format=response_format)).encode()


def test_gateway_caps_json_schema_depth_and_bytes() -> None:
    policy = request_policy()
    assert validate_gateway_request(schema_chat(nested_schema(8)), policy)
    with pytest.raises(gateway_module._RejectedRequestError, match="json_schema_too_deep"):
        validate_gateway_request(schema_chat(nested_schema(9)), policy)
    # Lists count as containers too.
    listed: dict[str, object] = {"enum": [[[[[[[["x"]]]]]]]]}
    with pytest.raises(gateway_module._RejectedRequestError, match="json_schema_too_deep"):
        validate_gateway_request(schema_chat(listed), policy)
    # The byte cap covers the whole ``json_schema`` object, UTF-8 encoded: 1,100
    # characters stay under 2,048 but their 2,200 bytes do not.
    wide = {"type": "string", "enum": ["é" * 1_100]}
    assert validate_gateway_request(schema_chat(wide), request_policy(max_json_schema_bytes=4_096))
    with pytest.raises(gateway_module._RejectedRequestError, match="json_schema_too_large"):
        validate_gateway_request(schema_chat(wide), policy)
    small = {"type": "string"}
    with pytest.raises(gateway_module._RejectedRequestError, match="json_schema_too_large"):
        validate_gateway_request(schema_chat(small, description="d" * 2_048), policy)


def test_gateway_example_caps_admit_the_real_client_worst_case(project_root: Path) -> None:
    """The example caps admit 66 verifier images and the largest contract schema."""

    example = yaml.safe_load(
        (project_root / "configs" / "services" / "vlm.example.yaml").read_text(encoding="utf-8")
    )
    service = VisionServiceSettings.model_validate(example["vision"]["service"])
    # The verifier's image count is a required profile value (66 in dev.yaml, no source default
    # since cd343b60) with no source ceiling.
    dev = yaml.safe_load((project_root / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    assert service.max_images_per_request >= dev["verification"]["max_images"]
    requirements = [
        SimpleNamespace(
            id=f"req-{index}",
            kind=RequirementKind.NEGATIVE,
            text="\U0001f600" * MAX_LEDGER_TEXT,
            negative_target=None,
        )
        for index in range(MAX_LEDGER_REQUIREMENTS)
    ]
    ledger = SimpleNamespace(
        status=LedgerStatus.COMPLETE,
        coverage_verdict=CoverageVerdict.TRUSTED,
        upgraded_from_version=None,
        edit_job=None,
        requirements=requirements,
        negative_carrier_ids=lambda *, include_edit_targets=True: frozenset(),
    )
    largest = verification_schema(
        tuple((item.text, True, item.kind) for item in requirements), (requirements[0].text,) * 64
    )
    policy = request_policy(
        max_json_schema_bytes=service.max_json_schema_bytes,
        max_json_schema_depth=service.max_json_schema_depth,
    )
    # The widest N/A offer: every kind the loader admits (the always-visual kinds never get it).
    widest = tuple(
        kind.value for kind in RequirementKind if kind.value not in AUDIT_ALWAYS_VISUAL_KINDS
    )
    observed = observation_schema(ledger, not_applicable_kinds=widest)  # type: ignore[arg-type]
    for schema in (observed, largest):
        body = schema_chat(schema)
        assert len(body) <= service.max_request_bytes
        assert validate_gateway_request(body, policy)


def test_gateway_policy_comes_from_the_vision_profile(project_root: Path) -> None:
    example = yaml.safe_load(
        (project_root / "configs" / "services" / "vlm.example.yaml").read_text(encoding="utf-8")
    )
    payload = managed_vision_payload()
    payload["stage_overrides"] = {
        "planner": {"max_output_tokens": 512},
        "audit": None,
        "verification": None,
    }
    # Non-default request-shape caps over the example gateway (QA round 2 item 3).
    payload["service"] = example["vision"]["service"] | {
        "bind_host": "127.0.0.1",
        "allow_remote_bind": False,
        "inbound_api_key_file": None,
        "tls": plaintext_loopback_tls().model_dump(mode="python"),
        "max_images_per_request": 3,
        "max_image_pixels": 4_096,
        "max_json_schema_bytes": 65_536,
        "max_json_schema_depth": 5,
    }
    settings = RuntimeSettings.model_validate(
        {
            **required_service_keys(),
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "execution": make_execution_settings(),
            "profile": "vlm-gateway-policy",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": vlm_selection_payload(),
            "vision": payload,
        }
    )
    vision = settings.require_vision()
    policy = gateway_request_policy(vision)
    assert policy.model_alias == vision.model_alias
    assert policy.max_output_tokens == max(512, vision.max_output_tokens)
    assert policy.max_image_bytes == vision.max_image_bytes
    assert policy.max_total_image_bytes == vision.max_total_image_bytes
    assert (
        policy.max_images_per_request,
        policy.max_image_pixels,
        policy.max_json_schema_bytes,
        policy.max_json_schema_depth,
    ) == (3, 4_096, 65_536, 5)
    assert policy.max_tokens_field == "max_tokens"
    assert "max_completion_tokens" not in policy.allowed_fields
    with pytest.raises(VlmGatewayError, match="with a gateway"):
        gateway_request_policy(vision.model_copy(update={"service": None}))
    with pytest.raises(ValueError, match="positive integers"):
        request_policy(max_output_tokens=0)
    with pytest.raises(ValueError, match="positive integers"):
        request_policy(max_json_schema_depth=0)
    with pytest.raises(ValueError, match="smaller than one image budget"):
        request_policy(max_image_bytes=128, max_total_image_bytes=64)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"max_images_per_request": 0}, "max_images_per_request"),
        ({"max_image_pixels": 0}, "max_image_pixels"),
        ({"max_json_schema_bytes": 1_023}, "max_json_schema_bytes"),
        ({"max_json_schema_depth": 65}, "max_json_schema_depth"),
        ({"max_json_schema_depth": 1}, "max_json_schema_depth"),
        ({"max_json_schema_bytes": 100_663_297}, "JSON schema cap exceeds the request byte cap"),
        ({"max_images_per_request": "66"}, "max_images_per_request"),
    ],
)
def test_vision_gateway_request_caps_are_validated(
    project_root: Path, override: dict[str, object], message: str
) -> None:
    example = yaml.safe_load(
        (project_root / "configs" / "services" / "vlm.example.yaml").read_text(encoding="utf-8")
    )
    with pytest.raises(ValueError, match=message):
        VisionServiceSettings.model_validate(example["vision"]["service"] | override)


@pytest.mark.parametrize(
    "field",
    [
        "max_images_per_request",
        "max_image_pixels",
        "max_json_schema_bytes",
        "max_json_schema_depth",
    ],
)
def test_vision_gateway_request_caps_have_no_hidden_default(project_root: Path, field: str) -> None:
    example = yaml.safe_load(
        (project_root / "configs" / "services" / "vlm.example.yaml").read_text(encoding="utf-8")
    )
    missing = dict(example["vision"]["service"])
    del missing[field]
    with pytest.raises(ValueError, match=field):
        VisionServiceSettings.model_validate(missing)


def test_gateway_exposes_no_generated_documentation_routes() -> None:
    def upstream(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        return 200, reply()

    with TestClient(keyed_gateway(_FakePool(), upstream)) as client:
        for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers=AUTH).status_code == 404


def test_vision_gateway_connection_guard_must_exceed_admission(project_root: Path) -> None:
    example = yaml.safe_load(
        (project_root / "configs" / "services" / "vlm.example.yaml").read_text(encoding="utf-8")
    )
    service = example["vision"]["service"]
    assert VisionServiceSettings.model_validate(service).max_open_connections == 16
    for admission, guard in ((2, 2), (4, 3)):
        with pytest.raises(ValueError, match="open connections must exceed admission"):
            VisionServiceSettings.model_validate(
                service | {"max_concurrent_requests": admission, "max_open_connections": guard}
            )
    missing = dict(service)
    del missing["max_open_connections"]
    with pytest.raises(ValueError, match="max_open_connections"):
        VisionServiceSettings.model_validate(missing)


def test_gateway_returns_429_below_the_guard_and_503_at_it() -> None:
    """Real uvicorn: admission-full answers 429; the connection guard answers 503.

    The guard counts every open connection before authentication (QA P3-10).
    """

    release = threading.Event()
    entered = threading.Event()

    def held(*_args: Any, **_kwargs: Any) -> tuple[int, bytes]:
        entered.set()
        release.wait(timeout=10)
        return 200, reply()

    app = keyed_gateway(_FakePool(), held, max_concurrent_requests=1, request_timeout_seconds=15.0)
    results: list[int] = []
    with loopback_server(app, limit_concurrency=3) as url:
        first_client = httpx.Client(trust_env=False, timeout=15)
        second_client = httpx.Client(trust_env=False, timeout=5)
        third_client = httpx.Client(trust_env=False, timeout=5)
        worker = threading.Thread(
            target=lambda: results.append(
                first_client.post(
                    f"{url}/v1/chat/completions", json=chat(), headers=AUTH
                ).status_code
            )
        )
        try:
            worker.start()
            assert entered.wait(timeout=10)
            busy = second_client.post(f"{url}/v1/chat/completions", json=chat(), headers=AUTH)
            assert busy.status_code == 429
            assert busy.json() == {"error": {"code": "overloaded"}}
            # Two connections are open (one in flight, one idle keep-alive); a third,
            # unauthenticated connection reaches the guard before any key check.
            guarded = third_client.get(f"{url}/health")
            assert guarded.status_code == 503
            assert guarded.text == "Service Unavailable"
            assert guarded.headers["content-type"].startswith("text/plain")
        finally:
            release.set()
            worker.join(timeout=15)
            for client in (first_client, second_client, third_client):
                client.close()
    assert results == [200]


def test_lease_snapshot_never_waits_for_the_supervisor_lock(project_tmp: Path) -> None:
    """QA P2-2: a start holding the supervisor lock cannot stall service-info."""

    manager = host_lease(project_tmp / "leases")
    owned = supervisor(project_tmp, manager, FakeProcess())
    locked = threading.Event()
    release = threading.Event()

    def hold() -> None:
        with owned._lock:
            locked.set()
            release.wait(timeout=10)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert locked.wait(timeout=5)
        snapshots: list[Any] = []
        reader = threading.Thread(target=lambda: snapshots.append(owned.gpu_lease_snapshot()))
        reader.start()
        reader.join(timeout=2)
        assert not reader.is_alive(), "gpu_lease_snapshot waited for the supervisor lock"
        assert snapshots[0]["replica_holds_lease"] is False
    finally:
        release.set()
        holder.join(timeout=10)


def test_gateway_health_stays_prompt_while_a_replica_start_holds_the_lock(
    project_tmp: Path,
) -> None:
    """Real uvicorn: service-info during a blocked start must not stall the loop."""

    manager = host_lease(project_tmp / "leases")
    config = service_config(project_tmp)
    probing = threading.Event()
    release = threading.Event()

    def blocking_probe(*_args: object) -> bool:
        probing.set()
        release.wait(timeout=10)
        return True

    owned = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: FakeProcess(),  # type: ignore[arg-type]
        readiness_probe=blocking_probe,
        gpu_lease=(manager, (2,)),
    )
    pool: Any = SimpleNamespace(supervisors=(owned,), closed=True, stop=lambda: None)
    app = keyed_gateway(pool, lambda *_a, **_k: (200, reply()))
    starter = threading.Thread(target=owned.start)
    try:
        with loopback_server(app) as url, httpx.Client(trust_env=False, timeout=5) as client:
            starter.start()
            assert probing.wait(timeout=10)
            started = time.monotonic()
            info = client.get(f"{url}/v1/service-info", headers=AUTH)
            health = client.get(f"{url}/health")
            elapsed = time.monotonic() - started
            assert info.status_code == 200 and health.status_code == 200
            assert info.json()["gpu_lease"][0]["replica_holds_lease"] is True
            assert elapsed < 2.0
    finally:
        release.set()
        starter.join(timeout=10)
        owned.stop()
    assert manager.snapshot()["held_gpu_ids"] == []


def test_interrupted_unload_preserves_cancellation_and_refuses_reuse(project_tmp: Path) -> None:
    manager = host_lease(project_tmp / "leases-interrupted")
    fake = FakeProcess(require_kill=True, survive_kill=True)
    owned = supervisor(project_tmp, manager, fake)
    owned.start()
    original_terminate = fake.terminate

    def interrupted_terminate() -> None:
        raise KeyboardInterrupt("test-owned interrupt")

    fake.terminate = interrupted_terminate
    try:
        with pytest.raises(KeyboardInterrupt, match="test-owned"):
            owned.stop()
        with pytest.raises(QwenLeaseStrandedError, match="gpu_lease_stranded"):
            owned.start()
        assert manager.snapshot()["held_gpu_ids"] == [2]
    finally:
        fake.terminate = original_terminate
        fake.survive_kill = False
        owned.stop()
    assert manager.snapshot()["held_gpu_ids"] == []


def test_managed_slot_count_has_a_floor_and_no_source_ceiling() -> None:
    from image_correction.config import VisionSettings

    # Decision 315: 16 slots was the former source ceiling; the profile chooses the count and
    # the per-slot context rule still ties it to the context size.
    payload = managed_vision_payload()
    slots = int(str(payload["server_parallel_slots"]))
    scale = 32 // slots
    wide = VisionSettings.model_validate(
        payload
        | {
            "server_parallel_slots": slots * scale,
            "context_size": int(str(payload["context_size"])) * scale,
        }
    )
    assert wide.server_parallel_slots == slots * scale
    with pytest.raises(ValueError, match="at least 2 parallel slots"):
        VisionSettings.model_validate(payload | {"server_parallel_slots": 1})
