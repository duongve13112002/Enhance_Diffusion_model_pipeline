"""Labelled selector double and explicitly configured CPU test baselines."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any


def labelled_owner_marker(policy: bool, entrypoint: str, generation: int = 1) -> dict[str, object]:
    """Synthetic wire marker for qualification doubles, never live startup evidence."""
    return {
        "schema_version": "torch-owned-cudnn-v1",
        "process_id": generation,
        "policy": policy,
        "owner_id": f"{generation:032x}",
        "entrypoint": entrypoint,
    }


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

    original = (
        torch.backends.cudnn.conv.fp32_precision,
        torch.backends.cudnn.rnn.fp32_precision,
    ) == ("tf32", "tf32")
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
        for name, value in saved.items():
            setattr(resources, name, value)
