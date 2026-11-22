"""Bootstrap acquisition budgets for artifact tests, read from the committed dev profile.

Every artifact bootstrap needs the ``model_setup`` budgets the profile declares (no source
default exists). Tests take the values from ``configs/dev.yaml`` instead of restating them,
so one profile edit moves every caller.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

_DEV_PROFILE = Path(__file__).resolve().parents[2] / "configs" / "dev.yaml"

# model_setup key -> keyword of the bootstrap functions and ArtifactBootstrapper.
_KEYWORDS = {
    "bootstrap_stale_lock_seconds": "stale_lock_seconds",
    "bootstrap_lock_timeout_seconds": "lock_timeout_seconds",
    "bootstrap_lock_poll_seconds": "lock_poll_seconds",
    "bootstrap_max_extracted_bytes": "max_extracted_bytes",
}


def committed_model_setup() -> dict[str, Any]:
    """Return a copy of the dev profile's ``model_setup`` block."""

    return dict(yaml.safe_load(_DEV_PROFILE.read_text(encoding="utf-8"))["model_setup"])


def bootstrap_budgets() -> dict[str, Any]:
    """Return the four acquisition budgets as bootstrap keyword arguments."""

    setup = committed_model_setup()
    return {keyword: setup[key] for key, keyword in _KEYWORDS.items()}
