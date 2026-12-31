"""Call limits are profile values and an explicit ``null`` is unlimited (decisions 315, 457, 461).

R3-CONFIG-CLEANUP A1. Fail-closed invariant: an absent or invalid limit is refused at the
settings layer; only an explicit ``null`` means no limit, and then the ledger still counts every
call and records the limit it was counted under. CPU only: the real settings models and the real
SQLite ledger under the test's project directory; no client, network or paid call.

Rows below cover every call limit the profile carries: ``ledger.max_successful_calls``,
``ledger.role_limits.*``, ``escalation.budget.max_calls_per_job`` / ``_per_key_per_day`` /
``_per_day`` and the USD month credit. The window limit rows are in ``test_claude_arm_config`` and
the count route's cap in ``test_count_routes``.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import itertools
import json
import shutil
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.call_limits import (
    CALL_LIMIT_KEYS,
    CALL_LIMIT_MAPPING_KEYS,
    CALL_LIMIT_STORAGE_BOUND,
    admits,
    fits_within,
    limit_label,
    remaining,
    valid_limit,
)
from image_correction.claude_call_ledger import (
    ArmWindowStatus,
    ClaudeArmWindowExhaustedError,
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeUsdBudgetExhaustedError,
)
from image_correction.claude_settings import (
    LEGACY_ARM_GRANTS,
    ClaudeSettings,
    normalized_ledger_path,
)
from image_correction.concept_cards import ConceptCardSettings
from image_correction.config import (
    GeminiEditorSettings,
    GenerationConceptSelectionSettings,
    LanguageFieldsSettings,
    RequirementPlannerSettings,
    RuntimeSettings,
    UniqueKeySafeLoader,
    VlmDiagnosticSettings,
)
from image_correction.evaluation_cases import load_evaluation_suite
from image_correction.generation_registry import GeminiGeneratorSettings
from tests.support.audit_a1_history import retired_a1_payload
from tests.support.cloud_verifier_stack import relative_unverified
from tests.support.generation_polarity import with_generation_admission
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.profile_identity_history import (
    assert_v1g8_profile_pin,
    pre_672_676_arm_overlay_bytes,
    pre_672_verifier_overlay_bytes,
    pre_1071_caller_limit_overlay_bytes,
    pre_3644d8c7_bundle_bound_overlay_bytes,
    pre_c13le_concept_repair_overlay_bytes,
    pre_coldstart_overlay_bytes,
    pre_poolfix_selection_bytes,
    pre_t22b_store_keys_profile_bytes,
    restore_pre_672_candidate_check,
    restore_pre_676_attesters,
    restore_pre_755,
    restore_pre_760,
    restore_pre_929_930_count_leaves,
    restore_pre_945_second_look,
    restore_pre_1007_declared_kind_keys,
    restore_pre_1071_caller_limit,
    restore_pre_3644d8c7_bundle_bound,
    restore_pre_aud009_mark_inventory,
    restore_pre_b1fix_capture_leaves,
    restore_pre_b1reader_role_formats,
    restore_pre_c13le_concept_repair,
    restore_pre_coldstart_deadlines,
    restore_pre_n7gen1_prompt_contract,
    restore_pre_poolfix_retry_leaves,
    restore_pre_v1g8_source_marks,
)
from tests.support.repin_638 import pre_638_stack, stack_row
from tests.support.tracked_configs import tracked_configs
from tests.support.vl_binding_history import revert_vl_binding_settings
from tests.support.vlm_backend_profiles import (
    bind_used_roles,
    move_reference_check_off_cloud_stage,
    restore_reference_check_stage,
)
from tests.unit.claude_fixtures import USD_CALL, escalation_budget, reserve_evaluation
from tests.unit.route_a_doubles import overlay_values
from tests.unit.test_claude_arm_config import arm_raw
from tests.unit.test_claude_arm_ledger import (
    admission,
    arm_rows,
    reservation_count,
    reserve,
    settle,
    window_used,
)
from tests.unit.test_claude_escalation import (
    Clock,
    escalation_raw,
    ledger_at,
    merged,
    read_leaf,
    set_leaf,
)
from tests.unit.test_claude_usd_budget import DOLLAR, at, budget_for, fixed_zone  # noqa: F401
from tests.unit.test_concept_cards import raw_settings as card_raw
from tests.unit.test_evaluation_cases import suite_payload, write_manifest
from tests.unit.test_gemini_generator import gemini_block
from tests.unit.test_gemini_generator import overlaid as gemini_overlaid

pytestmark = pytest.mark.usefixtures("no_network")

EXAMPLE = itertools.count()
BAD = (0, -1, True, 1.5, "3", [])
UNLIMITED_LEDGER: dict[str, Any] = {
    "max_successful_calls": None,
    "role_limits": {"planner": None, "audit": None, "verification": None, "reader": 0},
    # Unsettled reservations count toward the API-error stop; this test only reserves.
    "max_api_errors": 1000,
}

# key -> (override, the key's section in the raw profile). ``escalation`` keys live under
# ``budget``; ledger keys under ``ledger``.
LIMIT_ROWS: dict[str, int] = {
    "ledger.max_successful_calls": 1000,
    "ledger.role_limits.planner": 7,
    "ledger.role_limits.audit": 8,
    "ledger.role_limits.verification": 9,
    "ledger.role_limits.reader": 10,
    "escalation.budget.max_calls_per_job": 2,
    "escalation.budget.max_calls_per_key_per_day": 30,
    "escalation.budget.max_calls_per_day": 25,
}


def raw_profile() -> dict[str, Any]:
    return escalation_raw()


READER_ROW = "ledger.role_limits.reader"
ROLE_ROWS = {
    f"ledger.role_limits.{name}" for name in ("planner", "audit", "verification", "reader")
}


def with_limit(key: str, value: Any) -> dict[str, Any]:
    raw = raw_profile()
    set_leaf(raw, key, value)
    if key == READER_ROW:
        # Decision 589: ``0`` is the only value of a role that is off, so any other reader window
        # is a profile with the reader role on.
        raw["roles"]["reader"]["enabled"] = not (type(value) is int and value == 0)
    return raw


def test_the_rows_cover_every_call_limit_field_of_the_profile() -> None:
    raw = raw_profile()
    committed = {
        "ledger.max_successful_calls",
        *(f"ledger.role_limits.{name}" for name in raw["ledger"]["role_limits"]),
        "escalation.budget.max_calls_per_job",
        "escalation.budget.max_calls_per_key_per_day",
        "escalation.budget.max_calls_per_day",
    }
    assert committed == set(LIMIT_ROWS)


# --- settings: override, refusal, null


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
def test_a_call_limit_is_the_profiles_value(key: str) -> None:
    configured = ClaudeSettings.model_validate(with_limit(key, LIMIT_ROWS[key]))

    assert read_leaf(configured.model_dump(), key) == LIMIT_ROWS[key]


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_an_invalid_call_limit_is_refused(key: str, bad: Any) -> None:
    if key in ROLE_ROWS and type(bad) is int and bad == 0:
        # Decision 589 (reader) and 658 (the other roles): ``0`` is the value of a role that is
        # off, not an invalid limit; an enabled role with it is refused by the role gate.
        pytest.skip("0 is the documented value of a role that is off, not an invalid limit")
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(with_limit(key, bad))


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
def test_an_absent_call_limit_is_refused_not_read_as_unlimited(key: str) -> None:
    raw = raw_profile()
    *path, leaf = key.split(".")
    section: Any = raw
    for part in path:
        section = section[part]
    del section[leaf]

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def unlimited_profile() -> dict[str, Any]:
    raw = raw_profile()
    raw["ledger"]["max_successful_calls"] = None
    raw["ledger"]["role_limits"] = dict.fromkeys(raw["ledger"]["role_limits"])
    raw["roles"]["reader"]["enabled"] = True  # an unlimited reader window is a reader window
    raw["escalation"]["budget"].update(
        max_calls_per_job=None, max_calls_per_key_per_day=None, max_calls_per_day=None
    )
    return raw


@pytest.mark.parametrize("key", sorted(LIMIT_ROWS))
def test_an_explicit_null_call_limit_is_unlimited(key: str) -> None:
    raw = unlimited_profile()
    # Every other limit stays unlimited too: a finite global limit would refuse a null role.
    configured = ClaudeSettings.model_validate(raw)

    assert read_leaf(configured.model_dump(), key) is None


def test_a_null_limit_beside_a_finite_enclosing_limit_is_refused() -> None:
    raw = raw_profile()
    raw["ledger"]["role_limits"]["planner"] = None
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)

    raw = raw_profile()
    raw["escalation"]["budget"]["max_calls_per_job"] = None
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_an_unlimited_enclosing_limit_holds_a_finite_inner_one() -> None:
    raw = raw_profile()
    raw["ledger"]["max_successful_calls"] = None
    raw["escalation"]["budget"]["max_calls_per_day"] = None
    raw["escalation"]["budget"]["max_calls_per_key_per_day"] = None

    configured = ClaudeSettings.model_validate(raw)

    assert configured.ledger.max_successful_calls is None
    assert configured.ledger.role_limits.planner == 60


# --- the shared helpers


@given(st.one_of(st.none(), st.integers(min_value=-5, max_value=2**64)), st.integers(0, 2**40))
def test_admits_is_the_cap_comparison_and_none_admits_everything(
    limit: int | None, used_after: int
) -> None:
    assert admits(used_after, limit) is (limit is None or used_after <= limit)


@given(
    st.one_of(st.none(), st.integers(1, 100)),
    st.one_of(st.none(), st.integers(1, 100)),
)
def test_none_is_the_largest_limit(inner: int | None, outer: int | None) -> None:
    assert fits_within(inner, outer) is (outer is None or (inner is not None and inner <= outer))


def test_the_helpers_label_and_validate_limits() -> None:
    assert (limit_label(None), limit_label(60)) == ("unlimited", "60")
    assert remaining(5, None) is None and remaining(5, 7) == 2 and remaining(5, 3) == 0
    assert valid_limit(None) and valid_limit(1)
    assert not any(valid_limit(value) for value in (0, -1, True, False, 1.0, "1"))


# --- the ledger counts without a limit


def test_an_unlimited_window_counts_every_call_and_records_the_limit(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    arm = admission(ceiling=None)

    for index in range(70):
        reserve(store, index, arm)

    assert window_used(store) == 70 and reservation_count(store) == 70
    status = store.arm_window_status("412")
    assert status == ArmWindowStatus("412", "arm-one", None, 70)
    assert status is not None and status.remaining is None and status.limit_label == "unlimited"
    assert [row["limit"] for row in store.arm_limit_history("412")] == ["unlimited"]
    record = store.call_limits("claude-primary-merged:69")
    assert record is not None and record["window"] == "unlimited"


def test_a_finite_window_records_its_number_on_every_call(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    reserve(store, 0, admission(ceiling=60))

    record = store.call_limits("claude-primary-merged:0")

    assert record is not None
    assert (record["window"], record["limits_sha256"]) == ("60", admission().limits_sha256)
    assert record["manifest_sha256"] == admission().manifest_sha256
    assert store.call_limits("claude-primary-merged:unknown") is None
    with pytest.raises(ClaudeLedgerError):
        store.call_limits("not a call id")


def test_moving_a_window_between_a_number_and_unlimited_keeps_its_count(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp)
    for index in range(3):
        reserve(store, index, admission(ceiling=3))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 3, admission(ceiling=3))

    reserve(store, 3, admission(ceiling=None))
    reserve(store, 4, admission(ceiling=None))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 5, admission(ceiling=5))

    assert window_used(store) == 5 and arm_rows(store) == 5
    assert [
        (row["event"], row["limit"], row["previous"], row["used_calls"])
        for row in store.arm_limit_history("412")
    ] == [
        ("opened", "3", None, 0),
        ("changed", "unlimited", "3", 3),
    ]


def test_decision_478_the_439_window_moves_to_500_in_total_and_refuses_the_501st(
    project_tmp: Path,
) -> None:
    # User decision 478 ("Tui cho tong han muc la 500 cho task hien tai"): the run-439 generation
    # rerun may spend 500 calls in total, the 24 already booked included. The limit is the
    # profile's `max_window_calls`, not a source value (decision 315): a window opened at 104
    # keeps its id and its 24 calls when the profile says 500, and the 501st call is refused.
    wide = escalation_budget(
        max_calls_per_job=1000,
        max_calls_per_day=1000,
        max_calls_per_key_per_day=1000,
        max_api_errors=1000,
    )
    store = ledger_at(project_tmp)
    opened = admission(ceiling=104, decision="439", arm_id="haiku-verify-8gb-20261021")
    moved = admission(ceiling=500, decision="439", arm_id="haiku-verify-8gb-20261021")
    for index in range(24):
        reserve(store, index, opened, budget=wide)

    for index in range(24, 500):
        reserve(store, index, moved, budget=wide)
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 500, moved, budget=wide)

    status = store.arm_window_status("439")
    assert status == ArmWindowStatus("439", "haiku-verify-8gb-20261021", 500, 500)
    assert arm_rows(store) == 500
    assert [
        (row["event"], row["limit"], row["previous"], row["used_calls"])
        for row in store.arm_limit_history("439")
    ] == [("opened", "104", None, 0), ("changed", "500", "104", 24)]


def test_decision_478_changes_no_committed_window_and_no_other_decision() -> None:
    # The 500 is a run profile value for window 439: every committed overlay keeps its number,
    # and no other decision's grant moved with it (edit rerun: asked separately).
    assert {name: limit for name, (_, limit) in TODAYS_WINDOWS.items()} == {
        "configs/overlays/claude-haiku-primary-arm.example.yaml": 60,
        "configs/overlays/claude-haiku-primary-verifier.example.yaml": 300,
        "configs/overlays/route-a-measurement.example.yaml": 1000,
    }
    assert sorted(LEGACY_ARM_GRANTS) == ["412", "429", "439", "451"]


@hypothesis_settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    plan=st.lists(
        st.tuples(st.one_of(st.none(), st.integers(1, 6)), st.booleans()), min_size=1, max_size=16
    )
)
def test_the_window_count_is_monotone_and_never_skipped_whatever_the_limit(
    project_tmp: Path, plan: list[tuple[int | None, bool]]
) -> None:
    # Invariant (decision 457): the count is the number of admitted, non-cancelled calls; it only
    # grows, advances by exactly one per admission, and a limit decides admission, never counting.
    store = ledger_at(project_tmp / f"count-{next(EXAMPLE)}")
    expected = 0
    for index, (limit, cancel) in enumerate(plan):
        before = window_used(store) if expected else 0
        try:
            slot = reserve(store, index, admission(ceiling=limit))
        except ClaudeArmWindowExhaustedError:
            assert limit is not None and expected + 1 > limit
            assert (window_used(store) if expected else 0) == before == expected
            continue
        assert limit is None or expected + 1 <= limit
        expected += 1
        if cancel:
            settle(store, slot, "cancelled")
            expected -= 1
        assert expected >= before - 1
        assert (window_used(store) if expected else 0) == expected


def test_a_null_window_race_counts_every_admission_exactly_once(project_tmp: Path) -> None:
    arm = admission(ceiling=None)
    ledger_at(project_tmp)
    ledgers = [ledger_at(project_tmp) for _ in range(8)]

    def attempt(index: int) -> bool:
        reserve(ledgers[index], index, arm)
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        admitted = sum(pool.map(attempt, range(8)))

    assert admitted == 8 and window_used(ledgers[0]) == 8
    assert reservation_count(ledgers[0]) == 8 and arm_rows(ledgers[0]) == 8


def test_two_reservations_race_for_the_last_job_call_and_one_wins(project_tmp: Path) -> None:
    budget = escalation_budget(
        max_calls_per_job=3, max_calls_per_day=100, max_calls_per_key_per_day=100
    )
    seed = ledger_at(project_tmp)
    for index in range(2):
        seed.reserve_escalation(
            f"claude-race:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            "job-1", budget, USD_CALL,
        )  # fmt: skip
    ledgers = [ledger_at(project_tmp) for _ in range(2)]

    def attempt(index: int) -> str:
        try:
            ledgers[index].reserve_escalation(
                f"claude-race:last-{index}", hashlib.sha256(b"last%d" % index).hexdigest(),
                "planner", "job-1", budget, USD_CALL,
            )  # fmt: skip
        except ClaudeBudgetExhaustedError:
            return "refused"
        return "admitted"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, range(2)))

    assert results == ["admitted", "refused"]
    assert reservation_count(seed) == 3


def test_unlimited_job_day_and_key_caps_admit_and_record_every_call(project_tmp: Path) -> None:
    budget = escalation_budget(
        max_calls_per_job=None, max_calls_per_day=None, max_calls_per_key_per_day=None
    )
    store = ledger_at(project_tmp)

    for index in range(15):
        store.reserve_escalation(
            f"claude-open:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            "job-1", budget, USD_CALL,
        )  # fmt: skip

    assert reservation_count(store) == 15
    record = store.call_limits("claude-open:14")
    assert record is not None
    assert (record["job"], record["day"]) == ("unlimited", "unlimited")


def test_finite_caps_refuse_past_the_number_and_record_it(project_tmp: Path) -> None:
    budget = escalation_budget(
        max_calls_per_job=2, max_calls_per_day=30, max_calls_per_key_per_day=30
    )
    store = ledger_at(project_tmp)
    for index in range(2):
        store.reserve_escalation(
            f"claude-cap:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            "job-1", budget, USD_CALL,
        )  # fmt: skip

    with pytest.raises(ClaudeBudgetExhaustedError):
        store.reserve_escalation(
            "claude-cap:2", hashlib.sha256(b"2").hexdigest(), "planner", "job-1", budget, USD_CALL
        )

    record = store.call_limits("claude-cap:1")
    assert record is not None and (record["job"], record["day"]) == ("2", "30")
    assert reservation_count(store) == 2


def test_an_unlimited_lifetime_ledger_counts_and_records_the_limits(project_tmp: Path) -> None:
    store = ledger_at(project_tmp, **UNLIMITED_LEDGER)

    for index in range(25):
        reserve_evaluation(store, f"eval-{index}")

    assert reservation_count(store) == 25
    record = store.call_limits("eval-24")
    assert record is not None and (record["total"], record["role"]) == ("unlimited", "unlimited")


def test_a_finite_lifetime_ledger_refuses_past_its_number_and_records_it(
    project_tmp: Path,
) -> None:
    store = ledger_at(
        project_tmp,
        max_successful_calls=2,
        role_limits={"planner": 2, "audit": 1, "verification": 1, "reader": 0},
    )
    reserve_evaluation(store, "eval-0")
    reserve_evaluation(store, "eval-1")

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve_evaluation(store, "eval-2")

    record = store.call_limits("eval-1")
    assert record is not None and (record["total"], record["role"]) == ("2", "2")


def test_a_role_limit_refuses_its_own_role_only_while_the_total_has_room(
    project_tmp: Path,
) -> None:
    store = ledger_at(
        project_tmp,
        max_successful_calls=5,
        role_limits={"planner": 1, "audit": 2, "verification": 2, "reader": 0},
    )
    reserve_evaluation(store, "eval-0", "planner")

    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve_evaluation(store, "eval-1", "planner")
    reserve_evaluation(store, "eval-2", "audit")

    assert reservation_count(store) == 2


def test_the_lifetime_limits_are_bound_to_the_ledger_file(project_tmp: Path) -> None:
    unlimited = UNLIMITED_LEDGER
    first = ledger_at(project_tmp, **unlimited)
    reserve_evaluation(first, "eval-0")

    again = ledger_at(project_tmp, **unlimited)
    reserve_evaluation(again, "eval-1")
    assert reservation_count(again) == 2
    with pytest.raises(ClaudeLedgerError):
        ledger_at(project_tmp, max_successful_calls=1000)


# --- USD credit


def test_an_explicit_null_month_is_unlimited_and_an_absent_month_is_refused(
    project_tmp: Path,
    fixed_zone: None,  # noqa: F811
) -> None:
    unlimited = budget_for({"2026-10": None})  # type: ignore[dict-item]
    store = ledger_at(project_tmp, Clock(at(10)))

    for index in range(5):
        store.reserve_escalation(
            f"claude-usd:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            f"job-{index}", unlimited, DOLLAR,
        )  # fmt: skip

    status = store.usd_status(unlimited)
    assert status.unlimited and status.refusal is None and status.credit is None
    assert status.credit_label == "unlimited" and status.as_record()["credit_limit"] == "unlimited"
    record = store.call_limits("claude-usd:4")
    assert record is not None and record["usd_credit"] == "unlimited"
    # Another month is not named by the profile: refused, never read as unlimited.
    other = budget_for({"2026-11": None})  # type: ignore[dict-item]
    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        store.reserve_escalation(
            "claude-usd:other", hashlib.sha256(b"other").hexdigest(), "planner", "job-x",
            other, DOLLAR,
        )  # fmt: skip
    assert store.usd_status(other).refusal == "usd_no_credit_for_month"
    assert reservation_count(store) == 5


def test_a_null_month_beside_a_finite_one_leaves_the_finite_cap_in_force(
    project_tmp: Path,
    fixed_zone: None,  # noqa: F811
) -> None:
    budget = budget_for({"2026-10": 2.0, "2026-11": None})  # type: ignore[dict-item]
    store = ledger_at(project_tmp, Clock(at(10)))
    for index in range(2):
        store.reserve_escalation(
            f"claude-usd:{index}", hashlib.sha256(b"%d" % index).hexdigest(), "planner",
            f"job-{index}", budget, DOLLAR,
        )  # fmt: skip

    with pytest.raises(ClaudeUsdBudgetExhaustedError):
        store.reserve_escalation(
            "claude-usd:2", hashlib.sha256(b"2").hexdigest(), "planner", "job-2", budget, DOLLAR
        )

    record = store.call_limits("claude-usd:1")
    assert record is not None and record["usd_credit"] == "2.000000"


# --- additive migration

NEW_TABLES = ("claude_arm_window_limits", "claude_call_limits")


# The ledger schema as the code before decisions 315/457 created it, written out as literal text
# (the DDL of that release, schema version 2), not derived from the current code. An old ledger
# also has no ``ledger_path`` meta row and none of the two additive tables.
OLD_SCHEMA_DDL = """
CREATE TABLE claude_ledger_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE claude_call_reservations (
    call_id TEXT PRIMARY KEY, request_sha256 TEXT NOT NULL, role TEXT NOT NULL,
    commit_token TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
    receipt_json TEXT NOT NULL DEFAULT '{}',
    purpose TEXT NOT NULL DEFAULT 'evaluation', job_id TEXT, reserved_at REAL, settled_at REAL);
CREATE TABLE claude_escalation_outcomes (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, role TEXT NOT NULL,
    failed INTEGER NOT NULL, recorded_at REAL NOT NULL);
CREATE TABLE claude_escalation_cooldowns (
    cooldown_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL NOT NULL,
    outcome_floor_seq INTEGER NOT NULL, window_jobs INTEGER NOT NULL,
    failed_jobs INTEGER NOT NULL, cooldown_jobs INTEGER NOT NULL);
CREATE TABLE claude_escalation_routes (
    job_id TEXT PRIMARY KEY, cooldown_id INTEGER NOT NULL, routed_at REAL NOT NULL);
CREATE TABLE claude_escalation_resumed (
    call_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, exempted_at REAL NOT NULL);
CREATE TABLE claude_arm_windows (
    authorizing_decision TEXT PRIMARY KEY, arm_id TEXT NOT NULL UNIQUE,
    ceiling INTEGER NOT NULL, opened_at REAL NOT NULL);
CREATE TABLE claude_arm_calls (
    call_id TEXT PRIMARY KEY, authorizing_decision TEXT NOT NULL);
CREATE TABLE claude_escalation_spend (
    call_id TEXT PRIMARY KEY, model_id TEXT NOT NULL, input_tokens_upper INTEGER NOT NULL,
    max_output_tokens INTEGER NOT NULL, us_inference INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1);
"""
OLD_TABLES = {
    "claude_ledger_meta",
    "claude_call_reservations",
    "claude_escalation_outcomes",
    "claude_escalation_cooldowns",
    "claude_escalation_routes",
    "claude_escalation_resumed",
    "claude_arm_windows",
    "claude_arm_calls",
    "claude_escalation_spend",
}


def downgrade_to_the_old_schema(store: ClaudeCallLedger) -> None:
    """Replace the ledger file by one created from the literal old DDL, with the same rows.

    Every row the old code could have written is copied across; the ``ledger_path`` meta row and
    the two additive tables are what the old code did not know.
    """

    path = store._path
    rebuilt = path.with_name("old-schema-rebuild.sqlite3")
    rebuilt.unlink(missing_ok=True)
    with closing(sqlite3.connect(rebuilt)) as connection:
        connection.executescript(OLD_SCHEMA_DDL)
        connection.execute("ATTACH DATABASE ? AS current", (str(path),))
        for table in sorted(OLD_TABLES):
            columns = ", ".join(
                str(item[1]) for item in connection.execute(f"PRAGMA main.table_info({table})")
            )
            where = " WHERE key != 'ledger_path'" if table == "claude_ledger_meta" else ""
            connection.execute(
                f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM current.{table}{where}"
            )
        connection.commit()
        connection.execute("DETACH DATABASE current")
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    rebuilt.replace(path)


def table_names(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        return {
            str(name)
            for (name,) in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }


def old_ledger(root: Path, calls: int = 4, ceiling: int = 6) -> ClaudeCallLedger:
    store = ledger_at(root)
    for index in range(calls):
        reserve(store, index, admission(ceiling=ceiling))
    downgrade_to_the_old_schema(store)
    return store


def test_an_old_ledger_opens_additively_and_keeps_its_rows(project_tmp: Path) -> None:
    old = old_ledger(project_tmp)
    assert table_names(old._path) == OLD_TABLES
    with closing(sqlite3.connect(old._path)) as connection:
        assert (
            connection.execute(
                "SELECT 1 FROM claude_ledger_meta WHERE key='ledger_path'"
            ).fetchall()
            == []
        )
        before = connection.execute(
            "SELECT call_id, state FROM claude_call_reservations ORDER BY call_id"
        ).fetchall()
        window = connection.execute("SELECT * FROM claude_arm_windows").fetchall()

    migrated = ledger_at(project_tmp)

    assert table_names(migrated._path) == OLD_TABLES | set(NEW_TABLES)
    with closing(sqlite3.connect(migrated._path)) as connection:
        # The ledger adopts the profile path it is first opened with.
        assert connection.execute(
            "SELECT value FROM claude_ledger_meta WHERE key='ledger_path'"
        ).fetchall() == [(normalized_ledger_path(migrated._settings.path),)]
        assert (
            connection.execute(
                "SELECT call_id, state FROM claude_call_reservations ORDER BY call_id"
            ).fetchall()
            == before
        )
        assert connection.execute("SELECT * FROM claude_arm_windows").fetchall() == window
    # The old window reads with its opening ceiling and its count; no history yet, no limit
    # record for calls booked before the migration.
    assert migrated.arm_window_status("412") == ArmWindowStatus("412", "arm-one", 6, 4)
    assert migrated.arm_limit_history("412") == []
    assert migrated.call_limits("claude-primary-merged:0") is None


def test_an_old_window_continues_its_count_under_the_same_limit_without_a_history_row(
    project_tmp: Path,
) -> None:
    old_ledger(project_tmp)
    migrated = ledger_at(project_tmp)

    reserve(migrated, 4, admission(ceiling=6))
    reserve(migrated, 5, admission(ceiling=6))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(migrated, 6, admission(ceiling=6))

    assert window_used(migrated) == 6 and arm_rows(migrated) == 6
    assert migrated.arm_limit_history("412") == []
    record = migrated.call_limits("claude-primary-merged:5")
    assert record is not None and record["window"] == "6"


@pytest.mark.parametrize("new_limit", [9, None, 5])
def test_an_old_window_changed_by_the_profile_is_appended_to_the_history(
    project_tmp: Path, new_limit: int | None
) -> None:
    old_ledger(project_tmp)
    migrated = ledger_at(project_tmp)

    reserve(migrated, 4, admission(ceiling=new_limit))

    assert window_used(migrated) == 5
    history = migrated.arm_limit_history("412")
    assert [
        (row["event"], row["limit"], row["previous"], row["used_calls"]) for row in history
    ] == [("changed", limit_label(new_limit), "6", 4)]
    status = migrated.arm_window_status("412")
    assert status is not None and status.ceiling == new_limit


def test_an_old_reservation_settles_after_the_migration(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    slot = reserve(store, 0, admission(ceiling=6))
    downgrade_to_the_old_schema(store)

    migrated = ledger_at(project_tmp)
    settle(migrated, slot, "succeeded")

    assert window_used(migrated) == 1
    with closing(sqlite3.connect(migrated._path)) as connection:
        assert connection.execute("SELECT state FROM claude_call_reservations").fetchall() == [
            ("succeeded",)
        ]


def test_the_witness_check_is_unchanged_by_the_migration(project_tmp: Path) -> None:
    old = old_ledger(project_tmp)
    backup = project_tmp / "old-ledger-backup.sqlite3"
    shutil.copyfile(old._path, backup)
    migrated = ledger_at(project_tmp)
    reserve(migrated, 4, admission(ceiling=6))
    reserve(migrated, 5, admission(ceiling=6))
    for suffix in ("", "-wal", "-shm"):
        Path(f"{migrated._path}{suffix}").unlink(missing_ok=True)
    shutil.copyfile(backup, migrated._path)

    restored = ledger_at(project_tmp)

    # An older, pre-migration copy is consistent but behind the witness: no call is admitted.
    assert window_used(restored) == 4
    with pytest.raises(ClaudeLedgerError):
        reserve(restored, 6, admission(ceiling=6))
    assert reservation_count(restored) == 4


def test_the_migration_is_idempotent(project_tmp: Path) -> None:
    old_ledger(project_tmp)
    for _ in range(3):
        ledger_at(project_tmp)

    assert window_used(ledger_at(project_tmp)) == 4


# --- profiles keep today's numbers


def test_the_committed_profile_keeps_finite_numbers_and_no_shared_profile_is_unlimited() -> None:
    root = Path(__file__).resolve().parents[2]
    for name in sorted(tracked_configs(root, "*.y*ml")):
        text = name.read_text(encoding="utf-8")
        # ``max_window_calls: null`` is the undeclared arm (every arm field null), not a limit.
        # The two gemini stage limits (decision 457, T-VLM-GAPS-1A) are explicit ``null`` in every
        # committed profile: the window ledger already caps the calls, so the per-job leaf is
        # declared unlimited rather than invented.
        # T-VLM-GAPS-1B (decision 555): ``concept_max_calls_per_job`` and the reference verifier's
        # ``max_calls_per_job`` are explicit ``null`` in every committed profile that declares
        # them (the line says "decision 555; null = unlimited"), for the same reason.
        unlimited = {
            "max_window_calls",
            "gemini_max_calls_per_job",
            "judge_max_calls_per_job",
            "concept_max_calls_per_job",
        }
        for key in sorted(set(CALL_LIMIT_KEYS) - unlimited):
            for line in text.splitlines():
                stripped = line.strip()
                if "(decision 555); null = unlimited" in stripped:
                    continue
                # Decision 950: the committed identity judge is the free local one, declared
                # unlimited (a cloud route in a local profile carries a finite cap).
                if "(decision 950); null = unlimited" in stripped:
                    continue
                if stripped.startswith(f"{key}:"):
                    value = stripped.split(":", 1)[1].split("#")[0].strip()
                    assert value.casefold() not in {"null", "none", "~", ""}, (name.name, stripped)


# --- byte-identity of today's arm overlays and manifests (decisions 412, 429, 439, 451)

ROOT = Path(__file__).resolve().parents[2]
PINNED_FILES: dict[str, str] = {
    # Decision 465 (root 56b41863) added the single line ``'2026-11': 100.0``; 621d8b14... is the
    # sha before it (the merge of 56b41863 re-pins; the line is the only difference).
    "configs/overlays/claude-haiku-primary-arm.example.yaml": (
        "0bcd0d375798a5130cc4b720d217a653d13fc83aee5536cf52bd0bc617d22bb7"
    ),
    "configs/overlays/claude-haiku-primary-verifier.example.yaml": (
        "efede90f1040ff0c14d453b2b38bf45406dc2d115253ed764d994bc87a9e3319"
    ),
    # Route-A tip f0deb25f: comment-only change on the day-cap paragraph (no value moved).
    "configs/overlays/route-a-measurement.example.yaml": (
        "55469a19cf8107695f111b05ed10cb90d7c9df8b8f0bb9fe563332c92987b432"
    ),
    "configs/overlays/route-a-generation.example.yaml": (
        "7faebaf0e777ba12e7d7e1667248436a04e046fd89b1476bde9d7d4720fa00ae"
    ),
    "configs/overlays/merged-concepts.example.yaml": (
        "92ad65f512d69f3b7d7e57864558356714cb5614774966ef9df691d4b88d213a"
    ),
    "configs/evaluation/haiku-arm-jobs.example.json": (
        "ac87de1234710ddf20d520313756ce7d4159ff59d6b23b275192b409e4611158"
    ),
    "configs/evaluation/haiku-arm-jobs-20261017.json": (
        "b3c229f02c69db965844ed1227cbd5e191cba76851c6c1d80f7ab36aa05685c8"
    ),
    "configs/evaluation/haiku-arm-jobs-439-20261021.json": (
        "10f1d5c1d443450541aa7bdb3ebb217abd41823102a1c9e5bf92bb3e1e312981"
    ),
    "configs/evaluation/pcr2-measure-jobs-451.json": (
        "4ece2bf98cbc10acf88b89120e10f531510516f8e95a14ccccf4e0599f2318ae"
    ),
}


@pytest.mark.parametrize("name", sorted(PINNED_FILES))
def test_the_committed_arm_overlays_and_manifests_are_byte_identical(name: str) -> None:
    # Keep historical file pins. The active examples below have their own current pins.
    data = (ROOT / name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if name == "configs/overlays/merged-concepts.example.yaml":
        # Decision 1011 (T3): the overlay now also binds the merged_vlm role to the local backend;
        # 17e3e719... was the sha before that binding block (the only change).
        assert actual == "4e8c68acd449f713b7c5962ee6ab4971f034018bb730a5991108e45e86125066"
        assert actual != PINNED_FILES[name]
        assert yaml.safe_load(data) == {
            "merged_vlm": {"mode": "on"},
            "vlm_role_backends": {"merged_vlm": "local_vlm"},
        }
    elif name == "configs/overlays/claude-haiku-primary-arm.example.yaml":
        # 5365e754 added one comment line (decision 452 measurement note, required by
        # test_reply_excerpt_profiles); without that line the sha is bb906421... (CI 1125 probe).
        # Decision 1011 (T3) added the merged_vlm role binding and dropped the retired
        # escalation.roles.planner key; 907bf7f8... was the sha before (pre_1011 reverses both).
        # Decision 1011 (T4) then dropped the retired escalation roles and triggers: d3f14458...
        # was the sha before that (pre_1011_t4 reverses it).
        assert actual == "cedf81a5a6b037c7f74a48c191d99ad3bf254afb67137acba0a9284fe9cf996e"
        assert yaml.safe_load(data)["verification"] == {"attesting_providers": ["local", "claude"]}
        assert hashlib.sha256(pre_672_676_arm_overlay_bytes(data)).hexdigest() == PINNED_FILES[name]
    elif name == "configs/overlays/claude-haiku-primary-verifier.example.yaml":
        assert (
            hashlib.sha256(pre_672_verifier_overlay_bytes(data)).hexdigest() == PINNED_FILES[name]
        )
    elif name == "configs/overlays/route-a-generation.example.yaml":
        # 3644d8c7 (STATUS.md 2026-12-08, PM decision pending user review) raised the auto-bundle
        # client bound 1 MiB -> 8 MiB, the one changed line; reversing it gives the pinned bytes.
        # c13le fix 1 (ruling S9, PM decision pending user review) then deleted the two
        # concept-selection repair-pin lines; both reversals are exact. Decision 1071 then raised
        # the caller limit 90.0 -> 105.0; poolfix then added the caller's retry interval line;
        # coldstart (decision 1075) then added the catalogue wait and the deadlines that hold it.
        assert actual != PINNED_FILES[name]
        data = pre_t22b_store_keys_profile_bytes(data, batch=True)
        historical = pre_3644d8c7_bundle_bound_overlay_bytes(
            pre_c13le_concept_repair_overlay_bytes(
                pre_1071_caller_limit_overlay_bytes(
                    pre_poolfix_selection_bytes(pre_coldstart_overlay_bytes(data))
                )
            )
        )
        assert hashlib.sha256(historical).hexdigest() == PINNED_FILES[name]
    elif name in {
        "configs/overlays/route-a-generation-context.example.yaml",
        "configs/overlays/route-a-measurement.example.yaml",
    }:
        historical = pre_t22b_store_keys_profile_bytes(data, batch=True)
        assert hashlib.sha256(historical).hexdigest() == PINNED_FILES[name]
    else:
        assert actual == PINNED_FILES[name]


# overlay -> (decision, window limit) as the committed overlay resolves today.
TODAYS_WINDOWS: dict[str, tuple[str, int]] = {
    "configs/overlays/claude-haiku-primary-arm.example.yaml": ("412", 60),
    "configs/overlays/claude-haiku-primary-verifier.example.yaml": ("439", 300),
    "configs/overlays/route-a-measurement.example.yaml": ("451", 1000),
}


@pytest.mark.parametrize("name", sorted(TODAYS_WINDOWS))
def test_each_committed_overlay_declares_todays_window_in_the_profile(name: str) -> None:
    overlay = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    arm = overlay["claude"]["escalation"]["primary_vlm_arm"]

    assert (arm["authorizing_decision"], arm["max_window_calls"]) == TODAYS_WINDOWS[name]


# --- fix round 1, item 2: the YAML spelling rule (decisions 457, 461)

UNLIMITED_SPELLINGS = ("null", "Null", "NULL", "None", "none", "NONE")


def load_text(text: str) -> Any:
    return yaml.load(text, Loader=UniqueKeySafeLoader)


@pytest.mark.parametrize("key", sorted(CALL_LIMIT_KEYS))
@pytest.mark.parametrize("spelling", UNLIMITED_SPELLINGS)
def test_every_unlimited_spelling_loads_as_no_limit_for_every_call_limit_key(
    key: str, spelling: str
) -> None:
    assert load_text(f"section:\n  {key}: {spelling}\n") == {"section": {key: None}}
    assert load_text(f"section: {{{key}: {spelling}}}\n") == {"section": {key: None}}


@pytest.mark.parametrize("key", sorted(CALL_LIMIT_KEYS))
@pytest.mark.parametrize("empty", ["", "~", " ", "# nothing here"], ids=repr)
def test_an_empty_or_tilde_call_limit_is_refused_for_every_call_limit_key(
    key: str, empty: str
) -> None:
    with pytest.raises(yaml.YAMLError, match="empty or ~"):
        load_text(f"section:\n  {key}: {empty}\n")


@pytest.mark.parametrize("key", sorted(CALL_LIMIT_KEYS))
def test_an_empty_call_limit_in_flow_style_is_refused_too(key: str) -> None:
    with pytest.raises(yaml.YAMLError, match="empty or ~"):
        load_text(f"section: {{{key}: ~}}\n")
    with pytest.raises(yaml.YAMLError, match="empty or ~"):
        load_text(f"section: {{{key}: , other: 1}}\n")


@pytest.mark.parametrize("quoted", ['"None"', "'None'", '"null"', "'none'"])
def test_a_quoted_none_stays_text_and_the_profile_refuses_it(quoted: str) -> None:
    loaded = load_text(f"section:\n  max_calls_per_job: {quoted}\n")
    assert isinstance(loaded["section"]["max_calls_per_job"], str)

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(
            with_limit(
                "escalation.budget.max_calls_per_job", loaded["section"]["max_calls_per_job"]
            )
        )


def test_the_children_of_a_limit_mapping_follow_the_same_rule() -> None:
    for mapping in sorted(CALL_LIMIT_MAPPING_KEYS):
        assert load_text(f"{mapping}:\n  planner: None\n  audit: null\n  '2026-10': none\n") == {
            mapping: {"planner": None, "audit": None, "2026-10": None}
        }
        for empty in ("", "~"):
            with pytest.raises(yaml.YAMLError, match="empty or ~"):
                load_text(f"{mapping}:\n  planner: {empty}\n")


def test_other_keys_keep_their_plain_yaml_reading() -> None:
    # The rule is scoped to the call-limit keys: a note, a path or a model name is not a limit.
    assert load_text("note: None\nother:\ntilde: ~\nword: none\n") == {
        "note": "None",
        "other": None,
        "tilde": None,
        "word": "none",
    }


def test_the_key_tables_name_every_call_limit_field_of_the_source() -> None:
    # An AST scan of every ``CallLimit`` / ``CallLimitOrZero`` annotation: a new cap field that is
    # missing from CALL_LIMIT_KEYS would let an empty YAML value pass as "no limit".
    annotated: set[str] = set()
    for folder in ("src", "scripts"):
        for source in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.AnnAssign)
                    and isinstance(node.target, ast.Name)
                    and isinstance(node.annotation, ast.Name)
                    and node.annotation.id in {"CallLimit", "CallLimitOrZero"}
                ):
                    annotated.add(node.target.id)
    role_fields = {"planner", "audit", "verification", "reader"}  # children of role_limits

    assert role_fields <= annotated
    assert annotated - role_fields == set(CALL_LIMIT_KEYS)


# --- fix round 1, item 3: every paid or cloud cap is a CallLimit (override, refusal, null)


def dev_raw() -> dict[str, Any]:
    text = (ROOT / "configs/dev.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)  # type: ignore[no-any-return]


class CapRow:
    def __init__(
        self,
        base: Callable[[], dict[str, Any]],
        model: Any,
        key: str,
        override: int,
        *,
        zero: dict[str, Any] | None = None,
        lift: dict[str, Any] | None = None,
    ) -> None:
        # ``zero``: the changes beside the key under which 0 is valid (None: 0 is refused);
        # ``lift``: the enclosing cap set to unlimited so the key itself can be anything.
        self.base, self.model, self.key, self.override = base, model, key, override
        self.zero, self.lift = zero, lift or {}

    def build(self, **changes: Any) -> Any:
        return self.model.model_validate({**self.base(), **changes})


CAP_ROWS: dict[str, CapRow] = {
    "concept_selection.max_calls_per_job": CapRow(
        overlay_values, GenerationConceptSelectionSettings, "max_calls_per_job", 2
    ),
    "editor.gemini.max_calls_per_run": CapRow(
        lambda: dev_raw()["editor"]["gemini"], GeminiEditorSettings, "max_calls_per_run", 7
    ),
    "requirement_planner.gemini_planner_logical_call_limit": CapRow(
        lambda: {**dev_raw()["requirement_planner"], "planner_provider_id": "local"},
        RequirementPlannerSettings,
        "gemini_planner_logical_call_limit",
        7,
    ),
    "requirement_planner.gemini_reference_evidence_logical_call_limit": CapRow(
        lambda: {**dev_raw()["requirement_planner"], "planner_provider_id": "local"},
        RequirementPlannerSettings,
        "gemini_reference_evidence_logical_call_limit",
        7,
    ),
    "vlm_diagnostic.max_paid_calls": CapRow(
        lambda: dev_raw()["vlm_diagnostic"], VlmDiagnosticSettings, "max_paid_calls", 30
    ),
    "gemini_generator.max_calls_per_job": CapRow(
        lambda: gemini_block(gemini_overlaid()),
        GeminiGeneratorSettings,
        "max_calls_per_job",
        3,
        lift={"max_calls_total": None},
    ),
    "gemini_generator.max_calls_total": CapRow(
        lambda: gemini_block(gemini_overlaid()), GeminiGeneratorSettings, "max_calls_total", 30
    ),
    "concept_cards.max_cloud_calls_per_run": CapRow(
        lambda: card_raw(),
        ConceptCardSettings,
        "max_cloud_calls_per_run",
        10,
        zero={"max_cloud_calls_per_calendar_day": None},
        lift={"max_cloud_calls_per_calendar_day": None},
    ),
    "concept_cards.max_cloud_calls_per_calendar_day": CapRow(
        lambda: card_raw(),
        ConceptCardSettings,
        "max_cloud_calls_per_calendar_day",
        50,
        zero={"max_cloud_calls_per_run": 0},
    ),
}


@pytest.mark.parametrize("row", sorted(CAP_ROWS))
def test_a_converted_cap_is_a_call_limit_key_with_todays_number_in_the_profile(row: str) -> None:
    cap = CAP_ROWS[row]

    assert cap.key in CALL_LIMIT_KEYS
    assert isinstance(cap.base()[cap.key], int)
    assert cap.build().__getattribute__(cap.key) == cap.base()[cap.key]


@pytest.mark.parametrize("row", sorted(CAP_ROWS))
def test_a_converted_cap_takes_the_profiles_number(row: str) -> None:
    cap = CAP_ROWS[row]

    assert getattr(cap.build(**{cap.key: cap.override, **cap.lift}), cap.key) == cap.override
    assert getattr(cap.build(**{cap.key: CALL_LIMIT_STORAGE_BOUND, **cap.lift}), cap.key) == (
        CALL_LIMIT_STORAGE_BOUND
    )


@pytest.mark.parametrize("row", sorted(CAP_ROWS))
@pytest.mark.parametrize(
    "bad", [-1, True, False, 1.5, "3", "None", [], CALL_LIMIT_STORAGE_BOUND + 1, 2**70], ids=repr
)
def test_a_converted_cap_refuses_an_invalid_value(row: str, bad: Any) -> None:
    cap = CAP_ROWS[row]

    with pytest.raises(ValidationError):
        cap.build(**{cap.key: bad})


@pytest.mark.parametrize("row", sorted(CAP_ROWS))
def test_a_converted_cap_takes_zero_only_where_the_profile_documents_it(row: str) -> None:
    cap = CAP_ROWS[row]

    if cap.zero is not None:
        assert getattr(cap.build(**{cap.key: 0, **cap.zero}), cap.key) == 0
    else:
        with pytest.raises(ValidationError):
            cap.build(**{cap.key: 0})


@pytest.mark.parametrize("row", sorted(CAP_ROWS))
def test_an_absent_converted_cap_is_refused_not_read_as_unlimited(row: str) -> None:
    cap = CAP_ROWS[row]
    values = cap.base()
    del values[cap.key]

    with pytest.raises(ValidationError):
        cap.model.model_validate(values)


@pytest.mark.parametrize("row", sorted(CAP_ROWS))
def test_an_explicit_null_converted_cap_is_unlimited(row: str) -> None:
    cap = CAP_ROWS[row]

    assert getattr(cap.build(**{cap.key: None, **cap.lift}), cap.key) is None


def test_a_null_inner_cap_beside_a_finite_enclosing_cap_is_refused() -> None:
    with pytest.raises(ValidationError, match="max_calls_total"):
        CAP_ROWS["gemini_generator.max_calls_per_job"].build(max_calls_per_job=None)
    with pytest.raises(ValidationError, match="calendar day"):
        CAP_ROWS["concept_cards.max_cloud_calls_per_run"].build(max_cloud_calls_per_run=None)


def eval_text(ceiling: str) -> str:
    text = (ROOT / "configs/evaluation/sprint4-cases.yaml").read_text(encoding="utf-8")
    assert "gemini_call_ceiling: 6\n" in text
    return text.replace("gemini_call_ceiling: 6\n", ceiling, 1)


@pytest.mark.parametrize("spelling", ["null", "None", "none"])
def test_the_evaluation_ceiling_is_unlimited_when_written_null(
    project_root: Path, project_tmp: Path, spelling: str
) -> None:
    path = project_tmp / "evaluation.yaml"
    path.write_text(eval_text(f"gemini_call_ceiling: {spelling}\n"), encoding="utf-8")

    assert load_evaluation_suite(project_root, path).gemini_call_ceiling is None


@pytest.mark.parametrize("ceiling", ["gemini_call_ceiling:\n", "gemini_call_ceiling: ~\n", ""])
def test_the_evaluation_ceiling_empty_or_absent_is_refused(
    project_root: Path, project_tmp: Path, ceiling: str
) -> None:
    path = project_tmp / "evaluation.yaml"
    path.write_text(eval_text(ceiling), encoding="utf-8")

    with pytest.raises((ValidationError, ValueError)):
        load_evaluation_suite(project_root, path)


def test_the_evaluation_ceiling_and_case_calls_take_numbers_and_zero(
    project_root: Path, project_tmp: Path
) -> None:
    payload = suite_payload(project_root)
    payload["gemini_call_ceiling"] = 9
    assert load_evaluation_suite(project_root, write_manifest(project_tmp, payload)) is not None

    for bad in (0, -1, True, "6", 1.5, CALL_LIMIT_STORAGE_BOUND + 1):
        payload["gemini_call_ceiling"] = bad
        with pytest.raises((ValidationError, ValueError)):
            load_evaluation_suite(project_root, write_manifest(project_tmp, payload))

    payload = suite_payload(project_root)
    payload["gemini_call_ceiling"] = None
    payload["cases"][2]["providers"]["max_gemini_calls"] = None  # type: ignore[index]
    assert load_evaluation_suite(project_root, write_manifest(project_tmp, payload)) is not None

    payload = suite_payload(project_root)
    del payload["cases"][2]["providers"]["max_gemini_calls"]  # type: ignore[attr-defined,index]
    with pytest.raises((ValidationError, ValueError)):
        load_evaluation_suite(project_root, write_manifest(project_tmp, payload))


# --- fix round 1, item 4: role-to-window grants are a profile value


@pytest.mark.parametrize("decision", sorted(LEGACY_ARM_GRANTS))
@pytest.mark.parametrize("how", ["null", "absent"])
def test_a_legacy_window_without_grants_resolves_to_the_grants_it_had(
    decision: str, how: str
) -> None:
    raw = arm_raw(authorizing_decision=decision, granted_roles=None)
    if how == "absent":
        del raw["escalation"]["primary_vlm_arm"]["granted_roles"]

    arm = ClaudeSettings.model_validate(raw).escalation.primary_vlm_arm

    assert arm.granted_roles == LEGACY_ARM_GRANTS[decision]


def test_the_legacy_grants_are_exactly_the_four_pinned_windows() -> None:
    assert dict(LEGACY_ARM_GRANTS) == {
        "412": ("merged_vlm_primary", "verification_primary"),
        "429": ("merged_vlm_primary", "verification_primary"),
        # R3-REFVERIFY-B (PM answer): the reference verifier's arm role is granted in 439 only.
        "439": (
            "merged_vlm_primary",
            "verification_primary",
            "concept_select_primary",
            "reference_verify_primary",
        ),
        "451": ("merged_vlm_primary", "verification_primary", "concept_select_primary"),
    }


@pytest.mark.parametrize("decision", ["413", "500", "4120"])
def test_a_new_window_without_grants_is_refused(decision: str) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(arm_raw(authorizing_decision=decision, granted_roles=None))


ARM_ROLE_NAMES = ("merged_vlm_primary", "verification_primary", "concept_select_primary")
# Every non-empty ordered subset of the roles, as a list a profile could write.
ROLE_LISTS = [
    list(chosen)
    for size in range(1, len(ARM_ROLE_NAMES) + 1)
    for chosen in itertools.permutations(ARM_ROLE_NAMES, size)
]


@pytest.mark.parametrize("decision", sorted(LEGACY_ARM_GRANTS))
@pytest.mark.parametrize("roles", ROLE_LISTS, ids=lambda roles: "+".join(r[:4] for r in roles))
def test_a_legacy_windows_grants_are_fixed_and_an_explicit_list_may_only_repeat_them(
    decision: str, roles: list[str]
) -> None:
    # Fix round 2, item 4: the four byte-pinned windows have grants their v1 manifests do not
    # bind, so a profile list that widens or narrows them is refused; the same roles in any order
    # (what a dump of the resolved profile holds) pass and keep the fixed grants.
    raw = arm_raw(authorizing_decision=decision, granted_roles=roles)

    if sorted(roles) != sorted(LEGACY_ARM_GRANTS[decision]):
        with pytest.raises(ValidationError, match="fixed by its pre-registered window"):
            ClaudeSettings.model_validate(raw)
        return
    arm = ClaudeSettings.model_validate(raw).escalation.primary_vlm_arm
    assert arm.granted_roles is not None
    assert sorted(arm.granted_roles) == sorted(LEGACY_ARM_GRANTS[decision])


def test_an_explicit_grant_list_of_a_new_window_is_its_value() -> None:
    raw = arm_raw(authorizing_decision="413", granted_roles=["merged_vlm_primary"])

    arm = ClaudeSettings.model_validate(raw).escalation.primary_vlm_arm

    assert arm.granted_roles == ("merged_vlm_primary",)
    assert arm.grants("merged_vlm_primary") and not arm.grants("verification_primary")


@pytest.mark.parametrize("bad", ["merged_vlm_primary", 7, {"merged_vlm_primary": True}])
def test_a_malformed_grant_value_of_a_legacy_window_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(arm_raw(authorizing_decision="439", granted_roles=bad))


@pytest.mark.parametrize(
    "roles",
    [[], ["merged_vlm_primary", "merged_vlm_primary"], ["verification_primary"], ["planner"], "x"],
    ids=repr,
)
def test_a_grant_list_must_be_closed_unique_and_name_the_merged_call(roles: Any) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(arm_raw(granted_roles=roles))


# --- fix round 1, item 5: the resolved settings of every shipped stack did not move

ARM_OVERLAYS = ("merged-concepts", "claude-haiku-primary-arm")
VERIFIER_OVERLAYS = (*ARM_OVERLAYS, "claude-haiku-primary-verifier")
ROUTE_A_OVERLAYS = (*VERIFIER_OVERLAYS, "route-a-generation")


def resolved_stack(
    base: str,
    names: tuple[str, ...],
    decision: str | None = None,
    *,
    historical_unlisted: bool = False,
    admission: bool = False,
) -> Any:
    raw = yaml.safe_load((ROOT / f"configs/{base}.yaml").read_text(encoding="utf-8"))
    for name in names:
        overlay = yaml.safe_load(
            (ROOT / f"configs/overlays/{name}.example.yaml").read_text(encoding="utf-8")
        )
        raw = merged(raw, overlay)
    if "claude-haiku-primary-verifier" in names:
        # The byte-pinned 439 overlay cannot grant sam_concept: the stack runs method B off (G2k).
        raw = relative_unverified(raw)
        raw["generation_pipeline"]["enabled"] = True
        raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]["request"]["mode"] = (
            "qualification"
        )
        # The byte-frozen overlay moves the verifier to Claude; the bindings follow it (1011).
        raw = bind_used_roles(raw)
    if decision is not None:
        raw = copy.deepcopy(raw)
        raw["claude"]["escalation"]["primary_vlm_arm"]["authorizing_decision"] = decision
    if not (admission or "route-a-measurement" in names):
        return _unlisted(RuntimeSettings.model_validate(raw), historical_unlisted)
    # C11 e1: the byte-frozen route-A overlays select ``auto`` retrieval and carry no admission
    # settings, so the loader refuses them today. Labelled test-only reconstruction of the frozen
    # composition: load with the admission stand-in, then put the stack's own (off) language
    # fields back unvalidated. No frozen file or pin changes; every other value is the loader's.
    frozen_fields = LanguageFieldsSettings.model_validate(
        raw["requirement_planner"]["language_fields"]
    )
    standin = copy.deepcopy(raw)
    with_generation_admission(standin)
    # The frozen overlay reads the reference check through the ``verification`` stage while it moves
    # that stage's verdict model to Claude: a local provider on a Claude-model stage, which the
    # role binding refuses (1011). The stand-in loads it on the ``audit`` stage and the frozen stage
    # name goes back unvalidated, like the language fields.
    frozen_stage = move_reference_check_off_cloud_stage(standin)
    bind_used_roles(standin)
    loaded = RuntimeSettings.model_validate(standin)
    planner = loaded.requirement_planner
    assert planner is not None
    return _unlisted(
        restore_reference_check_stage(
            loaded.model_copy(
                update={
                    "requirement_planner": planner.model_copy(
                        update={"language_fields": frozen_fields}
                    )
                }
            ),
            frozen_stage,
        ),
        historical_unlisted,
    )


def _unlisted(settings: Any, historical_unlisted: bool) -> Any:
    """Replay the pre-676 attester list on a loaded stack (decision 1011 refuses it at load).

    The load refuses a Claude verifier the attester list omits (``vlm_backend_attest_unlisted``),
    so the historical stack loads with the approved attester and the list goes back afterwards,
    unvalidated, exactly as the old profile carried it. Test-only reconstruction.
    """

    if not historical_unlisted:
        return settings
    assert list(settings.verification.attesting_providers) == ["local", "claude"]
    return settings.model_copy(
        update={
            "verification": settings.verification.model_copy(
                update={"attesting_providers": ("local",)}
            )
        }
    )


STACKS: dict[str, Callable[[], Any]] = {
    "412": lambda: resolved_stack("dev", ARM_OVERLAYS, historical_unlisted=True),
    "429": lambda: resolved_stack("dev", ARM_OVERLAYS, "429", historical_unlisted=True),
    "439": lambda: resolved_stack("dev", VERIFIER_OVERLAYS, historical_unlisted=True),
    "451": lambda: resolved_stack(
        "dev",
        (*ROUTE_A_OVERLAYS, "route-a-measurement"),
        historical_unlisted=True,
        admission=True,
    ),
    # Decision 537 (T-GEMINI-EDIT-FIX2): the same two Claude-verifier stacks with the tracked
    # attest overlay applied last, which writes the approved attester explicitly. New entries, so
    # the pins of 439 and 451 above did not move.
    "439-attest": lambda: resolved_stack("dev", (*VERIFIER_OVERLAYS, "claude-edit-attest")),
    "451-attest": lambda: resolved_stack(
        "dev", (*ROUTE_A_OVERLAYS, "route-a-measurement", "claude-edit-attest")
    ),
    "dev": lambda: resolved_stack("dev", ()),
    "linux-h200": lambda: resolved_stack("linux-h200", ()),
}


@pytest.mark.parametrize(
    ("name", "overlays", "decision"),
    [
        ("412", ARM_OVERLAYS, None),
        ("429", ARM_OVERLAYS, "429"),
        ("439", VERIFIER_OVERLAYS, None),
        ("451", (*ROUTE_A_OVERLAYS, "route-a-measurement"), None),
    ],
    ids=["412", "429", "439", "451"],
)
def test_active_haiku_stack_differs_from_historical_replay_only_by_attesters(
    name: str, overlays: tuple[str, ...], decision: str | None
) -> None:
    active = resolved_stack("dev", overlays, decision).model_dump(mode="json")
    historical = STACKS[name]().model_dump(mode="json")
    assert historical["verification"]["attesting_providers"] == ["local"]
    restore_pre_676_attesters(active)
    assert active == historical


def restore_pinned_stack_payload(
    payload: dict[str, Any],
    name: str,
    previous_pin: str,
    record_property: Callable[[str, str], None],
) -> dict[str, Any]:
    """Project an ordered stack dump onto the input pinned by the decision-638 witness."""
    # Decision 1064 added the required ``correction.editor_text`` block at its earlier-text values.
    assert payload["correction"].pop("editor_text") == {
        "form": "checklist",
        "exclude_changed_from_keep": False,
    }
    # Decision 1048 added the required ``correction.planning_dispatch`` block after these pins
    # were frozen; every committed stack declares it off (value checked; the runtime identity
    # payload omits it while off too).
    assert payload["correction"].pop("planning_dispatch") == {
        "after_open_questions": False,
        "unplanned_with_user_scope": False,
        # Decision 1052 added these four required keys to that block, all off as well.
        "unplanned_from_generation": False,
        "implied_whole_image_scope": False,
        "after_unplanned_violation": False,
        "deliver_unplanned_edit": False,
        # Decisions 1065 and 1066 added these three, also off.
        "after_unobserved_target": False,
        "carry_unsent_inputs": False,
        "after_unusable_planner_reply": False,
    }
    # fix1007b added the required ``correction.declared_kind_keys`` table to this full dump.
    restore_pre_1007_declared_kind_keys(payload)
    # n7gen1 (decision 994) renamed the per-family prompt-contract keys; the pins hash the old one.
    restore_pre_n7gen1_prompt_contract(payload)
    # Decisions 929, 930 added three required leaves (values checked; pinned per stack below).
    restore_pre_929_930_count_leaves(payload)
    # b1fix added the opt-in verifier capture and prompt text record leaves (both off).
    restore_pre_b1fix_capture_leaves(payload)
    # Decision 945 added the required second-look block (committed off; value checked).
    restore_pre_945_second_look(payload)
    # AUD-005 made the disabled Curator context explicit in these stacks.
    assert payload["knowledge"]["api"].pop("curator_context") is None
    # T22b required the disabled store and selection declarations in full model dumps.
    for key in ("image_vectors", "reference_selection"):
        assert payload["knowledge"].pop(key) is None
    generation = payload["generation_pipeline"]
    assert generation.pop("part_instruction") is None
    selection = generation["retrieval"].get("concept_selection")
    if selection is not None:
        assert selection.pop("batch") is None
    # Decision 980 / C3 / host_contact_base_fraction: inert post-pin additions stripped here to
    # match the historical A1 pins (runtime_settings_identity_payload omits them too).
    assert payload.pop("glossary") is None
    if payload.get("placement_planning") is not None:
        assert payload["placement_planning"].pop("host_contact_base_fraction") == 1.0
    if payload.get("generation_pipeline") is not None:
        assert payload["generation_pipeline"]["acceptance"].pop("candidate_leak_check") == {
            "mode": "off",
            "min_span_bytes": None,
            "check_reference_image_text": False,
            "check_reference_descriptions": False,
            "watermark_check": "off",
            "timeout_seconds": None,
        }

    # Decision 889 declared the historical limits. Check their values before removing the leaves.
    vision_profiles = [
        payload["vision"],
        *(payload.get("vlm") or {}).get("connections", {}).values(),
    ]
    for vision in vision_profiles:
        if vision is not None:
            assert vision.pop("sampling_temperature_max") == 2.0
    editor = payload["editor"]
    for local in (editor["local"], *editor["local_services"].values()):
        if local is not None:
            assert local.pop("max_negative_prompt_characters") == 1_024
    service = payload["correction"]["service"]
    assert service.pop("max_placement_proposal_bytes") == 1_048_576
    assert service.pop("max_stopped_placement_evidence_bytes") == 1_048_576

    # Reffix required both declarations. These historical stacks retained legacy authority.
    assert payload["correction"]["references"].pop("catalogue") is None
    assert payload["generation_pipeline"]["retrieval"].pop("catalogue_required") is False
    # Decision 1071 added this required leaf, committed at the behaviour of before it.
    assert payload["generation_pipeline"]["enhancement"].pop("untrusted_ledger") == "skip"
    # Decision 787 added this disabled leaf to these historical stacks.
    enhancement = payload["vlm"]["enhancement"]
    assert enhancement.pop("same_intent") == {
        "enabled": False,
        "max_calls_per_job": 1,
        "timeout_seconds": 30.0,
        "max_output_tokens": 256,
    }
    # 0a713f2d (b1reader) added ``claude.role_response_format_modes`` to dev and linux-h200.
    restore_pre_b1reader_role_formats(payload)
    # 3644d8c7 raised the auto-bundle client bound 1 MiB -> 8 MiB in the route-a-generation overlay
    # (STATUS.md 2026-12-08, PM decision pending user review); only the stacks that apply it moved.
    restore_pre_3644d8c7_bundle_bound(payload)
    # Decision 1071 raised the same overlay's caller limit 90.0 -> 105.0; no stack here has a base
    # profile with a route-A block of its own.
    restore_pre_1071_caller_limit(payload)
    # coldstart (decision 1075) added the catalogue wait and the deadlines that hold it.
    restore_pre_coldstart_deadlines(payload)
    # poolfix added the caller's retry interval to every route-A block (committed value checked).
    restore_pre_poolfix_retry_leaves(payload)
    # c13le fix 1 (ruling S9) deleted the concept-selection ``repair_attempts`` pin (always 0);
    # it is put back in its place, and only the stacks with a route-A block move.
    restore_pre_c13le_concept_repair(payload)
    # aud009 (decision 840) added the disabled ``source_marks.mark_inventory`` leaf.
    restore_pre_aud009_mark_inventory(payload)
    previous_cap = {"412": 3, "429": 3, "439": 4, "439-attest": 4}.get(name)
    current = restore_pre_672_candidate_check(
        restore_pre_755(restore_pre_760(payload)), previous_claude_cap=previous_cap
    )
    with_source_marks = json.dumps(current, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    reconstructed = restore_pre_v1g8_source_marks(current)
    assert_v1g8_profile_pin(
        with_source_marks,
        json.dumps(reconstructed, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        previous_pin,
        record_property,
    )
    return reconstructed


# model_dump_json sha256 of each resolved stack, minus the new ``granted_roles`` leaf. Before the
# R3-VLM-NEUTRAL merge the values were those of the tree before this change (5eaaeb8c): moving a
# limit into the profile, a null spelling or a grant did not change a single resolved value of a
# shipped stack (4ff452a2 412, d198a03f 429, d7b012c1 439, a403ac39 451, dd15d09f
# claude-escalation, 306a61d9 dev, 4b315177 linux-h200).
# MERGE-VLMN (decisions 456, 457): the merge moved every stack by the VLM-NEUTRAL R1 keys alone,
# proven key by key on dumps of the A1 parent de9874ff and the vlmn parent ceadc330 (set-stable,
# PYTHONHASHSEED=0): A1 -> merged differs in ``verification.provider_id`` (qwen -> local; the
# legacy-window stacks 439 and 451 claude-api -> claude through the pinned-window alias),
# ``verification.attesting_providers`` (new, ["local"]) and, in the 451 stack,
# ``concept_selection.provider_id`` (claude-api -> claude); vlmn -> merged differs in the
# ``granted_roles`` leaf only, which this dump excludes. R2 ``served_model`` moved no stack.
# Merge of root 56b41863 (VLM image transfer, decision 465): every stack moved by exactly three
# keys, ``vision.image_transfer``, ``claude.image_transfer`` and the
# ``claude.escalation.budget.usd.monthly_credit_usd`` 2026-11 month. Proof: deleting those three
# keys from each merged dump and re-serialising reproduces the previous pins (5e951eea 412,
# 729c70fc 429, ceceb8d9 439, d37d51ae 451, ca866095 claude-escalation, 52ec48bf dev, a3a08d5e
# linux-h200) for all seven stacks.
# Merge of root 84d244db (generation output size, decisions 467, 470): every stack moved by
# exactly the six ``generation_pipeline.output_size`` keys (policy, pixel_budget,
# max_aspect_error, aspect_clamp.enabled/min/max) and nothing else, including the run-439
# overlays (decision 472). Proof: key-level diff of the resolved dumps of 27ff73bd (which
# reproduces the previous pins) and f5a1eaf2 (set-stable, PYTHONHASHSEED=0): six added keys per
# stack, no removed or changed key; deleting them reproduces the previous pins (8d224dd9 412,
# 61c985ea 429, 271af17a 439, a7e0e721 451, 95cc5922 claude-escalation, 8606cc76 dev,
# 811f9ec2 linux-h200).
# R3-REFVERIFY-V02 (b5d93a55) added the required ``reference_verification.template_id`` to every
# full profile without re-pinning this table (its tests re-pinned the golden and neutral digests
# only), and R3-REFVERIFY-B added ``reference_verification.provider_id`` and
# ``max_refills_per_concept``: every stack moved by exactly those three keys and nothing else.
# Proof: the stacks of b5d93a55 (an unmodified copy of HEAD) differ from the previous pins, and
# deleting the three leaves from the resolved dumps of the B tree (pydantic ``exclude``, set-stable,
# PYTHONHASHSEED=0 and unset) reproduces the previous pins for all seven stacks (75cb9d66 412,
# f616cd50 429, 5c4d4f04 439, 42c8da51 451, 951a263e claude-escalation, fce80b5b dev, d690e8d2
# linux-h200). Window 439's new ``reference_verify_primary`` grant is the excluded leaf above.
# Decision 476 (R3-RESIDUAL-P3 attempt 3): every stack moved by exactly one key,
# ``execution.max_extra_vlm_calls`` 1 -> 3 (the deployment cap default). Proof: replacing that
# one value 3 -> 1 in each dump reproduces the previous pins (75cb9d66 412, f616cd50 429,
# 5c4d4f04 439, 42c8da51 451, 951a263e claude-escalation, fce80b5b dev, d690e8d2 linux-h200).
# Decision 476 (PM ruling after attempt 3): the cap covers the whole extra-VLM-call limit, so
# every stack moved by one more key, ``generation_pipeline.correction.max_extra_vlm_calls``
# 1 -> 3. Proof: replacing that one value 3 -> 1 in each dump reproduces the previous pins
# (5d5fefbf 412, 90f9dde8 429, 33fc35c0 439, af6068ea 451, e7f851d1 claude-escalation,
# 60ffc5b7 dev, d0294226 linux-h200).
# Integration merge 2026-10-23 (decision 488): the merged tree carries the refverify leaves, the
# two cap keys and R3-OBJECT-FIT's ``correction.object_fit`` block (this dump, unlike the
# identity payload, keeps the disabled block); the pins are recomputed with this test's own
# procedure and the key-level proof is in tasks/archive/closed-20261231/R3_CONFIG_CLEANUP_TASK.md.
# R3-VLMN-R3 A4 (decision 479): every stack moved by exactly the required ``trust_env: false`` key
# of the editor.gemini, requirement_planner.gemini_fallback and (dev-based stacks)
# vlm_diagnostic blocks, and the dev-based stacks also by vlm_diagnostic.max_total_image_bytes
# 20971520 -> 20000000. Proof: deleting those keys and restoring 20971520 in the resolved dump
# reproduces the previous pins (75cb9d66 412, f616cd50 429, 5c4d4f04 439, 42c8da51 451,
# 951a263e claude-escalation, fce80b5b dev, d690e8d2 linux-h200).
# Integration merge 2026-10-23 (decision 488), second round: the merged tree carries the vlmn keys
# above on top of the first-round merge; recomputed with this test's own procedure.
# Integration merge 2026-10-29 (R3-PLACE-502 on top of R3-CONFIG-499): every stack moved by four
# changes. T-CFG: ``knowledge.index.rights_class_uses`` ({} -> the permissive class with all seven
# uses), ``policy.allow_partial_result`` and ``generation_pipeline.correction.permissions.
# partial_result`` (false -> true); T-PLACE: the required ``correction.review.automatic_add.
# post_edit_verification`` block. T-CFG did not re-pin this table, so it was already stale at its
# tip (digests there, after undoing T-PLACE only: 412 f46d4a5f, 429 c72c6dde, 439 4a4dbf3b, 451
# 5c46e2be, claude-escalation 015f75cd, dev fa466eee, linux-h200 6d16623d). Proof: restoring the
# three T-CFG values and deleting the T-PLACE key from each resolved dump reproduces the previous
# pins for all seven stacks (2331d347 412, 25ab7942 429, 3e08ea22 439, 721bbb75 451, d038d4cd
# claude-escalation, 9cf226c6 dev, c45ddead linux-h200).
# Integration merge 2026-10-29 (R3-FEATURES-E1 on top of R3-CONFIG-499 and R3-PLACE-502): every
# stack moved by exactly the E1 keys, ``generation_pipeline.reference_send.reference_long_side``,
# the declared-off ``generation_pipeline.request_images``, ``place_identity`` and
# ``variant_selection`` blocks and, in linux-h200, the Images Edit route's ``reference_long_side``;
# nothing else. Proof: ``model_dump_json`` with those keys excluded (pydantic ``exclude`` built
# from the paths found in the dump) reproduces the previous pins for all seven stacks (e5feb2cb
# 412, 9d10ccfd 429, 40607408 439, c1178d50 451, 98ea5e88 claude-escalation, e77fd722 dev,
# ff001844 linux-h200), which are the r3-merge pins (T-CFG and T-PLACE included).
# Integration merge 2026-10-29 (R3-FEATURES-E3): every stack moved by exactly the required
# ``generation_pipeline.likeness`` block (decision 342; block_named_persons false, no names) that
# dev.yaml and linux-h200.yaml now declare, and nothing else. Proof: ``model_dump_json`` with
# ``generation_pipeline.likeness`` added to the ``exclude`` below reproduces the previous pins for
# all seven stacks (db385e8c 412, d75340df 429, 1995edde 439, 2ae615fd 451, 6a177b6d
# claude-escalation, 8708f2d4 dev; linux-h200 is in the entry below).
# Integration merge 2026-10-29 (T-PLACE-NA, decision 502): every stack moved by exactly the
# required ``correction.review.automatic_add.post_edit_verification.not_applicable_kinds``
# (["global"]). Proof: excluding that one key from each resolved dump (pydantic ``exclude``, with
# the ``granted_roles`` exclusion above) reproduces the pre-merge pins (52e5d9f0 412, 44103be0
# 429, 0584bf6e 439, ff11626a 451, c4e5e558 claude-escalation, faf285ec dev, 40a670ee linux-h200).
# T-E2f QA fix (decisions 315, 514): every stack moved by exactly the required
# ``generation_pipeline.model_memory_pass`` block that dev.yaml and linux-h200.yaml now declare
# (mode off) and the overlays inherit; the 412/429/439/451 overlay files are byte-identical.
# Proof (checked): ``model_dump_json`` with ``generation_pipeline.model_memory_pass`` added to the
# ``exclude`` below reproduces the previous pins for all seven stacks (f52be584 412, a752f7a8 429,
# 19bbf4d5 439, 708cf444 451, 9763c6a6 claude-escalation, 067bc088 dev, 50d04d21 linux-h200).
# T-R259 (R-259, decision 512): every stack moved by exactly the required
# ``policy.change_kind_ceiling`` and, in dev and linux-h200,
# ``generation_pipeline.correction.permissions.change_kind_ceiling``. Proof: adding those two
# paths to the ``exclude`` below reproduces the previous pins for all seven stacks (f52be584 412,
# a752f7a8 429, 19bbf4d5 439, 708cf444 451, 9763c6a6 claude-escalation, 067bc088 dev, 50d04d21
# linux-h200).
# R3-AUTO-B1 (R-028, decision 512): every stack moved by exactly the required
# ``correction.global_structure`` block of the base profile (the 412/429/439/451 overlays are
# byte-identical and carry no such key). Proof: adding ``correction.global_structure`` to the
# ``exclude`` below reproduces the previous pins for all seven stacks (f805ee71 412, 149292a4 429,
# 5cb535bd 439, f4754387 451, 6620aeb0 claude-escalation, 4f494c14 dev, 52800410 linux-h200).
# T-AUTO-GAPS D1 (R-260): every stack moved by exactly the required ``correction.clarification``
# block (``enabled: true``, ``max_question_characters: 200``). Proof: adding ``correction.
# clarification`` to the ``exclude`` below reproduces the previous pins for all seven stacks
# (f805ee71 412, 149292a4 429, 5cb535bd 439, f4754387 451, 6620aeb0 claude-escalation, 4f494c14
# dev, 52800410 linux-h200; checked). The run-439 overlays and the 412/429/451 manifests are
# untouched.
# MERGE-1029d: every merged pin carries both required blocks, ``correction.clarification``
# (D1+D2) and ``correction.global_structure`` (B1). Deleting both reproduces the common-base pin
# (the previous digests named in these comments), deleting only ``global_structure`` the D1+D2
# pin and deleting only ``clarification`` the B1 pin; checked for all 24 pinned keys of this suite,
# test_call_limit_null and test_vlm_provider_neutral
# (tasks/archive/closed-20261231/R3_AUTO_GAPS_TASK.md). MERGE-E1-SYNC: every merged pin carries the
# E2f ``generation_pipeline.model_memory_pass`` block and all root blocks
# (``policy.change_kind_ceiling``, the dev and linux-h200 handoff
# ``permissions.change_kind_ceiling``, ``correction.clarification``, ``correction.
# global_structure``). Excluding all of them reproduces the common-base pins (the previous digests
# named above), excluding only the root blocks the E2f pins and excluding only ``model_memory_pass``
# the root pins (tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md, Integration merge E1-SYNC).
# T-RETRIEVAL-UNTRUSTED (decisions 531, 532): every stack moved by exactly the required
# ``generation_pipeline.retrieval.untrusted_ledger`` block. Proof: excluding that path reproduces
# the previous pins for all seven stacks (PRE_UNTRUSTED_STACK_SHA256 below; checked). Merge of
# T-GEMINI-EDIT (decision 537) on top: the claude-escalation, 439-attest and 451-attest pins carry
# both the untrusted ledger and the attest leaf; excluding the ledger reproduces the T-GEMINI-EDIT
# branch pins (6dacb044, 4c6d1795, 59d7562b), which the test below checks. Decision 540
# (T-PLANNER-EFFORT) moved EVERY pin below, and the PRE_UNTRUSTED pins after them, by the same three
# changes and nothing else: ``claude.max_output_tokens`` 8192 -> 16384 (not in the four arm stacks
# 412/429/439/451, whose byte-pinned overlay kept 8192 until decision 543), the four global
# ``claude.thinking_mode/thinking_budget_tokens/thinking_display/effort`` keys replaced by
# ``claude.role_inference`` (12 rows, today's values) and the new ``claude.thinking_evidence``.
# Proof: in each new dump, replacing ``role_inference`` by the four old keys
# (adaptive/null/omitted/null) at the same position, deleting ``thinking_evidence`` and setting
# ``max_output_tokens`` back to 8192 reproduces the previous pin of all nine stacks and of the
# nine PRE_UNTRUSTED pins (re-serialised compact, key order kept; checked before this edit).
# Decision 543 (T-PLANNER-EFFORT-543, user answer "1. Ok nha" = option A) re-pinned the arm overlay
# ``claude-haiku-primary-arm`` to ``claude.max_output_tokens`` 16384 (planner adaptive thinking cut
# e2e-027 at 8192). It moved exactly the six stacks that include it (412, 429, 439, 439-attest,
# 451, 451-attest) in both tables by that one value; claude-escalation, dev and linux-h200 did not
# move. Proof: setting ``claude.max_output_tokens`` back to 8192 in each new dump reproduces the
# decision-540 pins (d38a553f 412, 00ce8371 429, 91636976 439, 13ca6d8b 439-attest, f849b01c 451,
# 7e45310d 451-attest; PRE_UNTRUSTED 5a00f9c0, 7652aa52, c8676bc9, dd520d9e, f7031c47, 609b5a12;
# checked before this edit). The ledger window (412/429/439/451 keys and limits) is unchanged.
# Decision 547 (T-V20-ENH) added the required ``generation.enhancement.claude_ledger_recheck``
# key (false) to the six committed profiles, so every stack in both tables moved by that one
# leaf. Proof: excluding ``generation.enhancement.claude_ledger_recheck`` from each new dump
# reproduces the previous pin (test_claude_ledger_recheck pins the key per profile).
# Decision 560 (T-VL-EMBED) moved all nine pins below, and the golden profile pins, by the
# committed knowledge embedding binding alone: family qwen3_embedding -> qwen3_vl_embedding, model
# Qwen3-Embedding-0.6B -> Qwen3-VL-Embedding-2B, backend_revision qwen3-embedding-service-2026-09-19
# -> qwen3-vl-embedding-service-2026-11-04 and the loopback port 8093 -> 8099. Proof: reverting
# those four values (tests/support/vl_binding_history.py) reproduces the previous pins, which the
# PRE_UNTRUSTED table below (rebuilt the same way) and test_attest_listing_paths check.
# Previous pins: 412 6d45cdaf..., 429 7b141e65..., 439 a9c9ffae..., 451 c4ab959d...,
# claude-escalation c4579287..., 439-attest 549974a0..., 451-attest 712be345..., dev 79d68aa0...,
# linux-h200 b0d186ff....
# Decision 566 (T-VL-EMBED) then moved all nine again by the dense gate alone,
# ``knowledge.auto_bundle.min_dense_cosine`` 0.75 -> 0.42. Proof: the same revert helper puts 0.75
# back, which the PRE_UNTRUSTED table below reproduces. Pins before: 412 421603ea..., 429
# f126379b..., 439 eddc4727..., 451 36a495e3..., claude-escalation 4eab6676..., 439-attest
# 8886c840..., 451-attest 5038bbe4..., dev 7fa4d7c8..., linux-h200 3a20efa3....
RESOLVED_STACK_SHA256: dict[str, str] = {
    "412": "e93c083907f156853ab6786c9f86f95cce59f1c395efe26ff738b62e68755950",
    "429": "57977e53b28800b76fd1add0232963348033d2ab3551bcea443039c900f1f8d8",
    "439": "bafeeeab6e75d23cd838b9e8b0c92275e986b36ca8459a04af7404c32dba9f6e",
    "451": "c53bd40559317268766bf920ac87005c83087b3796d3735e72cd57b2f8bd65c9",
    # Decision 1011 retired the "claude-escalation" stack (the decision-236 overlay is refused at
    # load), so its pin is gone with it.
    # New pins, nothing moved: 439 and 451 with the tracked claude-edit-attest overlay applied
    # last. Reverting the one leaf reproduces the 439 and 451 pins above.
    "439-attest": "33d50c181bcca896110c4cf1df6ed450ead0a9aa06c1464f8079c630bbd9203c",
    "451-attest": "27c2090765088dad52af880f446f34712a05d7003606715f3b5018cb3e7f481e",
    "dev": "382f7b540e5fd98ca6efeb3288c7889178eb4688a0c15d5709c85558ae60def9",
    # R3-VAST-PREP T-F4 integration (decisions 218, 430, 483): linux-h200 moved by the Qwen3.8-27B
    # selection, scope trust_all and the 45 GB VLM budget alone, on top of T-CFG, T-PLACE and E1
    # (19a488ad... is the r3-merge pin). Proof: the stack dump with
    # ``_revert_h200_27b_selection`` applied reproduces 19a488ad... exactly.
    # R3-FEATURES-E3: the likeness block alone (43cbae04... is the previous pin).
    # R3-AUTO-B1: the global_structure and clarification blocks (52800410... is the previous pin).
    "linux-h200": "a92738a1c633660d405ccc660582b8d7857f64279fe4b5643bce5e36ec78ed7c",
}
_A1_STACK_PINS = json.loads(
    (ROOT / "tests/fixtures/audit_a1_profile_identity.json").read_text(encoding="utf-8")
)["stacks"]

PRE_UNTRUSTED_STACK_SHA256: dict[str, str] = {
    "412": "11d24f2b7125be3905b84a58a3ba1eeadd6703b4d01aafcd236de68808f55bec",
    "429": "b506ca21352f5f58936aac987e72c12b3c79dbaa0ab284a97499e436f453fc87",
    "439": "e7de7e76f5e73134df731e7e2a37510239b381c84034ca08501b61eee6dd7d97",
    "451": "ef0c6425b3f7c736e439fd7c5ba8885ea571c0073a5c016ba76156291d596bf0",
    "439-attest": "f756e537d6f94727a5f1a2f876e9cf45e1191c5e5101e8def19bb52838b64ad5",
    "451-attest": "0cb2d0a3c8a558585e4291187bc57779663040ba09aad66127a3e2efae2a2bc1",
    "dev": "6fc92a1250d14c7032598f2dceb14a65413698218f29bf852253f47b69f618bd",
    "linux-h200": "63c3f0583045505818585a8bb6f656e851e84872649307491fb6c8fded1fefe4",
}
# T-SCHEMA-DIAG (decision 551) added the required leaf
# ``requirement_planner.schema_failure_capture`` (``enabled: false``, a ``runs/`` directory) to
# every committed planner profile. It is excluded
# from these dumps so every pin below keeps meaning "unchanged apart from that leaf"; the leaf
# itself is pinned per profile by test_planner_failure_capture.
# T-AUDIT-NEUTRAL (decision 555) added the required leaves ``requirement_planner.audit_provider_id``
# and ``audit_failure_capture`` the same way; they are excluded too and pinned per stack by
# test_the_audit_leaves_of_every_shipped_stack_are_the_local_defaults below.
# T-VLM-GAPS-1A (decision 555) added the required leaf ``vlm.enhancement.provider_id`` (``local``
# in every committed profile) the same way: excluded here, pinned per stack by
# test_the_enhancement_provider_of_every_shipped_stack_is_local below. Proof (to be re-checked once
# the suite runs): excluding that one path reproduces the previous pin of every stack.
# T-VLM-GAPS-1A fix round 1 (decision 457, review A-F5) added the required limit leaves
# ``vlm.enhancement.gemini_max_calls_per_job`` and ``correction.references.judge_max_calls_per_job``
# (explicit ``null`` in every committed profile): excluded the same way, pinned per stack by
# test_the_gemini_stage_limits_of_every_shipped_stack_are_explicitly_unlimited below.
# T-VLM-GAPS-1B (decision 555 part 1B) added the required leaf ``generation_pipeline.retrieval.
# reference_verification.max_calls_per_job`` (explicit ``null``) and the ``sam_concept`` row of
# ``claude.role_inference`` to the committed profiles that carry them: excluded here the same way
# (both are pinned per stack by test_the_reference_verifier_limit_of_every_shipped_stack_is_
# explicitly_unlimited below).
# Decision 567 (R-267) added the three required ``generation_pipeline.admission.prompt_text_hold_*``
# keys (32, 4194304, 3600.0) to the committed generation-service profiles. They are excluded the
# same way, so every pin below keeps meaning "unchanged apart from that leaf"; they are pinned per
# stack by test_the_prompt_text_hold_of_every_shipped_stack_is_todays_value below.
_PROMPT_TEXT_HOLD = {
    "prompt_text_hold_entries",
    "prompt_text_hold_bytes",
    "prompt_text_hold_seconds",
}
# T-FOLD-RISKS (decision 562) added the required leaf ``requirement_planner.edit_fold_check``
# (``mode: off``, ``timeout_seconds: 60.0`` in every committed profile) the same way: excluded
# here, pinned per stack by test_the_fold_check_of_every_shipped_stack_is_off below.
_CAPTURE_LEAF = {
    # Historical stack pins predate the required editor polling leaf; current identity
    # coverage is proved separately by test_hardcode_profile_migration.
    "editor": {
        "local": {"worker_memory_poll_seconds"},
        "local_services": {"__all__": {"worker_memory_poll_seconds"}},
    },
    "requirement_planner": {
        "schema_failure_capture",
        "audit_provider_id",
        "audit_failure_capture",
        "edit_fold_check",
        # T-LANG-MODEL-FIRST: ``language_fields`` (``mode: off``) is pinned per stack below.
        "language_fields",
    },
    "vlm": {"enhancement": {"provider_id", "gemini_max_calls_per_job"}},
    # Decision 683 (fa868a3e) added the required leaf ``correction.references.
    # frozen_reuse_unproven_negation`` (``refuse`` in every committed profile). Excluded here the
    # same way: with only this leaf excluded, all 18 stack digests of the two stack tests equal the
    # existing pins (CI 1125 probe); the leaf is pinned per stack by
    # test_the_frozen_reuse_policy_of_every_shipped_stack_is_refuse below.
    "correction": {"references": {"judge_max_calls_per_job", "frozen_reuse_unproven_negation"}},
    # The generation count qualification build added the required leaf
    # ``count_verification.generation`` (``null`` in every committed profile): the only leaf that
    # moved these stacks, pinned per stack by
    # test_the_generation_count_reader_of_every_shipped_stack_is_off below.
    "count_verification": {"generation"},
}
_GRANTED_ROLES = {
    # T-LMF-TRANSFER-STAMP: historical stack pins exclude only the new required block.
    "knowledge": {"index": {"transfer_reader"}},
    # T-LMF-QUEUE: replay the old stack without the added plan; pin its value separately below.
    "qualification": {"fixture_plan"},
    "claude": {
        "escalation": {"primary_vlm_arm": {"granted_roles"}},
        "role_inference": {"sam_concept"},
    },
    "generation_pipeline": {
        "acceptance": {"predicate_negatives"},
        "retrieval": {"reference_verification": {"max_calls_per_job"}},
        "admission": _PROMPT_TEXT_HOLD,
    },
    **_CAPTURE_LEAF,
}


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_only_retired_a1_fields_moved_the_historical_stack_identity(
    name: str, record_property: Callable[[str, str], None]
) -> None:
    settings = STACKS[name]()
    # Decision 638: the listed moves reproduce the eba0ce82 dump from the restored stack,
    # whose ordered digest is the row's new field.
    current = restore_pinned_stack_payload(
        settings.model_dump(mode="json", exclude=_GRANTED_ROLES),
        name,
        stack_row(name, "granted")["new"],
        record_property,
    )
    branch = pre_638_stack(current, name, "granted")
    encoded = json.dumps(branch, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert hashlib.sha256(encoded).hexdigest() == _A1_STACK_PINS[name]["current"]
    dump = json.dumps(retired_a1_payload(branch), ensure_ascii=False, separators=(",", ":"))

    assert hashlib.sha256(dump.encode("utf-8")).hexdigest() == RESOLVED_STACK_SHA256[name]


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_every_shipped_stack_keeps_legacy_predicate_negatives(name: str) -> None:
    pipeline = STACKS[name]().generation_pipeline
    assert pipeline is not None and pipeline.acceptance.predicate_negatives == "legacy"


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_generation_count_reader_of_every_shipped_stack_is_off(name: str) -> None:
    count = STACKS[name]().count_verification
    assert count is not None
    assert count.generation is None


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_count_leaves_of_every_shipped_stack(name: str) -> None:
    # Decisions 929, 930: the leaves the historical pins exclude carry today's committed values.
    settings = STACKS[name]()
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.n.when_count_requirement == 2
    correction = pipeline.correction
    assert correction is not None
    repair = correction.count_repair
    assert (repair.max_rounds, repair.trigger) == (1, "count_only")
    assert repair.enabled is (correction.mode == "after_generation")
    planner = settings.requirement_planner
    assert planner is not None
    assert planner.audit_not_applicable_kinds == ("attribute", "identity", "event", "global")


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_qualification_fixture_plan_of_every_shipped_stack_is_explicit(name: str) -> None:
    from tests.support.qualification import TEST_FIXTURE_PLAN

    settings = STACKS[name]()
    assert settings.qualification.fixture_plan == TEST_FIXTURE_PLAN


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_audit_leaves_of_every_shipped_stack_are_the_local_defaults(name: str) -> None:
    planner = STACKS[name]().requirement_planner
    assert planner is not None
    assert planner.audit_provider_id == "local"
    capture = planner.audit_failure_capture
    assert (capture.enabled, capture.directory, capture.max_bytes) == (
        False,
        "./runs/audit-failure-capture",
        262144,
    )


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_fold_check_of_every_shipped_stack_is_off(name: str) -> None:
    planner = STACKS[name]().requirement_planner
    assert planner is not None
    assert (planner.edit_fold_check.mode, planner.edit_fold_check.timeout_seconds) == ("off", 60.0)


# Stacks that legitimately carry no ``correction.references`` block (measured, CI 1125 fix review).
# Anything else must carry the block, so a lost block fails instead of reading as a skip.
REFERENCE_LESS_STACKS: frozenset[str] = frozenset()


def test_the_two_stack_digest_tables_cover_the_same_stacks() -> None:
    # ``_CAPTURE_LEAF`` strips the decision-683 leaf from both digest tests; the per-stack pin
    # below runs over RESOLVED_STACK_SHA256, so the two key sets must be equal.
    assert set(PRE_UNTRUSTED_STACK_SHA256) == set(RESOLVED_STACK_SHA256)


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_frozen_reuse_policy_of_every_shipped_stack_is_refuse(name: str) -> None:
    correction = STACKS[name]().correction
    references = None if correction is None else correction.references
    assert (references is None) == (name in REFERENCE_LESS_STACKS)
    if references is not None:
        assert references.frozen_reuse_unproven_negation == "refuse"


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_language_fields_of_every_shipped_stack_are_off(name: str) -> None:
    planner = STACKS[name]().requirement_planner
    assert planner is not None
    fields = planner.language_fields
    assert (fields.mode, fields.max_quote_characters, fields.authority) == ("off", 64, ())
    assert (fields.reviewed_second_reader.mode, fields.reviewed_second_reader.timeout_seconds) == (
        "off",
        30.0,
    )


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_enhancement_provider_of_every_shipped_stack_is_local(name: str) -> None:
    selection = STACKS[name]().vlm
    assert selection is not None
    assert selection.enhancement.provider_id == "local"


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_gemini_stage_limits_of_every_shipped_stack_are_explicitly_unlimited(
    name: str,
) -> None:
    settings = STACKS[name]()
    assert settings.vlm is not None
    assert settings.vlm.enhancement.gemini_max_calls_per_job is None
    if settings.correction is not None and settings.correction.references is not None:
        assert settings.correction.references.judge_max_calls_per_job is None


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_reference_verifier_limit_of_every_shipped_stack_is_explicitly_unlimited(
    name: str,
) -> None:
    pipeline = STACKS[name]().generation_pipeline
    if pipeline is None:
        pytest.skip("this stack carries no generation pipeline")
    assert pipeline.retrieval.reference_verification.max_calls_per_job is None
    assert STACKS[name]().claude.role_inference.sam_concept is not None


@pytest.mark.parametrize("name", sorted(RESOLVED_STACK_SHA256))
def test_the_prompt_text_hold_of_every_shipped_stack_is_todays_value(name: str) -> None:
    pipeline = STACKS[name]().generation_pipeline
    if pipeline is None:
        pytest.skip("this stack carries no generation pipeline")
    admission = pipeline.admission
    assert admission.prompt_text_hold_entries == 32
    assert admission.prompt_text_hold_bytes == 4_194_304
    assert admission.prompt_text_hold_seconds == 3_600.0


@pytest.mark.parametrize("name", sorted(PRE_UNTRUSTED_STACK_SHA256))
def test_the_untrusted_ledger_block_alone_moved_each_stack_pin(
    name: str, record_property: Callable[[str, str], None]
) -> None:
    # T-VL-EMBED (decision 558): the required ``knowledge.image_channel`` key moved the current
    # pins too, so this older table is rebuilt without it.
    exclude = {
        **_GRANTED_ROLES,
        "generation_pipeline": {
            "acceptance": {"predicate_negatives"},
            "retrieval": {
                "untrusted_ledger": True,
                "reference_verification": {"max_calls_per_job"},
            },
            "admission": _PROMPT_TEXT_HOLD,
        },
        "knowledge": {"image_channel": True, "index": {"transfer_reader"}},
    }
    # Decision 560: the committed embedding binding is put back to the 0.6B one as well.
    # Decision 638: the moves after the A1 tree are undone first (order kept).
    dump_before_672 = restore_pinned_stack_payload(
        revert_vl_binding_settings(STACKS[name]()).model_dump(mode="json", exclude=exclude),
        name,
        stack_row(name, "untrusted")["new"],
        record_property,
    )
    dump = json.dumps(
        retired_a1_payload(pre_638_stack(dump_before_672, name, "untrusted")),
        ensure_ascii=False,
        separators=(",", ":"),
    )

    assert hashlib.sha256(dump.encode("utf-8")).hexdigest() == PRE_UNTRUSTED_STACK_SHA256[name]
    assert PRE_UNTRUSTED_STACK_SHA256[name] != RESOLVED_STACK_SHA256[name]


@pytest.mark.parametrize("name", ["412", "429", "439", "451"])
def test_the_pinned_overlays_resolve_to_their_legacy_grants(name: str) -> None:
    arm = STACKS[name]().claude.escalation.primary_vlm_arm

    assert arm.granted_roles == LEGACY_ARM_GRANTS[arm.authorizing_decision]
