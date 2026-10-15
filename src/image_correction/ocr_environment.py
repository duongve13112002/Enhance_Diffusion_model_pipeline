"""Allowlisted environment and interpreter for one OCR reader worker child.

A reader worker is a separate process in its own virtual environment. It is started with
an environment built from nothing: the few system variables a platform needs, plus cache,
temp, home and offline switches that all point below the project root. Nothing ambient is
inherited, so no proxy, token, user cache or GPU-visibility remapping can reach a library
that would otherwise download or write outside the project.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from .ocr_contracts import OcrError
from .resource_envelope import ResourceAdmissionError, validate_managed_cuda_environment

# Protocol-bound: the process variables each platform family needs to start Python and the
# CUDA driver at all. Everything else in the parent environment is dropped.
_WINDOWS_PASSTHROUGH: Final = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
)
_POSIX_SYSTEM_PATH: Final = "/usr/bin:/bin"
# Library-defined: a loopback discard port so a surya S3 download can only be refused.
_UNROUTABLE_S3: Final = "http://127.0.0.1:9"


def venv_python(venv: Path, *, os_name: str | None = None) -> Path:
    """The interpreter of a reader venv; the venv must exist and hold a ``pyvenv.cfg``."""
    name = os.name if os_name is None else os_name
    interpreter = venv / ("Scripts/python.exe" if name == "nt" else "bin/python")
    if not (venv / "pyvenv.cfg").is_file() or not interpreter.is_file():
        raise OcrError("setup_refused")
    return interpreter


def child_environment(
    *,
    venv: Path,
    cache: Path,
    temp: Path,
    cuda: bool,
    cpu_threads: int,
    base: Mapping[str, str],
    os_name: str | None = None,
) -> dict[str, str]:
    """Build the complete child environment; ``base`` is only read for the allowlist."""
    name = os.name if os_name is None else os_name
    if cuda:
        try:
            validate_managed_cuda_environment(base)
        except ResourceAdmissionError:
            raise OcrError("resource_unavailable") from None
    windows = name == "nt"
    scripts = venv / ("Scripts" if windows else "bin")
    home = cache / "home"
    environment: dict[str, str] = {}
    if windows:
        for key in _WINDOWS_PASSTHROUGH:
            if key in base:
                environment[key] = base[key]
        root = base.get("SYSTEMROOT", "")
        system_path = os.pathsep.join(
            filter(None, [str(Path(root) / "System32") if root else "", root])
        )
    else:
        system_path = _POSIX_SYSTEM_PATH
    environment["PATH"] = os.pathsep.join(filter(None, [str(scripts), system_path]))
    environment.update(
        {
            "TEMP": str(temp),
            "TMP": str(temp),
            "TMPDIR": str(temp),
            "HOME": str(home),
            "USERPROFILE": str(home),
            "APPDATA": str(home / "AppData/Roaming"),
            "LOCALAPPDATA": str(home / "AppData/Local"),
            "XDG_CACHE_HOME": str(cache / "xdg"),
            "XDG_CONFIG_HOME": str(cache / "xdg-config"),
            "XDG_DATA_HOME": str(cache / "xdg-data"),
            "HF_HOME": str(cache / "huggingface"),
            "HF_HUB_CACHE": str(cache / "huggingface/hub"),
            "HF_XET_CACHE": str(cache / "huggingface/xet"),
            "TORCH_HOME": str(cache / "torch"),
            "CUDA_CACHE_PATH": str(cache / "cuda"),
            "TRITON_CACHE_DIR": str(cache / "triton"),
            "TORCHINDUCTOR_CACHE_DIR": str(cache / "inductor"),
            "TORCH_EXTENSIONS_DIR": str(cache / "extensions"),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "DO_NOT_TRACK": "1",
            "S3_BASE_URL": _UNROUTABLE_S3,
            "NO_PROXY": "*",
            "no_proxy": "*",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "OMP_NUM_THREADS": str(cpu_threads),
            "MKL_NUM_THREADS": str(cpu_threads),
        }
    )
    if cuda:
        environment["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
    else:
        # A CPU profile must not touch a GPU even when the library would find one.
        environment["CUDA_VISIBLE_DEVICES"] = ""
    return environment
