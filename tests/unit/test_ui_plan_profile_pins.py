"""Current CPU profile identities and a two-leaf reversal to batch 458b7a83."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import load_runtime_settings, runtime_settings_identity_payload
from tests.unit.test_call_limit_null import STACKS
from tests.unit.test_vlm_provider_neutral import COMPOSITIONS, composition

ROOT = Path(__file__).resolve().parents[2]
PINS = json.loads((ROOT / "tests/fixtures/ui_plan_config_pins.json").read_bytes())


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@pytest.mark.parametrize(
    ("group", "name"),
    [(group, name) for group, pins in PINS.items() for name in pins],
)
def test_two_verdict_caps_move_only_the_current_profile_identity(group: str, name: str) -> None:
    if group == "profiles":
        settings = load_runtime_settings(name, ROOT).settings
    elif group == "stacks":
        settings = STACKS[name]()
    else:
        settings = composition(name)
    payload = runtime_settings_identity_payload(settings)
    # This table pins the profile identities before trusted entity-span rows were deployed.
    assert payload["generation_pipeline"]["retrieval"].pop("entity_span_rows") is True
    prior, current = PINS[group][name]
    assert _digest(payload) == current
    admission = payload["generation_pipeline"]["admission"]
    assert admission.pop("verdict_reason_characters") == 1024
    assert admission.pop("verdict_rows_bytes") == 131_072
    assert _digest(payload) == prior != current


def test_the_pins_cover_the_current_stacks_and_compositions() -> None:
    assert set(PINS["stacks"]) == set(STACKS)
    assert set(PINS["compositions"]) == set(COMPOSITIONS)
