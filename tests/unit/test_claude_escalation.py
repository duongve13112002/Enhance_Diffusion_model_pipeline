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
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import deque
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeEscalationTicket, ClaudeHttp200Error
from image_correction.claude_escalation import (
    ClaudeEnhancementClient,
    ClaudeEscalationController,
    escalation_call_id,
    escalation_controller_from_settings,
)
from image_correction.claude_requirement_provider import ClaudePlannerEscalation
from image_correction.claude_settings import (
    CLAUDE_ESCALATION_STORAGE_BOUND,
    CLAUDE_RUNTIME_REVISION,
    ClaudeEscalationSettings,
    ClaudeEscalationWindow,
    ClaudeSettings,
)
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalation,
    local_verification_failed,
)
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.editor_contracts import ImageRole
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.paths import ProjectPathError
from image_correction.prompt_enhancement import LEDGER_STAGE, REWRITE_STAGE, PromptEnhancer
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
)
from image_correction.result_gate import (
    BLOCK_OPTIONAL_CHECKS,
    CandidateExecutionStatus,
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationCheckRef,
    VerificationEscalation,
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)
from image_correction.verification_merge import (
    DisagreementBinding,
    VerificationMergeError,
    merge_verification_payloads,
    write_disagreement_records,
)
from image_correction.visual_composition import PipelineVisualVerifier, VisualEvidenceStore
from image_correction.visual_verifier import (
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.config_factories import make_requirement_planner_service, verification_settings
from tests.support.call_waits import wait_for_call
from tests.support.model_text import clear_reader, reading_job
from tests.support.partial_off import without_partial_results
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
    request,
    reserve_evaluation,
    with_price_row,
)
from tests.unit.test_prompt_enhancement_modes import (
    EQUIVALENT,
    FOX_ITEMS,
    GENERATOR_LIMIT,
    LIMITS,
    ORIGINAL,
    GeneratorTokenizerDouble,
    enhancement_settings,
    reply,
    rewrite,
    trusted_ledger,
)
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload
from tests.unit.test_visual_verifier import RecordingTransport, image_payload, valid_output
from tests.unit.test_visual_verifier import verification_request as _verification_request

ROLES = ("planner", "prompt_enhancement", "verification")
BUDGET = escalation_budget(max_calls_per_job=3, max_calls_per_day=20, max_api_errors=20)
WINDOW = ClaudeEscalationWindow(
    enabled=True, window_jobs=10, failure_threshold=0.5, cooldown_jobs=10
)
OVERLAY = ROOT / "configs/overlays/claude-escalation.example.yaml"
REQUEST = httpx2.Request("POST", "https://example.invalid/v1/messages")


def escalation_raw(
    *,
    roles: tuple[str, ...] = ROLES,
    per_request: bool = True,
    window: bool = True,
    **budget: int,
) -> dict[str, Any]:
    """The test Claude profile with every evaluation role off and escalation on."""

    raw = profile()
    for switch in raw["roles"].values():
        switch["enabled"] = False
    block = raw["escalation"]
    block["enabled"] = True
    for name, switch in block["roles"].items():
        switch["enabled"] = name in roles
    block["triggers"]["per_request"]["enabled"] = per_request
    block["triggers"]["failure_rate_window"]["enabled"] = window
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


def reserve(store: ClaudeCallLedger, call_id: str, job: str = "job-1", role: str = "planner"):
    return store.reserve_escalation(
        call_id,
        digest(call_id),
        role,
        job,
        BUDGET,  # type: ignore[arg-type]
        USD_CALL,
    )


def settle(store: ClaudeCallLedger, slot: Any, state: str, trigger: str = "per_request") -> None:
    if state != "cancelled":
        store.dispatch(slot)
    store.settle(slot, state, {"escalation_trigger": trigger})  # type: ignore[arg-type]


def record_window(store: ClaudeCallLedger, *, failed: int, total: int = 10, prefix: str = "w"):
    for index in range(total):
        store.record_local_outcome(f"{prefix}{index}", "planner", index < failed)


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


def overlaid(profile_name: str) -> dict[str, Any]:
    base = yaml.safe_load((ROOT / f"configs/{profile_name}.yaml").read_text(encoding="utf-8"))
    return merged(base, yaml.safe_load(OVERLAY.read_text(encoding="utf-8")))


# Configuration: every leaf has an override and a refusal (or is refusal-only by design).

VALUE_ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    "triggers.failure_rate_window.window_jobs": (
        500,
        (1, CLAUDE_ESCALATION_STORAGE_BOUND + 1, 10.0),
    ),
    "triggers.failure_rate_window.failure_threshold": (0.3, (0.0, 1.5, "0.5", True)),
    "triggers.failure_rate_window.cooldown_jobs": (
        250,
        (0, CLAUDE_ESCALATION_STORAGE_BOUND + 1),
    ),
    # Decision 314(1): the per-job cap and API-error stop are required configuration with no
    # source ceiling, so the overrides sit above the former 3/20 clamps.
    "budget.max_calls_per_job": (7, (0, -1, True, "3", 3.0)),
    # Decision 296a: the host share is bounded by the configured per-key ceiling (25 in the
    # profile); decision 312c: the ceiling itself is required configuration, at least the share.
    "budget.max_calls_per_day": (12, (2, 26)),
    "budget.max_calls_per_key_per_day": (60, (0, -1, 14, True, "25", 25.0)),
    # Decision 296b: 0 or 1 strict Claude repair; any other value is refused.
    "triggers.per_request.repair_attempts": (1, (2, -1, True, "1", 1.0)),
    "budget.max_api_errors": (35, (0, -1, True, "5", 5.0)),
    # Decision 242 review records: a relative child of runs/, never outside the project.
    "disagreement_directory": (
        "./runs/escalation-review",
        ("", "runs", "data/review", "../runs/review", "/runs/review", "C:/runs/review", 5),
    ),
}
SWITCH_ROWS = (
    "enabled",
    "roles.planner.enabled",
    "roles.prompt_enhancement.enabled",
    "roles.verification.enabled",
    "roles.count.enabled",
    "roles.concept_card.enabled",
    "roles.merged_vlm.enabled",
    "roles.merged_vlm_primary.enabled",
    "triggers.per_request.enabled",
    "triggers.failure_rate_window.enabled",
)
# model_id: refused unless approved and equal to claude.model_id (its override row is
# test_an_approved_escalation_model_override); audit is safety-bound refused (R-093, 202j).
REFUSAL_ONLY_ROWS = {
    "model_id": ("claude-sonnet-5-5", "claude-opus-5-5", "gpt-4o", "claude-haiku-5-5 "),
    "roles.audit.enabled": (True,),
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
ESCALATION_LEAVES = {*VALUE_ROWS, *SWITCH_ROWS, *REFUSAL_ONLY_ROWS, *ARM_ROWS}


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
    if key == "enabled":
        raw["enabled"] = False  # No role remains, so Claude itself must be off.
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
        with pytest.raises(ValidationError) as raised:
            ClaudeSettings.model_validate(raw)
        if key == "roles.audit.enabled":
            assert "claude-audit-escalation-unsupported" in str(raised.value)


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
    with pytest.raises(ValidationError, match="explicit trigger"):
        escalation_settings(per_request=False, window=False)
    with pytest.raises(ValidationError, match="per-job cap"):
        escalation_settings(max_calls_per_job=3, max_calls_per_day=2)
    raw = escalation_raw()
    raw["enabled"] = False
    with pytest.raises(ValidationError, match=r"claude\.enabled"):
        ClaudeSettings.model_validate(raw)
    raw = escalation_raw(roles=("verification",))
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
    assert not escalation.allows("concept_card") and not escalation.allows("merged_vlm")


def test_the_concept_card_role_is_required_and_needs_an_explicit_trigger() -> None:
    # Decision 372: the evaluation runner's Haiku cards are their own escalation role.
    configured = escalation_settings(roles=("concept_card",), window=False)
    assert configured.escalation.allows("concept_card")
    assert not any(configured.escalation.allows(role) for role in ROLES)
    with pytest.raises(ValidationError, match="explicit trigger"):
        escalation_settings(roles=("concept_card",), per_request=False, window=False)
    raw = escalation_raw()
    del raw["escalation"]["roles"]["concept_card"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)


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
    roles = (*ROLES, "audit", "concept_card", "merged_vlm")
    assert not any(getattr(escalation.roles, role).enabled for role in roles)
    assert not escalation.triggers.per_request.enabled
    assert escalation.triggers.per_request.repair_attempts == 0
    window = escalation.triggers.failure_rate_window
    assert (window.enabled, window.window_jobs, window.failure_threshold, window.cooldown_jobs) == (
        False,
        10,
        0.5,
        10,
    )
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
    # The overlay carries the 8 GB share; the H200 host sets its own 10 when it applies it.
    overlaid_claude = RuntimeSettings.model_validate(overlaid("dev")).claude
    assert overlaid_claude is not None
    assert overlaid_claude.escalation.budget.max_calls_per_day == shares["dev"]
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
            f"c{index}", digest(f"c{index}"), "planner", f"job-{index}", raised, USD_CALL
        )
        settle(store, slot, "succeeded")  # In-flight rows would also count toward the error stop.
    with pytest.raises(ClaudeBudgetExhaustedError):
        store.reserve_escalation("c60", digest("c60"), "planner", "job-60", raised, USD_CALL)
    # The escalation budget is not part of the ledger budget hash: the same file reopens under
    # the committed ceiling of 25 and its 60 rows keep refusing new calls.
    default = escalation_settings().escalation.budget
    assert default.max_calls_per_key_per_day == 25 and default.max_calls_per_day == 15
    with pytest.raises(ClaudeBudgetExhaustedError):
        ledger_at(tmp_path).reserve_escalation(
            "c61", digest("c61"), "planner", "job-61", default, USD_CALL
        )


def test_overlay_example_is_a_fragment_not_a_profile() -> None:
    fragment = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert "schema_version" not in fragment and "profile" not in fragment
    assert fragment["claude"]["escalation"]["roles"]["audit"]["enabled"] is False
    assert fragment["claude"]["escalation"]["budget"]["max_calls_per_day"] == 15
    assert fragment["claude"]["escalation"]["budget"]["max_calls_per_key_per_day"] == 25
    assert fragment["claude"]["escalation"]["triggers"]["per_request"]["repair_attempts"] == 1
    assert "at most 25" in OVERLAY.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_overlay_applies_to_each_committed_profile(name: str) -> None:
    settings = RuntimeSettings.model_validate(overlaid(name))
    claude = settings.claude
    assert claude is not None and claude.enabled and settings.policy.allow_cloud
    assert all(claude.escalation.allows(role) for role in ROLES)
    assert not claude.escalation.allows("audit")


def test_runtime_boundary_refusals() -> None:
    raw = overlaid("dev")
    raw["requirement_planner"]["gemini_fallback"]["enabled"] = True
    raw["requirement_planner"]["chain"] = [
        {"member": "local_vlm", "attempts": 2},
        {"member": "gemini"},
    ]
    with pytest.raises(ValidationError, match="excludes the Claude planner roles"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid("dev")
    raw["claude"]["roles"]["planner_fallback"]["enabled"] = True
    raw["requirement_planner"]["chain"] = [
        {"member": "local_vlm", "attempts": 2},
        {"member": "claude"},
    ]
    with pytest.raises(ValidationError, match="excludes the Claude planner roles"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid("dev")
    raw["claude"]["roles"]["verification"]["enabled"] = True
    raw["verification"] = verification_settings(
        "trust_all",
        provider_id="claude",
        model_id=raw["claude"]["model_id"],
        timeout_seconds=raw["claude"]["request_timeout_seconds"],
    )
    with pytest.raises(ValidationError, match="local verifier"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid("dev")
    raw["claude"]["escalation"]["roles"]["audit"]["enabled"] = True
    with pytest.raises(ValidationError, match="claude-audit-escalation-unsupported"):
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
        store.settle(evaluation, "cancelled", {"escalation_trigger": "per_request"})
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
        store.settle(slot, "no_response", {"escalation_trigger": "per_request"})
    store.dispatch(slot)
    store.settle(slot, "no_response", {"escalation_trigger": "per_request"})
    store.settle(slot, "no_response", {"escalation_trigger": "per_request"})  # Idempotent.
    with pytest.raises(ClaudeLedgerError):
        store.settle(slot, "succeeded", {"escalation_trigger": "per_request"})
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
                        request(call_id="busy"), dict, job_id="job-1", trigger="per_request"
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


def test_window_enters_routes_a_cooldown_and_returns_to_local(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    record_window(store, failed=5)
    assert store.route_escalation_job("w3", WINDOW) is False  # Already recorded locally.
    assert store.route_escalation_job("n0", WINDOW) is True
    assert store.route_escalation_job("n0", WINDOW) is True  # One decision per job.
    assert store.record_local_outcome("n0", "verification", True) is False
    assert all(store.route_escalation_job(f"n{index}", WINDOW) for index in range(1, 10))
    # Cooldown spent: back to local, and the old window no longer counts.
    assert store.route_escalation_job("n10", WINDOW) is False
    record_window(store, failed=0, prefix="fresh")
    assert store.route_escalation_job("n11", WINDOW) is False
    record_window(store, failed=5, total=5, prefix="bad")
    assert store.route_escalation_job("n12", WINDOW) is True


def test_window_below_threshold_or_partial_stays_local(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    record_window(store, failed=9, total=9)
    assert store.route_escalation_job("new-1", WINDOW) is False  # Fewer than 10 jobs.
    store.record_local_outcome("w9", "planner", False)
    assert store.route_escalation_job("new-2", WINDOW) is True  # 9 of the last 10.
    other = ledger_at(tmp_path / "other")
    # Interleaved passes hold the rate at 40 %: trigger (b) stays off (attack 4.1).
    for index in range(20):
        other.record_local_outcome(f"g{index}", "planner", index % 5 in {0, 1})
    assert other.route_escalation_job("gamed", WINDOW) is False


def test_window_counts_each_job_once_across_roles(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    for index in range(10):
        store.record_local_outcome(f"j{index}", "planner", False)
        store.record_local_outcome(f"j{index}", "verification", index < 5)
    assert store.route_escalation_job("next", WINDOW) is True


def test_window_state_survives_a_restart(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    record_window(store, failed=6)
    assert all(store.route_escalation_job(f"r{index}", WINDOW) for index in range(3))
    restarted = ledger_at(tmp_path)
    assert all(restarted.route_escalation_job(f"r{index}", WINDOW) for index in range(3, 10))
    assert restarted.route_escalation_job("r10", WINDOW) is False


def test_window_values_are_honoured(tmp_path: Path) -> None:
    store = ledger_at(tmp_path)
    window = ClaudeEscalationWindow(
        enabled=True, window_jobs=4, failure_threshold=0.75, cooldown_jobs=2
    )
    record_window(store, failed=2, total=4)
    assert store.route_escalation_job("a", window) is False  # 2 of 4 is below 0.75.
    record_window(store, failed=3, total=3, prefix="extra")
    assert store.route_escalation_job("b", window) is True  # 3 of the last 4.
    assert store.route_escalation_job("c", window) is True
    assert store.route_escalation_job("d", window) is False  # Cooldown of 2 spent.
    with pytest.raises(ClaudeLedgerError):
        store.route_escalation_job("e", window.model_copy(update={"enabled": False}))


# Counting through the client with a fake transport (correction 4).


@pytest.mark.asyncio
async def test_success_counts_toward_job_and_day_and_is_labelled(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message())
    completed = await controller.complete(
        request(call_id="ok"), dict, job_id="job-1", trigger="per_request"
    )
    assert completed.receipt["escalation_trigger"] == "per_request"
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
        await controller.complete(request(call_id="c"), dict, job_id="job-1", trigger="per_request")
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
        await controller.complete(request(call_id="c"), dict, job_id="job-1", trigger="per_request")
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
            request(call_id="slow"), dict, job_id="job-1", trigger="per_request", deadline=deadline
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
            trigger="per_request",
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
            request(call_id=f"c{index}"), dict, job_id="job-1", trigger="per_request"
        )
    with pytest.raises(PlannerProviderError) as raised:
        await controller.complete(
            request(call_id="c3"), dict, job_id="job-1", trigger="per_request"
        )
    assert raised.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert len(factory.client.calls) == 3


@pytest.mark.asyncio
async def test_cancellation_after_dispatch_stays_charged(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, 30.0)
    task = asyncio.create_task(
        controller.complete(request(call_id="c"), dict, job_id="job-1", trigger="per_request")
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
        controller.complete(request(call_id="c"), dict, job_id="job-1", trigger="per_request")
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
        tmp_path, message(), configured=escalation_settings(roles=("planner",))
    )
    for role in ("verification", "prompt_enhancement", "audit"):
        with pytest.raises(ClaudeSetupError):
            await controller.complete(
                request(role=role, call_id=f"c-{role}"),
                dict,
                job_id="job-1",
                trigger="per_request",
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
            request(role="prompt_enhancement", call_id="c"),
            dict,
            escalation=ClaudeEscalationTicket("job-1", "per_request"),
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
        await enabled.complete(request(role="prompt_enhancement", call_id="eval"), dict)
    assert factory.calls == [] and enabled_factory.calls == []


@pytest.mark.asyncio
async def test_audit_escalation_refuses_before_any_spend(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message())
    assert not controller.allows("audit") and not controller.per_request("audit")
    with pytest.raises(ClaudeSetupError):
        await controller.complete(
            request(role="audit", call_id="audit"), dict, job_id="job-1", trigger="per_request"
        )
    with pytest.raises(ClaudeSetupError):
        await controller.client.complete(
            request(role="audit", call_id="audit"),
            dict,
            escalation=ClaudeEscalationTicket("job-1", "per_request"),
        )
    assert factory.calls == [] and store.escalation_counts()["in_flight"] == 0


def test_runtime_composition_needs_every_switch(tmp_path: Path) -> None:
    from image_correction.config import resolve_runtime_settings

    paths(tmp_path)
    loader, factory = DummySecretLoader(), FakeFactory(FakeClient())
    raw = overlaid("dev")
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    for role in ROLES:
        composed = escalation_controller_from_settings(
            resolved,
            role,
            client_factory=factory,  # type: ignore[arg-type]
            secret_loader=loader,  # type: ignore[arg-type]
        )
        assert isinstance(composed, ClaudeEscalationController)
    assert escalation_controller_from_settings(resolved, "audit") is None  # type: ignore[arg-type]
    raw["claude"]["escalation"]["roles"]["verification"]["enabled"] = False
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    assert escalation_controller_from_settings(resolved, "verification") is None
    raw["claude"]["escalation"]["enabled"] = False
    raw["claude"]["enabled"] = False
    raw["requirement_planner"]["chain"] = [{"member": "local_vlm", "attempts": 2}]
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    assert escalation_controller_from_settings(resolved, "planner") is None
    assert loader.calls == 0 and factory.calls == []


def test_runtime_composes_the_planner_hook_without_reading_a_key(tmp_path: Path) -> None:
    import shutil

    from image_correction.config import resolve_runtime_settings
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

    paths(tmp_path)
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    raw = overlaid("dev")
    raw["correction"] = None
    without_partial_results(raw)
    loader, factory = DummySecretLoader(), FakeFactory(FakeClient())
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        claude_client_factory=factory,
        secret_loader=loader,
    )
    try:
        assert isinstance(runtime.planner._escalation, ClaudePlannerEscalation)
        assert runtime.planner._fallback is None
        assert loader.calls == 0 and not factory.calls
    finally:
        runtime.close()


# Planner hook.


def planner_service(controller: ClaudeEscalationController | None, qwen: ScriptedProvider):
    return make_requirement_planner_service(
        qwen=qwen,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        escalation=None if controller is None else ClaudePlannerEscalation(controller),
        primary_repair_attempts=0,
        max_attempts=4,
    )


PLAN_JOB = "job-plan"


def plain(*, allow_cloud: bool = True, job: str | None = PLAN_JOB) -> Any:
    """The planner fixture prompt without its enhanced part, so a full reply is trusted.

    The job id differs from the request id ``planner-1``, so the caps and the window
    provably key on the shared job id (F4).
    """

    return invocation(allow_cloud=allow_cloud).model_copy(
        update={"enhanced_prompt": None, "escalation_job_id": job}
    )


def routes(store: ClaudeCallLedger) -> list[tuple[str, ...]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute("SELECT * FROM claude_escalation_routes").fetchall()


def dropped_negation_payload() -> str:
    payload = json.loads(valid_payload())
    payload["coverage_complete"] = False
    payload["requirements"] = [
        item for item in payload["requirements"] if item["kind"] != "negative"
    ]
    return json.dumps(payload)


@pytest.mark.asyncio
async def test_planner_escalates_after_the_bounded_local_attempt(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.COMPLETE and result.fallback_used
    assert is_trusted_generation_ledger(result.ledger)
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    local_normal, local_repair, claude = result.ledger.planner_attempts
    # Local failure evidence is kept and unlabelled; the Claude attempt names itself.
    assert local_normal.provider_id == local_repair.provider_id == "qwen-requirement-planner"
    assert local_normal.escalation_trigger is None and local_repair.escalation_trigger is None
    assert local_normal.outcome is not PlannerAttemptOutcome.SUCCEEDED
    assert (claude.provider_id, claude.model_id, claude.runtime_revision) == (
        "claude",
        "claude-haiku-5-5",
        CLAUDE_RUNTIME_REVISION,
    )
    assert claude.attempt is PlannerAttemptKind.FALLBACK
    assert claude.escalation_trigger == "per_request"
    # The whole ledger is Claude's: no requirement is spliced from the failed local attempts.
    assert {item.source.extraction_method for item in result.ledger.requirements} == {
        ExtractionMethod.CLAUDE
    }
    assert store.escalation_counts(PLAN_JOB)["successful_24h"] == 1
    assert outcomes(store) == [(PLAN_JOB, "planner", 1)]
    assert len(factory.client.calls) == 1


@pytest.mark.asyncio
async def test_trusted_local_plan_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload()])
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.COMPLETE and not result.fallback_used
    assert is_trusted_generation_ledger(result.ledger)
    assert factory.calls == [] and outcomes(store) == [(PLAN_JOB, "planner", 0)]


@pytest.mark.asyncio
async def test_untrusted_complete_local_plan_escalates_and_keeps_the_local_ledger(
    tmp_path: Path,
) -> None:
    # "no hat" is left uncovered: status complete, coverage needs review.
    controller, store, _ = controller_for(tmp_path, anthropic.APIConnectionError(request=REQUEST))
    qwen = ScriptedProvider(
        PlannerProviderKind.LOCAL, [dropped_negation_payload(), dropped_negation_payload()]
    )
    result = await planner_service(controller, qwen).plan(plain())
    assert not is_trusted_generation_ledger(result.ledger) and result.fallback_used
    attempts = result.ledger.planner_attempts
    assert [item.provider_id for item in attempts][-1] == "claude"
    assert attempts[-1].escalation_trigger == "per_request"
    assert outcomes(store) == [(PLAN_JOB, "planner", 1)]
    assert store.escalation_counts(PLAN_JOB)["no_response_24h"] == 1


@pytest.mark.asyncio
async def test_schema_valid_claude_plan_that_drops_a_negation_stays_untrusted(
    tmp_path: Path,
) -> None:
    controller, store, _ = controller_for(tmp_path, message(dropped_negation_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain())
    # The model explicitly declares incomplete coverage; schema validity grants no trust.
    assert not is_trusted_generation_ledger(result.ledger)
    assert result.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert "no hat" not in {item.source.excerpt for item in result.ledger.requirements}
    claude = result.ledger.planner_attempts[-1]
    assert claude.escalation_trigger == "per_request" and claude.provider_id == "claude"
    assert claude.uncovered_word_segment_count == 0
    assert claude.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert store.escalation_counts()["successful_24h"] == 1  # Spent, but never trusted.


@pytest.mark.asyncio
async def test_planner_window_routes_to_claude_first(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message(valid_payload()))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.COMPLETE and qwen.calls == []
    assert is_trusted_generation_ledger(result.ledger)
    (claude,) = result.ledger.planner_attempts
    assert claude.escalation_trigger == "failure_rate_window"
    assert [job for job, _, _ in outcomes(store)].count(PLAN_JOB) == 0


@pytest.mark.asyncio
async def test_failed_window_escalation_runs_the_local_path(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message("{"))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload()])
    result = await planner_service(controller, qwen).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL]
    assert is_trusted_generation_ledger(result.ledger)
    claude, local = result.ledger.planner_attempts
    assert claude.escalation_trigger == "failure_rate_window" and local.escalation_trigger is None


@pytest.mark.asyncio
async def test_planner_without_cloud_permission_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    record_window(store, failed=10)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain(allow_cloud=False))
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW and not result.fallback_used
    assert factory.calls == [] and len(outcomes(store)) == 10
    # F2: the window was tripped, yet a no-cloud request takes no cooldown slot and its
    # ledger carries no escalation label (kills MR2, which ignored allow_cloud).
    assert routes(store) == []
    assert all(item.escalation_trigger is None for item in result.ledger.planner_attempts)


@pytest.mark.asyncio
async def test_planner_with_escalation_refuses_a_missing_job_id(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    service = planner_service(controller, qwen)
    with pytest.raises(ValueError, match="job id that every role shares"):
        await service.plan(plain(job=None))
    # Refused before admission: no slot, no local call, no window entry, no spend.
    assert service.snapshot().admitted == 0 and qwen.calls == []
    assert outcomes(store) == [] and factory.calls == []
    # Without escalation the id stays optional.
    plain_service = planner_service(None, ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"]))
    assert (await plain_service.plan(plain(job=None))).decision is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    [
        PlannerAttemptOutcome.RATE_LIMITED,
        PlannerAttemptOutcome.SAFETY_BLOCKED,
    ],
)
async def test_planner_refusals_never_enter_the_window_or_escalate(
    tmp_path: Path, outcome: PlannerAttemptOutcome
) -> None:
    """F5: only allowlisted model failures count; a refusal or a rate limit records nothing."""

    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [PlannerProviderError(outcome)])
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW and not result.fallback_used
    assert outcomes(store) == [] and factory.calls == []


def test_planner_escalation_owns_the_single_fallback_slot(tmp_path: Path) -> None:
    controller, _, _ = controller_for(tmp_path)
    hook = ClaudePlannerEscalation(controller)
    fallback = ScriptedProvider(PlannerProviderKind.GEMINI, [])
    with pytest.raises(ValueError, match="no other fallback"):
        make_requirement_planner_service(
            qwen=ScriptedProvider(PlannerProviderKind.LOCAL, []),
            fallback=fallback,
            fallback_enabled=True,
            include_source_image=False,
            escalation=hook,
            primary_repair_attempts=0,
            max_attempts=4,
        )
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


class LocalEnhancerDouble:
    """Labelled local enhancer lease: scripted replies per stage."""

    def __init__(self, script: dict[str, list[Any]]) -> None:
        self.script = {key: list(value) for key, value in script.items()}
        self.calls: list[str] = []

    def context(self) -> Any:
        @asynccontextmanager
        async def lease(_shutdown: float, _work: float) -> AsyncIterator[Any]:
            yield self

        return lease

    async def request_inline_completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs["stage"])
        step = self.script[kwargs["stage"]].pop(0)
        if isinstance(step, BaseException):
            raise step
        return SimpleNamespace(content=step, sha256=digest(step), model_identity="qwen35-2b")


async def enhance(
    controller: ClaudeEscalationController | None,
    local: LocalEnhancerDouble,
    *,
    job: str | None = "job-enh",
    reader: Any = None,
) -> Any:
    enhancer = PromptEnhancer(
        enhancement_settings(),
        client_context=local.context(),
        call_identity={
            "descriptor": {
                "provider_id": "qwen-requirement-planner",
                "model_id": "qwen35-2b",
                "runtime_revision": "r" * 40,
            }
        },
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        escalation=controller,
        model_text_reader=reader or clear_reader(),
    )
    with reading_job(ORIGINAL):
        return await enhancer.enhance(
            ORIGINAL,
            ledger=trusted_ledger(ORIGINAL),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="enh-1",
            escalation_job_id=job,
        )


@pytest.mark.asyncio
async def test_enhancer_escalation_runs_the_same_checks_and_labels_lineage(
    tmp_path: Path,
) -> None:
    controller, store, _ = controller_for(
        tmp_path, message(rewrite(EQUIVALENT)), message(reply(FOX_ITEMS))
    )
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt == EQUIVALENT
    lineage = result.lineage
    assert lineage["reason"] == "ledger_equivalence_verified"
    assert lineage["enhancer_provider_id"] == "claude"
    assert lineage["enhancer_model_id"] == "claude-haiku-5-5"
    label = lineage["escalation"]
    assert (label["trigger"], label["status"]) == ("per_request", "accepted")
    assert label["local_attempt"]["reason"] == "refused_service_unavailable"
    assert label["local_attempt"]["enhancer_provider_id"] == "qwen-requirement-planner"
    assert store.escalation_counts("job-enh")["successful_24h"] == 2
    assert outcomes(store) == [("job-enh", "prompt_enhancement", 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "candidate,items,reason",
    [
        (  # Dropped negation (attack 7.1 for the enhancer).
            "a red fox, twilight",
            (("entity", "fox"), ("attribute", "a red fox"), ("global", "twilight")),
            "candidate_count_or_negation_differs",
        ),
        (  # Count inversion (attack 7.2).
            "two red foxes, no hat, twilight",
            (
                ("entity", "foxes"),
                ("count", "two red foxes"),
                ("attribute", "red foxes"),
                ("entity", "hat"),
                ("negative", "no hat", 3),
                ("global", "twilight"),
            ),
            None,
        ),
        (  # Hallucinated identity (attack 7.3).
            "Iron Man as a red fox, no hat, twilight",
            (*FOX_ITEMS, ("identity", "Iron Man")),
            "candidate_requirements_differ",
        ),
        (  # Added entity, fully covered: the equivalence check itself refuses it.
            "a red fox, no hat, twilight, snowing",
            (*FOX_ITEMS, ("global", "snowing")),
            "candidate_requirements_differ",
        ),
    ],
)
async def test_wrong_claude_rewrites_fail_the_same_checks(
    tmp_path: Path, candidate: str, items: Any, reason: str | None
) -> None:
    controller, _, _ = controller_for(tmp_path, message(rewrite(candidate)), message(reply(items)))
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt is None
    lineage = result.lineage
    # The returned lineage describes the local attempt; Claude's sits under ``escalation``.
    assert lineage["reason"] == "refused_service_unavailable"
    assert lineage["enhancer_provider_id"] == "qwen-requirement-planner"
    claude_attempt = lineage["escalation"]["claude_attempt"]
    assert lineage["escalation"]["status"] == "failed"
    assert claude_attempt["enhancer_provider_id"] == "claude"
    if reason is None:
        assert claude_attempt["reason"].startswith("candidate_")
    else:
        assert claude_attempt["reason"] == reason


@pytest.mark.asyncio
async def test_a_claude_reader_failure_detail_never_follows_the_local_attempt_reason(
    tmp_path: Path,
) -> None:
    """The bounded reader detail describes only the attempt that observed the refusal."""
    import hashlib as _hashlib

    from image_correction.auto_reference_negation_judge import NegationJudgeReply
    from image_correction.model_text_reader import ModelTextReader
    from tests.support.model_text import FIXTURE_READER

    def inconsistent(**kwargs: Any) -> NegationJudgeReply:
        request = json.loads(kwargs["user_text"])
        content = json.dumps(
            {
                "request_sha256": request["request_sha256"],
                "binding_sha256": request["binding_sha256"],
                # Whole-text presence says present while no per-image answer mentions one.
                "fields": [
                    {
                        "field_id": item["field_id"],
                        "presence": "present",
                        "outside_roster": False,
                        "indexes": [],
                    }
                    for item in request["fields"]
                ],
            }
        )
        return NegationJudgeReply(
            content,
            _hashlib.sha256(content.encode()).hexdigest(),
            FIXTURE_READER.model_id,
            FIXTURE_READER.model_id,
        )

    base = clear_reader()
    reader = ModelTextReader(base.settings, FIXTURE_READER, inconsistent, base.max_envelope_bytes)
    controller, store, _ = controller_for(tmp_path, message(rewrite(EQUIVALENT)))
    record_window(store, failed=5)
    # Claude goes first (window route) and fails at the reader; the local attempt then ends on a
    # model failure that happens before any reader call.
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    result = await enhance(controller, local, reader=reader)
    assert result.enhanced_prompt is None
    lineage = result.lineage
    assert lineage["reason"] == "refused_service_unavailable"
    assert "reason_detail" not in lineage
    claude_attempt = lineage["escalation"]["claude_attempt"]
    assert claude_attempt["reason"] == "model_text_reader_reply_invalid"
    assert claude_attempt["reason_detail"] == "fields.0.presence_consistency"


@pytest.mark.asyncio
async def test_enhancer_window_routes_to_claude_first(tmp_path: Path) -> None:
    controller, store, _ = controller_for(
        tmp_path, message(rewrite(EQUIVALENT)), message(reply(FOX_ITEMS))
    )
    record_window(store, failed=5)
    local = LocalEnhancerDouble({})
    result = await enhance(controller, local)
    assert result.enhanced_prompt == EQUIVALENT and local.calls == []
    assert result.lineage["escalation"]["trigger"] == "failure_rate_window"
    assert result.lineage["escalation"]["local_attempt"] is None


@pytest.mark.asyncio
async def test_successful_local_enhancement_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    local = LocalEnhancerDouble(
        {REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(FOX_ITEMS)]}
    )
    result = await enhance(controller, local)
    assert result.enhanced_prompt == EQUIVALENT and "escalation" not in result.lineage
    assert factory.calls == [] and outcomes(store) == [("job-enh", "prompt_enhancement", 0)]


@pytest.mark.asyncio
async def test_enhancer_with_escalation_refuses_a_missing_job_id(tmp_path: Path) -> None:
    """F4: no per-call id may split one job's caps and window entry."""

    controller, store, factory = controller_for(tmp_path)
    local = LocalEnhancerDouble({REWRITE_STAGE: [rewrite(EQUIVALENT)]})
    with pytest.raises(ValueError, match="job id that every role shares"):
        await enhance(controller, local, job=None)
    assert local.calls == [] and outcomes(store) == [] and factory.calls == []
    # Without escalation the id stays optional.
    plain_local = LocalEnhancerDouble(
        {REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(FOX_ITEMS)]}
    )
    assert (await enhance(None, plain_local, job=None)).enhanced_prompt == EQUIVALENT


@pytest.mark.asyncio
# The codes come from the source vocabulary at run time (``non_escalating_codes``, defined at the
# end of the file): no hand-written copy is kept, so a code removed from or added to the client
# export is followed here and cannot leave a stale case.
async def test_enhancer_refusals_never_enter_the_window_or_escalate(tmp_path: Path) -> None:
    """F5: backpressure, setup and identity failures are not local model failures."""
    for code in non_escalating_codes():
        (tmp_path / code).mkdir()
        controller, store, factory = controller_for(tmp_path / code)
        local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError(code, "refused")]})
        result = await enhance(controller, local)
        assert result.enhanced_prompt is None, code
        assert result.lineage["reason"] == f"refused_{code}", code
        assert "escalation" not in result.lineage, code
        assert outcomes(store) == [] and factory.calls == [], code


@pytest.mark.asyncio
async def test_enhancement_client_refuses_reference_images(tmp_path: Path) -> None:
    controller, _, factory = controller_for(tmp_path, message())
    adapter = ClaudeEnhancementClient(controller, job_id="job-1", trigger="per_request")
    with pytest.raises(ClaudeSetupError):
        await adapter.request_inline_completion(
            system_text="s",
            user_text="u",
            images=(object(),),
            owner_run_id="run",
            stage=REWRITE_STAGE,
            response_schema={"type": "object"},
        )
    assert factory.calls == []


# Verification hook.


def verification_request():
    return _verification_request()


def qwen_settings() -> VisualVerifierSettings:
    return VisualVerifierSettings(
        verifier_provider_id="local",
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="full_payload_v06",
        verifier_model_id="qwen-model",
        max_response_bytes=1048576,
        max_prompt_bytes=294912,
        max_images=66,
    )


def claude_verifier_settings() -> VisualVerifierSettings:
    return VisualVerifierSettings(
        verifier_provider_id="claude",
        verifier_model_id="claude-haiku-5-5",
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="full_payload_v06",
        max_response_bytes=1048576,
        max_prompt_bytes=294912,
        max_images=66,
    )


def unverifiable_output() -> dict[str, Any]:
    output = valid_output()
    output["checks"][0] = {  # type: ignore[index]
        "requirement_id": "requirement-1",
        "status": "unverifiable",
        "evidence": "The emblem is too small to judge.",
    }
    output["recommendation"] = "review"
    return output


class LocalVerifierDouble:
    """Labelled local verifier: a real V06 report from a scripted reply, or an error."""

    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.calls = 0

    async def verify_live(self, request: Any, **_: Any) -> Any:
        self.calls += 1
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return await VisualVerifier(
            ROOT, qwen_settings(), RecordingTransport(self.outcome)
        ).verify_live(request)


REVIEW_DIR = "./runs/claude-provider/escalation-disagreements"


def visual_escalation(
    controller: ClaudeEscalationController,
    root: Path,
    store: VisualEvidenceStore,
    *,
    settings: VisualVerifierSettings | None = None,
) -> ClaudeVisualEscalation:
    """Escalation rooted in the test's own project root, so review records stay there."""

    prompts = root / "prompts" / "vlm"
    if not prompts.exists():
        shutil.copytree(ROOT / "prompts" / "vlm", prompts)
    return ClaudeVisualEscalation(
        controller,
        project_root=root,
        settings=settings or claude_verifier_settings(),
        evidence_store=store,
        disagreement_directory=REVIEW_DIR,
    )


def pipeline(
    controller: ClaudeEscalationController,
    local: LocalVerifierDouble,
    store: VisualEvidenceStore,
    root: Path,
    *,
    job: str = "job-v",
    escalation_attests: bool = True,
) -> PipelineVisualVerifier:
    return PipelineVisualVerifier(
        context=None,  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        verifier=local,  # type: ignore[arg-type]
        transport=SimpleNamespace(
            evidence_store=store,
            close=lambda: None,
        ),  # type: ignore[arg-type]
        provider_attests=True,
        escalation=visual_escalation(controller, root, store),
        escalation_attests=escalation_attests,
        escalation_job_id=job,
    )


def review_records(root: Path) -> list[dict[str, Any]]:
    directory = root / REVIEW_DIR
    if not directory.exists():
        return []
    return [
        json.loads(path.read_text(encoding="utf-8")) for path in sorted(directory.glob("*.json"))
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("local_kind", ["error", "unverifiable"])
async def test_verification_escalation_is_labelled_and_keeps_evidence_apart(
    tmp_path: Path, local_kind: str
) -> None:
    controller, store, _ = controller_for(tmp_path, message(json.dumps(valid_output())))
    evidence = VisualEvidenceStore()
    local = LocalVerifierDouble(
        VisualVerifierError("visual_verifier_unavailable", "down")
        if local_kind == "error"
        else unverifiable_output()
    )
    report = await pipeline(controller, local, evidence, tmp_path)._verify(
        verification_request(), None
    )
    provenance = report.provenance
    assert provenance.verifier_provider_id == "claude"
    assert provenance.verifier_model_id == "claude-haiku-5-5"
    label = provenance.escalation
    assert label is not None and label.trigger == "per_request"
    assert label.local_outcome == local_kind
    assert label.local_evidence_request_id == "verify-1"
    claude_id = "claude-escalation." + digest("verify-1")[:40]
    assert label.claude_evidence_request_id == claude_id
    assert label.local_error_code == (
        "visual_verifier_unavailable" if local_kind == "error" else None
    )
    if local_kind == "error":
        # No local verdict to merge: the report is Claude's alone.
        assert label.local_provenance is None and label.claude_filled == ()
    else:
        # Decision 242: Claude filled only the check the local verifier left unverifiable.
        assert label.local_provenance is not None
        assert label.local_provenance.verifier_provider_id == "local"
        assert [(ref.kind, ref.check_id) for ref in label.claude_filled] == [
            ("requirement", "requirement-1")
        ]
        assert label.disagreements == ()
        statuses = {check.requirement_id: check.status.value for check in report.payload.checks}
        assert statuses == {"requirement-1": "satisfied", "requirement-2": "not_applicable"}
        assert "Requirement requirement-1 could not be verified." not in (
            report.payload.uncertainties
        )
    assert evidence.for_request(claude_id) is not None
    assert evidence.for_request("verify-1") is None  # The local double registers nothing.
    assert outcomes(store) == [("job-v", "verification", 1)]
    assert store.escalation_counts("job-v")["successful_24h"] == 1
    assert review_records(tmp_path) == []  # Agreement writes no review record.


@pytest.mark.asyncio
async def test_usable_local_verdict_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    report = await pipeline(
        controller, LocalVerifierDouble(valid_output()), VisualEvidenceStore(), tmp_path
    )._verify(verification_request(), None)
    assert (
        report.provenance.verifier_provider_id == "local" and report.provenance.escalation is None
    )
    assert factory.calls == [] and outcomes(store) == [("job-v", "verification", 0)]


@pytest.mark.asyncio
async def test_preflight_errors_never_escalate_or_enter_the_window(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    local = LocalVerifierDouble(VisualVerifierError("visual_image_invalid", "bad input"))
    with pytest.raises(VisualVerifierError, match="bad input"):
        await pipeline(controller, local, VisualEvidenceStore(), tmp_path)._verify(
            verification_request(), None
        )
    assert factory.calls == [] and outcomes(store) == []


@pytest.mark.asyncio
async def test_failed_claude_verification_keeps_the_local_result(tmp_path: Path) -> None:
    status = anthropic.APIStatusError(
        "redacted", response=httpx2.Response(500, request=REQUEST), body=None
    )
    controller, store, _ = controller_for(tmp_path, status)
    local = LocalVerifierDouble(VisualVerifierError("visual_verifier_timeout", "late"))
    with pytest.raises(VisualVerifierError) as raised:
        await pipeline(controller, local, VisualEvidenceStore(), tmp_path)._verify(
            verification_request(), None
        )
    assert raised.value.code == "visual_verifier_timeout"
    assert store.escalation_counts("job-v")["api_errors_24h"] == 1


@pytest.mark.asyncio
async def test_schema_valid_but_incomplete_claude_verdict_is_refused(tmp_path: Path) -> None:
    incomplete = valid_output()
    incomplete["preservation_checks"] = []
    controller, store, _ = controller_for(tmp_path, message(json.dumps(incomplete)))
    report = await pipeline(
        controller, LocalVerifierDouble(unverifiable_output()), VisualEvidenceStore(), tmp_path
    )._verify(verification_request(), None)
    # The same frozen-registry validation refused Claude's reply; the local verdict stands.
    assert report.provenance.verifier_provider_id == "local"
    assert report.provenance.escalation is None
    assert store.escalation_counts("job-v")["successful_24h"] == 1


@pytest.mark.asyncio
async def test_verification_window_routes_to_claude_first(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message(json.dumps(valid_output())))
    record_window(store, failed=5)
    local = LocalVerifierDouble(valid_output())
    report = await pipeline(controller, local, VisualEvidenceStore(), tmp_path)._verify(
        verification_request(), None
    )
    label = report.provenance.escalation
    assert label is not None and local.calls == 0 and label.local_provenance is None
    assert (label.trigger, label.local_outcome, label.local_evidence_request_id) == (
        "failure_rate_window",
        "not_run",
        None,
    )


def test_verification_wiring_refusals(tmp_path: Path) -> None:
    controller, _, _ = controller_for(tmp_path)
    with pytest.raises(ValueError, match="exactly one job id"):
        PipelineVisualVerifier(
            context=None,  # type: ignore[arg-type]
            reviewed_plan=None,  # type: ignore[arg-type]
            authority=None,  # type: ignore[arg-type]
            verifier=None,  # type: ignore[arg-type]
            transport=None,  # type: ignore[arg-type]
            provider_attests=True,
            escalation=visual_escalation(controller, tmp_path, VisualEvidenceStore()),
        )
    with pytest.raises(ValueError, match="identity mismatch"):
        visual_escalation(controller, tmp_path, VisualEvidenceStore(), settings=qwen_settings())
    planner_only, _, _ = controller_for(
        tmp_path / "planner-only", configured=escalation_settings(roles=("planner",))
    )
    with pytest.raises(ValueError, match="not enabled"):
        visual_escalation(planner_only, tmp_path, VisualEvidenceStore())


def test_verification_factory_composes_only_with_the_role(tmp_path: Path) -> None:
    from image_correction.config import resolve_runtime_settings
    from image_correction.visual_composition import _verification_escalation

    paths(tmp_path)
    raw = overlaid("dev")
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    composed = _verification_escalation(resolved, VisualEvidenceStore())
    assert isinstance(composed, ClaudeVisualEscalation)
    raw["claude"]["escalation"]["roles"]["verification"]["enabled"] = False
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    assert _verification_escalation(resolved, VisualEvidenceStore()) is None


def test_local_failure_classification_is_an_allowlist() -> None:
    for code in (
        "visual_verifier_unavailable",
        "visual_verifier_timeout",
        "visual_json_invalid",
        "visual_verifier_output_invalid",
    ):
        assert local_verification_failed(None, VisualVerifierError(code, "x")) is True
    for code in ("visual_image_invalid", "claude_cloud_not_allowed", "unknown"):
        assert local_verification_failed(None, VisualVerifierError(code, "x")) is None
    assert local_verification_failed(None, None) is None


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


# Decision 242 (R-240): per-check merge of the local and the Claude verification.

REQUIREMENT_RANK = {"satisfied": 0, "unverifiable": 1, "violated": 2}
PRESERVATION_RANK = {"passed": 0, "unverifiable": 1, "failed": 2}
STRUCTURE_RANK = {"unchanged": 0, "unverified": 1, "changed": 2}
MERGE_REQUIREMENTS = (
    FrozenRequirement(requirement_id="r1", mandatory=True),
    FrozenRequirement(requirement_id="r2", mandatory=True),
    FrozenRequirement(requirement_id="r3", mandatory=False),
    FrozenRequirement(requirement_id="r4", mandatory=True, applicable=False),
)
MERGE_PRESERVATIONS = (
    FrozenPreservationGoal(preservation_id="p1", mandatory=True),
    FrozenPreservationGoal(preservation_id="p2", mandatory=False),
)
MERGE_CONTEXT = VerificationValidationContext(
    requirements=MERGE_REQUIREMENTS, preservation_goals=MERGE_PRESERVATIONS
)


def structure_of(verdict: str | None) -> dict[str, Any] | None:
    if verdict is None:
        return None
    return {
        "schema_version": "global-structure-v1",
        "source_inventory_complete": True,
        "candidate_inventory_complete": True,
        "objects": [
            {"object_id": "o1", "description": "a person", "source_count": 1, "candidate_count": 1}
        ],
        "protected_identity": "passed",
        "layout": {"unchanged": "passed", "changed": "failed", "unverified": "unverifiable"}[
            verdict
        ],
        "inventory_evidence": f"{verdict} inventory",
        "identity_evidence": f"{verdict} identity",
        "layout_evidence": f"{verdict} layout",
    }


def merge_payload(
    who: str,
    requirements: tuple[str, ...],
    preservations: tuple[str, ...],
    structure: str | None,
    *,
    issue: str | None = None,
) -> VerificationPayload:
    """A payload as the observation verifier writes it (its own uncertainty sentences)."""

    checks = [
        {"requirement_id": f"r{index}", "status": status, "evidence": f"{who} r{index} {status}"}
        for index, status in enumerate(requirements, start=1)
    ]
    checks.append({"requirement_id": "r4", "status": "not_applicable", "evidence": "n/a"})
    preservation_checks = [
        {"preservation_id": f"p{index}", "status": status, "evidence": f"{who} p{index} {status}"}
        for index, status in enumerate(preservations, start=1)
    ]
    uncertainties = [
        f"Requirement r{index} could not be verified."
        for index, status in enumerate(requirements, start=1)
        if status == "unverifiable"
    ] + [
        f"Preservation p{index} could not be verified."
        for index, status in enumerate(preservations, start=1)
        if status == "unverifiable"
    ]
    raw: dict[str, Any] = {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": checks,
        "preservation_checks": preservation_checks,
        "new_issues": []
        if issue is None
        else [{"description": f"{who} issue", "affected_requirement_ids": [], "severity": issue}],
        "uncertainties": uncertainties,
        "recommendation": "accept",
    }
    if structure is not None:
        raw["structural_comparison"] = structure_of(structure)
    return VerificationPayload.validate_payload(raw, context=MERGE_CONTEXT)


def expected_merge(local: str, claude: str, rank: dict[str, int]) -> tuple[str, bool, bool]:
    """The stated rule, written independently: (merged, Claude filled, disagreement)."""

    if rank[local] == 1:
        return claude, rank[claude] != 1, False
    merged = local if rank[local] >= rank[claude] else claude
    return merged, False, {rank[local], rank[claude]} == {0, 2}


_TECHNICAL: list[Any] = []


def gate_technical() -> Any:
    from tests.unit.test_result_gate import technical_report

    if not _TECHNICAL:
        _TECHNICAL.append(technical_report())
    return _TECHNICAL[0]


def merged_report(local: VerificationPayload, claude: VerificationPayload) -> Any:
    technical = gate_technical()
    digests = {
        "source_sha256": technical.source_sha256,
        "candidate_sha256": technical.candidate_sha256,
    }
    merge = merge_verification_payloads(local, claude, context=MERGE_CONTEXT)
    label = VerificationEscalation(
        trigger="per_request",
        local_outcome="unverifiable",
        local_evidence_request_id="verify-1",
        claude_evidence_request_id="claude-escalation.x",
        local_provenance=provenance_of("qwen", "qwen-model", **digests),
        claude_filled=merge.claude_filled,
        disagreements=tuple(item.check for item in merge.disagreements),
    )
    provenance = provenance_of("claude", "claude-haiku-5-5", escalation=label, **digests)
    return merge, VerificationReport(payload=merge.payload, provenance=provenance)


STATUS = st.sampled_from(sorted(REQUIREMENT_RANK))
PRESERVATION = st.sampled_from(sorted(PRESERVATION_RANK))
STRUCTURE = st.one_of(st.none(), st.sampled_from(sorted(STRUCTURE_RANK)))


@given(
    local_req=st.tuples(STATUS, STATUS, STATUS),
    claude_req=st.tuples(STATUS, STATUS, STATUS),
    local_pres=st.tuples(PRESERVATION, PRESERVATION),
    claude_pres=st.tuples(PRESERVATION, PRESERVATION),
    local_structure=STRUCTURE,
    claude_structure=STRUCTURE,
    require_structure=st.booleans(),
    mode=st.sampled_from([("semantic", False), ("pixel_exact", True), ("pixel_exact", False)]),
)
def test_merge_never_passes_a_failed_or_unjudged_check(
    local_req: tuple[str, ...],
    claude_req: tuple[str, ...],
    local_pres: tuple[str, ...],
    claude_pres: tuple[str, ...],
    local_structure: str | None,
    claude_structure: str | None,
    require_structure: bool,
    mode: tuple[str, bool],
) -> None:
    """Property over every local x Claude verdict combination, through the result gate.

    Every gate switch is drawn independently of the evidence: a consumer that does not
    evaluate a check (structure not required) must still never pass a failure or disagreement.
    """

    local = merge_payload("local", local_req, local_pres, local_structure)
    claude = merge_payload("claude", claude_req, claude_pres, claude_structure)
    merge, report = merged_report(local, claude)
    filled = {(ref.kind, ref.check_id) for ref in merge.claude_filled}
    conflicts = {(item.check.kind, item.check.check_id) for item in merge.disagreements}
    merged = {check.requirement_id: check.status.value for check in merge.payload.checks}
    assert merged["r4"] == "not_applicable"
    any_failed = False
    for index, (left, right) in enumerate(zip(local_req, claude_req, strict=True), start=1):
        status, fill, conflict = expected_merge(left, right, REQUIREMENT_RANK)
        assert merged[f"r{index}"] == status
        assert (("requirement", f"r{index}") in filled) == fill
        assert (("requirement", f"r{index}") in conflicts) == conflict
        # The invariant itself: a failure by either verifier never passes, and a pass
        # needs Claude's own pass with no local failure.
        if "violated" in (left, right):
            assert status == "violated"
            any_failed = True
        if status == "satisfied":
            assert right == "satisfied" and left != "violated"
    kept = {
        check.preservation_id: check.status.value for check in merge.payload.preservation_checks
    }
    for index, (left, right) in enumerate(zip(local_pres, claude_pres, strict=True), start=1):
        status, fill, conflict = expected_merge(left, right, PRESERVATION_RANK)
        assert kept[f"p{index}"] == status
        assert (("preservation", f"p{index}") in filled) == fill
        assert (("preservation", f"p{index}") in conflicts) == conflict
        if "failed" in (left, right):
            assert status == "failed"
            any_failed = True
    if local_structure is None and claude_structure is None:
        assert merge.payload.structural_comparison is None
    else:
        left_verdict = local_structure or "unverified"
        right_verdict = claude_structure or "unverified"
        verdict, fill, conflict = expected_merge(left_verdict, right_verdict, STRUCTURE_RANK)
        chosen = merge.payload.structural_comparison
        # An absent comparison is unverified; a present one names its verdict.
        assert ("unverified" if chosen is None else chosen.inventory_evidence.split()[0]) == (
            verdict
        )
        assert (("global_structure", "global_structure") in filled) == fill
        assert (("global_structure", "global_structure") in conflicts) == conflict
        if "changed" in (left_verdict, right_verdict):
            any_failed = True
    # Uncertainty sentences of checks Claude resolved are gone; every other one stays.
    resolved = {
        f"{'Requirement' if kind == 'requirement' else 'Preservation'} {check_id} "
        "could not be verified."
        for kind, check_id in filled
        if kind != "global_structure"
    }
    assert set(merge.payload.uncertainties) == (set(local.uncertainties) - resolved) | set(
        claude.uncertainties
    )
    decision = apply_result_gate(
        ResultGateInput(
            execution_status=CandidateExecutionStatus.READY,
            requirements=MERGE_REQUIREMENTS,
            preservation_goals=MERGE_PRESERVATIONS,
            preservation_mode=mode[0],  # type: ignore[arg-type]
            optional_policy=BLOCK_OPTIONAL_CHECKS,
            exact_pixel_evidence=mode[1],
            require_global_structure=require_structure,
            technical_report=gate_technical(),
            visual_report=report,
        )
    )
    if any_failed or conflicts:
        # A disagreement (or any failure) never passes acceptance.
        assert decision.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS


def test_merge_can_pass_only_when_claude_confirms_every_local_gap() -> None:
    local = merge_payload(
        "local", ("unverifiable", "satisfied", "satisfied"), ("passed", "passed"), None
    )
    claude = merge_payload("claude", ("satisfied",) * 3, ("passed", "passed"), None)
    merge, report = merged_report(local, claude)
    assert [(ref.kind, ref.check_id) for ref in merge.claude_filled] == [("requirement", "r1")]
    assert merge.payload.uncertainties == ()
    decision = apply_result_gate(
        ResultGateInput(
            execution_status=CandidateExecutionStatus.READY,
            requirements=MERGE_REQUIREMENTS,
            preservation_goals=MERGE_PRESERVATIONS,
            preservation_mode="semantic",
            optional_policy=BLOCK_OPTIONAL_CHECKS,
            technical_report=gate_technical(),
            visual_report=report,
        )
    )
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    # Issues and free-text uncertainties of either verifier are kept.
    with_issue = merge_payload(
        "local",
        ("unverifiable", "satisfied", "satisfied"),
        ("passed", "passed"),
        None,
        issue="blocking",
    )
    merge, _ = merged_report(with_issue, claude)
    assert [issue.description for issue in merge.payload.new_issues] == ["local issue"]


@pytest.mark.parametrize("require_structure", [False, True])
def test_gate_never_passes_a_report_that_records_a_disagreement(require_structure: bool) -> None:
    """The rule holds at the gate, whichever checks the caller evaluates (F1 class)."""

    local = merge_payload(
        "local", ("unverifiable", "satisfied", "satisfied"), ("passed", "passed"), "unchanged"
    )
    claude = merge_payload("claude", ("satisfied",) * 3, ("passed", "passed"), "unchanged")
    _, report = merged_report(local, claude)
    gate_input = ResultGateInput(
        execution_status=CandidateExecutionStatus.READY,
        requirements=MERGE_REQUIREMENTS,
        preservation_goals=MERGE_PRESERVATIONS,
        preservation_mode="semantic",
        optional_policy=BLOCK_OPTIONAL_CHECKS,
        require_global_structure=require_structure,
        technical_report=gate_technical(),
        visual_report=report,
    )
    assert apply_result_gate(gate_input).status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    label = report.provenance.escalation
    assert label is not None
    # A disagreement on a check the gate does not evaluate (here: nothing it reads).
    recorded = label.model_copy(
        update={"disagreements": (VerificationCheckRef(kind="requirement", check_id="r2"),)}
    )
    marked = report.model_copy(
        update={"provenance": report.provenance.model_copy(update={"escalation": recorded})}
    )
    decision = apply_result_gate(gate_input.model_copy(update={"visual_report": marked}))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert "verifier_disagreement" in decision.reason_codes


def test_gate_refuses_a_recorded_disagreement_when_no_structural_comparison_is_present() -> None:
    """Review N1: the record alone blocks the pass, with no structure comparison to read."""

    local = merge_payload("local", ("satisfied",) * 3, ("passed", "passed"), None)
    claude = merge_payload("claude", ("satisfied",) * 3, ("passed", "passed"), None)
    _, report = merged_report(local, claude)
    assert report.payload.structural_comparison is None
    label = report.provenance.escalation
    assert label is not None
    recorded = label.model_copy(
        update={"disagreements": (VerificationCheckRef(kind="requirement", check_id="r2"),)}
    )
    marked = report.model_copy(
        update={"provenance": report.provenance.model_copy(update={"escalation": recorded})}
    )
    gate_input = ResultGateInput(
        execution_status=CandidateExecutionStatus.READY,
        requirements=MERGE_REQUIREMENTS,
        preservation_goals=MERGE_PRESERVATIONS,
        preservation_mode="semantic",
        optional_policy=BLOCK_OPTIONAL_CHECKS,
        require_global_structure=False,
        technical_report=gate_technical(),
        visual_report=report,
    )
    assert apply_result_gate(gate_input).status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    decision = apply_result_gate(gate_input.model_copy(update={"visual_report": marked}))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert "verifier_disagreement" in decision.reason_codes


def test_merged_structure_disagreement_never_passes_when_structure_is_not_required() -> None:
    """The F1 probe: local unchanged, Claude changed, gate switch off."""

    local = merge_payload(
        "local", ("unverifiable", "satisfied", "satisfied"), ("passed", "passed"), "unchanged"
    )
    claude = merge_payload("claude", ("satisfied",) * 3, ("passed", "passed"), "changed")
    merge, report = merged_report(local, claude)
    assert [(item.check.kind, item.check.check_id) for item in merge.disagreements] == [
        ("global_structure", "global_structure")
    ]
    for require in (False, True):
        decision = apply_result_gate(
            ResultGateInput(
                execution_status=CandidateExecutionStatus.READY,
                requirements=MERGE_REQUIREMENTS,
                preservation_goals=MERGE_PRESERVATIONS,
                preservation_mode="semantic",
                optional_policy=BLOCK_OPTIONAL_CHECKS,
                require_global_structure=require,
                technical_report=gate_technical(),
                visual_report=report,
            )
        )
        assert decision.status is FinalResultStatus.NOT_COMPLETED
        assert "verifier_disagreement" in decision.reason_codes


def test_merge_refuses_reports_of_another_registry() -> None:
    local = merge_payload("local", ("satisfied",) * 3, ("passed", "passed"), None)
    other = VerificationValidationContext(
        requirements=MERGE_REQUIREMENTS[:3], preservation_goals=MERGE_PRESERVATIONS
    )
    with pytest.raises(VerificationMergeError):
        merge_verification_payloads(local, local, context=other)


def disagreement_output(requirement: str, preservation: str) -> dict[str, Any]:
    output = valid_output()
    output["checks"][0]["status"] = requirement  # type: ignore[index]
    output["checks"][0]["evidence"] = f"The emblem check is {requirement}."  # type: ignore[index]
    output["preservation_checks"][0]["status"] = preservation  # type: ignore[index]
    output["recommendation"] = "review"
    return output


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "local_status,claude_status",
    [("violated", "satisfied"), ("satisfied", "violated")],
)
async def test_disagreement_never_passes_and_writes_a_review_record(
    tmp_path: Path, local_status: str, claude_status: str
) -> None:
    claude_output = disagreement_output(claude_status, "passed")
    controller, store, _ = controller_for(tmp_path, message(json.dumps(claude_output)))
    # The unverifiable preservation check is what triggers the escalation.
    local = LocalVerifierDouble(disagreement_output(local_status, "unverifiable"))
    request = verification_request()
    report = await pipeline(controller, local, VisualEvidenceStore(), tmp_path)._verify(
        request, None
    )
    statuses = {check.requirement_id: check.status.value for check in report.payload.checks}
    assert statuses["requirement-1"] == "violated"  # The stricter verdict wins.
    assert report.payload.preservation_checks[0].status.value == "passed"  # Filled.
    label = report.provenance.escalation
    assert label is not None
    assert [(ref.kind, ref.check_id) for ref in label.disagreements] == [
        ("requirement", "requirement-1")
    ]
    assert [(ref.kind, ref.check_id) for ref in label.claude_filled] == [
        ("preservation", "preserve-1")
    ]
    (record,) = review_records(tmp_path)
    assert set(record) == {
        "schema_version",
        "job_id",
        "trigger",
        "source_sha256",
        "candidate_sha256",
        "check",
        "merged_status",
        "local",
        "claude",
    }
    assert record["schema_version"] == "claude-verification-disagreement-v1"
    assert (record["job_id"], record["trigger"]) == ("job-v", "per_request")
    assert record["candidate_sha256"] == request.candidate.descriptor.sha256
    assert record["source_sha256"] == request.source.descriptor.sha256
    assert record["check"] == {"kind": "requirement", "check_id": "requirement-1"}
    assert record["merged_status"] == "violated"
    assert record["local"] == {
        "verifier_provider_id": "local",
        "verifier_model_id": "qwen-model",
        "evidence_request_id": "verify-1",
        "status": local_status,
        "reason": f"The emblem check is {local_status}.",
    }
    assert record["claude"] == {
        "verifier_provider_id": "claude",
        "verifier_model_id": "claude-haiku-5-5",
        "evidence_request_id": "claude-escalation." + digest("verify-1")[:40],
        "status": claude_status,
        "reason": f"The emblem check is {claude_status}.",
    }
    # Content-free: no image bytes and no secret, only verdicts and reasons.
    raw = next((tmp_path / REVIEW_DIR).glob("*.json")).read_bytes()
    assert request.candidate.data not in raw and len(raw) < 4_096
    assert store.escalation_counts("job-v")["successful_24h"] == 1


def binding() -> Any:
    return DisagreementBinding(
        job_id="job-v",
        trigger="per_request",
        source_sha256="b" * 64,
        candidate_sha256="c" * 64,
        local_evidence_request_id="verify-1",
        claude_evidence_request_id="claude-escalation.x",
        local_verifier=("local", "qwen-model"),
        claude_verifier=("claude", "claude-haiku-5-5"),
    )


def test_review_records_replay_and_refuse_a_conflict(tmp_path: Path) -> None:
    local = merge_payload("local", ("violated",) * 3, ("passed", "passed"), None)
    claude = merge_payload("claude", ("satisfied",) * 3, ("passed", "passed"), None)
    merge = merge_verification_payloads(local, claude, context=MERGE_CONTEXT)
    root = paths(tmp_path)
    first = write_disagreement_records(root, REVIEW_DIR, binding(), merge.disagreements)
    assert len(first) == 3 and all(path.is_relative_to(tmp_path / "runs") for path in first)
    before = [path.read_bytes() for path in first]
    # A replay of the same merge rewrites nothing.
    assert write_disagreement_records(root, REVIEW_DIR, binding(), merge.disagreements) == first
    assert [path.read_bytes() for path in first] == before
    first[0].write_bytes(b"{}")
    with pytest.raises(ValueError, match="different disagreement record"):
        write_disagreement_records(root, REVIEW_DIR, binding(), merge.disagreements)
    # Paths outside runs/ refuse even if a caller bypasses the settings validation.
    for outside in ("../outside", "data/review"):
        with pytest.raises(ProjectPathError):
            write_disagreement_records(root, outside, binding(), merge.disagreements)


@pytest.mark.asyncio
async def test_unrecorded_or_misbound_merge_keeps_the_local_result(tmp_path: Path) -> None:
    claude_output = disagreement_output("satisfied", "passed")
    controller, store, _ = controller_for(
        tmp_path, message(json.dumps(claude_output)), message(json.dumps(claude_output))
    )
    # 1. The review record cannot be written (a conflicting file holds its name).
    claude_id = "claude-escalation." + digest("verify-1")[:40]
    name = digest(json.dumps(["job-v", claude_id, "requirement", "requirement-1"]))
    target = tmp_path / REVIEW_DIR / f"disagreement-{name}.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"{}")
    local = LocalVerifierDouble(disagreement_output("violated", "unverifiable"))
    report = await pipeline(controller, local, VisualEvidenceStore(), tmp_path)._verify(
        verification_request(), None
    )
    assert report.provenance.verifier_provider_id == "local"
    assert report.provenance.escalation is None
    assert report.payload.checks[0].status.value == "violated"
    # 2. The local report judged other candidate bytes: nothing is merged.

    class OtherCandidate(LocalVerifierDouble):
        async def verify_live(self, request: Any, **kwargs: Any) -> Any:
            other = request.model_copy(
                update={"candidate": image_payload("candidate-image", ImageRole.CANDIDATE, "green")}
            )
            return await super().verify_live(other, **kwargs)

    misbound = OtherCandidate(disagreement_output("satisfied", "unverifiable"))
    report = await pipeline(
        controller, misbound, VisualEvidenceStore(), tmp_path, job="job-w"
    )._verify(verification_request(), None)
    assert report.provenance.verifier_provider_id == "local"
    assert report.provenance.escalation is None
    assert len(review_records(tmp_path)) == 1  # Only the pre-existing conflicting file.
    assert store.escalation_counts()["successful_24h"] == 2  # Claude's calls stay charged.


class VerifySpy:
    """Counts every Claude verification attempt the pipeline makes, by trigger."""

    def __init__(self, escalation: ClaudeVisualEscalation) -> None:
        self.triggers: list[str] = []
        original = escalation.verify

        async def spy(*args: Any, **kwargs: Any) -> Any:
            self.triggers.append(kwargs["trigger"])
            return await original(*args, **kwargs)

        escalation.verify = spy  # type: ignore[method-assign]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["before_reservation", "after_dispatch"])
async def test_window_routed_job_never_adds_a_per_request_call(
    tmp_path: Path, failure: str
) -> None:
    """F3: whichever way the window-routed Claude call fails, local runs and nothing else."""

    controller, store, factory = controller_for(
        tmp_path,
        anthropic.APIConnectionError(request=REQUEST),
        anthropic.APIConnectionError(request=REQUEST),
    )
    record_window(store, failed=5)
    local = LocalVerifierDouble(unverifiable_output())
    verifier = pipeline(controller, local, VisualEvidenceStore(), tmp_path)
    assert verifier._escalation is not None
    spy = VerifySpy(verifier._escalation)
    deadline = time.monotonic() - 1.0 if failure == "before_reservation" else None
    report = await verifier._verify(verification_request(), deadline)
    assert spy.triggers == ["failure_rate_window"]
    assert report.provenance.verifier_provider_id == "local" and local.calls == 1
    sent = 0 if failure == "before_reservation" else 1
    assert len(factory.client.calls) == sent
    assert store.escalation_counts("job-v")["no_response_24h"] == sent
    # The window owns a routed job: no local outcome is recorded for it.
    assert [job for job, _, _ in outcomes(store)].count("job-v") == 0
    # A second verification call of the same routed job is still not per-request.
    await verifier._verify(
        verification_request().model_copy(update={"request_id": "verify-1.second"}), deadline
    )
    assert "per_request" not in spy.triggers


@pytest.mark.asyncio
async def test_one_job_id_spans_every_role(tmp_path: Path) -> None:
    """F4: planner, enhancer and verification share one job: one cap, one window entry."""

    controller, store, factory = controller_for(
        tmp_path,
        message(valid_payload()),
        message(rewrite(EQUIVALENT)),
        message(reply(FOX_ITEMS)),
        message(json.dumps(valid_output())),
    )
    job = "job-shared"
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    planned = await planner_service(controller, qwen).plan(plain(job=job))
    assert planned.fallback_used
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    enhanced = await enhance(controller, local, job=job)
    assert enhanced.enhanced_prompt == EQUIVALENT
    report = await pipeline(
        controller,
        LocalVerifierDouble(unverifiable_output()),
        VisualEvidenceStore(),
        tmp_path,
        job=job,
    )._verify(verification_request(), None)
    # The per-job cap (3) is spent by the planner (1) and the enhancer (2): verification
    # is refused before dispatch and its local result stands.
    assert report.provenance.verifier_provider_id == "local"
    assert len(factory.client.calls) == 3
    assert store.escalation_counts(job)["successful_24h"] == 3
    rows = outcomes(store)
    assert {row[0] for row in rows} == {job}
    assert sorted(row[1] for row in rows) == ["planner", "prompt_enhancement", "verification"]


@pytest.mark.asyncio
async def test_generation_planning_passes_the_job_id(tmp_path: Path) -> None:
    from image_correction.generation_planning import plan_generation_prompt
    from image_correction.generation_retrieval import plan_caller_enhanced_keywords

    controller, store, _ = controller_for(
        tmp_path, message(valid_payload()), message(valid_payload())
    )
    raw = "A red fox with exactly two tails and no hat."
    service = planner_service(controller, ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"]))
    with pytest.raises(ValueError, match="job id"):
        await plan_generation_prompt(
            service, request_id="gen-1", original_prompt=raw, allow_cloud=True
        )
    ledger = await plan_generation_prompt(
        service,
        request_id="gen-1",
        original_prompt=raw,
        allow_cloud=True,
        escalation_job_id="job-gen",
    )
    assert ledger.planner_attempts[-1].escalation_trigger == "per_request"
    service = planner_service(controller, ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"]))
    plan = await plan_caller_enhanced_keywords(
        service,
        request_id="gen-1",
        caller_enhanced_prompt=raw,
        allow_cloud=True,
        budget_calls=1,
        escalation_job_id="job-gen",
    )
    assert plan.calls == 1
    # Both calls counted against the generation job, never the suffixed planner id.
    assert {row[0] for row in outcomes(store)} == {"job-gen"}
    assert store.escalation_counts("job-gen")["successful_24h"] == 2


# Decision 707: a model that answered unusably is a local model failure. These tests sit at the
# end of the file so no line anchor pinned earlier in it moves.
def _exported_and_escalating() -> tuple[list[str], list[str]]:
    """Split the client export by the enhancer's own set of local model failures.

    Both sides are read from the source (``qwen_client.QWEN_CLIENT_FAILURE_CODES`` and
    ``prompt_enhancement._LOCAL_MODEL_FAILURE_REASONS``), so the cases follow the vocabulary.
    """

    from image_correction import prompt_enhancement, qwen_client

    model_failures = prompt_enhancement._LOCAL_MODEL_FAILURE_REASONS
    codes = sorted(qwen_client.QWEN_CLIENT_FAILURE_CODES)
    return (
        [code for code in codes if f"refused_{code}" in model_failures],
        [code for code in codes if f"refused_{code}" not in model_failures],
    )


def escalating_codes() -> list[str]:
    return _exported_and_escalating()[0]


def non_escalating_codes() -> list[str]:
    return _exported_and_escalating()[1]


MODEL_ANSWER_CODES = escalating_codes()


@pytest.mark.asyncio
@pytest.mark.parametrize("code", MODEL_ANSWER_CODES)
async def test_a_model_answer_failure_enters_the_window_and_escalates(
    tmp_path: Path, code: str
) -> None:
    controller, store, factory = controller_for(
        tmp_path, message(rewrite(EQUIVALENT)), message(reply(FOX_ITEMS))
    )
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError(code, "unusable answer")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt == EQUIVALENT
    label = result.lineage["escalation"]
    assert (label["trigger"], label["status"]) == ("per_request", "accepted")
    assert label["local_attempt"]["reason"] == f"refused_{code}"
    assert outcomes(store) == [("job-enh", "prompt_enhancement", 1)]
    assert len(factory.client.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("code", MODEL_ANSWER_CODES)
@pytest.mark.parametrize(
    "switches, recorded",
    [
        # The role is off: nothing is recorded and nothing is sent.
        ({"roles": ("planner", "verification")}, []),
        # The role is on but trigger (a) is off: the failure still counts, nothing is sent.
        ({"per_request": False}, [("job-enh", "prompt_enhancement", 1)]),
    ],
    ids=["role-off", "per-request-off"],
)
async def test_a_model_answer_failure_is_refused_escalation_when_the_route_is_off(
    tmp_path: Path, code: str, switches: dict[str, Any], recorded: list[Any]
) -> None:
    controller, store, factory = controller_for(
        tmp_path, configured=escalation_settings(**switches)
    )
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError(code, "unusable answer")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt is None and result.lineage["reason"] == f"refused_{code}"
    assert "escalation" not in result.lineage
    assert outcomes(store) == recorded and factory.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("code", MODEL_ANSWER_CODES)
async def test_a_model_answer_failure_is_refused_escalation_when_the_job_budget_is_spent(
    tmp_path: Path, code: str
) -> None:
    controller, store, factory = controller_for(
        tmp_path, configured=escalation_settings(max_calls_per_job=1)
    )
    # One call of this job is already reserved: the profile's per-job cap of 1 is spent.
    assert reserve(store, "spent-1", job="job-enh", role="prompt_enhancement") is not None
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError(code, "unusable answer")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt is None and result.lineage["reason"] == f"refused_{code}"
    label = result.lineage["escalation"]
    assert label["status"] == "failed" and label["claude_attempt"]["reason"].startswith("claude_")
    # A client object may exist, but no request was sent and no second call was reserved.
    assert factory.client.calls == []
    assert outcomes(store) == [("job-enh", "prompt_enhancement", 1)]


def test_the_vocabulary_split_has_both_sides_and_covers_the_export() -> None:
    from image_correction import qwen_client

    escalating, staying = escalating_codes(), non_escalating_codes()
    assert escalating and staying and not set(escalating) & set(staying)
    assert set(escalating) | set(staying) == qwen_client.QWEN_CLIENT_FAILURE_CODES


@pytest.mark.asyncio
async def test_a_code_outside_the_vocabulary_is_unknown_and_never_escalates(tmp_path: Path) -> None:
    from image_correction import prompt_enhancement, qwen_client

    code = "code_outside_the_client_vocabulary"
    assert code not in qwen_client.QWEN_CLIENT_FAILURE_CODES
    assert "refused_unknown" not in prompt_enhancement._LOCAL_MODEL_FAILURE_REASONS
    controller, store, factory = controller_for(tmp_path)
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError(code, "refused")]})
    result = await enhance(controller, local)
    assert result.enhanced_prompt is None and result.lineage["reason"] == "refused_unknown"
    assert "escalation" not in result.lineage
    assert outcomes(store) == [] and factory.calls == []


@pytest.mark.asyncio
async def test_verification_escalation_preserves_nested_frozen_mappings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import MappingProxyType

    from image_correction.immutables import deep_thaw
    from image_correction.visual_verifier import VisualVerificationRequest

    base = verification_request()
    nested_knowledge: dict[str, Any] = {
        "standard-1": {
            "applicability": "applied",
            "rules": ["emblem", "geometry"],
            "meta": {"tier": 1},
        }
    }
    nested_regions: dict[str, Any] = {
        "region-1": {
            "support_kind": "visible",
            "description": "Visible cap emblem area.",
            "requirement_ids": ["requirement-1", "requirement-2"],
            "edit_ids": ["edit-1"],
        }
    }
    fields = {name: getattr(base, name) for name in VisualVerificationRequest.model_fields}
    fields["applicable_knowledge"] = nested_knowledge
    fields["region_scope_summary"] = nested_regions
    rich_request = VisualVerificationRequest(**fields)

    captured: list[VisualVerificationRequest] = []
    real_verify_live = VisualVerifier.verify_live

    async def spy_verify_live(
        self: VisualVerifier,
        req: VisualVerificationRequest,
        *,
        deadline_monotonic: float | None = None,
    ) -> Any:
        captured.append(req)
        return await real_verify_live(self, req, deadline_monotonic=deadline_monotonic)

    monkeypatch.setattr(VisualVerifier, "verify_live", spy_verify_live)

    controller, _, _ = controller_for(tmp_path, message(json.dumps(valid_output())))
    escalation = visual_escalation(controller, tmp_path, VisualEvidenceStore())
    report = await escalation.verify(
        rich_request,
        job_id="job-v",
        trigger="per_request",
        local_report=None,
        local_error=VisualVerifierError("visual_verifier_unavailable", "down"),
    )
    assert report.provenance.verifier_provider_id == "claude"
    assert len(captured) == 1
    rebuilt = captured[0]
    assert rebuilt.request_id == "claude-escalation." + digest(rich_request.request_id)[:40]
    assert rebuilt.allow_cloud is True
    assert isinstance(rebuilt.applicable_knowledge, MappingProxyType)
    assert isinstance(rebuilt.applicable_knowledge["standard-1"], MappingProxyType)
    assert isinstance(rebuilt.applicable_knowledge["standard-1"]["rules"], tuple)
    assert isinstance(rebuilt.applicable_knowledge["standard-1"]["meta"], MappingProxyType)
    assert deep_thaw(rebuilt.applicable_knowledge) == nested_knowledge
    assert isinstance(rebuilt.region_scope_summary, MappingProxyType)
    assert isinstance(rebuilt.region_scope_summary["region-1"], MappingProxyType)
    assert isinstance(rebuilt.region_scope_summary["region-1"]["requirement_ids"], tuple)
    assert isinstance(rebuilt.region_scope_summary["region-1"]["edit_ids"], tuple)
    assert deep_thaw(rebuilt.region_scope_summary) == nested_regions
