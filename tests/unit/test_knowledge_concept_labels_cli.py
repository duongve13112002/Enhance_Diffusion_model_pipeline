"""set-concept-labels, backup-store and verify-concept-labels on scratch stores (R-225).

Every test builds its own store below the test directory; the live store is never touched.
The terminal is a ScriptedConsole (a labelled test double), so the PIN gate runs for real.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from image_correction import knowledge_store_backup as store_backup
from image_correction.knowledge_concept_labels import (
    ConceptLabelEntry,
    ConceptLabelError,
    LabelChange,
    plan_changes,
    revised_records,
    utc_now,
)
from image_correction.knowledge_contracts import (
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    KnowledgeRecordKind,
    ReviewState,
)
from image_correction.knowledge_curator_cli import (
    EXIT_FAILED,
    EXIT_OK,
    EXIT_REFUSED,
    _print_json,
)
from image_correction.knowledge_curator_import import concept_id_for
from image_correction.knowledge_curator_pin import PinVault
from image_correction.knowledge_store import KnowledgeStore
from tests.knowledge_curator_support import EXAMPLE_PROFILE, TEST_PIN, ScriptedConsole
from tests.unit.test_knowledge_curator_review import (
    CURATOR,
    _cli,
    _config_variant,
    _group_of,
    _infor_source,
    _runtime,
    _states,
    _store,
    _variant,
    make_curator_project,
)

BANH = "Bánh bột lọc"
HAU = "Hầu đồng"
BANH_ID = concept_id_for(BANH)
HAU_ID = concept_id_for(HAU)
HAU_NEW = "Hầu đồng nghi lễ"
ROWS = [
    (BANH_ID, BANH, BANH, "Bánh lọc"),
    (BANH_ID, BANH, BANH, "Bánh bột lọc Huế"),
    (HAU_ID, HAU, HAU_NEW, "Hầu bóng"),
    (HAU_ID, HAU, HAU_NEW, "Lên đồng"),
]
QUOTE = "Tui đồng ý với suggest bạn nha"


@dataclass
class Setup:
    root: Path
    profile: str
    plain: str
    table_sha: str
    source: Path


def _write_table(root: Path, rows: list[tuple[str, str, str, str]], tag: str) -> tuple[str, str]:
    lines = ["concept_id,previous_label,preferred_label,alias", *(",".join(r) for r in rows)]
    table = ("\n".join(lines) + "\n").encode("utf-8")
    folder = root / "evaluation-data" / f"scratch-{tag}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "table.csv").write_bytes(table)
    table_sha = hashlib.sha256(table).hexdigest()
    approval = json.dumps(
        {
            "schema": "concept-labels-approval-v1",
            "table_file": "table.csv",
            "table_sha256": table_sha,
            "decisions": [{"decision": 436, "date": "2026-10-21", "quote": QUOTE, "scope": "test"}],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    (folder / "approval.json").write_bytes(approval)
    return table_sha, hashlib.sha256(approval).hexdigest()


def _labels_profile(
    root: Path, rows: list[tuple[str, str, str, str]], name: str = "labels.yaml"
) -> tuple[str, str]:
    tag = name.removesuffix(".yaml")
    table_sha, approval_sha = _write_table(root, rows, tag)

    def edit(payload: dict[str, Any]) -> None:
        section = payload["knowledge_curator_import"]["concept_labels"]
        section.update(
            table_file=f"evaluation-data/scratch-{tag}/table.csv",
            table_sha256=table_sha,
            approval_file=f"evaluation-data/scratch-{tag}/approval.json",
            approval_sha256=approval_sha,
        )

    return _variant(root, EXAMPLE_PROFILE, name, edit), table_sha


def _infor(setup_root: Path, source: Path, profile: str, *extra: str) -> int:
    return _cli(
        setup_root,
        "import-infor",
        "--source",
        str(source),
        "--rights-class",
        "rnd_noncommercial",
        *extra,
        profile_path=profile,
    )


def _setup(
    project_root: Path,
    project_tmp: Path,
    *,
    approve: bool = True,
    rows: list[tuple[str, str, str, str]] | None = None,
) -> Setup:
    root = make_curator_project(project_root, project_tmp)
    source = _infor_source(project_root, root)
    plain = _variant(
        root,
        EXAMPLE_PROFILE,
        "plain.yaml",
        lambda p: p["knowledge_curator_import"].__setitem__("concept_labels", None),
    )
    assert _infor(root, source, plain) == EXIT_OK
    if approve:
        for label in (BANH, HAU):
            group = _group_of(root, label)
            assert _cli(root, "decide", "--curator", CURATOR, "--group", group, "--approve") == 0
    profile, table_sha = _labels_profile(root, rows or ROWS)
    return Setup(root, profile, plain, table_sha, source)


@pytest.fixture
def setup(project_root: Path, project_tmp: Path) -> Setup:
    return _setup(project_root, project_tmp)


def _set(
    s: Setup,
    *extra: str,
    console: ScriptedConsole | None = None,
    curator: str = CURATOR,
    sha: str | None = None,
    **kwargs: Any,
) -> int:
    return _cli(
        s.root,
        "set-concept-labels",
        "--curator",
        curator,
        "--expect-sha256",
        sha or s.table_sha,
        *extra,
        console=console,
        profile_path=kwargs.pop("profile_path", s.profile),
        **kwargs,
    )


def _heads(root: Path) -> dict[str, tuple[str, int]]:
    records = _store(root).list_current(500, require_complete=True)
    return {r.record_id: (r.version_id, r.revision_number) for r in records}


def _head(root: Path, record_id: str) -> KnowledgeRecord:
    return next(
        r for r in _store(root).list_current(500, require_complete=True) if r.record_id == record_id
    )


def _audit_count(root: Path) -> int:
    return len(_store(root).list_audit_events(500))


def _concept(record: KnowledgeRecord) -> Any:
    assert isinstance(record.payload, ConceptPayload)
    return record.payload.concept


def _database(root: Path) -> Path:
    path = Path(_runtime(root).database_path)
    return path if path.is_absolute() else root / path


def _json_out(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)  # type: ignore[no-any-return]


# --- authorization: only the human, only at a terminal, only with the PIN -----------------


def test_apply_writes_one_active_revision_per_concept_after_the_pin(setup: Setup) -> None:
    before = _heads(setup.root)
    audit = _audit_count(setup.root)
    old = {rid: _head(setup.root, rid) for rid in (BANH_ID, HAU_ID)}
    console = ScriptedConsole(TEST_PIN)
    assert _set(setup, console=console) == EXIT_OK
    assert len(console.prompts) == 1
    after = _heads(setup.root)
    assert {rid for rid in after if after[rid] != before[rid]} == {BANH_ID, HAU_ID}
    assert _audit_count(setup.root) == audit + 2
    for rid, label, aliases in (
        (BANH_ID, BANH, ["Bánh bột lọc Huế", "Bánh lọc"]),
        (HAU_ID, HAU_NEW, ["Hầu bóng", "Lên đồng"]),
    ):
        new = _head(setup.root, rid)
        assert (new.lifecycle_state, new.review.state) == (
            KnowledgeLifecycleState.ACTIVE,
            ReviewState.APPROVED,
        )
        assert new.review.reviewed_by == new.created_by == CURATOR
        assert new.revision_number == old[rid].revision_number + 1
        assert new.revision_of == old[rid].version_id and new.version_id != old[rid].version_id
        assert new.record_id == rid and new.kind is KnowledgeRecordKind.CONCEPT
        assert (_concept(new).preferred_label, sorted(_concept(new).labels.values())) == (
            label,
            aliases,
        )
        # Nothing but the version, label and aliases moved.
        left = _concept(old[rid]).model_dump(mode="json")
        right = _concept(new).model_dump(mode="json")
        for key in ("version_id", "preferred_label", "labels"):
            left.pop(key), right.pop(key)
        assert left == right
        assert new.domain == old[rid].domain
        reason = new.review.reason or ""
        assert QUOTE in reason and setup.table_sha in reason
    events = _store(setup.root).list_audit_events(500)
    assert sum(1 for e in events if e.actor_id == CURATOR) >= 2


def test_every_other_record_keeps_its_head_including_the_approved_assertions(setup: Setup) -> None:
    before = _heads(setup.root)
    assert _set(setup) == EXIT_OK
    after = _heads(setup.root)
    assert {r for r in after if after[r] != before[r]} == {BANH_ID, HAU_ID}
    kinds = {r.kind for r in _store(setup.root).list_current(500, require_complete=True)}
    assert KnowledgeRecordKind.ASSERTION in kinds


def test_the_relabel_keeps_the_concept_id(setup: Setup) -> None:
    assert _set(setup) == EXIT_OK
    new = _head(setup.root, HAU_ID)
    assert new.record_id == HAU_ID == concept_id_for(HAU) != concept_id_for(HAU_NEW)
    assert _concept(new).preferred_label == HAU_NEW


@pytest.mark.parametrize(
    ("curator", "interactive"),
    [
        (CURATOR, False),
        ("claude-haiku-5-5-agent-review", True),
        ("not-in-profile", True),
        ("curator-import-tool", True),
        ("LOCAL-CURATOR", True),
    ],
)
def test_agents_unlisted_ids_and_sessions_without_a_terminal_write_nothing(
    setup: Setup, curator: str, interactive: bool
) -> None:
    before, audit = _heads(setup.root), _audit_count(setup.root)
    console = ScriptedConsole(TEST_PIN, interactive=interactive)
    assert _set(setup, console=console, curator=curator) == EXIT_REFUSED
    assert console.prompts == []
    assert (_heads(setup.root), _audit_count(setup.root)) == (before, audit)


def test_revisions_are_authored_and_approved_by_the_curator_not_the_previous_author(
    setup: Setup,
) -> None:
    head = _head(setup.root, BANH_ID)
    other = head.model_copy(update={"created_by": "someone-else"})
    entry = ConceptLabelEntry(BANH_ID, BANH, BANH, ("Bánh lọc",))
    (record,) = revised_records(
        (LabelChange(entry, other, "apply"),), curator_id=CURATOR, reason="r", now=utc_now()
    )
    assert record.created_by == record.review.reviewed_by == CURATOR
    assert record.revision_of == head.version_id and record.lifecycle_state.value == "active"


def test_an_agent_written_curator_id_in_both_profiles_is_still_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    agent = "claude-haiku-5-5-agent-review"
    profile = _variant(
        setup.root,
        setup.profile,
        "agent-labels.yaml",
        lambda p: p["knowledge_curator_import"].update(
            curator_ids=[agent], refused_identity_patterns=[f"^{agent}$"]
        ),
    )
    config = _config_variant(setup.root, "agent-config.yaml", gateway=False, actor=agent)
    console = ScriptedConsole(TEST_PIN)
    before = _heads(setup.root)
    capsys.readouterr()
    assert _set(setup, console=console, curator=agent, profile_path=profile, config=config) == (
        EXIT_REFUSED
    )
    # Decision 628 uses the configured pattern at the identity gate.
    error = capsys.readouterr().err
    assert "CuratorIdentityError" in error
    assert "the curator id matches a refused identity pattern" in error
    assert console.prompts == [] and _heads(setup.root) == before


def test_wrong_pins_write_nothing_and_lock_the_command(setup: Setup) -> None:
    before = _heads(setup.root)
    wrong = ScriptedConsole(*(f"wrong pin {n:03d}" for n in range(12)))
    assert _set(setup, console=wrong) == EXIT_REFUSED
    assert _heads(setup.root) == before
    right = ScriptedConsole(TEST_PIN)
    assert _set(setup, console=right) == EXIT_REFUSED
    assert right.prompts == []
    assert _heads(setup.root) == before


def test_there_is_no_pin_flag_and_an_environment_pin_is_ignored(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit) as raised:
        _set(setup, "--pin", TEST_PIN)
    assert raised.value.code == 2
    for name in ("CURATOR_PIN", "PIN", "KNOWLEDGE_CURATOR_PIN"):
        monkeypatch.setenv(name, TEST_PIN)
    before = _heads(setup.root)
    assert _set(setup, console=ScriptedConsole("not the pin")) == EXIT_REFUSED
    assert _heads(setup.root) == before


def test_the_pin_is_checked_once_per_run_and_never_cached(setup: Setup) -> None:
    first = ScriptedConsole(TEST_PIN)
    assert _set(setup, console=first) == EXIT_OK and len(first.prompts) == 1
    # A second run has nothing to change, so it asks nothing; a changed table asks again.
    second = ScriptedConsole()
    assert _set(setup, console=second) == EXIT_OK and second.prompts == []
    profile, sha = _labels_profile(
        setup.root, [(BANH_ID, BANH, BANH, "Bánh lọc"), *ROWS[2:]], name="labels-2.yaml"
    )
    third = ScriptedConsole()
    assert _set(setup, console=third, profile_path=profile, sha=sha) == EXIT_REFUSED
    assert third.prompts == []  # a table that no longer matches the store is refused first


def test_the_pin_gate_precedes_every_store_write(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    original_create = KnowledgeStore.create_versions
    original_verify = PinVault.verify

    def verify(self: PinVault, console: Any, **kwargs: Any) -> None:
        order.append("pin")
        original_verify(self, console, **kwargs)

    def create(self: KnowledgeStore, *args: Any, **kwargs: Any) -> Any:
        order.append("write")
        return original_create(self, *args, **kwargs)

    monkeypatch.setattr(PinVault, "verify", verify)
    monkeypatch.setattr(KnowledgeStore, "create_versions", create)
    assert _set(setup) == EXIT_OK
    assert order == ["pin", "write"]


def test_a_gateway_profile_is_refused(setup: Setup) -> None:
    config = _config_variant(setup.root, "gateway.yaml", gateway=True, actor=None)
    console = ScriptedConsole(TEST_PIN)
    before = _heads(setup.root)
    assert _set(setup, console=console, config=config) == EXIT_REFUSED
    assert console.prompts == [] and _heads(setup.root) == before


def test_expect_sha256_is_required_and_must_equal_the_profile_pin(setup: Setup) -> None:
    before = _heads(setup.root)
    with pytest.raises(SystemExit):
        _cli(setup.root, "set-concept-labels", "--curator", CURATOR, profile_path=setup.profile)
    console = ScriptedConsole(TEST_PIN)
    assert _set(setup, console=console, sha="0" * 64) == EXIT_REFUSED
    assert console.prompts == [] and _heads(setup.root) == before


def test_a_profile_without_a_label_table_is_refused(setup: Setup) -> None:
    before = _heads(setup.root)
    console = ScriptedConsole(TEST_PIN)
    assert _set(setup, console=console, profile_path=setup.plain) == EXIT_REFUSED
    assert console.prompts == [] and _heads(setup.root) == before


def test_a_table_changed_after_the_profile_pin_is_refused(setup: Setup) -> None:
    table = setup.root / "evaluation-data" / "scratch-labels" / "table.csv"
    assert table.is_file()
    table.write_text(
        table.read_text(encoding="utf-8") + f"{HAU_ID},{HAU},{HAU_NEW},extra\n", encoding="utf-8"
    )
    console = ScriptedConsole(TEST_PIN)
    before = _heads(setup.root)
    assert _set(setup, console=console) == EXIT_REFUSED
    assert console.prompts == [] and _heads(setup.root) == before


# --- dry run, report, idempotency ---------------------------------------------------------


def test_dry_run_reports_the_plan_without_a_prompt_or_a_write(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    before, audit = _heads(setup.root), _audit_count(setup.root)
    console = ScriptedConsole(interactive=False)
    capsys.readouterr()
    assert _set(setup, "--dry-run", "--report", "plan.json", console=console) == EXIT_OK
    report = json.loads((setup.root / "plan.json").read_text(encoding="utf-8"))
    assert report["status"] == "dry_run" and report["pending"] == 2
    assert {c["concept_id"] for c in report["concepts"]} == {BANH_ID, HAU_ID}
    assert report["table_sha256"] == setup.table_sha
    assert console.prompts == []
    assert (_heads(setup.root), _audit_count(setup.root)) == (before, audit)


def test_a_second_run_is_unchanged_and_writes_nothing(setup: Setup) -> None:
    assert _set(setup) == EXIT_OK
    after, audit = _heads(setup.root), _audit_count(setup.root)
    console = ScriptedConsole(interactive=False)
    assert _set(setup, "--report", "again.json", console=console) == EXIT_OK
    assert json.loads((setup.root / "again.json").read_text(encoding="utf-8"))["status"] == (
        "unchanged"
    )
    assert (_heads(setup.root), _audit_count(setup.root)) == (after, audit)


# --- scope: refusals leave the store untouched --------------------------------------------


def _refused_without_change(setup: Setup, capsys: pytest.CaptureFixture[str], code: str) -> None:
    before, audit = _heads(setup.root), _audit_count(setup.root)
    console = ScriptedConsole(TEST_PIN)
    capsys.readouterr()
    assert _set(setup, console=console) == EXIT_REFUSED
    assert code in capsys.readouterr().err
    assert console.prompts == []
    assert (_heads(setup.root), _audit_count(setup.root)) == (before, audit)


def test_a_concept_missing_from_the_store_refuses_the_whole_batch(
    project_root: Path, project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [*ROWS, ("concept-0123456789abcdef", "Ghost", "Ghost", "boo")]
    _refused_without_change(_setup(project_root, project_tmp, rows=rows), capsys, "concept_missing")


def test_a_draft_concept_is_refused(
    project_root: Path, project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(project_root, project_tmp, approve=False)
    _refused_without_change(s, capsys, "concept_not_active")
    assert _states(_store(s.root)) == {("draft", "pending_review"): 17}


def test_a_head_that_is_not_the_approved_starting_point_is_refused(
    project_root: Path, project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [(BANH_ID, "Another label", BANH, "Bánh lọc"), *ROWS[2:]]
    _refused_without_change(_setup(project_root, project_tmp, rows=rows), capsys, "unexpected_head")


def test_an_alias_owned_by_another_concept_in_the_store_is_refused(
    project_root: Path, project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [(BANH_ID, BANH, BANH, HAU)]
    _refused_without_change(
        _setup(project_root, project_tmp, rows=rows), capsys, "collides_with_store"
    )


def test_a_batch_where_only_some_concepts_are_done_is_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    profile, sha = _labels_profile(setup.root, ROWS[:2], name="banh-only.yaml")
    assert _set(setup, profile_path=profile, sha=sha) == EXIT_OK
    capsys.readouterr()
    assert _set(setup) == EXIT_REFUSED
    assert "mixed_state" in capsys.readouterr().err


def test_a_batch_over_the_transaction_cap_is_refused_whole(setup: Setup) -> None:
    heads = _store(setup.root).list_current(500, require_complete=True)
    entries = [
        ConceptLabelEntry(BANH_ID, BANH, BANH, ("Bánh lọc",)),
        ConceptLabelEntry(HAU_ID, HAU, HAU_NEW, ("Hầu bóng",)),
    ]
    with pytest.raises(ConceptLabelError) as raised:
        plan_changes(entries, heads, max_records_per_transaction=1)
    assert raised.value.code == "transaction_too_large"
    assert len(plan_changes(entries, heads, max_records_per_transaction=2)) == 2


def test_a_non_concept_record_is_refused(setup: Setup) -> None:
    heads = _store(setup.root).list_current(500, require_complete=True)
    other = next(h for h in heads if h.kind is not KnowledgeRecordKind.CONCEPT)
    with pytest.raises(ConceptLabelError) as raised:
        plan_changes(
            [ConceptLabelEntry(other.record_id, "x", "x", ())], heads, max_records_per_transaction=9
        )
    assert raised.value.code == "not_a_concept"


def test_a_head_that_moves_during_the_prompt_aborts_the_whole_transaction(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = PinVault.verify
    state: dict[str, str] = {}

    def verify_then_race(self: PinVault, console: Any, **kwargs: Any) -> None:
        original(self, console, **kwargs)
        head = _head(setup.root, BANH_ID)
        racer = ConceptLabelEntry(BANH_ID, BANH, BANH, ("Racer",))
        record = revised_records(
            (LabelChange(racer, head, "apply"),), curator_id=CURATOR, reason="race", now=utc_now()
        )
        _store(setup.root).create_versions(
            record,
            actor_id=CURATOR,
            idempotency_key="race-1",
            expected_heads={BANH_ID: head.version_id},
        )
        state["racer"] = record[0].version_id

    before_hau = _head(setup.root, HAU_ID).version_id
    monkeypatch.setattr(PinVault, "verify", verify_then_race)
    assert _set(setup) == EXIT_REFUSED
    assert _head(setup.root, BANH_ID).version_id == state["racer"]
    assert _head(setup.root, HAU_ID).version_id == before_hau  # all-or-nothing


def _dump(root: Path) -> dict[str, list[str]]:
    """Every row of every table of the store database, for an exact before/after comparison."""

    connection = sqlite3.connect(f"{_database(root).resolve().as_uri()}?mode=ro", uri=True)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        return {
            table: sorted(map(repr, connection.execute(f"SELECT * FROM {table}").fetchall()))
            for table in tables
        }
    finally:
        connection.close()


def test_a_crash_on_a_later_record_leaves_no_partial_state(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One transaction for the whole batch: a failure while the second record is written must also
    # undo the first (a per-record transaction would leave one concept relabelled).
    baseline = _dump(setup.root)
    calls = {"count": 0}
    original = KnowledgeStore._insert_audit

    def crash_on_second(connection: Any, event: Any) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("simulated crash while the second record is written")
        original(connection, event)

    with monkeypatch.context() as patch:
        patch.setattr(KnowledgeStore, "_insert_audit", staticmethod(crash_on_second))
        with pytest.raises(RuntimeError, match="second record"):
            _set(setup)
    assert calls["count"] == 2
    assert _dump(setup.root) == baseline
    # Nothing is stuck: the same command now applies both concepts.
    assert _set(setup) == EXIT_OK
    assert _head(setup.root, BANH_ID).revision_number == 3
    assert _head(setup.root, HAU_ID).revision_number == 3


# --- the console shows the Vietnamese labels the command sheet tells the user to look for -----


def test_the_console_report_shows_readable_vietnamese(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert _set(setup, "--dry-run") == EXIT_OK
    out = capsys.readouterr().out
    assert HAU_NEW in out and "\\u" not in out
    assert json.loads(out)["status"] == "dry_run"


def test_the_report_file_is_utf8_with_readable_vietnamese(setup: Setup) -> None:
    assert _set(setup, "--dry-run", "--report", "plan.json") == EXIT_OK
    raw = (setup.root / "plan.json").read_bytes()
    assert HAU_NEW.encode("utf-8") in raw
    assert json.loads(raw.decode("utf-8"))["pending"] == 2


def test_a_console_that_cannot_encode_the_labels_gets_valid_escaped_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = io.BytesIO()
    console = io.TextIOWrapper(sink, encoding="ascii", write_through=True)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", console)
        _print_json({"label": HAU_NEW})
    text = sink.getvalue().decode("ascii")
    assert "\\u" in text and json.loads(text) == {"label": HAU_NEW}


# --- import-infor binding: relabel in place, re-import neither duplicates nor refuses ----


def test_a_fresh_import_with_the_table_creates_the_final_labels_and_the_same_concept_id(
    project_root: Path, project_tmp: Path
) -> None:
    root = make_curator_project(project_root, project_tmp)
    source = _infor_source(project_root, root)
    profile, _ = _labels_profile(root, ROWS)
    assert _infor(root, source, profile) == EXIT_OK
    hau = _head(root, HAU_ID)
    assert hau.lifecycle_state is KnowledgeLifecycleState.DRAFT
    assert _concept(hau).preferred_label == HAU_NEW
    assert sorted(_concept(hau).labels.values()) == ["Hầu bóng", "Lên đồng"]
    assert (
        _concept(hau).version_id
        == ConceptLabelEntry(HAU_ID, HAU, HAU_NEW, ("Hầu bóng", "Lên đồng")).version_id
    )


def test_reimport_after_the_relabel_neither_duplicates_nor_conflicts(setup: Setup) -> None:
    assert _set(setup) == EXIT_OK
    heads, audit = _heads(setup.root), _audit_count(setup.root)
    assert _infor(setup.root, setup.source, setup.profile, "--report", "re.json") == EXIT_OK
    report = json.loads((setup.root / "re.json").read_text(encoding="utf-8"))
    assert report["records_created"] == 0 and not report["conflicts"]
    assert (_heads(setup.root), _audit_count(setup.root)) == (heads, audit)


def test_a_folder_named_by_the_new_label_is_bound_to_the_same_concept_id(setup: Setup) -> None:
    assert _set(setup) == EXIT_OK
    heads = _heads(setup.root)
    renamed = setup.root / "renamed"
    shutil.copytree(setup.source / "hau_dong", renamed / "hau_dong")
    info = renamed / "hau_dong" / "infor.txt"
    body = info.read_text(encoding="utf-8").partition("\n")[2]
    info.write_text(f"{HAU_NEW}\n{body}", encoding="utf-8")
    # The edited infor.txt changes the provenance records (their locator carries its digest), so
    # the import is a different one and may be refused; what matters is that the concept is not
    # duplicated under a second id.
    _infor(setup.root, renamed, setup.profile, "--dry-run", "--report", "renamed.json")
    report = json.loads((setup.root / "renamed.json").read_text(encoding="utf-8"))
    assert [d["concept_id"] for d in report["origin"]["drafts"]] == [HAU_ID]
    assert _heads(setup.root) == heads


def test_reimport_without_the_table_conflicts_with_the_relabelled_concept(setup: Setup) -> None:
    assert _set(setup) == EXIT_OK
    heads = _heads(setup.root)
    assert _infor(setup.root, setup.source, setup.plain) == EXIT_REFUSED
    assert _heads(setup.root) == heads


# --- backup, verify, rollback --------------------------------------------------------------


def _backup(s: Setup, name: str = ".tmp/backup-1") -> int:
    return _cli(s.root, "backup-store", "--dest", name, profile_path=s.profile)


def _verify(s: Setup, name: str, expect: str) -> int:
    return _cli(
        s.root,
        "verify-concept-labels",
        "--backup",
        name,
        "--expect",
        expect,
        profile_path=s.profile,
    )


def test_backup_writes_a_verified_manifest_and_refuses_an_existing_target(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert _backup(setup) == EXIT_OK
    manifest = _json_out(capsys)
    assert manifest["verified"] is True and manifest["integrity_check"] == ["ok"]
    assert manifest["counts"]["heads"] == len(_heads(setup.root))
    folder = setup.root / ".tmp" / "backup-1"
    digest = hashlib.sha256((folder / "knowledge.sqlite3").read_bytes()).hexdigest()
    assert manifest["database_sha256"] == digest
    assert (folder / "manifest.json").is_file() and (folder / "blobs").is_dir()
    assert _backup(setup) == EXIT_REFUSED


def test_a_failed_backup_removes_its_folder_so_the_same_destination_can_be_retried(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = setup.root / ".tmp" / "backup-1"

    def disk_full(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("simulated: no space left while copying the blobs")

    with monkeypatch.context() as patch:
        patch.setattr(store_backup.shutil, "copytree", disk_full)
        assert _backup(setup) == EXIT_REFUSED
    assert not folder.exists()
    assert _backup(setup) == EXIT_OK
    assert (folder / "manifest.json").is_file()


def test_an_unverified_backup_is_removed_and_names_the_problem(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = setup.root / ".tmp" / "backup-1"
    bad = {"files": 1, "bytes": 1, "name_digest_mismatches": 1}
    capsys.readouterr()
    with monkeypatch.context() as patch:
        patch.setattr(store_backup, "_blob_report", lambda _root: bad)
        assert _backup(setup) == EXIT_REFUSED
    assert "backup_unverified" in capsys.readouterr().err
    assert not folder.exists()
    assert _backup(setup) == EXIT_OK


def test_a_backup_folder_that_cannot_be_removed_is_named_for_the_user(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("simulated copy failure")

    monkeypatch.setattr(store_backup.shutil, "copytree", refuse)
    monkeypatch.setattr(store_backup, "_discard", lambda _target: False)
    capsys.readouterr()
    assert _backup(setup) == EXIT_REFUSED
    err = capsys.readouterr().err
    assert "backup_not_cleaned" in err and "backup-1" in err and "delete it" in err


@pytest.mark.parametrize("destination", ["../outside", "/tmp-outside-the-project", "C:/outside"])
def test_backup_refuses_a_target_outside_the_project(setup: Setup, destination: str) -> None:
    assert _backup(setup, destination) == EXIT_REFUSED


def test_verify_proves_the_unchanged_and_the_changed_state(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _backup(setup) == EXIT_OK
    assert _verify(setup, ".tmp/backup-1", "unchanged") == EXIT_OK
    assert _verify(setup, ".tmp/backup-1", "changed") == EXIT_FAILED
    assert _set(setup) == EXIT_OK
    capsys.readouterr()
    assert _verify(setup, ".tmp/backup-1", "changed") == EXIT_OK
    result = _json_out(capsys)
    assert result["status"] == "verified" and result["problems"] == []
    assert sorted(result["records_moved"]) == sorted([BANH_ID, HAU_ID])
    assert _verify(setup, ".tmp/backup-1", "unchanged") == EXIT_FAILED


def test_verify_flags_a_change_the_table_does_not_explain(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _backup(setup) == EXIT_OK
    assert _set(setup) == EXIT_OK
    head = _head(setup.root, BANH_ID)
    extra = ConceptLabelEntry(BANH_ID, BANH, BANH, ("Bánh lọc", "Bánh bột lọc Huế", "Sneaky"))
    record = revised_records(
        (LabelChange(extra, head, "apply"),), curator_id=CURATOR, reason="extra", now=utc_now()
    )
    _store(setup.root).create_versions(
        record,
        actor_id=CURATOR,
        idempotency_key="extra-1",
        expected_heads={BANH_ID: head.version_id},
    )
    capsys.readouterr()
    assert _verify(setup, ".tmp/backup-1", "changed") == EXIT_FAILED
    assert "revision is not previous + 1" in capsys.readouterr().out


def test_verify_refuses_a_tampered_backup(setup: Setup, capsys: pytest.CaptureFixture[str]) -> None:
    assert _backup(setup) == EXIT_OK
    with (setup.root / ".tmp" / "backup-1" / "knowledge.sqlite3").open("ab") as handle:
        handle.write(b"x")
    capsys.readouterr()
    assert _verify(setup, ".tmp/backup-1", "unchanged") == EXIT_FAILED
    assert "manifest digest" in capsys.readouterr().out


def test_verify_ignores_a_manifest_that_names_another_database(setup: Setup) -> None:
    assert _backup(setup) == EXIT_OK
    manifest_path = setup.root / ".tmp" / "backup-1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["database_file"] = "../../../outside.sqlite3"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _verify(setup, ".tmp/backup-1", "unchanged") == EXIT_OK


@pytest.mark.parametrize(
    "manifest_bytes",
    [
        b"[" * 70 + b"]" * 70,
        b" " * (store_backup._MANIFEST_MAX_BYTES + 1),
    ],
    ids=["nested-too-deep", "over-the-byte-bound"],
)
def test_verify_refuses_a_manifest_beyond_the_json_bounds(
    setup: Setup, manifest_bytes: bytes
) -> None:
    assert _backup(setup) == EXIT_OK
    (setup.root / ".tmp" / "backup-1" / "manifest.json").write_bytes(manifest_bytes)
    assert _verify(setup, ".tmp/backup-1", "unchanged") == EXIT_REFUSED


def test_a_stored_record_nested_beyond_the_bound_is_a_problem_not_a_crash() -> None:
    entry = ConceptLabelEntry(BANH_ID, BANH, BANH, ("Bánh lọc",))
    deep = "[" * 70 + "]" * 70
    before = store_backup._Head("v1", 1, deep)
    after = store_backup._Head("v2", 2, deep)
    problems = store_backup._check_one(entry, before, after, None)  # type: ignore[arg-type]
    assert problems == [f"{BANH_ID}: a stored record is nested too deeply or not valid JSON text"]


def test_verify_needs_a_readable_backup_folder(setup: Setup) -> None:
    assert _verify(setup, ".tmp/not-there", "unchanged") == EXIT_REFUSED
    (setup.root / ".tmp" / "empty").mkdir()
    assert _verify(setup, ".tmp/empty", "unchanged") == EXIT_REFUSED


def test_rollback_by_restoring_the_backup_file_returns_to_the_exact_state(
    setup: Setup,
) -> None:
    before = _heads(setup.root)
    audit = _audit_count(setup.root)
    assert _backup(setup) == EXIT_OK
    assert _set(setup) == EXIT_OK
    assert _heads(setup.root) != before
    database = _database(setup.root)
    # The manual rollback: services stopped, replace the file, remove its WAL side files.
    shutil.copyfile(setup.root / ".tmp" / "backup-1" / "knowledge.sqlite3", database)
    for suffix in ("-wal", "-shm"):
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    assert _verify(setup, ".tmp/backup-1", "unchanged") == EXIT_OK
    assert (_heads(setup.root), _audit_count(setup.root)) == (before, audit)
    # The restored store is usable and the same approved change can be applied again.
    assert _set(setup) == EXIT_OK
    assert _head(setup.root, HAU_ID).revision_number == 3


def test_the_backup_is_a_consistent_copy_of_a_wal_store(setup: Setup) -> None:
    assert _backup(setup) == EXIT_OK
    copy = setup.root / ".tmp" / "backup-1" / "knowledge.sqlite3"
    connection = sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT COUNT(*) FROM knowledge_heads").fetchone()[0] == len(
            _heads(setup.root)
        )
    finally:
        connection.close()
    assert not list(copy.parent.glob("knowledge.sqlite3-*"))
