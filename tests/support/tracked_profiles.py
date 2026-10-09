"""Tracked example profiles that intentionally refuse validation (test-only registry).

Profile sweeps skip these files; ``tests/unit/test_noncomposable_profiles.py`` proves each
one still refuses for its recorded reason, so an entry cannot hide an unrelated breakage.
The registry is empty since R3-VAST-READY a2: the SGLang Qwen-Image-2.1 example, its last
entry, now carries the runtime-specific prompt contract derived from SGLang source.
"""

from __future__ import annotations

# Project-relative POSIX path -> the validation message the profile must keep producing.
NONCOMPOSABLE_TRACKED_PROFILES: dict[str, str] = {}

# The exact Pydantic error location of each registered refusal; it must be the only error.
NONCOMPOSABLE_ERROR_LOCATIONS: dict[str, tuple[str, ...]] = {}


def is_noncomposable(path: str) -> bool:
    """Whether a project-relative or absolute profile path is a registered refusal."""

    normalized = path.replace("\\", "/")
    return any(
        normalized == name or normalized.endswith("/" + name)
        for name in NONCOMPOSABLE_TRACKED_PROFILES
    )
