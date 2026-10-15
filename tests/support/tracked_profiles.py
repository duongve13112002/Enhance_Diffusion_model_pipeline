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


# Tracked YAML under configs/ that is not a runtime service profile, so runtime-profile sweeps
# skip it. Project-relative POSIX path -> why. ``test_knowledge_curator_import.py`` proves each
# entry still loads as the file kind named here, so an entry cannot hide a broken profile.
NON_RUNTIME_TRACKED_PROFILES: dict[str, str] = {
    "configs/knowledge-curator-import.example.yaml": (
        "curator import profile for knowledge_curator_cli (R-230 licence allowlist, PIN settings)"
    ),
}


def is_non_runtime(path: str) -> bool:
    """Whether a project-relative or absolute path is a registered non-runtime profile."""

    normalized = path.replace("\\", "/")
    return any(
        normalized == name or normalized.endswith("/" + name)
        for name in NON_RUNTIME_TRACKED_PROFILES
    )


def is_noncomposable(path: str) -> bool:
    """Whether a project-relative or absolute profile path is a registered refusal."""

    normalized = path.replace("\\", "/")
    return any(
        normalized == name or normalized.endswith("/" + name)
        for name in NONCOMPOSABLE_TRACKED_PROFILES
    )
