"""Required top-level RuntimeSettings keys for hand-built test payloads.

``RuntimeSettings`` has no source default for ``service_profile``, ``scaling`` or ``signals``
(cd343b60, decisions 315/457). A test that assembles a payload key by key takes these three
blocks from the committed dev profile, so a later required key moves one place.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

_DEV_PROFILE = Path(__file__).resolve().parents[2] / "configs" / "dev.yaml"
REQUIRED_SERVICE_KEYS = ("service_profile", "scaling", "signals")


def required_service_keys() -> dict[str, Any]:
    """Return a deep copy of the dev profile's ``service_profile``, ``scaling``, ``signals``."""

    raw = yaml.safe_load(_DEV_PROFILE.read_text(encoding="utf-8"))
    return {key: copy.deepcopy(raw[key]) for key in REQUIRED_SERVICE_KEYS}
