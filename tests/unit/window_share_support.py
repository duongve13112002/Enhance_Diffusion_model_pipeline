"""Shared profile builders of the window-share tests and their spawned race worker.

A separate module without test-module imports: a spawned process has no loaded runtime profile,
which some fixture modules need at import.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError, ClaudeCallLedger
from image_correction.claude_settings import (
    CLAUDE_NAMED_PRIMARY_ROLES,
    CLAUDE_ROLES,
    ClaudeSettings,
)
from tests.unit.claude_fixtures import USD_CALL, paths

SHARE = "webui-typed"
GRANT = "named_primary_roles"


def demand_of(claude: dict[str, Any]) -> dict[str, int]:
    """One call of every role the raw profile enables, none of the others."""

    config = ClaudeSettings.model_validate(claude)
    named = config.escalation.named_primary_roles
    assert named is not None
    return {
        **{role: int(config.roles.allows(role)) for role in CLAUDE_ROLES},
        **{role: int(named.grants(role)) for role in CLAUDE_NAMED_PRIMARY_ROLES},
    }


def shared(
    claude: dict[str, Any],
    max_calls: int = 5,
    *,
    share_id: str = SHARE,
    policy: str = "admit_in_share",
) -> dict[str, Any]:
    """``claude`` with a window share, the policy and the edit quote the policy needs."""

    raw = copy.deepcopy(claude)
    raw["escalation"][GRANT]["edit_call_demand"] = demand_of(claude)
    raw["escalation"][GRANT]["unregistered_prompts"] = policy
    raw["ledger"]["window_share"] = {"share_id": share_id, "max_calls": max_calls}
    return raw


def opened(root: Path, raw: dict[str, Any]) -> tuple[ClaudeSettings, ClaudeCallLedger]:
    config = ClaudeSettings.model_validate(raw)
    return config, ClaudeCallLedger(paths(root), config.ledger)


def race(root: str, worker: int, calls: int, raw: dict[str, Any]) -> int:
    """One process: reserve ``calls`` planner calls of the profile; return how many got in."""

    config, ledger = opened(Path(root), raw)
    usd = config.escalation.budget.usd
    admitted = 0
    for index in range(calls):
        try:
            ledger.reserve(f"w{worker}-{index}", "a" * 64, "planner", usd, USD_CALL)
        except ClaudeBudgetExhaustedError:
            continue
        admitted += 1
    return admitted
