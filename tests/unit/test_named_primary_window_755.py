"""Decision 755: the named primary rewrite and reference-verify roles in a new, closed-over window.

CPU only, synthetic ledgers under ``tmp_path`` (labelled doubles: the shared fixture profile and
an injected clock). The committed ledgers under ``runs/`` are only opened read-only (``mode=ro``).

Fail-closed invariant under test: an escalation call of a named primary role is admitted only if
the profile grants the role by name (``claude.escalation.named_primary_roles``), its own ceiling is
non-zero, the window total, the role ceiling, the job/day/key caps and the USD guard all admit it
in one ledger transaction, the call carries a job-bound named admission, and the window is not
closed. A new window loads only when its predecessor is closed with the declared hash and spend
and ``spent_at_close + total <= combined_ceiling``. Unused added fields never move a hash.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from typing import Any, Final

import pytest
import yaml
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeCallState,
    ClaudeLedgerError,
    ClaudeNamedSamAdmission,
    ClaudeReservation,
    claude_window_budget_hash,
    close_claude_window,
)
from image_correction.claude_settings import (
    CLAUDE_CALL_ROLES,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    ClaudeCallRole,
    ClaudeLedgerSettings,
    ClaudeNamedEscalationRoleLimits,
    ClaudeNamedPrimaryRoles,
    ClaudeSettings,
    claude_ceiling_raise_sha256,
    claude_ledger_ceilings,
    claude_window_identity_sha256,
    escalation_label_admitted,
)
from scripts import close_claude_window as close_window_cli
from tests.support.profile_identity_history import (
    pre_t22b_store_keys_profile_bytes,
    restore_pre_755,
)
from tests.unit.claude_fixtures import USD_CALL, paths
from tests.unit.test_claude_window_escalation import DIGEST, NAMED_755_ZERO, expanded_raw

ROOT = Path(__file__).resolve().parents[2]
REWRITE: Final = "prompt_enhancement_primary"
VERIFY: Final = "reference_verify_primary"
NEW = "c11-haiku-laptop-2"
OLD = "c11-haiku-laptop"
# Tracked overlays carrying named limits and their stored (decision 649/687) window hash.
STORED_649 = "8f67411d94d680c3b3df168f1c2a7b92e5987910455a4d48b7413ca2de903e4b"
# AUD-042: the hosted Vast overlays no longer carry the 649 window (decision 262); the local
# demo overlay is the one tracked home of the decision-649 reader.
NAMED_OVERLAYS = ("configs/overlays/demo-8gb-store-reader.yaml",)


class Clock:
    """Labelled test double: a settable wall clock for the rolling-day window."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def r6e_raw(
    *,
    total: int = 285,
    planner: int = 105,
    reader: int = 100,
    rewrite: int = 40,
    verify: int = 40,
    day: int = 160,
    key: int = 160,
    job: int = 10,
    partition: bool = True,
    granted: tuple[str, ...] = (REWRITE, VERIFY),
    window: str = NEW,
) -> dict[str, Any]:
    """The decision-755 window shape on the shared fixture profile (r6e numbers by default)."""

    raw = expanded_raw(total=total, reader=reader, enabled=())
    ledger = raw["ledger"]
    ledger.update(
        reader_window=window,
        path=f"runs/{window}.sqlite3",
        role_limits={"planner": planner, "audit": 0, "verification": 0, "reader": reader},
        named_escalation_role_limits={
            "merged_vlm": 0,
            "sam_concept": 0,
            REWRITE: rewrite,
            VERIFY: verify,
            "concept_select_primary": 0,
            "role_ceilings_partition": partition,
        },
    )
    escalation = raw["escalation"]
    escalation["enabled"] = True
    escalation.pop("named_sam_concept", None)
    escalation["named_primary_roles"] = {
        "authorizing_decision": "755",
        "granted_roles": list(granted),
        "job_manifest_path": "configs/named-primary-test.json",
        "job_manifest_sha256": DIGEST,
        # Part 2 (PM answers 1, 2): null exactly when the rewrite is not granted.
        "rewrite_max_calls_per_job": 1 if REWRITE in granted else None,
        "rewrite_max_output_tokens": 1024 if REWRITE in granted else None,
        "unregistered_prompts": "refuse",
    }
    escalation["budget"].update(
        max_calls_per_job=job, max_calls_per_day=day, max_calls_per_key_per_day=key
    )
    raw["sdk_max_retries"] = 0
    return raw


def open_r6e(
    root: Path, raw: dict[str, Any] | None = None, clock: Clock | None = None
) -> tuple[ClaudeSettings, ClaudeCallLedger]:
    config = ClaudeSettings.model_validate(r6e_raw() if raw is None else raw)
    if clock is None:
        return config, ClaudeCallLedger(paths(root), config.ledger)
    return config, ClaudeCallLedger(paths(root), config.ledger, clock=clock)


def book(
    config: ClaudeSettings,
    ledger: ClaudeCallLedger,
    call_id: str,
    role: ClaudeCallRole,
    *,
    job: str = "job-1",
    role_cap: int | None = 10,
    admission: bool = True,
) -> ClaudeReservation:
    budget = config.escalation.budget
    if role in {"planner", "reader"}:
        return ledger.reserve(call_id, DIGEST, role, budget.usd, USD_CALL)
    grant = (
        ClaudeNamedSamAdmission(job, claude_window_budget_hash(config.ledger), DIGEST)
        if admission
        else None
    )
    return ledger.reserve_escalation(
        call_id,
        DIGEST,
        role,
        job,
        budget,
        USD_CALL,
        role_cap=role_cap,
        named_sam=grant,
    )


def settle(
    ledger: ClaudeCallLedger,
    slot: ClaudeReservation,
    role: ClaudeCallRole,
    state: ClaudeCallState = "succeeded",
) -> None:
    ledger.dispatch(slot)
    receipt: dict[str, object] | None = (
        None
        if role in {"planner", "reader"}
        else {"escalation_trigger": CLAUDE_NAMED_PRIMARY_TRIGGER}
    )
    ledger.settle(slot, state, receipt)


def rows(root: Path, window: str = NEW) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(root / "runs" / f"{window}.sqlite3")) as connection:
        return [
            (str(a), str(b))
            for a, b in connection.execute("SELECT role, state FROM claude_call_reservations")
        ]


# (a) Named window and role ceilings


def test_r6e_window_profile_loads_with_its_partition() -> None:
    config = ClaudeSettings.model_validate(r6e_raw())
    limits = config.ledger.named_escalation_role_limits
    assert limits is not None and limits.role_ceilings_partition
    assert (
        config.ledger.max_successful_calls,
        limits.ceiling(REWRITE),
        limits.ceiling(VERIFY),
    ) == (
        285,
        40,
        40,
    )
    assert config.escalation.allows(REWRITE) and config.escalation.allows(VERIFY)
    assert (
        config.escalation.budget.max_calls_per_day,
        config.escalation.budget.max_calls_per_key_per_day,
    ) == (160, 160)


@pytest.mark.parametrize("role", ("merged_vlm", "model_memory_confirm", "planner", "sam_concept"))
def test_named_window_refuses_unlisted_role(tmp_path: Path, role: ClaudeCallRole) -> None:
    config, ledger = open_r6e(tmp_path)
    with pytest.raises(ClaudeLedgerError):
        budget = config.escalation.budget
        grant = ClaudeNamedSamAdmission("job-1", claude_window_budget_hash(config.ledger), DIGEST)
        ledger.reserve_escalation(
            "x-1",
            DIGEST,
            role,
            "job-1",
            budget,
            USD_CALL,
            role_cap=10,
            named_sam=grant if role == "sam_concept" else None,
        )
    assert rows(tmp_path) == []


def test_named_primary_role_needs_its_job_admission(tmp_path: Path) -> None:
    config, ledger = open_r6e(tmp_path)
    with pytest.raises(ClaudeLedgerError):
        book(config, ledger, "r-1", REWRITE, admission=False)
    # A named admission for another job or another window hash is refused too.
    budget = config.escalation.budget
    for grant in (
        ClaudeNamedSamAdmission("job-2", claude_window_budget_hash(config.ledger), DIGEST),
        ClaudeNamedSamAdmission("job-1", "0" * 64, DIGEST),
    ):
        with pytest.raises(ClaudeLedgerError):
            ledger.reserve_escalation(
                "r-2", DIGEST, REWRITE, "job-1", budget, USD_CALL, role_cap=1, named_sam=grant
            )
    assert rows(tmp_path) == []


def test_named_rewrite_ceiling_boundary(tmp_path: Path) -> None:
    config, ledger = open_r6e(tmp_path)
    for index in range(40):
        settle(ledger, book(config, ledger, f"r-{index}", REWRITE, job=f"job-{index}"), REWRITE)
    with pytest.raises(ClaudeBudgetExhaustedError):
        book(config, ledger, "r-40", REWRITE, job="job-40")
    # The total still has room: another role books.
    settle(ledger, book(config, ledger, "v-0", VERIFY, job="job-0"), VERIFY)


def test_named_window_total_boundary_mixed_roles(tmp_path: Path) -> None:
    """285 admitted across the four roles (escalation rows count in the total), 286th refused."""

    config, ledger = open_r6e(tmp_path)
    plan: list[tuple[ClaudeCallRole, int]] = [
        ("planner", 105),
        ("reader", 100),
        (REWRITE, 40),
        (VERIFY, 40),
    ]
    for role, count in plan:
        for index in range(count):
            slot = book(config, ledger, f"{role}-{index}", role, job=f"job-{index}")
            settle(ledger, slot, role)
    assert len(rows(tmp_path)) == 285
    for role, _ in plan:
        with pytest.raises(ClaudeBudgetExhaustedError):
            book(config, ledger, f"{role}-extra", role, job="job-extra")
    assert len(rows(tmp_path)) == 285


def test_named_escalation_rows_count_in_window_total(tmp_path: Path) -> None:
    raw = r6e_raw(total=6, planner=0, reader=2, rewrite=2, verify=2)
    config, ledger = open_r6e(tmp_path, raw)
    for index in range(2):
        settle(ledger, book(config, ledger, f"r-{index}", REWRITE, job=f"j{index}"), REWRITE)
        settle(ledger, book(config, ledger, f"v-{index}", VERIFY, job=f"j{index}"), VERIFY)
    settle(ledger, book(config, ledger, "reader-0", "reader"), "reader")
    settle(ledger, book(config, ledger, "reader-1", "reader"), "reader")
    with pytest.raises(ClaudeBudgetExhaustedError):
        book(config, ledger, "reader-2", "reader")


def test_named_window_day_cap(tmp_path: Path) -> None:
    """The rolling day/key-day cap (160 in r6e; 3 here) refuses, api_error rows count."""

    clock = Clock(2_000_000_000.0)
    raw = r6e_raw(day=3, key=3, job=3)
    raw["escalation"]["budget"]["max_api_errors"] = 5
    config, ledger = open_r6e(tmp_path, raw, clock)
    # Measured: an ``api_error`` row is charged to the named window total (``_window_spent``) but
    # not to the rolling day count (``_SPEND_STATES``); the pre-mortem's claim was the former.
    settle(ledger, book(config, ledger, "r-0", REWRITE, job="a"), REWRITE, "api_error")
    settle(ledger, book(config, ledger, "r-1", REWRITE, job="b"), REWRITE)
    settle(ledger, book(config, ledger, "v-0", VERIFY, job="c"), VERIFY)
    settle(ledger, book(config, ledger, "v-1", VERIFY, job="d"), VERIFY)
    with pytest.raises(ClaudeBudgetExhaustedError):
        book(config, ledger, "v-2", VERIFY, job="e")
    clock.now += config.ledger.escalation_window_seconds + 1
    settle(ledger, book(config, ledger, "v-2", VERIFY, job="e"), VERIFY)


def test_named_window_api_error_counts_in_window_total(tmp_path: Path) -> None:
    raw = r6e_raw(total=3, planner=0, reader=1, rewrite=1, verify=1)
    config, ledger = open_r6e(tmp_path, raw)
    settle(ledger, book(config, ledger, "r-0", REWRITE, job="a"), REWRITE, "api_error")
    with pytest.raises(ClaudeBudgetExhaustedError):  # the rewrite ceiling of 1 is spent
        book(config, ledger, "r-1", REWRITE, job="b")


def test_r6e_day_and_key_caps_are_160() -> None:
    budget = ClaudeSettings.model_validate(r6e_raw()).escalation.budget
    assert (budget.max_calls_per_day, budget.max_calls_per_key_per_day) == (160, 160)
    with pytest.raises(ValidationError):  # day share above the key ceiling is refused
        ClaudeSettings.model_validate(r6e_raw(day=161, key=160))


def test_named_window_last_unit_concurrent(tmp_path: Path) -> None:
    """Two threads (separate connections, BEGIN IMMEDIATE) race for the last unit: one wins."""

    raw = r6e_raw(total=3, planner=0, reader=1, rewrite=1, verify=1)
    config, ledger = open_r6e(tmp_path, raw)
    settle(ledger, book(config, ledger, "reader-0", "reader"), "reader")
    settle(ledger, book(config, ledger, "v-0", VERIFY, job="a"), VERIFY)
    barrier = Barrier(2)

    def race(name: str) -> bool:
        other = ClaudeCallLedger(paths(tmp_path), config.ledger)
        barrier.wait(timeout=10)
        try:
            book(config, other, name, REWRITE, job=name)
        except ClaudeBudgetExhaustedError:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(race, ("t-a", "t-b"), timeout=30))
    assert sorted(outcomes) == [False, True]


def test_rewrite_role_requires_zero_sdk_retries() -> None:
    raw = r6e_raw()
    raw["sdk_max_retries"] = 1
    with pytest.raises(ValidationError, match="sdk_max_retries 0"):
        ClaudeSettings.model_validate(raw)
    # Without the rewrite grant, the verifier alone does not need it at this layer.
    raw = r6e_raw(granted=(VERIFY,), rewrite=0, total=245)
    raw["sdk_max_retries"] = 1
    ClaudeSettings.model_validate(raw)


def test_reference_refill_counts_as_call(tmp_path: Path) -> None:
    """A refill is a second call of the job (weight 1 each); the per-job cap of 2 stops a third."""

    config, ledger = open_r6e(tmp_path)
    for index in range(2):
        settle(ledger, book(config, ledger, f"v-{index}", VERIFY, role_cap=2), VERIFY)
    with pytest.raises(ClaudeBudgetExhaustedError):
        book(config, ledger, "v-2", VERIFY, role_cap=2)
    assert rows(tmp_path) == [(VERIFY, "succeeded")] * 2


BAD_CEILINGS = st.one_of(
    st.integers(max_value=-1),
    st.none(),
    st.booleans(),
    st.text(max_size=4),
    st.floats(allow_nan=True),
)


@hypothesis_settings(deadline=None)
@given(field=st.sampled_from((REWRITE, VERIFY)), value=BAD_CEILINGS)
def test_named_role_limit_refusals(field: str, value: object) -> None:
    raw = r6e_raw()
    raw["ledger"]["named_escalation_role_limits"][field] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "change",
    (
        {"rewrite": 0},  # granted role with 0
        {"granted": (VERIFY,)},  # ungranted role with a non-zero ceiling
        {"rewrite": 286, "partition": False},  # one ceiling above the total
        {"planner": 106},  # the partition sum 286 exceeds the total
    ),
)
def test_named_role_ceiling_grant_and_partition_refusals(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(r6e_raw(**change))


def test_partition_flag_is_required_and_strict() -> None:
    for value in ("missing", None, 1, "true"):
        raw = r6e_raw()
        limits = raw["ledger"]["named_escalation_role_limits"]
        if value == "missing":
            del limits["role_ceilings_partition"]
        else:
            limits["role_ceilings_partition"] = value
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


def test_concept_select_ceiling_is_a_required_profile_value() -> None:
    # Decisions 315, 755 C2: a call ceiling has no source default; 0 is a declared value.
    raw = r6e_raw()
    del raw["ledger"]["named_escalation_role_limits"]["concept_select_primary"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)
    complete = {"merged_vlm": 0, "sam_concept": 0, **NAMED_755_ZERO}
    for field in complete:
        partial = {key: value for key, value in complete.items() if key != field}
        with pytest.raises(ValidationError):
            ClaudeNamedEscalationRoleLimits.model_validate(partial)
    for value in (-1, True, "3", 1.5, None):
        invalid = {**complete, "concept_select_primary": value}
        with pytest.raises(ValidationError):
            ClaudeNamedEscalationRoleLimits.model_validate(invalid)


def test_concept_select_ceiling_override_is_honoured_and_a_new_window_identity() -> None:
    complete = {"merged_vlm": 0, "sam_concept": 0, **NAMED_755_ZERO}
    explicit = {**complete, "concept_select_primary": 7}
    limits = ClaudeNamedEscalationRoleLimits.model_validate(explicit)
    assert limits.ceiling("concept_select_primary") == 7
    assert limits.ceilings()["concept_select_primary"] == 7
    zero = ClaudeLedgerSettings.model_validate(r6e_raw(partition=False)["ledger"])
    raised = r6e_raw(partition=False)["ledger"]
    raised["named_escalation_role_limits"]["concept_select_primary"] = 7
    other = ClaudeLedgerSettings.model_validate(raised)
    assert claude_window_identity_sha256(other) != claude_window_identity_sha256(zero)
    named_other = claude_ledger_ceilings(other)["named_escalation_role_limits"]
    named_zero = claude_ledger_ceilings(zero)["named_escalation_role_limits"]
    assert named_other["concept_select_primary"] == 7
    assert "concept_select_primary" not in named_zero


# Hash identity (C2)


def overlay_ledger(name: str) -> dict[str, Any]:
    """The overlay's ledger fragment over the fixture's connection settings (outside the hash)."""

    document = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    fragment = document["claude"]["ledger"]
    base = r6e_raw()["ledger"]
    prefixes = ("sqlite", "busy", "escalation_window")
    filled = {key: base[key] for key in base if key not in fragment and key.startswith(prefixes)}
    # The 649 window's base-profile error stop (inside the hash; the raise check proves it).
    filled.setdefault("max_api_errors", 20)
    return {**filled, **fragment}


@pytest.mark.parametrize("name", NAMED_OVERLAYS)
def test_named_limits_new_fields_keep_existing_hashes(name: str) -> None:
    """Every tracked named window keeps its stored hash (649) with the added 0/false fields."""

    raw = overlay_ledger(name)
    assert {
        key: raw["named_escalation_role_limits"][key] for key in NAMED_755_ZERO
    } == NAMED_755_ZERO
    settings = ClaudeLedgerSettings.model_validate(raw)
    assert claude_window_identity_sha256(settings) == STORED_649
    stripped = copy.deepcopy(raw)
    for limits in (
        stripped["named_escalation_role_limits"],
        stripped["role_ceiling_raise"]["base"]["named_escalation_role_limits"],
    ):
        for key in NAMED_755_ZERO:
            del limits[key]
    # The pre-755 dump of the same values (what the ledgers and raise digests were built from).
    legacy_named = {"merged_vlm": 48, "sam_concept": 4}
    assert claude_ledger_ceilings(settings)["named_escalation_role_limits"] == legacy_named
    assert stripped["named_escalation_role_limits"] == legacy_named


def test_committed_649_ledger_hash_and_raise_head_unchanged() -> None:
    """Read-only (``mode=ro``): the real 649 ledger's stored hash and raise head still match."""

    settings = ClaudeLedgerSettings.model_validate(overlay_ledger(NAMED_OVERLAYS[0]))
    path = ROOT / "runs/claude-provider/store-transfer-649.sqlite3"
    if not path.is_file():
        pytest.skip("the 649 ledger is not present in this checkout")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        stored = connection.execute(
            "SELECT value FROM claude_ledger_meta WHERE key='budget_sha256'"
        ).fetchone()[0]
        heads = connection.execute(
            "SELECT raise_sha256 FROM claude_ledger_ceiling_raises ORDER BY rowid DESC LIMIT 1"
        ).fetchall()
    assert stored == claude_window_identity_sha256(settings) == STORED_649
    if heads:
        assert heads[0][0] == claude_ceiling_raise_sha256(settings)


def test_nonzero_added_field_is_a_new_window_identity() -> None:
    zero = ClaudeLedgerSettings.model_validate(r6e_raw(partition=False)["ledger"])
    base = claude_window_identity_sha256(zero)
    for raw in (r6e_raw(rewrite=39), r6e_raw(partition=True)):
        other = ClaudeLedgerSettings.model_validate(raw["ledger"])
        assert claude_window_identity_sha256(other) != base


def test_named_limits_dump_strips_only_unused_added_fields() -> None:
    limits = ClaudeNamedEscalationRoleLimits.model_validate(
        {"merged_vlm": 0, "sam_concept": 0, **NAMED_755_ZERO}
    )
    assert limits.ceiling(REWRITE) == 0 and limits.ceiling("model_memory_confirm") is None


@pytest.mark.parametrize(
    ("field", "changed"),
    (
        ("thinking_mode", "disabled"),
        ("thinking_budget_tokens", 1024),
        ("thinking_display", "summarized"),
        ("effort", "low"),
    ),
)
def test_pre_755_restore_refuses_changed_role_inference(field: str, changed: object) -> None:
    inference: dict[str, object] = {
        "thinking_mode": "adaptive",
        "thinking_budget_tokens": None,
        "thinking_display": "omitted",
        "effort": None,
    }
    payload = {"claude": {"role_inference": {REWRITE: inference}, "ledger": {}}}
    inference[field] = changed
    with pytest.raises(AssertionError):
        restore_pre_755(payload)


# Closure and predecessor (C1)


@pytest.mark.parametrize("role", (REWRITE, VERIFY, "planner", "reader"))
def test_closed_named_window_refuses_reservations(tmp_path: Path, role: ClaudeCallRole) -> None:
    config, ledger = open_r6e(tmp_path)
    settle(ledger, book(config, ledger, "before-close", role, job="before"), role)
    result = close_claude_window(
        paths(tmp_path), config.ledger, authorizing_decision="755", apply=True
    )
    assert (result.outcome, result.spent) == ("closed", 1)

    with pytest.raises(ClaudeBudgetExhaustedError):
        book(config, ledger, "after-close", role, job="after")
    assert rows(tmp_path) == [(role, "succeeded")]


def old_window_raw() -> dict[str, Any]:
    raw = expanded_raw(total=300, reader=100, enabled=())
    raw["ledger"].update(
        path=f"runs/{OLD}.sqlite3",
        role_limits={"planner": 200, "audit": 0, "verification": 0, "reader": 100},
    )
    del raw["ledger"]["reader_window"]
    raw["ledger"].pop("named_escalation_role_limits")
    raw["roles"]["planner_primary"] = {
        "enabled": True,
        "repair_attempts": 1,
        "max_fresh_attempts_after_unusable_reply": 0,
        "max_fresh_attempts_after_safety_block": 0,
    }
    return raw


@pytest.fixture
def close_window_project(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "project"
    root.mkdir()
    raw = old_window_raw()
    config = ClaudeSettings.model_validate(raw)
    ledger = ClaudeCallLedger(paths(root), config.ledger)
    settle(ledger, book(config, ledger, "before-close", "planner"), "planner")
    return root, yaml.safe_dump({"claude": {"ledger": raw["ledger"]}})


def test_close_cli_dry_run_reads_configs_profile(
    close_window_project: tuple[Path, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, profile = close_window_project
    config = root / "configs" / "evaluation" / "rendered.local.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(profile, encoding="utf-8")
    monkeypatch.chdir(root.parent)

    for candidate in (config.relative_to(root.parent), config):
        arguments = ["--config", str(candidate), "--project-root", str(root), "--decision", "755"]
        assert close_window_cli.main(arguments) == 0
        result = json.loads(capsys.readouterr().out)
        assert (result["outcome"], result["spent"]) == ("would_close", 1)


@pytest.mark.parametrize("location", ("outside", "traversal", "missing"))
def test_close_cli_refuses_invalid_profile_path(
    close_window_project: tuple[Path, str],
    location: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, profile = close_window_project
    config = root / "runs" / "rendered.yaml"
    config.write_text(profile, encoding="utf-8")
    if location == "outside":
        candidate = root.parent / config.name
        candidate.write_text(profile, encoding="utf-8")
    elif location == "traversal":
        candidate = config.parent / ".." / "runs" / config.name
    else:
        candidate = config.with_name("missing.yaml")

    arguments = ["--config", str(candidate), "--project-root", str(root), "--decision", "755"]
    assert close_window_cli.main(arguments) == 1
    assert json.loads(capsys.readouterr().out) == {"outcome": "refused", "reason": "profile"}


def closed_old_window(root: Path) -> tuple[ClaudeSettings, str]:
    old = ClaudeSettings.model_validate(old_window_raw())
    assert old.ledger.reader_window is None
    ledger = ClaudeCallLedger(paths(root), old.ledger)
    for index in range(6):
        settle(ledger, book(old, ledger, f"planner-{index}", "planner"), "planner")
    for index in range(9):
        settle(ledger, book(old, ledger, f"reader-{index}", "reader"), "reader")
    settle(ledger, book(old, ledger, "reader-error", "reader"), "reader", "api_error")
    dry = close_claude_window(paths(root), old.ledger, authorizing_decision="755", apply=False)
    assert (dry.outcome, dry.spent) == ("would_close", 15)
    result = close_claude_window(paths(root), old.ledger, authorizing_decision="755", apply=True)
    assert (result.outcome, result.spent) == ("closed", 15)
    return old, result.budget_sha256


def successor_raw(budget_sha256: str, *, spent: int = 15, combined: int = 300) -> dict[str, Any]:
    raw = r6e_raw()
    raw["ledger"]["predecessor_window"] = {
        "window": OLD,
        "ledger_path": f"runs/{OLD}.sqlite3",
        "budget_sha256": budget_sha256,
        "spent_at_close": spent,
        "combined_ceiling": combined,
    }
    return raw


def test_closed_predecessor_window_refused(tmp_path: Path) -> None:
    old, digest = closed_old_window(tmp_path)
    reopened = ClaudeCallLedger(paths(tmp_path), old.ledger)
    with pytest.raises(ClaudeBudgetExhaustedError):
        book(old, reopened, "after-close", "planner")
    again = close_claude_window(paths(tmp_path), old.ledger, authorizing_decision="755", apply=True)
    assert again.outcome == "already_closed"
    config = ClaudeSettings.model_validate(successor_raw(digest))
    ClaudeCallLedger(paths(tmp_path), config.ledger)  # opens: predecessor closed and matching


def test_successor_refused_while_predecessor_open_or_mismatched(tmp_path: Path) -> None:
    old = ClaudeSettings.model_validate(old_window_raw())
    ledger = ClaudeCallLedger(paths(tmp_path), old.ledger)
    settle(ledger, book(old, ledger, "old-0", "reader"), "reader")
    digest = claude_window_budget_hash(old.ledger)
    open_config = ClaudeSettings.model_validate(successor_raw(digest, spent=1))
    with pytest.raises(ClaudeLedgerError):  # not closed yet
        ClaudeCallLedger(paths(tmp_path), open_config.ledger)
    dry = close_claude_window(paths(tmp_path), old.ledger, authorizing_decision="755", apply=False)
    assert (dry.outcome, dry.spent) == ("would_close", 1)
    with pytest.raises(ClaudeLedgerError):  # a dry run writes nothing
        ClaudeCallLedger(paths(tmp_path), open_config.ledger)
    close_claude_window(paths(tmp_path), old.ledger, authorizing_decision="755", apply=True)
    for bad in (successor_raw(digest, spent=2), successor_raw("1" * 64, spent=1)):
        config = ClaudeSettings.model_validate(bad)
        with pytest.raises(ClaudeLedgerError):
            ClaudeCallLedger(paths(tmp_path), config.ledger)
    assert not (tmp_path / "runs" / f"{NEW}.sqlite3").exists()


def test_close_refuses_in_flight_rows_and_bad_decisions(tmp_path: Path) -> None:
    old = ClaudeSettings.model_validate(old_window_raw())
    ledger = ClaudeCallLedger(paths(tmp_path), old.ledger)
    book(old, ledger, "held", "reader")  # reserved, never settled
    with pytest.raises(ClaudeLedgerError):
        close_claude_window(paths(tmp_path), old.ledger, authorizing_decision="755", apply=True)
    for decision in ("", "0755x", "\uff17\uff15\uff15", "1234567"):
        with pytest.raises(ClaudeLedgerError):
            close_claude_window(
                paths(tmp_path), old.ledger, authorizing_decision=decision, apply=False
            )
    with pytest.raises(ClaudeLedgerError):  # never creates a ledger
        missing = ClaudeLedgerSettings.model_validate(
            dict(old_window_raw()["ledger"], path="runs/absent.sqlite3", reader_window="absent")
        )
        close_claude_window(paths(tmp_path), missing, authorizing_decision="755", apply=True)


def test_combined_window_spend_le_300() -> None:
    digest = "2" * 64
    ClaudeSettings.model_validate(successor_raw(digest, spent=15, combined=300))
    with pytest.raises(ValidationError, match="combined_ceiling"):
        ClaudeSettings.model_validate(successor_raw(digest, spent=16, combined=300))


@hypothesis_settings(deadline=None)
@given(spent=st.integers(0, 400), combined=st.integers(1, 700))
def test_combined_ceiling_property(spent: int, combined: int) -> None:
    raw = successor_raw("3" * 64, spent=spent, combined=combined)
    if spent + 285 <= combined:
        ClaudeSettings.model_validate(raw)
    else:
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "change",
    (
        {"window": NEW, "ledger_path": f"runs/{NEW}.sqlite3"},  # the new window on its own file
        {"window": OLD, "ledger_path": f"runs/{NEW}.sqlite3"},  # name and file disagree
        {"window": "C11"},  # not a window id
        {"ledger_path": "../outside/c11-haiku-laptop.sqlite3"},
        {"spent_at_close": -1},
        {"combined_ceiling": True},
    ),
)
def test_new_window_on_old_file_refused(change: dict[str, object]) -> None:
    raw = successor_raw("4" * 64)
    raw["ledger"]["predecessor_window"].update(change)
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_predecessor_needs_named_limits() -> None:
    raw = successor_raw("5" * 64)
    raw["ledger"]["predecessor_window"] = None
    with pytest.raises(ValidationError, match="predecessor_window must be a mapping"):
        ClaudeSettings.model_validate(raw)


# Grant grammar and scope (C3, C5)


@hypothesis_settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(decision=st.text(min_size=0, max_size=8))
def test_named_grant_manifest_binding(decision: str) -> None:
    raw = r6e_raw()["escalation"]["named_primary_roles"]
    raw = dict(raw, authorizing_decision=decision)
    ascii_number = decision.isascii() and decision.isdigit() and decision[:1] != "0"
    if ascii_number and len(decision) <= 6:
        ClaudeNamedPrimaryRoles.model_validate(raw)
    else:
        with pytest.raises(ValidationError):
            ClaudeNamedPrimaryRoles.model_validate(raw)


@pytest.mark.parametrize(
    "change",
    (
        {"granted_roles": ["model_memory_confirm"]},
        {"granted_roles": [REWRITE, "merged_vlm_primary"]},
        {"granted_roles": [REWRITE, REWRITE]},
        {"granted_roles": []},
        {"job_manifest_path": "../manifest.json"},
        {"job_manifest_sha256": "A" * 64},
    ),
)
def test_named_branch_refuses_model_memory_role(change: dict[str, object]) -> None:
    raw = dict(r6e_raw()["escalation"]["named_primary_roles"], **change)
    with pytest.raises(ValidationError):
        ClaudeNamedPrimaryRoles.model_validate(raw)


def test_named_reference_verify_beside_planner() -> None:
    raw = r6e_raw()
    raw["roles"]["planner_primary"] = {
        "enabled": True,
        "repair_attempts": 1,
        "max_fresh_attempts_after_unusable_reply": 0,
        "max_fresh_attempts_after_safety_block": 0,
    }
    config = ClaudeSettings.model_validate(raw)
    escalation = config.escalation
    assert not escalation.roles.merged_vlm_primary.enabled
    assert escalation.allows(VERIFY) and escalation.allows(REWRITE)
    assert not escalation.allows("model_memory_confirm")
    assert not escalation.allows("prompt_enhancement")  # the decision-236 role stays separate


def test_rewrite_role_has_no_route_without_the_named_grant() -> None:
    raw = r6e_raw()
    del raw["escalation"]["named_primary_roles"]
    raw["ledger"]["named_escalation_role_limits"].update({REWRITE: 0, VERIFY: 0})
    raw["ledger"]["named_escalation_role_limits"]["role_ceilings_partition"] = False
    # Decision 1011: with the grant gone no role is left, and an enabled escalation without an
    # explicit role is refused instead of loading with no route.
    with pytest.raises(ValidationError, match="requires an explicit role"):
        ClaudeSettings.model_validate(raw)


def test_named_primary_labels_are_a_closed_pairing() -> None:
    assert escalation_label_admitted(REWRITE, CLAUDE_NAMED_PRIMARY_TRIGGER)
    assert escalation_label_admitted(VERIFY, CLAUDE_NAMED_PRIMARY_TRIGGER)
    for trigger in ("per_request", "failure_rate_window", "primary_vlm_route", "named_sam_concept"):
        assert not escalation_label_admitted(REWRITE, trigger)
    for role in ("prompt_enhancement", "merged_vlm", "model_memory_confirm", "sam_concept"):
        assert not escalation_label_admitted(role, CLAUDE_NAMED_PRIMARY_TRIGGER)
    assert REWRITE in CLAUDE_CALL_ROLES


def test_rewrite_role_refused_outside_a_named_window(tmp_path: Path) -> None:
    """Defence in depth at the ledger: an unnamed ledger never books the rewrite role."""

    raw = r6e_raw()
    ledger_raw = raw["ledger"]
    settings = ClaudeLedgerSettings.model_validate(
        {
            key: value
            for key, value in ledger_raw.items()
            if key not in {"reader_window", "named_escalation_role_limits"}
        }
        | {"path": "runs/unnamed.sqlite3", "role_limits": dict(ledger_raw["role_limits"], reader=0)}
    )
    ledger = ClaudeCallLedger(paths(tmp_path), settings)
    budget = ClaudeSettings.model_validate(raw).escalation.budget
    with pytest.raises(ClaudeLedgerError):
        ledger.reserve_escalation(
            "u-1", DIGEST, REWRITE, "job-1", budget, replace(USD_CALL), role_cap=1
        )


def test_old_c11_files_byte_identical() -> None:
    """The old overlay stays byte-identical to its decision-1011 re-pin.

    Decision 1011 (T3) removed the retired planner chain and escalation roles from the fragment and
    added its role bindings; its pre-1011 sha256 (measured before decision 755's build) was
    f5d23a6a6c9dcb0e805619f66ef089e65e458853a21f714c2d6b24e751660821 and its T3 re-pin was
    5fe06b9890e1816c2d17a1afb7ebe39e32f8d9dc6ed3cbca6f7ec39939db75c6. T4 then removed the retired
    ``triggers`` block of the fragment. Decision 1083 added the safety re-ask key and its call
    count (the re-pin below).
    """

    data = (ROOT / "configs/overlays/c11-haiku-laptop-gen.example.yaml").read_bytes()
    assert hashlib.sha256(pre_t22b_store_keys_profile_bytes(data)).hexdigest() == (
        "e58cedc0ab58f349465da1df0ac37db5774ad7814c2659f9dd9cc98306741627"
    )


@pytest.mark.parametrize(
    "case",
    ["duplicate", "empty-limit", "non-mapping", "syntax", "encoding", "utf16", "oversize"],
)
def test_close_cli_refuses_malformed_profile_before_applying(
    close_window_project: tuple[Path, str],
    case: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, profile = close_window_project
    config = root / "configs" / "rendered.yaml"
    valid = profile.encode("utf-8")
    malformed = {
        "duplicate": profile.replace("claude:\n", "claude:\n  ledger: {}\n", 1).encode("utf-8"),
        "empty-limit": valid + b"vlm_diagnostic:\n  max_paid_calls:\n",
        "non-mapping": b"- claude\n",
        "syntax": b"claude: [unclosed\n",
        "encoding": b"\xff",
        "utf16": profile.encode("utf-16"),
    }
    if case == "oversize":
        malformed[case] = valid + b"#" + b" " * (close_window_cli.MAX_PROFILE_BYTES - len(valid))
    config.write_bytes(malformed[case])
    args = ["--config", str(config), "--project-root", str(root), "--decision", "755"]
    assert close_window_cli.main([*args, "--apply"]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"outcome": "refused", "reason": "profile"}
    assert not captured.err

    config.write_bytes(valid)
    assert close_window_cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["outcome"], result["spent"]) == ("would_close", 1)
