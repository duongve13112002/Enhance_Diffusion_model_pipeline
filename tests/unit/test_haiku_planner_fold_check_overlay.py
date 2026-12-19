"""The opt-in Haiku-planner overlay with the fold check on (T-FOLD-ADOPT; decisions 569, 570).

The overlay is the only tracked place that selects ``edit_fold_check.mode: cross_check``: it loads
on the base of the measured arm, takes a non-default override of each new key, refuses a missing or
invalid value, and no committed profile, overlay or render lists it. CPU only; no ledger, no call.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_profile_yaml
from image_correction.vast_flow_profile import merge_overlay
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/haiku-planner-fold-check.example.yaml"
BASE = ROOT / "configs/evaluation/r3-gen-8gb.example.yaml"
PROBE_4_SHA256 = "e826c665a74e2e443a45bb00e00a73b7b2afd9670f91abe1d685baaa0f6bf579"


def overlay_raw() -> dict[str, Any]:
    loaded = load_profile_yaml(OVERLAY.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def composed() -> dict[str, Any]:
    base = load_profile_yaml(BASE.read_text(encoding="utf-8"))
    merge_overlay(base, overlay_raw())
    return copy.deepcopy(base)  # type: ignore[no-any-return]


def settings(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw)


def test_the_overlay_is_a_partial_document_that_cites_its_decisions_and_evidence() -> None:
    raw = overlay_raw()
    assert "schema_version" not in raw and "profile" not in raw
    text = OVERLAY.read_text(encoding="utf-8")
    for needle in ("569", "570", "FOLD_ORDER_CHECK_V03", PROBE_4_SHA256, "claude-haiku-5-5"):
        assert needle in text
    # YAML reads a bare ``off`` as false: the mode is quoted.
    assert raw["requirement_planner"]["edit_fold_check"] == {
        "mode": "cross_check",
        "timeout_seconds": 60.0,
    }


def test_the_composed_profile_loads_with_a_haiku_primary_planner_and_the_check_on() -> None:
    parsed = settings(composed())
    planner = parsed.requirement_planner
    assert planner is not None
    assert planner.edit_fold_check.mode == "cross_check"
    assert planner.edit_fold_check.timeout_seconds == 60.0
    assert planner.planner_provider_id == "claude"
    assert parsed.policy.allow_cloud is True
    claude = parsed.claude
    assert claude is not None and claude.enabled
    assert claude.model_id == "claude-haiku-5-5"
    assert claude.sdk_max_retries == 0
    assert claude.roles.planner_primary.enabled
    assert claude.roles.planner_primary.repair_attempts == 0
    assert not claude.escalation.enabled
    assert claude.ledger.path.endswith("call-ledger-haiku-planner-fold-check.sqlite3")


def test_the_window_is_its_own_and_is_not_one_of_the_pinned_windows() -> None:
    claude = settings(composed()).claude
    assert claude is not None
    ledger = claude.ledger
    assert ledger.path != "./runs/claude-provider/call-ledger.sqlite3"
    assert "planner-effort-ab" not in ledger.path and "fold-risks" not in ledger.path
    assert claude.evidence_directory.endswith("evidence-haiku-planner-fold-check")


def test_the_measured_thinking_text_stays_omitted_like_every_committed_profile() -> None:
    claude = settings(composed()).claude
    assert claude is not None
    assert claude.role_inference.planner.thinking_display == "omitted"
    assert claude.role_inference.planner.effort == "medium"
    assert claude.thinking_evidence.enabled is False


@pytest.mark.parametrize("timeout", [1.0, 12.5, 119.0])
def test_a_non_default_timeout_reaches_the_settings(timeout: float) -> None:
    raw = composed()
    raw["requirement_planner"]["edit_fold_check"]["timeout_seconds"] = timeout
    planner = settings(raw).requirement_planner
    assert planner is not None
    assert planner.edit_fold_check.timeout_seconds == timeout


def test_a_non_default_mode_in_the_overlay_turns_the_check_off_again() -> None:
    raw = composed()
    raw["requirement_planner"]["edit_fold_check"]["mode"] = "off"
    planner = settings(raw).requirement_planner
    assert planner is not None
    assert planner.edit_fold_check.mode == "off"


def test_a_non_default_window_reaches_the_ledger() -> None:
    raw = composed()
    raw["claude"]["ledger"].update(
        path="./runs/claude-provider/call-ledger-other-window.sqlite3",
        max_successful_calls=24,
        role_limits={"planner": 24, "audit": 24, "verification": 24, "reader": 0},
    )
    ledger = settings(raw).claude.ledger  # type: ignore[union-attr]
    assert ledger.path.endswith("call-ledger-other-window.sqlite3")
    assert ledger.max_successful_calls == 24


@pytest.mark.parametrize("key", ["mode", "timeout_seconds"])
def test_a_missing_leaf_is_refused_not_defaulted(key: str) -> None:
    raw = composed()
    del raw["requirement_planner"]["edit_fold_check"][key]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        settings(raw)


@pytest.mark.parametrize(
    "block",
    [
        {"mode": "on", "timeout_seconds": 60.0},
        {"mode": False, "timeout_seconds": 60.0},
        {"mode": "cross_check", "timeout_seconds": 0},
        {"mode": "cross_check", "timeout_seconds": -1.0},
        {"mode": "cross_check", "timeout_seconds": math.inf},
        {"mode": "cross_check", "timeout_seconds": "60"},
        {"mode": "cross_check", "timeout_seconds": 60.0, "extra": 1},
    ],
)
def test_an_invalid_value_is_refused(block: dict[str, Any]) -> None:
    raw = composed()
    raw["requirement_planner"]["edit_fold_check"] = block
    with pytest.raises(ValidationError):
        settings(raw)


def test_a_check_timeout_not_below_the_planner_deadline_is_refused() -> None:
    raw = composed()
    raw["requirement_planner"]["edit_fold_check"]["timeout_seconds"] = raw["requirement_planner"][
        "request_timeout_seconds"
    ]
    with pytest.raises(ValidationError, match="smaller than"):
        settings(raw)


def test_the_overlay_without_its_claude_block_is_refused() -> None:
    raw = composed()
    raw["claude"]["enabled"] = False
    with pytest.raises(ValidationError):
        settings(raw)


def test_no_cloud_permission_is_refused() -> None:
    raw = composed()
    raw["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError):
        settings(raw)


VAST_OVERLAY = ROOT / "configs/overlays/vast-fold-check-cross-check.yaml"


def profile_files() -> list[Path]:
    # The two sanctioned selectors: this overlay and the render-flag overlay of the L40S flows.
    # Tracked files only: "committed" is what git lists, never an ignored local profile.
    return [
        path
        for path in tracked_configs(ROOT, "*.yaml")
        if not path.name.endswith(".local.yaml") and path not in {OVERLAY, VAST_OVERLAY}
    ]


def test_no_other_committed_file_selects_cross_check() -> None:
    seen = 0
    for path in profile_files():
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            continue
        block = (raw.get("requirement_planner") or {}).get("edit_fold_check")
        if block is None:
            continue
        seen += 1
        assert block["mode"] == "off", path.relative_to(ROOT)
    assert seen >= 21


def test_the_laptop_and_h200_profiles_stay_off() -> None:
    for name in ("dev.yaml", "linux-h200.yaml", "evaluation/r3-gen-8gb.example.yaml"):
        raw = yaml.safe_load((ROOT / "configs" / name).read_text(encoding="utf-8"))
        assert raw["requirement_planner"]["edit_fold_check"]["mode"] == "off", name


def test_no_render_or_script_lists_the_overlay_by_default() -> None:
    needle = "haiku-planner-fold-check"
    spec = (ROOT / "configs/vast/flow-profiles.json").read_text(encoding="utf-8")
    assert needle not in spec
    for path in (ROOT / "scripts").rglob("*"):
        if path.is_file() and path.suffix in {".py", ".sh", ".json"}:
            assert needle not in path.read_text(encoding="utf-8", errors="ignore"), path.name
