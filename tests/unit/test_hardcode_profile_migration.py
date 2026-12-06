"""Only the explicit worker cadence may explain these current identity changes."""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields
from pathlib import Path

import pytest

from image_correction.config import load_runtime_settings
from image_correction.editor_process import EditorProcessConfig
from image_correction.reviewed_authorizations import _canonical_json
from tests.config_factories import make_editor_process_config
from tests.support.audit_a1_history import retired_a1_payload
from tests.support.hardcode_profile_history import without_worker_memory_poll
from tests.support.profile_identity_history import pre_candidate_check_profile_payload
from tests.support.qualification_migration import without_store_transfer_reader
from tests.support.repin_638 import pre_638, repin_row
from tests.unit.test_editor_process import FixtureProcess
from tests.unit.test_vlm_provider_neutral import (
    composition,
    historical_composition_payload,
    restore_historical_h200_concept_retrieval,
)

ROOT = Path(__file__).resolve().parents[2]
ROWS = json.loads(
    (ROOT / "tests/fixtures/hardcode_profile_identity.json").read_text(encoding="utf-8")
)
_A1_IDENTITIES = json.loads(
    (ROOT / "tests/fixtures/audit_a1_profile_identity.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["key"])
def test_only_the_explicit_worker_cadence_changes_the_profile_pin(row: dict[str, str]) -> None:
    key = row["key"]
    if row["table"] == "EXPECTED_PROFILE_DIGESTS":
        table = "profiles"
        settings = load_runtime_settings(key, ROOT).settings
        current = pre_candidate_check_profile_payload(settings, key)
    else:
        table = "compositions"
        current = historical_composition_payload(key, composition(key))
    # Decision 638: the A1 table pins the eba0ce82 tree; the listed moves alone rebuild it.
    assert hashlib.sha256(_canonical_json(current)).hexdigest() == repin_row("a1", key)["new"]
    branch = pre_638(current, "a1", key)
    assert (
        hashlib.sha256(_canonical_json(branch)).hexdigest() == _A1_IDENTITIES[table][key]["current"]
    )
    historical = restore_historical_h200_concept_retrieval(
        key, without_store_transfer_reader(retired_a1_payload(branch))
    )
    encoded = json.dumps(
        historical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    assert hashlib.sha256(encoded).hexdigest() == row["new"]
    payload = without_worker_memory_poll(historical)
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    assert hashlib.sha256(encoded).hexdigest() == row["old"]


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
