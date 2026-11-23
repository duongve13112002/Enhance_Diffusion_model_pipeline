"""Surya 0.17.1 reader worker; runs in ``.venv-ocr-surya`` as ``python -B -s -P <this file>``.

Usage: ``ocr_worker_surya.py <generation> <frame_limit>``; the ``init`` frame carries the
rest. Surya resolves a checkpoint that does not start with ``s3://`` as a local directory
and never touches its downloader, so the three checkpoint settings below are the verified
local directories (``S3_BASE_URL`` is also unroutable in the child environment).
"""

from __future__ import annotations

import gc
import importlib.util
import math
import os
import sys
from pathlib import Path
from typing import Any


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


wire = _load("ocr_worker_wire")
_load("wait_limits")
core = _load("ocr_worker_core")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _points(polygon: Any) -> list[list[float]] | None:
    points = [(_finite(x), _finite(y)) for x, y in polygon]
    if len(points) != 4:
        return None
    result: list[list[float]] = []
    for x, y in points:
        if x is None or y is None:
            return None
        result.append([x, y])
    return result


class SuryaAdapter:
    def __init__(self, config: dict[str, Any]) -> None:
        settings = config["settings"]
        weights = config["weights"]
        if len(weights) != 2:
            raise core.WorkerFailure("setup_refused", "surya needs detection and recognition")
        detection, recognition = weights
        os.environ["DETECTOR_MODEL_CHECKPOINT"] = detection
        os.environ["FOUNDATION_MODEL_CHECKPOINT"] = recognition
        os.environ["RECOGNITION_MODEL_CHECKPOINT"] = recognition
        os.environ["TORCH_DEVICE"] = config["device"]
        os.environ["DISABLE_TQDM"] = "true"
        import torch
        from surya.detection import DetectionPredictor
        from surya.foundation import FoundationPredictor
        from surya.recognition import RecognitionPredictor

        dtype = {"float32": torch.float32, "bfloat16": torch.bfloat16}.get(config["dtype"])
        if dtype is None:
            raise core.WorkerFailure("precision_unsupported", "dtype is not supported")
        device = config["device"]
        foundation = FoundationPredictor(
            checkpoint=recognition,
            device=device,
            dtype=dtype,
            attention_implementation=config["attention"],
        )
        self._detector = DetectionPredictor(checkpoint=detection, device=device, dtype=dtype)
        self._recognizer = RecognitionPredictor(foundation)
        self._settings = settings
        self._cuda = device == "cuda"
        self._gpu = config["gpu_id"]

    def report(self) -> dict[str, Any]:
        if not self._cuda:
            return {"allocated_bytes": 0}
        import torch

        return {"allocated_bytes": int(torch.cuda.memory_allocated(self._gpu))}

    def run(self, images: list[Any]) -> list[dict[str, Any]]:
        settings = self._settings
        results = self._recognizer(
            images,
            det_predictor=self._detector,
            detection_batch_size=settings["detector_batch_size"],
            recognition_batch_size=settings["recognition_batch_size"],
            sort_lines=False,
            math_mode=settings["math_mode"],
            drop_repeated_text=settings["drop_repeated_text"],
            max_tokens=settings["foundation_max_tokens"],
            return_words=False,
        )
        if len(results) != len(images):
            raise core.WorkerFailure("reader_failed", "surya returned a different image count")
        items: list[dict[str, Any]] = []
        for image, result in zip(images, results, strict=True):
            lines = []
            for line in result.text_lines:
                bbox = [_finite(value) for value in line.bbox]
                lines.append(
                    {
                        "text": line.text,
                        "confidence": _finite(line.confidence),
                        "polygon": _points(line.polygon),
                        "bbox": None if len(bbox) != 4 or None in bbox else bbox,
                    }
                )
            items.append({"input_size": [image.size[0], image.size[1]], "lines": lines})
        return items

    def close(self) -> None:
        self._recognizer = None
        self._detector = None
        gc.collect()


if __name__ == "__main__":
    sys.exit(core.serve(SuryaAdapter, sys.argv))
