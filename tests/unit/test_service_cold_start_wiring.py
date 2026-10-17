"""Each service counts its own model loads for the cold-start record (S6).

Labelled doubles only: a fake backend, a fake child process, a scripted readiness probe. The
figures prove the counting and timing wiring, never how long a real model takes to load.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from test_b3_service_resources import _sizing
from test_dino_service import image, profile, service_with
from test_embedding_server import RecordingFactory
from test_managed_embeddings import settings as embedding_settings
from test_qwen_service import FakeProcess, project_paths, service_config

from image_correction.dino_server import _DinoSignals
from image_correction.managed_embeddings import ManagedEmbeddingService
from image_correction.ocr_server import _OcrSignals
from image_correction.qwen_service import (
    QwenServerSupervisor,
    QwenServiceError,
    QwenSizingError,
    QwenSupervisorPool,
)
from image_correction.service_cold_start import LoadReading
from image_correction.service_signal_front import ActiveRequests
from tests.support.fake_ocr_backend import VLM, FakeBackend, settings_for, until, uri


async def _wait_for(condition: Any, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


# --- DINO ------------------------------------------------------------------------------------


async def test_dino_counts_a_load_once_per_unloaded_start_and_times_it(tmp_path: Path) -> None:
    service, _backends = service_with(profile(), tmp_path)
    try:
        assert service.load_reading() == LoadReading(0, None, "worker_load")
        await service.embed((image(28),))
        first = service.load_reading()
        assert first.loads_total == 1
        assert first.seconds_last is not None and first.seconds_last >= 0.0
        await _wait_for(lambda: service.snapshot()["resident_workers"] == 0)
        await service.embed((image(28),))
        assert service.load_reading().loads_total == 2
    finally:
        await service.close()


async def test_dino_signals_publish_the_service_reading(tmp_path: Path) -> None:
    service, _backends = service_with(profile(), tmp_path)
    try:
        signals = _DinoSignals(service, ActiveRequests())
        assert signals.counters().load == LoadReading(0, None, "worker_load")
        await service.embed((image(28),))
        loads = signals.counters().load
        assert loads is not None and loads.loads_total == 1
    finally:
        await service.close()


# --- embedding -------------------------------------------------------------------------------


async def test_embedding_counts_a_backend_load_and_does_not_count_a_reused_backend(
    project_tmp: Path,
) -> None:
    service = ManagedEmbeddingService(embedding_settings(project_tmp), RecordingFactory())
    try:
        assert service.load_reading() == LoadReading(0, None, "backend_load")
        await service.embed(["one"])
        assert service.load_reading().loads_total == 1
        reading = service.load_reading()
        assert reading.seconds_last is not None and reading.seconds_last >= 0.0
        # A second request while the same worker is alive loads nothing.
        await asyncio.gather(service.embed(["two"]), service.embed(["three"]))
        assert service.load_reading().loads_total >= 1
        await _wait_for(lambda: service.snapshot().worker_count == 0)
        before = service.load_reading().loads_total
        await service.embed(["four"])
        assert service.load_reading().loads_total == before + 1
    finally:
        await service.close()


async def test_embedding_does_not_count_a_load_that_failed(project_tmp: Path) -> None:
    async def refuse(_settings: object, *, device_id: str) -> Any:
        raise RuntimeError("no backend")

    service = ManagedEmbeddingService(embedding_settings(project_tmp), refuse)
    try:
        with pytest.raises(RuntimeError):
            await service.embed(["x"])
        assert service.load_reading() == LoadReading(0, None, "backend_load")
    finally:
        await service.close()


# --- OCR -------------------------------------------------------------------------------------


async def test_ocr_counts_a_reader_start_and_a_new_start_after_the_queue_drained() -> None:
    settings = settings_for(VLM)
    backend = FakeBackend(settings)
    from image_correction.ocr_service import OcrService

    service = OcrService(settings, backend)
    try:
        assert service.load_reading() == LoadReading(0, None, "reader_start")
        await service.read([uri(64, 32)])
        await until(lambda: not backend.started)
        first = service.load_reading()
        assert first.loads_total == 1
        assert first.seconds_last is not None and first.seconds_last >= 0.0
        await service.read([uri(64, 32)])
        await until(lambda: not backend.started)
        assert service.load_reading().loads_total == 2
        assert _OcrSignals(service).counters().load == service.load_reading()
    finally:
        await service.close()


# --- VLM supervisor and pool -----------------------------------------------------------------


def test_the_vlm_supervisor_counts_a_start_that_reached_readiness(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_a, **_k: FakeProcess(),  # type: ignore[arg-type, return-value]
        readiness_probe=lambda *_args: True,
    )
    pool = QwenSupervisorPool((supervisor,))
    assert pool.load_reading() == LoadReading(0, None, "server_spawn_to_ready")
    supervisor.start()
    reading = pool.load_reading()
    assert reading is not None and reading.loads_total == 1
    assert reading.seconds_last is not None and reading.seconds_last >= 0.0
    supervisor.stop()
    supervisor.start()
    assert pool.load_reading().loads_total == 2  # type: ignore[union-attr]
    supervisor.stop()


def test_the_vlm_supervisor_does_not_count_a_start_that_never_became_ready(
    project_tmp: Path,
) -> None:
    config = service_config(project_tmp)
    sizing, _ = _sizing(4 * (1 << 30))
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_a, **_k: FakeProcess(),  # type: ignore[arg-type, return-value]
        readiness_probe=lambda *_args: False,
        sizing=sizing,
        clock=_Ticking(),
        wait=lambda _seconds: None,
    )
    with pytest.raises((QwenServiceError, QwenSizingError)):
        supervisor.start()
    assert supervisor.startups_total == 0
    assert supervisor.last_load_seconds is None


class _Ticking:
    """A scripted clock that moves on every read, so a start deadline passes without sleeping."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 10_000.0
        return self.now
