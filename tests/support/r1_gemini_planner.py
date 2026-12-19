"""Explicit Gemini-primary variant of the local-first R1 example for CPU protocol tests."""

from pathlib import Path
from typing import Any

from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_profile_yaml,
    resolve_runtime_settings,
)


def gemini_primary_example(root: Path) -> dict[str, Any]:
    base = root / "configs/r1-gemini-planner-e2e.example.yaml"
    overlay = root / "configs/overlays/r1-gemini-primary.example.yaml"
    raw: dict[str, Any] = load_profile_yaml(base.read_text(encoding="utf-8"))
    changes = load_profile_yaml(overlay.read_text(encoding="utf-8"))
    assert set(changes) == {"requirement_planner", "vlm_backends", "vlm_role_backends"}
    for section, values in changes.items():
        raw[section].update(values)
    return raw


def resolved_gemini_example(root: Path) -> ResolvedRuntimeSettings:
    settings = RuntimeSettings.model_validate(gemini_primary_example(root))
    return resolve_runtime_settings(settings, root)
