"""Tests for decision_rows.py (shared reader), decisions_archive.py (move + verify) and their consumers.

Failure modes of moving rows out of DECISIONS_INDEX.md (decision 165, 263): a reader that only scans the live file
loses the moved rows; a missing, unpointed, duplicated or edited shard must fail closed; the move must be lossless.
"""

from __future__ import annotations

import importlib.util
import json
import re
from collections import Counter
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
NAME = "DECISIONS_INDEX-closed-20261123.md"
NAME2 = "DECISIONS_INDEX-closed-20261123b.md"


def load(name: str, alias: str | None = None) -> ModuleType:
    spec = importlib.util.spec_from_file_location(alias or name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dr = load("decision_rows", "dr_t")
da = load("decisions_applied", "da_t")
arch = load("decisions_archive", "arch_t")
recall = load("recall", "recall_t")


def row(n: int, marker: str = "applied: a.py", suffix: str = "", rule: str | None = None) -> str:
    return f"| {n}{suffix} | 2026-11-01 | {rule or f'Rule {n}.'} | {marker} |"


def shard_text(rows: list[str], manifest: str | None = "auto") -> str:
    if manifest == "auto":
        manifest = dr.manifest_line(rows)
    return arch.shard_text("Closed rows", "intro", rows, manifest)


def make_root(
    tmp_path: Path,
    live: list[str],
    shards: dict[str, str | bytes] | None = None,
    tokens: list[str] | None = None,
) -> Path:
    root = tmp_path / "root"
    (root / "tasks" / "archive").mkdir(parents=True)
    (root / "a.py").write_text("x", encoding="utf-8")
    shards = {} if shards is None else shards
    links = (
        [f"[s](archive/{n})" for n in shards] if tokens is None else [f"[s]({t})" for t in tokens]
    )
    (root / "tasks" / "DECISIONS_INDEX.md").write_text(
        arch.shard_text("Decisions Index", "\n\n".join(links), live, None),
        encoding="utf-8",
    )
    for name, content in shards.items():
        data = content if isinstance(content, bytes) else content.encode("utf-8")
        (root / "tasks" / "archive" / name).write_bytes(data)
    return root


def config(tmp_path: Path, **changes: object) -> Path:
    data = json.loads((TOOLS / "memory_hooks.json").read_text(encoding="utf-8"))
    data.update(changes)
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


GOOD = [row(650), row(651, suffix="b")]


def refusal_cases() -> dict[str, dict]:
    good = shard_text(GOOD)
    manifest = dr.manifest_line(GOOD)
    swap = lambda text, old, new: text.replace(old, new, 1)  # noqa: E731
    return {
        "missing_file": {"shards": {}, "tokens": [f"archive/{NAME}"]},
        "unpointed_shard": {"shards": {NAME: good}, "tokens": []},
        "duplicate_live_shard": {"live": [row(650)], "shards": {NAME: good}},
        "duplicate_shard_shard": {
            "shards": {NAME: good, NAME2: shard_text([row(651, suffix="b")])}
        },
        "malformed_date": {"shards": {NAME: swap(good, "2026-11-01", "2026-9-9")}},
        "date_range": {"shards": {NAME: swap(good, "2026-11-01", "2026-09-26/28")}},
        "bad_hash": {"shards": {NAME: swap(good, "sha256=", "sha256=0")}},
        "edited_row": {"shards": {NAME: swap(good, "Rule 650.", "Rule 650 edited.")}},
        "ids_mismatch": {"shards": {NAME: swap(good, "ids=650,651b", "ids=651b,650")}},
        "pending_marker": {"shards": {NAME: shard_text([row(650, marker="applied: pending")])}},
        "missing_marker": {"shards": {NAME: shard_text([row(650, marker="no marker here")])}},
        "no_manifest": {"shards": {NAME: shard_text(GOOD, manifest=None)}},
        "two_manifests": {"shards": {NAME: shard_text(GOOD, manifest=f"{manifest}\n{manifest}")}},
        "empty_shard": {"shards": {NAME: shard_text([], manifest=None)}},
        "malformed_manifest": {"shards": {NAME: swap(good, "<!-- manifest ", "<!-- manifest x ")}},
        "dotdot_pointer": {"shards": {}, "tokens": [f"archive/../x/{NAME}"]},
        "absolute_pointer": {"shards": {}, "tokens": [f"/tmp/{NAME}"]},
        "backslash_pointer": {"shards": {}, "tokens": [f"archive\\{NAME}"]},
        "bad_shard_name": {"shards": {}, "tokens": ["archive/DECISIONS_INDEX-closed-latest.md"]},
        "non_utf8": {"shards": {NAME: good.encode("utf-8") + b"\xff\xfe"}},
    }


@pytest.mark.parametrize("case", sorted(refusal_cases()))
def test_every_invalid_shard_fails_closed_in_every_reader(case, tmp_path, capsys) -> None:
    spec = refusal_cases()[case]
    root = make_root(tmp_path, spec.get("live", []), spec["shards"], spec.get("tokens"))
    with pytest.raises(dr.DecisionRowsError):
        dr.read_rows(root)
    assert da.main(["check", "--root", str(root), "--config", str(config(tmp_path))]) == 2
    assert "decisions_applied:" in capsys.readouterr().err
    with pytest.raises(recall.RecallError, match="closed-row shards"):
        recall.build_settled(root, root / ".tmp" / "settled.md", TOOLS / "memory_hooks.json")
    doc_id = load("doc_id_unique", "doc_id_t")
    live_text = (root / "tasks" / "DECISIONS_INDEX.md").read_text(encoding="utf-8")
    if case.startswith("duplicate"):  # doc_id_unique reports duplicates instead of raising
        assert doc_id.duplicate_decisions_all(root, live_text)
        return
    with pytest.raises(ValueError):  # a path-loaded copy of DecisionRowsError (a ValueError)
        doc_id.duplicate_decisions_all(root, live_text)


def test_valid_shard_rows_join_the_live_rows_in_every_reader(tmp_path, capsys) -> None:
    live = [row(700, marker="applied: pending"), row(701)]
    root = make_root(tmp_path, live, {NAME: shard_text(GOOD), NAME2: shard_text([row(640)])})
    rows = dr.read_rows(root)
    assert [r.source for r in rows[:2]] == ["tasks/DECISIONS_INDEX.md"] * 2
    assert [r.ident for r in dr.ordered(rows)] == ["640", "650", "651b", "700", "701"]
    assert da.main(["check", "--root", str(root), "--config", str(config(tmp_path))]) == 0
    assert "rows from" in capsys.readouterr().out
    out = root / ".tmp" / "settled.md"
    recall.build_settled(root, out, TOOLS / "memory_hooks.json")
    assert "Rule 650." in out.read_text(encoding="utf-8")


def test_override_first_decision_and_root_and_index_are_honoured(tmp_path, capsys) -> None:
    root = make_root(tmp_path, [row(700, marker="applied: pending")], {NAME: shard_text(GOOD)})
    (root / "a.py").unlink()  # shard rows cite a.py: unresolved, exactly as a live row would be
    rc = da.main(["check", "--root", str(root), "--config", str(config(tmp_path))])
    out = capsys.readouterr().out
    assert rc == 1 and f"tasks/archive/{NAME}:" in out and "unresolved" in out
    high = config(tmp_path, applied_from_decision=900)
    assert da.main(["check", "--root", str(root), "--config", str(high)]) == 0
    other = tmp_path / "other.md"
    other.write_text(
        f"[s](archive/{NAME})\n" + row(700, marker="applied: pending") + "\n", encoding="utf-8"
    )
    low = config(tmp_path, applied_from_decision=700)
    assert da.main(["check", "--root", str(root), "--index", str(other), "--config", str(low)]) == 0
    assert "pending 1 (700)" in capsys.readouterr().out


def test_a_stand_alone_index_ignores_the_shards_of_the_roots_own_index(tmp_path) -> None:
    root = make_root(tmp_path, [row(700, marker="applied: pending")], {NAME: shard_text(GOOD)})
    other = tmp_path / "idx.md"
    other.write_text(row(5, marker="applied: pending") + "\n", encoding="utf-8")
    assert [r.ident for r in dr.read_rows(root, other)] == ["5"]
    own = root / "tasks" / "DECISIONS_INDEX.md"
    assert [r.ident for r in dr.read_rows(root, own)] == ["700", "650", "651b"]
    own.write_text(
        own.read_text(encoding="utf-8").replace(f"archive/{NAME}", "archive/x"), encoding="utf-8"
    )
    with pytest.raises(dr.DecisionRowsError, match="no pointer"):
        dr.read_rows(root, own)


def test_counts_are_the_same_before_and_after_a_move(tmp_path) -> None:
    live = [row(650), row(651, suffix="b"), row(700, marker="applied: pending")]
    before_root = make_root(tmp_path / "b", live)
    after_root = make_root(tmp_path / "a", [live[2]], {NAME: shard_text(live[:2])})
    states = lambda r: Counter(x.state for x in da.scan_rows(dr.read_rows(r), 340, r))  # noqa: E731
    assert states(before_root) == states(after_root) == Counter(applied=2, pending=1)


def test_legacy_archive_overlap_is_not_a_duplicate(tmp_path) -> None:
    root = make_root(tmp_path, [row(650)], {NAME: shard_text([row(651)])})
    (root / "tasks" / "archive" / "DECISIONS_INDEX-applied-20261101.md").write_text(
        row(650) + "\n" + row(651) + "\n| 36 | 2026-09-26/28 | range | x |\n", encoding="utf-8"
    )
    assert [r.ident for r in dr.read_rows(root)] == ["650", "651"]


def test_crlf_bom_and_windows_checkouts_are_read(tmp_path) -> None:
    root = make_root(tmp_path, [row(700, marker="applied: pending")], {NAME: shard_text(GOOD)})
    shard = root / "tasks" / "archive" / NAME
    shard.write_bytes(b"\xef\xbb\xbf" + shard.read_bytes().replace(b"\n", b"\r\n"))
    assert [r.ident for r in dr.read_rows(root)] == ["700", "650", "651b"]


# ------------------------------------------------------------------ decisions_archive: move and verify


def everything(items: set[str]) -> set[str]:
    return set(items)


def index_text(rows: list[str]) -> str:
    return arch.shard_text("Decisions Index", "intro", rows, None)


def test_close_moves_only_applied_tracked_resolved_rows(tmp_path) -> None:
    rows = [
        row(650),
        row(651, marker="applied: pending"),
        row(652, marker="applied: ignored.py"),
        row(653, marker="applied: missing.py"),
        row(654, marker="no marker"),
        row(10),
    ]
    root = make_root(tmp_path, [])
    (root / "ignored.py").write_text("x", encoding="utf-8")
    text = index_text(rows)
    plan = arch.plan_close(text, 340, root, "20261123", lambda items: items - {"ignored.py"})
    assert plan is not None
    live, shard, ids = plan
    assert ids == ["650"]
    assert row(651, marker="applied: pending") in live and row(10) in live and row(650) not in live
    assert arch.verify_split(text, live, [shard], []) == []
    assert arch.plan_close(text, 340, root, "20261123", lambda items: set()) is None


LONG = "Word " * 80 + "`code span` and [a link](archive/x.md) end, never 12 calls"
FULL_NAME = "DECISIONS_INDEX-full-pending-20261123.md"


def applied_in_rule_cell_free(line: str) -> bool:
    """A generated rule may spell a marker word; such a row is not condensable (the tool refuses it)."""
    return da.parse_marker(line.split("|")[3])[0] == "missing"


def row_list(text: str) -> list[str]:
    return [x for x in text.split("\n") if dr.ROW_START.match(x)]


def condensed_plan(
    rows: list[str] | None = None, mapping: dict[str, str] | None = None
) -> tuple[str, str, str]:
    """(old index, live index, full shard) after a hand-written condensation of rows 700 and 701."""
    rows = rows or [
        row(700, marker="applied: pending", rule=LONG),
        row(701, marker="applied: pending", rule=LONG).replace("2026-11-01", "2026-11-05"),
        row(702, marker="applied: pending", rule="Short rule."),
        row(703, marker="applied: a.py", rule=LONG),
    ]
    text = index_text(rows)
    plan = arch.plan_condense(
        text, 340, mapping or {"700": "Never 12 calls.", "701": "Keep the 12 limit."}, "20261123"
    )
    assert plan is not None
    return text, plan[0], plan[1]


def test_condense_keeps_id_date_marker_and_archives_the_full_row() -> None:
    text, live, shard = condensed_plan()
    rows = row_list(text)
    assert row_list(shard) == rows[:2]  # only the mapped rows, verbatim
    assert rows[2] in live and rows[3] in live  # unmapped and applied rows are untouched
    before = [(r.ident, r.state, r.files) for r in da.scan(text, 340)]
    assert before == [(r.ident, r.state, r.files) for r in da.scan(live, 340)]
    assert arch.verify_split(text, live, [], [shard], [FULL_NAME]) == []
    line = next(x for x in live.split("\n") if x.startswith("| 700 "))
    assert (
        line.split("|")[3] == " Never 12 calls. [full] " and "[full]: archive/" + FULL_NAME in live
    )
    assert line.startswith("| 700 | 2026-11-01 |")  # id and date kept
    assert line.endswith("| applied: pending |")  # marker kept
    assert "| 2026-11-05 |" in next(x for x in live.split("\n") if x.startswith("| 701 "))


@pytest.mark.parametrize(
    ("ident", "text", "reason"),
    [
        ("702", "Far longer than the original cell, so it is refused as growth", "not shorter"),
        ("700", "Has | a pipe", "trimmed line"),
        ("700", " untrimmed", "trimmed line"),
        ("700", "", "trimmed line"),
        ("700", "two\nlines", "trimmed line"),
        ("703", "Applied rows are never condensed", "not pending"),
        ("999", "Unknown id", "not pending"),
    ],
)
def test_condense_refuses_a_bad_hand_written_text(ident, text, reason) -> None:
    rows = [
        row(700, marker="applied: pending", rule=LONG),
        row(702, marker="applied: pending", rule="Short."),
        row(703, marker="applied: a.py", rule=LONG),
    ]
    with pytest.raises(ValueError, match=reason):
        arch.plan_condense(index_text(rows), 340, {ident: text}, "20261123")


def test_condense_refuses_a_rule_cell_that_holds_the_marker() -> None:
    rows = [f"| 700 | 2026-11-01 | {LONG} applied: pending | |"]
    with pytest.raises(ValueError, match="marker sits in the rule cell"):
        arch.plan_condense(index_text(rows), 340, {"700": "Short."}, "20261123")


def test_condense_needs_a_map_and_refuses_a_second_run(tmp_path) -> None:
    root = make_root(tmp_path, [])
    argv = ["condense", "--root", str(root), "--date", "20261123", "--out", str(root / "o")]
    with pytest.raises(SystemExit):
        arch.main(argv)  # --map is required
    _, live, _ = condensed_plan()
    twice = {"700": "Never 12 calls."}  # a cell is never rewritten twice
    with pytest.raises(ValueError, match="not shorter"):
        arch.plan_condense(live, 340, twice, "20261124")


def test_verify_checks_the_full_target_of_every_condensed_row() -> None:
    text, live, shard = condensed_plan()
    assert arch.verify_split(text, live, [], [shard], [FULL_NAME]) == []
    # F2: a wrong or missing `[full]` target is a problem, even though the full shard exists
    definition = f"[full]: archive/{FULL_NAME}\n"

    def target_problems(changed_live: str) -> list[str]:
        found = arch.verify_split(text, changed_live, [], [shard], [FULL_NAME])
        return [p for p in found if "`[full]` target" in p]

    assert target_problems(live) == []
    assert target_problems(live.replace(definition, definition.replace("pending", "other")))
    assert target_problems(live.replace(definition, ""))
    assert target_problems(live.replace(definition, definition * 2))
    with pytest.raises(ValueError, match="file names"):
        arch.verify_split(text, live, [], [shard])
    # the target holds another row instead of the original, or none of the condensed id
    other = shard.replace("Word Word", "Word Other", 1)
    assert arch.verify_split(text, live, [], [other], [FULL_NAME]) != []
    moved = shard.replace("| 700 |", "| 790 |")
    assert arch.verify_split(text, live, [], [moved], [FULL_NAME]) != []


@pytest.mark.parametrize(
    "change",
    [
        ("| 2026-11-01 | Never", "| 2026-11-02 | Never"),  # the date of a condensed row
        ("[full] | applied: pending", "[full] | applied: a.py"),  # the marker
        ("| 700 |", "| 790 |"),  # the id
        ("Never 12 calls. [full]", "Never 12 calls."),  # the link is lost
    ],
)
def test_verify_detects_a_changed_condensed_row(change: tuple[str, str]) -> None:
    rows = [
        row(700, marker="applied: pending", rule=LONG),
        row(702, marker="applied: pending", rule="Short."),
    ]
    text, live, shard = condensed_plan(rows, {"700": "Never 12 calls."})
    bad = live.replace(*change)
    assert bad != live
    assert arch.verify_split(text, bad, [], [shard], [FULL_NAME]) != []


def test_writers_refuse_overwrite_and_bad_modes(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(arch, "tracked_files", lambda root, items: set(items))
    root = make_root(tmp_path, [row(650)])
    argv = ["close", "--root", str(root), "--date", "20261123", "--config", str(config(tmp_path))]
    assert arch.main(argv) == 2  # neither --out nor --apply
    assert arch.main([*argv, "--out", str(tmp_path / "outside")]) == 2  # outside the root
    bad_date = ["close", "--root", str(root), "--date", "2026-11-23", "--config", argv[-1]]
    assert arch.main([*bad_date, "--out", str(root / "o")]) == 2
    assert arch.main([*argv, "--out", str(root / "o")]) == 0 and (root / "o" / NAME).is_file()
    (root / "tasks" / "archive" / NAME).write_text("x", encoding="utf-8")
    assert arch.main([*argv, "--apply"]) == 2
    assert (root / "tasks" / "archive" / NAME).read_text(encoding="utf-8") == "x"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda live, shard: (live.replace(row(700, marker="applied: pending") + "\n", ""), shard),
        lambda live, shard: (live + row(700, marker="applied: pending") + "\n", shard),
        lambda live, shard: (live.replace("Rule 700.", "Rule 700 edited."), shard),
        lambda live, shard: (live, shard.replace("| 650 |", "| 650 |  ")),
        lambda live, shard: (live.replace("intro", "intro changed"), shard),
        lambda live, shard: (live + "stray paragraph\n", shard),
        lambda live, shard: (live.replace("intro\n", "", 1), shard),  # a lost non-row line
        # the lost line is the last non-row line: nothing after it shows up as a new line
        lambda live, shard: (live.replace("|---|---|---|---|\n", "", 1), shard),
        lambda live, shard: (live.replace("\n", "\r\n"), shard),
    ],
)
def test_verify_detects_every_single_change(mutate, tmp_path) -> None:
    root = make_root(tmp_path, [])
    old = index_text([row(650), row(700, marker="applied: pending")])
    live, shard, _ = arch.plan_close(old, 340, root, "20261123", everything)  # type: ignore[misc]
    assert arch.verify_split(old, live, [shard], []) == []
    bad_live, bad_shard = mutate(live, shard)
    assert arch.verify_split(old, bad_live, [bad_shard], []) != []


@pytest.mark.parametrize(
    "live_row",
    [
        "| 650 | not-a-date | non-strict live row with the id of a shard row | applied: a.py |",
        "| 650 |",
        "|650|2026-13-99 bad date|x|y|",
    ],
)
def test_a_non_strict_live_row_with_a_shard_id_is_refused(live_row, tmp_path) -> None:
    """F3: a live row that is not strict (so it is not parsed as a row) must still collide with a shard id."""
    root = make_root(tmp_path, [live_row], {NAME: shard_text([row(650)])})
    with pytest.raises(dr.DecisionRowsError, match="650"):
        dr.read_rows(root)


def test_size_counter_matches_the_session_hook(tmp_path) -> None:
    path = tmp_path / "i.md"
    path.write_bytes(b"\xef\xbb\xbfabc\xc3\xa9")
    assert arch.size_of(path) == 4  # BOM dropped, one character for the two-byte letter


# ------------------------------------------------------------------ properties (decision 130)


@pytest.fixture(scope="module")
def prop_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("prop")
    (root / "tasks" / "archive").mkdir(parents=True)
    (root / "f.py").write_text("x", encoding="utf-8")
    return root


word = st.text(alphabet="abcXYZ 0123.,:;-()[]`*_ékhông", min_size=0, max_size=400)
marker = st.sampled_from(["applied: f.py", "applied: pending", "applied: f.py, f.py", "none"])


@st.composite
def indexes(draw) -> tuple[list[str], str]:
    ids = draw(
        st.lists(
            st.tuples(st.integers(340, 420), st.sampled_from(["", "a", "b"])),
            unique=True,
            max_size=12,
        )
    )
    rows = []
    for number, suffix in ids:
        rule = draw(word).replace("|", "/")
        rows.append(
            f"| {number}{suffix} | 2026-11-0{draw(st.integers(1, 9))} | {rule} | {draw(marker)} | n |"
        )
    draw(st.randoms()).shuffle(rows)
    return rows, index_text(rows)


@given(example=indexes())
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=100)
def test_round_trip_property_close_and_condense(example, prop_root: Path) -> None:
    rows, text = example
    shard_path = prop_root / "tasks" / "archive" / NAME
    shard_path.unlink(missing_ok=True)
    plan = arch.plan_close(text, 340, prop_root, "20261123", everything)
    live = text
    shards: list[str] = []
    if plan is not None:
        live, shard, ids = plan
        shards = [shard]
        shard_path.write_text(shard, encoding="utf-8")
        assert len(ids) == len(set(ids))
    assert arch.verify_split(text, live, shards, []) == []
    merged = dr.rows_from_text(prop_root, live)
    assert Counter(r.line_text for r in merged) == Counter(rows)
    assert [(r.number, r.suffix) for r in dr.ordered(merged)] == sorted(
        (r.number, r.suffix) for r in merged
    )
    moved = {r.ident for r in merged if r.source != "tasks/DECISIONS_INDEX.md"}
    states = {r.ident: r.state for r in da.scan(text, 340, prop_root)}
    assert all(states[i] == "applied" for i in moved)
    # hand-written stand-in: every pending row whose cell is long enough becomes "Kept."
    mapping = {
        r.ident: "Kept."
        for r in da.scan(live, 340)
        if r.state == "pending"
        and len(live.split("\n")[r.line - 1].split("|")[3]) > len(" Kept. [full] ")
        and applied_in_rule_cell_free(live.split("\n")[r.line - 1])
    }
    condensed = arch.plan_condense(live, 340, mapping, "20261123")
    assert (condensed is None) == (not mapping)
    full = [] if condensed is None else [condensed[1]]
    live2 = live if condensed is None else condensed[0]
    assert arch.verify_split(text, live2, shards, full, [FULL_NAME] * len(full)) == []
    assert [(r.ident, r.state, r.files) for r in da.scan(live2, 340)] == [
        (r.ident, r.state, r.files) for r in da.scan(live, 340)
    ]
    if condensed is not None:
        with pytest.raises(ValueError, match="not shorter"):
            arch.plan_condense(live2, 340, mapping, "20261124")
    shard_path.unlink(missing_ok=True)


@given(example=indexes(), kind=st.integers(0, 3), pick=st.integers(0, 30))
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=100)
def test_any_single_row_mutation_is_detected(example, kind, pick, prop_root: Path) -> None:
    _, text = example
    plan = arch.plan_close(text, 340, prop_root, "20261123", everything)
    if plan is None:
        return
    live, shard, _ = plan
    shard_rows = [x for x in shard.split("\n") if dr.ROW_START.match(x)]
    live_rows = [x for x in live.split("\n") if dr.ROW_START.match(x)]
    if kind == 0 and live_rows:  # drop a live row
        victim = live_rows[pick % len(live_rows)]
        assert arch.verify_split(text, live.replace(victim + "\n", "", 1), [shard], []) != []
    elif kind == 1 and live_rows:  # duplicate a live row
        victim = live_rows[pick % len(live_rows)]
        assert (
            arch.verify_split(
                text, live.replace(victim + "\n", victim + "\n" + victim + "\n", 1), [shard], []
            )
            != []
        )
    elif kind == 2:  # edit one shard row: the manifest hash no longer matches
        victim = shard_rows[pick % len(shard_rows)]
        with pytest.raises(dr.DecisionRowsError):
            dr.parse_shard("s", shard.replace(victim, victim[:-1] + "x |", 1))
    elif (
        kind == 3 and len(shard_rows) > 1
    ):  # swap two shard rows: ids order differs from the manifest
        first, second = shard_rows[0], shard_rows[1]
        swapped = shard.replace(first, "@@", 1).replace(second, first, 1).replace("@@", second, 1)
        with pytest.raises(dr.DecisionRowsError):
            dr.parse_shard("s", swapped)


def test_marker_regex_pointer_is_not_confused_by_prose(tmp_path) -> None:
    text = "see archive/DECISIONS_INDEX-closed-20261123.md, and (archive/DECISIONS_INDEX-closed-20261123.md)."
    assert dr.pointer_names(text) == [NAME]
    assert re.fullmatch(dr.SHARD_NAME, NAME)


# ------------------------------------------------------------------ pending-old shard family (dicond1218b)

PNAME = "DECISIONS_INDEX-pending-old-20261218c.md"
PENDING = [row(341, marker="applied: pending"), row(342, marker="applied: pending")]


def test_pending_old_shard_rows_keep_their_pending_state_in_every_reader(tmp_path, capsys) -> None:
    live = [row(700, marker="applied: pending")]
    root = make_root(tmp_path, live, {NAME: shard_text(GOOD), PNAME: shard_text(PENDING)})
    rows = dr.read_rows(root)
    assert [r.ident for r in dr.ordered(rows)] == ["341", "342", "650", "651b", "700"]
    assert {r.source for r in rows if r.ident in {"341", "342"}} == {f"tasks/archive/{PNAME}"}
    states = Counter(x.state for x in da.scan_rows(rows, 340, root))
    assert states == Counter(applied=2, pending=3)
    assert da.main(["check", "--root", str(root), "--config", str(config(tmp_path))]) == 0
    assert "pending 3 (700, 341, 342)" in capsys.readouterr().out
    out = root / ".tmp" / "settled.md"
    recall.build_settled(root, out, TOOLS / "memory_hooks.json")
    assert "Rule 341." in out.read_text(encoding="utf-8")
    doc_id = load("doc_id_unique", "doc_id_t2")
    live_text = (root / "tasks" / "DECISIONS_INDEX.md").read_text(encoding="utf-8")
    assert doc_id.shard_decision_lines(root, live_text)["341"] == [f"tasks/archive/{PNAME}:9"]
    lines = dr.shard_row_lines(root, live_text)
    assert PENDING[0] in lines and GOOD[0] in lines


def test_pending_old_shard_keeps_other_states_visible_not_hidden(tmp_path, capsys) -> None:
    """A pending-old row without a valid marker is reported by `check` (bad), never silently dropped."""
    bad = [row(341, marker="applied: pending"), row(342, marker="no marker here")]
    root = make_root(tmp_path, [], {PNAME: shard_text(bad)})
    assert da.main(["check", "--root", str(root), "--config", str(config(tmp_path))]) == 1
    assert "decision 342" in capsys.readouterr().out
    done = [row(341)]  # an applied row in the family is read as applied
    root2 = make_root(tmp_path / "two", [], {PNAME: shard_text(done)})
    assert [x.state for x in da.scan_rows(dr.read_rows(root2), 340, root2)] == ["applied"]


def pending_refusal_cases() -> dict[str, dict]:
    good = shard_text(PENDING)
    swap = lambda text, old, new: text.replace(old, new, 1)  # noqa: E731
    return {
        "missing_file": {"shards": {}, "tokens": [f"archive/{PNAME}"]},
        "unpointed_shard": {"shards": {PNAME: good}, "tokens": []},
        "duplicate_live_shard": {"live": [row(341)], "shards": {PNAME: good}},
        "duplicate_closed_pending": {"shards": {NAME: shard_text([row(341)]), PNAME: good}},
        "bad_hash": {"shards": {PNAME: swap(good, "sha256=", "sha256=0")}},
        "edited_row": {"shards": {PNAME: swap(good, "Rule 341.", "Rule 341 edited.")}},
        "no_manifest": {"shards": {PNAME: shard_text(PENDING, manifest=None)}},
        "empty_shard": {"shards": {PNAME: shard_text([], manifest=None)}},
        "bad_name_date": {
            "shards": {},
            "tokens": ["archive/DECISIONS_INDEX-pending-old-latest.md"],
        },
        "dotdot_pointer": {"shards": {}, "tokens": [f"archive/../x/{PNAME}"]},
    }


@pytest.mark.parametrize("case", sorted(pending_refusal_cases()))
def test_every_invalid_pending_old_shard_fails_closed(case, tmp_path, capsys) -> None:
    spec = pending_refusal_cases()[case]
    root = make_root(tmp_path, spec.get("live", []), spec["shards"], spec.get("tokens"))
    with pytest.raises(dr.DecisionRowsError):
        dr.read_rows(root)
    assert da.main(["check", "--root", str(root), "--config", str(config(tmp_path))]) == 2
    assert "decisions_applied:" in capsys.readouterr().err
    with pytest.raises(recall.RecallError, match="closed-row shards"):
        recall.build_settled(root, root / ".tmp" / "settled.md", TOOLS / "memory_hooks.json")


def test_closed_family_still_refuses_pending_and_other_families_stay_outside(tmp_path) -> None:
    with pytest.raises(dr.DecisionRowsError, match="pending marker"):
        dr.parse_shard(NAME, shard_text(PENDING))
    assert [r.ident for r in dr.parse_shard(PNAME, shard_text(PENDING))] == ["341", "342"]
    assert dr.is_pending_shard(f"tasks/archive/{PNAME}") and not dr.is_pending_shard(NAME)
    root = make_root(tmp_path, [row(650)], {NAME: shard_text([row(651)])})
    for legacy in (
        "DECISIONS_INDEX-pending-full-20261016.md",
        "DECISIONS_INDEX-full-pending-20261124.md",
    ):
        (root / "tasks" / "archive" / legacy).write_text(row(650) + "\n", encoding="utf-8")
    assert [r.ident for r in dr.read_rows(root)] == ["650", "651"]


OLD_LINK = "see [full](archive/DECISIONS_INDEX-pending-full-20261016.md) and [x](https://e.org/a)"
NEW_LINK = "see [full](DECISIONS_INDEX-pending-full-20261016.md) and [x](https://e.org/a)"


def pending_verify_case() -> tuple[str, str, str]:
    """(old index, live index without the pending rows, pending shard whose rows use the rebased link base)."""
    old_rows = [row(341, "applied: pending", rule=OLD_LINK), row(342, "applied: pending"), row(700)]
    new_rows = [row(341, "applied: pending", rule=NEW_LINK), row(342, "applied: pending")]
    pointer = f"Rows archived: [archive/{PNAME}](archive/{PNAME})."
    old = index_text(old_rows)
    live = index_text(old_rows[2:]).replace("| Id |", f"{pointer}\n\n| Id |", 1)
    return old, live, shard_text(new_rows)


def test_verify_accepts_a_pending_shard_with_the_documented_link_rebase() -> None:
    old, live, shard = pending_verify_case()
    assert arch.verify_split(old, live, [], [], None, [shard]) == []
    assert (
        arch.verify_split(old, live, [], [], None, None) != []
    )  # without --pending the rows are missing
    assert arch.rebase(OLD_LINK) == NEW_LINK and arch.rebase("[a](docs/x.md)") == "[a](docs/x.md)"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.replace("Rule 342.", "Rule 342 edited."),
        lambda s: s.replace(
            NEW_LINK, OLD_LINK
        ),  # unrebased link no longer matches the rebased form
        lambda s: s.replace(NEW_LINK, NEW_LINK.replace("pending-full", "pending-fuel")),
        lambda s: s.replace("| 342 |", "| 343 |"),
    ],
)
def test_verify_rejects_any_other_change_in_a_pending_shard(mutate) -> None:
    old, live, shard = pending_verify_case()
    bad = mutate(shard)
    assert bad != shard
    # a hand-edited shard also breaks its own manifest; verify_split compares row text, so refresh the manifest
    rows = row_list(bad)
    bad = shard_text(rows)
    assert arch.verify_split(old, live, [], [], None, [bad]) != []


def test_verify_flags_a_pending_row_that_is_also_live_or_extra() -> None:
    old, live, shard = pending_verify_case()
    still_live = live + row(341, "applied: pending", rule=OLD_LINK) + "\n"
    twice = arch.verify_split(old, still_live, [], [], None, [shard])
    assert any("pending-shard row not in the old index" in p for p in twice)
    extra = shard_text([*row_list(shard), row(344, "applied: pending")])
    found = arch.verify_split(old, live, [], [], None, [extra])
    assert any("pending-shard row not in the old index" in p for p in found)


def test_verify_cli_takes_pending_shards_and_refuses_a_misnamed_one(tmp_path, capsys) -> None:
    old, live, shard = pending_verify_case()
    paths = {"old": tmp_path / "old.md", "live": tmp_path / "live.md", "pend": tmp_path / PNAME}
    for key, text in zip(("old", "live", "pend"), (old, live, shard), strict=True):
        paths[key].write_text(text, encoding="utf-8")
    budgets = tmp_path / "b.json"
    budgets.write_text(
        json.dumps({"project": {"tasks/DECISIONS_INDEX.md": 100000}}), encoding="utf-8"
    )
    base = [
        "verify",
        "--old",
        str(paths["old"]),
        "--live",
        str(paths["live"]),
        "--budgets",
        str(budgets),
    ]
    assert arch.main([*base, "--pending", str(paths["pend"])]) == 0
    assert "verify OK" in capsys.readouterr().out
    assert arch.main(base) == 1 and "old row missing" in capsys.readouterr().out
    wrong = tmp_path / NAME
    wrong.write_text(shard, encoding="utf-8")
    assert arch.main([*base, "--pending", str(wrong)]) == 2
    assert "pending-old" in capsys.readouterr().err
