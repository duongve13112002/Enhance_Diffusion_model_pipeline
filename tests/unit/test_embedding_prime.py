"""R3-EMBED-PRIME (R-261): the embedding service's start-up self-test and the probe overlap.

Evidence class: ``unit`` with labelled test doubles (a recording backend factory and fake
verifier/probe callables); nothing here is live inference. The live seconds are in the kt706
task file (M6/M7).
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pydantic
import pytest
from fastapi.testclient import TestClient

from image_correction.config import (
    RuntimeSettings,
    load_profile_yaml,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackend,
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingError,
    ManagedEmbeddingSettings,
)
from image_correction.service_drain import StartupInterruptedError
from tests.support.embedding_service_profile import (
    committed_embedding_profiles,
    embedding_service_payload,
    embedding_service_resolved,
)

# The service stamps ``loop.time() + timeout``; reading the same coarse tick back can differ from
# the timeout by one float rounding step (60.00000000000006 on Windows). Source stays exact.
_CLOCK_ULP_SLACK = 1e-6

PRE_MISTRAL_PROFILES = (
    "configs/services/embedding.example.yaml",
    "configs/services/embedding-b3.example.yaml",
    "configs/services/embedding-b3-single-gpu.example.yaml",
    "configs/services/embedding-gemma2.example.yaml",
    "configs/services/embedding-qwen3-vl.example.yaml",
)


class _Backend:
    def __init__(self, factory: _Factory) -> None:
        self._factory = factory

    async def encode(
        self, input_texts: Sequence[str], *, instruction: str | None
    ) -> ManagedEmbeddingBackendResult:
        self._factory.encoded.append(tuple(input_texts))
        self._factory.encode_started.set()
        if self._factory.encode_seconds:
            await asyncio.sleep(self._factory.encode_seconds)
        return ManagedEmbeddingBackendResult(
            vectors=tuple((1.0,) * self._factory.dimensions for _ in input_texts),
            token_counts=tuple(1 for _ in input_texts),
        )

    async def aclose(self) -> None:
        if self._factory.close_seconds:
            await asyncio.sleep(self._factory.close_seconds)
        if self._factory.close_error:
            raise RuntimeError("close exploded")
        self._factory.closed.append(True)


class _Factory:
    """Records every load, encode and close; optionally slow or failing (labelled double)."""

    def __init__(
        self,
        *,
        load_seconds: float = 0.0,
        fail: bool = False,
        close_seconds: float = 0.0,
        close_error: bool = False,
        encode_seconds: float = 0.0,
    ) -> None:
        self.loads = 0
        self.load_started = threading.Event()
        self.encode_started = threading.Event()
        self.encode_seconds = encode_seconds
        self.encoded: list[tuple[str, ...]] = []
        self.closed: list[bool] = []
        self.dimensions = 0
        self.close_seconds = close_seconds
        self.close_error = close_error
        self._load_seconds = load_seconds
        self._fail = fail

    async def __call__(
        self, settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> ManagedEmbeddingBackend:
        self.loads += 1
        self.dimensions = settings.dimensions
        self.load_started.set()
        if self._load_seconds:
            await asyncio.sleep(self._load_seconds)
        if self._fail:
            raise RuntimeError("load exploded")
        return _Backend(self)


def _compose(
    project_root: Path,
    project_tmp: Path,
    factory: _Factory,
    *,
    priming: float | None,
    engine: dict[str, Any] | None = None,
) -> Any:
    resolved = embedding_service_resolved(project_root, project_tmp, engine=engine, priming=priming)
    return compose_managed_embedding_service(resolved, backend_factory=factory)


def test_priming_runs_one_tiny_embed_and_unloads_before_health(
    project_root: Path, project_tmp: Path
) -> None:
    factory = _Factory()
    composition = _compose(project_root, project_tmp, factory, priming=30.0)
    with TestClient(composition.app) as client:
        # The app is serving (the lifespan startup finished): the self-test is already done,
        # it used the normal load path once, one input, and the weights are not resident.
        assert factory.loads == 1
        assert factory.encoded == [("x",)]
        assert factory.closed == [True]
        assert composition.service.snapshot().worker_count == 0
        assert client.get("/health").status_code == 200
        # The next real request loads again: the self-test is not a warm pool.
        response = client.post(
            "/v1/embeddings",
            json={"input": "hello", "model": composition.service.settings.model},
        )
        assert response.status_code == 200
        assert factory.loads == 2


def test_no_priming_keeps_the_fully_lazy_start(project_root: Path, project_tmp: Path) -> None:
    factory = _Factory()
    composition = _compose(project_root, project_tmp, factory, priming=None)
    with TestClient(composition.app) as client:
        assert client.get("/health").status_code == 200
        assert factory.loads == 0
        assert factory.encoded == []


def test_priming_uses_its_own_deadline_not_the_request_timeout(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.managed_embeddings import ManagedEmbeddingService

    seen: list[float | None] = []
    original = ManagedEmbeddingService._admit

    async def spy(
        self: Any, *args: Any, request_timeout_seconds: float | None = None, **kw: Any
    ) -> Any:
        seen.append(request_timeout_seconds)
        return await original(self, *args, request_timeout_seconds=request_timeout_seconds, **kw)

    monkeypatch.setattr(ManagedEmbeddingService, "_admit", spy)
    factory = _Factory()
    composition = _compose(project_root, project_tmp, factory, priming=37.5)
    # The deadline actually stamped on each admitted request (seconds from "now").
    queue = composition.service._queue
    original_put = queue.put_nowait
    remaining: list[float] = []

    def put_spy(request: Any) -> None:
        remaining.append(request.deadline - asyncio.get_running_loop().time())
        original_put(request)

    monkeypatch.setattr(queue, "put_nowait", put_spy)
    request_timeout = composition.service.settings.request_timeout_seconds
    with TestClient(composition.app) as client:
        assert seen == [37.5]
        assert request_timeout != 37.5
        assert 36.0 <= remaining[0] <= 37.5 + _CLOCK_ULP_SLACK
        response = client.post(
            "/v1/embeddings",
            json={"input": "hello", "model": composition.service.settings.model},
        )
        assert response.status_code == 200
    # A normal request keeps the profile's request timeout (no override).
    assert seen == [37.5, None]
    assert request_timeout - 1.5 <= remaining[1] <= request_timeout + _CLOCK_ULP_SLACK


def test_priming_deadline_overrun_is_a_start_up_failure(
    project_root: Path, project_tmp: Path
) -> None:
    factory = _Factory(load_seconds=0.5)
    composition = _compose(project_root, project_tmp, factory, priming=0.1)
    with pytest.raises(ManagedEmbeddingError) as raised, TestClient(composition.app):
        raise AssertionError("the listener must not start")
    assert raised.value.code == "managed_embedding_timeout"


def test_priming_cleanup_fault_is_a_start_up_failure(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import gpu_lease

    original_close = gpu_lease._LeasedBackend.aclose

    async def close_then_free_lease(self: Any) -> None:
        # A failed unload strands the lease until restart by design; free it so the
        # test directory can be removed (labelled test-only handling).
        try:
            await original_close(self)
        finally:
            self._lease.release()

    monkeypatch.setattr(gpu_lease._LeasedBackend, "aclose", close_then_free_lease)
    factory = _Factory(close_error=True)
    composition = _compose(project_root, project_tmp, factory, priming=30.0)
    started: list[bool] = []
    with pytest.raises(ManagedEmbeddingError) as raised, TestClient(composition.app):
        started.append(True)
    assert started == []
    assert raised.value.code == "managed_embedding_cleanup_failed"
    assert factory.encoded == [("x",)]


def test_priming_unload_that_outlasts_the_deadline_is_a_start_up_failure(
    project_root: Path, project_tmp: Path
) -> None:
    factory = _Factory(close_seconds=3.0)
    composition = _compose(project_root, project_tmp, factory, priming=0.5)
    with pytest.raises(ManagedEmbeddingError) as raised, TestClient(composition.app):
        raise AssertionError("the listener must not start")
    assert raised.value.code == "managed_embedding_prime_unload_timeout"


def test_priming_load_failure_is_a_start_up_failure_without_lazy_fallback(
    project_root: Path, project_tmp: Path
) -> None:
    factory = _Factory(fail=True)
    composition = _compose(project_root, project_tmp, factory, priming=30.0)
    with pytest.raises(ManagedEmbeddingError) as raised, TestClient(composition.app):
        raise AssertionError("the listener must not start")
    assert raised.value.code == "managed_embedding_backend_unavailable"
    assert factory.loads == 1


def _stop_while_priming(
    composition: Any, started: threading.Event, *, signals: int = 1
) -> tuple[dict[str, Any], float]:
    """Start the app, send stop requests once the self-test is under way, time the exit."""

    outcome: dict[str, Any] = {}

    def serve() -> None:
        try:
            with TestClient(composition.app):
                outcome["listener"] = True
        except BaseException as error:  # the start-up abort is the result under test
            outcome["error"] = error

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert started.wait(10.0), "the self-test never started"
    began = time.monotonic()
    for _ in range(signals):
        composition.drain.request("sigterm")
    thread.join(10.0)
    assert not thread.is_alive(), "a stop request during priming was ignored"
    return outcome, time.monotonic() - began


def test_a_stop_during_a_slow_priming_load_aborts_the_start_up_without_a_listener(
    project_root: Path, project_tmp: Path
) -> None:
    # The load is owned by the worker and drained, never abandoned: the abort waits for it
    # (1.5 s here); the batch the worker already holds may still finish its one tiny forward,
    # then the backend is unloaded and no listener is bound.
    factory = _Factory(load_seconds=1.5)
    composition = _compose(project_root, project_tmp, factory, priming=120.0)
    # Two operator signals: the second must stay recorded (it counts as the expediting one).
    outcome, elapsed = _stop_while_priming(composition, factory.load_started, signals=2)
    assert isinstance(outcome["error"], StartupInterruptedError)
    assert "listener" not in outcome
    assert elapsed < 6.0
    assert factory.closed == [True]
    assert composition.service.snapshot().worker_count == 0
    assert composition.drain._expedited is True
    assert composition.drain.state == "closed"


def test_a_stop_during_the_first_forward_unloads_the_backend_before_the_exit(
    project_root: Path, project_tmp: Path
) -> None:
    factory = _Factory(encode_seconds=1.5)
    composition = _compose(project_root, project_tmp, factory, priming=120.0)
    outcome, elapsed = _stop_while_priming(composition, factory.encode_started)
    assert isinstance(outcome["error"], StartupInterruptedError)
    assert "listener" not in outcome
    assert elapsed < 6.0
    # The cancel path unloaded the loaded backend and released its worker.
    assert factory.closed == [True]
    assert composition.service.snapshot().worker_count == 0


def test_priming_that_ends_before_any_stop_request_is_unchanged_with_a_drain(
    project_root: Path, project_tmp: Path
) -> None:
    factory = _Factory()
    composition = _compose(project_root, project_tmp, factory, priming=30.0)
    assert composition.drain is not None
    with TestClient(composition.app) as client:
        assert client.get("/health").status_code == 200
    assert factory.closed == [True]


def test_priming_unload_budget_shrinks_by_the_time_the_load_already_took(
    project_root: Path, project_tmp: Path
) -> None:
    # Load 0.6 s plus unload 0.6 s overrun a 1.0 s deadline although each alone fits it.
    factory = _Factory(load_seconds=0.6, close_seconds=0.6)
    composition = _compose(project_root, project_tmp, factory, priming=1.0)
    with pytest.raises(ManagedEmbeddingError) as raised, TestClient(composition.app):
        raise AssertionError("the listener must not start")
    assert raised.value.code == "managed_embedding_prime_unload_timeout"


@pytest.mark.asyncio
async def test_the_probe_is_joined_even_when_the_verification_fails_first(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.qwen3_vl_embedding_artifacts import Qwen3VLEmbeddingArtifactError

    vl, settings, _profile = _vl_factory_and_settings(project_root, project_tmp)
    probe_done = threading.Event()

    def probe(_timeout: float, _include_gpus: bool) -> Any:
        time.sleep(0.4)
        probe_done.set()
        return None

    def verifier(_settings: Any) -> Any:
        raise Qwen3VLEmbeddingArtifactError()

    monkeypatch.setattr(vl, "_validate_snapshot_contract", lambda _contract: None)
    factory = vl.TransformersQwen3VLEmbeddingBackendFactory(
        artifact_verifier=verifier,
        contract_loader=lambda _snapshot: None,
        library_loader=lambda: None,
        resource_probe=probe,
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: None,
    )
    with pytest.raises(vl.Qwen3VLEmbeddingBackendError):
        await factory(settings, device_id=settings.device_ids[0])
    # No probe thread outlives the failed load (it would still be running nvidia-smi).
    assert probe_done.is_set()


@pytest.mark.asyncio
async def test_a_probe_that_outlasts_the_verification_still_gives_a_successful_load(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vl, settings, _profile = _vl_factory_and_settings(project_root, project_tmp)
    inventory = object()
    admitted: list[object] = []

    class _ReachedError(Exception):
        pass

    def probe(_timeout: float, _include_gpus: bool) -> Any:
        time.sleep(0.4)
        return inventory

    def admit(_settings: Any, _selection: Any, seen: Any) -> None:
        admitted.append(seen)
        raise _ReachedError

    monkeypatch.setattr(vl, "_validate_snapshot_contract", lambda _contract: None)
    monkeypatch.setattr(vl, "_admit_resources", admit)
    factory = vl.TransformersQwen3VLEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        contract_loader=lambda _snapshot: None,
        library_loader=lambda: None,
        resource_probe=probe,
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: None,
    )
    with pytest.raises(Exception):  # noqa: B017 - only the admission point is asserted
        await factory(settings, device_id=settings.device_ids[0])
    # The verification returned at once; the load waited for the slow probe's real result.
    assert admitted == [inventory]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
async def test_prime_refuses_a_non_positive_or_non_finite_deadline(
    project_root: Path, project_tmp: Path, bad: float
) -> None:
    composition = _compose(project_root, project_tmp, _Factory(), priming=None)
    with pytest.raises(ValueError, match="finite and positive"):
        await composition.service.prime(timeout_seconds=bad)
    await composition.service.close()


def test_priming_key_is_required_strict_positive_and_finite(project_root: Path) -> None:
    payload = embedding_service_payload(project_root)
    assert payload["embedding"]["startup_priming_timeout_seconds"] is None
    del payload["embedding"]["startup_priming_timeout_seconds"]
    with pytest.raises(pydantic.ValidationError, match="startup_priming_timeout_seconds"):
        RuntimeSettings.model_validate(payload)
    for bad in ("30", True, 0.0, -1.0, float("nan"), float("inf")):
        payload["embedding"]["startup_priming_timeout_seconds"] = bad
        with pytest.raises(pydantic.ValidationError, match="startup_priming_timeout_seconds"):
            RuntimeSettings.model_validate(payload)
    for good in (None, 7.5):
        payload["embedding"]["startup_priming_timeout_seconds"] = good
        parsed = RuntimeSettings.model_validate(payload)
        assert parsed.embedding is not None
        assert parsed.embedding.startup_priming_timeout_seconds == good


def test_the_priming_value_reaches_the_composed_service(
    project_root: Path, project_tmp: Path
) -> None:
    # Key effect: the profile value (not a constant) decides whether the start-up self-test runs.
    for value in (None, 12.5):
        resolved = embedding_service_resolved(project_root, project_tmp, priming=value)
        assert resolved.settings.embedding is not None
        assert resolved.settings.embedding.startup_priming_timeout_seconds == value


@pytest.mark.parametrize("profile", committed_embedding_profiles())
def test_every_committed_embedding_profile_declares_the_key(
    project_root: Path, profile: str
) -> None:
    settings = load_runtime_settings(profile, project_root).settings
    assert settings.embedding is not None
    value = settings.embedding.startup_priming_timeout_seconds
    # A profile that leaves the key out is refused (no hidden default).
    raw = load_profile_yaml((project_root / profile).read_text(encoding="utf-8"))
    assert value == raw["embedding"]["startup_priming_timeout_seconds"]
    if profile in PRE_MISTRAL_PROFILES:
        expected = 180.0 if profile.endswith("embedding-qwen3-vl.example.yaml") else None
        assert value == expected


def _vl_factory_and_settings(project_root: Path, project_tmp: Path) -> tuple[Any, Any, Any]:
    from image_correction import qwen3_vl_embedding_backend as vl
    from image_correction.knowledge_runtime import assemble_embedding_service_settings

    profile = load_runtime_settings(
        "configs/services/embedding-qwen3-vl.example.yaml", project_root
    )
    settings, _api = assemble_embedding_service_settings(
        resolve_runtime_settings(profile.settings, project_tmp)
    )
    return vl, settings, profile


@pytest.mark.asyncio
async def test_the_inventory_probe_overlaps_the_artifact_verification(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.qwen3_vl_embedding_artifacts import Qwen3VLEmbeddingArtifactError

    vl, settings, _profile = _vl_factory_and_settings(project_root, project_tmp)
    probe_started = threading.Event()
    verifier_started = threading.Event()
    threads: dict[str, int] = {}
    waited: dict[str, bool] = {}
    probes: list[tuple[float, bool]] = []

    def probe(timeout: float, include_gpus: bool) -> Any:
        probes.append((timeout, include_gpus))
        threads["probe"] = threading.get_ident()
        probe_started.set()
        # Each side only sees the other start when both run at the same time.
        waited["probe"] = verifier_started.wait(10.0)
        return None

    def verifier(_settings: Any) -> Any:
        threads["verifier"] = threading.get_ident()
        verifier_started.set()
        waited["verifier"] = probe_started.wait(10.0)
        raise Qwen3VLEmbeddingArtifactError()

    monkeypatch.setattr(vl, "_validate_snapshot_contract", lambda _contract: None)
    factory = vl.TransformersQwen3VLEmbeddingBackendFactory(
        artifact_verifier=verifier,
        contract_loader=lambda _snapshot: None,
        library_loader=lambda: None,
        resource_probe=probe,
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: None,
    )
    with pytest.raises(vl.Qwen3VLEmbeddingBackendError) as raised:
        await factory(settings, device_id=settings.device_ids[0])
    assert raised.value.code == "managed_embedding_backend_unavailable"
    assert waited == {"probe": True, "verifier": True}
    # Still exactly one probe per load, with the profile's own timeout, in another thread.
    assert probes == [(settings.resource_probe_timeout_seconds, True)]
    assert threads["probe"] != threads["verifier"]


@pytest.mark.asyncio
async def test_a_probe_failure_is_still_a_load_failure_before_any_weight(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.resource_envelope import ResourceProbeError

    vl, settings, _profile = _vl_factory_and_settings(project_root, project_tmp)
    libraries_loaded: list[int] = []

    def probe(_timeout: float, _include_gpus: bool) -> Any:
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.")

    def loader() -> Any:
        libraries_loaded.append(1)
        raise AssertionError("no weight or library work after a failed probe")

    monkeypatch.setattr(vl, "_validate_snapshot_contract", lambda _contract: None)
    factory = vl.TransformersQwen3VLEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        contract_loader=lambda _snapshot: None,
        library_loader=loader,
        resource_probe=probe,
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: None,
    )
    with pytest.raises(vl.Qwen3VLEmbeddingBackendError) as raised:
        await factory(settings, device_id=settings.device_ids[0])
    assert raised.value.code == "managed_embedding_backend_unavailable"
    assert libraries_loaded == []
