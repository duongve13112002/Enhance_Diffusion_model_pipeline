"""Labelled selector double and explicitly configured CPU test baselines."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any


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
    """Supply a test-owned cuDNN baseline; production scope never writes it.

    This harness configures legacy state, not a proof of DEFAULT restoration.
    Pristine/inherited behavior is checked only in isolated fresh processes.
    """
    original = torch.backends.cudnn.allow_tf32
    torch.backends.cudnn.allow_tf32 = enabled
    try:
        yield
    finally:
        torch.backends.cudnn.allow_tf32 = original
