"""Decision 1011: only exact archived overlay texts may resolve to reviewed role bindings."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml
from hypothesis import example, given
from hypothesis import strategies as st

from image_correction import config

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "tests/fixtures/vlm_windows_pre_1011"
ACTIVE = ROOT / "configs/overlays"
FROZEN = tuple(sorted(ARCHIVE.glob("*.yaml")))


def test_window_map_covers_exactly_the_archived_fragments() -> None:
    pins = config._PINNED_ROLE_OVERLAYS
    assert len(FROZEN) == len(pins) == 7
    for path in FROZEN:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        name, target = pins[digest]
        assert path.name == name
        assert hashlib.sha256((ACTIVE / name).read_bytes()).hexdigest() == target


@pytest.mark.parametrize("path", FROZEN, ids=lambda path: path.name)
def test_frozen_overlay_reads_as_the_migrated_fragment_without_rewriting(path: Path) -> None:
    old = path.read_bytes()
    new = (ACTIVE / path.name).read_bytes()
    assert old != new
    migrated = config.load_profile_yaml(old.decode())
    assert migrated == yaml.load(new.decode(), Loader=config.UniqueKeySafeLoader)
    assert path.read_bytes() == old
    # Only the role shape and disabled fallback switches may change. Preserve the window,
    # priced limits, model identity, prompts, attestation listings and grants.
    historical = yaml.load(old.decode(), Loader=config.UniqueKeySafeLoader)
    for doc in (historical, migrated):
        doc.pop("vlm_role_backends", None)
        doc.pop("vlm_backends", None)
        planner = doc.get("requirement_planner", {})
        if "chain" in planner:
            assert planner.pop("chain") == [{"member": "claude"}]
            planner["local_attempts"] = None
        claude = doc.get("claude", {})
        if "planner_fallback" in claude.get("roles", {}):
            assert claude["roles"].pop("planner_fallback") == {"enabled": False}
        # Decision 1083 added this required count after the window was archived: one re-ask in the
        # generation window, none in the edit window (a named-edit slot).
        reasks = claude.get("roles", {}).get("planner_primary", {})
        expected = 1 if path.name == "c11-haiku-laptop-gen.example.yaml" else 0
        assert reasks.pop("max_fresh_attempts_after_safety_block", expected) == expected
        # These keys became required after the windows were archived; only null (off) is allowed:
        # the store settings of 66d1d0f5 and the part instruction of c3a7bb24.
        for section, key in (
            ("knowledge", "image_vectors"),
            ("knowledge", "reference_selection"),
            ("generation_pipeline", "part_instruction"),
        ):
            assert doc.get(section, {}).pop(key, None) is None
        window = claude.get("escalation", {})
        # Decision 1087 added this required policy after the windows were archived; both refuse.
        if "named_primary_roles" in window:
            grant = window["named_primary_roles"]
            assert grant.pop("unregistered_prompts", "refuse") == "refuse"
        for trigger in window.pop("triggers", {}).values():
            assert trigger["enabled"] is False
        roles = window.get("roles", {})
        for key in set(roles) - {"count", "merged_vlm_primary"}:
            assert roles.pop(key) == {"enabled": False}
        if not roles:
            window.pop("roles", None)
    assert migrated == historical


@given(st.sampled_from(FROZEN), st.text(min_size=1, max_size=16))
@example(FROZEN[0], " ")
def test_a_changed_input_never_selects_a_frozen_window(path: Path, suffix: str) -> None:
    changed = path.read_bytes().decode() + suffix
    assert config._pinned_role_overlay(changed) == changed


@pytest.mark.parametrize("missing", [True, False])
def test_a_missing_or_replaced_target_refuses_the_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    overlay = FROZEN[0]
    monkeypatch.setattr(config, "__file__", str(tmp_path / "src/image_correction/config.py"))
    directory = tmp_path / "configs/overlays"
    directory.mkdir(parents=True)
    if not missing:
        (directory / overlay.name).write_bytes((ACTIVE / overlay.name).read_bytes() + b"\n")
    with pytest.raises(yaml.YAMLError, match="vlm_backend_legacy_shape"):
        config.load_profile_yaml(overlay.read_bytes().decode())
