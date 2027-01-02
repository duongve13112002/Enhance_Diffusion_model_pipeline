"""A paid image ledger of an earlier release keeps its debits under the current profile block.

The old files are synthetic. They are written from the schema and the digests of those releases,
spelled out here, so the current code never describes its own past. No real ledger is read.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.openai_image_ledger import (
    DuplicateAttemptError,
    LedgerError,
    OpenAIImageLedger,
)
from image_correction.openai_image_settings import OpenAIImageSettings
from image_correction.paths import ProjectPaths
from tests.unit.test_openai_image_ledger import FAR, jobs
from tests.unit.test_openai_image_settings import approve, block, sha


def earlier_digest(profile: OpenAIImageSettings, releases: int) -> str:
    """The profile digest as the release that many steps back computed it."""
    steps = (
        ("reference_generation",),
        ("candidate_concurrency",),
        ("edit_source_orientation", "reference_transfer"),
        ("qualification_evidence", "max_mask_bytes"),
    )
    known = profile.model_dump(mode="json")
    for name in [name for step in steps[:releases] for name in step]:
        del known[name]
    del known["window"]["job_manifest_path"], known["window"]["job_manifest_sha256"]
    return sha(json.dumps(known, sort_keys=True, separators=(",", ":")))


def write_first_layout(
    root: Path, profile: OpenAIImageSettings, manifest: str, debits: Sequence[str]
) -> None:
    """The ledger, witness and pin file of an earlier release, one closed call per name."""
    window = profile.window
    caps = {
        "arm_id": window.arm_id,
        "authorizing_decision": window.authorizing_decision,
        "max_calls": window.max_calls,
        "max_calls_per_job": window.max_calls_per_job,
    }
    limits, decision = sha(json.dumps(caps, sort_keys=True)), window.authorizing_decision
    path = ProjectPaths(root).root / profile.ledger.path
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            PRAGMA user_version=1;
            CREATE TABLE openai_image_windows (
                authorizing_decision TEXT PRIMARY KEY, arm_id TEXT NOT NULL UNIQUE,
                ceiling INTEGER NOT NULL, opened_at REAL NOT NULL);
            CREATE TABLE openai_image_calls (
                call_id TEXT PRIMARY KEY, authorizing_decision TEXT NOT NULL);
            CREATE TABLE openai_image_limits (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, authorizing_decision TEXT NOT NULL,
                event TEXT NOT NULL, limit_calls INTEGER, previous_calls INTEGER,
                used_calls INTEGER NOT NULL, changed_at REAL NOT NULL,
                profile_limits_sha256 TEXT NOT NULL, manifest_sha256 TEXT NOT NULL);
            CREATE TABLE openai_image_grant (instance TEXT, grant_hash TEXT, manifest TEXT);
            CREATE TABLE openai_image_attempts (
                call_id TEXT PRIMARY KEY, job TEXT NOT NULL, parent TEXT NOT NULL,
                ordinal INTEGER NOT NULL, operation TEXT NOT NULL, model TEXT NOT NULL,
                profile_sha256 TEXT NOT NULL, request_sha256 TEXT NOT NULL, state TEXT NOT NULL,
                outcome TEXT, response_sha256 TEXT, candidate_sha256 TEXT,
                UNIQUE(job, ordinal));
        """)
        db.execute("INSERT INTO openai_image_grant VALUES ('file-1',?,?)", (limits, manifest))
        if debits:
            db.execute(
                "INSERT INTO openai_image_windows VALUES (?,?,?,1.5)",
                (decision, window.arm_id, window.max_calls),
            )
            db.execute(
                "INSERT INTO openai_image_limits VALUES (1,?,'opened',?,NULL,0,1.5,?,?)",
                (decision, window.max_calls, limits, manifest),
            )
        for number, job in enumerate(debits):
            call, ordinal = f"old-{number}", list(debits[:number]).count(job)
            db.execute("INSERT INTO openai_image_calls VALUES (?,?)", (call, decision))
            db.execute(
                "INSERT INTO openai_image_attempts VALUES (?,?,?,?,'generation',?,?,?,'closed',"
                "'completed',?,?)",
                (call, job, job, ordinal, profile.model_id, "2" * 64, "3" * 64, "4" * 64, "5" * 64),
            )
    if debits:
        record = {
            "admitted": len(debits),
            "arm_id": window.arm_id,
            "authorizing_decision": decision,
            "ledger_instance_id": "file-1",
        }
        witness = path.with_name(f"{path.name}.arm-{decision}.witness")
        witness.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    pin = ProjectPaths(root).root / f"runs/openai-image-{decision}.window"
    pin.parent.mkdir(exist_ok=True)
    pin.write_bytes(f"{path.as_uri()} file-1 {manifest}".encode())


def owned(
    root: Path, *, releases: int = 2, debits: Sequence[str] = ("job-0",), count: int = 2
) -> OpenAIImageSettings:
    """An earlier release's ledger beside today's profile, whose manifest only got its digest."""
    profile = approve(root, block(), jobs(count))
    now = (root / profile.window.job_manifest_path).read_bytes()
    before = now.replace(
        profile.profile_sha256.encode(), earlier_digest(profile, releases).encode()
    )
    assert before != now
    write_first_layout(root, profile, hashlib.sha256(before).hexdigest(), debits)
    return profile


def opened(root: Path, profile: OpenAIImageSettings) -> OpenAIImageLedger:
    return OpenAIImageLedger(ProjectPaths(root), profile)


def spend(root: Path, profile: OpenAIImageSettings) -> dict[str, Any]:
    """Every debit, the window, its limit history and the witness. An upgrade keeps all of it."""
    path = root / profile.ledger.path
    with closing(sqlite3.connect(path)) as db:
        found: dict[str, Any] = {
            name: db.execute(f"SELECT {columns} FROM openai_image_{name} ORDER BY 1").fetchall()
            for name, columns in (
                ("windows", "*"),
                ("calls", "*"),
                ("limits", "*"),
                (
                    "attempts",
                    "call_id,job,parent,ordinal,operation,model,profile_sha256,request_sha256,"
                    "state,outcome,response_sha256,candidate_sha256",
                ),
            )
        }
    found["witness"] = {item.name: item.read_bytes() for item in path.parent.glob("*.witness")}
    return found


def binding(root: Path, profile: OpenAIImageSettings) -> tuple[Any, ...]:
    """What an upgrade changes: layout, columns, approval and pin. No helper file may remain."""
    with closing(sqlite3.connect(root / profile.ledger.path)) as db:
        columns = [row[1] for row in db.execute("PRAGMA table_info(openai_image_attempts)")]
        layout = db.execute("PRAGMA user_version").fetchone()[0]
        approval = db.execute("SELECT * FROM openai_image_grant").fetchall()
    pins = {item.name: item.read_bytes() for item in (root / "runs").glob("*.window*")}
    return layout, columns, approval, pins


def test_head_layout_two_ledger_keeps_its_calls_after_the_reference_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = block()
    draft = OpenAIImageSettings.model_validate(raw)
    prior_digest = earlier_digest(draft, 1)
    with monkeypatch.context() as prior:
        # The f82b0a18d layout-2 writer and approval differ only by this profile field.
        prior.setattr(OpenAIImageSettings, "profile_sha256", property(lambda _: prior_digest))
        old = approve(tmp_path, raw, jobs(2))
        ledger = opened(tmp_path, old)
        authorized = next(grant for grant in ledger.jobs.values() if grant.job_id == "job-0")
        (place,) = ledger.reserve(("held",), authorized, owner="test-owner", prior=0, deadline=FAR)
        with ledger.spending(place):
            ledger.debit("sent", authorized, ordinal=0, request_sha256="a" * 64, deadline=FAR)
        ledger.close_attempt(
            "sent", "completed", response_sha256="b" * 64, candidate_sha256="c" * 64
        )
        old_manifest = old.window.job_manifest_sha256
    before = spend(tmp_path, old)
    assert binding(tmp_path, old)[0] == 2
    new = approve(tmp_path, raw, jobs(2))
    assert old_manifest in new.earlier_manifest_sha256s(ProjectPaths(tmp_path))
    reopened = opened(tmp_path, new)
    assert reopened.remaining() == 29
    assert reopened.made("job-0", "c" * 64)
    assert spend(tmp_path, new) == before and binding(tmp_path, new)[0] == 2


@pytest.mark.parametrize("releases", [2, 3, 4])
def test_an_earlier_ledger_keeps_its_debits_under_the_new_approval(
    tmp_path: Path, releases: int
) -> None:
    profile = owned(tmp_path, releases=releases)
    before = spend(tmp_path, profile)
    ledger = opened(tmp_path, profile)
    assert (ledger.remaining(), ledger.attempts("job-0")) == (29, 1)
    assert ledger.made("job-0", "5" * 64)
    assert spend(tmp_path, profile) == before
    layout, columns, approval, pins = binding(tmp_path, profile)
    manifest = profile.window.job_manifest_sha256
    assert (layout, columns[-1], approval[0][0], approval[0][2]) == (2, "owner", "file-1", manifest)
    assert [pin.split()[1:] for pin in pins.values()] == [[b"file-1", manifest.encode()]]
    # The old job stays spent, and the remaining calls are usable.
    grants = {item.job_id: item for item in ledger.jobs.values()}
    with pytest.raises(DuplicateAttemptError):
        ledger.reserve(("x",), grants["job-0"], owner="o", prior=0, deadline=FAR)
    ledger.reserve(("y", "z"), grants["job-1"], owner="o", prior=0, deadline=FAR)
    assert ledger.release(("y",), grants["job-1"], owner="o") == 1
    assert opened(tmp_path, profile).remaining() == ledger.remaining() == 28


@settings(max_examples=25, deadline=None)
@given(
    debits=st.lists(st.sampled_from(["job-0", "job-1", "job-2"]), max_size=6),
    releases=st.integers(2, 4),
)
def test_no_upgrade_returns_or_invents_a_call(
    tmp_path_factory: pytest.TempPathFactory, debits: list[str], releases: int
) -> None:
    root = tmp_path_factory.mktemp("owned")
    profile = owned(root, releases=releases, debits=debits, count=3)
    before = spend(root, profile)
    ledger = opened(root, profile)
    assert ledger.remaining() == 30 - len(debits)
    assert {job: ledger.attempts(job) for job in debits} == {
        job: debits.count(job) for job in debits
    }
    assert spend(root, profile) == before


def reformatted(data: bytes) -> bytes:
    return json.dumps(json.loads(data), indent=2).encode()


@pytest.mark.parametrize(
    ("changes", "count", "edit"),
    [
        ({"window__max_calls": 31}, 2, None),
        ({"window__max_calls_per_job": 3}, 2, None),
        ({"window__arm_id": "another_arm"}, 2, None),
        ({"max_retries": 1}, 2, None),
        ({"edit_canvas": "source"}, 2, None),
        ({}, 3, None),
        ({}, 1, None),
        ({}, 2, reformatted),
    ],
    ids=["calls", "job-cap", "arm", "profile", "late", "new-job", "lost-job", "bytes"],
)
def test_any_other_difference_is_refused_and_changes_nothing(
    tmp_path: Path,
    changes: dict[str, Any],
    count: int,
    edit: Callable[[bytes], bytes] | None,
) -> None:
    profile = owned(tmp_path)
    before = spend(tmp_path, profile), binding(tmp_path, profile)
    raw = block(**changes)
    other = approve(tmp_path, raw, jobs(count))
    if edit is not None:
        path = tmp_path / other.window.job_manifest_path
        data = edit(path.read_bytes())
        path.write_bytes(data)
        raw = copy.deepcopy(raw)
        raw["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
        other = OpenAIImageSettings.model_validate(raw)
    with pytest.raises(LedgerError, match="other terms"):
        opened(tmp_path, other)
    assert (spend(tmp_path, profile), binding(tmp_path, profile)) == before


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM openai_image_attempts",
        "DELETE FROM openai_image_calls",
        "UPDATE openai_image_attempts SET state='cancelled'",
        "UPDATE openai_image_attempts SET state='reserved'",
        "PRAGMA user_version=3",
        "both",
        "pin",
    ],
)
def test_a_damaged_or_unknown_ledger_is_not_taken_over(tmp_path: Path, damage: str) -> None:
    profile = owned(tmp_path)
    if damage == "pin":
        (pin,) = (tmp_path / "runs").glob("*.window")
        pin.write_bytes(pin.read_bytes().replace(b"file-1", b"file-2"))
    else:
        with closing(sqlite3.connect(tmp_path / profile.ledger.path)) as db, db:
            for statement in (
                # An older copy agrees with itself. Only the witness knows of the later call.
                ("DELETE FROM openai_image_attempts", "DELETE FROM openai_image_calls")
                if damage == "both"
                else (damage,)
            ):
                db.execute(statement)
    before = spend(tmp_path, profile), binding(tmp_path, profile)
    with pytest.raises(LedgerError):
        opened(tmp_path, profile)
    assert (spend(tmp_path, profile), binding(tmp_path, profile)) == before


@pytest.mark.parametrize("stage", ["before-pin", "after-pin"])
def test_an_interrupted_upgrade_loses_nothing_and_is_finished_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    profile = owned(tmp_path)
    before, (layout, columns, approval, pins) = (
        spend(tmp_path, profile),
        binding(tmp_path, profile),
    )
    replace = os.replace

    def stop(source: Any, target: Any) -> None:
        if stage == "after-pin":
            replace(source, target)
        raise OSError("test-owned stop")

    with monkeypatch.context() as broken:
        broken.setattr(os, "replace", stop)
        with pytest.raises(LedgerError):
            opened(tmp_path, profile)
    found = binding(tmp_path, profile)
    assert found[:3] == (layout, columns, approval)
    assert (found[3] == pins) == (stage == "before-pin")
    assert opened(tmp_path, profile).remaining() == 29
    assert spend(tmp_path, profile) == before


def test_two_processes_can_upgrade_at_once(tmp_path: Path) -> None:
    profile = owned(tmp_path)
    barrier = threading.Barrier(2)

    def enter(_: int) -> int:
        barrier.wait(timeout=30)
        return opened(tmp_path, profile).remaining()

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(enter, range(2))) == [29, 29]


def test_profiles_of_one_window_are_upgraded_one_after_another(tmp_path: Path) -> None:
    first = approve(tmp_path, block(), jobs(2))
    second = approve(tmp_path, block(model_id="gpt-image-2.6-sunburst"), jobs(2))
    new = [item.profile_sha256 for item in (first, second)]
    old = [earlier_digest(item, 2) for item in (first, second)]
    path = tmp_path / first.window.job_manifest_path

    def pinned(model: str, profiles: list[str]) -> OpenAIImageSettings:
        return approve(tmp_path, block(model_id=model), jobs(2), profiles=profiles)

    pinned(first.model_id, old)
    write_first_layout(tmp_path, first, hashlib.sha256(path.read_bytes()).hexdigest(), ["job-0"])
    # Both digests at once is no longer the approved list with one digest replaced.
    with pytest.raises(LedgerError, match="other terms"):
        opened(tmp_path, pinned(first.model_id, new))
    assert opened(tmp_path, pinned(first.model_id, [new[0], old[1]])).remaining() == 29
    assert opened(tmp_path, pinned(second.model_id, new)).remaining() == 29
    assert opened(tmp_path, pinned(first.model_id, new)).remaining() == 29


def test_a_new_ledger_carries_the_layout_number_that_earlier_releases_refuse(
    tmp_path: Path,
) -> None:
    profile = approve(tmp_path, block(), jobs(1))
    ledger = opened(tmp_path, profile)
    assert binding(tmp_path, profile)[0] == 2
    # A later release that moves the file on ends the use of an already open handle too.
    with closing(sqlite3.connect(tmp_path / profile.ledger.path)) as db, db:
        db.execute("PRAGMA user_version=3")
    with pytest.raises(LedgerError, match="another layout"):
        ledger.remaining()
