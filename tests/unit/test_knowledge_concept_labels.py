"""Concept labels (R-225, decisions 434-438): table parsing, rule validation, pinned data, binding.

Store-backed flows (set-concept-labels, backup, verify, rollback, re-import) live in
``test_knowledge_concept_labels_cli.py``. Every refusal here is a case from the pre-mortem
catalogue: Unicode forms, case, sibling clashes, excluded aliases, hidden characters, bounds.
"""

from __future__ import annotations

import csv
import fnmatch
import hashlib
import io
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.knowledge_concept_labels import (
    TABLE_COLUMNS,
    ConceptLabelApproval,
    ConceptLabelEntry,
    ConceptLabelError,
    approval_reason,
    check_text,
    fold,
    keyword_bindings,
    load_label_inputs,
    parse_label_table,
)
from image_correction.knowledge_curator_import import (
    ConceptLabelRule,
    CuratorImportError,
    concept_id_for,
    load_import_profile,
)
from tests.knowledge_curator_support import EXAMPLE_PROFILE, example_profile

ONE = "concept-1111111111111111"
TWO = "concept-2222222222222222"


@pytest.fixture
def rule(project_root: Path) -> ConceptLabelRule:
    labels = example_profile(project_root).concept_labels
    assert labels is not None
    return labels


def _table(rows: list[tuple[str, str, str, str]], header: tuple[str, ...] = TABLE_COLUMNS) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _two(a: tuple[str, ...] = ("a1",), b: tuple[str, ...] = ("b1",)) -> bytes:
    rows = [(ONE, "Alpha", "Alpha", alias) for alias in a]
    rows += [(TWO, "Beta", "Beta", alias) for alias in b]
    return _table(rows)


def _code(data: bytes, rule: ConceptLabelRule, **updates: Any) -> str:
    with pytest.raises(ConceptLabelError) as raised:
        parse_label_table(data, rule.model_copy(update=updates))
    return raised.value.code


# --- the committed data ------------------------------------------------------------------


def test_the_committed_table_parses_and_binds_every_concept_to_its_old_label(
    project_root: Path, rule: ConceptLabelRule
) -> None:
    inputs = load_label_inputs(rule, project_root)
    assert len(inputs.entries) == 16
    assert sum(len(entry.aliases) for entry in inputs.entries) == 102
    for entry in inputs.entries:
        assert entry.concept_id == concept_id_for(entry.previous_label), entry.previous_label
    relabelled = [e for e in inputs.entries if e.previous_label != e.preferred_label]
    assert [(e.concept_id, e.previous_label, e.preferred_label) for e in relabelled] == [
        ("concept-3c5ceeafa0e62e8e", "Quân hiệu lục quân", "Phù hiệu lục quân")
    ]
    assert inputs.approval.table_sha256 == rule.table_sha256
    assert {item.decision for item in inputs.approval.decisions} == {436, 438}


def test_the_committed_table_holds_no_excluded_alias(
    project_root: Path, rule: ConceptLabelRule
) -> None:
    aliases = {fold(a) for e in load_label_inputs(rule, project_root).entries for a in e.aliases}
    for excluded in rule.banned_aliases:
        assert fold(excluded) not in aliases
    # Decision 436: the six Pho bo variants, bare "pho" and bare "quan hieu" stay unaliased.
    for text in ("phở nước", "phở khô", "phở chua", "phở trộn", "phở chiên phồng", "phở xào bò"):
        assert fold(text) in {fold(item) for item in rule.banned_aliases}
    assert {fold("phở"), fold("quân hiệu")} <= {fold(item) for item in rule.banned_aliases}
    # `pho bo` is accent-free Vietnamese the draft mistyped as english: dropped (PM decision
    # pending user review). Accent-free English and brand names stay allowed.
    assert fold("pho bo") in {fold(item) for item in rule.banned_aliases}
    assert fold("Ha Long Bay") in aliases and fold("pho bo") not in aliases


def test_the_approval_record_quotes_the_decisions_and_binds_both_digests(
    project_root: Path, rule: ConceptLabelRule
) -> None:
    inputs = load_label_inputs(rule, project_root)
    reason = approval_reason(inputs)
    assert "Tui đồng ý với suggest bạn nha" in reason
    assert "Tui nghĩ theo suggest ok nha" in reason
    assert rule.table_sha256 in reason and rule.approval_sha256 in reason
    assert len(reason) <= 4_096


def test_the_example_profile_names_the_committed_files(
    project_root: Path, rule: ConceptLabelRule
) -> None:
    assert hashlib.sha256((project_root / rule.table_file).read_bytes()).hexdigest() == (
        rule.table_sha256
    )
    assert hashlib.sha256((project_root / rule.approval_file).read_bytes()).hexdigest() == (
        rule.approval_sha256
    )


def _git_attributes(project_root: Path, relative: str) -> dict[str, str]:
    """The attributes `.gitattributes` gives a file (later lines win; basename patterns only)."""

    attributes: dict[str, str] = {}
    name = relative.rsplit("/", 1)[-1]
    for line in (project_root / ".gitattributes").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[0].startswith("#") or "/" in parts[0]:
            continue
        if fnmatch.fnmatchcase(name, parts[0]):
            for token in parts[1:]:
                key, _, value = token.partition("=")
                attributes[key] = value or "set"
    return attributes


@pytest.mark.parametrize("field", ["table_file", "approval_file"])
def test_every_sha_pinned_file_is_checked_out_with_lf_line_endings(
    project_root: Path, rule: ConceptLabelRule, field: str
) -> None:
    # The pins hash raw bytes: a CRLF checkout (Windows core.autocrlf, `* text=auto`) changes the
    # digest and makes every set-concept-labels and import-infor run refuse. Missing rule = defect.
    relative = getattr(rule, field)
    attributes = _git_attributes(project_root, relative)
    assert attributes.get("text") == "set" and attributes.get("eol") == "lf", relative
    assert b"\r" not in (project_root / relative).read_bytes()


# --- pinned inputs -----------------------------------------------------------------------


def _project_with_inputs(root: Path, table: bytes, approval: dict[str, Any]) -> ConceptLabelRule:
    folder = root / "data"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "table.csv").write_bytes(table)
    approval_bytes = json.dumps(approval).encode("utf-8")
    (folder / "approval.json").write_bytes(approval_bytes)
    return ConceptLabelRule(
        table_file="data/table.csv",
        table_sha256=hashlib.sha256(table).hexdigest(),
        approval_file="data/approval.json",
        approval_sha256=hashlib.sha256(approval_bytes).hexdigest(),
        max_concepts=4,
        max_aliases_per_concept=4,
        max_alias_characters=32,
        max_table_bytes=4096,
        banned_aliases=("banned one",),
    )


def _approval(table: bytes, **updates: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "concept-labels-approval-v1",
        "table_file": "table.csv",
        "table_sha256": hashlib.sha256(table).hexdigest(),
        "decisions": [{"decision": 1, "date": "2026-10-21", "quote": "ok", "scope": "all"}],
    }
    body.update(updates)
    return body


def test_inputs_load_when_every_digest_matches(project_tmp: Path) -> None:
    table = _two()
    rule = _project_with_inputs(project_tmp, table, _approval(table))
    inputs = load_label_inputs(rule, project_tmp)
    assert [e.concept_id for e in inputs.entries] == [ONE, TWO]
    assert inputs.table_sha256 == rule.table_sha256


def test_a_changed_table_or_approval_file_is_refused_by_its_pin(project_tmp: Path) -> None:
    table = _two()
    rule = _project_with_inputs(project_tmp, table, _approval(table))
    (project_tmp / "data" / "table.csv").write_bytes(_two(a=("a1", "a2")))
    with pytest.raises(ConceptLabelError) as raised:
        load_label_inputs(rule, project_tmp)
    assert raised.value.code == "table_pin_mismatch"
    (project_tmp / "data" / "table.csv").write_bytes(table)
    (project_tmp / "data" / "approval.json").write_bytes(b'{"changed": true}')
    with pytest.raises(ConceptLabelError) as raised:
        load_label_inputs(rule, project_tmp)
    assert raised.value.code == "approval_pin_mismatch"


def test_an_approval_for_another_table_is_refused(project_tmp: Path) -> None:
    table = _two()
    other = _approval(table, table_sha256="0" * 64)
    rule = _project_with_inputs(project_tmp, table, other)
    with pytest.raises(ConceptLabelError) as raised:
        load_label_inputs(rule, project_tmp)
    assert raised.value.code == "approval_table_mismatch"


@pytest.mark.parametrize(
    "update",
    [
        {"schema": "other"},
        {"decisions": []},
        {"decisions": [{"decision": 0, "date": "2026-10-21", "quote": "ok", "scope": "all"}]},
        {"decisions": [{"decision": 1, "date": "tomorrow", "quote": "ok", "scope": "all"}]},
        {"decisions": [{"decision": 1, "date": "2026-10-21", "quote": "", "scope": "all"}]},
        {"decisions": [{"decision": 1, "date": "2026-10-21", "quote": "ok", "scope": "x\u200b"}]},
        {"extra": 1},
    ],
)
def test_a_malformed_approval_is_refused(project_tmp: Path, update: dict[str, Any]) -> None:
    table = _two()
    rule = _project_with_inputs(project_tmp, table, _approval(table, **update))
    with pytest.raises(ConceptLabelError) as raised:
        load_label_inputs(rule, project_tmp)
    assert raised.value.code == "approval_invalid"


def test_an_approval_nested_beyond_the_json_depth_bound_is_refused(project_tmp: Path) -> None:
    table = _two()
    rule = _project_with_inputs(project_tmp, table, _approval(table))
    nested = b'{"nested": ' + b"[" * 70 + b"]" * 70 + b"}"
    (project_tmp / "data" / "approval.json").write_bytes(nested)
    rule = rule.model_copy(update={"approval_sha256": hashlib.sha256(nested).hexdigest()})
    with pytest.raises(ConceptLabelError) as raised:
        load_label_inputs(rule, project_tmp)
    assert raised.value.code == "approval_invalid"
    assert "too deep" in raised.value.detail


@pytest.mark.parametrize(
    "name", ["../table.csv", "/etc/passwd", "C:/Windows/win.ini", "missing.csv"]
)
def test_table_paths_outside_the_project_or_missing_are_refused(
    project_tmp: Path, name: str
) -> None:
    table = _two()
    rule = _project_with_inputs(project_tmp, table, _approval(table))
    with pytest.raises((ConceptLabelError, ValidationError)):
        load_label_inputs(rule.model_copy(update={"table_file": name}), project_tmp)


def test_a_table_over_max_table_bytes_is_refused_before_parsing(project_tmp: Path) -> None:
    table = _two()
    rule = _project_with_inputs(project_tmp, table, _approval(table))
    with pytest.raises(ConceptLabelError) as raised:
        load_label_inputs(rule.model_copy(update={"max_table_bytes": 16}), project_tmp)
    assert raised.value.code == "table_unreadable"


# --- table grammar: the refusal catalogue ------------------------------------------------


def test_a_valid_table_orders_aliases_and_keys_them_alias_n(rule: ConceptLabelRule) -> None:
    entries = parse_label_table(_two(a=("zeta", "Alpha two", "gamma")), rule)
    assert entries[0].aliases == ("Alpha two", "gamma", "zeta")
    assert entries[0].labels == {"alias-1": "Alpha two", "alias-2": "gamma", "alias-3": "zeta"}
    assert entries[1].aliases == ("b1",)


def test_a_concept_without_aliases_is_a_label_only_change(rule: ConceptLabelRule) -> None:
    data = _table([(ONE, "Alpha", "Alpha 2", "")])
    (entry,) = parse_label_table(data, rule)
    assert entry.aliases == () and entry.labels == {} and entry.preferred_label == "Alpha 2"


def test_bom_crlf_and_trailing_newline_are_accepted(rule: ConceptLabelRule) -> None:
    plain = _two().decode("utf-8")
    data = ("\ufeff" + plain.replace("\n", "\r\n")).encode("utf-8")
    assert parse_label_table(data, rule) == parse_label_table(_two(), rule)


@pytest.mark.parametrize(
    ("alias", "code"),
    [
        (unicodedata.normalize("NFD", "Hầu đồng"), "text_not_nfc"),
        (unicodedata.normalize("NFD", "ế"), "text_not_nfc"),
        (chr(0xFF21) + chr(0xFF22) + chr(0xFF23), "text_compatibility_form"),
        ("ﬁne", "text_compatibility_form"),
        ("ab\u200bc", "text_hidden_character"),
        ("ab\u202ec", "text_hidden_character"),
        ("ab\u00a0c", "text_compatibility_form"),
        ("ab\u2028c", "text_hidden_character"),
        ("ab\x00c", "text_hidden_character"),
        ("ab\tc", "text_hidden_character"),
        ("ab\u3000c", "text_compatibility_form"),
        ("ab\ue000c", "text_hidden_character"),
        ("ab\ufe0fc", "text_hidden_character"),
        ("a  b", "text_double_space"),
        (" ab", "text_blank_or_padded"),
        ("ab ", "text_blank_or_padded"),
        ("sơn\u0430", "text_mixed_script"),
        ("p\u03bflice 日本", "text_mixed_script"),
        ("x" * 33, "text_too_long"),
    ],
)
def test_an_unsafe_alias_is_refused_by_its_class(
    rule: ConceptLabelRule, alias: str, code: str
) -> None:
    assert _code(_two(a=(alias,)), rule, max_alias_characters=32) == code


@pytest.mark.parametrize("label_column", [1, 2])
def test_unsafe_labels_are_refused_like_aliases(rule: ConceptLabelRule, label_column: int) -> None:
    row = [ONE, "Alpha", "Alpha", ""]
    row[label_column] = "Al\u200bpha"
    assert _code(_table([(row[0], row[1], row[2], row[3])]), rule) == "text_hidden_character"


def test_banned_aliases_are_refused_whatever_their_case(rule: ConceptLabelRule) -> None:
    for text in ("phở", "PHỞ", "Quân hiệu", "phở nước", "Hau Dong", "hau dong"):
        assert _code(_two(a=(text,)), rule) == "banned_alias", text


def test_the_banned_list_is_profile_data_not_source(rule: ConceptLabelRule) -> None:
    assert _code(_two(a=("a1",)), rule, banned_aliases=("A1",)) == "banned_alias"
    assert parse_label_table(_two(a=("phở",)), rule.model_copy(update={"banned_aliases": ()}))


def test_the_alias_and_label_namespaces_are_disjoint(rule: ConceptLabelRule) -> None:
    assert _code(_two(a=("alpha",)), rule) == "alias_equals_label"
    assert _code(_two(a=("BETA",)), rule) == "alias_equals_label"
    previous = _table([(ONE, "Old", "New", "old")])
    assert _code(previous, rule) == "alias_equals_label"


def test_sibling_aliases_may_not_clash_even_across_case(rule: ConceptLabelRule) -> None:
    assert _code(_two(a=("same",), b=("SAME",)), rule) == "duplicate_alias"
    assert _code(_two(a=("same", "Same")), rule) == "duplicate_alias"
    assert _code(_two(a=("Đồng",), b=("đồng",)), rule) == "duplicate_alias"


def test_two_concepts_may_not_share_a_label(rule: ConceptLabelRule) -> None:
    rows = [(ONE, "Alpha", "Alpha", ""), (TWO, "ALPHA", "Other", "")]
    assert _code(_table(rows), rule) == "duplicate_label"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xff\xfe", "table_encoding"),
        (b"", "table_header"),
        (b"concept_id,preferred_label\n", "table_header"),
        (
            _table([], header=("concept_id", "previous_label", "preferred_label", "x")),
            "table_header",
        ),
        (_table([]), "table_empty"),
        (
            b'concept_id,previous_label,preferred_label,alias\nconcept-1111111111111111,"a\n',
            "table_syntax",
        ),
        (_table([("concept-xyz", "A", "A", "")]), "concept_id_invalid"),
        (_table([("CONCEPT-1111111111111111", "A", "A", "")]), "concept_id_invalid"),
        (_table([(ONE, "A", "A", ""), (ONE, "A", "B", "x")]), "concept_rows_disagree"),
        (_table([(ONE, "A", "A", "x"), (ONE, "A", "A", "")]), "alias_blank"),
        (
            b"concept_id,previous_label,preferred_label,alias\nconcept-1111111111111111,A,A\n",
            "table_row_shape",
        ),
    ],
)
def test_malformed_tables_fail_before_any_store_access(
    rule: ConceptLabelRule, data: bytes, code: str
) -> None:
    assert _code(data, rule) == code


# --- config rows: non-default overrides and refusals -------------------------------------


def test_bounds_come_from_the_profile(rule: ConceptLabelRule) -> None:
    assert _code(_two(a=("a1", "a2", "a3")), rule, max_aliases_per_concept=2) == "too_many_aliases"
    assert _code(_two(), rule, max_concepts=1) == "too_many_concepts"
    assert _code(_two(a=("abcdef",)), rule, max_alias_characters=5) == "text_too_long"
    assert _code(_two(), rule, max_table_bytes=8) == "table_too_large"
    assert parse_label_table(
        _two(a=("a1", "a2", "a3")), rule.model_copy(update={"max_aliases_per_concept": 3})
    )


def _rule_values(rule: ConceptLabelRule) -> dict[str, Any]:
    return rule.model_dump(mode="python")


@pytest.mark.parametrize(
    "field",
    [
        "table_file",
        "table_sha256",
        "approval_file",
        "approval_sha256",
        "max_concepts",
        "max_aliases_per_concept",
        "max_alias_characters",
        "max_table_bytes",
        "banned_aliases",
    ],
)
def test_every_rule_field_is_required(rule: ConceptLabelRule, field: str) -> None:
    values = _rule_values(rule)
    del values[field]
    with pytest.raises(ValidationError):
        ConceptLabelRule.model_validate(values)


@pytest.mark.parametrize(
    "update",
    [
        {"table_file": ""},
        {"table_file": "https://example.com/t.csv"},
        {"table_file": "//host/share/t.csv"},
        {"approval_file": "\\\\host\\share\\a.json"},
        {"table_sha256": "A" * 64},
        {"table_sha256": "0" * 63},
        {"approval_sha256": "zz" * 32},
        {"max_concepts": 0},
        {"max_concepts": True},
        {"max_aliases_per_concept": -1},
        {"max_alias_characters": 0},
        {"max_alias_characters": 100_000},
        {"max_table_bytes": 0},
        {"max_table_bytes": 1.5},
        {"banned_aliases": ["x", "X"]},
        {"banned_aliases": [" padded"]},
        {"banned_aliases": [""]},
        {"banned_aliases": [unicodedata.normalize("NFD", "phở")]},
        {"unknown": 1},
    ],
)
def test_invalid_rule_values_are_refused(rule: ConceptLabelRule, update: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConceptLabelRule.model_validate({**_rule_values(rule), **update})


def test_the_profile_requires_the_concept_labels_key(project_root: Path, project_tmp: Path) -> None:
    import yaml

    payload = yaml.safe_load((project_root / EXAMPLE_PROFILE).read_text(encoding="utf-8"))
    del payload["knowledge_curator_import"]["concept_labels"]
    target = project_tmp / "configs" / "missing-labels.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(CuratorImportError, match="concept_labels"):
        load_import_profile("configs/missing-labels.yaml", project_tmp)
    payload["knowledge_curator_import"]["concept_labels"] = None
    target.write_text(yaml.safe_dump(payload), encoding="utf-8")
    assert load_import_profile("configs/missing-labels.yaml", project_tmp).concept_labels is None


# --- bindings ----------------------------------------------------------------------------


def test_keyword_bindings_cover_the_old_and_the_new_label_case_insensitively() -> None:
    entry = ConceptLabelEntry(ONE, "Quân hiệu", "Phù hiệu", ("a",))
    bound = keyword_bindings([entry])
    assert bound[fold("QUÂN HIỆU")] is entry and bound[fold("phù hiệu")] is entry
    assert unicodedata.normalize("NFD", "Quân hiệu").casefold() not in bound


def test_the_version_id_is_deterministic_and_changes_with_any_label() -> None:
    base = ConceptLabelEntry(ONE, "Old", "New", ("a", "b"))
    assert base.version_id == ConceptLabelEntry(ONE, "Old", "New", ("a", "b")).version_id
    assert base.version_id.startswith(f"{ONE}-lbl-")
    others = [
        ConceptLabelEntry(ONE, "Old", "New", ("a",)),
        ConceptLabelEntry(ONE, "Old", "New2", ("a", "b")),
        ConceptLabelEntry(TWO, "Old", "New", ("a", "b")),
    ]
    assert len({base.version_id, *(o.version_id for o in others)}) == 4


def test_check_text_accepts_ordinary_vietnamese_and_english() -> None:
    for text in ("Hầu đồng", "áo dài", "Ha Long Bay", "Landmark81", "phở bò"):
        assert check_text(text, "x", max_chars=64) == text


def test_label_table_preserves_east_asian_names_and_derives_the_existing_identity() -> None:
    previous = "ベトナムの交領衣"
    preferred = "西贡地标塔 Landmark 81"
    alias = "베트남 해상 시설 DK1"
    (entry,) = parse_label_table(_table([(ONE, previous, preferred, alias)]), _RULE)
    expected = ConceptLabelEntry(ONE, previous, preferred, (alias,))
    assert entry == expected
    assert entry.version_id == expected.version_id


def test_the_approval_model_is_closed(project_root: Path) -> None:
    with pytest.raises(ValidationError):
        ConceptLabelApproval.model_validate({"schema": "concept-labels-approval-v1"})


# --- properties of the grammar (derandomized under the ci profile) -----------------------

_POOL = (
    "Bánh",
    "BÁNH",
    "bánh",
    "Phở",
    "phở",
    "Đồng",
    "đồng",
    "Hầu bóng",
    "Xyz",
    "xyz",
    "Landmark81",
    "Ha Long Bay",
    "ha long bay",
)
_LABELS = ("Alpha one", "Beta two")
_BANNED = "phở"
_RULE = ConceptLabelRule(
    table_file="t.csv",
    table_sha256="0" * 64,
    approval_file="a.json",
    approval_sha256="0" * 64,
    max_concepts=8,
    max_aliases_per_concept=8,
    max_alias_characters=32,
    max_table_bytes=65536,
    banned_aliases=(_BANNED,),
)


def _grid(first: list[str], second: list[str]) -> bytes:
    rows: list[tuple[str, str, str, str]] = []
    for concept_id, label, aliases in ((ONE, _LABELS[0], first), (TWO, _LABELS[1], second)):
        rows += [(concept_id, label, label, alias) for alias in aliases] or [
            (concept_id, label, label, "")
        ]
    return _table(rows)


@given(st.lists(st.sampled_from(_POOL), max_size=5), st.lists(st.sampled_from(_POOL), max_size=5))
def test_property_a_table_is_accepted_exactly_when_the_folded_aliases_are_clean(
    first: list[str], second: list[str]
) -> None:
    keys = [fold(alias) for alias in (*first, *second)]
    clean = (
        len(keys) == len(set(keys))
        and not set(keys) & {fold(label) for label in _LABELS}
        and fold(_BANNED) not in keys
    )
    try:
        entries = parse_label_table(_grid(first, second), _RULE)
    except ConceptLabelError:
        assert not clean
        return
    assert clean
    assert sorted(a for e in entries for a in e.aliases) == sorted((*first, *second))


@given(
    st.lists(st.sampled_from(_POOL[3:]), unique_by=fold, min_size=1, max_size=5).filter(
        lambda items: fold(_BANNED) not in {fold(i) for i in items}
    ),
    st.randoms(use_true_random=False),
)
def test_property_row_order_changes_neither_entries_nor_version_ids(
    aliases: list[str], random: Any
) -> None:
    rows = [(ONE, _LABELS[0], _LABELS[0], alias) for alias in aliases]
    shuffled = list(rows)
    random.shuffle(shuffled)
    left = parse_label_table(_table(rows), _RULE)
    right = parse_label_table(_table(shuffled), _RULE)
    assert left == right
    assert [e.version_id for e in left] == [e.version_id for e in right]


@given(st.text(max_size=12))
def test_property_accepted_text_is_clean_nfc_and_its_decomposition_is_refused(value: str) -> None:
    try:
        check_text(value, "x", max_chars=32)
    except ConceptLabelError:
        return
    assert unicodedata.normalize("NFC", value) == value
    assert unicodedata.normalize("NFKC", value) == value
    assert value == value.strip() and "  " not in value and value
    assert all(unicodedata.category(c)[0] not in {"C"} for c in value)
    decomposed = unicodedata.normalize("NFD", value)
    if decomposed != value:
        with pytest.raises(ConceptLabelError):
            check_text(decomposed, "x", max_chars=64)


@given(st.text(max_size=12))
def test_property_fold_is_idempotent_and_blind_to_the_unicode_form(value: str) -> None:
    assert fold(fold(value)) == fold(value)
    assert fold(unicodedata.normalize("NFD", value)) == fold(value)
