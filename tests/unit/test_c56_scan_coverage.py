"""Syntactic coverage cannot be waived by path names or self-declared safety labels."""

from pathlib import Path

import pytest

from tests.support import bound_scan, le_cap_scan, literal_table_scan
from tests.support.runtime_scan_scope import data_files, other_files, source_files


@pytest.mark.parametrize(
    "source",
    [
        'import re\nre.search("fixture", prompt)',
        'import re as rx\nrx.fullmatch(pattern="fixture", string=prompt)',
        'from re import search as find\nfind("fixture", prompt)',
    ],
)
def test_regex_calls_and_import_aliases_are_candidates(source):
    rows = literal_table_scan.scan_modules(
        [("scripts/fixture.py", source)], **literal_table_scan.load()["patterns"]
    )
    assert any(row.kind == literal_table_scan.KIND_REGEX for row in rows)


def test_inventory_duplicate_keys_cannot_overwrite_review_policy(tmp_path):
    file = tmp_path / "inventory.json"
    file.write_text('{"rows": [], "rows": ["overwritten"]}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate_inventory_key"):
        literal_table_scan.load(file)


@pytest.mark.parametrize(
    "path",
    [
        "src/image_correction/m.py",
        "scripts/m.py",
        "tests/support/m.py",
        "tests/unit/test_m.py",
        "tools/agent-workflow/m.py",
        "configs/m.py",
        "scripts/M.PY",
    ],
)
def test_python_scope_covers_every_owned_and_tool_area(tmp_path: Path, path: str) -> None:
    file = tmp_path / path
    file.parent.mkdir(parents=True)
    file.write_text('CHOICE = {"new_provider"}\n', encoding="utf-8")
    assert source_files(tmp_path / "src") == [file]


@pytest.mark.parametrize(
    "path",
    [
        "src/image_correction/p.json",
        "configs/p.yaml",
        "scripts/p.json",
        "tests/support/p.json",
        "tools/agent-workflow/p.json",
    ],
)
def test_data_scope_is_not_a_path_based_exemption(tmp_path: Path, path: str) -> None:
    file = tmp_path / path
    file.parent.mkdir(parents=True)
    file.write_text('{"choices": ["fixture"]}', encoding="utf-8")
    assert data_files(tmp_path / "src") == [file]
    assert literal_table_scan.scan_data(path, file.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "path",
    [
        "scripts/operator.sh",
        "scripts/operator.ps1",
        "scripts/operator.PS1",
        "scripts/operator.psm1",
        "scripts/operator.pyw",
        "scripts/operator.cmd",
        "tools/agent-workflow/operator.js",
        "tools/agent-workflow/operator.mjs",
        "configs/operator.toml",
        "tests/support/operator.jsonl",
        "tests/support/operator.JSONL",
        "tests/support/operator.csv",
        "tests/support/operator.txt",
    ],
)
def test_other_executable_and_data_formats_need_content_bound_review(tmp_path, path):
    file = tmp_path / path
    file.parent.mkdir(parents=True)
    file.write_text("first configured choice", encoding="utf-8")
    assert other_files(tmp_path / "src") == [file]
    before = literal_table_scan.scan(tmp_path / "src", literal_table_scan.load()["patterns"])
    assert len(before) == 1 and before[0].kind == "format-review"
    assert before[0].file == path and before[0].line == 1
    file.write_text("second configured choice", encoding="utf-8")
    after = literal_table_scan.scan(tmp_path / "src", literal_table_scan.load()["patterns"])
    assert before[0].source_sha256 != after[0].source_sha256
    assert literal_table_scan.compare(
        after, [{"key": before[0].key, "source_sha256": before[0].source_sha256}]
    )[0]


@pytest.mark.parametrize(
    "source",
    [
        'ALLOW = {"412"}',
        'ALLOW = {"qwen"}',
        'ALLOW = {"a_new_provider"}',
        'WORDS = {"ordinary phrase": 2}',
        'WORDS = {"arbitrary word"}',
        'PATTERN = re.compile("arbitrary phrase")',
    ],
)
def test_candidates_do_not_need_a_known_provider_name_or_multiple_entries(source: str) -> None:
    patterns = literal_table_scan.load()["patterns"]
    found = literal_table_scan.scan_modules([("scripts/fixture.py", source)], **patterns)
    assert found and all(row.line == 1 for row in found)
    unclassified, _ = literal_table_scan.compare(found, [])
    assert unclassified


@pytest.mark.parametrize("keyword", ["max_length", "max_bytes", "max_items", "high", "low"])
def test_all_numeric_bound_spellings_are_seen_in_both_scanners(keyword: str) -> None:
    source = f"value = helper({keyword}=19)"
    assert le_cap_scan.scan_modules([("image_correction/m.py", source)])
    found = bound_scan.scan_modules("scripts-cap", [("tests/support/m.py", source)])
    assert found[0].keyword == keyword and found[0].value == "19"


def test_cli_defaults_are_in_the_numeric_inventory() -> None:
    found = bound_scan.scan_modules(
        "default-number", [("scripts/m.py", 'parser.add_argument("--calls", default=15)')]
    )
    assert found[0].keyword == "default" and found[0].value == "15"


def test_a_data_alias_cycle_is_an_explicit_finding() -> None:
    assert any(
        row.kind == "data-cycle"
        for row in literal_table_scan.scan_data("configs/m.yaml", "a: &a [*a]")
    )
