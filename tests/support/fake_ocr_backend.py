"""Labelled test double of an OCR reader backend; never evidence of reader behaviour.

It has the supervisor's surface (``started``, ``snapshot``, ``start``, ``run``, ``stop``) with
slots, a gate that holds batches, scripted failures and call records, so service and server
tests can prove scheduling, admission and lifecycle without a model or a worker process.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import io
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from PIL import Image

from image_correction.ocr_contracts import OcrError
from image_correction.ocr_image import PreparedImage
from image_correction.ocr_settings import OcrSettings
from image_correction.ocr_supervisor import StopEvidence

ROOT = Path(__file__).resolve().parents[2]
VLM = "ocr-vlm-8gb"


def settings_for(name: str = "ocr", **changes: Any) -> OcrSettings:
    """A committed example profile with ``a__b`` style overrides, validated as a service."""
    raw = yaml.safe_load((ROOT / f"configs/services/{name}.example.yaml").read_text("utf-8"))["ocr"]
    raw = copy.deepcopy(raw)
    for dotted, value in changes.items():
        target = raw
        *parents, leaf = dotted.split("__")
        for key in parents:
            target = target[key]
        target[leaf] = value
    return OcrSettings.model_validate(raw)


def with_api(settings: OcrSettings, **changes: Any) -> OcrSettings:
    """Skip validation to set a limit a test needs smaller than any profile may declare."""
    return settings.model_copy(update={"api": settings.api.model_copy(update=changes)})


def uri(width: int = 64, height: int = 32, color: tuple[int, int, int] = (200, 30, 30)) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def surya_answer(image: PreparedImage) -> dict[str, Any]:
    width, height = image.reader_input
    corners = [[0, 0], [width, 0], [width, height], [0, height]]
    line = {"text": "SALE", "confidence": 0.9, "polygon": corners, "bbox": [0, 0, width, height]}
    return {"input_size": [width, height], "lines": [line]}


def vlm_answer(_: PreparedImage) -> dict[str, Any]:
    rows = [{"bbox_2d": [100, 100, 900, 900], "text_content": "SALE"}]
    return {"text": json.dumps(rows), "finish_reason": "stop"}


def paddle_answer(_: PreparedImage) -> dict[str, Any]:
    return {"text": "SALE\nOPEN", "stop": "eos", "generated_tokens": 4}


class FakeBackend:
    """Test double: slots, a gate to hold batches, scripted failures, call records."""

    def __init__(
        self,
        settings: OcrSettings,
        answer: Callable[[PreparedImage], Any] = vlm_answer,
        *,
        delay: float = 0.0,
    ) -> None:
        self._slots = asyncio.Semaphore(settings.resources.worker_count)
        self._answer = answer
        self._delay = delay
        self._started = False
        self._stopping = False
        self.gate: asyncio.Event | None = None
        self.start_error: OcrError | None = None
        self.stop_error: Exception | None = None
        self.run_error: Exception | None = None
        self.wrong_count = False
        self.stranded = 0
        self.failure: str | None = None
        self.starts = 0
        self.stops = 0
        self.batches: list[int] = []
        self.active = 0
        self.peak = 0

    @property
    def started(self) -> bool:
        return self._started

    def snapshot(self) -> dict[str, Any]:
        return {
            "slots_busy": self.active,
            "stranded_processes": self.stranded,
            "failure": self.failure,
        }

    async def start(self, *, deadline: float | None = None) -> None:
        if self.start_error is not None:
            raise self.start_error
        self._started, self._stopping = True, False
        self.starts += 1

    async def run(
        self, images: Sequence[PreparedImage], *, timeout: float, wait_seconds: float
    ) -> list[Any]:
        if not self._started:
            raise OcrError("service_closed")
        try:
            async with asyncio.timeout(wait_seconds):
                await self._slots.acquire()
        except TimeoutError:
            raise OcrError("request_timeout") from None
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.batches.append(len(images))
        try:
            while self.gate is not None and not self.gate.is_set():
                if self._stopping:
                    raise OcrError("service_closed")
                await asyncio.sleep(0.005)
            if self._delay:
                await asyncio.sleep(self._delay)
            if self.run_error is not None:
                raise self.run_error
            answers = [self._answer(image) for image in images]
            return answers[:-1] if self.wrong_count else answers
        finally:
            self.active -= 1
            self._slots.release()

    async def stop(self) -> StopEvidence:
        self._stopping = True
        if self.stop_error is not None:
            raise self.stop_error
        self._started = False
        self.stops += 1
        return StopEvidence()


async def until(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.005)


async def code_of(awaitable: Awaitable[Any]) -> str:
    with pytest.raises(OcrError) as caught:
        await awaitable
    return caught.value.code
