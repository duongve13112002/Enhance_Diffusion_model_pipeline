"""Labelled test double of an OCR reader worker; never evidence of reader behaviour.

Runs the real ``ocr_worker_core.serve`` frame loop with a scripted adapter, loaded the way
the production worker scripts load it. The adapter behaviour is chosen by
``init.config.settings["mode"]``: ``ok`` echoes image sizes, ``hang`` sleeps inside a batch,
``crash`` exits inside a batch, ``fail`` raises, ``oom`` reports resource exhaustion and
``flaky`` fails the first batch then answers (state is per process). ``refuse_start`` raises
at load and ``slow_init`` sleeps inside the load (a cold model load that outlasts a stop).
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path
from typing import Any

SOURCES = Path(__file__).resolve().parents[2] / "src" / "image_correction"


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SOURCES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


wire = _load("ocr_worker_wire")
_load("wait_limits")
core = _load("ocr_worker_core")
# Scripted device facts of a CUDA double: settings "fake_total_bytes" / "fake_free_bytes"
# (default: a board far larger than any test budget).
_FAKE_TOTAL_BYTES = 1 << 40


def _prepare_device(config: dict[str, Any]) -> dict[str, Any]:
    # The double has no torch and the test venv is not a reader venv: the production device
    # check is covered by its own tests; the report has the production shape.
    if config["device"] != "cuda":
        return {"device": config["device"], "cap_bytes": 0}
    total = int(config["settings"].get("fake_total_bytes", _FAKE_TOTAL_BYTES))
    free = int(config["settings"].get("fake_free_bytes", total))
    return {
        "device": "cuda:double",
        "cap_bytes": config["cap_bytes"],
        "total_bytes": total,
        "free_bytes": free,
    }


core.prepare_device = _prepare_device
core.check_runtime = lambda expected: {}
core.reset_peak = lambda config: None
core.check_peak = lambda config: None
_leaked = {"bytes": 0}
core.release_report = lambda config: {"allocator_bytes": _leaked["bytes"], "reserved_bytes": 0}


class FakeAdapter:
    def __init__(self, config: dict[str, Any]) -> None:
        self._mode = config["settings"]["mode"]
        if self._mode == "leak":
            _leaked["bytes"] = 4096
        self._batches = 0
        if self._mode == "refuse_start":
            raise core.WorkerFailure("setup_refused", "scripted")
        if self._mode == "slow_init":
            time.sleep(3600)  # only a kill ends it

    def report(self) -> dict[str, Any]:
        return {"allocated_bytes": 0}

    def run(self, images: list[Any]) -> list[dict[str, Any]]:
        self._batches += 1
        if self._mode == "hang":
            time.sleep(3600)
        if self._mode == "crash":
            os._exit(9)
        if self._mode == "fail" or (self._mode == "flaky" and self._batches == 1):
            raise RuntimeError("scripted failure")
        if self._mode == "oom":
            raise core.WorkerFailure("resource_unavailable", "scripted")
        return [{"size": list(image.size), "pid": os.getpid()} for image in images]

    def close(self) -> None:
        return None


if __name__ == "__main__":
    sys.exit(core.serve(FakeAdapter, sys.argv))
