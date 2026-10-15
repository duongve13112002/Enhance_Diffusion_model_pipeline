"""Child interpreter lookup and the allowlisted environment of an OCR worker."""

from __future__ import annotations

from pathlib import Path

import pytest

from image_correction import ocr_environment as env_module
from image_correction.ocr_contracts import OcrError
from image_correction.ocr_environment import child_environment, venv_python
from image_correction.resource_envelope import ResourceAdmissionError

AMBIENT = {
    "SYSTEMROOT": "C:/Windows",
    "WINDIR": "C:/Windows",
    "PATH": "C:/Users/me/tools",
    "HF_TOKEN": "secret-token",
    "HTTP_PROXY": "http://proxy",
    "HTTPS_PROXY": "http://proxy",
    "PYTHONPATH": "C:/elsewhere",
    "PYTHONHOME": "C:/elsewhere",
    "CUDA_VISIBLE_DEVICES": "1",
    "TORCH_DEVICE": "cuda",
    "DETECTOR_MODEL_CHECKPOINT": "s3://x",
    "USERPROFILE": "C:/Users/me",
    "HF_HOME": "C:/Users/me/.cache/huggingface",
    "ANTHROPIC_API_KEY": "key",
}


def make(venv: Path, **overrides: object) -> dict[str, str]:
    options: dict[str, object] = {
        "venv": venv,
        "cache": venv.parent / "cache",
        "temp": venv.parent / "temp",
        "cuda": False,
        "cpu_threads": 3,
        "base": AMBIENT,
        "os_name": "nt",
    }
    options.update(overrides)
    return child_environment(**options)  # type: ignore[arg-type]


def test_venv_python_needs_pyvenv_cfg_and_the_interpreter(tmp_path: Path) -> None:
    venv = tmp_path / "v"
    (venv / "Scripts").mkdir(parents=True)
    with pytest.raises(OcrError) as caught:
        venv_python(venv, os_name="nt")
    assert caught.value.code == "setup_refused"
    (venv / "pyvenv.cfg").write_text("home = x", encoding="utf-8")
    with pytest.raises(OcrError):
        venv_python(venv, os_name="nt")
    (venv / "Scripts" / "python.exe").write_bytes(b"")
    assert venv_python(venv, os_name="nt") == venv / "Scripts" / "python.exe"
    with pytest.raises(OcrError):
        venv_python(venv, os_name="posix")
    (venv / "bin").mkdir()
    (venv / "bin" / "python").write_bytes(b"")
    assert venv_python(venv, os_name="posix") == venv / "bin" / "python"


def test_nothing_ambient_is_inherited(tmp_path: Path) -> None:
    environment = make(tmp_path / "v")
    for leaked in (
        "HF_TOKEN",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "PYTHONPATH",
        "PYTHONHOME",
        "TORCH_DEVICE",
        "DETECTOR_MODEL_CHECKPOINT",
        "ANTHROPIC_API_KEY",
    ):
        assert leaked not in environment
    assert environment["SYSTEMROOT"] == "C:/Windows"
    assert "C:/Users/me/tools" not in environment["PATH"]
    assert environment["PATH"].startswith(str(tmp_path / "v" / "Scripts"))


def test_every_writable_location_is_below_the_project_directories(tmp_path: Path) -> None:
    environment = make(tmp_path / "v")
    cache, temp = str(tmp_path / "cache"), str(tmp_path / "temp")
    for key in ("TEMP", "TMP", "TMPDIR"):
        assert environment[key] == temp
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "HF_HOME",
        "HF_HUB_CACHE",
        "HF_XET_CACHE",
        "TORCH_HOME",
        "CUDA_CACHE_PATH",
        "TRITON_CACHE_DIR",
        "TORCHINDUCTOR_CACHE_DIR",
        "TORCH_EXTENSIONS_DIR",
    ):
        assert environment[key].startswith(cache), key


def test_libraries_are_forced_offline_and_unable_to_download(tmp_path: Path) -> None:
    environment = make(tmp_path / "v")
    assert environment["HF_HUB_OFFLINE"] == "1" and environment["TRANSFORMERS_OFFLINE"] == "1"
    assert environment["S3_BASE_URL"].startswith("http://127.0.0.1:")
    assert environment["NO_PROXY"] == "*"
    assert environment["PYTHONNOUSERSITE"] == "1"


def test_cpu_hides_every_gpu_and_cuda_orders_by_bus(tmp_path: Path) -> None:
    assert make(tmp_path / "v")["CUDA_VISIBLE_DEVICES"] == ""
    managed = {**AMBIENT}
    managed.pop("CUDA_VISIBLE_DEVICES")
    gpu = make(tmp_path / "v", cuda=True, base=managed)
    assert "CUDA_VISIBLE_DEVICES" not in gpu and gpu["CUDA_DEVICE_ORDER"] == "PCI_BUS_ID"


def test_thread_counts_are_the_profile_value(tmp_path: Path) -> None:
    assert make(tmp_path / "v", cpu_threads=7)["OMP_NUM_THREADS"] == "7"
    assert make(tmp_path / "v", cpu_threads=2)["MKL_NUM_THREADS"] == "2"


def test_a_remapped_gpu_environment_is_refused_for_cuda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: object) -> None:
        raise ResourceAdmissionError("remapped")

    monkeypatch.setattr(env_module, "validate_managed_cuda_environment", refuse)
    with pytest.raises(OcrError) as caught:
        make(tmp_path / "v", cuda=True)
    assert caught.value.code == "resource_unavailable"


def test_posix_environment_uses_a_fixed_system_path(tmp_path: Path) -> None:
    environment = make(tmp_path / "v", os_name="posix")
    assert environment["PATH"] == f"{tmp_path / 'v' / 'bin'}{__import__('os').pathsep}/usr/bin:/bin"
    assert "SYSTEMROOT" not in environment
