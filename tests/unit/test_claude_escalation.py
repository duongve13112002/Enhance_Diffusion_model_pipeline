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
    CLAUDE_RUNTIME_REVISION,
    ClaudeEscalationBudget,
    ClaudeEscalationSettings,
    ClaudeEscalationWindow,
    ClaudeSettings,
)
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalation,
    local_verification_failed,
)
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.generation_planning import is_trusted_generation_ledger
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
    RequirementPlannerService,
)
from image_correction.verification_contracts import (
    VerificationEscalation,
    VerificationProvenance,
)
from image_correction.visual_composition import PipelineVisualVerifier, VisualEvidenceStore
from image_correction.visual_verifier import (
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.config_factories import verification_settings
from tests.unit.claude_fixtures import (
    ROOT,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    client,
    message,
    paths,
    profile,
    request,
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
from tests.unit.test_visual_verifier import RecordingTransport, valid_output
from tests.unit.test_visual_verifier import verification_request as _verification_request

ROLES = ("planner", "prompt_enhancement", "verification")
BUDGET = ClaudeEscalationBudget(max_calls_per_job=3, max_calls_per_day=20, max_api_errors=20)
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
    return store.reserve_escalation(call_id, digest(call_id), role, job, BUDGET)  # type: ignore[arg-type]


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
    "triggers.failure_rate_window.window_jobs": (20, (1, 101, 10.0)),
    "triggers.failure_rate_window.failure_threshold": (0.3, (0.0, 1.5, "0.5", True)),
    "triggers.failure_rate_window.cooldown_jobs": (5, (0, 101)),
    "budget.max_calls_per_job": (2, (0, 4, True)),
    "budget.max_calls_per_day": (10, (2, 21)),
    "budget.max_api_errors": (5, (0, 21)),
}
SWITCH_ROWS = (
    "enabled",
    "roles.planner.enabled",
    "roles.prompt_enhancement.enabled",
    "roles.verification.enabled",
    "triggers.per_request.enabled",
    "triggers.failure_rate_window.enabled",
)
# Safety-bound: Haiku is the only admitted model and audit is refused (R-093, 202j).
REFUSAL_ONLY_ROWS = {
    "model_id": ("claude-sonnet-5-5", "claude-opus-5-5", "gpt-4o", "claude-haiku-5-5 "),
    "roles.audit.enabled": (True,),
}
ESCALATION_LEAVES = {*VALUE_ROWS, *SWITCH_ROWS, *REFUSAL_ONLY_ROWS}


def _leaves(value: dict[str, Any], prefix: str = "") -> set[str]:
    result: set[str] = set()
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else key
        result.update(_leaves(item, name) if isinstance(item, dict) else {name})
    return result


def test_every_escalation_leaf_has_a_tracked_row() -> None:
    assert _leaves(profile()["escalation"]) == ESCALATION_LEAVES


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


def test_haiku_only_and_cross_field_refusals() -> None:
    raw = escalation_raw()
    raw["model_id"] = "claude-sonnet-5-5"
    with pytest.raises(ValidationError, match="claude-haiku-5-5"):
        ClaudeSettings.model_validate(raw)
    # Evaluation keeps its own model choice while escalation is off.
    raw["escalation"]["enabled"] = False
    raw["roles"]["planner_primary"]["enabled"] = True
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


def test_audit_and_unknown_roles_are_never_admitted() -> None:
    escalation = escalation_settings().escalation
    assert isinstance(escalation, ClaudeEscalationSettings)
    assert all(escalation.allows(role) for role in ROLES)
    assert not escalation.allows("audit") and not escalation.allows("planner_primary")


@pytest.mark.parametrize("name", ["dev", "linux-h200", "claude-vlm.example"])
def test_committed_profiles_keep_escalation_off(name: str) -> None:
    resolved = load_runtime_settings(f"configs/{name}.yaml", ROOT)
    claude = resolved.settings.claude
    assert claude is not None
    escalation = claude.escalation
    assert not escalation.enabled and escalation.model_id == "claude-haiku-5-5"
    assert not any(getattr(escalation.roles, role).enabled for role in (*ROLES, "audit"))
    assert not escalation.triggers.per_request.enabled
    window = escalation.triggers.failure_rate_window
    assert (window.enabled, window.window_jobs, window.failure_threshold, window.cooldown_jobs) == (
        False,
        10,
        0.5,
        10,
    )
    budget = escalation.budget
    assert (budget.max_calls_per_job, budget.max_calls_per_day, budget.max_api_errors) == (
        3,
        20,
        20,
    )


def test_overlay_example_is_a_fragment_not_a_profile() -> None:
    fragment = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert "schema_version" not in fragment and "profile" not in fragment
    assert fragment["claude"]["escalation"]["roles"]["audit"]["enabled"] is False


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
    with pytest.raises(ValidationError, match="excludes the Claude planner roles"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid("dev")
    raw["claude"]["roles"]["planner_fallback"]["enabled"] = True
    with pytest.raises(ValidationError, match="excludes the Claude planner roles"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid("dev")
    raw["claude"]["roles"]["verification"]["enabled"] = True
    raw["verification"] = verification_settings(
        "trust_all",
        provider_id="claude-api",
        model_id=raw["claude"]["model_id"],
        timeout_seconds=raw["claude"]["request_timeout_seconds"],
    )
    with pytest.raises(ValidationError, match="local Qwen verifier"):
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
    evaluation = store.reserve("eval-1", digest("eval-1"), "planner")
    store.dispatch(evaluation)
    store.settle(evaluation, "succeeded")
    assert store.counts()["successful"] == 1
    assert store.escalation_counts()["successful_24h"] == 3
    # The trigger label is required on escalation rows and refused on evaluation rows.
    evaluation = store.reserve("eval-2", digest("eval-2"), "planner")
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
    evaluation = store.reserve("eval-1", digest("eval-1"), "planner")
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
        store.reserve_escalation("audit", digest("audit"), "audit", "job-1", BUDGET)


def test_ledger_busy_timeout_refuses_without_dispatch(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message())
    store._settings = store._settings.model_copy(update={"busy_timeout_ms": 50})
    with closing(sqlite3.connect(store._path, isolation_level=None)) as holder:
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
from image_correction.paths import ProjectPaths
root, ledger_json, budget_json, name, gate = sys.argv[1:6]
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
            call, hashlib.sha256(call.encode()).hexdigest(), 'planner', job, budget)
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
                child.communicate()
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
    while not factory.client.calls:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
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
            ClaudeEscalationController(enabled, enabled_store, allow_cloud=allow_cloud)  # type: ignore[arg-type]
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
    return RequirementPlannerService(
        qwen=qwen,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=2,
        max_uncovered_unit_fraction=0.34,
        escalation=None if controller is None else ClaudePlannerEscalation(controller),
    )


def plain(*, allow_cloud: bool = True) -> Any:
    """The planner fixture prompt without its enhanced part, so a full reply is trusted."""

    return invocation(allow_cloud=allow_cloud).model_copy(update={"enhanced_prompt": None})


def dropped_negation_payload() -> str:
    payload = json.loads(valid_payload())
    payload["requirements"] = [
        item for item in payload["requirements"] if item["kind"] != "negative"
    ]
    return json.dumps(payload)


@pytest.mark.asyncio
async def test_planner_escalates_after_the_bounded_local_attempt(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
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
        "claude-api",
        "claude-haiku-5-5",
        CLAUDE_RUNTIME_REVISION,
    )
    assert claude.attempt is PlannerAttemptKind.FALLBACK
    assert claude.escalation_trigger == "per_request"
    # The whole ledger is Claude's: no requirement is spliced from the failed local attempts.
    assert {item.source.extraction_method for item in result.ledger.requirements} == {
        ExtractionMethod.CLAUDE
    }
    assert store.escalation_counts("planner-1")["successful_24h"] == 1
    assert outcomes(store) == [("planner-1", "planner", 1)]
    assert len(factory.client.calls) == 1


@pytest.mark.asyncio
async def test_trusted_local_plan_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, [valid_payload()])
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.COMPLETE and not result.fallback_used
    assert is_trusted_generation_ledger(result.ledger)
    assert factory.calls == [] and outcomes(store) == [("planner-1", "planner", 0)]


@pytest.mark.asyncio
async def test_untrusted_complete_local_plan_escalates_and_keeps_the_local_ledger(
    tmp_path: Path,
) -> None:
    # "no hat" is left uncovered: status complete, coverage needs review.
    controller, store, _ = controller_for(tmp_path, anthropic.APIConnectionError(request=REQUEST))
    qwen = ScriptedProvider(
        PlannerProviderKind.QWEN, [dropped_negation_payload(), dropped_negation_payload()]
    )
    result = await planner_service(controller, qwen).plan(plain())
    assert not is_trusted_generation_ledger(result.ledger) and result.fallback_used
    attempts = result.ledger.planner_attempts
    assert [item.provider_id for item in attempts][-1] == "claude-api"
    assert attempts[-1].escalation_trigger == "per_request"
    assert outcomes(store) == [("planner-1", "planner", 1)]
    assert store.escalation_counts("planner-1")["no_response_24h"] == 1


@pytest.mark.asyncio
async def test_schema_valid_claude_plan_that_drops_a_negation_stays_untrusted(
    tmp_path: Path,
) -> None:
    controller, store, _ = controller_for(tmp_path, message(dropped_negation_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain())
    # The same coverage analysis as for a local plan: schema validity is not trust.
    assert not is_trusted_generation_ledger(result.ledger)
    assert result.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert "no hat" not in {item.source.excerpt for item in result.ledger.requirements}
    claude = result.ledger.planner_attempts[-1]
    assert claude.escalation_trigger == "per_request" and claude.provider_id == "claude-api"
    assert claude.uncovered_word_segment_count == 1
    assert store.escalation_counts()["successful_24h"] == 1  # Spent, but never trusted.


@pytest.mark.asyncio
async def test_planner_window_routes_to_claude_first(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message(valid_payload()))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, [])
    result = await planner_service(controller, qwen).plan(plain())
    assert result.decision is PlannerServiceDecision.COMPLETE and qwen.calls == []
    assert is_trusted_generation_ledger(result.ledger)
    (claude,) = result.ledger.planner_attempts
    assert claude.escalation_trigger == "failure_rate_window"
    assert [job for job, _, _ in outcomes(store)].count("planner-1") == 0


@pytest.mark.asyncio
async def test_failed_window_escalation_runs_the_local_path(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message("{"))
    record_window(store, failed=5)
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, [valid_payload()])
    result = await planner_service(controller, qwen).plan(plain())
    assert qwen.calls == [PlannerAttemptKind.NORMAL]
    assert is_trusted_generation_ledger(result.ledger)
    claude, local = result.ledger.planner_attempts
    assert claude.escalation_trigger == "failure_rate_window" and local.escalation_trigger is None


@pytest.mark.asyncio
async def test_planner_without_cloud_permission_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(valid_payload()))
    record_window(store, failed=10)
    qwen = ScriptedProvider(PlannerProviderKind.QWEN, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain(allow_cloud=False))
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW and not result.fallback_used
    assert factory.calls == [] and len(outcomes(store)) == 10


def test_planner_escalation_owns_the_single_fallback_slot(tmp_path: Path) -> None:
    controller, _, _ = controller_for(tmp_path)
    hook = ClaudePlannerEscalation(controller)
    fallback = ScriptedProvider(PlannerProviderKind.GEMINI_FLASH_LITE, [])
    with pytest.raises(ValueError, match="no other fallback"):
        RequirementPlannerService(
            qwen=ScriptedProvider(PlannerProviderKind.QWEN, []),
            fallback=fallback,
            fallback_enabled=True,
            include_source_image=False,
            max_atomic_excerpt_units=4,
            min_blocking_uncovered_run_units=2,
            max_uncovered_unit_fraction=0.1,
            escalation=hook,
        )
    with pytest.raises(ValidationError):
        PlannerAttemptEvidence(
            provider_id="claude-api",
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
        return SimpleNamespace(content=step, sha256=digest(step))


async def enhance(controller: ClaudeEscalationController | None, local: LocalEnhancerDouble) -> Any:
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
    )
    return await enhancer.enhance(
        ORIGINAL,
        ledger=trusted_ledger(ORIGINAL),
        budget=GeneratorTokenizerDouble(),
        generator_identity=GeneratorTokenizerDouble.identity,
        generator_limit=GENERATOR_LIMIT,
        request_id="enh-1",
        escalation_job_id="job-enh",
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
    assert lineage["enhancer_provider_id"] == "claude-api"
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
                ("negative", "no hat"),
                ("global", "twilight"),
            ),
            None,
        ),
        (  # Hallucinated identity (attack 7.3).
            "Iron Man as a red fox, no hat, twilight",
            (*FOX_ITEMS, ("identity", "Iron Man")),
            "candidate_ledger_untrusted",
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
    assert claude_attempt["enhancer_provider_id"] == "claude-api"
    if reason is None:
        assert claude_attempt["reason"].startswith("candidate_")
    else:
        assert claude_attempt["reason"] == reason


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
        verifier_provider_id="qwen",
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="full_payload_v06",
        verifier_model_id="qwen-model",
    )


def claude_verifier_settings() -> VisualVerifierSettings:
    return VisualVerifierSettings(
        verifier_provider_id="claude-api",
        verifier_model_id="claude-haiku-5-5",
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="full_payload_v06",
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


def pipeline(
    controller: ClaudeEscalationController, local: LocalVerifierDouble, store: VisualEvidenceStore
) -> PipelineVisualVerifier:
    return PipelineVisualVerifier(
        context=None,  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        verifier=local,  # type: ignore[arg-type]
        transport=SimpleNamespace(evidence_store=store, close=lambda: None),  # type: ignore[arg-type]
        escalation=ClaudeVisualEscalation(
            controller,
            project_root=ROOT,
            settings=claude_verifier_settings(),
            evidence_store=store,
        ),
        escalation_job_id="job-v",
    )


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
    report = await pipeline(controller, local, evidence)._verify(verification_request(), None)
    provenance = report.provenance
    assert provenance.verifier_provider_id == "claude-api"
    assert provenance.verifier_model_id == "claude-haiku-5-5"
    label = provenance.escalation
    assert label is not None and label.trigger == "per_request"
    assert label.local_outcome == local_kind
    assert label.local_evidence_request_id == "verify-1"
    assert label.local_error_code == (
        "visual_verifier_unavailable" if local_kind == "error" else None
    )
    claude_id = "claude-escalation." + digest("verify-1")[:40]
    assert evidence.for_request(claude_id) is not None
    assert evidence.for_request("verify-1") is None  # The local double registers nothing.
    assert outcomes(store) == [("job-v", "verification", 1)]
    assert store.escalation_counts("job-v")["successful_24h"] == 1


@pytest.mark.asyncio
async def test_usable_local_verdict_never_escalates(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    report = await pipeline(
        controller, LocalVerifierDouble(valid_output()), VisualEvidenceStore()
    )._verify(verification_request(), None)
    assert report.provenance.verifier_provider_id == "qwen" and report.provenance.escalation is None
    assert factory.calls == [] and outcomes(store) == [("job-v", "verification", 0)]


@pytest.mark.asyncio
async def test_preflight_errors_never_escalate_or_enter_the_window(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    local = LocalVerifierDouble(VisualVerifierError("visual_image_invalid", "bad input"))
    with pytest.raises(VisualVerifierError, match="bad input"):
        await pipeline(controller, local, VisualEvidenceStore())._verify(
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
        await pipeline(controller, local, VisualEvidenceStore())._verify(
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
        controller, LocalVerifierDouble(unverifiable_output()), VisualEvidenceStore()
    )._verify(verification_request(), None)
    # The same frozen-registry validation refused Claude's reply; the local verdict stands.
    assert report.provenance.verifier_provider_id == "qwen"
    assert report.provenance.escalation is None
    assert store.escalation_counts("job-v")["successful_24h"] == 1


@pytest.mark.asyncio
async def test_verification_window_routes_to_claude_first(tmp_path: Path) -> None:
    controller, store, _ = controller_for(tmp_path, message(json.dumps(valid_output())))
    record_window(store, failed=5)
    local = LocalVerifierDouble(valid_output())
    report = await pipeline(controller, local, VisualEvidenceStore())._verify(
        verification_request(), None
    )
    label = report.provenance.escalation
    assert label is not None and local.calls == 0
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
            escalation=ClaudeVisualEscalation(
                controller,
                project_root=ROOT,
                settings=claude_verifier_settings(),
                evidence_store=VisualEvidenceStore(),
            ),
        )
    with pytest.raises(ValueError, match="identity mismatch"):
        ClaudeVisualEscalation(
            controller,
            project_root=ROOT,
            settings=qwen_settings(),
            evidence_store=VisualEvidenceStore(),
        )
    planner_only, _, _ = controller_for(
        tmp_path / "planner-only", configured=escalation_settings(roles=("planner",))
    )
    with pytest.raises(ValueError, match="not enabled"):
        ClaudeVisualEscalation(
            planner_only,
            project_root=ROOT,
            settings=claude_verifier_settings(),
            evidence_store=VisualEvidenceStore(),
        )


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


def test_escalation_label_contract() -> None:
    with pytest.raises(ValidationError):
        VerificationEscalation(trigger="per_request", local_outcome="not_run")
    with pytest.raises(ValidationError):
        VerificationEscalation(
            trigger="failure_rate_window",
            local_outcome="error",
            local_error_code="x",
            local_evidence_request_id="r",
        )
    with pytest.raises(ValidationError):
        VerificationEscalation(
            trigger="per_request", local_outcome="unverifiable", local_error_code="x"
        )
    label = VerificationEscalation(trigger="failure_rate_window", local_outcome="not_run")
    with pytest.raises(ValidationError, match="only live Claude"):
        VerificationProvenance(
            independence_scope="model",
            verifier_provider_id="qwen",
            verifier_model_id="qwen-model",
            planner_provider_id="qwen",
            planner_model_id="planner",
            evidence_source="live_service",
            prompt_revision="V06",
            prompt_sha256="a" * 64,
            source_sha256="b" * 64,
            candidate_sha256="c" * 64,
            escalation=label,
        )


def test_call_ids_are_content_free_and_distinct() -> None:
    first = escalation_call_id("claude-escalation-planner", "job-1", "per_request")
    assert first.startswith("claude-escalation-planner:") and "job-1" not in first
    assert first != escalation_call_id("claude-escalation-planner", "job-1", "failure_rate_window")
    assert first != escalation_call_id("claude-escalation-planner", "job-2", "per_request")
