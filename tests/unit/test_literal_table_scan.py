"""The literal-table scanner and its comparison, on synthetic source (T-AUDIT-GATES G3).

Invariant: a table keyed by decision/window ids or provider/model names is found wherever it hides
(plain dict, ``MappingProxyType`` wrapper, class body, nested), a function-local record is not, and
the comparison reports an unreviewed table and a stale row, so a fix that removes
``LEGACY_ARM_GRANTS`` makes its row fail until the row is deleted too.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.support import literal_table_scan as scan
from tests.support.source_root import source_root

PATTERNS = scan.load()["patterns"]
LEGACY = "image_correction/claude_settings.py::<module>::decision-table::412,429"

GRANTS_SOURCE = """
from types import MappingProxyType

LEGACY_ARM_GRANTS = MappingProxyType(
    {"412": ("merged_vlm_primary",), "429": ("merged_vlm_primary", "verification_primary")}
)
"""


def scan_text(text: str, name: str = "image_correction/m.py") -> list[scan.Table]:
    return scan.scan_modules(
        [(name, text)], **{k: PATTERNS[k] for k in ("decision_key", "name_key")}
    )


def keys(text: str) -> list[str]:
    return [t.key for t in scan_text(text)]


def test_a_grant_table_keyed_by_window_ids_is_found_through_a_wrapper() -> None:
    found = scan_text(GRANTS_SOURCE, "image_correction/claude_settings.py")
    assert LEGACY in [t.key for t in found]
    assert found[0].kind == scan.KIND_DECISION_TABLE and found[0].scope == "<module>"


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ('X = {"412": 1}', scan.KIND_DECISION_TABLE),
        ('X = {"decision-439": 1}', scan.KIND_DECISION_TABLE),
        ('X = {"window 451": 1}', scan.KIND_DECISION_TABLE),
        ('class C:\n    GRANTS = {"601": ("a",)}', scan.KIND_DECISION_TABLE),
        ('def f():\n    return {"601": 1}', scan.KIND_DECISION_TABLE),  # a decision key anywhere
        ('X = frozenset({"412", "429"})', scan.KIND_DECISION_SET),
        ('X = ("412", "429", "439")', scan.KIND_DECISION_SET),
        ('X = ["412", "429"]', scan.KIND_DECISION_SET),
        ('X = {"claude-api": 1}', scan.KIND_NAME_TABLE),
        ('X = {"gemini": 1}', scan.KIND_NAME_TABLE),
        ('X = {"Flux2-Klein-9B": 1}', scan.KIND_NAME_TABLE),
        ('class C:\n    M = {"sdxl": 1}', scan.KIND_NAME_TABLE),
    ],
)
def test_the_three_kinds_are_found(source: str, kind: str) -> None:
    found = scan_text(source)
    assert kind in [t.kind for t in found], source


@pytest.mark.parametrize(
    "source",
    [
        'def f():\n    return {"gemini": 1}',  # a record built in a function, not a table
        'X = {"gemini_calls": 1, "claude_ledger": 2}',  # record keys, not names
        'X = {"41": 1, "4129x": 2, "v412": 3}',  # too short, or an id with surrounding text
        'X = {"a": "412"}',  # an id as a value is not a key
        'X = ("412",)',  # one id is not a set
        'X = {"foo": 1}',
        "X = dict(gemini=1)",  # not a literal table (documented limit)
    ],
)
def test_literal_records_and_singletons_are_review_candidates(source: str) -> None:
    if source == "X = dict(gemini=1)":
        assert scan_text(source) == []  # No literal collection in this spelling.
    else:
        assert scan_text(source), source


PAIR_ROWS = '(("412", ("merged_vlm_primary",)), ("429", ("merged_vlm_primary",)))'
LIST_ROWS = '[("412", ("merged_vlm_primary",)), ("429", ("merged_vlm_primary",))]'
# The old LEGACY_ARM_GRANTS in every other spelling a reintroduction could take (finding 1).
SPELLINGS = {
    "tuple of pairs": f"LEGACY_ARM_GRANTS = {PAIR_ROWS}",
    "list of pairs": f"LEGACY_ARM_GRANTS = {LIST_ROWS}",
    "list of lists": 'LEGACY_ARM_GRANTS = [["412", ("a",)], ["429", ("a",)]]',
    "one pair": 'LEGACY_ARM_GRANTS = (("412", ("a",)),)',
    "dict of a tuple": f"LEGACY_ARM_GRANTS = dict({PAIR_ROWS})",
    "dict of a list": f"LEGACY_ARM_GRANTS = dict({LIST_ROWS})",
    "mapping proxy of dict": (
        'from types import MappingProxyType\nLEGACY_ARM_GRANTS = MappingProxyType({"412": ("a",)})'
    ),
    "mapping proxy of pairs": (
        "from types import MappingProxyType\n"
        f"LEGACY_ARM_GRANTS = MappingProxyType(dict({PAIR_ROWS}))"
    ),
    "frozenset of ids": 'LEGACY_ARM_GRANTS = frozenset({"412", "429"})',
    "annotated final dict": 'LEGACY_ARM_GRANTS: Final = {"412": ("a",)}',
    "annotated final pairs": f"LEGACY_ARM_GRANTS: Final = {PAIR_ROWS}",
    "dict comprehension over pairs": (f"LEGACY_ARM_GRANTS = {{k: v for k, v in {PAIR_ROWS}}}"),
    "dict comprehension over ids": 'LEGACY_ARM_GRANTS = {k: ("a",) for k in ("412", "429")}',
    "dict comprehension over one id": 'LEGACY_ARM_GRANTS = {k: ("a",) for k in ["412"]}',
    "set comprehension over one id": 'LEGACY_ARM_GRANTS = {k for k in ("412",)}',
    "built by a function at import": (
        'def _build():\n    return {"412": ("a",)}\n\nLEGACY_ARM_GRANTS = _build()'
    ),
    "built by a function from pairs": (
        f"def _build():\n    return dict({PAIR_ROWS})\n\nLEGACY_ARM_GRANTS = _build()"
    ),
    "nested in a class": f"class Settings:\n    LEGACY_ARM_GRANTS = {PAIR_ROWS}",
    "nested one level in a literal": 'X = {"grants": {"412": ("a",)}}',
    "pairs inside a dict value": 'X = {"grants": (("412", "a"), ("429", "b"))}',
}


@pytest.mark.parametrize("source", list(SPELLINGS.values()), ids=list(SPELLINGS))
def test_every_spelling_of_the_old_grant_table_is_found(source: str) -> None:
    found = scan_text(source)
    assert found, source
    assert any("412" in table.keys.split(",") for table in found), [t.key for t in found]
    unclassified, _ = scan.compare(found, [])
    assert unclassified, "an unreviewed table must be refused until it has a row"


def test_the_pair_kind_names_the_first_ids_and_is_not_a_set() -> None:
    table = next(
        item for item in scan_text(f"X = {PAIR_ROWS}") if item.kind == scan.KIND_DECISION_PAIRS
    )
    assert table.kind == scan.KIND_DECISION_PAIRS and table.keys == "412,429"


def test_a_comprehension_literal_is_reported_once() -> None:
    kinds = [t.kind for t in scan_text('X = {k: 1 for k in ("412", "429")}')]
    assert kinds == [scan.KIND_DECISION_SET]


@pytest.mark.parametrize(
    "source",
    [
        'X = (("a", "412"), ("b", "429"))',  # the id is a value, not the first element
        'X = (("41", "a"), ("4129x", "b"))',  # not ids
        'X = {k: 1 for k in ("a", "b")}',  # a comprehension over non-ids
        "X = {k: v for k, v in other}",  # not a literal (documented limit)
        'X = {4120: "int keys are code points and HTTP codes, not ids"}',
        "X = ()",
        "X = [[]]",
    ],
)
def test_nested_strings_are_candidates_even_without_a_decision_key(source: str) -> None:
    if '"' in source and source != 'X = {4120: "int keys are code points and HTTP codes, not ids"}':
        assert scan_text(source), source
    else:
        assert scan_text(source) == [], source


def test_a_second_identical_table_gets_its_own_ordinal() -> None:
    source = 'A = {"vllm": 1}\nB = {"vllm": 2}\n'
    assert keys(source) == [
        "image_correction/m.py::<module>::name-table::vllm",
        "image_correction/m.py::<module>::name-table::vllm#2",
    ]


def test_the_key_does_not_depend_on_line_numbers() -> None:
    assert keys(GRANTS_SOURCE) == keys("\n\n\n" + GRANTS_SOURCE)


def test_a_reviewed_table_survives_edits_elsewhere_in_its_file(tmp_path: Path) -> None:
    # Self-verification overhead (decision 1012): a row binds its own statement, not the file, so
    # lines inserted above it and unrelated code added around it keep it reviewed.
    before = scan.scan(tree(tmp_path / "before", GRANTS_SOURCE), PATTERNS)
    rows = [{"key": table.key, "source_sha256": table.source_sha256} for table in before]
    edited = "# note\n" * 63 + "OTHER = 7\n" + GRANTS_SOURCE + "\n\ndef helper():\n    return 3\n"
    after = scan.scan(tree(tmp_path / "after", edited), PATTERNS)
    assert [t.key for t in after] == [t.key for t in before]
    assert scan.compare(after, rows) == ([], [])


def test_a_changed_table_statement_needs_a_new_review_even_with_the_same_keys(
    tmp_path: Path,
) -> None:
    source = 'PROVIDERS = {"claude": 1}\n'
    before = scan.scan(tree(tmp_path / "before", source), PATTERNS)
    rows = [{"key": table.key, "source_sha256": table.source_sha256} for table in before]
    edits = (source.replace("1", "2"), source.replace("PROVIDERS", "RENAMED"))
    for number, changed in enumerate(edits):
        after = scan.scan(tree(tmp_path / f"after-{number}", changed), PATTERNS)
        assert [t.key for t in after] == [t.key for t in before]
        keys = [t.key for t in before]
        assert scan.compare(after, rows) == (keys, keys)


def test_a_new_table_beside_reviewed_ones_is_unclassified_after_a_line_shift(
    tmp_path: Path,
) -> None:
    before = scan.scan(tree(tmp_path / "before", GRANTS_SOURCE), PATTERNS)
    rows = [{"key": table.key, "source_sha256": table.source_sha256} for table in before]
    edited = "# note\n" * 10 + GRANTS_SOURCE + '\nEXTRA = {"gemini": 1}\n'
    after = scan.scan(tree(tmp_path / "after", edited), PATTERNS)
    unclassified, stale = scan.compare(after, rows)
    assert unclassified == ["image_correction/claude_settings.py::<module>::name-table::gemini"]
    assert stale == []


def test_a_planted_window_table_in_the_real_claude_settings_is_unreviewed() -> None:
    real = (source_root() / "image_correction" / "claude_settings.py").read_text(encoding="utf-8")
    planted = real + '\nNEW_WINDOW_GRANTS = {"601": ("merged_vlm_primary",)}\n'
    found = scan.scan_modules(
        [("image_correction/claude_settings.py", planted)],
        decision_key=PATTERNS["decision_key"],
        name_key=PATTERNS["name_key"],
    )
    unclassified, _ = scan.compare(found, scan.load()["rows"])
    assert "image_correction/claude_settings.py::<module>::decision-table::601" in unclassified


def tree(tmp_path: Path, text: str) -> Path:
    package = tmp_path / "image_correction"
    package.mkdir(parents=True)
    (package / "claude_settings.py").write_text(text, encoding="utf-8")
    return tmp_path


def reviewed_row(key: str = LEGACY) -> dict[str, Any]:
    return {"key": key, "class": "defect-pending"}


def test_removing_legacy_arm_grants_makes_its_row_stale_on_a_synthetic_tree(
    tmp_path: Path,
) -> None:
    before = scan.scan(tree(tmp_path / "before", GRANTS_SOURCE), PATTERNS)
    rows = [{"key": table.key, "source_sha256": table.source_sha256} for table in before]
    assert scan.compare(before, rows) == ([], [])
    # Decision 530 deletes the table: the unchanged inventory row now fails as stale.
    after = scan.scan(tree(tmp_path / "after", "VALUE = 1\n"), PATTERNS)
    assert scan.compare(after, rows) == ([], sorted(row["key"] for row in rows))


def test_a_new_table_is_unclassified_until_it_has_a_row(tmp_path: Path) -> None:
    found = scan.scan(tree(tmp_path, GRANTS_SOURCE + '\nEXTRA = {"gemini": 1}\n'), PATTERNS)
    rows = [
        {"key": table.key, "source_sha256": table.source_sha256}
        for table in found
        if table.key != "image_correction/claude_settings.py::<module>::name-table::gemini"
    ]
    unclassified, stale = scan.compare(found, rows)
    assert unclassified == ["image_correction/claude_settings.py::<module>::name-table::gemini"]
    assert stale == []


def test_a_changed_key_set_is_both_unclassified_and_stale(tmp_path: Path) -> None:
    changed = GRANTS_SOURCE.replace('"429"', '"430"')
    found = scan.scan(tree(tmp_path, changed), PATTERNS)
    unclassified, stale = scan.compare(found, [reviewed_row()])
    assert any("412,430" in key for key in unclassified)
    assert stale == [LEGACY]


def test_the_scan_of_an_empty_package_is_empty(tmp_path: Path) -> None:
    (tmp_path / "image_correction").mkdir()
    assert scan.scan(tmp_path, PATTERNS) == []


def test_the_committed_patterns_are_valid_regular_expressions() -> None:
    import re

    for name in ("decision_key", "name_key"):
        re.compile(PATTERNS[name])


TABLE_SOURCE = 'PROVIDERS = {"claude", "gemini"}\nWORDS = {"arbitrary phrase": 1}\n'


def scan_tree(tmp_path: Path) -> list[scan.Table]:
    """The same two tables under runtime code, an operator script and a test."""

    for relative in ("src/image_correction/m.py", "scripts/s.py", "tests/unit/test_t.py"):
        file = tmp_path / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(TABLE_SOURCE, encoding="utf-8")
    return scan.scan(tmp_path / "src", PATTERNS)


def test_the_gate_scope_is_runtime_decision_and_name_tables_only(tmp_path: Path) -> None:
    found = scan_tree(tmp_path)
    scope = scan.gate_scope(found)
    # Decision 660: the string-keyed table and the script/test copies are outside the gate.
    assert [(t.file, t.kind) for t in scope] == [("image_correction/m.py", scan.KIND_NAME_SET)]
    assert {t.file for t in found} == {
        "image_correction/m.py",
        "scripts/s.py",
        "tests/unit/test_t.py",
    }
    assert {t.kind for t in found} > {t.kind for t in scope}


def test_a_table_outside_the_gate_scope_never_needs_a_row(tmp_path: Path) -> None:
    found = scan_tree(tmp_path)
    unclassified, _ = scan.compare(scan.gate_scope(found), [])
    assert unclassified == [scan.gate_scope(found)[0].key]
    assert len(scan.compare(found, [])[0]) == len(found) > 1


def test_a_reviewed_row_outside_the_gate_scope_is_not_stale(tmp_path: Path) -> None:
    found = scan_tree(tmp_path)
    script = next(t for t in found if t.file == "scripts/s.py" and t.kind == scan.KIND_NAME_SET)
    row = {"key": script.key, "source_sha256": script.source_sha256}
    assert scan.compare(found, [row])[1] == []
    assert scan.compare(scan.gate_scope(found), [row])[1] == [script.key]


def test_the_report_counts_every_candidate_and_never_fails(tmp_path: Path) -> None:
    found = scan_tree(tmp_path)
    summary = scan.report(found)
    assert summary["candidates"] == len(found) == sum(summary["by_kind"].values())
    assert summary["gate_scope"] == 1 and summary["outside_gate"] == len(found) - 1
    assert summary["by_area"] == {"image_correction": 2, "scripts": 2, "tests": 2}
    assert scan.report([])["candidates"] == 0


def test_the_report_is_written_only_inside_the_project_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    summary = scan.report(scan_tree(tmp_path / "tree"))
    written = scan.write_report(summary, root / "report.json", root)
    assert json.loads(written.read_text(encoding="utf-8")) == summary
    with pytest.raises(ValueError, match="outside the project root"):
        scan.write_report(summary, root / ".." / "escape.json", root)
    assert not (tmp_path / "escape.json").exists()


IDS = st.integers(min_value=100, max_value=999_999).map(str)


@settings(max_examples=80, deadline=None)
@given(
    ids=st.lists(IDS, min_size=1, max_size=5, unique=True), wrap=st.sampled_from(["{}", "M({})"])
)
def test_property_every_decision_keyed_dict_is_found_however_it_is_wrapped(
    ids: list[str], wrap: str
) -> None:
    body = "{" + ", ".join(f'"{i}": ("grant",)' for i in ids) + "}"
    found = scan_text("TABLE = " + wrap.format(body))
    assert scan.KIND_DECISION_TABLE in [t.kind for t in found]
    assert found[0].keys.split(",")[0] == ids[0]
