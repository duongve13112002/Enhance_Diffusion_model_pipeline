"""Labelled test double for the GPU preflight gate (R3-GPU-PREFLIGHT, decision 337(2)).

Tests of an entry point's own behaviour after the gate use ``preflight_gate_passes``; the gate
itself is proved with the real function in ``test_gpu_preflight_entry_points.py``. The double
is never reported as a live preflight.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest

from image_correction import gpu_preflight

DOUBLE_PROFILE = "configs/preflight/test-double.yaml"


def preflight_gate_passes(
    monkeypatch: pytest.MonkeyPatch, *modules: ModuleType
) -> list[tuple[Any, ...]]:
    """Make the gate pass; return the (profile, binding) pairs it was called with."""

    calls: list[tuple[Any, ...]] = []

    def passes(project_root: Any, profile: Any, binding: Any, **_: Any) -> None:
        calls.append((profile, binding))

    monkeypatch.setattr(gpu_preflight, "enforce_preflight", passes)
    for module in modules:
        if hasattr(module, "enforce_preflight"):
            monkeypatch.setattr(module, "enforce_preflight", passes)
    return calls
