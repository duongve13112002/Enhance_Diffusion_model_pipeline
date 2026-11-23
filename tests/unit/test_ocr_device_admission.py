"""OCR worker device admission (B2 F-S4): the front re-decides with the shared functions.

The reader worker has no ``image_correction`` and keeps a stdlib copy of the rule
(``ocr_worker_core.device_admits``); the property below pins it to ``allocator_fraction``
plus ``admit_free``, and the front check refuses whatever the shared rule refuses.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.ocr_contracts import OcrError
from image_correction.ocr_supervisor import check_worker_device
from image_correction.resource_admission import AdmissionError, admit_free, allocator_fraction

SOURCES = Path(__file__).resolve().parents[2] / "src" / "image_correction"


def _worker_core() -> Any:
    """Load the worker modules as the reader venv does (top-level names, no package)."""
    saved = {
        name: sys.modules.get(name)
        for name in ("ocr_worker_wire", "wait_limits", "ocr_worker_core")
    }
    try:
        for name in saved:
            spec = importlib.util.spec_from_file_location(name, SOURCES / f"{name}.py")
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        return sys.modules["ocr_worker_core"]
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


device_admits = _worker_core().device_admits
GIB = 1 << 30
CONFIG = {"device": "cuda", "gpu_id": 0, "cap_bytes": 5 * GIB, "reserve_bytes": GIB}
REPORT = {"device": "cuda:0 x", "cap_bytes": 5 * GIB, "total_bytes": 8 * GIB, "free_bytes": 7 * GIB}


def _shared(cap: int, reserve: int, free: int, total: int) -> bool:
    try:
        allocator_fraction(cap, reserve, total, device_total_bytes=total)
        return admit_free(cap, reserve, free)
    except AdmissionError:
        return False


@given(
    cap=st.integers(1, 64),
    reserve=st.integers(0, 16),
    free=st.integers(0, 80),
    total=st.integers(0, 80),
)
def test_the_worker_rule_equals_the_shared_functions(
    cap: int, reserve: int, free: int, total: int
) -> None:
    assert device_admits(cap, reserve, free, total) == _shared(cap, reserve, free, total)


def test_a_cpu_worker_is_not_checked() -> None:
    check_worker_device({"device": "cpu", "cap_bytes": 0}, {**CONFIG, "device": "cpu"}, None)


def test_an_admissible_report_passes_with_or_without_a_host_total() -> None:
    check_worker_device(REPORT, CONFIG, None)
    check_worker_device(REPORT, CONFIG, 8 * GIB)
    check_worker_device(REPORT, CONFIG, 8 * GIB - 1)  # a conservative host total is fine


@pytest.mark.parametrize(
    "changes",
    [
        {"total_bytes": None},
        {"free_bytes": None},
        {"cap_bytes": None},
        {"total_bytes": 8.0 * GIB},
        {"free_bytes": True},
        {"free_bytes": -1},
        {"cap_bytes": 5 * GIB + 1},  # not the cap the front configured
    ],
)
def test_a_malformed_report_is_a_protocol_error(changes: dict[str, Any]) -> None:
    report = {**REPORT, **changes}
    with pytest.raises(OcrError) as caught:
        check_worker_device(report, CONFIG, None)
    assert caught.value.code == "worker_protocol_error"


@pytest.mark.parametrize(
    "changes, host_total",
    [
        ({"free_bytes": 6 * GIB - 1}, None),
        ({"total_bytes": 6 * GIB - 1, "free_bytes": 6 * GIB - 1}, None),
        ({}, 8 * GIB + 1),
    ],
)
def test_an_inadmissible_device_is_refused(changes: dict[str, Any], host_total: int | None) -> None:
    with pytest.raises(OcrError) as caught:
        check_worker_device({**REPORT, **changes}, CONFIG, host_total)
    assert caught.value.code == "resource_unavailable"
