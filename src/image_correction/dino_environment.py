"""Process-owned cache/temp environment, installed before lazy library imports."""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .dino_artifacts import dino_paths
from .dino_settings import DinoSettings


@contextmanager
def dino_environment(settings: DinoSettings, root: Path) -> Iterator[None]:
    _, cache, temp = dino_paths(settings, root)
    cache.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    # Library-defined environment names/subcache identities, not deployment defaults.
    values = {
        "TEMP": str(temp),
        "TMP": str(temp),
        "TMPDIR": str(temp),
        "HF_HOME": str(cache / "huggingface"),
        "HF_HUB_CACHE": str(cache / "huggingface/hub"),
        "HF_XET_CACHE": str(cache / "huggingface/xet"),
        "TORCH_HOME": str(cache / "torch"),
        "XDG_CACHE_HOME": str(cache / "xdg"),
        "CUDA_CACHE_PATH": str(cache / "cuda"),
        "TRITON_CACHE_DIR": str(cache / "triton"),
        "TORCHINDUCTOR_CACHE_DIR": str(cache / "inductor"),
        "TORCH_EXTENSIONS_DIR": str(cache / "extensions"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    previous = {key: os.environ.get(key) for key in values}
    previous_temp, previous_bytecode = tempfile.tempdir, sys.dont_write_bytecode
    try:
        os.environ.update(values)
        tempfile.tempdir = str(temp)
        sys.dont_write_bytecode = True
        yield
    finally:
        tempfile.tempdir, sys.dont_write_bytecode = previous_temp, previous_bytecode
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
