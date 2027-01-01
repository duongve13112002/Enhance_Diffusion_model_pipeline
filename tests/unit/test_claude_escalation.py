"""Decision 236 Claude Haiku 5.5 escalation: settings, ledger, counting, triggers and hooks.

CPU only. Every Claude client is a labelled in-process double (``FakeClient``) and every
local VLM is a scripted double; no network, credential file or provider call happens,
and nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from typing import Any

import anthropic
import httpx2
import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeEscalationTicket, ClaudeHttp200Error
from image_correction.claude_escalation import (
    ClaudeEscalationController,
    escalation_call_id,
)
from image_correction.claude_settings import (
    CLAUDE_RUNTIME_REVISION,
    ClaudeEscalationSettings,
    ClaudeSettings,
)
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
)
from image_correction.verification_contracts import (
    VerificationEscalation,
    VerificationProvenance,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.call_waits import wait_for_call
from tests.unit.claude_fixtures import (
    ROOT,
    USD_CALL,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    client,
    escalation_budget,
    message,
    paths,
    profile,
    reserve_evaluation,
    with_price_row,
)
from tests.unit.claude_fixtures import (
    request as _request,
)
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

ROLES = ("count",)
BUDGET = escalation_budget(max_calls_per_job=3, max_calls_per_day=20, max_api_errors=20)
# The retired decision-236 overlay (a tombstone file now) carried this switch; it is the shape a
# profile written before decision 1011 still has and that must be refused at load.
RETIRED_FALLBACK_FRAGMENT: dict[str, Any] = {
    "policy": {"allow_cloud": True},
    "claude": {
        "enabled": True,
        "escalation": {"enabled": True, "triggers": {"per_request": {"enabled": True}}},
    },
}
REQUEST = httpx2.Request("POST", "https://example.invalid/v1/messages")
PLAN_JOB = "job-plan"


def planner_service(controller: None, qwen: ScriptedProvider):
    """The single-backend planner service over ``qwen`` (decision 1011: no escalation hook).

    ``controller`` stays a positional argument only so older call sites keep their shape; a
    planner service has no second provider, so anything but ``None`` is refused.
    """

    assert controller is None, "the planner has no escalation path (decision 1011)"
    return make_requirement_planner_service(
        qwen=qwen,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    )


def plain(*, allow_cloud: bool = True, job: str | None = PLAN_JOB) -> Any:
    """The planner fixture prompt without its enhanced part, so a full reply is trusted.

    The job id differs from the request id ``planner-1``.
    """

    return invocation(allow_cloud=allow_cloud).model_copy(
        update={"enhanced_prompt": None, "escalation_job_id": job}
    )


def dropped_negation_payload() -> str:
    payload = json.loads(valid_payload())
    payload["coverage_complete"] = False
    payload["requirements"] = [
        item for item in payload["requirements"] if item["kind"] != "negative"
    ]
    return json.dumps(payload)


def escalation_raw(
    *,
    roles: tuple[str, ...] = ROLES,
    **budget: int,
) -> dict[str, Any]:
    """The test Claude profile with every evaluation role off and escalation on."""

    raw = profile()
    for switch in raw["roles"].values():
        switch["enabled"] = False
    block = raw["escalation"]
    block["enabled"] = True
    for name, switch in block["roles"].items():
        if switch is None:
            continue
        switch["enabled"] = name in roles
    block["budget"].update(budget)
    return raw


def escalation_settings(**kwargs: Any) -> ClaudeSettings:
    return ClaudeSettings.model_validate(escalation_raw(**kwargs))


class Clock:
    """Injected wall clock for the rolling 24 h window."""

    def __init__(self, now: float = 2_000_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def ledger_at(root: Path, clock: Clock | None = None, **ledger: Any) -> ClaudeCallLedger:
    raw = escalation_raw()
    raw["ledger"].update(ledger)
    return ClaudeCallLedger(
        paths(root), ClaudeSettings.model_validate(raw).ledger, clock=clock or Clock()
    )


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def request(**kwargs: Any) -> Any:
    """The shared stage request, defaulting to an escalation role that still exists."""

    kwargs.setdefault("role", "count")
    return _request(**kwargs)


def reserve(store: ClaudeCallLedger, call_id: str, job: str = "job-1", role: str = "count"):
    return store.reserve_escalation(
        call_id,
        digest(call_id),
        role,
        job,
        BUDGET,  # type: ignore[arg-type]
        USD_CALL,
    )


def settle(
    store: ClaudeCallLedger, slot: Any, state: str, trigger: str = "primary_count_route"
) -> None:
    if state != "cancelled":
        store.dispatch(slot)
    store.settle(slot, state, {"escalation_trigger": trigger})  # type: ignore[arg-type]


class ScriptedClaude(FakeClient):
    """Labelled Claude Messages double: replies or raises in order, never opens HTTP."""

    def __init__(self, *steps: Any) -> None:
        super().__init__()
        self.steps = deque(steps)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        step = self.steps.popleft()
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, (int, float)):
            await asyncio.sleep(step)
            raise AssertionError("the deadline should have cancelled this call")
        return step


def controller_for(
    root: Path, *steps: Any, configured: ClaudeSettings | None = None
) -> tuple[ClaudeEscalationController, ClaudeCallLedger, FakeFactory]:
    transport, store, factory = client(
        root, configured=configured or escalation_settings(), fake=ScriptedClaude(*steps)
    )
    return ClaudeEscalationController(transport, store, allow_cloud=True), store, factory


def outcomes(store: ClaudeCallLedger) -> list[tuple[str, str, int]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT job_id, role, failed FROM claude_escalation_outcomes ORDER BY seq"
        ).fetchall()


def set_leaf(value: dict[str, Any], key: str, item: Any) -> None:
    *parents, leaf = key.split(".")
    for part in parents:
        value = value[part]
    value[leaf] = item


def read_leaf(value: Any, key: str) -> Any:
    for part in key.split("."):
        value = value[part]
    return value


def merged(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, item in overlay.items():
        if isinstance(item, dict) and isinstance(result.get(key), dict):
            result[key] = merged(result[key], item)
        else:
            result[key] = copy.deepcopy(item)
    return result


def base_profile(profile_name: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / f"configs/{profile_name}.yaml").read_text(encoding="utf-8"))


def overlaid(profile_name: str) -> dict[str, Any]:
    return merged(base_profile(profile_name), RETIRED_FALLBACK_FRAGMENT)


# Configuration: every leaf has an override and a refusal (or is refusal-only by design).

VALUE_ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    # Decision 314(1): the per-job cap and API-error stop are required configuration with no
    # source ceiling, so the overrides sit above the former 3/20 clamps.
    "budget.max_calls_per_job": (7, (0, -1, True, "3", 3.0)),
    # Decision 296a: the host share is bounded by the configured per-key ceiling (25 in the
    # profile); decision 312c: the ceiling itself is required configuration, at least the share.
    "budget.max_calls_per_day": (12, (2, 26)),
    "budget.max_calls_per_key_per_day": (60, (0, -1, 14, True, "25", 25.0)),
    "budget.max_api_errors": (35, (0, -1, True, "5", 5.0)),
    # Decision 242 review records: a relative child of runs/, never outside the project.
    "disagreement_directory": (
        "./runs/escalation-review",
        ("", "runs", "data/review", "../runs/review", "/runs/review", "C:/runs/review", 5),
    ),
}
SWITCH_ROWS = (
    "enabled",
    "roles.count.enabled",
    "roles.merged_vlm_primary.enabled",
)
# model_id: refused unless approved and equal to claude.model_id (its override row is
# test_an_approved_escalation_model_override). Decision 1011: the retired fallback switches are
# no key at all and are refused by name in test_retired_escalation_switches_are_refused.
REFUSAL_ONLY_ROWS = {
    "model_id": ("claude-sonnet-5-5", "claude-opus-5-5", "gpt-4o", "claude-haiku-5-5 "),
}
# Decision 412: the arm window is all-or-none (one leaf cannot be overridden alone), so its six
# leaves (and the granted roles, fix round 1) have their override and refusal rows in
# test_claude_arm_config.py.
ARM_ROWS = (
    "primary_vlm_arm.authorizing_decision",
    "primary_vlm_arm.arm_id",
    "primary_vlm_arm.max_window_calls",
    "primary_vlm_arm.repair_attempts",
    "primary_vlm_arm.job_manifest_path",
    "primary_vlm_arm.job_manifest_sha256",
    "primary_vlm_arm.granted_roles",
)
ESCALATION_LEAVES = {
    *VALUE_ROWS,
    *SWITCH_ROWS,
    *REFUSAL_ONLY_ROWS,
    *ARM_ROWS,
    # Their active-path tests are in test_t64b_edit_planning.
    "roles.edit_concept_select",
    "roles.reference_judge",
}


def _leaves(value: dict[str, Any], prefix: str = "") -> set[str]:
    result: set[str] = set()
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else key
        result.update(_leaves(item, name) if isinstance(item, dict) else {name})
    return result


def test_every_escalation_leaf_has_a_tracked_row() -> None:
    # The USD guard leaves (decision 297c) are tracked in test_claude_usd_budget.py.
    leaves = {
        item for item in _leaves(profile()["escalation"]) if not item.startswith("budget.usd.")
    }
    assert leaves == ESCALATION_LEAVES


@pytest.mark.parametrize("key", sorted(VALUE_ROWS))
def test_escalation_value_override_and_refusal(key: str) -> None:
    override, invalid = VALUE_ROWS[key]
    raw = escalation_raw()
    set_leaf(raw["escalation"], key, override)
    configured = ClaudeSettings.model_validate(raw)
    assert read_leaf(configured.escalation.model_dump(), key) == override
    for value in invalid:
        set_leaf(raw["escalation"], key, value)
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("key", SWITCH_ROWS)
def test_escalation_switch_override_and_refusal(key: str) -> None:
    raw = escalation_raw()
    set_leaf(raw["escalation"], key, False)
    if key in {"enabled", "roles.count.enabled"}:
        # No role remains, so escalation and Claude itself must be off.
        raw["enabled"] = False
        raw["escalation"]["enabled"] = False
    configured = ClaudeSettings.model_validate(raw)
    assert read_leaf(configured.escalation.model_dump(), key) is False
    set_leaf(raw["escalation"], key, "true")
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("key", sorted(REFUSAL_ONLY_ROWS))
def test_escalation_safety_bound_values_are_refused(key: str) -> None:
    for value in REFUSAL_ONLY_ROWS[key]:
        raw = escalation_raw()
        set_leaf(raw["escalation"], key, value)
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


RETIRED_SWITCHES = (
    ("triggers", {"per_request": {"enabled": False, "repair_attempts": 0}}),
    ("roles.prompt_enhancement", {"enabled": False}),
    ("roles.verification", {"enabled": False}),
    ("roles.concept_card", {"enabled": False}),
    ("roles.merged_vlm", {"enabled": False}),
    ("roles.audit", {"enabled": False}),
)


@pytest.mark.parametrize(("key", "value"), RETIRED_SWITCHES)
def test_retired_escalation_switches_are_refused(key: str, value: dict[str, Any]) -> None:
    """Decision 1011: a role that wants Claude names a Claude backend; there is no fallback
    switch, so a profile that still carries one is refused by name, whatever its value."""

    raw = escalation_raw()
    set_leaf(raw["escalation"], key, value)
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        ClaudeSettings.model_validate(raw)


def test_an_approved_escalation_model_override() -> None:
    # Decision 316(3): a non-default approved, priced model escalates when the client uses it.
    raw = with_price_row(escalation_raw(), "claude-sonnet-5-5")
    raw["model_id"] = raw["escalation"]["model_id"] = "claude-sonnet-5-5"
    assert ClaudeSettings.model_validate(raw).escalation.model_id == "claude-sonnet-5-5"
    raw["escalation"]["model_id"] = "claude-haiku-5-5"
    with pytest.raises(ValidationError, match="equal to its model_id"):
        ClaudeSettings.model_validate(raw)
    raw["model_id"] = raw["escalation"]["model_id"] = "claude-opus-5-5"
    with pytest.raises(ValidationError, match=r"not in claude\.approved_model_ids"):
        ClaudeSettings.model_validate(raw)


def test_approved_list_and_cross_field_refusals() -> None:
    raw = escalation_raw()
    raw["model_id"] = "claude-sonnet-5-5"
    with pytest.raises(ValidationError, match=r"not in claude\.approved_model_ids"):
        ClaudeSettings.model_validate(raw)
    raw["approved_model_ids"] = ["claude-haiku-5-5", "claude-sonnet-5-5"]
    with pytest.raises(ValidationError, match="equal to its model_id"):
        ClaudeSettings.model_validate(raw)
    # Evaluation keeps its own model choice while escalation is off, but every Claude call is
    # priced (decision 301b), so that model needs its own USD price row.
    raw["escalation"]["enabled"] = False
    raw["roles"]["planner_primary"]["enabled"] = True
    with pytest.raises(ValidationError, match="Claude model has no USD price row"):
        ClaudeSettings.model_validate(raw)
    prices = raw["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
    prices["claude-sonnet-5-5"] = copy.deepcopy(prices["claude-haiku-5-5"])
    assert ClaudeSettings.model_validate(raw).model_id == "claude-sonnet-5-5"
    with pytest.raises(ValidationError, match="explicit role"):
        escalation_settings(roles=())
    with pytest.raises(ValidationError, match="per-job cap"):
        escalation_settings(max_calls_per_job=3, max_calls_per_day=2)
    raw = escalation_raw()
    raw["enabled"] = False
    with pytest.raises(ValidationError, match=r"claude\.enabled"):
        ClaudeSettings.model_validate(raw)
    raw = escalation_raw()
    raw["roles"]["verification"]["enabled"] = True
    raw["max_images"] = 1
    with pytest.raises(ValidationError, match="SOURCE and CANDIDATE"):
        ClaudeSettings.model_validate(raw)


def test_an_enabled_claude_model_without_a_price_row_is_refused() -> None:
    """Decision 301b: the evaluation model is priced like the escalation model."""

    raw = profile()
    prices = raw["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
    assert raw["enabled"] is True and raw["escalation"]["enabled"] is False
    ClaudeSettings.model_validate(raw)
    prices["claude-sonnet-5-5"] = prices.pop("claude-haiku-5-5")
    with pytest.raises(ValidationError, match="Claude model has no USD price row"):
        ClaudeSettings.model_validate(raw)
    # A disabled provider needs no price: nothing can be sent.
    raw["enabled"] = False
    for switch in raw["roles"].values():
        switch["enabled"] = False
    assert ClaudeSettings.model_validate(raw).enabled is False


def test_audit_and_unknown_roles_are_never_admitted() -> None:
    escalation = escalation_settings().escalation
    assert isinstance(escalation, ClaudeEscalationSettings)
    assert all(escalation.allows(role) for role in ROLES)
    assert not escalation.allows("audit") and not escalation.allows("planner_primary")
    # Decision 1011: the retired fallback roles are never admitted, whatever a ledger records.
    for role in ("prompt_enhancement", "verification", "concept_card", "merged_vlm"):
        assert not escalation.allows(role)


EXPECTED_DAY_SHARE = {"dev": 15, "linux-h200": 10, "claude-vlm.example": 15}
GENERATION_8GB_PROFILES = (
    "evaluation/r3-gen-8gb.example",
    "evaluation/r3-gen-8gb-correction.example",
)


@pytest.mark.parametrize("name", ["dev", "linux-h200", "claude-vlm.example"])
def test_committed_profiles_keep_escalation_off(name: str) -> None:
    resolved = load_runtime_settings(f"configs/{name}.yaml", ROOT)
    claude = resolved.settings.claude
    assert claude is not None
    escalation = claude.escalation
    assert not escalation.enabled and escalation.model_id == "claude-haiku-5-5"
    assert not escalation.roles.count.enabled and not escalation.roles.merged_vlm_primary.enabled
    budget = escalation.budget
    # Decision 296a: each host's share of the per-key 25 per rolling 24 h.
    assert (budget.max_calls_per_job, budget.max_calls_per_day, budget.max_api_errors) == (
        3,
        EXPECTED_DAY_SHARE[name],
        20,
    )
    assert escalation.disagreement_directory == "./runs/claude-provider/escalation-disagreements"


def test_host_day_shares_fit_the_per_key_cap() -> None:
    """Decision 296a: the 8 GB and H200 hosts share one key, so their shares sum to <= 25."""

    shares, ceilings, ledgers = {}, {}, {}
    for name in ("dev", "linux-h200", "claude-vlm.example", *GENERATION_8GB_PROFILES):
        claude = load_runtime_settings(f"configs/{name}.yaml", ROOT).settings.claude
        assert claude is not None
        shares[name] = claude.escalation.budget.max_calls_per_day
        ceilings[name] = claude.escalation.budget.max_calls_per_key_per_day
        ledgers[name] = claude.ledger.path
    assert shares == {**EXPECTED_DAY_SHARE, **dict.fromkeys(GENERATION_8GB_PROFILES, 15)}
    assert ceilings == dict.fromkeys(shares, 25)
    assert shares["dev"] + shares["linux-h200"] <= ceilings["dev"]
    assert shares["linux-h200"] + max(shares[name] for name in GENERATION_8GB_PROFILES) == 25
    # claude-vlm.example replaces dev on the 8 GB host and counts in the same ledger.
    assert ledgers["claude-vlm.example"] == ledgers["dev"]


def test_per_key_day_ceiling_is_required_and_bounds_the_share() -> None:
    """Decision 312c, R-254: no hidden default; ClaudeEscalationBudget.job_fits_day refuses a
    share above the configured ceiling."""

    raw = escalation_raw()
    del raw["escalation"]["budget"]["max_calls_per_key_per_day"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)
    with pytest.raises(ValidationError, match="per-day share cannot exceed the per-key"):
        escalation_settings(max_calls_per_key_per_day=14, max_calls_per_day=15)
    with pytest.raises(ValidationError, match="per-day share cannot exceed the per-key"):
        escalation_settings(max_calls_per_key_per_day=25, max_calls_per_day=26)
    configured = escalation_settings(max_calls_per_key_per_day=60, max_calls_per_day=60)
    assert configured.escalation.budget.max_calls_per_key_per_day == 60
    assert configured.escalation.budget.max_calls_per_day == 60


def test_ledger_admits_up_to_a_raised_per_key_ceiling_and_refuses_the_next(
    tmp_path: Path,
) -> None:
    """A configured ceiling of 60 admits 60 calls in the rolling day and refuses call 61."""

    raised = escalation_settings(
        max_calls_per_job=3, max_calls_per_key_per_day=60, max_calls_per_day=60
    ).escalation.budget
    store = ledger_at(tmp_path)
    for index in range(60):
        slot = store.reserve_escalation(
            f"c{index}", digest(f"c{index}"), "count", f"job-{index}", raised, USD_CALL
        )
        settle(store, slot, "succeeded")  # In-flight rows would also count toward the error stop.
    with pytest.raises(ClaudeBudgetExhaustedError):
        store.reserve_escalation("c60", digest("c60"), "count", "job-60", raised, USD_CALL)
    # The escalation budget is not part of the ledger budget hash: the same file reopens under
    # the committed ceiling of 25 and its 60 rows keep refusing new calls.
    default = escalation_settings().escalation.budget
    assert default.max_calls_per_key_per_day == 25 and default.max_calls_per_day == 15
    with pytest.raises(ClaudeBudgetExhaustedError):
        ledger_at(tmp_path).reserve_escalation(
            "c61", digest("c61"), "count", "job-61", default, USD_CALL
        )


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_the_retired_overlay_is_refused_on_each_committed_profile(name: str) -> None:
    # Decision 1011: the automatic local-to-Claude escalation is removed; an enabled escalation
    # role is a fallback and the profile is refused at load.
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        RuntimeSettings.model_validate(overlaid(name))


def test_retired_planner_switches_are_refused() -> None:
    raw = base_profile("dev")
    raw["requirement_planner"]["gemini_fallback"] = {"enabled": True}
    raw["requirement_planner"]["chain"] = [
        {"member": "local_vlm", "attempts": 2},
        {"member": "gemini"},
    ]
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        RuntimeSettings.model_validate(raw)
    raw = base_profile("dev")
    raw["claude"]["escalation"]["roles"]["planner"] = {"enabled": True}
    with pytest.raises(ValidationError, match="planner"):
        RuntimeSettings.model_validate(raw)


def test_runtime_boundary_refusals() -> None:
    raw = base_profile("dev")
    raw["claude"]["escalation"]["roles"]["audit"] = {"enabled": True}
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        RuntimeSettings.model_validate(raw)


# Ledger: one file, versioned additive migration, separate evaluation and escalation budgets.


def test_v1_ledger_migrates_additively_and_keeps_every_row(tmp_path: Path) -> None:
    configured = escalation_settings().ledger
    probe = ClaudeCallLedger(paths(tmp_path / "probe"), configured)
    target = tmp_path / configured.path.replace("\\", "/").removeprefix("./")
    target.parent.mkdir(parents=True)
    v1_rows = [
        ("old-success", digest("a"), "planner", "token-a", "succeeded", '{"model_id":"x"}'),
        ("old-error", digest("b"), "verification", "token-b", "api_error", "{}"),
    ]
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("CREATE TABLE claude_ledger_meta (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute(
            "CREATE TABLE claude_call_reservations (call_id TEXT PRIMARY KEY, request_sha256 TEXT "
            "NOT NULL, role TEXT NOT NULL, commit_token TEXT NOT NULL UNIQUE, state TEXT NOT "
            "NULL, receipt_json TEXT NOT NULL DEFAULT '{}')"
        )
        connection.executemany(
            "INSERT INTO claude_ledger_meta VALUES (?, ?)",
            [("instance_id", "v1-instance"), ("budget_sha256", probe._budget_hash())],
        )
        connection.executemany(
            "INSERT INTO claude_call_reservations VALUES (?, ?, ?, ?, ?, ?)", v1_rows
        )
        connection.commit()
    before = ClaudeCallLedger(paths(tmp_path), configured).counts()
    assert (before["successful"], before["api_errors"]) == (1, 1)
    ClaudeCallLedger(paths(tmp_path), configured)  # A second open is a no-op.
    with closing(sqlite3.connect(target)) as connection:
        kept = connection.execute(
            "SELECT call_id, request_sha256, role, commit_token, state, receipt_json, purpose, "
            "job_id, reserved_at, settled_at FROM claude_call_reservations ORDER BY call_id"
        ).fetchall()
        meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta").fetchall())
    assert kept == sorted((*row, "evaluation", None, None, None) for row in v1_rows)
    assert meta["schema_version"] == "2" and meta["instance_id"] == "v1-instance"
    with closing(sqlite3.connect(target)) as connection:
        connection.execute("UPDATE claude_ledger_meta SET value='3' WHERE key='schema_version'")
        connection.commit()
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), configured)


def test_evaluation_and_escalation_budgets_never_share_spend(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    for index in range(3):
        settle(store, reserve(store, f"esc-{index}"), "succeeded")
    assert store.counts()["consumed_or_held"] == 0
    evaluation = reserve_evaluation(store, "eval-1")
    store.dispatch(evaluation)
    store.settle(evaluation, "succeeded")
    assert store.counts()["successful"] == 1
    assert store.escalation_counts()["successful_24h"] == 3
    # The trigger label is required on escalation rows and refused on evaluation rows.
    evaluation = reserve_evaluation(store, "eval-2")
    with pytest.raises(ClaudeLedgerError):
        store.settle(evaluation, "cancelled", {"escalation_trigger": "primary_count_route"})
    escalation = reserve(store, "esc-label", job="job-2")
    with pytest.raises(ClaudeLedgerError):
        store.settle(escalation, "cancelled")
    with pytest.raises(ClaudeLedgerError):
        store.settle(escalation, "cancelled", {"escalation_trigger": "invented"})


def test_per_job_cap_and_rolling_day_cap(tmp_path: Path) -> None:
    clock = Clock()
    store = ledger_at(tmp_path, clock)
    for index in range(3):
        settle(store, reserve(store, f"job1-{index}"), "succeeded")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "job1-over")
    calls = 3
    for job in range(1, 7):
        for index in range(3):
            if calls == 20:
                break
            settle(store, reserve(store, f"day-{job}-{index}", job=f"job-x{job}"), "succeeded")
            calls += 1
    assert store.escalation_counts()["consumed_or_held_24h"] == 20
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "day-over", job="job-fresh")
    clock.now += 86_400 - 1
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "day-almost", job="job-fresh")
    clock.now += 2
    settle(store, reserve(store, "day-next", job="job-fresh"), "succeeded")
    # The per-job cap is not a daily cap: job-1 stays exhausted.
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "job1-next-day")


def test_backward_clock_step_never_frees_spend(tmp_path: Path) -> None:
    clock = Clock()
    store = ledger_at(tmp_path, clock)
    for index in range(20):
        settle(store, reserve(store, f"c{index}", job=f"job-{index}"), "succeeded")
    clock.now -= 10 * 86_400
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "after-step", job="job-new")


def test_window_binds_to_reservation_time_not_settlement(tmp_path: Path) -> None:
    clock = Clock()
    store = ledger_at(tmp_path, clock)
    slots = [reserve(store, f"c{index}", job=f"job-{index}") for index in range(20)]
    clock.now += 600
    for slot in slots:
        settle(store, slot, "succeeded")
    clock.now += 86_400 - 600 + 1
    settle(store, reserve(store, "fresh", job="job-fresh"), "succeeded")


def test_configured_window_length_replaces_the_24_hour_default(tmp_path: Path) -> None:
    """Decision 314(1): the rolling window is ``claude.ledger.escalation_window_seconds``."""

    clock = Clock()
    store = ledger_at(tmp_path, clock, escalation_window_seconds=3600)
    for index in range(20):
        settle(store, reserve(store, f"c{index}", job=f"job-{index}"), "succeeded")
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "full", job="job-full")
    clock.now += 3600 - 1
    assert store.escalation_counts()["consumed_or_held_24h"] == 20
    clock.now += 2
    assert store.escalation_counts()["consumed_or_held_24h"] == 0
    settle(store, reserve(store, "fresh", job="job-fresh"), "succeeded")
    # The window length is operational, not budget identity: a ledger created under another
    # length (the former fixed 24 h) reopens and keeps its rows.
    reopened = ledger_at(tmp_path, clock, escalation_window_seconds=86_400)
    assert reopened.escalation_counts()["consumed_or_held_24h"] == 21


@pytest.mark.parametrize("value", [0, -1, True, "86400", 86_400.0, 2**62 + 1])
def test_window_length_is_required_and_refuses_invalid_values(value: Any) -> None:
    raw = escalation_raw()
    del raw["ledger"]["escalation_window_seconds"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)
    raw["ledger"]["escalation_window_seconds"] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_call_counts_have_no_source_ceiling() -> None:
    """Decision 314(1): per-job, success, error and role counts are the profile's values."""

    raw = escalation_raw()
    raw["escalation"]["budget"].update(
        max_calls_per_job=40, max_calls_per_day=40, max_calls_per_key_per_day=40, max_api_errors=90
    )
    raw["ledger"].update(
        max_successful_calls=500,
        max_api_errors=90,
        role_limits={"planner": 500, "audit": 400, "verification": 300, "reader": 0},
    )
    configured = ClaudeSettings.model_validate(raw)
    assert configured.escalation.budget.max_calls_per_job == 40
    assert configured.ledger.max_successful_calls == 500
    assert configured.ledger.role_limits.planner == 500
    assert configured.ledger.max_api_errors == 90


@pytest.mark.parametrize("bad_clock", [float("nan"), float("inf"), True, "now"])
def test_invalid_clock_refuses(tmp_path: Path, bad_clock: Any) -> None:
    store = ledger_at(tmp_path, Clock())
    store._clock = lambda: bad_clock
    with pytest.raises(ClaudeLedgerError):
        reserve(store, "clock")


def test_counting_rules_in_the_ledger(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    # API errors: the error stop only; the job keeps its three successful calls.
    for index in range(2):
        settle(store, reserve(store, f"err-{index}"), "api_error")
    for index in range(3):
        settle(store, reserve(store, f"ok-{index}"), "succeeded")
    counts = store.escalation_counts("job-1")
    assert (counts["api_errors_24h"], counts["job_consumed_or_held"]) == (2, 3)
    # No response: counts toward nothing, however many.
    for index in range(25):
        settle(store, reserve(store, f"silent-{index}", job="job-2"), "no_response")
    counts = store.escalation_counts("job-2")
    assert counts["no_response_24h"] == 25 and counts["job_consumed_or_held"] == 0
    settle(store, reserve(store, "job2-ok", job="job-2"), "succeeded")
    # In-flight rows hold both caps, so a crash after dispatch stays charged.
    held = [reserve(store, f"held-{index}", job="job-3") for index in range(3)]
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "held-over", job="job-3")
    assert store.escalation_counts()["in_flight"] == 3
    for slot in held:
        settle(store, slot, "cancelled")
    reserve(store, "after-release", job="job-3")


def test_api_error_stop(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    for index in range(20):
        settle(store, reserve(store, f"err-{index}", job=f"job-{index}"), "api_error")
    assert store.escalation_counts()["successful_24h"] == 0
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(store, "after-errors", job="job-new")


def test_no_response_is_escalation_only_and_needs_dispatch(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    evaluation = reserve_evaluation(store, "eval-1")
    store.dispatch(evaluation)
    with pytest.raises(ClaudeLedgerError):
        store.settle(evaluation, "no_response")
    slot = reserve(store, "not-dispatched")
    with pytest.raises(ClaudeLedgerError):
        store.settle(slot, "no_response", {"escalation_trigger": "primary_count_route"})
    store.dispatch(slot)
    store.settle(slot, "no_response", {"escalation_trigger": "primary_count_route"})
    store.settle(slot, "no_response", {"escalation_trigger": "primary_count_route"})  # Idempotent.
    with pytest.raises(ClaudeLedgerError):
        store.settle(slot, "succeeded", {"escalation_trigger": "primary_count_route"})
    with pytest.raises(ClaudeLedgerError):
        store.reserve_escalation("audit", digest("audit"), "audit", "job-1", BUDGET, USD_CALL)


def test_ledger_busy_timeout_refuses_without_dispatch(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message())
    store._settings = store._settings.model_copy(update={"busy_timeout_ms": 50})
    # Hold the lock through the store's own driver: POSIX file locks do not exclude a second
    # SQLite library (stdlib vs pysqlite3) inside one process, so a stdlib holder never blocks.
    with closing(store._sqlite.connect(store._path, isolation_level=None)) as holder:
        holder.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(ClaudeLedgerError):
                asyncio.run(
                    controller.complete(
                        request(call_id="busy"), dict, job_id="job-1", trigger="primary_count_route"
                    )
                )
        finally:
            holder.execute("ROLLBACK")
    assert factory.client.calls == [] and factory.client.closed


def test_threads_never_exceed_the_job_or_day_cap(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)

    def attempt(call_id: str, job: str) -> bool:
        try:
            reserve(store, call_id, job=job)
        except ClaudeBudgetExhaustedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        same_job = list(pool.map(lambda index: attempt(f"same-{index}", "job-1"), range(24)))
        many_jobs = list(pool.map(lambda index: attempt(f"many-{index}", f"j-{index}"), range(40)))
    assert sum(same_job) == 3
    assert sum(same_job) + sum(many_jobs) == 20
    assert store.escalation_counts()["consumed_or_held_24h"] == 20


_CHILD = """
import faulthandler, hashlib, json, os, sys, time
from pathlib import Path
faulthandler.enable()
import image_correction
assert (Path(image_correction.__file__).resolve().parent.parent
        == Path(os.environ['PYTHONPATH']).resolve())
from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError, ClaudeCallLedger
from image_correction.claude_settings import ClaudeEscalationBudget, ClaudeLedgerSettings
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.paths import ProjectPaths
root, ledger_json, budget_json, name, gate = sys.argv[1:6]
usd_call = ClaudeUsdCall('claude-haiku-5-5', 1000, 4096, False)
store = ClaudeCallLedger(
    ProjectPaths(Path(root)), ClaudeLedgerSettings.model_validate(json.loads(ledger_json)))
budget = ClaudeEscalationBudget.model_validate(json.loads(budget_json))
limit = time.monotonic() + 30
while not Path(gate).exists():
    if time.monotonic() > limit:
        sys.exit(3)
    time.sleep(0.005)
won = 0
for index in range(15):
    job = 'shared-job' if index < 5 else f'{name}-job-{index}'
    call = f'{name}-call-{index}'
    try:
        store.reserve_escalation(
            call, hashlib.sha256(call.encode()).hexdigest(), 'planner', job, budget, usd_call)
        won += 1
    except ClaudeBudgetExhaustedError:
        pass
print(won)
"""


def test_two_processes_never_exceed_the_job_or_day_cap(tmp_path: Path) -> None:
    configured = escalation_settings().ledger
    store = ClaudeCallLedger(paths(tmp_path), configured)
    gate = tmp_path / "go"
    environment = os.environ.copy()
    environment.update(
        PYTHONPATH=(ROOT / "src").as_posix(),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    children = [
        subprocess.Popen(
            [
                sys.executable,
                "-s",
                "-B",
                "-X",
                "faulthandler",
                "-c",
                _CHILD,
                str(tmp_path),
                json.dumps(configured.model_dump(mode="json")),
                BUDGET.model_dump_json(),
                f"p{index}",
                str(gate),
            ],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for index in range(2)
    ]
    results = []
    try:
        gate.write_text("go", encoding="utf-8")
        for child in children:
            stdout, stderr = child.communicate(timeout=60)
            assert child.returncode == 0, stderr
            results.append(int(stdout.strip()))
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=30)
    assert sum(results) == 20
    counts = store.escalation_counts("shared-job")
    assert counts["consumed_or_held_24h"] == 20 and counts["job_consumed_or_held"] == 3


# Trigger (b): the persisted failure-rate window.


# Counting through the client with a fake transport (correction 4).


@pytest.mark.asyncio
async def test_success_counts_toward_job_and_day_and_is_labelled(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message())
    completed = await controller.complete(
        request(call_id="ok"), dict, job_id="job-1", trigger="primary_count_route"
    )
    assert completed.receipt["escalation_trigger"] == "primary_count_route"
    counts = store.escalation_counts("job-1")
    assert counts["successful_24h"] == counts["job_consumed_or_held"] == 1
    assert store.counts()["consumed_or_held"] == 0
    (evidence,) = (tmp_path / "runs").rglob("claude-*.json")
    record = json.loads(evidence.read_text(encoding="utf-8"))
    assert record["schema_version"] == "claude-call-evidence-v2"
    assert (record["purpose"], record["job_id"], record["state"]) == (
        "escalation",
        "job-1",
        "succeeded",
    )
    assert factory.calls[0]["max_retries"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,state,outcome",
    [
        (
            anthropic.APIStatusError(
                "redacted", response=httpx2.Response(500, request=REQUEST), body=None
            ),
            "api_error",
            "provider_failure",
        ),
        (
            anthropic.APIStatusError(
                "redacted", response=httpx2.Response(529, request=REQUEST), body=None
            ),
            "api_error",
            "provider_failure",
        ),
        (anthropic.APITimeoutError(request=REQUEST), "no_response", "deadline_exceeded"),
        (anthropic.APIConnectionError(request=REQUEST), "no_response", "provider_failure"),
        (TimeoutError(), "no_response", "deadline_exceeded"),
        (ClaudeHttp200Error(), "succeeded", "response_failure"),
        (RuntimeError("unknown"), "ambiguous", "provider_failure"),
    ],
)
async def test_counting_per_outcome(
    tmp_path: Path, error: Exception, state: str, outcome: str
) -> None:
    controller, store, factory = controller_for(tmp_path, error)
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="c"), dict, job_id="job-1", trigger="primary_count_route"
        )
    assert raised.value.outcome == outcome and factory.client.closed
    counts = store.escalation_counts("job-1")
    assert counts["api_errors_24h"] == int(state == "api_error")
    assert counts["no_response_24h"] == int(state == "no_response")
    assert counts["job_consumed_or_held"] == int(state in {"succeeded", "ambiguous"})
    assert counts["in_flight"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "flag,state", [("response_received", "api_error"), ("http_200_received", "succeeded")]
)
async def test_a_status_line_promotes_a_send_failure(tmp_path: Path, flag: str, state: str) -> None:
    fake = ScriptedClaude(anthropic.APIConnectionError(request=REQUEST))
    setattr(fake, flag, True)
    transport, store, _ = client(tmp_path, configured=escalation_settings(), fake=fake)
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(PlannerProviderError):
        await controller.complete(
            request(call_id="c"), dict, job_id="job-1", trigger="primary_count_route"
        )
    counts = store.escalation_counts("job-1")
    assert counts["api_errors_24h"] == int(state == "api_error")
    assert counts["successful_24h"] == int(state == "succeeded")
    assert counts["no_response_24h"] == 0


@pytest.mark.asyncio
async def test_deadline_without_a_response_is_free(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, 30.0)
    deadline = asyncio.get_running_loop().time() + 0.3
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="slow"),
            dict,
            job_id="job-1",
            trigger="primary_count_route",
            deadline=deadline,
        )
    assert raised.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert store.escalation_counts("job-1")["no_response_24h"] == 1


@pytest.mark.asyncio
async def test_expired_deadline_aborts_before_reserve_and_secret(tmp_path: Path) -> None:
    transport, store, factory = client(tmp_path, configured=escalation_settings())
    loader = DummySecretLoader()
    transport._secret_loader = loader
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="late"),
            dict,
            job_id="job-1",
            trigger="primary_count_route",
            deadline=asyncio.get_running_loop().time() - 1,
        )
    assert raised.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert loader.calls == 0 and factory.calls == []
    assert store.escalation_counts()["in_flight"] == 0


def test_the_controller_refuses_a_split_escalation_model_id(tmp_path: Path) -> None:
    # Test-only: the stage client revalidates its settings (316(3) equality), so the diverged
    # copy is assigned after construction; the controller must refuse it rather than label
    # calls billed to claude.model_id with claude.escalation.model_id.
    configured = escalation_settings()
    diverged = configured.model_copy(
        update={
            "escalation": configured.escalation.model_copy(
                update={"model_id": "claude-escalation-only"}
            )
        }
    )
    transport, store, _ = client(tmp_path, configured=configured, fake=ScriptedClaude())
    assert ClaudeEscalationController(transport, store, allow_cloud=True).model_id == (
        configured.escalation.model_id
    )
    transport.settings = diverged
    with pytest.raises(ClaudeSetupError, match=r"escalation model_id must equal claude\.model_id"):
        ClaudeEscalationController(transport, store, allow_cloud=True)


@pytest.mark.asyncio
async def test_job_cap_stops_dispatch_through_the_client(tmp_path: Path) -> None:
    controller, _, factory = controller_for(tmp_path, *(message() for _ in range(3)))
    for index in range(3):
        await controller.complete(
            request(call_id=f"c{index}"), dict, job_id="job-1", trigger="primary_count_route"
        )
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="c3"), dict, job_id="job-1", trigger="primary_count_route"
        )
    assert raised.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert len(factory.client.calls) == 3


@pytest.mark.asyncio
async def test_cancellation_after_dispatch_stays_charged(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, 30.0)
    task = asyncio.create_task(
        controller.complete(
            request(call_id="c"), dict, job_id="job-1", trigger="primary_count_route"
        )
    )
    try:
        await wait_for_call(lambda: bool(factory.client.calls), "Claude call never dispatched")
    finally:
        task.cancel()
        await wait_for_call(task.done, "cancelled Claude call did not finish")
    with pytest.raises(asyncio.CancelledError):
        task.result()
    counts = store.escalation_counts("job-1")
    # Conservative: a dispatched call may have been billed, so it is not released.
    assert counts["job_consumed_or_held"] == 1 and counts["in_flight"] == 0
    assert factory.client.closed


@pytest.mark.asyncio
async def test_cancellation_during_reserve_releases_the_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, store, factory = controller_for(tmp_path, message())
    entered, release = Event(), Event()
    original = store.reserve_escalation

    def held(*args: Any) -> Any:
        entered.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(store, "reserve_escalation", held)
    task = asyncio.create_task(
        controller.complete(
            request(call_id="c"), dict, job_id="job-1", trigger="primary_count_route"
        )
    )
    try:
        assert await asyncio.to_thread(entered.wait, 10)
        task.cancel()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    counts = store.escalation_counts("job-1")
    assert counts["job_consumed_or_held"] == 0 and counts["in_flight"] == 0
    assert factory.client.calls == [] and factory.client.closed


# Admission: every switch off means zero bytes leave the process (transport spy).


@pytest.mark.asyncio
async def test_disabled_role_sends_nothing(tmp_path: Path) -> None:
    controller, store, factory = controller_for(
        tmp_path, message(), configured=escalation_settings(roles=("count",))
    )
    for role in ("verification", "prompt_enhancement", "audit"):
        with pytest.raises(ClaudeSetupError):
            await controller.complete(
                request(role=role, call_id=f"c-{role}"),
                dict,
                job_id="job-1",
                trigger="primary_count_route",
            )
    assert factory.calls == [] and factory.client.calls == []
    assert store.escalation_counts()["in_flight"] == 0


@pytest.mark.asyncio
async def test_disabled_profile_or_cloud_policy_sends_nothing(tmp_path: Path) -> None:
    raw = escalation_raw()
    raw["escalation"]["enabled"] = False
    raw["roles"]["planner_primary"]["enabled"] = True
    transport, store, factory = client(tmp_path, configured=ClaudeSettings.model_validate(raw))
    with pytest.raises(ClaudeSetupError):
        ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(ClaudeSetupError):
        await transport.complete(
            request(role="count", call_id="c"),
            dict,
            escalation=ClaudeEscalationTicket("job-1", "primary_count_route"),
        )
    enabled, enabled_store, enabled_factory = client(
        tmp_path / "enabled", configured=escalation_settings()
    )
    for allow_cloud in (False, None, "true"):
        with pytest.raises(ClaudeSetupError):
            ClaudeEscalationController(
                enabled,
                enabled_store,
                allow_cloud=allow_cloud,  # type: ignore[arg-type]
            )
    # Evaluation admission never covers the escalation-only role.
    with pytest.raises(ClaudeSetupError):
        await enabled.complete(request(role="count", call_id="eval"), dict)
    assert factory.calls == [] and enabled_factory.calls == []


def test_the_attempt_evidence_refuses_an_escalation_label_on_a_normal_attempt() -> None:
    with pytest.raises(ValidationError):
        PlannerAttemptEvidence(
            provider_id="claude",
            model_id="claude-haiku-5-5",
            runtime_revision=CLAUDE_RUNTIME_REVISION,
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.SUCCEEDED,
            response_sha256="a" * 64,
            escalation_trigger="per_request",
        )


# Prompt enhancement hook.


# Verification hook.


def provenance_of(provider: str, model: str, **updates: Any) -> VerificationProvenance:
    values: dict[str, Any] = {
        "independence_scope": "model",
        "verifier_provider_id": provider,
        "verifier_model_id": model,
        "planner_provider_id": "qwen",
        "planner_model_id": "planner",
        "evidence_source": "live_service",
        "prompt_revision": "V06",
        "prompt_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "candidate_sha256": "c" * 64,
    }
    if provider == "claude":
        values["verifier_runtime_revision"] = CLAUDE_RUNTIME_REVISION
    return VerificationProvenance.model_validate(values | updates)


def test_escalation_label_contract() -> None:
    claude_id = {"claude_evidence_request_id": "claude-escalation.x"}
    with pytest.raises(ValidationError):
        VerificationEscalation(trigger="per_request", local_outcome="not_run", **claude_id)
    with pytest.raises(ValidationError):
        VerificationEscalation(
            trigger="failure_rate_window",
            local_outcome="error",
            local_error_code="x",
            local_evidence_request_id="r",
            **claude_id,
        )
    with pytest.raises(ValidationError):
        VerificationEscalation(
            trigger="per_request", local_outcome="unverifiable", local_error_code="x", **claude_id
        )
    with pytest.raises(ValidationError, match="separate request ids"):
        VerificationEscalation(
            trigger="per_request",
            local_outcome="error",
            local_error_code="x",
            local_evidence_request_id="claude-escalation.x",
            **claude_id,
        )
    label = VerificationEscalation(
        trigger="failure_rate_window", local_outcome="not_run", **claude_id
    )
    with pytest.raises(ValidationError, match="only live Claude"):
        provenance_of("qwen", "qwen-model", escalation=label)


def test_merge_label_contract_and_trust_needs_both_verifiers() -> None:
    local = provenance_of("qwen", "qwen-model")
    ref = {"kind": "requirement", "check_id": "requirement-1"}
    merged = {
        "trigger": "per_request",
        "local_outcome": "unverifiable",
        "local_evidence_request_id": "verify-1",
        "claude_evidence_request_id": "claude-escalation.x",
    }
    # A merged report must keep the local provenance; other outcomes must not.
    with pytest.raises(ValidationError, match="local verifier provenance"):
        VerificationEscalation.model_validate(merged)
    with pytest.raises(ValidationError, match="local verifier provenance"):
        VerificationEscalation.model_validate(
            merged | {"local_outcome": "error", "local_error_code": "x", "local_provenance": local}
        )
    with pytest.raises(ValidationError, match="only a merged report"):
        VerificationEscalation.model_validate(
            merged | {"local_outcome": "error", "local_error_code": "x", "claude_filled": [ref]}
        )
    with pytest.raises(ValidationError, match="once"):
        VerificationEscalation.model_validate(
            merged | {"local_provenance": local, "claude_filled": [ref], "disagreements": [ref]}
        )
    with pytest.raises(ValidationError, match="local verifier's own"):
        VerificationEscalation.model_validate(
            merged | {"local_provenance": provenance_of("claude", "claude-haiku-5-5")}
        )
    with pytest.raises(ValidationError, match="one global_structure check"):
        VerificationEscalation.model_validate(
            merged
            | {
                "local_provenance": local,
                "claude_filled": [{"kind": "global_structure", "check_id": "x"}],
            }
        )
    label = VerificationEscalation.model_validate(
        merged | {"local_provenance": local, "claude_filled": [ref]}
    )
    report = provenance_of("claude", "claude-haiku-5-5", escalation=label)
    assert report.is_trusted_verifier and report.is_independent_from_planner
    # Durable evidence round-trips (automatic review re-validates dumped provenance).
    assert VerificationProvenance.model_validate(report.model_dump(mode="json")) == report
    # Both verifiers bind the same source, candidate, planner and trust scope.
    for field, value in (
        ("source_sha256", "d" * 64),
        ("candidate_sha256", "d" * 64),
        ("planner_model_id", "other-planner"),
        ("independence_scope", "provider"),
    ):
        mismatched = VerificationEscalation.model_validate(
            merged | {"local_provenance": provenance_of("qwen", "qwen-model", **{field: value})}
        )
        with pytest.raises(ValidationError, match="same inputs"):
            provenance_of("claude", "claude-haiku-5-5", escalation=mismatched)
    # The merged report holds local verdicts, so an untrusted local verifier (same model
    # as the planner under scope "model") makes the merged report untrusted too.
    same_model = provenance_of("qwen", "planner")
    assert not same_model.is_trusted_verifier
    untrusted = provenance_of(
        "claude",
        "claude-haiku-5-5",
        escalation=VerificationEscalation.model_validate(merged | {"local_provenance": same_model}),
    )
    assert not untrusted.is_trusted_verifier and not untrusted.is_independent_from_planner


def test_call_ids_are_content_free_and_distinct() -> None:
    first = escalation_call_id("claude-escalation-planner", "job-1", "per_request")
    assert first.startswith("claude-escalation-planner:") and "job-1" not in first
    assert first != escalation_call_id("claude-escalation-planner", "job-1", "failure_rate_window")
    assert first != escalation_call_id("claude-escalation-planner", "job-2", "per_request")


# Decision 707: a model that answered unusably is a local model failure. These tests sit at the
# end of the file so no line anchor pinned earlier in it moves.
