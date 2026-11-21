"""Decision 638: stale evidence stays stale; its identity is unchanged and every guard refuses."""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from image_correction.wp8_contracts import C2Settings
from image_correction.wp8_evaluation import WP8EvaluationError
from image_correction.wp8_grounding import GroundingError, evaluate_gate
from tests.unit.test_wp8_evaluation import (
    prepare,
    wp8_root,  # noqa: F401
    write_settings,
)
from tests.unit.test_wp8_grounding import PLACEMENT_NOT_PERMITTED, case

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "tests/fixtures/stale_evidence_638.json"
REGISTRY: dict[str, Any] = json.loads(PATH.read_text(encoding="utf-8"))
ENTRY_KEYS = {
    "id",
    "family",
    "artifact",
    "identity",
    "running",
    "running_identity",
    "status",
    "moved_by_commit",
    "moved_by_decision",
    "reason",
    "guards",
    "refusal_code",
}
ENTRIES = {entry["id"]: entry for entry in REGISTRY["entries"]}


def _resolve(dotted: str) -> Any:
    module, _, name = dotted.rpartition(".")
    return getattr(importlib.import_module(module), name)


def _exact(code: str) -> str:
    # Anchored: the whole message is the code, never a loose substring.
    return f"^{re.escape(code)}$"


def test_the_registry_shape_is_closed_and_every_entry_is_explained() -> None:
    raw = PATH.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw
    assert set(REGISTRY) == {"schema", "decision", "note", "entries"}
    assert REGISTRY["schema"] == "stale-evidence/1" and REGISTRY["decision"] == "638"
    assert len(ENTRIES) == len(REGISTRY["entries"]) >= 1
    for entry in REGISTRY["entries"]:
        assert set(entry) == ENTRY_KEYS, entry["id"]
        assert entry["status"] == "stale"
        assert re.fullmatch(r"[0-9a-f]{8,40}", entry["moved_by_commit"]), entry["id"]
        assert entry["reason"].strip() and entry["refusal_code"].strip() and entry["guards"]


@pytest.mark.parametrize("entry", REGISTRY["entries"], ids=lambda entry: entry["id"])
def test_the_stale_identity_is_unchanged_and_differs_from_the_running_one(
    entry: dict[str, Any],
) -> None:
    # Nothing was regenerated or edited: the stale artifact still names its recorded identity.
    assert _resolve(entry["artifact"]) == entry["identity"]
    assert _resolve(entry["running"]) == entry["running_identity"] != entry["identity"]
    for guard in entry["guards"]:
        assert callable(_resolve(guard)), guard


def test_the_grounding_gate_refuses_the_stale_accepted_c2() -> None:
    entry = ENTRIES["qualification-c2-accepted-v09"]
    accepted = C2Settings(
        disposition="accepted",
        accepted_revision=entry["identity"],
        initial_placement_policy="review_required",
    )
    wp8_grounding = importlib.import_module("image_correction.wp8_grounding")
    with pytest.raises(GroundingError, match=_exact(entry["refusal_code"])):
        evaluate_gate(
            accepted,
            [case(codes=(PLACEMENT_NOT_PERMITTED,))],
            expected_case_ids=["C02"],
            code_revision=wp8_grounding.c2_code_revision(),
        )


def test_the_run_freeze_refuses_the_stale_accepted_c2(wp8_root: Path) -> None:  # noqa: F811
    entry = ENTRIES["qualification-c2-accepted-v09"]
    write_settings(wp8_root, blocked_c2=False)
    with pytest.raises(WP8EvaluationError, match=_exact(entry["refusal_code"])):
        prepare(wp8_root)
