"""Decision 638: the one re-pin of the A1/A2 branch-tree pins, explained move by move."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import load_runtime_settings, runtime_settings_identity_payload
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.support.profile_identity_history import pre_candidate_check_profile_payload
from tests.support.repin_638 import (
    FIXTURE,
    pre_638,
    pre_638_authorization,
    pre_638_stack,
    repin_row,
)
from tests.unit.test_vlm_provider_neutral import composition, historical_composition_payload

ROOT = Path(__file__).resolve().parents[2]
ROWS = FIXTURE["rows"]


def _sha(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _settings(key: str):
    return (
        load_runtime_settings(key, ROOT).settings
        if key.startswith("configs/")
        else composition(key)
    )


@pytest.mark.parametrize("row", ROWS, ids=lambda row: f"{row['target']}:{row['key']}")
def test_the_listed_moves_alone_reproduce_the_branch_pin(row: dict[str, Any]) -> None:
    settings = _settings(row["key"])
    resolved = type("Resolved", (), {"settings": settings})()
    assert runtime_config_sha256(resolved) == _sha(runtime_settings_identity_payload(settings))
    current = (
        pre_candidate_check_profile_payload(settings, row["key"])
        if row["key"].startswith("configs/")
        else historical_composition_payload(row["key"], settings)
    )
    assert _sha(current) == row["new"]
    before = copy.deepcopy(current)
    restored = pre_638(current, row["target"], row["key"])
    assert current == before, "pre_638 must not mutate its input"
    assert _sha(restored) == row["old"] != row["new"]
    # Every witness value is load-bearing: perturbing one breaks the reproduction.
    for name in row["restore"]:
        perturbed = copy.deepcopy(FIXTURE)
        perturbed["restore"][name]["value"] = {"perturbed": name}
        assert _sha(pre_638(current, row["target"], row["key"], perturbed)) != row["old"], name


def test_every_move_names_its_commit_and_reason_and_is_used() -> None:
    commits = FIXTURE["commits"]
    assert FIXTURE["decision"] == "638"
    assert all(item["subject"] and item["decision"] for item in commits.values())
    for entry in [*FIXTURE["strip"], *FIXTURE["restore"].values()]:
        assert entry["commit"] in commits and entry["reason"].strip(), entry
    restored = {name for row in ROWS for name in row["restore"]}
    assert restored == set(FIXTURE["restore"])
    assert all(row["strip_count"] > 0 for row in ROWS)
    assert len({(row["target"], row["key"]) for row in ROWS}) == len(ROWS) == 26


def test_every_stack_row_names_a_listed_witness_and_the_frozen_a1_pin() -> None:
    a1 = json.loads(
        (ROOT / "tests/fixtures/audit_a1_profile_identity.json").read_text(encoding="utf-8")
    )["stacks"]
    assert all(item["path"] in FIXTURE["restore"] for item in FIXTURE["stack_restore"])
    keys = {(row["stack"], row["variant"]) for row in FIXTURE["stacks"]}
    assert len(keys) == len(FIXTURE["stacks"]) == 19
    for row in FIXTURE["stacks"]:
        assert row["strip_count"] > 0 and row["old"] != row["new"], row
        if row["variant"] == "granted":
            # The granted dump is the one audit_a1_profile_identity.json froze.
            assert row["old"] == a1[row["stack"]]["current"], row["stack"]


def test_the_authorization_witness_deletes_exactly_its_typed_leaves() -> None:
    both = {"support_request": {"sam_max_candidates": 32, "capabilities": {"x": 1}}}
    both["support_request"]["capabilities"]["reference_manifest_required"] = False
    assert pre_638_authorization(json.dumps(both).encode()) == (
        b'{"support_request":{"capabilities":{"x":1}}}'
    )
    for leaf in (0, None, "false"):
        wrong = copy.deepcopy(both)
        wrong["support_request"]["capabilities"]["reference_manifest_required"] = leaf
        with pytest.raises(ValueError, match="not its witness"):
            pre_638_authorization(json.dumps(wrong).encode())
    absent = copy.deepcopy(both)
    del absent["support_request"]["sam_max_candidates"]
    with pytest.raises(ValueError, match="not its witness"):
        pre_638_authorization(json.dumps(absent).encode())
    assert all(item["commit"] in FIXTURE["commits"] for item in FIXTURE["authorization_strip"])


def _ordered_document(after: str | None) -> dict[str, Any]:
    return {
        "strip": [{"pattern": "a.gone"}],
        "stacks": [{"stack": "s", "variant": "v", "keep": [], "strip_count": 1}],
        "stack_restore": [{"path": "a.x", "after": after}],
        "restore": {"a.x": {"value": [1]}},
    }


def test_a_stack_restore_lands_right_after_its_anchor_and_refuses_a_broken_one() -> None:
    dump = {"a": {"k1": 0, "gone": 2, "k2": 0}, "b": 1}
    restored = pre_638_stack(dump, "s", "v", _ordered_document("k1"))
    assert list(restored["a"].items()) == [("k1", 0), ("x", [1]), ("k2", 0)]
    assert list(restored) == ["a", "b"] and "gone" in dump["a"]
    assert list(pre_638_stack(dump, "s", "v", _ordered_document(None))["a"]) == ["x", "k1", "k2"]
    with pytest.raises(ValueError, match="anchor is absent"):
        pre_638_stack({"a": {"gone": 2, "k2": 0}}, "s", "v", _ordered_document("k1"))
    with pytest.raises(ValueError, match="still present"):
        pre_638_stack({"a": {"k1": 0, "gone": 2, "x": 5}}, "s", "v", _ordered_document("k1"))
    with pytest.raises(ValueError, match="strip count"):
        pre_638_stack({"a": {"k1": 0}}, "s", "v", _ordered_document("k1"))
    with pytest.raises(ValueError, match="no single"):
        pre_638_stack(dump, "s", "other", _ordered_document("k1"))
    ordered = _ordered_document("k1")
    ordered["restore"]["a.x"]["value"] = [{"covers": [1], "term": "t"}]
    ordered["stack_restore"][0]["item_order"] = ["term", "covers"]
    element = pre_638_stack(dump, "s", "v", ordered)["a"]["x"][0]
    assert list(element) == ["term", "covers"]
    ordered["stack_restore"][0]["item_order"] = ["term"]
    with pytest.raises(ValueError, match="item_order does not fit"):
        pre_638_stack(dump, "s", "v", ordered)


def test_refuses_an_unknown_row_a_wrong_strip_count_and_a_foreign_keep() -> None:
    row = repin_row("a2", "configs/dev.yaml")
    current = runtime_settings_identity_payload(_settings(row["key"]))
    with pytest.raises(ValueError, match="no single"):
        pre_638(current, "a3", row["key"])
    miscounted = copy.deepcopy(FIXTURE)
    repin_row("a2", row["key"], miscounted)["strip_count"] += 1
    with pytest.raises(ValueError, match="strip count"):
        pre_638(current, "a2", row["key"], miscounted)
    foreign = copy.deepcopy(FIXTURE)
    repin_row("a2", row["key"], foreign)["keep"] = ["editor.local.no_such_leaf"]
    with pytest.raises(ValueError, match="keep names no stripped leaf"):
        pre_638(current, "a2", row["key"], foreign)
    # A payload that already carries a retired key is refused, never silently overwritten.
    stale = pre_638(current, "a2", row["key"])
    with pytest.raises(ValueError, match="strip count"):
        pre_638(stale, "a2", row["key"])
    carrying = copy.deepcopy(current)
    carrying["count_verification"]["sam"]["concept_copy_max_distance"] = 1
    with pytest.raises(ValueError, match="still present"):
        pre_638(carrying, "a2", row["key"])
