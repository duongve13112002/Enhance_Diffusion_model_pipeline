"""Only the explicit worker cadence may explain these current identity changes."""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields
from pathlib import Path

import pytest

from image_correction.config import load_runtime_settings, runtime_settings_identity_payload
from image_correction.editor_process import EditorProcessConfig
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.config_factories import make_editor_process_config
from tests.support.hardcode_profile_history import without_worker_memory_poll
from tests.unit.test_editor_process import FixtureProcess
from tests.unit.test_vlm_provider_neutral import composition

ROOT = Path(__file__).resolve().parents[2]
ROWS = json.loads((ROOT / "tests/fixtures/hardcode_profile_identity.json").read_text())


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["key"])
def test_only_the_explicit_worker_cadence_changes_the_profile_pin(row: dict[str, str]) -> None:
    settings = (
        load_runtime_settings(row["key"], ROOT).settings
        if row["table"] == "EXPECTED_PROFILE_DIGESTS"
        else composition(row["key"])
    )
    payload = without_worker_memory_poll(runtime_settings_identity_payload(settings))
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    assert hashlib.sha256(encoded).hexdigest() == row["old"]
    resolved = type("Resolved", (), {"settings": settings})()
    assert runtime_config_sha256(resolved) == row["new"]


def test_worker_memory_poll_is_consumed_and_required(project_tmp: Path) -> None:
    original = FixtureProcess(project_tmp).config
    arguments = {
        field.name: getattr(original, field.name)
        for field in fields(original)
        if field.name != "memory_poll_seconds"
    }
    changed = make_editor_process_config(**arguments, memory_poll_seconds=0.037)
    assert changed.memory_poll_seconds == 0.037
    with pytest.raises(TypeError):
        EditorProcessConfig(**arguments)
    for invalid in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            make_editor_process_config(**arguments, memory_poll_seconds=invalid)
