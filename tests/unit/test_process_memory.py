"""Fail-closed process memory facts for warm-pool budget proofs (R3 POLICY (b))."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.process_memory import (
    ProcessMemoryError,
    cuda_memory_facts,
    process_resident_bytes,
)


def test_linux_statm_is_resident_pages_times_page_size() -> None:
    assert (
        process_resident_bytes(
            platform="linux", read_statm=lambda: "100 25 3 0 0 0 0", page_size=4096
        )
        == 25 * 4096
    )


@pytest.mark.parametrize("statm", ["", "7", "7 x", "7 -3", "7 0", "7 1.5"])
def test_malformed_or_zero_statm_is_refused(statm: str) -> None:
    with pytest.raises(ProcessMemoryError):
        process_resident_bytes(platform="linux", read_statm=lambda: statm, page_size=4096)


def test_unreadable_counter_is_a_memory_error_not_an_os_error() -> None:
    def broken() -> str:
        raise OSError("no proc")

    with pytest.raises(ProcessMemoryError):
        process_resident_bytes(platform="linux", read_statm=broken, page_size=4096)


def test_unsupported_platform_is_refused() -> None:
    with pytest.raises(ProcessMemoryError, match="not queryable"):
        process_resident_bytes(platform="darwin")


@pytest.mark.skipif(sys.platform not in {"win32", "linux"}, reason="supported platforms only")
def test_the_running_platform_reports_a_positive_size() -> None:
    assert process_resident_bytes() > 0


def _torch(reserved: Any = 10, info: Any = (5, 20)) -> SimpleNamespace:
    def mem_get_info(_: int) -> Any:
        if isinstance(info, Exception):
            raise info
        return info

    return SimpleNamespace(
        cuda=SimpleNamespace(memory_reserved=lambda _: reserved, mem_get_info=mem_get_info)
    )


def test_cpu_device_has_no_cuda_facts() -> None:
    assert cuda_memory_facts(_torch(), "cpu") is None


def test_cuda_facts_are_reserved_free_total() -> None:
    assert cuda_memory_facts(_torch(), "cuda:1") == (10, 5, 20)


@pytest.mark.parametrize("device", ["cuda", "cuda:", "cuda:x", "cuda:-1", "mps", ""])
def test_a_device_that_is_not_a_cuda_index_is_refused(device: str) -> None:
    with pytest.raises(ProcessMemoryError, match="CUDA index"):
        cuda_memory_facts(_torch(), device)


@pytest.mark.parametrize(
    "torch",
    [
        _torch(reserved=-1),
        _torch(info=(30, 20)),
        _torch(info=(-1, 20)),
        _torch(info=RuntimeError("x")),
    ],
)
def test_invalid_or_failing_cuda_queries_are_refused(torch: SimpleNamespace) -> None:
    with pytest.raises(ProcessMemoryError):
        cuda_memory_facts(torch, "cuda:0")
