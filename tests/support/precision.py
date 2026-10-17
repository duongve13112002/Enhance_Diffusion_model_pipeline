"""Labelled selector double and explicitly configured CPU test baselines."""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest


def labelled_owner_marker(policy: bool, entrypoint: str, generation: int = 1) -> dict[str, object]:
    """Synthetic wire marker for qualification doubles, never live startup evidence."""
    return {
        "schema_version": "torch-owned-cudnn-v1",
        "process_id": generation,
        "policy": policy,
        "owner_id": f"{generation:032x}",
        "entrypoint": entrypoint,
    }


def cuda_allocator_double(
    fractions: list[tuple[float, int]] | None = None,
    *,
    total: int = 8 << 30,
    allocated: int = 0,
) -> SimpleNamespace:
    """Labelled ``torch.cuda`` double for the B3 SDXL allocator cap (no device is touched)."""

    def set_fraction(value: float, index: int) -> None:
        if fractions is not None:
            fractions.append((value, index))

    return SimpleNamespace(
        OutOfMemoryError=MemoryError,
        empty_cache=lambda: None,
        memory_allocated=lambda _index: allocated,
        get_device_properties=lambda _index: SimpleNamespace(total_memory=total),
        set_per_process_memory_fraction=set_fraction,
    )


def precision_backends(enabled: bool = False) -> SimpleNamespace:
    """Model the declared selector surface without changing real Torch state."""
    return SimpleNamespace(
        fp32_precision="none",
        cuda=SimpleNamespace(
            matmul=SimpleNamespace(fp32_precision="none", allow_tf32=False),
        ),
        cudnn=SimpleNamespace(
            fp32_precision="none",
            allow_tf32=enabled,
            conv=SimpleNamespace(fp32_precision="tf32" if enabled else "none"),
            rnn=SimpleNamespace(fp32_precision="tf32" if enabled else "none"),
        ),
        mkldnn=SimpleNamespace(
            fp32_precision="none",
            matmul=SimpleNamespace(fp32_precision="none"),
            conv=SimpleNamespace(fp32_precision="none"),
            rnn=SimpleNamespace(fp32_precision="none"),
        ),
    )


@contextmanager
def configured_cudnn(torch: Any, enabled: bool) -> Iterator[None]:
    """Simulate an owned test process; never prove DEFAULT restoration with this harness."""
    import image_correction.resources as resources

    conv_before = torch.backends.cudnn.conv.fp32_precision
    rnn_before = torch.backends.cudnn.rnn.fp32_precision
    original = (conv_before, rnn_before) == ("tf32", "tf32")
    names = (
        "_TF32_OWNER",
        "_TF32_STARTED",
        "_TF32_POISONED",
        "_TF32_BASELINE",
        "_TF32_ACTIVE",
        "_TF32_TORCH",
        "_TF32_POLICY",
        "_TF32_USERS",
        "_TF32_LEASES",
    )
    saved = {name: getattr(resources, name) for name in names}
    resources._TF32_OWNER = None
    resources._TF32_STARTED = False
    resources._TF32_POISONED = False
    resources._TF32_BASELINE = None
    resources._TF32_ACTIVE = None
    resources._TF32_LEASES = set()
    resources._TF32_USERS = 0
    resources.initialize_owned_torch_precision((enabled,), "cli", torch=torch)
    try:
        yield
    finally:
        torch.backends.cudnn.allow_tf32 = original
        # The boolean cannot express an owned "ieee" selector (real Torch maps False to
        # "none"), so put the exact entry strings back; otherwise the restored owner of an
        # earlier in-process startup sees a drifted baseline in every later test.
        torch.backends.cudnn.conv.fp32_precision = conv_before
        torch.backends.cudnn.rnn.fp32_precision = rnn_before
        for name, value in saved.items():
            setattr(resources, name, value)


@contextmanager
def preserved_real_torch_precision() -> Iterator[None]:
    """Restore the process-wide selectors of the REAL Torch after code that writes them.

    A DINO backend load writes ``backends.cudnn.fp32_precision`` and the CUDA matmul
    selector; left behind, they make every later owned-precision baseline check in the same
    xdist worker refuse "non-neutral CUDA parents". Parents are restored before children
    because writing a parent resets its children.
    """
    import torch

    backends: Any = torch.backends  # the stubs omit the nested precision selectors
    targets = (
        (backends, "fp32_precision"),
        (backends.cudnn, "fp32_precision"),
        (backends.mkldnn, "fp32_precision"),
        (backends.cuda.matmul, "fp32_precision"),
        (backends.cudnn.conv, "fp32_precision"),
        (backends.cudnn.rnn, "fp32_precision"),
        (backends.mkldnn.matmul, "fp32_precision"),
        (backends.mkldnn.conv, "fp32_precision"),
        (backends.mkldnn.rnn, "fp32_precision"),
    )
    saved = [(owner, name, getattr(owner, name)) for owner, name in targets]
    try:
        yield
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)


def rebind_loaded_module_attributes(
    monkeypatch: pytest.MonkeyPatch, bindings: Mapping[str, tuple[Any, Any]]
) -> None:
    """Replace ``original`` by ``replacement`` for each name bound in a loaded module.

    Reads each module's namespace and never calls ``getattr``: Transformers installs
    ``*_fast`` alias modules whose ``__getattr__`` imports the real image-processor
    module, which needs torchvision (absent from the CPU CI profile) and is slow.
    """

    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for name, (original, replacement) in bindings.items():
            if namespace.get(name) is original:
                monkeypatch.setattr(module, name, replacement)
