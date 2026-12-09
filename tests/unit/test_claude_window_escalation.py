"""Decisions 664 and 669 CPU tests with synthetic ledgers and provider doubles."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from typing import Any, Literal
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, assume, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeNamedSamAdmission,
    ClaudeReservation,
    ClaudeUsdBudgetExhaustedError,
    StoreTransferWindowError,
    claude_window_budget_hash,
    require_store_transfer_window,
)
from image_correction.claude_settings import (
    CLAUDE_NAMED_SAM_CONCEPT_TRIGGER,
    ClaudeCallRole,
    ClaudeEscalationBudget,
    ClaudeLedgerSettings,
    ClaudeSettings,
)
from image_correction.sqlite_driver import SqliteDriver, SqliteSetupError
from tests.unit.claude_fixtures import USD_CALL, legacy_budget_sha, paths
from tests.unit.test_claude_ledger_window_roles import window_profile
from tests.unit.test_claude_merged_escalation import complete, stack
from tests.unit.test_vlm_gaps_1b_config import sam_raw

DIGEST = "8" * 64
WINDOW = "test-demo-664"
LEGACY = "store-transfer-649"
SOURCE = "budget_binding_migration_from_sha256"
ESCALATION_LIMITS = "named_escalation_role_limits"
# Decision 755 (C2): the required added named fields at their unused, hash-neutral values.
NAMED_755_ZERO: dict[str, object] = {
    "prompt_enhancement_primary": 0,
    "reference_verify_primary": 0,
    "concept_select_primary": 0,
    "role_ceilings_partition": False,
}
Role = Literal["reader", "merged_vlm", "sam_concept"]


def expanded_raw(
    *,
    total: int = 13,
    reader: int = 3,
    planner: int = 6,
    sam: int = 4,
    enabled: tuple[str, ...] = ("merged_vlm", "sam_concept"),
    job: int = 10,
    day: int = 30,
    key: int = 30,
    errors: int = 9,
) -> dict[str, Any]:
    raw = window_profile(total=total, reader=reader, on=("reader",), errors=32)
    raw["ledger"].update(
        reader_window=WINDOW,
        path=f"runs/{WINDOW}.sqlite3",
        named_escalation_role_limits={"merged_vlm": planner, "sam_concept": sam, **NAMED_755_ZERO},
    )
    escalation = raw["escalation"]
    escalation["enabled"] = bool(enabled)
    escalation["roles"]["merged_vlm"]["enabled"] = "merged_vlm" in enabled
    escalation["triggers"]["per_request"].update(enabled=True, repair_attempts=0)
    if "sam_concept" in enabled:
        escalation["named_sam_concept"] = {
            "authorizing_decision": "664",
            "job_manifest_path": "configs/named-sam-test.json",
            "job_manifest_sha256": DIGEST,
        }
    escalation["budget"].update(
        max_calls_per_job=job,
        max_calls_per_day=day,
        max_calls_per_key_per_day=key,
        max_api_errors=errors,
    )
    return raw


def open_ledger(root: Path, **options: Any) -> tuple[ClaudeSettings, ClaudeCallLedger]:
    config = ClaudeSettings.model_validate(expanded_raw(**options))
    return config, ClaudeCallLedger(paths(root), config.ledger)


def reserve(
    config: ClaudeSettings,
    ledger: ClaudeCallLedger,
    call_id: str,
    role: ClaudeCallRole,
    *,
    job: str = "test-job",
    attempts: int = 1,
    budget: ClaudeEscalationBudget | None = None,
) -> ClaudeReservation:
    budget = budget or config.escalation.budget
    call = replace(USD_CALL, attempts=attempts)
    if role == "reader":
        return ledger.reserve(call_id, DIGEST, role, budget.usd, call)
    if role == "sam_concept":
        grant = ClaudeNamedSamAdmission(job, claude_window_budget_hash(config.ledger), DIGEST)
        return ledger.reserve_escalation(
            call_id, DIGEST, role, job, budget, call, role_cap=10, named_sam=grant
        )
    return ledger.reserve_escalation(call_id, DIGEST, role, job, budget, call)


def receipt(role: Role) -> dict[str, object] | None:
    if role == "reader":
        return None
    return {
        "escalation_trigger": (
            CLAUDE_NAMED_SAM_CONCEPT_TRIGGER if role == "sam_concept" else "per_request"
        )
    }


def finish(
    ledger: ClaudeCallLedger,
    slot: ClaudeReservation,
    role: Role,
    state: Literal["succeeded", "ambiguous", "api_error", "no_response", "cancelled"] = "succeeded",
) -> None:
    if state != "cancelled":
        ledger.dispatch(slot)
    ledger.settle(slot, state, receipt(role))


@pytest.mark.parametrize(
    ("config_options", "first_role", "next_role", "next_job", "settle"),
    [
        ({"planner": 1}, "merged_vlm", "merged_vlm", "other", True),
        ({"total": 1, "reader": 1, "planner": 1, "sam": 1}, "reader", "merged_vlm", "other", True),
        ({"job": 1}, "merged_vlm", "sam_concept", "test-job", True),
        ({"job": 1, "day": 1, "key": 1}, "merged_vlm", "sam_concept", "other", True),
        ({"errors": 1}, "merged_vlm", "sam_concept", "other", False),
    ],
)
def test_escalation_in_named_window_enforces_both_window_role_limit_and_escalation_caps(
    tmp_path, config_options, first_role, next_role, next_job, settle
):
    config, ledger = open_ledger(tmp_path, **config_options)
    first = reserve(config, ledger, "first", first_role)
    if settle:
        finish(ledger, first, first_role)
    before = ledger.counts(), ledger.escalation_counts()
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(config, ledger, "second", next_role, job=next_job)
    assert (ledger.counts(), ledger.escalation_counts()) == before
    assert ledger.call_limits("second") is None


def test_named_window_escalation_role_limit_reserves_repair_headroom() -> None:
    raw = expanded_raw(planner=3)
    raw["sdk_max_retries"] = 1
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    with pytest.raises(ValidationError, match=r"named_escalation_role_limits\.merged_vlm"):
        ClaudeSettings.model_validate(raw)
    raw["ledger"]["named_escalation_role_limits"]["merged_vlm"] = 4
    assert ClaudeSettings.model_validate(raw).attempts_per_call == 2


@pytest.mark.parametrize("role", ["merged_vlm", "sam_concept"])
def test_named_window_role_limits_weight_sdk_max_retries(tmp_path, role):
    config, ledger = open_ledger(tmp_path, planner=3, sam=3)
    finish(ledger, reserve(config, ledger, "first", role, attempts=2), role)
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(config, ledger, "retry", role, attempts=2)
    finish(ledger, reserve(config, ledger, "last", role), role)
    require_store_transfer_window(paths(tmp_path), config.ledger, attempts=3)


@pytest.mark.parametrize("state", ["no_response", "cancelled", "api_error", "ambiguous"])
def test_no_response_settlement_reconciles_window_role_and_escalation_caps(tmp_path, state):
    config, ledger = open_ledger(tmp_path, planner=1, job=1, day=1, key=1, errors=1)
    finish(ledger, reserve(config, ledger, "first", "merged_vlm"), "merged_vlm", state)
    if state in {"no_response", "cancelled"}:
        reserve(config, ledger, "second", "merged_vlm")
    else:
        with pytest.raises(ClaudeBudgetExhaustedError):
            reserve(config, ledger, "second", "merged_vlm")


def test_shared_named_window_budget_hash_compatibility_across_profiles(tmp_path):
    config, ledger = open_ledger(tmp_path)
    role_only, shared = open_ledger(tmp_path, enabled=())
    assert claude_window_budget_hash(config.ledger) == claude_window_budget_hash(role_only.ledger)
    finish(shared, reserve(role_only, shared, "reader", "reader"), "reader")
    assert ledger.call_limits("reader") is not None
    for options in ({"planner": 5}, {"sam": 3}, {"total": 12}):
        with pytest.raises(ClaudeLedgerError):
            open_ledger(tmp_path, **options)


def test_named_window_requires_identical_pinned_ledger_path(tmp_path):
    config, _ = open_ledger(tmp_path)
    alternate = config.ledger.model_dump()
    alternate["path"] = f"runs/other/{WINDOW}.sqlite3"
    other = type(config.ledger).model_validate(alternate)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), other)
    del alternate["named_escalation_role_limits"]
    legacy_alias = type(config.ledger).model_validate(alternate)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), legacy_alias)
    assert (tmp_path / config.ledger.path).is_file()
    require_store_transfer_window(paths(tmp_path), config.ledger, attempts=1)


def test_escalation_role_names_distinct_from_evaluation_roles_in_named_window(tmp_path):
    config, ledger = open_ledger(tmp_path)
    for role in ("planner", "verification", "count", "merged_vlm_primary"):
        with pytest.raises(ClaudeLedgerError):
            reserve(config, ledger, "foreign", role)
    with pytest.raises(ClaudeLedgerError):
        ledger.reserve(
            "wrong-purpose", DIGEST, "merged_vlm", config.escalation.budget.usd, USD_CALL
        )
    with pytest.raises(ClaudeLedgerError):
        ledger.reserve_escalation(
            "no-grant", DIGEST, "sam_concept", "test-job", config.escalation.budget, USD_CALL
        )
    with pytest.raises(ClaudeLedgerError):
        ledger.escalation_batch_capacity(config.escalation.budget, [USD_CALL])


@pytest.mark.parametrize("cross_roles", [False, True])
def test_concurrent_escalation_reservations_cannot_exceed_window_role_limit(tmp_path, cross_roles):
    config, first = open_ledger(tmp_path, total=1 if cross_roles else 3, reader=1, planner=1, sam=1)
    second = ClaudeCallLedger(paths(tmp_path), config.ledger)
    barrier = Barrier(2)

    def contender(index: int) -> bool:
        barrier.wait(timeout=5)
        try:
            reserve(
                config,
                (first, second)[index],
                f"contender-{index}",
                "sam_concept" if cross_roles and index else "merged_vlm",
            )
        except ClaudeBudgetExhaustedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(contender, range(2))) == 1


def test_interrupted_escalation_call_exemption_preserves_window_hold(tmp_path):
    config, ledger = open_ledger(
        tmp_path,
        total=1,
        reader=1,
        planner=1,
        sam=1,
        job=1,
        day=1,
        key=1,
        errors=1,
    )
    held = reserve(config, ledger, "held", "merged_vlm")
    ledger.dispatch(held)
    assert ledger.exempt_interrupted_escalation_calls("test-job") == 1
    assert ledger.exempt_interrupted_escalation_calls("test-job") == 0
    assert ledger.escalation_role_calls("test-job", "merged_vlm") == 0
    assert ledger.usd_status(config.escalation.budget).month_spend > 0
    reopened = ClaudeCallLedger(paths(tmp_path), config.ledger)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_spent"):
        require_store_transfer_window(paths(tmp_path), config.ledger, attempts=1)
    for role in ("merged_vlm", "sam_concept"):
        with pytest.raises(ClaudeBudgetExhaustedError):
            reserve(config, reopened, f"new-{role}", role)
    with pytest.raises(ClaudeLedgerError):
        reopened.settle(held, "cancelled", receipt("merged_vlm"))


@pytest.mark.parametrize("key", ["merged_vlm", "sam_concept"])
@pytest.mark.parametrize("bad", [None, False, 1.5, "3", -1])
def test_named_window_refuses_null_ceiling_for_all_admitted_roles(key, bad):
    raw = expanded_raw()
    raw["ledger"]["named_escalation_role_limits"][key] = bad
    with pytest.raises(ValidationError, match="named_escalation_role_limits"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key", ["max_calls_per_job", "max_calls_per_day", "max_calls_per_key_per_day"]
)
def test_named_window_requires_finite_escalation_caps(key):
    raw = expanded_raw()
    raw["escalation"]["budget"][key] = None
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("key", ["merged_vlm", "sam_concept"])
def test_profile_refuses_zero_ceiling_for_enabled_escalation_role(key):
    raw = expanded_raw()
    raw["ledger"]["named_escalation_role_limits"][key] = 0
    with pytest.raises(ValidationError, match=rf"named_escalation_role_limits\.{key}"):
        ClaudeSettings.model_validate(raw)


def test_disabled_escalation_role_allows_finite_ceiling_for_window_sharing():
    raw = expanded_raw(enabled=())
    config = ClaudeSettings.model_validate(raw)
    assert config.ledger.named_escalation_role_limits is not None
    assert config.ledger.named_escalation_role_limits.merged_vlm == 6
    assert config.ledger.named_escalation_role_limits.sam_concept == 4
    assert not config.escalation.allows("merged_vlm")
    assert not config.escalation.allows("sam_concept")


@pytest.mark.parametrize("missing", [None, "merged_vlm", "sam_concept"])
def test_named_window_refuses_escalation_enabled_without_exhaustive_role_limits(missing):
    raw = expanded_raw()
    if missing is None:
        del raw["ledger"]["named_escalation_role_limits"]
    else:
        del raw["ledger"]["named_escalation_role_limits"][missing]
    with pytest.raises(ValidationError, match="named_escalation_role_limits"):
        ClaudeSettings.model_validate(raw)


def test_legacy_v2_window_preserves_reader_reservations_and_budget_hash(tmp_path):
    raw = window_profile(reader=5000, verification=5)
    raw["ledger"].update(reader_window=LEGACY, path=f"runs/{LEGACY}.sqlite3")
    config = ClaudeSettings.model_validate(raw)
    store = ClaudeCallLedger(paths(tmp_path), config.ledger)
    finish(store, reserve(config, store, "old-reader", "reader"), "reader")
    old_hash = legacy_budget_sha(raw["ledger"])
    with closing(sqlite3.connect(tmp_path / config.ledger.path)) as connection:
        meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
    assert meta["schema_version"] == "2"
    assert meta["budget_sha256"] == old_hash == claude_window_budget_hash(config.ledger)
    open_ledger(tmp_path)
    reopened = ClaudeCallLedger(paths(tmp_path), config.ledger)
    assert reopened.call_limits("old-reader") == store.call_limits("old-reader")


def synthetic_649_profiles() -> tuple[dict[str, Any], dict[str, Any]]:
    legacy = window_profile(reader=5000, verification=5, errors=20)
    legacy["ledger"].update(reader_window=LEGACY, path=f"runs/{LEGACY}.sqlite3")
    target = expanded_raw(total=5000, reader=5000)
    target["ledger"] = dict(
        legacy["ledger"],
        named_escalation_role_limits={"merged_vlm": 6, "sam_concept": 4, **NAMED_755_ZERO},
        budget_binding_migration_from_sha256=legacy_budget_sha(legacy["ledger"]),
    )
    return legacy, target


def ledger_contents(path: Path) -> tuple[dict[str, str], tuple[str, ...]]:
    with closing(sqlite3.connect(path)) as connection:
        meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
        rows = tuple(
            line
            for line in connection.iterdump()
            if not line.startswith('INSERT INTO "claude_ledger_meta"')
        )
    return meta, rows


def test_649_budget_cutover_preserves_v2_rows_and_bindings(tmp_path):
    legacy, target = synthetic_649_profiles()
    old, new = (ClaudeSettings.model_validate(data) for data in (legacy, target))
    project = paths(tmp_path)
    sqlite_path = tmp_path / old.ledger.path
    pin = sqlite_path.with_name(f".claude-named-window-{LEGACY}.pin")
    old_ledger = ClaudeCallLedger(project, old.ledger)
    finish(old_ledger, reserve(old, old_ledger, "index-reader", "reader"), "reader")
    before = ledger_contents(sqlite_path)
    assert not pin.exists()
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, new.ledger, attempts=1)
    assert ledger_contents(sqlite_path) == before
    assert not pin.exists()

    migrated = ClaudeCallLedger(project, new.ledger)
    old_meta, old_rows = before
    target_sha = claude_window_budget_hash(new.ledger)
    assert old_meta["schema_version"] == "2"
    assert old_meta["budget_sha256"] == target["ledger"][SOURCE] != target_sha
    assert ledger_contents(sqlite_path) == (
        dict(old_meta, budget_sha256=target_sha, budget_binding_origin=old_meta["budget_sha256"]),
        old_rows,
    )
    migrated_counts = migrated.counts()
    assert migrated_counts["successful"] == 1
    assert ClaudeCallLedger(project, new.ledger).counts() == migrated_counts
    require_store_transfer_window(project, new.ledger, attempts=4999)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_spent"):
        require_store_transfer_window(project, new.ledger, attempts=5000)
    with pytest.raises(ClaudeLedgerError):
        reserve(old, old_ledger, "old-writer", "reader")
    for role in ("merged_vlm", "sam_concept"):
        finish(migrated, reserve(new, migrated, role, role), role)


@pytest.mark.parametrize("missing", [(SOURCE,), (SOURCE, ESCALATION_LIMITS)])
def test_649_migrated_budget_requires_both_profile_fields(tmp_path, missing):
    legacy, target = synthetic_649_profiles()
    project = paths(tmp_path)
    ClaudeCallLedger(project, ClaudeLedgerSettings.model_validate(legacy["ledger"]))
    new = ClaudeLedgerSettings.model_validate(target["ledger"])
    ClaudeCallLedger(project, new)
    for key in missing:
        target["ledger"].pop(key)
    stale = ClaudeLedgerSettings.model_validate(target["ledger"])
    if missing == (SOURCE,):
        assert claude_window_budget_hash(new) == claude_window_budget_hash(stale)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, stale)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, stale, attempts=1)


@pytest.mark.parametrize("origin", [None, "f" * 64])
def test_649_target_requires_its_binding_origin(tmp_path, origin):
    legacy, target = synthetic_649_profiles()
    old, new = (ClaudeSettings.model_validate(data) for data in (legacy, target))
    project = paths(tmp_path)
    sqlite_path = tmp_path / old.ledger.path
    pin = sqlite_path.with_name(f".claude-named-window-{LEGACY}.pin")
    ClaudeCallLedger(project, old.ledger)
    migrated = ClaudeCallLedger(project, new.ledger)
    ClaudeCallLedger(project, new.ledger)
    require_store_transfer_window(project, new.ledger, attempts=1)
    pin_bytes = pin.read_bytes()

    with closing(sqlite3.connect(sqlite_path)) as connection, connection:
        if origin is None:
            connection.execute("DELETE FROM claude_ledger_meta WHERE key='budget_binding_origin'")
        else:
            connection.execute(
                "UPDATE claude_ledger_meta SET value=? WHERE key='budget_binding_origin'", (origin,)
            )
    before = ledger_contents(sqlite_path)
    assert before[0]["budget_sha256"] == claude_window_budget_hash(new.ledger)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new.ledger)
    with pytest.raises(ClaudeLedgerError):
        reserve(new, migrated, "bad-origin", "reader")
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, new.ledger, attempts=1)
    assert ledger_contents(sqlite_path) == before
    assert pin.read_bytes() == pin_bytes


@pytest.mark.parametrize("pin_contents", [None, b"foreign\n"])
def test_649_migrated_ledger_rechecks_its_pin(tmp_path, pin_contents):
    legacy, target = synthetic_649_profiles()
    old, new = (ClaudeSettings.model_validate(data) for data in (legacy, target))
    project = paths(tmp_path)
    sqlite_path = tmp_path / old.ledger.path
    pin = sqlite_path.with_name(f".claude-named-window-{LEGACY}.pin")
    ClaudeCallLedger(project, old.ledger)
    migrated = ClaudeCallLedger(project, new.ledger)
    exact_pin = pin.read_bytes()
    before = ledger_contents(sqlite_path)
    if pin_contents is None:
        pin.unlink()
    else:
        pin.write_bytes(pin_contents)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new.ledger)
    with pytest.raises(ClaudeLedgerError):
        reserve(new, migrated, "unbound-pin", "reader")
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, new.ledger, attempts=1)
    assert ledger_contents(sqlite_path) == before
    assert (pin.read_bytes() if pin.exists() else None) == pin_contents
    pin.write_bytes(exact_pin)
    reopened = ClaudeCallLedger(project, new.ledger)
    require_store_transfer_window(project, new.ledger, attempts=1)
    finish(reopened, reserve(new, reopened, "restored-pin", "reader"), "reader")


@pytest.mark.parametrize(
    ("role", "state", "purpose"),
    [
        ("unknown", "succeeded", "evaluation"),
        ("reader", "unknown", "evaluation"),
        ("merged_vlm", "succeeded", "escalation"),
    ],
)
def test_649_cutover_refuses_bad_legacy_rows(tmp_path, role, state, purpose):
    legacy, target = synthetic_649_profiles()
    old, new = (ClaudeSettings.model_validate(data) for data in (legacy, target))
    project = paths(tmp_path)
    sqlite_path = tmp_path / old.ledger.path
    pin = sqlite_path.with_name(f".claude-named-window-{LEGACY}.pin")
    ledger = ClaudeCallLedger(project, old.ledger)
    finish(ledger, reserve(old, ledger, "old-reader", "reader"), "reader")
    with closing(sqlite3.connect(sqlite_path)) as connection, connection:
        connection.execute(
            "UPDATE claude_call_reservations SET role=?, state=?, purpose=?, job_id=?",
            (role, state, purpose, "legacy-job"),
        )
    before = ledger_contents(sqlite_path)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new.ledger)
    assert ledger_contents(sqlite_path) == before
    assert not pin.exists()


def test_649_reopen_and_preflight_refuse_corrupt_target_rows(tmp_path):
    _, target = synthetic_649_profiles()
    new = ClaudeSettings.model_validate(target)
    project = paths(tmp_path)
    sqlite_path = tmp_path / new.ledger.path
    ledger = ClaudeCallLedger(project, new.ledger)
    finish(ledger, reserve(new, ledger, "reader", "reader"), "reader")
    with closing(sqlite3.connect(sqlite_path)) as connection, connection:
        connection.execute("UPDATE claude_call_reservations SET state='unknown'")
    before = ledger_contents(sqlite_path)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new.ledger)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, new.ledger, attempts=1)
    assert ledger_contents(sqlite_path) == before


@pytest.mark.parametrize("bad", [None, "", "a" * 63, "A" * 64, "a" * 64 + "\n", True, 64])
def test_649_profile_rejects_invalid_budget_binding_source(bad):
    _, target = synthetic_649_profiles()
    with pytest.raises(ValidationError, match=SOURCE):
        ClaudeLedgerSettings.model_validate(dict(target["ledger"], **{SOURCE: bad}))


def test_649_binding_source_requires_named_escalation_limits():
    _, target = synthetic_649_profiles()
    raw = target["ledger"]
    unnamed = dict(raw)
    unnamed.pop("reader_window")
    with pytest.raises(ValidationError, match=ESCALATION_LIMITS):
        ClaudeLedgerSettings.model_validate(unnamed)
    raw.pop(ESCALATION_LIMITS)
    with pytest.raises(ValidationError, match=ESCALATION_LIMITS):
        ClaudeLedgerSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("stored_change", "profile_change"),
    [
        (("budget_sha256", "b" * 64), {}),
        (("budget_sha256", "b" * 64), {SOURCE: "b" * 64}),
        (("ledger_path", "runs/foreign.sqlite3"), {}),
        (("schema_version", "1"), {}),
        (("budget_binding_origin", "created_at_target"), {}),
        (None, {"max_successful_calls": 5001}),
        (None, {"role_limits": {"reader": 4999, "audit": 0, "planner": 0, "verification": 5}}),
    ],
)
def test_649_migration_refuses_unrecognized_or_rebound_source(
    tmp_path, stored_change, profile_change
):
    legacy, target = synthetic_649_profiles()
    old = ClaudeLedgerSettings.model_validate(legacy["ledger"])
    project = paths(tmp_path)
    ClaudeCallLedger(project, old)
    sqlite_path = tmp_path / old.path
    if stored_change is not None:
        key, value = stored_change
        with closing(sqlite3.connect(sqlite_path)) as connection, connection:
            connection.execute(
                "INSERT OR REPLACE INTO claude_ledger_meta VALUES (?, ?)", (key, value)
            )
    before = ledger_contents(sqlite_path)
    new = ClaudeLedgerSettings.model_validate(dict(target["ledger"], **profile_change))
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new)
    assert ledger_contents(sqlite_path) == before
    assert not sqlite_path.with_name(f".claude-named-window-{LEGACY}.pin").exists()


@pytest.mark.parametrize("driver_name", ["stdlib", "pysqlite3"])
def test_649_cutover_refuses_while_another_sqlite_writer_holds_lock(tmp_path, driver_name):
    legacy, target = synthetic_649_profiles()
    for profile in (legacy, target):
        profile["ledger"]["sqlite_driver"] = driver_name
        if driver_name == "stdlib":
            profile["ledger"]["sqlite_accepted_risk"] = "Test-only rollback journal fixture"
    old, new = (ClaudeLedgerSettings.model_validate(data["ledger"]) for data in (legacy, target))
    try:
        driver = SqliteDriver(old.sqlite_policy())
    except SqliteSetupError as error:
        pytest.skip(str(error))
    project = paths(tmp_path)
    sqlite_path = tmp_path / old.path
    ClaudeCallLedger(project, old)
    before = ledger_contents(sqlite_path)
    with closing(driver.connect(sqlite_path, isolation_level=None)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with ThreadPoolExecutor(max_workers=1) as executor:
            attempt = executor.submit(ClaudeCallLedger, project, new)
            try:
                with pytest.raises(ClaudeLedgerError):
                    attempt.result(timeout=2)
                assert ledger_contents(sqlite_path) == before
            finally:
                writer.rollback()
    ClaudeCallLedger(project, new)


def test_649_fresh_creation_pins_target_and_refuses_reset(tmp_path):
    _, target = synthetic_649_profiles()
    new = ClaudeLedgerSettings.model_validate(target["ledger"])
    project = paths(tmp_path)
    sqlite_path = tmp_path / new.path
    assert not sqlite_path.exists()
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_missing"):
        require_store_transfer_window(project, new, attempts=1)
    assert not sqlite_path.exists()
    ClaudeCallLedger(project, new)
    snapshot = ledger_contents(sqlite_path)
    assert snapshot[0]["budget_binding_origin"] == "created_at_target"
    assert new.budget_binding_migration_from_sha256 not in snapshot[0].values()
    assert snapshot[0]["budget_sha256"] == claude_window_budget_hash(new)
    require_store_transfer_window(project, new, attempts=1)
    ClaudeCallLedger(project, new)
    assert ledger_contents(sqlite_path) == snapshot
    sqlite_path.unlink()
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new)
    assert not sqlite_path.exists()


def test_649_only_cutover_writer_uses_zero_wait(tmp_path, monkeypatch):
    legacy, target = synthetic_649_profiles()
    old = ClaudeLedgerSettings.model_validate(legacy["ledger"])
    new = ClaudeLedgerSettings.model_validate(dict(target["ledger"], busy_timeout_ms=137))
    project = paths(tmp_path / "migrate")
    fresh_project = paths(tmp_path / "fresh")
    ClaudeCallLedger(project, old)
    connect = SqliteDriver.connect
    timeouts = []

    def record_connection(driver, database, **options):
        timeouts.append((database.rsplit("mode=", 1)[-1], options["timeout"]))
        return connect(driver, database, **options)

    monkeypatch.setattr(SqliteDriver, "connect", record_connection)
    ClaudeCallLedger(fresh_project, new)
    assert timeouts == [("rw", 0.137)]
    timeouts.clear()
    ClaudeCallLedger(project, new)
    assert timeouts == [("ro", 0.137), ("rw", 0)]
    timeouts.clear()
    ClaudeCallLedger(project, new)
    assert timeouts == [("ro", 0.137), ("rw", 0.137)]


def test_649_existing_empty_database_is_not_new_target(tmp_path):
    _, target = synthetic_649_profiles()
    new = ClaudeLedgerSettings.model_validate(target["ledger"])
    sqlite_path = tmp_path / new.path
    sqlite_path.parent.mkdir()
    sqlite_path.touch()
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), new)
    assert sqlite_path.read_bytes() == b""


def test_649_cutover_rolls_back_on_foreign_pin_and_reuses_exact_pin(tmp_path):
    legacy, target = synthetic_649_profiles()
    old, new = (ClaudeLedgerSettings.model_validate(data["ledger"]) for data in (legacy, target))
    project = paths(tmp_path)
    sqlite_path = tmp_path / old.path
    ClaudeCallLedger(project, old)
    before = ledger_contents(sqlite_path)
    pin = sqlite_path.with_name(f".claude-named-window-{LEGACY}.pin")
    pin.write_bytes(b"foreign\n")
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, new)
    assert ledger_contents(sqlite_path) == before
    assert pin.read_bytes() == b"foreign\n"
    meta = before[0]
    exact = f"{meta['instance_id']}\n{meta['ledger_path']}\n".encode()
    pin.write_bytes(exact)
    ClaudeCallLedger(project, new)
    assert pin.read_bytes() == exact
    assert ledger_contents(sqlite_path)[0]["budget_sha256"] == claude_window_budget_hash(new)


@given(foreign_sha=st.binary(min_size=32, max_size=32).map(bytes.hex))
@hypothesis_settings(max_examples=12, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_property_649_profile_cannot_authorize_a_foreign_digest(tmp_path, foreign_sha):
    legacy, target = synthetic_649_profiles()
    assume(foreign_sha != target["ledger"][SOURCE])
    old = ClaudeLedgerSettings.model_validate(legacy["ledger"])
    project = paths(tmp_path / uuid4().hex)
    sqlite_path = project.root / old.path
    ClaudeCallLedger(project, old)
    target["ledger"][SOURCE] = foreign_sha
    with closing(sqlite3.connect(sqlite_path)) as connection, connection:
        connection.execute(
            "UPDATE claude_ledger_meta SET value=? WHERE key='budget_sha256'", (foreign_sha,)
        )
    before = ledger_contents(sqlite_path)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, ClaudeLedgerSettings.model_validate(target["ledger"]))
    assert ledger_contents(sqlite_path) == before


def test_expanded_v2_window_reopens_with_reader_and_escalation_rows(tmp_path):
    config, store = open_ledger(tmp_path)
    for role in ("reader", "merged_vlm", "sam_concept"):
        finish(store, reserve(config, store, role, role), role)
    reopened = ClaudeCallLedger(paths(tmp_path), config.ledger)
    require_store_transfer_window(paths(tmp_path), config.ledger, attempts=1)
    limits = reopened.call_limits("sam_concept")
    assert limits is not None
    assert (limits["manifest_sha256"], limits["role"], limits["total"]) == (DIGEST, "4", "13")


def test_escalation_usd_exhaustion_rolls_back_window_role_reservation(tmp_path):
    config, store = open_ledger(tmp_path, planner=1)
    budget = config.escalation.budget
    no_credit = budget.model_copy(
        update={
            "usd": budget.usd.model_copy(
                update={"monthly_credit_usd": dict.fromkeys(budget.usd.monthly_credit_usd, 0.0)}
            )
        }
    )
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        reserve(config, store, "retry", "merged_vlm", budget=no_credit)
    assert store.call_limits("retry") is None
    reserve(config, store, "retry", "merged_vlm")


@pytest.mark.parametrize("total", [12, 13])
def test_reader_preflight_survives_escalation_calls_within_reader_ceiling(tmp_path, total):
    config, ledger = open_ledger(tmp_path, total=total)
    finish(ledger, reserve(config, ledger, "planner-1", "merged_vlm", attempts=6), "merged_vlm")
    finish(ledger, reserve(config, ledger, "sam-1", "sam_concept", attempts=4), "sam_concept")
    require_store_transfer_window(paths(tmp_path), config.ledger, attempts=2)
    if total == 13:
        require_store_transfer_window(paths(tmp_path), config.ledger, attempts=3)
    else:
        with pytest.raises(StoreTransferWindowError, match="store_transfer_window_spent"):
            require_store_transfer_window(paths(tmp_path), config.ledger, attempts=3)


@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    st.lists(
        st.tuples(
            st.sampled_from(("reader", "merged_vlm", "sam_concept")),
            st.integers(min_value=1, max_value=3),
            st.sampled_from(
                ("succeeded", "ambiguous", "cancelled", "no_response", "api_error", "held")
            ),
            st.integers(min_value=0, max_value=2),
        ),
        min_size=1,
        max_size=30,
    )
)
def test_property_named_window_reserve_and_settle_respects_all_caps(tmp_path, sequence):
    config, ledger = open_ledger(
        tmp_path / uuid4().hex,
        total=7,
        reader=3,
        planner=5,
        sam=4,
        job=4,
        day=6,
        key=6,
        errors=3,
    )
    seen: list[tuple[Role, int, str, int]] = []
    ceilings = {"reader": 3, "merged_vlm": 5, "sam_concept": 4}
    for index, (role, attempts, state, job) in enumerate(sequence):
        call_id = f"property-{index}"
        charged = [row for row in seen if row[2] not in {"cancelled", "no_response"}]
        spend = [row for row in charged if row[0] != "reader" and row[2] != "api_error"]
        errors = [row for row in charged if row[0] != "reader" and row[2] in {"api_error", "held"}]
        allowed = (
            sum(row[1] for row in charged) + attempts <= 7
            and sum(row[1] for row in charged if row[0] == role) + attempts <= ceilings[role]
        )
        if role != "reader":
            allowed = allowed and (
                sum(row[1] for row in spend) + attempts <= 6
                and sum(row[1] for row in spend if row[3] == job) + attempts <= 4
                and len(errors) < 3
            )
        if not allowed:
            with pytest.raises(ClaudeBudgetExhaustedError):
                reserve(config, ledger, call_id, role, job=f"job-{job}", attempts=attempts)
            assert ledger.call_limits(call_id) is None
            continue
        slot = reserve(config, ledger, call_id, role, job=f"job-{job}", attempts=attempts)
        if role == "reader" and state == "no_response":
            state = "cancelled"
        if state != "held":
            finish(ledger, slot, role, state)
        seen.append((role, attempts, state, job))


@pytest.mark.asyncio
async def test_named_window_planner_repair_is_reserved_through_the_real_route(tmp_path):
    from image_correction.claude_merged_escalation import MergedEscalationError

    raw = expanded_raw(planner=2)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    config = ClaudeSettings.model_validate(raw)
    route, _, ledger, fake = stack(tmp_path, configured=config)
    await complete(route)
    await complete(route, repair=True)
    with pytest.raises(MergedEscalationError):
        await complete(route, job_id="second-job")
    assert len(fake.calls) == 2
    assert ledger.escalation_counts()["successful_24h"] == 2


@pytest.mark.parametrize(
    "bad",
    (
        None,
        {},
        {"merged_vlm": 6, "sam_concept": 4, **NAMED_755_ZERO, "audit": 1},
        # Decision 755 (C2): an added field is required, never defaulted.
        {"merged_vlm": 6, "sam_concept": 4},
    ),
)
def test_named_window_refuses_malformed_ceiling_mapping(bad):
    raw = expanded_raw()
    raw["ledger"]["named_escalation_role_limits"] = bad
    with pytest.raises(ValidationError, match="named_escalation_role_limits"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("field", "override", "invalid"),
    (
        ("authorizing_decision", "665", "pending"),
        ("job_manifest_path", "configs/other-sam.json", "../outside.json"),
        ("job_manifest_sha256", "a" * 64, "unpinned"),
    ),
)
def test_named_sam_grant_fields_are_explicit(field, override, invalid):
    raw = expanded_raw()
    grant = raw["escalation"]["named_sam_concept"]
    grant[field] = override
    config = ClaudeSettings.model_validate(raw)
    assert getattr(config.escalation.named_sam_concept, field) == override
    grant[field] = invalid
    with pytest.raises(ValidationError, match=field):
        ClaudeSettings.model_validate(raw)
    del grant[field]
    with pytest.raises(ValidationError, match="must declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)


def _named_sam_manifest(tmp_path, *, altered_table=None, mode="edit", raw=None):
    from image_correction.claude_arm_manifest import (
        NAMED_SAM_MANIFEST_RULES,
        named_sam_manifest_limits,
    )

    if raw is None:
        raw = expanded_raw()
    config = ClaudeSettings.model_validate(raw)
    project_paths = paths(tmp_path)
    manifest = {
        "schema": NAMED_SAM_MANIFEST_RULES.schema,
        "authorizing_decision": "664",
        "limits": {**named_sam_manifest_limits(config, 2), **(altered_table or {})},
        "jobs": [{"mode": mode, "original_sha256": DIGEST}],
    }
    encoded = json.dumps(manifest).encode()
    grant = raw["escalation"]["named_sam_concept"]
    (tmp_path / grant["job_manifest_path"]).write_bytes(encoded)
    grant["job_manifest_sha256"] = hashlib.sha256(encoded).hexdigest()
    return ClaudeSettings.model_validate(raw), project_paths


@pytest.mark.parametrize(
    "altered",
    [
        {"reader_window": "other-window"},
        {"ledger_path": "runs/other.sqlite3"},
        {"ledger_budget_sha256": "5" * 64},
        {"sam_job_attempt_limit": 1},
        {"attempts_per_call": True},
    ],
)
def test_named_sam_refuses_manifest_bound_to_other_budget_or_identity(tmp_path, altered):
    from image_correction.claude_arm_manifest import load_named_sam_manifest
    from image_correction.claude_capabilities import ClaudeSetupError

    config, project_paths = _named_sam_manifest(tmp_path, altered_table=altered)
    with pytest.raises(ClaudeSetupError, match="other call limits"):
        load_named_sam_manifest(project_paths, config, 2)


def test_named_sam_refuses_wrong_mode_and_manifest_bytes(tmp_path):
    from image_correction.claude_arm_manifest import load_named_sam_manifest
    from image_correction.claude_capabilities import ClaudeSetupError

    config, project_paths = _named_sam_manifest(tmp_path, mode="generate")
    with pytest.raises(ClaudeSetupError, match="invalid job"):
        load_named_sam_manifest(project_paths, config, 2)
    config, project_paths = _named_sam_manifest(tmp_path)
    grant = config.escalation.named_sam_concept
    assert grant is not None
    (tmp_path / grant.job_manifest_path).write_bytes(b"{}")
    with pytest.raises(ClaudeSetupError, match="pinned digest"):
        load_named_sam_manifest(project_paths, config, 2)


def test_named_sam_transport_refuses_unbound_jobs_and_sends_only_text(tmp_path):
    from image_correction.claude_arm_manifest import load_named_sam_manifest
    from image_correction.claude_escalation import ClaudeEscalationController
    from image_correction.claude_reference_verifier import ClaudeReferenceVerifier
    from image_correction.generation_reference_verification import ReferenceVerifierError
    from tests.unit.claude_fixtures import client

    config, project_paths = _named_sam_manifest(tmp_path)
    transport, ledger, factory = client(tmp_path, configured=config)
    controller = ClaudeEscalationController(transport, ledger, allow_cloud=True)
    manifest = load_named_sam_manifest(project_paths, config, 2)
    verifier = ClaudeReferenceVerifier(
        controller=controller,
        manifest=manifest,
        role="sam_concept",
        job_mode="edit",
        named_sam_role_cap=2,
    )
    request = {
        "system_text": "Translate the concept.",
        "user_text": "labelled ENTITY",
        "images": (),
        "owner_run_id": "test-edit",
        "response_schema": {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "additionalProperties": False,
        },
        "timeout_seconds": 20.0,
    }
    with pytest.raises(ReferenceVerifierError):
        verifier(**request, allow_cloud=True, original_prompt_sha256="7" * 64)
    with pytest.raises(ReferenceVerifierError):
        verifier(**request, allow_cloud=False, original_prompt_sha256=DIGEST)
    assert not factory.client.calls
    reply = verifier(**request, allow_cloud=True, original_prompt_sha256=DIGEST)
    assert len(factory.client.calls) == 1
    outbound = json.dumps(factory.client.calls[0]["messages"])
    assert "labelled ENTITY" in outbound
    assert '"type": "image"' not in outbound
    admitted = ledger.call_limits(reply.call_id)
    assert admitted is not None and admitted["manifest_sha256"] == manifest.sha256


def test_composed_demo_edit_profile_uses_named_sam_factory(tmp_path):
    from image_correction.concept_provider_clients import cloud_concept_client_factory
    from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
    from image_correction.vlm_prompts import RenderedVlmPrompt
    from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, FakeFactory
    from tests.unit.test_demo_overlay_655 import _flow

    old_raw, target_raw = synthetic_649_profiles()
    config, project_paths = _named_sam_manifest(tmp_path, raw=target_raw)
    old_ledger = ClaudeCallLedger(
        project_paths, ClaudeLedgerSettings.model_validate(old_raw["ledger"])
    )
    reserve(ClaudeSettings.model_validate(old_raw), old_ledger, "old-index", "reader")
    ClaudeCallLedger(project_paths, config.ledger)
    raw = _flow("r3-gen-8gb-correction")
    raw["claude"] = config.model_dump(mode="json")
    raw["count_verification"] = sam_raw()["count_verification"]
    settings = RuntimeSettings.model_validate(raw)
    resolved = ResolvedRuntimeSettings(settings, project_paths, {}, {}, {})
    fake = FakeClient()
    factory = cloud_concept_client_factory(
        resolved, claude_client_factory=FakeFactory(fake), secret_loader=DummySecretLoader()
    )
    prompt = RenderedVlmPrompt("sam_concept", "Translate.", "labelled ENTITY", (), (), 10, 15)
    with factory() as route:
        route.bind_job(job_id="named-edit", allow_cloud=True, original_prompt_sha256=DIGEST)
        result = route.request_validated(
            prompt=prompt,
            images=(),
            owner_run_id="named-edit",
            validator=dict,
            expected_schema={
                "type": "object",
                "properties": {"answer": {"type": "string"}},
                "required": ["answer"],
                "additionalProperties": False,
            },
            timeout_seconds=10.0,
        )
    assert len(fake.calls) == 1
    assert result.value == {"answer": "ok"}
