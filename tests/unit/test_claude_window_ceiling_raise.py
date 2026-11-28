"""Decision 687: a checked role-ceiling raise inside a named Claude window (CPU, tmp ledgers only).

Fail-closed invariant: a named window opens, admits or reads only when its stored identity hash
equals the profile's base-ceiling hash AND its append-only raise chain is linear, every row
reproduces its own digest, and the head is exactly the profile's declared record (no record: no
chain). Ceilings in force only rise, each stays within the unchanged total, and no raise writes
meta, reservations or call-limit rows. Every other state refuses.

Synthetic ledgers under ``tmp_path`` only; the real 649 ledger is never opened.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, event, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeCeilingRaisePendingError,
    ClaudeCeilingRaiseStaleError,
    ClaudeLedgerError,
    ClaudeNamedSamAdmission,
    StoreTransferWindowError,
    _ceiling_chain,
    claude_window_budget_hash,
    raise_role_ceilings,
    require_store_transfer_window,
)
from image_correction.claude_settings import (
    ClaudeLedgerSettings,
    ClaudeSettings,
    claude_ceiling_raise_digest,
    claude_ceiling_raise_sha256,
    claude_ledger_ceilings,
    claude_window_identity_sha256,
)
from image_correction.paths import ProjectPaths
from tests.unit.claude_fixtures import USD_CALL, legacy_budget_sha, paths
from tests.unit.test_claude_ledger_window_roles import window_profile
from tests.unit.test_claude_window_escalation import (
    DIGEST,
    ESCALATION_LIMITS,
    LEGACY,
    NAMED_755_ZERO,
    SOURCE,
    expanded_raw,
    finish,
    reserve,
)

RAISE = "role_ceiling_raise"
TABLE = "claude_ledger_ceiling_raises"
# Lookalikes spelled by code point (Python NFKC-normalizes identifiers, never dict keys or text).
FULL_WIDTH_687 = "".join(map(chr, (0xFF16, 0xFF18, 0xFF17)))
ARABIC_INDIC_687 = "".join(map(chr, (0x0666, 0x0668, 0x0667)))
ROMAN_L_KEY = f"merged_v{chr(0x217C)}m"
FULL_WIDTH_M_KEY = f"{chr(0xFF4D)}erged_vlm"


def window_profiles(total: int = 5000, reader: int = 5000) -> tuple[dict[str, Any], dict[str, Any]]:
    """A legacy named window and its migrated target (the 649 shape, any total)."""

    legacy = window_profile(total=total, reader=reader, verification=5, errors=20)
    legacy["ledger"].update(reader_window=LEGACY, path=f"runs/{LEGACY}.sqlite3")
    target = expanded_raw(total=total, reader=reader)
    target["ledger"] = dict(
        legacy["ledger"],
        named_escalation_role_limits={"merged_vlm": 6, "sam_concept": 4, **NAMED_755_ZERO},
        budget_binding_migration_from_sha256=legacy_budget_sha(legacy["ledger"]),
    )
    return legacy, target


def migrated(root: Path, **options: int) -> tuple[dict[str, Any], ClaudeSettings, ProjectPaths]:
    """A synthetic window with one reader call, migrated once (the real 649 history)."""

    legacy, target = window_profiles(**options)
    old, new = (ClaudeSettings.model_validate(value) for value in (legacy, target))
    project = paths(root)
    old_ledger = ClaudeCallLedger(project, old.ledger)
    finish(old_ledger, reserve(old, old_ledger, "index-reader", "reader"), "reader")
    ClaudeCallLedger(project, new.ledger)
    return target, new, project


def raised(
    target: dict[str, Any],
    *,
    merged: int = 24,
    sam: int | None = None,
    verification: int | None = None,
    previous: str | None = None,
    decision: str = "687",
) -> dict[str, Any]:
    """``target`` with a raise; ``base`` is always the window's identity ceilings."""

    raw = copy.deepcopy(target)
    ledger = raw["ledger"]
    base = {
        "role_limits": dict(ledger["role_limits"]),
        ESCALATION_LIMITS: dict(ledger[ESCALATION_LIMITS]),
    }
    window = claude_window_budget_hash(ClaudeLedgerSettings.model_validate(ledger))
    ledger[ESCALATION_LIMITS] = {
        "merged_vlm": merged,
        "sam_concept": base[ESCALATION_LIMITS]["sam_concept"] if sam is None else sam,
        **NAMED_755_ZERO,
    }
    if verification is not None:
        ledger["role_limits"] = dict(ledger["role_limits"], verification=verification)
    ledger[RAISE] = {
        "authorizing_decision": decision,
        "window_budget_sha256": window,
        "previous_raise_sha256": previous,
        "base": base,
    }
    return raw


def settings_of(raw: dict[str, Any]) -> ClaudeSettings:
    return ClaudeSettings.model_validate(raw)


def apply(project: ProjectPaths, raw: dict[str, Any], *, write: bool = True) -> str:
    return raise_role_ceilings(project, settings_of(raw).ledger, apply=write).outcome


def ledger_file(root: Path) -> Path:
    return root / "runs" / f"{LEGACY}.sqlite3"


def snapshot(root: Path) -> tuple[dict[str, str], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    with closing(sqlite3.connect(ledger_file(root))) as connection:
        meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
        rows = connection.execute("SELECT * FROM claude_call_reservations ORDER BY call_id")
        limits = connection.execute("SELECT * FROM claude_call_limits ORDER BY call_id")
        return meta, rows.fetchall(), limits.fetchall()


def chain(root: Path) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(ledger_file(root))) as connection:
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
        ).fetchone():
            return []
        return connection.execute(
            f"SELECT raise_sha256, previous_sha256, ceilings_json FROM {TABLE} ORDER BY seq"
        ).fetchall()


def tamper(root: Path, sql: str, parameters: tuple[Any, ...] = ()) -> None:
    with closing(sqlite3.connect(ledger_file(root))) as connection:
        connection.execute(sql, parameters)
        connection.commit()


def escalate(config: ClaudeSettings, ledger: ClaudeCallLedger, count: int, prefix: str) -> int:
    """Admit up to ``count`` merged-VLM calls (one job each); return how many were admitted."""

    admitted = 0
    for index in range(count):
        try:
            slot = reserve(config, ledger, f"{prefix}-{index}", "merged_vlm", job=f"j{index}")
        except ClaudeBudgetExhaustedError:
            break
        finish(ledger, slot, "merged_vlm")
        admitted += 1
    return admitted


# Override tests (O1-O7).


def test_o1_raise_applies_keeps_identity_and_admits_the_raised_role(tmp_path):
    target, base_config, project = migrated(tmp_path)
    before_meta = snapshot(tmp_path)[0]
    profile = raised(target, merged=24)
    config = settings_of(profile)

    assert claude_window_budget_hash(config.ledger) == claude_window_budget_hash(base_config.ledger)
    assert apply(project, profile) == "applied"
    ledger = ClaudeCallLedger(project, config.ledger)
    assert escalate(config, ledger, 9, "a") == 9  # beyond the base ceiling of 6
    assert snapshot(tmp_path)[0] == before_meta
    assert config.ledger.max_successful_calls == 5000


def test_o1_the_raised_ceiling_still_stops_admission(tmp_path):
    target, _, project = migrated(tmp_path)
    profile = raised(target, merged=8)
    config = settings_of(profile)
    apply(project, profile)
    ledger = ClaudeCallLedger(project, config.ledger)

    assert escalate(config, ledger, 12, "a") == 8


def test_o2_a_chained_second_raise_applies(tmp_path):
    target, _, project = migrated(tmp_path)
    first = raised(target, merged=24)
    apply(project, first)
    head = claude_ceiling_raise_sha256(settings_of(first).ledger)
    second = raised(target, merged=30, verification=7, previous=head)

    assert apply(project, second) == "applied"
    rows = chain(tmp_path)
    assert [row[1] for row in rows] == [None, head]
    ClaudeCallLedger(project, settings_of(second).ledger)


def test_o3_reapplying_the_same_record_is_a_no_op(tmp_path):
    target, _, project = migrated(tmp_path)
    profile = raised(target)

    assert [apply(project, profile) for _ in range(3)] == ["applied", "unchanged", "unchanged"]
    assert len(chain(tmp_path)) == 1


def test_o4_old_limit_rows_stay_and_new_calls_record_the_raised_limit(tmp_path):
    target, base_config, project = migrated(tmp_path)
    old_ledger = ClaudeCallLedger(project, base_config.ledger)
    finish(old_ledger, reserve(base_config, old_ledger, "old", "merged_vlm"), "merged_vlm")
    before = snapshot(tmp_path)
    profile = raised(target, merged=24)
    config = settings_of(profile)
    apply(project, profile)
    ledger = ClaudeCallLedger(project, config.ledger)
    finish(ledger, reserve(config, ledger, "new", "merged_vlm", job="other"), "merged_vlm")

    after = snapshot(tmp_path)
    assert after[0] == before[0]
    assert set(before[1]) <= set(after[1]) and set(before[2]) <= set(after[2])
    with closing(sqlite3.connect(ledger_file(tmp_path))) as connection:
        limits = dict(
            connection.execute(
                "SELECT call_id, role_limit || '/' || limits_sha256 FROM claude_call_limits "
                "WHERE call_id IN ('old', 'new')"
            )
        )
    assert limits["old"] == f"6/{claude_window_budget_hash(base_config.ledger)}"
    assert limits["new"] == f"24/{claude_ceiling_raise_sha256(config.ledger)}"


@pytest.mark.parametrize("spelling", ("runs/{}.sqlite3", "./runs/{}.sqlite3", "runs\\{}.sqlite3"))
def test_o5_the_read_only_check_passes_after_the_raise(tmp_path, spelling):
    target, _, project = migrated(tmp_path)
    profile = raised(target)
    apply(project, profile)
    profile["ledger"]["path"] = spelling.format(LEGACY)

    require_store_transfer_window(project, settings_of(profile).ledger, attempts=1)


def test_o6_named_sam_and_the_client_bind_the_identity_hash(tmp_path):
    target, base_config, project = migrated(tmp_path)
    profile = raised(target, merged=24, sam=8)
    config = settings_of(profile)
    apply(project, profile)
    ledger = ClaudeCallLedger(project, config.ledger)
    grant = ClaudeNamedSamAdmission("j", claude_window_budget_hash(base_config.ledger), DIGEST)
    slot = ledger.reserve_escalation(
        "sam", DIGEST, "sam_concept", "j", config.escalation.budget, USD_CALL, 10, named_sam=grant
    )
    finish(ledger, slot, "sam_concept")

    ledger.require_matching_named_window(config.ledger)
    with pytest.raises(ClaudeLedgerError):
        # Same identity, different ceilings in force: a client must not compose with it.
        ledger.require_matching_named_window(base_config.ledger)


# Refusal tests (R1-R11).


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"merged": 5001}, "named window total"),  # R1 above the total
        ({"merged": 5}, "at least its base"),  # R2 below the base
        ({"merged": 24, "sam": 3}, "at least its base"),  # R2 one rises, another falls
        ({"merged": 6}, "raise at least one"),  # nothing rises
        ({"verification": 5001}, "fit the global ceiling"),  # R1 an evaluation role
    ],
)
def test_r1_r2_out_of_range_ceilings_are_refused_at_load(change, match):
    _, target = window_profiles()

    with pytest.raises(ValidationError, match=match):
        settings_of(raised(target, **change))


@pytest.mark.parametrize(
    "edit",
    [
        lambda ledger: ledger[RAISE]["base"][ESCALATION_LIMITS].update(merged_vlm=7),  # R3
        lambda ledger: ledger[RAISE]["base"]["role_limits"].update(verification=4),  # R3
        lambda ledger: ledger[RAISE].update(window_budget_sha256="0" * 64),  # R3
        lambda ledger: ledger.update(max_successful_calls=5001),  # R4 (4999 fails earlier)
        lambda ledger: ledger.update(max_api_errors=21),  # R4
        lambda ledger: ledger.update(reader_window="other-649", path="runs/other-649.sqlite3"),
    ],
)
def test_r3_r4_a_raise_that_does_not_reproduce_the_window_is_refused(edit):
    _, target = window_profiles()
    profile = raised(target)
    edit(profile["ledger"])

    with pytest.raises(ValidationError, match="reproduce the window budget hash"):
        settings_of(profile)


def test_r2_a_ceiling_below_the_head_is_refused_at_apply(tmp_path):
    target, _, project = migrated(tmp_path)
    first = raised(target, merged=24)
    apply(project, first)
    lower = raised(
        # merged_vlm falls below the head while sam_concept rises: only the head floor refuses.
        target,
        merged=12,
        sam=8,
        previous=claude_ceiling_raise_sha256(settings_of(first).ledger),
    )

    with pytest.raises(ClaudeLedgerError) as caught:
        apply(project, lower)
    assert type(caught.value) is ClaudeLedgerError
    assert len(chain(tmp_path)) == 1


def test_r5_stale_and_replayed_records_are_refused(tmp_path):
    target, _, project = migrated(tmp_path)
    first = raised(target, merged=24)
    apply(project, first)
    rival = raised(target, merged=30)  # also claims the empty chain
    second = raised(
        target, merged=30, previous=claude_ceiling_raise_sha256(settings_of(first).ledger)
    )

    with pytest.raises(ClaudeCeilingRaiseStaleError):
        apply(project, rival)
    apply(project, second)
    with pytest.raises(ClaudeCeilingRaiseStaleError):
        apply(project, first)
    with pytest.raises(ClaudeLedgerError) as caught:
        ClaudeCallLedger(project, settings_of(first).ledger)
    assert not isinstance(caught.value, ClaudeCeilingRaisePendingError)


def test_r6_a_profile_without_the_raise_and_a_pending_raise_are_refused(tmp_path):
    target, base_config, project = migrated(tmp_path)
    pending = settings_of(raised(target))

    with pytest.raises(ClaudeCeilingRaisePendingError):
        ClaudeCallLedger(project, pending.ledger)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_raise_pending"):
        require_store_transfer_window(project, pending.ledger, attempts=1)
    apply(project, raised(target))
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, base_config.ledger)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, base_config.ledger, attempts=1)


def test_r6_a_raise_never_creates_or_migrates_a_ledger(tmp_path):
    legacy, target = window_profiles()
    profile = settings_of(raised(target))

    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), profile.ledger)
    with pytest.raises(ClaudeLedgerError):
        raise_role_ceilings(paths(tmp_path), profile.ledger, apply=True)
    assert not ledger_file(tmp_path).exists()
    old = settings_of(legacy)
    ClaudeCallLedger(paths(tmp_path), old.ledger)  # a legacy ledger, not yet migrated
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(paths(tmp_path), profile.ledger)
    assert snapshot(tmp_path)[0]["budget_sha256"] == legacy_budget_sha(legacy["ledger"])


@pytest.mark.parametrize(
    "edit",
    [
        lambda block: block.pop("previous_raise_sha256"),  # missing
        lambda block: block.pop("base"),
        lambda block: block.update(extra=1),  # extra key
        lambda block: block["base"].update(extra={}),
        lambda block: block["base"]["role_limits"].update(planner=None),  # None ceiling
        lambda block: block.update(authorizing_decision=FULL_WIDTH_687),
        lambda block: block.update(authorizing_decision=ARABIC_INDIC_687),
        lambda block: block.update(authorizing_decision="687\n"),
        lambda block: block.update(authorizing_decision=687),
        lambda block: block.update(previous_raise_sha256="A" * 64),
        lambda block: block["base"][ESCALATION_LIMITS].update({ROMAN_L_KEY: 6}),
        lambda block: block["base"][ESCALATION_LIMITS].update({FULL_WIDTH_M_KEY: 6}),
    ],
)
def test_r7_malformed_raise_records_are_refused(edit):
    _, target = window_profiles()
    profile = raised(target)
    edit(profile["ledger"][RAISE])

    with pytest.raises(ValidationError):
        settings_of(profile)


def test_r7_an_explicit_null_raise_is_refused():
    _, target = window_profiles()
    target["ledger"][RAISE] = None

    with pytest.raises(ValidationError, match="role_ceiling_raise must be a mapping"):
        settings_of(target)


@pytest.mark.parametrize(
    "value",
    [
        '{"named_escalation_role_limits":{"merged_vlm":48,"sam_concept":4},"role_limits":'
        '{"audit":0,"planner":0,"reader":5000,"verification":5}}',  # a different ceiling
        "[" * 80 + "]" * 80,  # R8 too deep
        '{"role_limits":{},"role_limits":{}}',  # duplicate keys
        "not json",
    ],
)
def test_r8_a_tampered_chain_row_is_refused(tmp_path, value):
    target, _, project = migrated(tmp_path)
    profile = raised(target)
    apply(project, profile)
    tamper(tmp_path, f"UPDATE {TABLE} SET ceilings_json=?", (value,))

    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, settings_of(profile).ledger)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, settings_of(profile).ledger, attempts=1)


@pytest.mark.parametrize(
    "sql",
    [
        f"UPDATE {TABLE} SET previous_sha256='{'1' * 64}'",
        f"UPDATE {TABLE} SET window_budget_sha256='{'1' * 64}'",
        f"UPDATE {TABLE} SET authorizing_decision='{FULL_WIDTH_687}'",
        f"UPDATE {TABLE} SET used_json='{{\"total\":true}}'",
    ],
)
def test_r8_tampered_chain_fields_are_refused(tmp_path, sql):
    target, _, project = migrated(tmp_path)
    profile = raised(target)
    apply(project, profile)
    tamper(tmp_path, sql)

    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, settings_of(profile).ledger)


def test_r9_a_ceiling_below_the_spent_calls_is_refused(tmp_path):
    target, _, project = migrated(tmp_path)
    for index in range(8):  # a tampered fixture: more merged-VLM rows than the base admits
        tamper(
            tmp_path,
            "INSERT INTO claude_call_reservations (call_id, request_sha256, role, commit_token, "
            "state, purpose, job_id, reserved_at) VALUES (?, ?, 'merged_vlm', ?, 'succeeded', "
            "'escalation', 'j', 1.0)",
            (f"t{index}", DIGEST, uuid4().hex),
        )

    with pytest.raises(ClaudeLedgerError):
        apply(project, raised(target, merged=7))
    assert chain(tmp_path) == []
    assert apply(project, raised(target, merged=8)) == "applied"


# Chain-read class sweep: every check in `_ceiling_chain`, each planted alone in a row whose digest
# is recomputed over the planted fields (as a forger with write access would), so no other check
# can mask its deletion.

COLUMNS = (
    "raise_sha256",
    "previous_sha256",
    "window_budget_sha256",
    "authorizing_decision",
    "ceilings_json",
    "used_json",
)


def test_x1_a_stored_row_that_lowers_a_ceiling_is_refused_on_open(tmp_path):
    target, _, project = migrated(tmp_path)
    first = raised(target, merged=24)
    apply(project, first)
    head = claude_ceiling_raise_sha256(settings_of(first).ledger)
    lowered = settings_of(raised(target, merged=12, previous=head)).ledger
    with closing(sqlite3.connect(ledger_file(tmp_path))) as connection:
        ((used_json,),) = connection.execute(f"SELECT used_json FROM {TABLE}").fetchall()
    tamper(  # the row `apply` refuses to write (M4), digest valid, head equals the profile
        tmp_path,
        f"INSERT INTO {TABLE} ({', '.join(COLUMNS)}, raised_at) VALUES (?, ?, ?, ?, ?, ?, 2.0)",
        (
            claude_ceiling_raise_sha256(lowered),
            head,
            claude_window_identity_sha256(lowered),
            "687",
            json.dumps(claude_ledger_ceilings(lowered), sort_keys=True, separators=(",", ":")),
            used_json,
        ),
    )

    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, lowered)
    with pytest.raises(StoreTransferWindowError, match="store_transfer_window_unreadable"):
        require_store_transfer_window(project, lowered, attempts=1)


def _set(group: str, role: str, value: Any) -> Any:
    def edit(fields: dict[str, Any]) -> None:
        target = fields["ceilings"] if group.startswith("c.") else fields["used"]
        key = group.removeprefix("c.").removeprefix("u.")
        if key == "total":
            target["total"] = value
        else:
            target.setdefault(key, {})[role] = value

    return edit


CHAIN_READ_CHECKS = {
    "previous_is_head": lambda f: f.update(previous="1" * 64),
    "window_is_identity": lambda f: f.update(window="1" * 64),
    "decision_is_text": lambda f: f.update(decision=b"687", digest_decision="687"),
    "decision_pattern": lambda f: f.update(decision=FULL_WIDTH_687),
    "spent_is_int": _set("u.total", "", True),
    "spent_within_total": _set("u.total", "", 5001),
    "ceiling_not_below_floor": _set("c.named_escalation_role_limits", "merged_vlm", 5),
    "ceiling_within_total": _set("c.role_limits", "reader", 5001),
    "used_within_ceiling": _set("u.named_escalation_role_limits", "merged_vlm", 25),
    "digest_recomputes": lambda f: f.update(digest="2" * 64),
    "ceiling_is_int": _set("c.role_limits", "planner", True),
    "ceiling_role_set": _set("c.role_limits", "extra", 0),
    "ceiling_group_set": _set("c.extra", "x", 0),
    "used_not_negative": _set("u.role_limits", "planner", -1),
    "used_group_set": lambda f: f["used"].pop("role_limits"),
}


@pytest.mark.parametrize("check", [None, *CHAIN_READ_CHECKS])
def test_each_chain_read_check_refuses_its_planted_row(tmp_path, check):
    target, _, project = migrated(tmp_path)
    settings = settings_of(raised(target)).ledger
    raise_role_ceilings(project, settings, apply=True)
    with closing(sqlite3.connect(ledger_file(tmp_path))) as connection:
        stored = connection.execute(f"SELECT {', '.join(COLUMNS)} FROM {TABLE}").fetchone()
        fields: dict[str, Any] = {
            "previous": None,
            "window": stored[2],
            "decision": stored[3],
            "ceilings": json.loads(stored[4]),
            "used": json.loads(stored[5]),
        }
        if check is not None:
            CHAIN_READ_CHECKS[check](fields)
        digest = fields.get("digest") or claude_ceiling_raise_digest(
            window_budget_sha256=claude_window_identity_sha256(settings),
            previous_raise_sha256=None,
            authorizing_decision=fields.get("digest_decision", fields["decision"]),
            ceilings=fields["ceilings"],
        )
        connection.execute(
            f"UPDATE {TABLE} SET {', '.join(f'{name}=?' for name in COLUMNS)}",
            (
                digest,
                fields["previous"],
                fields["window"],
                fields["decision"],
                json.dumps(fields["ceilings"]),
                json.dumps(fields["used"]),
            ),
        )
        connection.commit()
        if check is None:  # the unplanted row reads back as the head
            assert _ceiling_chain(connection, settings) == (digest, fields["ceilings"])
            return
        with pytest.raises(ClaudeLedgerError):
            _ceiling_chain(connection, settings)


def test_r10_r11_a_raise_needs_a_named_window_and_its_migration_source():
    _, target = window_profiles()
    profile = raised(target)
    ledger = profile["ledger"]
    without_source = copy.deepcopy(ledger)
    del without_source[SOURCE]
    without_window = copy.deepcopy(ledger)
    del without_window[SOURCE], without_window[ESCALATION_LIMITS], without_window["reader_window"]

    for value in (without_source, without_window):
        with pytest.raises(ValidationError, match="needs a named window"):
            ClaudeLedgerSettings.model_validate(value)


def test_dry_run_reads_only_and_refuses_a_stale_record(tmp_path):
    target, _, project = migrated(tmp_path)
    before = ledger_file(tmp_path).read_bytes()

    assert apply(project, raised(target), write=False) == "would_apply"
    assert ledger_file(tmp_path).read_bytes() == before
    assert chain(tmp_path) == []


# Concurrency (C1).


@pytest.mark.parametrize("same", (True, False))
def test_c1_two_concurrent_appliers(tmp_path, same):
    target, _, project = migrated(tmp_path)
    profiles = (raised(target, merged=24), raised(target, merged=24 if same else 30))
    barrier = Barrier(2)

    def run(profile: dict[str, Any]) -> str:
        config = settings_of(profile)
        barrier.wait()
        try:
            return raise_role_ceilings(project, config.ledger, apply=True).outcome
        except ClaudeCeilingRaiseStaleError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(run, profiles))

    assert outcomes == (["applied", "unchanged"] if same else ["applied", "stale"])
    assert len(chain(tmp_path)) == 1


# Property (H1).

ROLES = ("planner", "audit", "verification", "reader")
# Each of the six ceilings is drawn as an offset from its base, so below-base, unchanged, raised
# and above-total values all occur (total 13; bases 0, 0, 5, 3, 6, 4). The pointer names the
# previous record: -2 the current head, -1 none, otherwise any earlier declared record.
ATTEMPT = st.tuples(
    st.lists(st.integers(-1, 8), min_size=6, max_size=6),
    st.one_of(st.just(-2), st.integers(-2, 3)),  # extending the head is the common case
)
BASES = (0, 0, 5, 3, 6, 4)


def flat(ceilings: dict[str, dict[str, int]]) -> dict[tuple[str, str], int]:
    return {
        (group, role): value for group, roles in ceilings.items() for role, value in roles.items()
    }


# No max_examples here: the loaded profile (`ci` derandomized, `explore` wider) decides.
@hypothesis_settings(deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(attempts=st.lists(ATTEMPT, min_size=2, max_size=5), prior=st.integers(0, 7))
def test_h1_any_raise_sequence_keeps_the_window_invariants(tmp_path, attempts, prior):
    root = tmp_path / uuid4().hex
    total = 13
    target, base_config, project = migrated(root, total=total, reader=3)
    prior_spent = escalate(base_config, ClaudeCallLedger(project, base_config.ledger), prior, "p")
    assert prior_spent == min(prior, 6)  # the base merged-VLM ceiling still holds before a raise
    meta, reservations, limits = snapshot(root)
    known: list[str] = []
    profiles: dict[str, dict[str, Any]] = {}
    for offsets, pointer in attempts:
        heads = chain(root)[-1:]
        start = list(BASES)
        extend = pointer == -2 and bool(heads)
        if extend:  # offsets from the head's ceilings, in smaller steps (-1..2) to fit the total
            stored = json.loads(heads[0][2])
            start = [*(stored["role_limits"][role] for role in ROLES)]
            start += [stored[ESCALATION_LIMITS][role] for role in ("merged_vlm", "sam_concept")]
            offsets = [offset // 3 for offset in offsets]
        values = [value + offset for value, offset in zip(start, offsets, strict=True)]
        previous = heads[0][0] if pointer == -2 and heads else None
        if 0 <= pointer < len(known):
            previous = known[pointer]
        profile = raised(target, merged=values[4], sam=values[5], previous=previous)
        profile["ledger"]["role_limits"] = dict(zip(ROLES, values[:4], strict=True))
        try:
            config = settings_of(profile)
        except ValidationError:
            continue
        digest = claude_ceiling_raise_sha256(config.ledger)
        assert digest is not None
        known.append(digest)
        profiles[digest] = profile
        with suppress(ClaudeLedgerError):
            raise_role_ceilings(project, config.ledger, apply=True)
    rows = chain(root)
    event(f"chain rows: {len(rows)}")
    # The stored ceilings are the hashed form: decision 755's unused added fields are stripped.
    floor = flat(
        claude_ledger_ceilings(  # type: ignore[arg-type]
            ClaudeLedgerSettings.model_validate(target["ledger"]),
        )
    )
    assert len(floor) == 6
    with closing(sqlite3.connect(ledger_file(root))) as connection:
        stored_used = (
            [json.loads(u) for (u,) in connection.execute(f"SELECT used_json FROM {TABLE}")]
            if rows
            else []
        )
    for index, (_digest, previous, ceilings_json) in enumerate(rows):
        assert previous == (rows[index - 1][0] if index else None)  # linear
        current = flat(json.loads(ceilings_json))
        assert current.keys() == floor.keys()
        assert all(current[key] >= floor[key] for key in floor)  # never decreases, all six
        assert all(value <= total for value in current.values())  # each within the total
        used = stored_used[index]
        assert used["total"] == 1 + prior_spent  # the migrated reader call plus the prior spend
        assert all(
            value <= current[key]
            for key, value in flat(
                {group: used[group] for group in ("role_limits", ESCALATION_LIMITS)}
            ).items()
        )  # never below the spent calls
        assert current[(ESCALATION_LIMITS, "merged_vlm")] >= prior_spent
        floor = current
    assert snapshot(root) == (meta, reservations, limits)  # nothing else was written

    head = profiles[rows[-1][0]] if rows else target
    config = settings_of(head)
    ledger = ClaudeCallLedger(project, config.ledger)
    admitted = escalate(config, ledger, total + 1, "h")
    with closing(sqlite3.connect(ledger_file(root))) as connection:
        spent = connection.execute("SELECT COUNT(*) FROM claude_call_reservations").fetchone()[0]
    assert spent <= total
    limits = config.ledger.named_escalation_role_limits
    merged_ceiling = limits.merged_vlm  # type: ignore[union-attr]
    assert prior_spent + admitted <= merged_ceiling


# Operator script (dry run by default).


APPROVED = ("--apply", "--run", "raise-687")


def operator(root: Path, monkeypatch: Any, capsys: Any, profile: ClaudeSettings) -> Any:
    """The operator script and the real approval gate; a labelled double replaces the loader only.

    The double returns one resolved profile for every name; the script and the gate's ``check``
    both read it, so swapping ``tool.settings.claude`` changes what both see.
    """

    import importlib.util

    import scripts.raise_window_ceilings as script

    spec = importlib.util.spec_from_file_location("run_approval_gate", script.APPROVAL_GATE)
    assert spec is not None and spec.loader is not None
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    settings = SimpleNamespace(claude=profile)
    settings.model_dump = lambda mode="python": {"claude": settings.claude.model_dump(mode=mode)}
    resolved = SimpleNamespace(settings=settings, project_paths=paths(root))
    monkeypatch.setattr("image_correction.config.load_runtime_settings", lambda *_: resolved)
    common = ["--project-root", str(root), "--approvals-dir", str(root / "approvals")]

    def record() -> None:
        command = ["record", "--run", APPROVED[2], "--profile", "profile.yaml"]
        assert gate.main([*common, *command, "--approved-by", "test", "--replace"]) == 0
        capsys.readouterr()

    errors: list[str] = []

    def run(*extra: str) -> tuple[int, dict[str, Any]]:
        code = script.main(["--config", "profile.yaml", *common, *extra])
        captured = capsys.readouterr()
        errors.append(captured.err)  # the gate's own report
        return code, json.loads(captured.out)

    return SimpleNamespace(record=record, run=run, settings=settings, errors=errors)


def test_the_operator_script_applies_only_with_a_passing_approval_gate(
    tmp_path, monkeypatch, capsys
):
    target, _, _ = migrated(tmp_path)
    tool = operator(tmp_path, monkeypatch, capsys, settings_of(raised(target)))

    assert tool.run()[1]["outcome"] == "would_apply"  # the dry run needs no manifest
    tool.record()
    outcomes = [tool.run(*APPROVED)[1]["outcome"] for _ in range(2)]

    assert outcomes == ["applied", "unchanged"]
    tool.settings.claude = settings_of(raised(target, merged=30))
    tool.record()  # the new profile is approved; the ledger still refuses the stale record
    assert tool.run(*APPROVED) == (1, {"outcome": "refused", "reason": "stale"})


@pytest.mark.parametrize("case", ["no_run", "no_manifest", "changed_after_approval"])
def test_the_operator_script_refuses_an_apply_the_gate_does_not_pass(
    tmp_path, monkeypatch, capsys, case
):
    target, _, _ = migrated(tmp_path)
    tool = operator(tmp_path, monkeypatch, capsys, settings_of(raised(target)))
    if case == "changed_after_approval":
        tool.record()
        tool.settings.claude = settings_of(raised(target, merged=30))

    argv = ("--apply",) if case == "no_run" else APPROVED
    assert tool.run(*argv) == (1, {"outcome": "refused", "reason": "approval"})
    assert chain(tmp_path) == []
    assert ("REFUSED" in tool.errors[-1]) is (case != "no_run")  # no --run: the gate never ran
