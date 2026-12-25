"""Decisions 1087, 1088: a labelled, capped share of a named Claude window for typed prompts.

CPU only, synthetic ledgers under ``tmp_path``; the live round ledger is never opened. Transport,
controller and manifest doubles are labelled where they are defined.

Fail-closed invariant under test: a call through a profile with ``claude.ledger.window_share`` is
admitted only if, in the transaction that writes its reservation, the attempts already tagged with
the share (every state but ``cancelled``) plus its own stay within the share's cap and every limit
of the window admits it too. The tag comes from the ledger's own settings. An unregistered prompt is
admitted only by the named primary grant's own manifest under ``admit_in_share``.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import multiprocessing
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_arm_manifest import (
    PrimaryJobAdmission,
    admit_primary_job,
    named_primary_manifest_limits,
)
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeNamedSamAdmission,
    ClaudeWindowShareExhaustedError,
    claude_window_budget_hash,
    read_capacity_snapshot,
    read_ledger_share_calls,
    read_ledger_state_counts,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_escalation import ClaudePrimaryRewriteClient
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    ClaudeSettings,
)
from image_correction.config import RuntimeSettings
from image_correction.generation_verifier_route import REFUSAL_NAMED_JOB_NOT_REGISTERED
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_providers import ClaudeVlmProvider, ProviderRequest
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import USD_CALL, paths
from tests.unit.route_a_doubles import controller_for, same
from tests.unit.test_claude_primary_rewrite_755 import (
    ORIGINAL_SHA,
    FakeController,
    FakeManifest,
    image,
)
from tests.unit.test_claude_window_escalation import DIGEST
from tests.unit.test_named_generation_verifier import (
    claude_reply,
    raw_profile,
    request_of,
    session,
    setup,
)
from tests.unit.test_named_primary_window_755 import NEW, REWRITE, VERIFY, book, r6e_raw, settle
from tests.unit.test_named_reference_verify_755 import VerifierController, verifier
from tests.unit.test_named_route_a import _document as route_a_document
from tests.unit.window_share_support import GRANT, SHARE, opened, race, shared

pytestmark = pytest.mark.usefixtures("no_network")

UNREGISTERED = hashlib.sha256(b"a prompt no manifest lists").hexdigest()
TABLES = {"claude_call_shares", "claude_share_limits"}
OPENED = datetime.now(UTC)  # one grant window for every OCR call of the run


def file_of(root: Path) -> Path:
    return root / "runs" / f"{NEW}.sqlite3"


def query(root: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(file_of(root))) as connection:
        return connection.execute(sql).fetchall()


def tables(root: Path) -> set[str]:
    return {row[0] for row in query(root, "SELECT name FROM sqlite_master WHERE type='table'")}


def ocr_grant(calls: int = 5) -> Any:
    """Labelled double of an ``OcrCloudReaderSettings`` grant: the fields the ledger reads."""

    return SimpleNamespace(
        authorize_ocr_verification=True,
        claude_usd=SimpleNamespace(role="ocr_cloud"),
        expected_upstream_model=USD_CALL.model_id,
        max_output_tokens=USD_CALL.max_output_tokens,
        window_id="ocr-window",
        window_start=OPENED - timedelta(days=1),
        window_end=OPENED + timedelta(days=1),
        max_calls=calls,
    )


def reserve_ocr(config: ClaudeSettings, ledger: ClaudeCallLedger, call_id: str) -> Any:
    return ledger.reserve_ocr(call_id, DIGEST, ocr_grant(), config.escalation.budget.usd, USD_CALL)


# Configuration: the two keys, the edit quote, their overrides and refusals.


def test_the_share_and_the_policy_are_profile_values() -> None:
    config = ClaudeSettings.model_validate(shared(r6e_raw(), 7, share_id="other_share"))
    share = config.ledger.window_share
    assert share is not None and (share.share_id, share.max_calls) == ("other_share", 7)
    assert config.unregistered_share_id == "other_share"
    refusing = ClaudeSettings.model_validate(shared(r6e_raw(), policy="refuse"))
    assert refusing.ledger.window_share is not None and refusing.unregistered_share_id is None


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {"share_id": SHARE},
        {"max_calls": 5},
        {"share_id": SHARE, "max_calls": 5, "extra": 1},
        {"share_id": SHARE, "max_calls": None},
        *({"share_id": SHARE, "max_calls": bad} for bad in (0, -1, True, 5.0, "5", 286)),
        *(
            {"share_id": bad, "max_calls": 5}
            for bad in ("", "ab", "Web-UI", " webui", "webui ", "webui\n", chr(0xFF57) + "ebui", 7)
        ),
    ],
)
def test_an_invalid_share_is_refused(value: object) -> None:
    raw = shared(r6e_raw())
    raw["ledger"]["window_share"] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_a_share_may_be_the_whole_window_but_never_more() -> None:
    config = ClaudeSettings.model_validate(shared(r6e_raw(), 285))
    assert config.ledger.window_share is not None


def test_a_share_needs_a_named_window() -> None:
    raw = shared(r6e_raw(), policy="refuse")
    del raw["ledger"]["named_escalation_role_limits"]
    del raw["escalation"][GRANT]
    with pytest.raises(ValidationError, match="window_share needs a named window"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("value", [None, "", "admit", "ADMIT_IN_SHARE", "refuse ", True, "missing"])
def test_the_policy_is_required_and_closed(value: object) -> None:
    raw = shared(r6e_raw())
    if value == "missing":
        del raw["escalation"][GRANT]["unregistered_prompts"]
    else:
        raw["escalation"][GRANT]["unregistered_prompts"] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_admit_in_share_without_a_share_is_refused() -> None:
    raw = shared(r6e_raw())
    del raw["ledger"]["window_share"]
    with pytest.raises(ValidationError, match=r"requires claude\.ledger\.window_share"):
        ClaudeSettings.model_validate(raw)


def test_the_edit_quote_counts_the_audit_calls_of_the_profile() -> None:
    raw = raw_profile()["claude"]
    raw["roles"]["audit"]["enabled"] = True
    raw["ledger"]["role_limits"]["audit"] = 4
    raw["ledger"]["max_successful_calls"] += 4
    changed = shared(raw, 30)
    changed["escalation"][GRANT]["edit_call_demand"]["audit"] = 2
    named = ClaudeSettings.model_validate(changed).escalation.named_primary_roles
    assert named is not None and named.edit_call_demand is not None
    calls = named.edit_call_demand.calls()
    assert calls["evaluation", "audit"] == 2 and calls["escalation", REWRITE] == 1
    # An enabled role quoted at 0 would show the user too few calls.
    changed["escalation"][GRANT]["edit_call_demand"]["audit"] = 0
    with pytest.raises(ValidationError, match="audit is 0 while"):
        ClaudeSettings.model_validate(changed)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"audit": 1}, "does not enable"),
        ({CLAUDE_CONCEPT_SELECT_ROLE: 1}, "does not enable"),
        ({REWRITE: 41}, "exceeds the role's ceiling"),
        ({REWRITE: 6, VERIFY: 5}, "calls of one job"),
        ({REWRITE: -1}, "greater than or equal to 0"),
        ({REWRITE: True}, "valid integer"),
        ({"unknown": 1}, "Extra inputs|declare every setting"),
    ],
)
def test_an_invalid_edit_quote_is_refused(change: dict[str, Any], message: str) -> None:
    raw = shared(r6e_raw(), 100)
    raw["escalation"][GRANT]["edit_call_demand"].update(change)
    with pytest.raises(ValidationError, match=message):
        ClaudeSettings.model_validate(raw)


def test_every_role_of_the_edit_quote_is_required_and_checked() -> None:
    """``ClaudeNamedEditCallDemand``: no role may be left out or quoted above its ceiling."""

    raw = shared(r6e_raw(), 100)
    names = (
        "planner",
        "audit",
        "verification",
        "reader",
        "prompt_enhancement_primary",
        "reference_verify_primary",
        "concept_select_primary",
    )
    quote = raw["escalation"][GRANT]["edit_call_demand"]
    assert set(names) == set(quote)
    for name in names:
        missing = copy.deepcopy(raw)
        del missing["escalation"][GRANT]["edit_call_demand"][name]
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(missing)
        above = copy.deepcopy(raw)
        above["escalation"][GRANT]["edit_call_demand"][name] = 286
        with pytest.raises(ValidationError, match=rf"edit_call_demand\.{name}"):
            ClaudeSettings.model_validate(above)


def test_the_edit_quote_must_fit_the_share_and_is_required_with_the_policy() -> None:
    raw = shared(r6e_raw())
    total = sum(raw["escalation"][GRANT]["edit_call_demand"].values())
    raw["ledger"]["window_share"]["max_calls"] = total
    ClaudeSettings.model_validate(raw)
    raw["ledger"]["window_share"]["max_calls"] = total - 1
    with pytest.raises(ValidationError, match="its share"):
        ClaudeSettings.model_validate(raw)
    for missing in (None, "absent"):
        changed = shared(r6e_raw())
        changed["escalation"][GRANT]["edit_call_demand"] = missing
        if missing == "absent":
            del changed["escalation"][GRANT]["edit_call_demand"]
        with pytest.raises(ValidationError, match="edit_call_demand"):
            ClaudeSettings.model_validate(changed)


def test_the_window_identity_and_the_manifest_limits_ignore_the_share() -> None:
    plain = ClaudeSettings.model_validate(r6e_raw())
    for calls in (5, 120):
        config = ClaudeSettings.model_validate(shared(r6e_raw(), calls))
        assert claude_window_budget_hash(config.ledger) == claude_window_budget_hash(plain.ledger)
        assert named_primary_manifest_limits(config) == named_primary_manifest_limits(plain)
    assert "window_share" not in plain.ledger.model_dump()
    dumped = plain.escalation.model_dump()[GRANT]
    assert "edit_call_demand" not in dumped and dumped["unregistered_prompts"] == "refuse"


# The ledger: tag, cap, failure rule, migration, crash and concurrency.


def test_all_three_reserve_paths_are_tagged_and_share_one_cap(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), 5, policy="refuse"))
    book(config, ledger, "p-0", "planner")
    book(config, ledger, "r-0", "reader")
    book(config, ledger, "w-0", REWRITE)
    book(config, ledger, "v-0", VERIFY)
    reserve_ocr(config, ledger, "o-0")
    expected = dict.fromkeys(("p-0", "r-0", "w-0", "v-0", "o-0"), SHARE)
    assert read_ledger_share_calls(file_of(tmp_path), config.ledger) == expected

    with pytest.raises(ClaudeWindowShareExhaustedError):
        book(config, ledger, "p-1", "planner")
    with pytest.raises(ClaudeWindowShareExhaustedError):
        book(config, ledger, "w-1", REWRITE, job="job-2")
    with pytest.raises(ClaudeWindowShareExhaustedError):
        reserve_ocr(config, ledger, "o-1")
    # A refused call leaves no row anywhere, its OCR grant included.
    assert read_ledger_share_calls(file_of(tmp_path), config.ledger) == expected
    assert query(tmp_path, "SELECT COUNT(*) FROM claude_call_reservations") == [(5,)]
    assert query(tmp_path, "SELECT used FROM ocr_windows") == [(1,)]


@pytest.mark.parametrize("state", ["succeeded", "ambiguous", "api_error", "no_response"])
def test_only_a_cancelled_call_frees_its_share(tmp_path: Path, state: Any) -> None:
    raw = shared(r6e_raw(), 4)
    raw["ledger"]["max_api_errors"] = 9
    raw["escalation"]["budget"]["max_api_errors"] = 9
    config, ledger = opened(tmp_path, raw)
    for index in range(4):
        settle(ledger, book(config, ledger, f"w-{index}", REWRITE, job=f"j{index}"), REWRITE, state)
    with pytest.raises(ClaudeWindowShareExhaustedError):
        book(config, ledger, "p-0", "planner")


def test_a_cancelled_call_frees_its_share(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), 4))
    for index in range(6):
        ledger.settle(book(config, ledger, f"p-{index}", "planner"), "cancelled")
    for index in range(4):
        book(config, ledger, f"q-{index}", "planner")
    with pytest.raises(ClaudeWindowShareExhaustedError):
        book(config, ledger, "q-4", "planner")


def test_the_share_counts_every_admitted_attempt(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), 5))
    usd = config.escalation.budget.usd
    ledger.reserve("p-0", DIGEST, "planner", usd, replace(USD_CALL, attempts=3))
    with pytest.raises(ClaudeWindowShareExhaustedError):
        ledger.reserve("p-1", DIGEST, "planner", usd, replace(USD_CALL, attempts=3))
    ledger.reserve("p-2", DIGEST, "planner", usd, replace(USD_CALL, attempts=2))
    share = read_capacity_snapshot(paths(tmp_path), config.ledger).share
    assert share is not None and (share.used, share.remaining) == (5, 0)


def test_share_and_round_calls_never_pass_the_window(tmp_path: Path) -> None:
    raw = r6e_raw(total=6, planner=3, reader=3, rewrite=0, verify=0, granted=(REWRITE,))
    raw["ledger"]["named_escalation_role_limits"].update(role_ceilings_partition=False)
    raw["ledger"]["named_escalation_role_limits"][REWRITE] = 1
    config, round_ledger = opened(tmp_path, raw)
    share_config, share_ledger = opened(tmp_path, shared(raw, 5))
    for index in range(3):
        book(config, round_ledger, f"p-{index}", "planner")
    # The role ceiling and then the window total refuse, although the share still has room.
    with pytest.raises(ClaudeBudgetExhaustedError) as role_full:
        book(share_config, share_ledger, "s-p", "planner")
    for index in range(3):
        book(share_config, share_ledger, f"s-{index}", "reader")
    with pytest.raises(ClaudeBudgetExhaustedError) as window_full:
        book(share_config, share_ledger, "s-w", REWRITE)
    for refusal in (role_full, window_full):
        assert not isinstance(refusal.value, ClaudeWindowShareExhaustedError)
    snapshot = read_capacity_snapshot(paths(tmp_path), share_config.ledger)
    assert (snapshot.used, snapshot.window_remaining, snapshot.share_remaining) == (6, 0, 2)


def test_a_round_profile_never_alters_an_existing_ledger(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, r6e_raw())
    settle(ledger, book(config, ledger, "round-0", "planner"), "planner")
    assert not tables(tmp_path) & TABLES
    assert read_ledger_share_calls(file_of(tmp_path), config.ledger) == {}

    # Opening, reading and previewing through a share profile does not write the tables either.
    share_config, share_ledger = opened(tmp_path, shared(r6e_raw(), 4))
    before = query(tmp_path, "SELECT * FROM claude_ledger_meta")
    snapshot = read_capacity_snapshot(paths(tmp_path), share_config.ledger)
    assert (snapshot.used, snapshot.share_remaining) == (1, 4)
    assert share_ledger.named_role_remaining(REWRITE) == 4
    assert share_ledger.share_limit_history() == []
    assert not tables(tmp_path) & TABLES

    # The first share call extends the file; the round profile keeps working on it, untagged.
    book(share_config, share_ledger, "typed-0", "planner")
    assert tables(tmp_path) >= TABLES
    assert query(tmp_path, "SELECT * FROM claude_ledger_meta") == before
    book(config, ledger, "round-1", "planner")
    reopened, again = opened(tmp_path, r6e_raw())
    book(reopened, again, "round-2", "planner")
    assert read_ledger_share_calls(file_of(tmp_path), config.ledger) == {"typed-0": SHARE}


def test_a_round_report_can_leave_out_the_share(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, r6e_raw())
    share_config, share_ledger = opened(tmp_path, shared(r6e_raw(), 4))
    path = file_of(tmp_path)
    settle(ledger, book(config, ledger, "round-0", "planner"), "planner")
    assert read_ledger_state_counts(path, config.ledger, exclude_shares=True) == {
        ("planner", "succeeded"): 1
    }
    settle(share_ledger, book(share_config, share_ledger, "typed-0", "planner"), "planner")
    book(share_config, share_ledger, "typed-1", "reader")
    assert read_ledger_state_counts(path, config.ledger) == {
        ("planner", "succeeded"): 2,
        ("reader", "reserved"): 1,
    }
    assert read_ledger_state_counts(path, config.ledger, exclude_shares=True) == {
        ("planner", "succeeded"): 1
    }
    assert read_ledger_share_calls(tmp_path / "absent.sqlite3", config.ledger) == {}


def test_a_crash_before_the_commit_leaves_neither_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), 4))

    def crash(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("stopped after the share row")

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "_record_admission", crash)
        with pytest.raises(RuntimeError, match="stopped"):
            book(config, ledger, "p-0", "planner")
    assert not tables(tmp_path) & TABLES
    assert query(tmp_path, "SELECT * FROM claude_call_reservations") == []
    book(config, ledger, "p-0", "planner")
    assert read_ledger_share_calls(file_of(tmp_path), config.ledger) == {"p-0": SHARE}


def test_an_altered_share_row_refuses(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), 4))
    book(config, ledger, "p-0", "planner")
    with closing(sqlite3.connect(file_of(tmp_path))) as connection:
        connection.execute("UPDATE claude_call_shares SET call_id='gone'")
        connection.commit()
    with pytest.raises(ClaudeLedgerError) as refusal:
        book(config, ledger, "p-1", "planner")
    assert not isinstance(refusal.value, ClaudeBudgetExhaustedError)


def test_every_cap_change_is_recorded_and_a_lower_cap_refuses(tmp_path: Path) -> None:
    for cap, name in ((4, "a"), (4, "b"), (6, "c")):
        config, ledger = opened(tmp_path, shared(r6e_raw(), cap))
        book(config, ledger, name, "planner")
    lowered, small = opened(tmp_path, shared(r6e_raw(), 4))
    book(lowered, small, "d", "planner")
    with pytest.raises(ClaudeWindowShareExhaustedError):
        book(lowered, small, "e", "planner")
    history = small.share_limit_history()
    assert [(r["event"], r["max_calls"], r["previous"], r["used_calls"]) for r in history] == [
        ("opened", 4, None, 0),
        ("changed", 6, 4, 2),
        ("changed", 4, 6, 3),
    ]
    assert all(isinstance(row["changed_at"], float) for row in history)
    _, plain = opened(tmp_path, r6e_raw())
    with pytest.raises(ClaudeLedgerError):
        plain.share_limit_history()


def test_two_shares_of_one_window_are_counted_apart(tmp_path: Path) -> None:
    first, first_ledger = opened(tmp_path, shared(r6e_raw(), 4))
    second, second_ledger = opened(tmp_path, shared(r6e_raw(), 4, share_id="second"))
    for index in range(4):
        book(first, first_ledger, f"a-{index}", "planner")
    book(second, second_ledger, "b-0", "planner")
    snapshot = read_capacity_snapshot(paths(tmp_path), second.ledger)
    assert (snapshot.used, snapshot.share_remaining) == (5, 3)


@pytest.mark.parametrize("claim", ["second", "", SHARE.upper()])
def test_a_caller_cannot_name_another_share(tmp_path: Path, claim: str) -> None:
    plain, plain_ledger = opened(tmp_path, r6e_raw())
    config, ledger = opened(tmp_path, shared(r6e_raw(), 4))
    for settings, store, share_id in (
        (config, ledger, claim),
        (plain, plain_ledger, claim),
        (plain, plain_ledger, SHARE),
    ):
        grant = ClaudeNamedSamAdmission(
            "job-1", claude_window_budget_hash(settings.ledger), DIGEST, share_id
        )
        with pytest.raises(ClaudeLedgerError):
            store.reserve_escalation(
                "w-0",
                DIGEST,
                REWRITE,
                "job-1",
                settings.escalation.budget,
                USD_CALL,
                role_cap=1,
                named_sam=grant,
            )
    assert query(tmp_path, "SELECT * FROM claude_call_reservations") == []


def test_a_client_and_its_ledger_must_declare_one_share(tmp_path: Path) -> None:
    plain, plain_ledger = opened(tmp_path, r6e_raw())
    config, ledger = opened(tmp_path, shared(r6e_raw(), 4))
    ledger.require_matching_named_window(config.ledger)
    other = ClaudeSettings.model_validate(shared(r6e_raw(), 5))
    for store, settings in ((ledger, plain), (plain_ledger, config), (ledger, other)):
        with pytest.raises(ClaudeLedgerError):
            store.require_matching_named_window(settings.ledger)
        with pytest.raises((ClaudeLedgerError, ClaudeSetupError)):
            ClaudeStageClient(
                paths(tmp_path),
                settings,
                store,
                SimpleNamespace(),  # type: ignore[arg-type]
                allow_cloud=True,
            )


def test_a_preview_never_shows_more_room_than_the_share(tmp_path: Path) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), 4))
    budget = config.escalation.budget
    ledger.require_named_rewrite_capacity(budget, "job-1", USD_CALL, 4, 10)
    book(config, ledger, "p-0", "planner")
    assert ledger.named_role_remaining(REWRITE) == 3
    ledger.require_named_rewrite_capacity(budget, "job-1", USD_CALL, 3, 10)
    with pytest.raises(ClaudeBudgetExhaustedError):
        ledger.require_named_rewrite_capacity(budget, "job-1", USD_CALL, 4, 10)


def test_the_snapshot_reads_share_window_and_smallest_role_without_reserving(
    tmp_path: Path,
) -> None:
    raw = r6e_raw(total=20, planner=8, reader=6, rewrite=3, verify=3)
    config = ClaudeSettings.model_validate(shared(raw, 9))
    absent = read_capacity_snapshot(paths(tmp_path), config.ledger)
    assert (absent.window_remaining, absent.share_remaining) == (20, 9)
    assert not file_of(tmp_path).exists()

    plain, round_ledger = opened(tmp_path, raw)
    _, ledger = opened(tmp_path, shared(raw, 9))
    for index in range(2):
        book(plain, round_ledger, f"r-{index}", REWRITE, job=f"j{index}")
    book(config, ledger, "v-0", VERIFY)
    snapshot = read_capacity_snapshot(paths(tmp_path), config.ledger)
    assert snapshot.share is not None and snapshot.share.share_id == SHARE
    assert (snapshot.window_remaining, snapshot.share_remaining) == (17, 8)
    # Roles with a ceiling of 0 (audit, verification, concept selection) are not the smallest.
    assert snapshot.smallest_role_remaining == (("escalation", REWRITE), 1)
    round_view = read_capacity_snapshot(paths(tmp_path), plain.ledger)
    assert round_view.share is None and round_view.share_remaining is None
    assert len(query(tmp_path, "SELECT * FROM claude_call_reservations")) == 3


@pytest.mark.parametrize(("second_is_shared", "total"), [(True, 7), (False, 12)])
def test_two_processes_never_pass_the_share_or_the_window(
    tmp_path: Path, second_is_shared: bool, total: int
) -> None:
    """Ten calls each, a share of 7 in a window of 12: two share processes, or share and round."""

    raw = r6e_raw(total=12, planner=12, reader=1, rewrite=1, verify=0, granted=(REWRITE,))
    raw["ledger"]["named_escalation_role_limits"]["role_ceilings_partition"] = False
    race(str(tmp_path), 9, 0, raw)  # created once, then raced
    with ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        profiles = (shared(raw, 7), shared(raw, 7) if second_is_shared else raw)
        futures = [
            pool.submit(race, str(tmp_path), worker, 10, profile)
            for worker, profile in enumerate(profiles)
        ]
        admitted = [future.result(timeout=240) for future in futures]
    assert sum(admitted) == total
    tagged = query(tmp_path, "SELECT COUNT(*) FROM claude_call_shares")[0][0]
    assert tagged == (sum(admitted) if second_is_shared else admitted[0]) <= 7


@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    cap=st.integers(min_value=2, max_value=6),
    steps=st.lists(
        st.tuples(
            st.booleans(),  # through the share profile, or the round's own
            st.sampled_from(["planner", "reader", REWRITE]),
            st.sampled_from([None, "succeeded", "ambiguous", "api_error", "cancelled"]),
        ),
        max_size=14,
    ),
)
def test_share_rows_never_exceed_the_cap(
    tmp_path: Path, cap: int, steps: list[tuple[bool, Any, Any]]
) -> None:
    """Oracle: a plain count of the live calls per role, share and window decides every step."""

    root = tmp_path / uuid4().hex
    total = 8
    raw = r6e_raw(total=total, planner=4, reader=3, rewrite=1, verify=0, granted=(REWRITE,))
    raw["ledger"]["max_api_errors"] = raw["escalation"]["budget"]["max_api_errors"] = 50
    profiles = {False: opened(root, raw), True: opened(root, shared(raw, cap))}
    limits = {"planner": 4, "reader": 3, REWRITE: 1}
    window: list[str] = []  # the roles the window total counts
    tagged = 0
    for index, (typed, role, state) in enumerate(steps):
        config, ledger = profiles[typed]
        fits_window = window.count(role) < limits[role] and len(window) < total
        fits_share = not typed or tagged < cap
        try:
            slot = book(config, ledger, f"c-{index}", role, job=f"job-{index}")
        except ClaudeBudgetExhaustedError as error:
            assert not (fits_window and fits_share)
            if fits_window:
                assert isinstance(error, ClaudeWindowShareExhaustedError)
            continue
        assert fits_window and fits_share
        if state == "cancelled":
            label = {"escalation_trigger": CLAUDE_NAMED_PRIMARY_TRIGGER}
            ledger.settle(slot, "cancelled", label if role == REWRITE else None)
            continue
        if state is not None:
            settle(ledger, slot, role, state)
        tagged += typed
        # The window counts a failed planner call in its error allowance, not in its total; the
        # share counts every failed call.
        if (role, state) != ("planner", "api_error"):
            window.append(role)
        snapshot = read_capacity_snapshot(paths(root), profiles[True][0].ledger)
        assert snapshot.share is not None and snapshot.share.used == tagged <= cap
        assert snapshot.used == len(window) <= total


# Admission: one helper, four sites.


def test_the_helper_admits_an_unregistered_job_only_into_the_share() -> None:
    config = ClaudeSettings.model_validate(shared(r6e_raw()))
    grant = config.escalation.named_primary_roles
    assert grant is not None
    manifest: Any = FakeManifest(grant.job_manifest_sha256)

    def ask(
        digest: Any = UNREGISTERED,
        mode: str = "generate",
        source: Any = manifest,
        claude: ClaudeSettings = config,
    ) -> PrimaryJobAdmission:
        return admit_primary_job(source, claude, mode=mode, original_sha256=digest)

    assert ask() == PrimaryJobAdmission(admitted=True, share_id=SHARE)
    assert ask(ORIGINAL_SHA) == PrimaryJobAdmission(admitted=True)  # registered: no share needed
    refused = PrimaryJobAdmission(admitted=False)
    for digest in ("", "F" * 64, "f" * 63, "f" * 64 + "\n", None):
        assert ask(digest) == refused
    assert ask(mode="edit") == refused
    # The arm's or the SAM route's manifest (another digest or decision) never opens the share.
    assert ask(source=FakeManifest("0" * 64)) == refused
    assert ask(source=FakeManifest(grant.job_manifest_sha256, decision="664")) == refused
    for raw in (r6e_raw(), shared(r6e_raw(), policy="refuse")):
        claude = ClaudeSettings.model_validate(raw)
        assert ask(claude=claude) == refused
        assert ask(ORIGINAL_SHA, claude=claude) == PrimaryJobAdmission(admitted=True)


def rewrite_of(controller: Any, digest: str) -> ClaudePrimaryRewriteClient:
    grant = controller.client.settings.escalation.named_primary_roles
    return ClaudePrimaryRewriteClient(
        controller,
        FakeManifest(grant.job_manifest_sha256),
        job_id="job-1",
        original_prompt_sha256=digest,
        allow_cloud=True,
        rewrite_stage="rewrite",
    )


def send(client: ClaudePrimaryRewriteClient) -> Any:
    return asyncio.run(
        client.request_inline_completion(
            system_text="system",
            user_text="a red kite",
            images=(),
            owner_run_id="run-1",
            stage="rewrite",
            response_schema={"type": "object"},
            timeout_seconds=30.0,
        )
    )


def test_the_rewrite_books_an_unregistered_prompt_in_the_share(tmp_path: Path) -> None:
    config = ClaudeSettings.model_validate(shared(r6e_raw(), 4))
    controller, ledger, _ = controller_for(tmp_path, same("C1", of=1), configured=config)
    client = rewrite_of(controller, UNREGISTERED)
    assert client.admission_refusal() is None
    send(client)
    tagged = read_ledger_share_calls(file_of(tmp_path), config.ledger)
    assert list(tagged.values()) == [SHARE] and ledger.named_role_remaining(REWRITE) == 3


def test_the_rewrite_refuses_an_unregistered_prompt_without_the_policy() -> None:
    controller = FakeController(ClaudeSettings.model_validate(shared(r6e_raw(), policy="refuse")))
    client = rewrite_of(controller, UNREGISTERED)
    assert client.admission_refusal() == "job_not_registered"
    with pytest.raises(ClaudeSetupError, match="job_not_registered"):
        send(client)
    send(rewrite_of(controller, ORIGINAL_SHA))
    (call,) = controller.calls
    assert call["named_sam"].share_id is None


def test_the_client_refuses_a_share_claim_the_profile_does_not_admit(tmp_path: Path) -> None:
    for name, raw in (("refuse", shared(r6e_raw(), policy="refuse")), ("none", r6e_raw())):
        config = ClaudeSettings.model_validate(raw)
        controller, _, _ = controller_for(tmp_path / name, same("C1", of=1), configured=config)
        client = rewrite_of(controller, ORIGINAL_SHA)
        client._admission = replace(client._admission, share_id=SHARE)
        with pytest.raises(ClaudeSetupError, match="manifest grant"):
            send(client)
        assert query(tmp_path / name, "SELECT * FROM claude_call_reservations") == []


@pytest.mark.parametrize("policy", ["admit_in_share", "refuse"])
def test_the_reference_verifier_follows_the_policy(policy: str) -> None:
    config = ClaudeSettings.model_validate(shared(r6e_raw(), policy=policy))
    controller = VerifierController(config)
    route = verifier(controller)
    admits = policy == "admit_in_share"
    refusal = route.admission_refusal(allow_cloud=True, original_prompt_sha256=UNREGISTERED)
    assert (refusal is None) == admits
    assert route.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL_SHA) is None
    assert route.admission_refusal(allow_cloud=False, original_prompt_sha256=UNREGISTERED)
    route(
        system_text="system",
        user_text="kept references",
        images=(image(b"ref-bytes", label="r1"),),
        owner_run_id="job-1",
        response_schema={"type": "object"},
        timeout_seconds=5.0,
    )
    (call,) = controller.calls
    assert call["named_sam"].share_id == (SHARE if admits else None)


@pytest.mark.parametrize("policy", ["admit_in_share", "refuse"])
def test_concept_selection_follows_the_policy(tmp_path: Path, policy: str) -> None:
    raw = route_a_document()["claude"]
    config = ClaudeSettings.model_validate(shared(raw, 9, policy=policy))
    grant = config.escalation.named_primary_roles
    assert grant is not None
    controller, ledger, _ = controller_for(tmp_path, same("C1", of=1), configured=config)
    provider = ClaudeVlmProvider(
        controller=controller,
        manifest=FakeManifest(  # type: ignore[arg-type]
            grant.job_manifest_sha256, decision=grant.authorizing_decision
        ),
        role=CLAUDE_CONCEPT_SELECT_ROLE,
        call_prefix="route-a",
        model_id=controller.model_id,
        window_key=grant.authorizing_decision,
        arm_role=CLAUDE_CONCEPT_SELECT_ROLE,
    )
    admits = policy == "admit_in_share"
    refusal = provider.admission_refusal(allow_cloud=True, original_prompt_sha256=UNREGISTERED)
    assert (refusal is None) == admits
    assert provider.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL_SHA) is None

    async def ask() -> None:
        await provider.complete(
            ProviderRequest(
                await provider.call_id("job", "0"), "V01", "classify", "query", {"type": "object"}
            ),
            dict,
            job_id="job",
            deadline=asyncio.get_running_loop().time() + 30,
            role_cap=grant.concept_select_max_calls_per_job,
            seen=ReplyCapture(),
        )

    asyncio.run(ask())
    # Every call through a share profile is tagged, whatever its policy or its prompt.
    assert list(read_ledger_share_calls(ledger._path, config.ledger).values()) == [SHARE]


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["admit_in_share", "refuse"])
async def test_the_generation_verifier_follows_the_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    claude = shared(raw_profile(limit=2)["claude"], 9, policy=policy)
    where = f"claude.escalation.{GRANT}"
    request = request_of()
    source, ledger, fake, _, resolved = setup(
        tmp_path,
        monkeypatch,
        claude_reply(request),
        registered=False,
        overrides={
            "claude.ledger.window_share": claude["ledger"]["window_share"],
            f"{where}.unregistered_prompts": policy,
            f"{where}.edit_call_demand": claude["escalation"][GRANT]["edit_call_demand"],
        },
    )
    record = source.new_record()
    async with session(source, record, request) as live:
        if policy == "admit_in_share":
            await live.verify_generation_live(request)
    settings: RuntimeSettings = resolved.settings
    assert settings.claude is not None
    tagged = read_ledger_share_calls(ledger._path, settings.claude.ledger)
    if policy == "admit_in_share":
        assert record.refusal is None and len(fake.calls) == 1
        assert list(tagged.values()) == [SHARE]
    else:
        assert record.refusal == REFUSAL_NAMED_JOB_NOT_REGISTERED and not fake.calls
        assert tagged == {}
