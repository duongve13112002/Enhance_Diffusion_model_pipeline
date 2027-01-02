"""R3-VLMN-R3 A1: the Gemini VLM call ledger (decisions 450, 456, 457, 475).

Real SQLite files below the project-local temp root, an injected clock, no network, no key and no
SDK. Each test names the bug class it closes: off-by-one caps, a lost update between processes,
an unregistered or aliased job, a double count on resume, a USD charge below the truth, a locked
ledger that admits, and a tampered or rolled-back ledger.
"""

from __future__ import annotations

import multiprocessing
import shutil
import sqlite3
import uuid
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction.gemini_vlm_ledger import (
    GeminiVlmBudgetExhaustedError,
    GeminiVlmCallLedger,
    GeminiVlmLedgerError,
    GeminiVlmReservation,
    GeminiVlmUnregisteredJobError,
    GeminiVlmUsdExhaustedError,
    GeminiVlmWindowExhaustedError,
)
from image_correction.gemini_vlm_manifest import parse_gemini_job_manifest
from image_correction.gemini_vlm_usd import GeminiUsdCall
from image_correction.paths import ProjectPaths
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.gemini_vlm_fixtures import (
    DECISION,
    LEDGER_PATH,
    MODE,
    Clock,
    build,
    digest,
    job_digest,
    reserve,
    usage,
    usd_call,
)

pytestmark = pytest.mark.usefixtures("no_network")

MICRO = Fraction(1, 1_000_000)
CALL_COST = Fraction(3000, 1_000_000)


def epoch(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> float:
    return datetime(year, month, day, hour, minute, tzinfo=UTC).timestamp()


def run(
    ledger: Any, reservation: GeminiVlmReservation, state: str = "succeeded", **receipt: Any
) -> None:
    """Dispatch (unless the call never left) and settle one reservation."""

    if state != "cancelled":
        ledger.dispatch(reservation)
    ledger.settle(reservation, state, receipt or None)


def fill(
    ledger: Any, count: int, *, first: int = 0, job: int | None = None
) -> list[GeminiVlmReservation]:
    return [reserve(ledger, first + index, job=job) for index in range(count)]


def raw_rows(root: Path, sql: str, *params: object) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(root / LEDGER_PATH)) as connection:
        return connection.execute(sql, params).fetchall()


# ----------------------------------------------------------------------------- caps, exactly


@pytest.mark.parametrize(
    ("changes", "expected", "same_job"),
    [
        ({"max_calls_per_job": 3}, GeminiVlmBudgetExhaustedError, True),
        (
            {
                "max_calls_per_job": 3,
                "max_calls_per_day": 3,
                "max_calls_per_key_per_day": 3,
                "stage_limits": {"concept_select": 3},
            },
            GeminiVlmBudgetExhaustedError,
            False,
        ),
        ({"stage_limits": {"concept_select": 3}}, GeminiVlmBudgetExhaustedError, False),
        ({"window.max_window_calls": 3}, GeminiVlmWindowExhaustedError, False),
    ],
    ids=["job", "day-and-key-day", "stage", "window"],
)
def test_boundary_equality_each_cap_admits_the_last_call_and_refuses_the_next(
    project_tmp: Path, changes: dict[str, Any], expected: type[Exception], same_job: bool
) -> None:
    ledger = build(project_tmp, **changes)

    admitted = [reserve(ledger, index, job=0 if same_job else index % 3) for index in range(3)]

    assert all(slot.created for slot in admitted)
    with pytest.raises(expected):
        reserve(ledger, 3, job=0)
    # The refused call left no row, no window count and no limit record behind.
    assert ledger.counts() == {"reserved": 3}
    assert ledger.call_limits("gemini-vlm:3") is None
    status = ledger.window_status()
    assert status is not None and status.used == 3


def test_a_cap_of_one_admits_exactly_one_and_a_cap_below_the_weight_admits_none(
    project_tmp: Path,
) -> None:
    one = build(project_tmp, **{"max_calls_per_job": 1})
    reserve(one, 0, job=0)
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(one, 1, job=0)

    # A call that may make two HTTP attempts weighs two in every call cap (decision 321(2)).
    heavy = build(project_tmp / "heavy", **{"max_calls_per_job": 3})
    reserve(heavy, 0, job=0, call=usd_call(attempts=2))
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(heavy, 1, job=0, call=usd_call(attempts=2))
    reserve(heavy, 2, job=0, call=usd_call(attempts=1))
    assert heavy.counts() == {"reserved": 2}


def test_unlimited_caps_admit_every_call_and_still_record_it_and_the_limit_in_force(
    project_tmp: Path,
) -> None:
    ledger = build(
        project_tmp,
        jobs=30,
        **{
            "max_calls_per_job": None,
            "max_calls_per_day": None,
            "max_calls_per_key_per_day": None,
            "stage_limits": {"concept_select": None},
            "window.max_window_calls": None,
            "usd.monthly_credit_usd": {"2033-05": None},
        },
    )

    for index in range(30):
        reserve(ledger, index, job=index % 3)

    assert ledger.counts() == {"reserved": 30}
    limits = ledger.call_limits("gemini-vlm:29")
    assert limits is not None
    assert [limits[key] for key in ("window", "job", "day", "key_day", "stage", "usd_credit")] == [
        "unlimited"
    ] * 6
    status = ledger.window_status()
    assert status is not None and status.used == 30 and status.limit_label == "unlimited"


def test_the_limits_in_force_are_stored_with_each_call(project_tmp: Path) -> None:
    ledger = build(
        project_tmp, **{"max_calls_per_job": 3, "usd.monthly_credit_usd": {"2033-05": 7.5}}
    )

    reserve(ledger, 0)

    limits = ledger.call_limits("gemini-vlm:0")
    assert limits is not None
    assert (limits["window"], limits["job"], limits["day"], limits["key_day"], limits["stage"]) == (
        "50",
        "3",
        "20",
        "20",
        "20",
    )
    assert limits["usd_credit"] != "unlimited" and len(limits["limits_sha256"]) == 64
    assert limits["manifest_sha256"] == ledger._manifest.sha256
    assert ledger.call_limits("never-reserved") is None
    with pytest.raises(GeminiVlmLedgerError):
        ledger.call_limits("bad id with spaces")


def test_the_rolling_day_forgets_a_call_exactly_when_its_window_has_passed(
    project_tmp: Path,
) -> None:
    clock = Clock()
    ledger = build(
        project_tmp,
        clock,
        **{
            "max_calls_per_job": 2,
            "max_calls_per_day": 2,
            "max_calls_per_key_per_day": 2,
            "stage_limits": {"concept_select": 2},
            "day_window_seconds": 100,
        },
    )
    reserve(ledger, 0)
    clock.now += 50
    reserve(ledger, 1)
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 2)

    clock.now += 50  # call 0 is now exactly one window old: the cutoff is exclusive
    reserve(ledger, 2)
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 3)

    clock.now += 49  # call 1 is still inside the window
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 3)
    clock.now += 1
    reserve(ledger, 3)


def test_the_per_job_cap_is_lifetime_not_rolling(project_tmp: Path) -> None:
    clock = Clock()
    ledger = build(project_tmp, clock, **{"max_calls_per_job": 2})
    fill(ledger, 2, job=0)

    clock.now += 10 * 86_400

    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 5, job=0)


# ----------------------------------------------------------------------------- stages and states


def test_a_stage_the_profile_does_not_enable_is_refused_and_counts_nothing(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)

    for stage in ("verification", "", "concept_select ", "CONCEPT_SELECT"):
        with pytest.raises(GeminiVlmLedgerError):
            reserve(ledger, 0, stage=stage)

    assert ledger.counts() == {} and ledger.window_status() is None


@pytest.mark.parametrize(
    ("states", "held"),
    [
        (["api_error", "api_error"], True),
        (["api_error"], False),
        (["succeeded", "succeeded"], False),
        (["cancelled", "cancelled"], False),
        (["ambiguous", "no_response"], False),
        (["reserved", "reserved"], True),
        (["dispatch_started", "api_error"], True),
    ],
)
def test_the_api_error_stop_counts_errors_and_calls_still_in_flight(
    project_tmp: Path, states: list[str], held: bool
) -> None:
    ledger = build(project_tmp, **{"max_api_errors": 2})
    for index, state in enumerate(states):
        slot = reserve(ledger, index)
        if state == "reserved":
            continue
        if state == "dispatch_started":
            ledger.dispatch(slot)
        else:
            run(ledger, slot, state)

    if held:
        with pytest.raises(GeminiVlmBudgetExhaustedError):
            reserve(ledger, 9)
    else:
        assert reserve(ledger, 9).created


def test_the_api_error_stop_lifts_when_the_errors_leave_the_rolling_day(project_tmp: Path) -> None:
    clock = Clock()
    ledger = build(project_tmp, clock, **{"max_api_errors": 1, "day_window_seconds": 100})
    run(ledger, reserve(ledger, 0), "api_error")
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 1)

    clock.now += 100

    assert reserve(ledger, 1).created


def test_an_api_error_costs_no_call_slot_and_no_usd(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"max_calls_per_job": 1, "max_api_errors": 5})
    run(ledger, reserve(ledger, 0, job=0), "api_error")

    reserve(ledger, 1, job=0)

    assert ledger.usd_status().month_spend == CALL_COST


def test_a_never_sent_call_frees_its_job_and_usd_but_a_dispatched_one_cannot_be_cancelled(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp, **{"max_calls_per_job": 1})
    never_sent = reserve(ledger, 0, job=0)
    ledger.settle(never_sent, "cancelled")
    assert ledger.usd_status().month_spend == 0

    sent = reserve(ledger, 1, job=0)
    ledger.dispatch(sent)
    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(sent, "cancelled")
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 2, job=0)
    assert ledger.counts() == {"cancelled": 1, "dispatch_started": 1}


def test_a_cancelled_call_does_not_count_in_the_window(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"window.max_window_calls": 1})
    ledger.settle(reserve(ledger, 0, job=0), "cancelled")

    reserve(ledger, 1, job=0)

    status = ledger.window_status()
    assert status is not None and status.used == 1
    with pytest.raises(GeminiVlmWindowExhaustedError):
        reserve(ledger, 2, job=0)


def test_settle_and_dispatch_follow_the_state_machine(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    slot = reserve(ledger, 0)

    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(slot, "no_response")  # never dispatched
    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(slot, "reserved")  # not a terminal state
    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(slot, "dispatch_started")
    ledger.dispatch(slot)
    with pytest.raises(GeminiVlmLedgerError):
        ledger.dispatch(slot)  # already dispatched
    ledger.settle(slot, "succeeded", usage(10, 5))
    ledger.settle(slot, "succeeded", usage(10, 5))  # an identical repeat is a no-op
    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(slot, "ambiguous", usage(10, 5))  # a terminal state never changes
    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(slot, "succeeded", usage(10, 6))  # nor does its receipt
    assert ledger.counts() == {"succeeded": 1}


def test_a_token_that_was_not_issued_settles_nothing(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    slot = reserve(ledger, 0)
    forged = GeminiVlmReservation(slot.call_id, slot.request_sha256, slot.stage, "f" * 32)
    other_call = GeminiVlmReservation(
        "gemini-vlm:99", slot.request_sha256, slot.stage, slot.commit_token
    )

    for bad in (forged, other_call):
        with pytest.raises(GeminiVlmLedgerError):
            ledger.dispatch(bad)
        with pytest.raises(GeminiVlmLedgerError):
            ledger.settle(bad, "cancelled")
    assert ledger.counts() == {"reserved": 1}


@pytest.mark.parametrize(
    "receipt",
    [
        {"unknown_key": 1},
        {"response_text": "leaked answer"},
        {"images": [1]},
        {"model_version": b"bytes"},
        {"prompt_tokens": -1},
        {"candidate_tokens": True},
        {"total_tokens": "12"},
        {"thought_tokens": 1.5},
        {"identity_verified": {"nested": True}},
    ],
)
def test_a_receipt_carries_only_closed_metadata_of_plain_types(
    project_tmp: Path, receipt: dict[str, Any]
) -> None:
    ledger = build(project_tmp)
    slot = reserve(ledger, 0)
    ledger.dispatch(slot)

    with pytest.raises(GeminiVlmLedgerError):
        ledger.settle(slot, "succeeded", receipt)

    assert ledger.counts() == {"dispatch_started": 1}


def test_a_receipt_of_the_closed_vocabulary_is_stored_without_prompt_or_answer(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    slot = reserve(ledger, 0)
    ledger.dispatch(slot)
    receipt = {
        **usage(100, 10),
        "provider_id": "gemini",
        "model_id": fx.MODEL,
        "model_version": fx.MODEL,
        "identity_verified": True,
        "response_sha256": digest("answer"),
        "finish_reason": "STOP",
        "images": 0,
    }

    ledger.settle(slot, "succeeded", receipt)

    stored = raw_rows(project_tmp, "SELECT receipt_json FROM gemini_vlm_reservations")[0][0]
    assert "answer" not in stored.replace(digest("answer"), "")
    assert fx.MODEL in stored


def test_the_ledger_stores_identifiers_and_digests_never_a_prompt_or_a_key(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0)

    dump = "".join(
        str(row)
        for name in ("gemini_vlm_reservations", "gemini_vlm_meta", "gemini_vlm_call_limits")
        for row in raw_rows(project_tmp, f"SELECT * FROM {name}")
    )

    assert ".secrets" not in dump and "api-key" not in dump
    assert ".secrets" not in repr(ledger) and "api-key" not in repr(ledger)


# ----------------------------------------------------------------------------- the registered jobs


def test_a_job_outside_the_pre_registered_list_is_refused_before_anything_is_counted(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp, jobs=2)

    unknown = digest("never registered")
    with pytest.raises(GeminiVlmUnregisteredJobError):
        ledger.reserve(
            "gemini-vlm:0",
            digest("x"),
            "concept_select",
            "job-x",
            job_mode=MODE,
            original_sha256=unknown,
            usd_call=usd_call(),
            role_cap=None,
        )
    with pytest.raises(GeminiVlmUnregisteredJobError):
        ledger.reserve(  # a registered digest under the other mode is another job
            "gemini-vlm:0",
            digest("x"),
            "concept_select",
            "job-0",
            job_mode="edit",
            original_sha256=job_digest(0),
            usd_call=usd_call(),
            role_cap=None,
        )
    with pytest.raises(GeminiVlmUnregisteredJobError):
        reserve(ledger, 7)  # job 7 is not among the two registered

    assert ledger.counts() == {} and ledger.window_status() is None


def test_an_unregistered_job_is_refused_even_when_a_cap_is_also_spent(project_tmp: Path) -> None:
    ledger = build(project_tmp, jobs=3, **{"window.max_window_calls": 1})
    reserve(ledger, 0, job=0)

    with pytest.raises(GeminiVlmUnregisteredJobError):
        reserve(ledger, 9)
    with pytest.raises(GeminiVlmWindowExhaustedError):
        reserve(ledger, 1, job=0)


def test_a_job_id_names_one_registered_job_so_it_cannot_dodge_its_cap_by_renaming(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp, **{"max_calls_per_job": 2})
    reserve(ledger, 0, job=0)

    # The same id for another registered job is a clash, not a fresh budget: the job is not
    # admitted under that id (the closed ``job_not_admitted`` at the provider).
    with pytest.raises(GeminiVlmUnregisteredJobError):
        ledger.reserve(
            "gemini-vlm:clash",
            digest("c"),
            "concept_select",
            "job-0",
            job_mode=MODE,
            original_sha256=job_digest(1),
            usd_call=usd_call(),
            role_cap=None,
        )
    # A new id for the SAME registered job still draws on that job's cap.
    ledger.reserve(
        "gemini-vlm:alias-1",
        digest("a1"),
        "concept_select",
        "alias-1",
        job_mode=MODE,
        original_sha256=job_digest(0),
        usd_call=usd_call(),
        role_cap=None,
    )
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        ledger.reserve(
            "gemini-vlm:alias-2",
            digest("a2"),
            "concept_select",
            "alias-2",
            job_mode=MODE,
            original_sha256=job_digest(0),
            usd_call=usd_call(),
            role_cap=None,
        )
    assert ledger.counts() == {"reserved": 2}


@pytest.mark.parametrize(
    "bad",
    [
        {"call_id": ""},
        {"call_id": "has space"},
        {"call_id": "x" * 257},
        {"call_id": None},
        {"request_sha256": "short"},
        {"request_sha256": "A" * 64},
        {"job_id": ""},
        {"job_id": "../escape"},
        {"original_sha256": "z" * 64},
        {"usd_call": None},
        {"usd_call": "not a call"},
    ],
)
def test_malformed_reservation_arguments_are_refused_before_any_row(
    project_tmp: Path, bad: dict[str, Any]
) -> None:
    ledger = build(project_tmp)
    arguments: dict[str, Any] = {
        "call_id": "gemini-vlm:0",
        "request_sha256": digest("r"),
        "stage": "concept_select",
        "job_id": "job-0",
        "job_mode": MODE,
        "original_sha256": job_digest(0),
        "usd_call": usd_call(),
        "role_cap": None,
        **bad,
    }
    call_id = arguments.pop("call_id")
    request_sha256 = arguments.pop("request_sha256")
    stage = arguments.pop("stage")
    job_id = arguments.pop("job_id")

    with pytest.raises(GeminiVlmLedgerError):
        ledger.reserve(call_id, request_sha256, stage, job_id, **arguments)

    assert ledger.counts() == {}


def test_a_call_for_another_model_than_the_profiles_is_refused(project_tmp: Path) -> None:
    ledger = build(project_tmp)

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 0, call=GeminiUsdCall("gemini-3.1-flash-lite-image", 10, 10, 0))

    assert ledger.counts() == {}


# ----------------------------------------------------------------------------- resume and crash


def test_a_resumed_call_id_names_the_stored_row_grants_nothing_and_is_never_counted_twice(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp, **{"max_calls_per_job": 1, "window.max_window_calls": 1})
    first = reserve(ledger, 0, job=0)

    again = reserve(ledger, 0, job=0)

    assert first.created and not again.created
    assert again.call_id == first.call_id and again.commit_token == ""
    assert ledger.counts() == {"reserved": 1}
    status = ledger.window_status()
    assert status is not None and status.used == 1
    assert ledger.usd_status().month_spend == CALL_COST
    # The repeat does not need room: the caps are spent and the row is still returned.
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 1, job=0)
    assert not reserve(ledger, 0, job=0).created


@pytest.mark.parametrize(
    "different",
    [
        {"job": 1},
        {"call": usd_call(input_tokens=999)},
        {"call": usd_call(output_tokens=499)},
        {"call": usd_call(thinking_tokens=0)},
        {"call": usd_call(attempts=2)},
    ],
)
def test_a_repeated_call_id_with_other_arguments_is_refused_not_merged(
    project_tmp: Path, different: dict[str, Any]
) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0, job=0)

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 0, **{"job": 0, **different})

    assert ledger.counts() == {"reserved": 1}


def test_a_repeated_call_id_with_another_request_digest_or_stage_is_refused(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    slot = reserve(ledger, 0, job=0)

    with pytest.raises(GeminiVlmLedgerError):
        ledger.reserve(
            slot.call_id,
            digest("other request"),
            "concept_select",
            "job-0",
            job_mode=MODE,
            original_sha256=job_digest(0),
            usd_call=usd_call(),
            role_cap=None,
        )
    with pytest.raises(GeminiVlmLedgerError):
        ledger.reserve(
            slot.call_id,
            slot.request_sha256,
            "concept_select",
            "job-0",
            job_mode="edit",
            original_sha256=job_digest(0),
            usd_call=usd_call(),
            role_cap=None,
        )


@pytest.mark.parametrize(
    "crash_after", ["reserve", "dispatch", "settle-api-error", "settle-succeeded"]
)
def test_every_crash_point_leaves_a_counted_row_that_a_new_process_still_charges(
    project_tmp: Path, crash_after: str
) -> None:
    clock = Clock()
    ledger = build(project_tmp, clock, **{"max_calls_per_job": 1, "max_api_errors": 9})
    slot = reserve(ledger, 0, job=0)
    if crash_after != "reserve":
        ledger.dispatch(slot)
    if crash_after == "settle-api-error":
        ledger.settle(slot, "api_error")
    if crash_after == "settle-succeeded":
        ledger.settle(slot, "succeeded", usage(10, 5))
    del ledger  # the process dies; only the file remains

    reopened = build(project_tmp, clock, **{"max_calls_per_job": 1, "max_api_errors": 9})

    expected = {
        "reserve": {"reserved": 1},
        "dispatch": {"dispatch_started": 1},
        "settle-api-error": {"api_error": 1},
        "settle-succeeded": {"succeeded": 1},
    }[crash_after]
    assert reopened.counts() == expected
    if crash_after == "settle-api-error":
        assert reserve(reopened, 1, job=0).created  # an error is not a spent job call
    else:
        with pytest.raises(GeminiVlmBudgetExhaustedError):
            reserve(reopened, 1, job=0)
    # A new process can name the crashed call but not take it over: what it sent is unknown here.
    if crash_after in {"reserve", "dispatch"}:
        resumed = reserve(reopened, 0, job=0)
        assert not resumed.created
        with pytest.raises(GeminiVlmLedgerError):
            reopened.dispatch(resumed)
        for state in ("ambiguous", "cancelled"):
            with pytest.raises(GeminiVlmLedgerError):
                reopened.settle(resumed, state, unsent_after_mark=True)
        assert reopened.counts() == expected


def test_an_ambiguous_call_stays_charged_at_its_worst_case_and_counted(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"max_calls_per_job": 1})
    run(ledger, reserve(ledger, 0, job=0), "ambiguous")

    assert ledger.usd_status().month_spend == CALL_COST
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 1, job=0)


# ----------------------------------------------------------------------------- USD


def test_usd_hard_cap_admits_up_to_the_credit_exactly_and_refuses_beyond(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"usd.monthly_credit_usd": {"2033-05": 0.009}})

    fill(ledger, 3)  # 3 * 0.003 == 0.009: equality is admitted
    with pytest.raises(GeminiVlmUsdExhaustedError) as refusal:
        reserve(ledger, 3)

    assert refusal.value.reason == "usd_hard_cap"
    assert isinstance(refusal.value, GeminiVlmBudgetExhaustedError)
    assert ledger.counts() == {"reserved": 3}
    assert ledger.usd_status().month_spend == 3 * CALL_COST


def test_a_credit_one_micro_dollar_short_refuses_the_last_call(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"usd.monthly_credit_usd": {"2033-05": 0.008999}})

    fill(ledger, 2)
    with pytest.raises(GeminiVlmUsdExhaustedError):
        reserve(ledger, 2)


def test_a_month_without_a_credit_row_refuses_every_call_and_a_null_month_is_unlimited(
    project_tmp: Path,
) -> None:
    clock = Clock(epoch(2033, 7, 2))
    absent = build(project_tmp / "absent", clock)
    with pytest.raises(GeminiVlmUsdExhaustedError) as refusal:
        reserve(absent, 0)
    assert refusal.value.reason == "usd_no_credit_for_month"
    assert absent.counts() == {}

    unlimited = build(project_tmp / "null", clock, **{"usd.monthly_credit_usd": {"2033-07": None}})
    fill(unlimited, 5)
    status = unlimited.usd_status()
    assert status.unlimited and status.month_spend == 5 * CALL_COST


def test_a_settled_call_is_charged_its_usage_and_frees_the_rest_of_its_reservation(
    project_tmp: Path,
) -> None:
    credit = {"usd.monthly_credit_usd": {"2033-05": 0.0062}}
    in_flight = build(project_tmp / "flight", **credit)
    fill(in_flight, 2)  # two reservations at their worst case: 0.006
    with pytest.raises(GeminiVlmUsdExhaustedError):
        reserve(in_flight, 2)

    settled = build(project_tmp / "settled", **credit)
    run(settled, reserve(settled, 0), "succeeded", **usage(100, 10))  # 100 * 1 + 10 * 2 = 120 micro
    assert settled.usd_status().month_spend == 120 * MICRO
    reserve(settled, 1)
    reserve(settled, 2)  # 0.00012 + 0.003 + 0.003 = 0.00612 <= 0.0062
    with pytest.raises(GeminiVlmUsdExhaustedError):
        reserve(settled, 3)


@pytest.mark.parametrize(
    "receipt",
    [
        {},
        usage(100, 10, cached=200),  # a cache above the prompt
        {**usage(100, 10), "total_tokens": 5},  # a total below its parts
        {"prompt_tokens": 100},  # no candidate count
        {"candidate_tokens": 10},  # no prompt count
    ],
    ids=["no-usage", "cache-above-prompt", "total-below-parts", "no-candidates", "no-prompt"],
)
def test_missing_usage_settles_at_the_worst_case(
    project_tmp: Path, receipt: dict[str, Any]
) -> None:
    ledger = build(project_tmp)
    run(ledger, reserve(ledger, 0), "succeeded", **receipt)

    assert ledger.usd_status().month_spend == CALL_COST


def test_usage_above_the_reservation_bound_is_charged_as_reported(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    run(
        ledger,
        reserve(ledger, 0, call=usd_call(input_tokens=10, output_tokens=5, thinking_tokens=0)),
        "succeeded",
        **usage(5000, 3000),
    )

    assert ledger.usd_status().month_spend == (5000 + 3000 * 2) * MICRO


def test_cached_tokens_are_charged_at_the_cached_price_and_thinking_as_output(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    run(ledger, reserve(ledger, 0), "succeeded", **usage(800, 100, thoughts=50, cached=200))

    assert ledger.usd_status().month_spend == 1000 * MICRO


def test_the_retry_reserve_of_a_settled_call_stays_charged(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    run(
        ledger,
        reserve(ledger, 0, call=usd_call(attempts=2)),
        "succeeded",
        **usage(800, 100, thoughts=50, cached=200),
    )

    assert ledger.usd_status().month_spend == 1000 * MICRO + CALL_COST


def test_pacing_holds_a_day_to_an_even_share_of_the_credit_left(project_tmp: Path) -> None:
    # 2033-05-18 leaves 14 days including today: 0.084 / 14 = 0.006 a day = two calls.
    ledger = build(
        project_tmp, **{"usd.pacing": "even_daily", "usd.monthly_credit_usd": {"2033-05": 0.084}}
    )

    fill(ledger, 2)
    with pytest.raises(GeminiVlmUsdExhaustedError) as refusal:
        reserve(ledger, 2)

    assert refusal.value.reason == "usd_daily_pacing"


@pytest.mark.parametrize(
    ("zone", "month"),
    [("UTC", "2033-05"), ("Asia/Tokyo", "2033-06"), ("America/Los_Angeles", "2033-05")],
)
def test_the_month_follows_the_profiles_time_zone_at_the_boundary(
    project_tmp: Path, zone: str, month: str
) -> None:
    clock = Clock(epoch(2033, 5, 31, 23, 30))
    ledger = build(
        project_tmp,
        clock,
        **{"usd.time_zone": zone, "usd.monthly_credit_usd": {"2033-05": 5.0, "2033-06": 6.0}},
    )

    assert ledger.usd_status().month == month
    assert reserve(ledger, 0).created


def test_a_time_zone_around_a_dst_change_still_prices_and_labels_the_month(
    project_tmp: Path,
) -> None:
    for instant in (
        epoch(2033, 3, 13, 6, 59),
        epoch(2033, 3, 13, 7, 1),
        epoch(2033, 11, 6, 5, 59),
        epoch(2033, 11, 6, 6, 1),
    ):
        root = project_tmp / str(instant)
        ledger = build(
            root,
            Clock(instant),
            **{
                "usd.time_zone": "America/New_York",
                "usd.pacing": "even_daily",
                "usd.monthly_credit_usd": {"2033-03": 3.0, "2033-11": 3.0},
            },
        )
        assert reserve(ledger, 0).created
        assert ledger.usd_status().month in {"2033-03", "2033-11"}


def test_an_unknown_time_zone_refuses_the_reservation_not_a_utc_fallback(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"usd.time_zone": "Nowhere/Land"})

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 0)

    assert ledger.counts() == {}


def test_a_price_row_the_ledger_cannot_find_refuses_instead_of_pricing_zero(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0)
    with closing(sqlite3.connect(project_tmp / LEDGER_PATH)) as connection:
        connection.execute("UPDATE gemini_vlm_reservations SET model_id='gemini-9.9-unpriced'")
        connection.commit()

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 1)
    with pytest.raises(GeminiVlmLedgerError):
        ledger.usd_status()


# --- the lock and tampering


def test_a_locked_ledger_refuses_the_reservation_and_admits_nothing(project_tmp: Path) -> None:
    ledger = build(project_tmp, **{"ledger.busy_timeout_ms": 1})
    reserve(ledger, 0)

    # Hold the lock through the ledger's own driver: POSIX file locks do not exclude a second
    # SQLite library (stdlib vs pysqlite3) inside one process, so a stdlib holder never blocks.
    with closing(ledger._sqlite.connect(project_tmp / LEDGER_PATH, isolation_level=None)) as holder:
        holder.execute("BEGIN IMMEDIATE")
        with pytest.raises(GeminiVlmLedgerError):
            reserve(ledger, 1)
        with pytest.raises(GeminiVlmLedgerError):
            ledger.counts()
        holder.execute("ROLLBACK")

    assert ledger.counts() == {"reserved": 1}
    assert reserve(ledger, 1).created


def test_a_ledger_whose_rows_name_an_unknown_state_or_stage_is_refused(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0)
    with closing(sqlite3.connect(project_tmp / LEDGER_PATH)) as connection:
        connection.execute("UPDATE gemini_vlm_reservations SET state='approved'")
        connection.commit()

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 1)


def test_a_reservation_without_its_window_row_is_refused(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0)
    with closing(sqlite3.connect(project_tmp / LEDGER_PATH)) as connection:
        connection.execute("DELETE FROM gemini_vlm_window_calls")
        connection.commit()

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 1)


@pytest.mark.parametrize(
    "tamper",
    [
        "UPDATE gemini_vlm_meta SET value='runs/other/ledger.sqlite3' WHERE key='ledger_path'",
        "UPDATE gemini_vlm_meta SET value='local' WHERE key='data_boundary'",
        "UPDATE gemini_vlm_meta SET value='2' WHERE key='schema_version'",
    ],
    ids=["ledger-path", "data-boundary", "schema-version"],
)
def test_a_ledger_pinned_to_another_path_boundary_or_schema_is_not_reopened(
    project_tmp: Path, tamper: str
) -> None:
    build(project_tmp)
    with closing(sqlite3.connect(project_tmp / LEDGER_PATH)) as connection:
        connection.execute(tamper)
        connection.commit()

    with pytest.raises(GeminiVlmLedgerError):
        build(project_tmp)


def test_a_ledger_replaced_by_another_file_is_refused(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0)
    path = project_tmp / LEDGER_PATH
    swap = path.with_name("swap.sqlite3")
    shutil.copyfile(path, swap)
    path.unlink()
    swap.rename(path)

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 1)


def test_an_older_copy_restored_over_the_ledger_is_refused_by_the_witness(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    path = project_tmp / LEDGER_PATH
    reserve(ledger, 0)
    backup = path.with_name("backup.sqlite3")
    shutil.copyfile(path, backup)
    reserve(ledger, 1)
    reserve(ledger, 2)
    del ledger
    shutil.copyfile(backup, path)  # two admissions vanish from the file

    restored = build(project_tmp)

    with pytest.raises(GeminiVlmLedgerError):
        reserve(restored, 3)
    assert restored.counts() == {"reserved": 1}


def test_a_second_ledger_file_beside_a_window_witness_cannot_reopen_the_window(
    project_tmp: Path,
) -> None:
    first = build(project_tmp)
    reserve(first, 0)
    assert (project_tmp / (LEDGER_PATH + f".arm-{DECISION}.witness")).exists()

    second = build(project_tmp, **{"ledger.path": "runs/gemini-vlm/second.sqlite3"})

    with pytest.raises(GeminiVlmLedgerError):
        reserve(second, 1)
    assert second.counts() == {}


def test_the_path_spellings_of_one_ledger_share_one_file_and_one_count(project_tmp: Path) -> None:
    forward = build(project_tmp, **{"ledger.path": "runs/gemini-vlm/call-ledger.sqlite3"})
    reserve(forward, 0)

    backslash = build(project_tmp, **{"ledger.path": "runs\\gemini-vlm\\call-ledger.sqlite3"})

    assert backslash.counts() == {"reserved": 1}
    assert not reserve(backslash, 0).created


# ----------------------------------------------------------------------------- manifest binding


def test_a_manifest_or_profile_that_does_not_match_the_pinned_digest_cannot_open_a_ledger(
    project_tmp: Path,
) -> None:
    settings, data = fx.bound(fx.with_changes({}), fx.registered_jobs(2))
    manifest = parse_gemini_job_manifest(data, settings)
    changed, _ = fx.bound(fx.with_changes({"max_calls_per_job": 3}), fx.registered_jobs(2))

    with pytest.raises(GeminiVlmLedgerError):
        GeminiVlmCallLedger(ProjectPaths(project_tmp), changed, manifest, clock=Clock())


def test_changing_the_window_limit_keeps_the_count_and_appends_to_the_history(
    project_tmp: Path,
) -> None:
    clock = Clock()
    first = build(project_tmp, clock, **{"window.max_window_calls": 2})
    fill(first, 2)
    with pytest.raises(GeminiVlmWindowExhaustedError):
        reserve(first, 2, job=0)

    widened = build(project_tmp, clock, **{"window.max_window_calls": 3})
    reserve(widened, 2, job=0)
    with pytest.raises(GeminiVlmWindowExhaustedError):
        reserve(widened, 3, job=0)

    history = widened.limit_history()
    assert [(row["event"], row["limit"], row["previous"]) for row in history] == [
        ("opened", "2", None),
        ("changed", "3", "2"),
    ]
    assert history[1]["used_calls"] == 2
    assert history[0]["manifest_sha256"] != history[1]["manifest_sha256"]
    assert widened.call_limits("gemini-vlm:2")["window"] == "3"  # type: ignore[index]
    assert widened.call_limits("gemini-vlm:0")["window"] == "2"  # type: ignore[index]


# ----------------------------------------------------------------------------- processes


@pytest.mark.parametrize(
    ("kind", "changes", "same_job"),
    [
        ("job", {"max_calls_per_job": 5}, True),
        (
            "day",
            {
                "max_calls_per_day": 5,
                "max_calls_per_key_per_day": 5,
                "stage_limits": {"concept_select": 5},
            },
            False,
        ),
        ("stage", {"stage_limits": {"concept_select": 5}}, False),
        ("window", {"window.max_window_calls": 5}, False),
        ("usd", {"usd.monthly_credit_usd": {"2033-05": 0.015, "2033-06": 1.0}}, False),
    ],
)
def test_two_processes_never_exceed_a_cap(
    project_tmp: Path, kind: str, changes: dict[str, Any], same_job: bool
) -> None:
    del kind
    attempts = 7
    build(project_tmp, jobs=2 * attempts, **changes)  # created once, then raced

    with ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        futures = [
            pool.submit(fx.race_worker, str(project_tmp), worker, attempts, same_job, changes)
            for worker in range(2)
        ]
        admitted = [future.result(timeout=240) for future in futures]

    assert sum(admitted) == 5
    final = build(project_tmp, jobs=2 * attempts, **changes)
    assert final.counts() == {"reserved": 5}
    status = final.window_status()
    assert status is not None and status.used == 5


# ----------------------------------------------------------------------------- the oracle

JOBS, JOB_CAP, DAY_CAP, STAGE_CAP, WINDOW_CAP, ERROR_STOP = 4, 2, 5, 4, 6, 2
SPEND = {"reserved", "dispatch_started", "succeeded", "ambiguous"}
HELD = {"reserved", "dispatch_started", "api_error"}
ENDS = ["succeeded", "api_error", "ambiguous", "no_response", "cancelled"]


@dataclass
class Model:
    """Plain-Python mirror of the admission rules; the ledger must agree on every step."""

    calls: list[list[Any]] = field(default_factory=list)  # [job, state]

    def admits(self, job: int) -> bool:
        spent = [state for _, state in self.calls if state in SPEND]
        return (
            sum(1 for j, state in self.calls if j == job and state in SPEND) + 1 <= JOB_CAP
            and len(spent) + 1 <= DAY_CAP
            and len(spent) + 1 <= STAGE_CAP
            and sum(1 for _, state in self.calls if state in HELD) < ERROR_STOP
            and sum(1 for _, state in self.calls if state != "cancelled") + 1 <= WINDOW_CAP
        )


operations = st.lists(
    st.one_of(
        st.tuples(st.just("reserve"), st.integers(0, JOBS - 1)),
        st.tuples(st.just("end"), st.integers(0, 20), st.sampled_from(ENDS)),
        st.tuples(st.just("dispatch"), st.integers(0, 20)),
        st.tuples(st.just("reopen")),
    ),
    max_size=24,
)


@hypothesis_settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(operations)
def test_property_the_ledger_agrees_with_the_plain_model_on_every_reserve_settle_and_crash(
    project_tmp: Path, steps: list[tuple[Any, ...]]
) -> None:
    root = project_tmp / uuid.uuid4().hex
    changes: dict[str, Any] = {
        "max_calls_per_job": JOB_CAP,
        "max_calls_per_day": DAY_CAP,
        "max_calls_per_key_per_day": DAY_CAP,
        "stage_limits": {"concept_select": STAGE_CAP},
        "window.max_window_calls": WINDOW_CAP,
        "max_api_errors": ERROR_STOP,
        "usd.monthly_credit_usd": {"2033-05": None},
    }
    clock = Clock()
    ledger = build(root, clock, jobs=JOBS, **changes)
    model = Model()
    slots: list[GeminiVlmReservation] = []

    for step in steps:
        if step[0] == "reserve":
            job = step[1]
            expected = model.admits(job)
            try:
                # One call id per admitted call, so a refusal never burns an id.
                slot = reserve(ledger, len(model.calls), job=job)
            except GeminiVlmBudgetExhaustedError:
                assert not expected
                continue
            assert expected and slot.created
            model.calls.append([job, "reserved"])
            slots.append(slot)
        elif step[0] == "dispatch" and slots:
            position = step[1] % len(slots)
            if model.calls[position][1] == "reserved":
                ledger.dispatch(slots[position])
                model.calls[position][1] = "dispatch_started"
            else:
                with pytest.raises(GeminiVlmLedgerError):
                    ledger.dispatch(slots[position])
        elif step[0] == "end" and slots:
            position, state = step[1] % len(slots), step[2]
            current = model.calls[position][1]
            if current not in {"reserved", "dispatch_started"}:
                continue
            if state == "cancelled":
                if current == "reserved":
                    ledger.settle(slots[position], "cancelled")
                    model.calls[position][1] = "cancelled"
                else:
                    with pytest.raises(GeminiVlmLedgerError):
                        ledger.settle(slots[position], "cancelled")
                continue
            if current == "reserved":
                if state == "no_response":
                    with pytest.raises(GeminiVlmLedgerError):
                        ledger.settle(slots[position], state)
                    continue
                ledger.dispatch(slots[position])
            ledger.settle(slots[position], state)
            model.calls[position][1] = state
        elif step[0] == "reopen":
            ledger = build(root, clock, jobs=JOBS, **changes)

    counts: dict[str, int] = {}
    for _, state in model.calls:
        counts[state] = counts.get(state, 0) + 1
    assert ledger.counts() == counts


# ----------------------------------------------------------------------------- the role cap


def test_the_role_cap_admits_exactly_cap_spend_calls_of_the_job_and_stage(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)

    for index in range(2):
        reserve(ledger, index, job=0, role_cap=2)
    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 2, job=0, role_cap=2)
    reserve(ledger, 3, job=1, role_cap=2)  # another job has its own role count

    assert ledger.counts() == {"reserved": 3}
    assert ledger.call_limits("gemini-vlm:0")["role"] == "2"


def test_a_role_cap_of_zero_refuses_and_none_leaves_only_the_job_cap(project_tmp: Path) -> None:
    ledger = build(project_tmp)

    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 0, role_cap=0)
    for index in range(4):  # the profile's job cap
        reserve(ledger, index, job=5, role_cap=None)

    assert ledger.counts() == {"reserved": 4}
    assert ledger.call_limits("gemini-vlm:0")["role"] == "unlimited"


def test_a_cancelled_reservation_gives_its_role_slot_back_a_spent_call_does_not(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    first = reserve(ledger, 0, job=0, role_cap=1)
    ledger.settle(first, "cancelled")

    second = reserve(ledger, 1, job=0, role_cap=1)
    run(ledger, second)

    with pytest.raises(GeminiVlmBudgetExhaustedError):
        reserve(ledger, 2, job=0, role_cap=1)


@pytest.mark.parametrize("role_cap", [-1, True, 1.0, "2"])
def test_an_invalid_role_cap_is_refused_before_anything_is_counted(
    project_tmp: Path, role_cap: Any
) -> None:
    ledger = build(project_tmp)

    with pytest.raises(GeminiVlmLedgerError):
        reserve(ledger, 0, role_cap=role_cap)

    assert ledger.counts() == {}


def test_job_calls_counts_every_row_of_the_job_whatever_its_state(project_tmp: Path) -> None:
    ledger = build(project_tmp)
    assert ledger.job_calls("job-0") == 0

    cancelled = reserve(ledger, 0, job=0)
    ledger.settle(cancelled, "cancelled")
    reserve(ledger, 1, job=0)
    reserve(ledger, 2, job=1)

    assert ledger.job_calls("job-0") == 2 and ledger.job_calls("job-1") == 1
    assert ledger.job_calls("job-2") == 0
    with pytest.raises(GeminiVlmLedgerError):
        ledger.job_calls("bad id")


def test_stage_calls_under_counts_a_job_family_of_one_stage_and_skips_cancelled_rows(
    project_tmp: Path,
) -> None:
    ledger = build(project_tmp)
    reserve(ledger, 0, job=1)
    reserve(ledger, 1, job=1)
    never_sent = reserve(ledger, 2, job=2)
    ledger.settle(never_sent, "cancelled")
    reserve(ledger, 3, job=12)

    assert ledger.stage_calls_under("job-", stage="concept_select") == 3  # the void row is out
    assert ledger.stage_calls_under("job-1", stage="concept_select") == 3  # job-1 and job-12
    assert ledger.stage_calls_under("job-12", stage="concept_select") == 1
    assert ledger.stage_calls_under("job-2", stage="concept_select") == 0  # its only row is void
    assert ledger.stage_calls_under("other-", stage="concept_select") == 0
    assert ledger.stage_calls_under("job-", stage="sam_concept") == 0


@pytest.mark.parametrize(("prefix", "stage"), [("", "sam_concept"), ("bad id", "sam_concept")])
def test_stage_calls_under_refuses_a_malformed_prefix_and_an_unknown_stage(
    project_tmp: Path, prefix: str, stage: str
) -> None:
    ledger = build(project_tmp)

    with pytest.raises(GeminiVlmLedgerError):
        ledger.stage_calls_under(prefix, stage=stage)
    with pytest.raises(GeminiVlmLedgerError):
        ledger.stage_calls_under("job-", stage="not_a_stage")
