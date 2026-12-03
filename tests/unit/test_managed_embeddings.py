"""CPU contract tests for the injected managed embedding scheduler."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.managed_embeddings import (
    QWEN3_EMBEDDING_MODEL,
    QWEN3_EMBEDDING_REVISION,
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingError,
    ManagedEmbeddingLifecycle,
    ManagedEmbeddingService,
    ManagedEmbeddingSettings,
)
from image_correction.resource_settings import ResourceSettings
from tests.support.resource_profiles import embedding_resource_block


def settings(
    root: Path,
    *,
    gpus: tuple[int, ...] = (),
    idle_timeout_seconds: float = 0.01,
    max_ram_bytes: int = 512_000_000,
    vram: int = 6 << 30,
    **overrides: object,
) -> ManagedEmbeddingSettings:
    """No ``gpus`` builds the CPU slot; a positive idle timeout is a warm worker.

    A profile refuses ``warm`` (no warm-pool block), so the validated settings are on-drain and
    the warm resources are swapped in afterwards: test-only, to exercise the scheduler's
    idle-wait path.
    """
    data: dict[str, object] = {
        "resources": embedding_resource_block(gpus, vram=vram, ram=max_ram_bytes),
        "allow_tf32": False,
        "provider": "managed_local",
        "family": "qwen3_embedding",
        "modalities": ("text",),
        "model": QWEN3_EMBEDDING_MODEL,
        "revision": QWEN3_EMBEDDING_REVISION,
        "project_root": root,
        "snapshot_path": root / "models/embeddings/qwen3",
        "allow_download": False,
        "dimensions": 3,
        "instruction": "Represent the requirement for exact retrieval.",
        "dtype": "float32",
        "attention_implementation": "eager",
        "max_length_tokens": 256,
        "max_batch_inputs": 8,
        "max_concurrent_requests": 4,
        "max_queue_requests": 4,
        "max_input_characters": 128,
        "max_total_characters": 256,
        "request_timeout_seconds": 0.5,
        "close_timeout_seconds": 0.5,
        "backend_close_timeout_seconds": 0.2,
        "batch_window_seconds": 0.02,
        "idle_ram_tolerance_bytes": 64_000_000,
        "resource_probe_timeout_seconds": 0.25,
        "cache_path": root / ".cache/embeddings",
        "temp_path": root / ".tmp/embeddings",
    }
    data.update(overrides)
    validated = ManagedEmbeddingSettings.model_validate(data)
    if idle_timeout_seconds <= 0.0:
        return validated
    warm = ResourceSettings.model_validate(
        embedding_resource_block(
            gpus, vram=vram, ram=max_ram_bytes, idle_timeout_seconds=idle_timeout_seconds
        )
    )
    return validated.model_copy(update={"resources": warm})


class Backend:
    def __init__(
        self,
        calls: list[tuple[str, ...]],
        closed: list[str],
        device_id: str,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.calls = calls
        self.closed = closed
        self.device_id = device_id
        self.gate = gate

    async def encode(
        self,
        input_texts: tuple[str, ...],
        *,
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        assert instruction
        self.calls.append(tuple(input_texts))
        if self.gate is not None:
            await self.gate.wait()
        return ManagedEmbeddingBackendResult(
            vectors=tuple((float(index + 1), 0.5, -0.5) for index, _ in enumerate(input_texts)),
            token_counts=tuple(index + 1 for index, _ in enumerate(input_texts)),
        )

    async def aclose(self) -> None:
        self.closed.append(self.device_id)


class Factory:
    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.closed: list[str] = []
        self.gate = gate

    async def __call__(
        self,
        config: ManagedEmbeddingSettings,
        *,
        device_id: str,
    ) -> Backend:
        assert config.model == QWEN3_EMBEDDING_MODEL
        return Backend(self.calls, self.closed, device_id, self.gate)


class ExplodingSequence(Sequence[str]):
    def __len__(self) -> int:
        raise AssertionError("overloaded input must not be inspected")

    def __getitem__(self, index: int) -> str:
        raise AssertionError("overloaded input must not be inspected")

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("overloaded input must not be inspected")


async def _wait_for_state(
    service: ManagedEmbeddingService, predicate: Callable[[ManagedEmbeddingLifecycle], bool]
) -> None:
    async def until_state() -> None:
        while not predicate(service.snapshot()):
            await asyncio.sleep(0)

    await asyncio.wait_for(until_state(), timeout=5.0)


async def _wait_for_elapsed_interval(seconds: float) -> None:
    elapsed = asyncio.Event()
    handle = asyncio.get_running_loop().call_later(seconds, elapsed.set)
    try:
        await asyncio.wait_for(elapsed.wait(), timeout=5.0)
    finally:
        handle.cancel()


def test_settings_expose_non_default_operational_controls(project_tmp: Path) -> None:
    config = settings(
        project_tmp,
        dimensions=7,
        instruction="Custom retrieval instruction",
        gpus=(2, 5),
        dtype="bfloat16",
        attention_implementation="sdpa",
        max_length_tokens=1024,
        max_batch_inputs=11,
        max_concurrent_requests=6,
        max_queue_requests=9,
        max_input_characters=321,
        max_total_characters=654,
        request_timeout_seconds=1.25,
        close_timeout_seconds=1.5,
        backend_close_timeout_seconds=0.75,
        batch_window_seconds=0.03,
        idle_timeout_seconds=0.04,
        max_ram_bytes=999_999,
        idle_ram_tolerance_bytes=64_000_000,
        vram=888_888,
        resource_probe_timeout_seconds=0.75,
        snapshot_path=project_tmp / "models/custom",
        cache_path=project_tmp / ".cache/custom",
        temp_path=project_tmp / ".tmp/custom",
    )

    assert config.dimensions == 7
    assert config.device_ids == ("CUDA2", "CUDA5")
    assert config.worker_count == 2
    assert config.max_ram_bytes == 999_999
    assert config.max_batch_inputs == 11
    assert config.idle_timeout_seconds == 0.04
    assert config.idle_ram_tolerance_bytes == 64_000_000
    assert config.vram_budget_bytes("CUDA2") == config.vram_budget_bytes("CUDA5") == 888_888
    assert config.resources.cpu_threads == 2
    assert config.max_length_tokens == 1024


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"model": "other/model"}, "model"),
        ({"revision": "main"}, "revision"),
        ({"allow_download": True}, "allow_download"),
        ({"snapshot_path": Path("C:/outside/model")}, "snapshot_path"),
        ({"max_concurrent_requests": 1}, "greater than or equal to 2"),
        ({"max_total_characters": 12}, "smaller"),
        ({"request_timeout_seconds": float("nan")}, "finite"),
        ({"idle_ram_tolerance_bytes": -1}, "greater than or equal to 0"),
        ({"resource_probe_timeout_seconds": 0.0}, "greater than 0"),
    ],
)
def test_settings_fail_closed_for_invalid_identity_paths_and_capacity(
    project_tmp: Path,
    override: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        settings(project_tmp, **override)


@pytest.mark.parametrize("seconds", [3_600.5, 1e9, 1e18])
def test_settings_have_no_source_ceiling_on_the_request_timeout(
    project_tmp: Path, seconds: float
) -> None:
    assert settings(project_tmp, request_timeout_seconds=seconds).request_timeout_seconds == seconds


def test_settings_reject_missing_project_root(project_tmp: Path) -> None:
    missing_root = project_tmp / "missing-root"
    with pytest.raises(ValidationError, match="existing directory"):
        settings(missing_root)


def test_service_constructor_rejects_invalid_dependencies(project_tmp: Path) -> None:
    with pytest.raises(TypeError, match="ManagedEmbeddingSettings"):
        ManagedEmbeddingService(object(), Factory())  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="callable"):
        ManagedEmbeddingService(settings(project_tmp), object())  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_invalid_request_shapes_fail_before_backend_work(project_tmp: Path) -> None:
    factory = Factory()
    service = ManagedEmbeddingService(settings(project_tmp), factory)
    invalid_inputs: tuple[Sequence[str], ...] = (
        (),
        tuple("x" for _index in range(9)),
        ("x" * 129,),
        ("x" * 100, "y" * 100, "z" * 100),
        ExplodingSequence(),
    )
    for invalid in invalid_inputs:
        with pytest.raises(ManagedEmbeddingError) as error:
            await service.embed(invalid)
        assert error.value.code == "managed_embedding_invalid_input"
    with pytest.raises(ManagedEmbeddingError) as non_string:
        await service.embed((1,))  # type: ignore[arg-type]
    assert non_string.value.code == "managed_embedding_invalid_input"
    with pytest.raises(ManagedEmbeddingError) as invalid_kind:
        await service.embed(("valid",), input_kind="other")  # type: ignore[arg-type]
    assert invalid_kind.value.code == "managed_embedding_invalid_input"
    assert factory.calls == []
    await service.close()


@pytest.mark.asyncio
async def test_context_manager_closes_service(project_tmp: Path) -> None:
    factory = Factory()
    async with ManagedEmbeddingService(settings(project_tmp), factory) as service:
        assert (await service.embed(("inside",))).vectors
    assert service.snapshot().closed


@pytest.mark.asyncio
async def test_compatible_requests_microbatch_and_worker_unloads_on_idle(
    project_tmp: Path,
) -> None:
    factory = Factory()
    service = ManagedEmbeddingService(settings(project_tmp), factory)

    first, second = await asyncio.gather(service.embed(("alpha",)), service.embed(("beta",)))
    assert first.vectors == ((1.0, 0.5, -0.5),)
    assert second.vectors == ((2.0, 0.5, -0.5),)
    assert first.prompt_tokens == 1
    assert second.prompt_tokens == 2
    assert factory.calls == [("alpha", "beta")]
    assert service.snapshot().max_observed_batch_inputs == 2
    assert service.snapshot().max_observed_batch_requests == 2

    await _wait_for_state(service, lambda state: state.worker_count == 0)
    assert service.snapshot().worker_count == 0
    assert factory.closed == ["cpu"]
    await service.close()


@pytest.mark.asyncio
async def test_query_and_document_requests_are_not_combined(project_tmp: Path) -> None:
    calls: list[tuple[tuple[str, ...], str | None]] = []

    class KindBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> tuple[tuple[float, ...], ...]:
            calls.append((input_texts, instruction))
            return tuple((1.0, 0.0, 0.0) for _text in input_texts)

    class KindFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return KindBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(settings(project_tmp), KindFactory())
    query, document = await asyncio.gather(
        service.embed(("query",), input_kind="query"),
        service.embed(("document",), input_kind="document"),
    )

    assert query.vectors == ((1.0, 0.0, 0.0),)
    assert document.vectors == ((1.0, 0.0, 0.0),)
    assert calls == [
        (("query",), "Represent the requirement for exact retrieval."),
        (("document",), None),
    ]
    await service.close()


@pytest.mark.asyncio
async def test_independent_requests_overlap_on_each_configured_device_and_unload(
    project_tmp: Path,
) -> None:
    started_devices: list[str] = []
    both_started = asyncio.Event()
    release = asyncio.Event()

    class OverlapBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str,
        ) -> tuple[tuple[float, ...], ...]:
            started_devices.append(self.device_id)
            if len(started_devices) == 2:
                both_started.set()
            await release.wait()
            return await super().encode(input_texts, instruction=instruction)

    class OverlapFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return OverlapBackend(self.calls, self.closed, device_id)

    factory = OverlapFactory()
    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            gpus=(0, 1),
            max_batch_inputs=1,
            max_concurrent_requests=2,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.01,
        ),
        factory,
    )
    first = asyncio.create_task(service.embed(("first",)))
    second = asyncio.create_task(service.embed(("second",)))

    # Liveness bound only; overlap is proven because both start before release.
    await asyncio.wait_for(both_started.wait(), timeout=5.0)
    assert set(started_devices) == {"CUDA0", "CUDA1"}
    assert not first.done()
    assert not second.done()

    release.set()
    await asyncio.gather(first, second)
    await _wait_for_state(service, lambda state: state.worker_count == 0)
    assert service.snapshot().worker_count == 0
    assert sorted(factory.closed) == ["CUDA0", "CUDA1"]
    await service.close()


@pytest.mark.asyncio
async def test_overload_cancellation_and_close_remain_bounded(project_tmp: Path) -> None:
    gate = asyncio.Event()
    factory = Factory(gate)
    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            max_concurrent_requests=2,
            max_queue_requests=2,
            batch_window_seconds=0.01,
            idle_timeout_seconds=0.0,
            request_timeout_seconds=5.0,
        ),
        factory,
    )
    first = asyncio.create_task(service.embed(("first",)))
    second = asyncio.create_task(service.embed(("second",)))
    await _wait_for_state(service, lambda state: state.active_requests == 2)
    with pytest.raises(ManagedEmbeddingError, match="capacity") as overloaded:
        await service.embed(ExplodingSequence())
    assert overloaded.value.code == "managed_embedding_overloaded"

    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert service.snapshot().active_requests == 2
    gate.set()
    assert (await second).vectors
    await _wait_for_state(service, lambda state: state.active_requests == 0)
    await service.close()
    assert service.snapshot().closed
    with pytest.raises(ManagedEmbeddingError) as closed:
        await service.embed(("late",))
    assert closed.value.code == "managed_embedding_closed"


@pytest.mark.asyncio
async def test_invalid_backend_vectors_are_redacted(project_tmp: Path) -> None:
    class InvalidBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> tuple[tuple[float, ...], ...]:
            return ((float("nan"), 1.0, 2.0),)

    class InvalidFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return InvalidBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(settings(project_tmp), InvalidFactory())
    with pytest.raises(ManagedEmbeddingError) as error:
        await service.embed(("private payload",))
    assert error.value.code == "managed_embedding_failed"
    assert "private payload" not in str(error.value)
    await service.close()


@pytest.mark.asyncio
async def test_close_deadline_fails_pending_work_without_leaving_callers_waiting(
    project_tmp: Path,
) -> None:
    gate = asyncio.Event()
    started = asyncio.Event()

    class StartedBackend(Backend):
        async def encode(
            self, input_texts: tuple[str, ...], *, instruction: str | None
        ) -> ManagedEmbeddingBackendResult:
            started.set()
            return await super().encode(input_texts, instruction=instruction)

    class StartedFactory(Factory):
        async def __call__(self, config: ManagedEmbeddingSettings, *, device_id: str) -> Backend:
            return StartedBackend(self.calls, self.closed, device_id, self.gate)

    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            request_timeout_seconds=5.0,
            close_timeout_seconds=0.02,
            batch_window_seconds=0.0,
        ),
        StartedFactory(gate),
    )
    pending = asyncio.create_task(service.embed(("pending",)))
    await asyncio.wait_for(started.wait(), timeout=5.0)
    close_task = asyncio.create_task(service.close())
    with pytest.raises(ManagedEmbeddingError) as request_error:
        await asyncio.wait_for(pending, timeout=5.0)
    assert request_error.value.code == "managed_embedding_close_timeout"
    assert not close_task.done()
    await _wait_for_state(service, lambda state: state.active_requests == 0)
    assert not close_task.done()
    gate.set()
    with pytest.raises(ManagedEmbeddingError) as close_error:
        await asyncio.wait_for(close_task, timeout=5.0)
    assert close_error.value.code == "managed_embedding_close_timeout"
    assert service.snapshot().worker_count == 0


@pytest.mark.asyncio
async def test_timeout_retains_same_device_until_blocking_thread_exits(
    project_tmp: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()
    calls: list[tuple[str, ...]] = []
    closed: list[str] = []

    class BlockingBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> ManagedEmbeddingBackendResult:
            calls.append(input_texts)
            if len(calls) == 1:
                await asyncio.to_thread(_block_until_released, started, release)
            return await super().encode(input_texts, instruction=instruction)

    class BlockingFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return BlockingBackend(self.calls, closed, device_id)

    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            request_timeout_seconds=0.5,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.0,
        ),
        BlockingFactory(),
    )
    first = asyncio.create_task(service.embed(("first",)))
    assert await asyncio.to_thread(started.wait, 5.0)
    with pytest.raises(ManagedEmbeddingError) as timeout:
        await first
    assert timeout.value.code == "managed_embedding_timeout"

    second = asyncio.create_task(service.embed(("second",)))
    await _wait_for_state(service, lambda state: state.active_requests == 1)
    assert calls == [("first",)]
    assert not second.done()
    assert closed == []

    release.set()
    assert (await asyncio.wait_for(second, timeout=5.0)).vectors
    await service.close()
    assert closed == ["cpu"]


@pytest.mark.asyncio
async def test_queued_request_times_out_while_prior_thread_remains_blocked(
    project_tmp: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()
    calls: list[tuple[str, ...]] = []

    class BlockingBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> ManagedEmbeddingBackendResult:
            calls.append(input_texts)
            if len(calls) == 1:
                await asyncio.to_thread(_block_until_released, started, release)
            return await super().encode(input_texts, instruction=instruction)

    class BlockingFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return BlockingBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            request_timeout_seconds=0.5,
            max_batch_inputs=1,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.0,
        ),
        BlockingFactory(),
    )
    first = asyncio.create_task(service.embed(("first",)))
    assert await asyncio.to_thread(started.wait, 5.0)
    second = asyncio.create_task(service.embed(("second",)))

    with pytest.raises(ManagedEmbeddingError) as second_timeout:
        await asyncio.wait_for(second, timeout=5.0)
    assert second_timeout.value.code == "managed_embedding_timeout"
    assert calls == [("first",)]

    with pytest.raises(ManagedEmbeddingError) as first_timeout:
        await first
    assert first_timeout.value.code == "managed_embedding_timeout"

    release.set()
    await service.close()
    assert service.snapshot().queue_depth == 0


@pytest.mark.asyncio
async def test_close_timeout_retains_ownership_until_blocking_thread_backend_exits(
    project_tmp: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()
    closed = threading.Event()

    class BlockingBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> ManagedEmbeddingBackendResult:
            await asyncio.to_thread(_block_until_released, started, release)
            return await super().encode(input_texts, instruction=instruction)

        async def aclose(self) -> None:
            closed.set()

    class BlockingFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return BlockingBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            request_timeout_seconds=5.0,
            close_timeout_seconds=0.02,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.0,
        ),
        BlockingFactory(),
    )
    pending = asyncio.create_task(service.embed(("blocking",)))
    assert await asyncio.to_thread(started.wait, 5.0)

    close_task = asyncio.create_task(service.close())
    with pytest.raises(ManagedEmbeddingError) as request_error:
        await asyncio.wait_for(pending, timeout=5.0)
    assert request_error.value.code == "managed_embedding_close_timeout"
    assert not close_task.done()
    assert not closed.is_set()

    release.set()
    with pytest.raises(ManagedEmbeddingError) as close_error:
        await asyncio.wait_for(close_task, timeout=5.0)
    assert close_error.value.code == "managed_embedding_close_timeout"
    assert closed.is_set()
    assert service.snapshot().worker_count == 0


@pytest.mark.asyncio
async def test_repeated_close_cancellation_still_joins_blocking_backend_cleanup(
    project_tmp: Path,
) -> None:
    close_started = threading.Event()
    release_close = threading.Event()
    close_finished = threading.Event()

    class BlockingCloseBackend(Backend):
        async def aclose(self) -> None:
            await asyncio.to_thread(
                _block_until_released,
                close_started,
                release_close,
            )
            close_finished.set()

    class BlockingCloseFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return BlockingCloseBackend(self.calls, self.closed, device_id)

    backend_close_timeout = 0.02
    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            close_timeout_seconds=0.05,
            backend_close_timeout_seconds=backend_close_timeout,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.01,
        ),
        BlockingCloseFactory(),
    )
    assert (await service.embed(("close",))).vectors
    assert await asyncio.to_thread(close_started.wait, 5.0)

    close_task = asyncio.create_task(service.close())
    await _wait_for_state(service, lambda state: state.closed)
    close_task.cancel()
    await asyncio.sleep(0)
    close_task.cancel()
    # Cancellation may bypass wait_for's timeout callback; the loop timer proves
    # that the backend-close interval passed while physical cleanup stayed blocked.
    await _wait_for_elapsed_interval(backend_close_timeout)
    assert not close_task.done()
    assert not close_finished.is_set()

    release_close.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(close_task, timeout=5.0)
    assert close_finished.is_set()
    assert service.snapshot().worker_count == 0


@pytest.mark.asyncio
async def test_idle_backend_cleanup_failure_poisons_service_and_close(
    project_tmp: Path,
) -> None:
    class FailingCloseBackend(Backend):
        async def aclose(self) -> None:
            raise RuntimeError("synthetic cleanup failure")

    class FailingCloseFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return FailingCloseBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(
        settings(project_tmp, batch_window_seconds=0.0, idle_timeout_seconds=0.01),
        FailingCloseFactory(),
    )
    assert (await service.embed(("idle-cleanup",))).vectors
    await _wait_for_state(service, lambda state: state.worker_count == 0)

    assert service.snapshot().cleanup_error_code == "managed_embedding_cleanup_failed"
    with pytest.raises(ManagedEmbeddingError) as embed_error:
        await service.embed(("must-not-reload",))
    assert embed_error.value.code == "managed_embedding_cleanup_failed"
    with pytest.raises(ManagedEmbeddingError) as close_error:
        await service.close()
    assert close_error.value.code == "managed_embedding_cleanup_failed"


@pytest.mark.asyncio
async def test_explicit_close_reports_backend_cleanup_failure(project_tmp: Path) -> None:
    class FailingCloseBackend(Backend):
        async def aclose(self) -> None:
            raise RuntimeError("synthetic cleanup failure")

    class FailingCloseFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            return FailingCloseBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(
        settings(project_tmp, batch_window_seconds=0.0, idle_timeout_seconds=1.0),
        FailingCloseFactory(),
    )
    assert (await service.embed(("explicit-cleanup",))).vectors

    with pytest.raises(ManagedEmbeddingError) as close_error:
        await service.close()

    assert close_error.value.code == "managed_embedding_cleanup_failed"
    assert service.snapshot().cleanup_error_code == "managed_embedding_cleanup_failed"
    assert service.snapshot().worker_count == 0


@pytest.mark.asyncio
async def test_blocking_backend_close_retains_device_slot_before_reuse(
    project_tmp: Path,
) -> None:
    close_started = threading.Event()
    release_close = threading.Event()
    factory_calls: list[str] = []
    encode_calls: list[tuple[str, tuple[str, ...]]] = []

    class ClosingBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> ManagedEmbeddingBackendResult:
            encode_calls.append((self.device_id, input_texts))
            return await super().encode(input_texts, instruction=instruction)

        async def aclose(self) -> None:
            if len(factory_calls) == 1:
                await asyncio.to_thread(
                    _block_until_released,
                    close_started,
                    release_close,
                )

    class ClosingFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            factory_calls.append(device_id)
            return ClosingBackend(self.calls, self.closed, device_id)

    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.01,
            backend_close_timeout_seconds=0.02,
            request_timeout_seconds=5.0,
        ),
        ClosingFactory(),
    )
    assert (await service.embed(("first",))).vectors
    assert await asyncio.to_thread(close_started.wait, 5.0)
    assert service._workers
    first_worker = next(iter(service._workers.values()))

    # Idle cleanup has no close timer; establish the same interval before reuse.
    await _wait_for_elapsed_interval(service._settings.backend_close_timeout_seconds)

    second = asyncio.create_task(service.embed(("second",)))
    await _wait_for_state(service, lambda state: state.active_requests == 1)
    await asyncio.sleep(0)
    assert not first_worker.done()
    assert service._workers.get(0) is first_worker
    assert factory_calls == ["cpu"]
    assert encode_calls == [("cpu", ("first",))]
    assert not second.done()

    release_close.set()
    assert (await asyncio.wait_for(second, timeout=5.0)).vectors
    assert factory_calls == ["cpu", "cpu"]
    assert encode_calls == [("cpu", ("first",)), ("cpu", ("second",))]
    await service.close()


@pytest.mark.asyncio
async def test_request_deadline_covers_blocking_backend_startup_and_skips_inference(
    project_tmp: Path,
) -> None:
    load_started = threading.Event()
    release_load = threading.Event()
    encode_calls: list[tuple[str, ...]] = []
    close_calls: list[str] = []

    class LoadedBackend(Backend):
        async def encode(
            self,
            input_texts: tuple[str, ...],
            *,
            instruction: str | None,
        ) -> ManagedEmbeddingBackendResult:
            encode_calls.append(input_texts)
            return await super().encode(input_texts, instruction=instruction)

    class BlockingLoadFactory(Factory):
        async def __call__(
            self,
            config: ManagedEmbeddingSettings,
            *,
            device_id: str,
        ) -> Backend:
            await asyncio.to_thread(
                _block_until_released,
                load_started,
                release_load,
            )
            return LoadedBackend(self.calls, close_calls, device_id)

    service = ManagedEmbeddingService(
        settings(
            project_tmp,
            request_timeout_seconds=0.5,
            batch_window_seconds=0.0,
            idle_timeout_seconds=0.0,
        ),
        BlockingLoadFactory(),
    )
    pending = asyncio.create_task(service.embed(("startup",)))
    assert await asyncio.to_thread(load_started.wait, 5.0)
    with pytest.raises(ManagedEmbeddingError) as timeout:
        await asyncio.wait_for(pending, timeout=5.0)
    assert timeout.value.code == "managed_embedding_timeout"
    assert encode_calls == []

    release_load.set()
    await _wait_for_state(service, lambda state: state.worker_count == 0)
    assert encode_calls == []
    assert close_calls == ["cpu"]
    await service.close()


def _block_until_released(started: threading.Event, release: threading.Event) -> None:
    started.set()
    if not release.wait(timeout=5.0):
        raise AssertionError("blocking backend test was not released")
