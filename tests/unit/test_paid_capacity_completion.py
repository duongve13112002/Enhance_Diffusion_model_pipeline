"""Paid capacity boundary tests using temporary SQLite and no-send UI doubles."""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from threading import Event
from typing import cast
from unicodedata import normalize

import pytest
from hypothesis import HealthCheck, example, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction import config
from image_correction.claude_arm_manifest import manifest_document
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeCeilingRaisePendingError,
    ClaudeLedgerError,
    ClaudeNamedSamAdmission,
    claude_window_budget_hash,
    close_claude_window,
    read_capacity_snapshot,
)
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.claude_settings import ArmLimits, ClaudeSettings, ClaudeUsdBudget
from image_correction.claude_usd_budget import ClaudeUsdCall, price_for, worst_case_cost
from image_correction.gemini_vlm_ledger import GeminiVlmLedgerError, GeminiVlmWindowExhaustedError
from image_correction.named_edit_manifest import sha256
from image_correction.named_edit_verification import (
    EditCandidateBinding,
    bind_edit_candidate,
)
from image_correction.paths import ProjectPathError
from image_correction.requirement_planner import PlannerEscalationFailureCode, PlannerProviderError
from image_correction.secrets import SecretLoader
from image_correction.sqlite_driver import SqliteDriver
from image_correction.test_ui.paid_gate import (
    Capacity,
    PaidGate,
    PaidGateRefusedError,
    WindowReading,
)
from image_correction.visual_verifier import VisualVerifierError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import (
    USD_CALL,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    paths,
)
from tests.unit.claude_fixtures import request as claude_request
from tests.unit.gemini_edit_rig import edit_digest, make_edit_rig
from tests.unit.gemini_vlm_fixtures import usd_call as gemini_request_cost
from tests.unit.test_claude_merged_escalation import rows
from tests.unit.test_claude_window_ceiling_raise import (
    apply,
    migrated,
    raised,
    settings_of,
    window_profiles,
)
from tests.unit.test_claude_window_escalation import expanded_raw, reserve
from tests.unit.test_edit_model_check import Run
from tests.unit.test_named_edit_verification import admit, checked_image
from tests.unit.test_named_edit_verification import owned_edit as owned_edit_fixture
from tests.unit.test_named_generation_verifier import (
    claude_reply,
    request_of,
    session,
    setup,
)
from tests.unit.test_named_primary_window_755 import (
    REWRITE,
    VERIFY,
    book,
    old_window_raw,
    settle,
    successor_raw,
)
from tests.unit.test_paid_capacity_audit import legacy_window as legacy_window_fixture
from tests.unit.test_paid_capacity_audit import reserve_arm_fixture
from tests.unit.test_test_ui_app import ALL_FLOWS, granted, png, served, settings_with
from tests.unit.test_test_ui_serve import profile, serve
from tests.unit.test_ui_named_window_755 import fake_paths

pytestmark = pytest.mark.usefixtures("no_network")
owned_edit = owned_edit_fixture
legacy_window = legacy_window_fixture


@given(
    segment=st.sampled_from(("a", "A", "a/b", "..", "café", normalize("NFD", "café"))),
    suffix=st.sampled_from(("", "/", "\\")),
)
def test_hold_keys_preserve_opaque_run_ids_and_share_only_resolved_windows(
    segment: str, suffix: str
) -> None:
    original = profile(1, paid={"provider": "claude", "window_decision": "412", "calls_per_run": 1})
    # Deliberately bypass the profile grammar to test the gate's internal tuple key.
    first = original.model_copy(update={"profile_id": f"first/{segment}"})
    alias = original.model_copy(update={"profile_id": f"alias/{segment}"})
    distinct = original.model_copy(update={"profile_id": "first"})
    shared = ("claude", "runs/established.sqlite3", "arm", "412")
    other = ("claude", "runs/distinct.sqlite3", "arm", "412")

    def read(entry):
        # A labelled reader double supplies already resolved authorities. The path tests
        # below independently check that SQLite file aliases cannot split that authority.
        key = other if entry.profile_id == distinct.profile_id else shared
        return WindowReading(0, 1, ALL_FLOWS, key, (Capacity(key, 1, 1),))

    gate = PaidGate(read, lifetime_seconds=30)
    first_run, distinct_run = f"run{suffix}", f"{segment}/run{suffix}"
    first_token, *_ = gate.issue(first)
    alias_token, *_ = gate.issue(alias)
    distinct_token, *_ = gate.issue(distinct)
    gate.reserve(first, first_token, first_run, "generation")
    gate.reserve(distinct, distinct_token, distinct_run, "generation")
    gate.release(alias.profile_id, first_run)
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate.reserve(alias, alias_token, first_run, "generation")
    gate.release(first.profile_id, first_run)
    gate.reserve(alias, alias_token, first_run, "generation")
    assert gate.reserved_runs == 2
    gate.release(distinct.profile_id, distinct_run)
    gate.release(alias.profile_id, first_run)
    assert gate.reserved_runs == 0


@pytest.fixture
def unicode_ledger_aliases(legacy_window):
    claude, entry, reader, root = legacy_window
    project = paths(root)
    canonical = project.resolve(claude.ledger.path)
    canonical.parent.mkdir(parents=True, exist_ok=True)
    aliases = tuple(root / "runs" / normalize(form, "café") for form in ("NFC", "NFD"))
    owned = []
    try:
        for alias in aliases:
            if alias.exists():
                assert alias.samefile(canonical.parent)
                continue
            if sys.platform == "win32":
                subprocess.run(
                    ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(canonical.parent)],
                    check=True,
                    timeout=10,
                    capture_output=True,
                )
            else:
                alias.symlink_to(canonical.parent, target_is_directory=True)
            owned.append(alias)
        yield entry, reader, project, canonical, aliases
    finally:
        for alias in owned:
            if sys.platform == "win32":
                alias.rmdir()
            else:
                alias.unlink()


@hypothesis_settings(max_examples=24, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    form=st.integers(0, 1),
    upper=st.booleans(),
    padding=st.sampled_from(("", ".", " ")),
    separator=st.sampled_from(("/", "//", "\\")),
    trailing=st.booleans(),
)
@example(form=1, upper=True, padding=".", separator="\\", trailing=True)
@example(form=0, upper=False, padding=" ", separator="//", trailing=True)
def test_real_paid_hold_keys_follow_ledger_path_aliases(
    unicode_ledger_aliases,
    monkeypatch: pytest.MonkeyPatch,
    form: int,
    upper: bool,
    padding: str,
    separator: str,
    trailing: bool,
) -> None:
    entry, read, project, canonical, aliases = unicode_ledger_aliases
    baseline = read(entry)
    assert baseline is not None and (baseline.used, baseline.ceiling) == (0, 6)
    original_load = config.load_runtime_settings
    resolved = original_load(None, None)
    claude = resolved.settings.claude
    arm = claude.escalation.primary_vlm_arm
    directory = aliases[form].name
    if sys.platform == "win32":
        directory = (directory.upper() if upper else directory) + padding
    pieces = ("runs", ".", directory, ".", canonical.name)
    spelling = separator.join(pieces) + (separator if trailing else "")
    alternate_path = claude.ledger.model_copy(update={"path": spelling})
    snapshot = read_capacity_snapshot(project, alternate_path)
    assert snapshot.path.parent.samefile(canonical.parent)
    assert snapshot.path.name == canonical.name

    # The signed grants bind the spelling. Give each spelling its own valid fixture manifest.
    other = claude.model_copy(update={"ledger": alternate_path})
    limits = ArmLimits.of(other)
    manifest = manifest_document("412", [("generate", "a" * 64)], limits)
    relative = "configs/alternate-ledger-jobs.json"
    pin = project.root / relative
    pin.write_bytes(manifest)
    alternate_arm = arm.model_copy(
        update={
            "job_manifest_path": relative,
            "job_manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        }
    )
    alternate = other.model_copy(
        update={
            "escalation": other.escalation.model_copy(update={"primary_vlm_arm": alternate_arm}),
        }
    )
    alias = entry.model_copy(
        update={
            "profile_id": "alias",
            "generation_runtime_profile": "configs/alias-runtime.yaml",
        }
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            config,
            "load_runtime_settings",
            lambda path, *_: (
                replace(
                    resolved, settings=resolved.settings.model_copy(update={"claude": alternate})
                )
                if path == alias.generation_runtime_profile
                else resolved
            ),
        )
        read_alias = serve.make_window_reader(None, fake_paths(project.root))
        reading = read_alias(alias)
        assert reading is not None and reading.capacities == baseline.capacities
        gate = PaidGate(read_alias, lifetime_seconds=30)
        first, second = (gate.quote(item, "generation").token for item in (entry, alias))
        with (
            gate.pending(entry, first, "canonical", "generation"),
            pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"),
        ):
            gate.reserve(alias, second, "alias", "generation")
        gate.release(entry.profile_id, "canonical")
        gate.reserve(alias, second, "alias", "generation")
        gate.release(alias.profile_id, "alias")
    traversal = separator.join((*pieces[:-1], "unused", "..", canonical.name))
    invalid = claude.model_copy(
        update={"ledger": claude.ledger.model_copy(update={"path": traversal})}
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            config,
            "load_runtime_settings",
            lambda *_: replace(
                resolved, settings=resolved.settings.model_copy(update={"claude": invalid})
            ),
        )
        gate = PaidGate(
            serve.make_window_reader(None, fake_paths(project.root)), lifetime_seconds=30
        )
        with pytest.raises(PaidGateRefusedError) as refused:
            gate.quote(alias, "generation")
        assert refused.value.code in {"paid_ledger_unreadable", "paid_window_not_granted"}
        assert gate.reserved_runs == 0
    with pytest.raises(ProjectPathError, match="traversal"):
        read_capacity_snapshot(project, invalid.ledger)
    assert not canonical.exists()


def test_hardlinked_database_refuses_preview_and_existing_writer(tmp_path: Path) -> None:
    settings = ClaudeSettings.model_validate(expanded_raw(enabled=("sam_concept",)))
    project = paths(tmp_path)
    ledger = ClaudeCallLedger(project, settings.ledger)
    source = project.resolve(settings.ledger.path)
    alias = source.with_name("alias.sqlite3")
    os.link(source, alias)
    alternate = settings.ledger.model_copy(update={"path": alias.relative_to(tmp_path).as_posix()})
    try:
        for configured in (settings.ledger, alternate):
            with pytest.raises(ClaudeLedgerError):
                read_capacity_snapshot(project, configured)
        with pytest.raises(ClaudeLedgerError):
            reserve(settings, ledger, "blocked", "sam_concept")
    finally:
        alias.unlink()
    assert read_capacity_snapshot(project, settings.ledger).used == 0
    reserve(settings, ledger, "original", "sam_concept")
    assert read_capacity_snapshot(project, settings.ledger).used == 1


def test_gemini_hardlink_refuses_preview_and_existing_writer(tmp_path: Path) -> None:
    original = edit_digest(0)
    rig = make_edit_rig(tmp_path, digests=(original,), key=None)
    source = tmp_path / rig.settings.ledger.path
    alias = source.with_name("alias.sqlite3")
    usd = gemini_request_cost()

    def book() -> None:
        rig.ledger.reserve(
            "first",
            "a" * 64,
            "edit_planner",
            "job",
            job_mode="edit",
            original_sha256=original,
            usd_call=usd,
            role_cap=None,
        )

    os.link(source, alias)
    try:
        with pytest.raises(GeminiVlmLedgerError):
            rig.ledger.batch_capacity("edit_planner", (usd,))
        with pytest.raises(GeminiVlmLedgerError):
            book()
    finally:
        alias.unlink()
    book()
    assert len(rig.rows()) == 1


def test_directory_link_cannot_open_a_second_ledger_authority(tmp_path: Path) -> None:
    raw = expanded_raw(enabled=("sam_concept",))
    filename = Path(raw["ledger"]["path"]).name
    raw["ledger"]["path"] = f"runs/primary/{filename}"
    settings = ClaudeSettings.model_validate(raw)
    project = paths(tmp_path)
    ledger = ClaudeCallLedger(project, settings.ledger)
    reserve(settings, ledger, "spent", "sam_concept")
    link = tmp_path / "runs" / "alias"
    target = tmp_path / "runs" / "primary"
    if sys.platform == "win32":
        subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            timeout=10,
            capture_output=True,
        )
    else:
        link.symlink_to(target, target_is_directory=True)
    try:
        alternate = settings.ledger.model_copy(update={"path": f"runs/alias/{filename}"})
        with pytest.raises(ClaudeLedgerError):
            read_capacity_snapshot(project, alternate)
        with pytest.raises(ClaudeLedgerError):
            ClaudeCallLedger(project, alternate)
        assert read_capacity_snapshot(project, settings.ledger).used == 1
    finally:
        if sys.platform == "win32":
            link.rmdir()
        else:
            link.unlink()


def test_hardlink_created_during_open_cannot_book_a_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = ClaudeSettings.model_validate(expanded_raw(enabled=("sam_concept",)))
    project = paths(tmp_path)
    ledger = ClaudeCallLedger(project, settings.ledger)
    source = tmp_path / settings.ledger.path
    alias = source.with_name("late-alias.sqlite3")
    connect = SqliteDriver.connect

    def connect_then_link(driver, path, **kwargs):
        connection = connect(driver, path, **kwargs)
        os.link(source, alias)
        return connection

    try:
        with monkeypatch.context() as patch:
            patch.setattr(SqliteDriver, "connect", connect_then_link)
            with pytest.raises(ClaudeLedgerError):
                reserve(settings, ledger, "blocked", "sam_concept")
    finally:
        alias.unlink(missing_ok=True)
    assert read_capacity_snapshot(project, settings.ledger).used == 0


def test_paid_preview_uses_only_the_applied_raise_chain(tmp_path: Path) -> None:
    target, base, project = migrated(tmp_path)
    declared = raised(target, merged=8)
    head = settings_of(declared)
    assert read_capacity_snapshot(project, base.ledger).used == 1
    with pytest.raises(ClaudeCeilingRaisePendingError):
        read_capacity_snapshot(project, head.ledger)
    assert apply(project, declared, write=False) == "would_apply"
    with pytest.raises(ClaudeCeilingRaisePendingError):
        read_capacity_snapshot(project, head.ledger)
    assert apply(project, declared) == "applied"
    with pytest.raises(ClaudeLedgerError):
        read_capacity_snapshot(project, base.ledger)
    assert read_capacity_snapshot(project, head.ledger).used == 1
    store = ClaudeCallLedger(project, head.ledger)
    assert store.rewrite_check_fits(
        head.escalation.budget, "job", None, USD_CALL, 8, count_attempts=0
    )
    assert not store.rewrite_check_fits(
        head.escalation.budget, "job", None, USD_CALL, 9, count_attempts=0
    )


@pytest.mark.parametrize("empty_file", [False, True])
def test_raise_refuses_a_ledger_without_established_backing(
    tmp_path: Path, empty_file: bool
) -> None:
    _, raw = window_profiles(total=30, reader=5)
    declared = settings_of(raised(raw, merged=12))
    project = paths(tmp_path)
    path = project.resolve(declared.ledger.path)
    if empty_file:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    with pytest.raises(ClaudeLedgerError):
        read_capacity_snapshot(project, declared.ledger)
    with pytest.raises(ClaudeLedgerError):
        ClaudeCallLedger(project, declared.ledger)
    assert (path.read_bytes() if path.exists() else None) == (b"" if empty_file else None)


def test_successor_preview_requires_closure_without_opening_the_successor(tmp_path: Path) -> None:
    project = paths(tmp_path)
    old = ClaudeSettings.model_validate(old_window_raw())
    ledger = ClaudeCallLedger(project, old.ledger)
    settle(ledger, book(old, ledger, "old-0", "reader"), "reader")
    successor = ClaudeSettings.model_validate(
        successor_raw(claude_window_budget_hash(old.ledger), spent=1)
    )
    successor_file = project.resolve(successor.ledger.path)
    with pytest.raises(ClaudeLedgerError):
        read_capacity_snapshot(project, successor.ledger)
    close_claude_window(project, old.ledger, authorizing_decision="755", apply=True)
    assert read_capacity_snapshot(project, successor.ledger).used == 0
    assert not successor_file.exists()
    with pytest.raises(ClaudeBudgetExhaustedError):
        read_capacity_snapshot(project, old.ledger)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["upload", "create-task"])
async def test_failed_paid_edit_launch_releases_hold_and_preserves_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    settings = granted(settings_with())
    base = settings.profiles[1]
    assert base.paid is not None
    block = base.paid.model_copy(update={"calls_per_run": {"edit": 60}})
    paid = base.model_copy(update={"flows": ("edit",), "paid": block})
    settings = settings.model_copy(update={"profiles": (settings.profiles[0], paid)})
    async with served(tmp_path, settings, WindowReading(0, 60, ALL_FLOWS)) as ui:
        response = await ui.post("/api/paid-gate", {"profile_id": paid.profile_id, "flow": "edit"})
        assert response.status_code == 200, response.json()
        token = response.json()["confirm_token"]
        arguments = {
            "flow": "edit",
            "profile_id": paid.profile_id,
            "prompt": "make it red",
            "upload": png(),
            "token": token,
        }

        def refuse_upload(path, *args, **kwargs):
            if path.name == "source.png":
                raise OSError("simulated upload write failure")
            return open_file(path, *args, **kwargs)

        def refuse_schedule(work, *args, **kwargs):
            if kwargs.get("name", "").startswith("test-ui-"):
                raise RuntimeError("simulated task scheduling failure")
            return create_task(work, *args, **kwargs)

        open_file = Path.open
        create_task = asyncio.create_task
        with monkeypatch.context() as patch:
            if fault == "upload":
                patch.setattr(Path, "open", refuse_upload)
            else:
                patch.setattr(asyncio, "create_task", refuse_schedule)
            with pytest.raises((OSError, RuntimeError), match="simulated"):
                await ui.manager.start(**arguments)
        assert ui.manager._gate.reserved_runs == ui.manager.active == 0
        assert not ui.backend.calls and not ui.manager._records
        for name in ("flows", "uploads"):
            assert not list((ui.manager._root / name).iterdir())
        result = await ui.manager.start(**arguments)
        await ui.finish(result["run_id"])
        assert len(ui.backend.calls) == 1


def test_named_rewrite_preview_refuses_count_attempts_without_a_named_partition(
    tmp_path: Path,
) -> None:
    settings = ClaudeSettings.model_validate(expanded_raw(enabled=("sam_concept",)))
    ledger = ClaudeCallLedger(paths(tmp_path), settings.ledger)
    budget = settings.escalation.budget
    assert ledger.rewrite_check_fits(budget, "job", None, USD_CALL, 1, count_attempts=0)
    assert not ledger.rewrite_check_fits(budget, "job", None, USD_CALL, 1, count_attempts=1)
    assert rows(ledger) == []


def test_only_one_pending_hold_can_use_a_token_with_room_for_both_runs() -> None:
    entry = profile(1, paid={"provider": "claude", "window_decision": "412", "calls_per_run": 1})
    gate = PaidGate(lambda _: WindowReading(0, 2, ALL_FLOWS), lifetime_seconds=30)
    token = gate.quote(entry, "generation").token
    entered, finish = Event(), Event()

    def first() -> None:
        with gate.pending(entry, token, "first", "generation"):
            entered.set()
            assert finish.wait(timeout=10)

    def second() -> str:
        try:
            with gate.pending(entry, token, "second", "generation"):
                return "accepted"
        except PaidGateRefusedError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = workers.submit(first)
        try:
            assert entered.wait(timeout=10)
            assert gate.quote(entry, "generation").remaining_calls == 1
            assert workers.submit(second).result(timeout=10) == "paid_token_invalid"
            assert gate.reserved_runs == 1
        finally:
            finish.set()
        pending.result(timeout=10)
    gate.release(entry.profile_id, "first")
    assert gate.reserved_runs == 0


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"ceiling": -1}, "paid_ledger_unreadable"),
        ({"calls": 0}, "paid_allowance_too_low"),
        ({"calls": 2}, "paid_allowance_too_low"),
        ({"capacities": (Capacity(("window",), 3, 0),)}, "paid_ledger_unreadable"),
        ({"capacities": (Capacity(("window",), 3, 1),) * 2}, "paid_ledger_unreadable"),
        ({"binding": ("changed",)}, "paid_token_invalid"),
        ({"capacities": (Capacity(("window",), 3, 2),)}, "paid_token_invalid"),
    ],
    ids=[
        "negative-ceiling",
        "zero-calls",
        "catalog-cap",
        "zero-demand",
        "duplicate-key",
        "changed-binding",
        "changed-demand",
    ],
)
def test_paid_start_refuses_malformed_or_changed_capacity_without_consuming_consent(
    changes,
    refusal: str,
) -> None:
    entry = profile(1, paid={"provider": "claude", "window_decision": "412", "calls_per_run": 1})
    baseline = WindowReading(0, 3, ALL_FLOWS, ("original",), (Capacity(("window",), 3, 1),))
    reading = baseline
    gate = PaidGate(lambda _: reading, lifetime_seconds=30)
    token = gate.quote(entry, "generation").token
    reading = replace(baseline, **changes)
    if refusal != "paid_token_invalid":
        with pytest.raises(PaidGateRefusedError, match=refusal):
            gate.quote(entry, "generation")
    with pytest.raises(PaidGateRefusedError, match=refusal):
        gate.reserve(entry, token, "run", "generation")
    assert gate.reserved_runs == 0
    reading = baseline
    gate.reserve(entry, token, "run", "generation")
    assert gate.reserved_runs == 1
    gate.release(entry.profile_id, "run")


@pytest.mark.asyncio
async def test_paid_run_releases_its_hold_after_normal_completion(tmp_path: Path) -> None:
    async with served(tmp_path, granted(settings_with()), WindowReading(0, 60, ALL_FLOWS)) as ui:
        gate = ui.manager._gate
        entry = ui.manager.profile("haiku-primary-arm")
        token = gate.quote(entry, "generation").token
        run = await ui.manager.start(
            flow="generation",
            profile_id=entry.profile_id,
            prompt="a red cup",
            token=token,
            upload=None,
        )
        assert gate.reserved_runs == 1
        with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
            gate.quote(entry, "generation")
        assert (await ui.finish(run["run_id"]))["state"] == "completed"
        assert gate.reserved_runs == 0 and len(ui.backend.calls) == 1
        replacement = gate.quote(entry, "generation")
        assert replacement.token != token and replacement.remaining_calls == 60


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", ["ui-quote", "ui-start"])
@pytest.mark.parametrize("short", [False, True], ids=["exact", "one-short"])
async def test_ui_quote_and_start_agree_with_the_last_legacy_calls(
    legacy_window, caller: str, short: bool
) -> None:
    claude, entry, read, root = legacy_window
    ledger = ClaudeCallLedger(paths(root), claude.ledger)
    reserve_arm_fixture(ledger, claude, 0)
    reserve_arm_fixture(ledger, claude, 1)
    settings = settings_with().model_copy(update={"profiles": (entry,)})
    async with served(root, settings) as ui:
        ui.manager._gate._reader = read
        if caller == "ui-quote" and short:
            reserve_arm_fixture(ledger, claude, 2)
        response = await ui.post("/api/paid-gate", {"profile_id": entry.profile_id})
        if caller == "ui-quote" and short:
            assert (response.status_code, response.json()["error"]) == (
                403,
                "paid_allowance_too_low",
            )
            assert not ui.backend.calls
            return
        assert response.status_code == 200 and response.json()["remaining_calls"] == 4
        if caller == "ui-quote":
            return
        if short:
            reserve_arm_fixture(ledger, claude, 2)
        started = await ui.start(
            profile_id=entry.profile_id, confirm_token=response.json()["confirm_token"]
        )
        if short:
            assert (started.status_code, started.json()["error"]) == (403, "paid_allowance_too_low")
            assert not ui.backend.calls and ui.manager._gate.reserved_runs == 0
        else:
            assert started.status_code == 202
            await ui.finish(started.json()["run_id"])
            assert len(ui.backend.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_window", ["day", "usd"], indirect=True)
@pytest.mark.parametrize("phase", ["quote", "start"])
async def test_ui_rechecks_rolling_day_and_dollars_after_a_ledger_booking(
    legacy_window,
    phase: str,
) -> None:
    claude, entry, read, root = legacy_window
    ledger = ClaudeCallLedger(paths(root), claude.ledger)
    settings = settings_with().model_copy(update={"profiles": (entry,)})
    async with served(root, settings) as ui:
        ui.manager._gate._reader = read
        exact = await ui.post("/api/paid-gate", {"profile_id": entry.profile_id})
        assert exact.status_code == 200
        reserve_arm_fixture(ledger, claude, 0)
        if phase == "quote":
            refused = await ui.post("/api/paid-gate", {"profile_id": entry.profile_id})
        else:
            refused = await ui.start(
                profile_id=entry.profile_id, confirm_token=exact.json()["confirm_token"]
            )
        assert (refused.status_code, refused.json()["error"]) == (403, "paid_allowance_too_low")
        assert not ui.backend.calls and ui.manager._gate.reserved_runs == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_window", ["job", "job-short"], indirect=True)
async def test_ui_checks_the_new_jobs_full_demand_at_quote_and_start(legacy_window) -> None:
    _, entry, read, root = legacy_window
    short = entry.paid.calls_per_run == {"generation": 5}
    settings = settings_with().model_copy(update={"profiles": (entry,)})
    async with served(root, settings) as ui:
        ui.manager._gate._reader = read
        quote = await ui.post("/api/paid-gate", {"profile_id": entry.profile_id})
        if short:
            assert (quote.status_code, quote.json()["error"]) == (403, "paid_allowance_too_low")
            assert not ui.backend.calls
        else:
            assert quote.status_code == 200
            started = await ui.start(
                profile_id=entry.profile_id, confirm_token=quote.json()["confirm_token"]
            )
            assert started.status_code == 202
            await ui.finish(started.json()["run_id"])
            assert len(ui.backend.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("short", [False, True], ids=["exact", "one-short"])
@pytest.mark.parametrize("constraint", ["role", "total", "usd"])
async def test_named_generation_books_only_available_verification_attempts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    short: bool,
    constraint: str,
) -> None:
    work = request_of()
    source, ledger, fake, secret, resolved = setup(
        tmp_path, monkeypatch, claude_reply(work), limit=2
    )
    claude = resolved.settings.claude
    assert claude is not None
    if constraint == "usd":
        price_actual_evaluation_request(monkeypatch, short)
    else:
        fill_named_verification_boundary(ledger, resolved, claude, constraint, short)
    async with session(source, source.new_record(), work) as verifier:
        if short:
            with pytest.raises(VisualVerifierError, match="exhausted"):
                await verifier.verify_generation_live(work)
        else:
            await verifier.verify_generation_live(work)
    snapshot = read_capacity_snapshot(resolved.project_paths, claude.ledger)
    assert snapshot.role_spend.get(("evaluation", "verification"), 0) == (
        2 if constraint != "usd" else int(not short)
    )
    assert (snapshot.used == snapshot.ceiling) is (constraint == "total")
    assert secret.calls == len(fake.calls) == int(not short)


@pytest.mark.asyncio
@pytest.mark.parametrize("short", [False, True], ids=["exact", "one-short"])
@pytest.mark.parametrize("constraint", ["role", "total", "usd"])
async def test_named_edit_books_only_available_verification_attempts(
    owned_edit,
    monkeypatch: pytest.MonkeyPatch,
    short: bool,
    constraint: str,
) -> None:
    resolved, source, candidate = owned_edit
    claude = resolved.settings.claude
    assert claude is not None
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    limit = claude.ledger.role_limits.verification
    assert limit is not None and limit > 1
    if constraint == "usd":
        price_actual_evaluation_request(monkeypatch, short)
    else:
        fill_named_verification_boundary(ledger, resolved, claude, constraint, short)
    fake, loader = FakeClient(), DummySecretLoader()
    adapter = NamedEditStageClient(
        resolved,
        phase="verification",
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, loader),
    )
    pair = (checked_image("SOURCE", source), checked_image("CANDIDATE", candidate))
    binding = EditCandidateBinding(admit(resolved, source), pair[1].sha256, sha256(b"plan"), 0)
    work = claude_request(role="verification", images=pair)
    with bind_edit_candidate(binding):
        if short:
            with pytest.raises(PlannerProviderError) as refused:
                await adapter.complete(work, dict, deadline=time.monotonic() + 10)
            assert refused.value.escalation_failure_code is (
                PlannerEscalationFailureCode.BUDGET_EXHAUSTED
                if constraint != "usd"
                else PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
            )
        else:
            await adapter.complete(work, dict, deadline=time.monotonic() + 10)
    snapshot = read_capacity_snapshot(resolved.project_paths, claude.ledger)
    assert snapshot.role_spend.get(("evaluation", "verification"), 0) == (
        limit if constraint != "usd" else int(not short)
    )
    assert (snapshot.used == snapshot.ceiling) is (constraint == "total")
    assert loader.calls == len(fake.calls) == int(not short)


def fill_named_verification_boundary(ledger, resolved, claude, constraint, short) -> None:
    budget = claude.escalation.budget
    limits = claude.ledger.role_limits
    left = int(not short)
    ledger.reserve(
        "prior",
        "a" * 64,
        "verification",
        budget.usd,
        replace(USD_CALL, attempts=limits.verification - left),
    )
    if constraint == "total":
        # The partition fills the window. Book the other roles on prior jobs in this same ledger.
        for role in ("planner", "reader"):
            limit = getattr(limits, role)
            ledger.reserve(
                f"prior-{role}", "b" * 64, role, budget.usd, replace(USD_CALL, attempts=limit)
            )
        parts = claude.ledger.named_escalation_role_limits
        for role in (REWRITE, VERIFY):
            ceiling = parts.ceiling(role)
            for start in range(0, ceiling, budget.max_calls_per_job):
                job = f"prior-{role}-{start}"
                weight = min(budget.max_calls_per_job, ceiling - start)
                slot = ledger.reserve_escalation(
                    job,
                    "c" * 64,
                    role,
                    job,
                    budget,
                    replace(USD_CALL, attempts=weight),
                    role_cap=weight,
                    named_sam=ClaudeNamedSamAdmission(
                        job, claude_window_budget_hash(claude.ledger), "d" * 64
                    ),
                )
                settle(ledger, slot, role)
    snapshot = read_capacity_snapshot(resolved.project_paths, claude.ledger)
    if constraint == "total":
        assert snapshot.ceiling - snapshot.used == left
    else:
        assert snapshot.ceiling - snapshot.used > left
    assert limits.verification - snapshot.role_spend["evaluation", "verification"] == left


def price_actual_evaluation_request(monkeypatch: pytest.MonkeyPatch, short: bool) -> None:
    reserve_evaluation = ClaudeCallLedger.reserve

    def reserve_with_test_budget(ledger, call_id, digest, role, usd, request: ClaudeUsdCall):
        # Feed a validated exact credit into the real reservation for the caller's sealed request.
        # Only the test budget is injected. SQLite admission and provider dispatch remain separate.
        cost = worst_case_cost(price_for(usd, request.model_id), request)
        credit = cost - (Fraction(1, 1_000_000) if short else 0)
        assert credit > 0 and Fraction(str(float(credit))) == credit
        raw = usd.model_dump()
        raw["monthly_credit_usd"] = dict.fromkeys(usd.monthly_credit_usd, float(credit))
        return reserve_evaluation(
            ledger, call_id, digest, role, ClaudeUsdBudget.model_validate(raw), request
        )

    monkeypatch.setattr(ClaudeCallLedger, "reserve", reserve_with_test_budget)


@pytest.mark.parametrize("short", [False, True], ids=["exact", "one-short"])
def test_gemini_projected_followups_keep_logical_calls_and_attempts_separate(
    tmp_path: Path, short: bool
) -> None:
    original = edit_digest(0)
    rig = make_edit_rig(
        tmp_path,
        digests=(original,),
        key=None,
        **{
            "window.max_window_calls": 4 - int(short),
            "max_calls_per_job": 12,
        },
    )
    job = ("edit-job", "edit", original)
    weighted = gemini_request_cost(attempts=2)

    def book_call(name: str, stage: str) -> None:
        rig.ledger.reserve(
            name,
            hashlib.sha256(name.encode()).hexdigest(),
            stage,
            job[0],
            job_mode=job[1],
            original_sha256=job[2],
            usd_call=weighted,
            role_cap=None,
        )

    book_call("verification-first", "edit_verifier")
    before = rig.rows()
    capacity = rig.ledger.batch_capacity(
        "edit_planner",
        (weighted, weighted),
        job=job,
        followups={"edit_verifier": (weighted, 2)},
    )
    assert rig.rows() == before and not rig.builds
    assert (capacity.calls, capacity.attempts) == (3, 6)
    assert capacity.refusal == ("window_short" if short else None)
    book_call("check-extract", "edit_planner")
    book_call("check-judge", "edit_planner")
    if short:
        with pytest.raises(GeminiVlmWindowExhaustedError):
            book_call("verification-second", "edit_verifier")
    else:
        book_call("verification-second", "edit_verifier")
    assert len(rig.rows()) == 4 - int(short)


@pytest.mark.parametrize("mode", ["structured_only", "structured_then_vlm"])
def test_local_edit_check_mode_uses_no_paid_ledger(
    tmp_path: Path,
    mode: str,
) -> None:
    run = Run(tmp_path, check=mode)
    result = run.run()
    evidence = result.merged_edit_rewrite
    assert evidence is not None
    expected = 2 if mode == "structured_then_vlm" else 0
    assert len(run.transport.text_calls) == expected
    assert (evidence.check_calls or 0) == expected
    assert not list(tmp_path.glob("runs/**/*.sqlite3"))
