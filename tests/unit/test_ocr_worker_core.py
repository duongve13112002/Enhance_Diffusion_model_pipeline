"""Worker-side checks that need no torch: init validation, runtime pins, image decoding."""

from __future__ import annotations

import base64
import importlib.util
import io
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

SOURCES = Path(__file__).resolve().parents[2] / "src" / "image_correction"


@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> Any:
    modules: dict[str, Any] = {}
    for name in ("ocr_worker_wire", "ocr_worker_core"):
        spec = importlib.util.spec_from_file_location(name, SOURCES / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        modules[name] = module
    return modules["ocr_worker_core"]


def init(**changes: Any) -> dict[str, Any]:
    config: dict[str, Any] = {
        "reader": "surya",
        "device": "cpu",
        "gpu_id": None,
        "dtype": "float32",
        "attention": "eager",
        "weights": ["/w"],
        "cap_bytes": 0,
        "reserve_bytes": 0,
        "cpu_threads": 2,
        "runtime": [],
        "settings": {},
    }
    config.update(changes)
    return config


def test_valid_cpu_and_cuda_inits_pass(core: Any) -> None:
    core.check_init(init())
    core.check_init(init(device="cuda", gpu_id=1, cap_bytes=10))


@pytest.mark.parametrize(
    "changes",
    [
        {"device": "tpu"},
        {"device": "cuda", "gpu_id": None, "cap_bytes": 10},
        {"device": "cuda", "gpu_id": 0, "cap_bytes": 0},
        {"device": "cpu", "gpu_id": 0},
        {"cpu_threads": 0},
        {"cap_bytes": -1},
        {"cap_bytes": True},
        {"weights": "w"},
        {"weights": [1]},
        {"runtime": "x"},
        {"settings": []},
    ],
)
def test_invalid_init_is_setup_refused(core: Any, changes: dict[str, Any]) -> None:
    with pytest.raises(core.WorkerFailure) as caught:
        core.check_init(init(**changes))
    assert caught.value.code == "setup_refused"


def test_unknown_or_missing_init_keys_are_refused(core: Any) -> None:
    extra = init()
    extra["surprise"] = 1
    with pytest.raises(core.WorkerFailure):
        core.check_init(extra)
    short = init()
    del short["dtype"]
    with pytest.raises(core.WorkerFailure):
        core.check_init(short)


def test_runtime_pins_must_match_the_installed_release(core: Any) -> None:
    import importlib.metadata as metadata

    installed = metadata.version("pillow")
    assert core.check_runtime([["pillow", installed]]) == {"pillow": installed}
    # A local build label (``+cu130``) names the build, not the release.
    assert core.check_runtime([["pillow", installed.split("+")[0]]])
    with pytest.raises(core.WorkerFailure) as caught:
        core.check_runtime([["pillow", "0.0.1"]])
    assert caught.value.code == "runtime_incompatible"
    with pytest.raises(core.WorkerFailure) as caught:
        core.check_runtime([["definitely-not-installed-package", "1"]])
    assert caught.value.code == "runtime_incompatible"
    with pytest.raises(core.WorkerFailure) as caught:
        core.check_runtime([["pillow"]])
    assert caught.value.code == "setup_refused"


def png_item(index: int, size: tuple[int, int], mode: str = "RGB") -> dict[str, Any]:
    buffer = io.BytesIO()
    Image.new(mode, size, (1, 2, 3) if mode == "RGB" else 0).save(buffer, format="PNG")
    return {
        "index": index,
        "size": list(size),
        "png": base64.b64encode(buffer.getvalue()).decode("ascii"),
    }


def test_decode_images_returns_rgb_images_in_order(core: Any) -> None:
    images = core.decode_images([png_item(0, (4, 3)), png_item(1, (2, 2), "L")])
    assert [(image.size, image.mode) for image in images] == [((4, 3), "RGB"), ((2, 2), "RGB")]


@pytest.mark.parametrize(
    "build",
    [
        lambda: [],
        lambda: "x",
        lambda: [png_item(1, (2, 2))],
        lambda: [{**png_item(0, (2, 2)), "extra": 1}],
        lambda: [{**png_item(0, (2, 2)), "size": [3, 2]}],
        lambda: [{**png_item(0, (2, 2)), "png": "###"}],
        lambda: [{**png_item(0, (2, 2)), "png": base64.b64encode(b"nope").decode()}],
        lambda: [{**png_item(0, (2, 2)), "png": 5}],
    ],
)
def test_invalid_run_items_are_reader_failures(core: Any, build: Any) -> None:
    with pytest.raises(core.WorkerFailure) as caught:
        core.decode_images(build())
    assert caught.value.code == "reader_failed"


def test_failure_codes_map_without_leaking_messages(core: Any) -> None:
    assert (
        core._failure_code(core.WorkerFailure("device_unavailable", "secret path"))
        == "device_unavailable"
    )
    assert core._failure_code(MemoryError()) == "resource_unavailable"
    assert core._failure_code(RuntimeError("secret path")) == "reader_failed"
    with pytest.raises(ValueError):
        core.WorkerFailure("made_up_code")


def test_cpu_device_helpers_need_no_torch(core: Any) -> None:
    config = init()
    core.reset_peak(config)
    core.check_peak(config)
    assert core.release_report(config) == {"allocator_bytes": 0, "reserved_bytes": 0}


def _fake_cuda_torch(*, allocated_before_clear: int, with_clear: bool = True) -> Any:
    """Labelled test double of the torch calls ``release_report`` makes; not live inference."""
    state: dict[str, Any] = {"allocated": allocated_before_clear, "calls": []}

    def clear() -> None:
        state["calls"].append("clear_cublas_workspaces")
        state["allocated"] = 0

    cuda = SimpleNamespace(
        synchronize=lambda gpu: state["calls"].append("synchronize"),
        empty_cache=lambda: state["calls"].append("empty_cache"),
        memory_allocated=lambda gpu: state["allocated"],
        memory_reserved=lambda gpu: 0,
    )
    private = (
        SimpleNamespace(_cuda_clearCublasWorkspaces=clear) if with_clear else SimpleNamespace()
    )
    return SimpleNamespace(cuda=cuda, _C=private), state


def test_cuda_release_report_clears_the_cublas_workspace_before_measuring(
    core: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, state = _fake_cuda_torch(allocated_before_clear=33554432)
    monkeypatch.setitem(sys.modules, "torch", fake)
    report = core.release_report(init(device="cuda", gpu_id=0, cap_bytes=1))
    assert report == {"allocator_bytes": 0, "reserved_bytes": 0}
    assert state["calls"] == ["synchronize", "clear_cublas_workspaces", "empty_cache"]


def test_cuda_release_report_still_reports_a_real_leak(
    core: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, _state = _fake_cuda_torch(allocated_before_clear=5, with_clear=False)
    monkeypatch.setitem(sys.modules, "torch", fake)
    report = core.release_report(init(device="cuda", gpu_id=0, cap_bytes=1))
    assert report["allocator_bytes"] == 5


def _fake_libc(monkeypatch: pytest.MonkeyPatch, result: int, calls: list[tuple[int, ...]]) -> None:
    import ctypes
    import signal

    def prctl(*args: int) -> int:
        calls.append(args)
        return result

    libc = SimpleNamespace(prctl=prctl)
    monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: libc)
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)


def test_die_with_parent_arms_the_parent_death_signal_on_linux(
    core: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[int, ...]] = []
    _fake_libc(monkeypatch, 0, calls)
    monkeypatch.setattr(core, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(core.os, "getppid", lambda: 4242)
    core.die_with_parent(4242)
    assert calls == [(1, 9, 0, 0, 0)]  # PR_SET_PDEATHSIG, SIGKILL


@pytest.mark.parametrize(("result", "parent"), [(-1, 4242), (0, 1)])
def test_die_with_parent_refuses_a_failed_prctl_or_an_already_gone_parent(
    core: Any, monkeypatch: pytest.MonkeyPatch, result: int, parent: int
) -> None:
    _fake_libc(monkeypatch, result, [])
    monkeypatch.setattr(core, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(core.os, "getppid", lambda: parent)
    with pytest.raises(core.WorkerFailure) as caught:
        core.die_with_parent(4242)
    assert caught.value.code == "setup_refused"


def test_die_with_parent_is_left_to_the_job_object_off_linux(
    core: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("libc must not be touched off Linux")

    monkeypatch.setattr(ctypes, "CDLL", refuse)
    monkeypatch.setattr(core, "sys", SimpleNamespace(platform="win32"))
    core.die_with_parent(1)
