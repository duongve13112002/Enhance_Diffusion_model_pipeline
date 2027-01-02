"""Decision 540: every committed Claude profile carries the 16384 output cap, and it is affordable.

The cap is also the worst-case output a call reserves against the USD guard, so doubling it from
8192 doubles every reserve; the monthly credit and the even-daily share must still cover it.
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.claude_settings import (
    CLAUDE_CALL_ROLES,
    CLAUDE_EDIT_PLANNING_ROLES,
    CLAUDE_MARK_INVENTORY_ROLE,
    ClaudeUsdBudget,
)
from image_correction.claude_usd_budget import ClaudeUsdCall, attempt_worst_case, price_for
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
NEW_CAP = 16384
PLANNER_AB_OVERLAY = ROOT / "configs/overlays/planner-effort-ab.example.yaml"
# The byte-pinned decision-412 arm overlay kept 8192 under decision 540; decision 543 re-pinned it
# to the same cap, so the whole committed set is uniform.
ARM_OVERLAY = "configs/overlays/claude-haiku-primary-arm.example.yaml"
# A 31-day month is the shortest share of the credit the even-daily pacing allows per day.
DAYS_IN_LONGEST_MONTH = 31


def claude_blocks() -> dict[str, dict[str, Any]]:
    """Relative path -> the top-level ``claude`` mapping of each committed profile or overlay."""

    paths = {*tracked_configs(ROOT, "*.yaml"), PLANNER_AB_OVERLAY}
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(paths):
        if path.name.endswith(".local.yaml"):
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = document.get("claude") if isinstance(document, dict) else None
        if isinstance(block, dict) and "max_output_tokens" in block:
            found[path.relative_to(ROOT).as_posix()] = block
    return found


def test_the_committed_claude_blocks_are_the_expected_set() -> None:
    names = set(claude_blocks())
    assert {
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/claude-vlm.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/overlays/planner-effort-ab.example.yaml",
    } <= names
    assert ARM_OVERLAY in names


def test_every_committed_claude_block_has_the_new_cap_including_the_pinned_arm_overlay() -> None:
    caps = {name: block["max_output_tokens"] for name, block in claude_blocks().items()}
    assert caps == dict.fromkeys(caps, NEW_CAP)


def test_a_full_profile_names_every_role_row_explicitly() -> None:
    for name, block in claude_blocks().items():
        if name.startswith("configs/overlays/"):
            continue  # overlays are partial; the merged profile is validated where they are used
        # One row per call role (decision 540); the set follows the settings model, so a role
        # added there (sam_concept, reader) fails here until the profile names its row. The
        # mark_inventory row comes with its grant, which no committed profile has (1214).
        expected = set(CLAUDE_CALL_ROLES) - {CLAUDE_MARK_INVENTORY_ROLE}
        assert set(block["role_inference"]) == expected, name
        for role, row in block["role_inference"].items():
            if role in CLAUDE_EDIT_PLANNING_ROLES and row is None:
                # Decision 1214: an explicit null states that this edit role is off.
                assert block["escalation"]["roles"][role] is None, (name, role)
                continue
            assert set(row) == {
                "thinking_mode",
                "thinking_budget_tokens",
                "thinking_display",
                "effort",
            }


@pytest.mark.parametrize(
    "name",
    [
        name
        for name, block in claude_blocks().items()
        if not name.startswith("configs/overlays/")
        and block.get("escalation", {}).get("budget", {}).get("usd")
    ],
)
def test_the_doubled_reserve_fits_the_credit_and_the_daily_share(name: str) -> None:
    block = claude_blocks()[name]
    usd = ClaudeUsdBudget.model_validate(block["escalation"]["budget"]["usd"])
    attempts = 1 + int(block["sdk_max_retries"])
    for model_id in usd.prices_usd_per_mtok:
        call = ClaudeUsdCall(model_id, 1, block["max_output_tokens"], True, attempts)
        # Input tokens are tiny next to 16384 output tokens at the dearer output price; one input
        # token keeps the call valid, and the reserve is the output side the cap controls.
        reserve = attempt_worst_case(price_for(usd, model_id), call) * attempts
        for month, credit in usd.monthly_credit_usd.items():
            if not credit:
                continue  # $0 or no cap: the guard refuses or counts without a reserve to fit
            share = Fraction(str(credit)) / DAYS_IN_LONGEST_MONTH
            assert reserve <= share, (name, month, model_id)
