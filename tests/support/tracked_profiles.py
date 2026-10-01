"""Tracked example profiles that intentionally refuse validation (test-only registry).

Profile sweeps skip these files; ``tests/unit/test_noncomposable_profiles.py`` proves each
one still refuses for its recorded reason, so an entry cannot hide an unrelated breakage.
"""

from __future__ import annotations

# Project-relative POSIX path -> the validation message the profile must keep producing.
NONCOMPOSABLE_TRACKED_PROFILES: dict[str, str] = {
    # P3 (N047): SGLang's Qwen prompt/position algorithm is unqualified, so its example
    # declares ``qwen_prompt_contract: null`` and refuses until a mapping is qualified.
    "configs/external-sglang-qwen-image-2-1.example.yaml": (
        "Qwen Images Edit route requires its explicit prompt contract"
    ),
}

# The exact Pydantic error location of each registered refusal; it must be the only error.
NONCOMPOSABLE_ERROR_LOCATIONS: dict[str, tuple[str, ...]] = {
    "configs/external-sglang-qwen-image-2-1.example.yaml": ("editor", "openai_images"),
}


def is_noncomposable(path: str) -> bool:
    """Whether a project-relative or absolute profile path is a registered refusal."""

    normalized = path.replace("\\", "/")
    return any(
        normalized == name or normalized.endswith("/" + name)
        for name in NONCOMPOSABLE_TRACKED_PROFILES
    )
