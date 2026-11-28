"""Deliverable label vocabulary, consistency rules, header form and single-writer tests."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import deliverable_label as vocabulary
from image_correction.deliverable_label import (
    DELIVERABLE_LABELS,
    HEADER_REASON_CODES,
    HEADER_SHA256,
    HEADER_STATUS,
    HEADER_UNMET_REQUIREMENTS,
    HEADER_UNMET_TRUNCATED,
    LABEL_AWAITING_REVIEW,
    LABEL_NOT_EDITED,
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    MAX_HEADER_VALUE_BYTES,
    MAX_REASON_CODES,
    MAX_UNMET_REQUIREMENTS,
    REASON_CANDIDATE_REPORT_UNREADABLE,
    REASON_COMPLETED_WITH_DEFECTS,
    REASON_COMPOSITE_NOT_CERTIFIED,
    REASON_PASS_GATE_NOT_MET,
    REASON_PASS_NOT_BOUND,
    REASON_REASON_NOT_RECORDED,
    REASON_REASONS_TRUNCATED,
    REASON_UNMET_LIST_TRUNCATED,
    REASON_UNMET_LIST_UNAVAILABLE,
    DeliverableLabel,
    bounded_reasons,
    demote_unbound,
    edit_label_for,
    generation_label_for,
    header_unmet_ids,
    label_rank,
    prefer_second,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
DIGEST = "ab" * 32
# The longest requirement id the grammar allows (128 characters), so a header holds only
# ``WHOLE_IDS`` of them: n ids take 129 * n - 1 bytes.
ID_BYTES = 128
WHOLE_IDS = (MAX_HEADER_VALUE_BYTES + 1) // (ID_BYTES + 1)


def long_id(index: int) -> str:
    return f"{index:03d}".ljust(ID_BYTES, "x")


reason_tokens = st.from_regex(r"[a-z][a-z0-9_.:-]{0,30}", fullmatch=True)
requirement_ids = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,30}", fullmatch=True)


def test_vocabulary_is_exactly_the_decided_labels_and_headers() -> None:
    expected = {"passed", "unverified", "not_met", "not_edited", "awaiting_review"}
    assert set(DELIVERABLE_LABELS) == expected
    assert (HEADER_STATUS, HEADER_SHA256, HEADER_REASON_CODES, HEADER_UNMET_REQUIREMENTS) == (
        "X-Image-Status",
        "X-Image-Sha256",
        "X-Image-Reason-Codes",
        "X-Image-Unmet-Requirements",
    )


@pytest.mark.parametrize(
    ("label", "reasons", "unmet"),
    [
        ("passed", ("any_reason",), ()),
        ("passed", (), ("R1",)),
        ("not_met", ("violated",), ()),
        ("unverified", ("why",), ("R1",)),
        ("not_edited", ("why",), ("R1",)),
        ("awaiting_review", ("why",), ("R1",)),
        ("unverified", (), ()),
        ("not_edited", (), ()),
        ("awaiting_review", (), ()),
        ("not_met", (), ("R1",)),
        ("passed ", (), ()),
        ("PASSED", (), ()),
        ("", (), ()),
        ("unverified", ("Upper",), ()),
        ("unverified", ("a,b",), ()),
        ("unverified", ("dup", "dup"), ()),
        ("not_met", ("why",), ("R1", "R1")),
        ("not_met", ("why",), ("R,1",)),
        ("not_met", ("why",), ("",)),
        ("unverified", tuple(f"r{index}" for index in range(33)), ()),
        ("not_met", ("why",), tuple(long_id(index) for index in range(WHOLE_IDS + 1))),
        ("not_met", ("why", "unmet_list_truncated"), tuple(f"R{i}" for i in range(257))),
    ],
)
def test_inconsistent_labels_cannot_be_built(
    label: str, reasons: tuple[str, ...], unmet: tuple[str, ...]
) -> None:
    with pytest.raises(ValueError):
        DeliverableLabel(label, reasons, unmet)


def test_consistent_labels_build_and_round_trip_through_the_stored_record() -> None:
    for label in (
        DeliverableLabel(LABEL_PASSED),
        DeliverableLabel(LABEL_UNVERIFIED, ("why",)),
        DeliverableLabel(LABEL_NOT_EDITED, ("why", "more")),
        DeliverableLabel(LABEL_AWAITING_REVIEW, ("why",)),
        DeliverableLabel(LABEL_NOT_MET, ("why",), ("R1", "R2")),
    ):
        assert DeliverableLabel.from_record(label.record()) == label
    assert DeliverableLabel(LABEL_PASSED).is_pass
    assert not DeliverableLabel(LABEL_UNVERIFIED, ("why",)).is_pass


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"label": "passed", "reason_codes": "x", "unmet_requirement_ids": []},
        {"label": "passed", "reason_codes": [], "unmet_requirement_ids": None},
        {"label": "passed", "reason_codes": [1], "unmet_requirement_ids": []},
        {"label": 1, "reason_codes": [], "unmet_requirement_ids": []},
        {"label": "passed", "reason_codes": ["x"], "unmet_requirement_ids": []},
        {"label": "other", "reason_codes": ["x"], "unmet_requirement_ids": []},
    ],
)
def test_malformed_stored_label_is_refused(record: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        DeliverableLabel.from_record(record)


def test_headers_equal_the_record_and_list_unmet_only_for_not_met() -> None:
    not_met = DeliverableLabel(LABEL_NOT_MET, ("why", "more"), ("R1", "R2"))
    assert not_met.headers(DIGEST) == {
        "X-Image-Status": "not_met",
        "X-Image-Sha256": DIGEST,
        "X-Image-Reason-Codes": "why,more",
        "X-Image-Unmet-Requirements": "R1,R2",
    }
    passed = DeliverableLabel(LABEL_PASSED).headers(DIGEST)
    assert passed == {
        "X-Image-Status": "passed",
        "X-Image-Sha256": DIGEST,
        "X-Image-Reason-Codes": "",
    }
    assert HEADER_UNMET_REQUIREMENTS not in DeliverableLabel(LABEL_UNVERIFIED, ("why",)).headers(
        DIGEST
    )
    for bad in ("", "AB" * 32, "ab" * 31, "zz" * 32):
        with pytest.raises(ValueError):
            DeliverableLabel(LABEL_PASSED).headers(bad)


def test_a_long_unmet_list_stays_whole_in_the_record_and_is_cut_only_in_the_header() -> None:
    ids = tuple(long_id(index) for index in range(WHOLE_IDS + 7))
    label = edit_label_for("completed_unverified", reason_code="why", violated_requirement_ids=ids)
    assert label.label == LABEL_NOT_MET
    assert label.unmet_requirement_ids == ids
    assert REASON_UNMET_LIST_TRUNCATED in label.reason_codes
    assert DeliverableLabel.from_record(label.record()).unmet_requirement_ids == ids
    headers = label.headers(DIGEST)
    assert headers[HEADER_UNMET_REQUIREMENTS] == ",".join(ids[:WHOLE_IDS])
    assert headers[HEADER_UNMET_TRUNCATED] == str(len(ids))
    assert REASON_UNMET_LIST_TRUNCATED in headers[HEADER_REASON_CODES].split(",")
    # At the header budget nothing is cut and nothing is flagged.
    exact = edit_label_for(
        "completed_unverified", reason_code="why", violated_requirement_ids=ids[:WHOLE_IDS]
    )
    assert REASON_UNMET_LIST_TRUNCATED not in exact.reason_codes
    exact_headers = exact.headers(DIGEST)
    assert exact_headers[HEADER_UNMET_REQUIREMENTS].count(",") + 1 == WHOLE_IDS
    assert HEADER_UNMET_TRUNCATED not in exact_headers
    # The record bound is the only refusal: past it the label cannot be built at all.
    with pytest.raises(ValueError):
        DeliverableLabel(
            LABEL_NOT_MET,
            ("why", REASON_UNMET_LIST_TRUNCATED),
            tuple(f"R{index}" for index in range(MAX_UNMET_REQUIREMENTS + 1)),
        )
    DeliverableLabel(
        LABEL_NOT_MET,
        ("why", REASON_UNMET_LIST_TRUNCATED),
        tuple(f"R{index}" for index in range(MAX_UNMET_REQUIREMENTS)),
    )


def test_the_header_budget_is_a_byte_limit_cut_at_id_boundaries() -> None:
    ids = tuple(long_id(index) for index in range(WHOLE_IDS + 1))
    fits = header_unmet_ids(ids[:WHOLE_IDS])
    assert fits == ids[:WHOLE_IDS]
    assert len(",".join(fits).encode("utf-8")) == WHOLE_IDS * (ID_BYTES + 1) - 1
    assert len(",".join(fits).encode("utf-8")) <= MAX_HEADER_VALUE_BYTES
    # One more id would pass the limit: it is dropped whole, never cut inside.
    assert header_unmet_ids(ids) == ids[:WHOLE_IDS]
    assert header_unmet_ids(()) == ()
    # Exactly at the limit nothing is cut; one byte over cuts the last id.
    exact = ("a" * (MAX_HEADER_VALUE_BYTES - 3), "b")
    assert len(",".join(exact).encode("utf-8")) == MAX_HEADER_VALUE_BYTES - 1
    assert header_unmet_ids(exact) == exact
    at_limit = ("a" * (MAX_HEADER_VALUE_BYTES - 2), "b")
    assert len(",".join(at_limit).encode("utf-8")) == MAX_HEADER_VALUE_BYTES
    assert header_unmet_ids(at_limit) == at_limit
    over = ("a" * (MAX_HEADER_VALUE_BYTES - 1), "b")
    assert len(",".join(over).encode("utf-8")) == MAX_HEADER_VALUE_BYTES + 1
    assert header_unmet_ids(over) == over[:1]


def test_a_multi_byte_id_at_the_boundary_is_counted_in_bytes_and_never_split() -> None:
    # "é" is two bytes in UTF-8; ids are counted by encoded size, whole or not at all. (The
    # id grammar is ASCII, so this guards the helper itself, not an accepted label.)
    head = "a" * (MAX_HEADER_VALUE_BYTES - 2)
    assert len(",".join((head, "é")).encode("utf-8")) == MAX_HEADER_VALUE_BYTES + 1
    assert header_unmet_ids((head, "é")) == (head,)
    assert header_unmet_ids((head, "b")) == (head, "b")
    kept = header_unmet_ids((head, "éé", "x"))
    assert kept == (head,)
    assert all(item.encode("utf-8").decode("utf-8") == item for item in kept)
    with pytest.raises(ValueError):
        DeliverableLabel(LABEL_NOT_MET, ("why",), ("é",))


def test_the_longest_reason_list_always_fits_one_header_value() -> None:
    reasons = tuple(f"r{index:02d}".ljust(128, "r") for index in range(MAX_REASON_CODES))
    label = DeliverableLabel(LABEL_UNVERIFIED, reasons)
    value = label.headers(DIGEST)[HEADER_REASON_CODES]
    assert value == ",".join(reasons)
    assert len(value.encode("utf-8")) <= MAX_HEADER_VALUE_BYTES


def test_a_list_over_the_byte_budget_must_state_the_cut() -> None:
    ids = tuple(long_id(index) for index in range(WHOLE_IDS + 1))
    with pytest.raises(ValueError):
        DeliverableLabel(LABEL_NOT_MET, ("why",), ids)
    DeliverableLabel(LABEL_NOT_MET, ("why", REASON_UNMET_LIST_TRUNCATED), ids)
    # Within the byte budget no statement is required, however many short ids it holds.
    DeliverableLabel(
        LABEL_NOT_MET, ("why",), tuple(f"R{index}" for index in range(MAX_UNMET_REQUIREMENTS))
    )


@given(st.lists(st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", fullmatch=True), max_size=80))
def test_the_header_cut_is_a_prefix_that_fits_and_is_maximal(ids: list[str]) -> None:
    values = tuple(ids)
    kept = header_unmet_ids(values)
    assert values[: len(kept)] == kept
    assert len(",".join(kept).encode("utf-8")) <= MAX_HEADER_VALUE_BYTES
    if len(kept) < len(values):
        assert len(",".join(values[: len(kept) + 1]).encode("utf-8")) > MAX_HEADER_VALUE_BYTES


def test_state_map_of_the_edit_flow() -> None:
    assert edit_label_for("completed", reason_code=None) == DeliverableLabel(LABEL_PASSED)
    assert edit_label_for(
        "completed_unverified", reason_code="candidate_accepted_unverified"
    ) == DeliverableLabel(LABEL_UNVERIFIED, ("candidate_accepted_unverified",))
    assert edit_label_for(
        "completed_unverified", reason_code="x_reason", violated_requirement_ids=("R1",)
    ) == DeliverableLabel(LABEL_NOT_MET, ("x_reason",), ("R1",))
    assert edit_label_for(
        "completed_unverified", reason_code=None, source_unedited=True, defect_reasons=("no_edit",)
    ) == DeliverableLabel(LABEL_NOT_EDITED, ("no_edit",))
    assert edit_label_for(
        "awaiting_candidate_review", reason_code="review_needed"
    ) == DeliverableLabel(LABEL_AWAITING_REVIEW, ("review_needed",))
    assert edit_label_for("awaiting_candidate_review", reason_code=None) == DeliverableLabel(
        LABEL_AWAITING_REVIEW, (REASON_REASON_NOT_RECORDED,)
    )
    assert edit_label_for("completed_unverified", reason_code=None) == DeliverableLabel(
        LABEL_UNVERIFIED, (REASON_REASON_NOT_RECORDED,)
    )


@pytest.mark.parametrize(
    ("kwargs", "expected_label", "expected_reason"),
    [
        ({"defect_reasons": ("a_defect",)}, LABEL_UNVERIFIED, "a_defect"),
        ({"violated_requirement_ids": ("R1",)}, LABEL_NOT_MET, REASON_COMPLETED_WITH_DEFECTS),
        ({"source_unedited": True}, LABEL_NOT_EDITED, REASON_COMPLETED_WITH_DEFECTS),
        ({"composite_certified": False}, LABEL_UNVERIFIED, REASON_COMPOSITE_NOT_CERTIFIED),
        ({"unmet_list_available": False}, LABEL_UNVERIFIED, REASON_UNMET_LIST_UNAVAILABLE),
        ({"report_readable": False}, LABEL_UNVERIFIED, REASON_CANDIDATE_REPORT_UNREADABLE),
    ],
)
def test_a_completed_state_with_any_contradiction_is_never_passed(
    kwargs: dict[str, object], expected_label: str, expected_reason: str
) -> None:
    label = edit_label_for("completed", reason_code=None, **kwargs)  # type: ignore[arg-type]
    assert label.label == expected_label
    assert expected_reason in label.reason_codes
    assert REASON_COMPLETED_WITH_DEFECTS in label.reason_codes
    assert not label.is_pass


@given(
    state=st.sampled_from(["completed", "completed_unverified", "awaiting_candidate_review"]),
    reason=st.one_of(st.none(), reason_tokens),
    defects=st.lists(reason_tokens, max_size=4, unique=True).map(tuple),
    violated=st.lists(requirement_ids, max_size=4, unique=True).map(tuple),
    unmet_available=st.booleans(),
    source_unedited=st.booleans(),
    certified=st.booleans(),
    readable=st.booleans(),
)
def test_any_defect_input_never_yields_passed(
    state: str,
    reason: str | None,
    defects: tuple[str, ...],
    violated: tuple[str, ...],
    unmet_available: bool,
    source_unedited: bool,
    certified: bool,
    readable: bool,
) -> None:
    label = edit_label_for(
        state,  # type: ignore[arg-type]
        reason_code=reason,
        defect_reasons=defects,
        violated_requirement_ids=violated,
        unmet_list_available=unmet_available,
        source_unedited=source_unedited,
        composite_certified=certified,
        report_readable=readable,
    )
    defective = bool(
        defects
        or violated
        or source_unedited
        or not certified
        or not unmet_available
        or not readable
    )
    if label.is_pass:
        assert state == "completed" and not defective
        assert label.reason_codes == () and label.unmet_requirement_ids == ()
    if defective or state != "completed":
        assert not label.is_pass
    assert label.label in DELIVERABLE_LABELS
    assert DeliverableLabel.from_record(label.record()) == label
    if label.label == LABEL_NOT_MET:
        assert set(label.unmet_requirement_ids) == set(violated)
    if not certified:
        # B5: an uncertified composite is never silent, in any state (E10).
        assert REASON_COMPOSITE_NOT_CERTIFIED in label.reason_codes
        assert not label.is_pass


def _folded(node: ast.AST) -> str | None:
    """The string a constant expression evaluates to (``"pass" + "ed"``, an f-string of
    constants, a ``join`` of constants, ``.lower()``), else ``None``."""

    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _folded(node.left), _folded(node.right)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.JoinedStr):
        parts = [
            _folded(part.value) if isinstance(part, ast.FormattedValue) else _folded(part)
            for part in node.values
        ]
        return None if any(part is None for part in parts) else "".join(str(p) for p in parts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "join" and len(node.args) == 1:
            sep, items = _folded(node.func.value), node.args[0]
            if sep is not None and isinstance(items, ast.Tuple | ast.List):
                texts = [_folded(item) for item in items.elts]
                return None if any(text is None for text in texts) else sep.join(map(str, texts))
        if node.func.attr in {"lower", "casefold"} and not node.args:
            text = _folded(node.func.value)
            return None if text is None else text.lower()
    return None


def _names_passed(node: ast.AST) -> bool:
    """True when the subtree names the passed label by constant, literal or folded string."""

    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id == "LABEL_PASSED":
            return True
        if isinstance(child, ast.Attribute) and child.attr == "LABEL_PASSED":
            return True
        if _folded(child) == "passed":
            return True
    return False


def _is_label_key(node: ast.AST) -> bool:
    """The record key ``label`` or the status header, as a literal, a fold or the constant."""

    if isinstance(node, ast.Name | ast.Attribute):
        return (node.id if isinstance(node, ast.Name) else node.attr) == "HEADER_STATUS"
    text = _folded(node)
    return text is not None and text.lower() in {"label", "x-image-status"}


def _call_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else ""


def _passed_constructions(tree: ast.AST) -> list[int]:
    """Lines that write the passed label: a keyword, a builder call, a record or header
    literal, a subscript store, or a ``setattr``-like call with the label key and a pass."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            values = (*node.args, *(keyword.value for keyword in node.keywords))
            by_keyword = any(
                keyword.arg == "label" and _names_passed(keyword.value) for keyword in node.keywords
            )
            by_builder = _call_name(node) in {"DeliverableLabel", "from_record"} and any(
                _names_passed(part) for part in values
            )
            # setattr(x, "label", "passed"), object.__setattr__, setdefault, update-like calls.
            keyed = [index for index, part in enumerate(node.args) if _is_label_key(part)]
            by_key_value = any(
                _names_passed(part) for index in keyed for part in node.args[index + 1 :]
            )
            if by_keyword or by_builder or by_key_value:
                lines.append(node.lineno)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if (
                    key is not None
                    and _is_label_key(key)
                    and value is not None
                    and _names_passed(value)
                ):
                    lines.append(node.lineno)
        elif isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            stored = node.value
            if (
                stored is not None
                and _names_passed(stored)
                and any(
                    isinstance(target, ast.Subscript) and _is_label_key(target.slice)
                    for target in targets
                )
            ):
                lines.append(node.lineno)
    return lines


# Reading sites of an already-built label (a stored record, a response header, a correction
# offer): each re-validates what it reads and never decides a pass. Any other file or function
# that names ``DeliverableLabel`` outside a type annotation is a finding (a new reader needs
# a reviewer's decision, so it is added here by hand).
READERS: dict[str, frozenset[str]] = {
    "correction_jobs.py": frozenset({"_parse_deliverable"}),
    "generation_http_client.py": frozenset({"_label_from_headers", "_require_declared"}),
    "generation_pipeline.py": frozenset({"_correction_image", "deliverable_image"}),
    # The live client re-validates a receipt's label through the shared class (R3-CI-FIX5).
    "wp8_live_io.py": frozenset({"_check_deliverable"}),
}


def _annotation_node_ids(tree: ast.AST) -> set[int]:
    skipped: set[int] = set()
    for node in ast.walk(tree):
        notes: list[ast.AST | None] = []
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            args = node.args
            every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
            notes = [*(arg.annotation for arg in every if arg is not None), node.returns]
        elif isinstance(node, ast.AnnAssign):
            notes = [node.annotation]
        for note in notes:
            if note is not None:
                skipped.update(id(child) for child in ast.walk(note))
    return skipped


def _label_references(tree: ast.AST, filename: str) -> list[int]:
    """Lines that name ``DeliverableLabel`` (a call, an alias, ``from_record`` as a value,
    ``getattr``) outside an annotation and outside the file's reading functions."""

    skipped = _annotation_node_ids(tree)
    allowed = READERS.get(filename, frozenset())
    lines: list[int] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
        names_label = (
            (isinstance(node, ast.Name) and node.id == "DeliverableLabel")
            or (isinstance(node, ast.Attribute) and node.attr == "DeliverableLabel")
            or (isinstance(node, ast.Constant) and node.value == "DeliverableLabel")
            or (
                isinstance(node, ast.ImportFrom)
                and any(a.name == "DeliverableLabel" and a.asname for a in node.names)
            )
        )
        if names_label and id(node) not in skipped and function not in allowed:
            lines.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "<module>")
    return lines


def _label_findings(tree: ast.AST, filename: str) -> list[int]:
    return sorted({*_passed_constructions(tree), *_label_references(tree, filename)})


@pytest.mark.parametrize(
    "source",
    [
        'DeliverableLabel("passed")',
        'DeliverableLabel(label="passed")',
        "DeliverableLabel(LABEL_PASSED)",
        "DeliverableLabel(label=LABEL_PASSED, reason_codes=())",
        'deliverable_label.DeliverableLabel("passed")',
        'DeliverableLabel.from_record({"label": "passed", "reason_codes": []})',
        'module.DeliverableLabel.from_record(record | {"label": LABEL_PASSED})',
        'replace(existing, label="passed")',
        'record = {"label": "passed"}',
    ],
)
def test_the_passed_detector_catches_every_construction_form(source: str) -> None:
    assert _passed_constructions(ast.parse(source)) != []


# B1 fix round 1 (F2): negative controls. Each form below mints or forwards a pass without a
# plain ``DeliverableLabel("passed")``; every one must be a finding of the full detector.
ROGUE_FORMS = [
    'object.__setattr__(label, "label", "passed")',
    'setattr(result, "label", "passed")',
    'setattr(result, "la" + "bel", LABEL_PASSED)',
    'result["label"] = "passed"',
    'result["label"] = "pass" + "ed"',
    "result[\"label\"] = f\"{'pa'}ss{'ed'}\"",
    'result["label"] = "".join(("pass", "ed"))',
    'result["label"] = "PASSED".lower()',
    'record["lab" + "el"] = "passed"',
    'headers["X-Image-Status"] = "passed"',
    'headers[HEADER_STATUS] = "passed"',
    'headers.setdefault("x-image-status", "passed")',
    '{"X-Image-Status": "passed"}',
    '{HEADER_STATUS: "pass" + "ed"}',
    '{"label": "pass" "ed"}',
    'DeliverableLabel("pass" + "ed")',
    "DeliverableLabel(state_name)",
    "DeliverableLabel(*arguments)",
    "DeliverableLabel(**fields)",
    "DeliverableLabel.from_record(offer)",
    "from_record = DeliverableLabel.from_record",
    "make = DeliverableLabel",
    'getattr(module, "DeliverableLabel")',
    "from image_correction.deliverable_label import DeliverableLabel as Maker",
    "module.DeliverableLabel.from_record(offer)",
]


@pytest.mark.parametrize("source", ROGUE_FORMS)
def test_the_label_detector_catches_every_forwarded_or_non_literal_writer(source: str) -> None:
    assert _label_findings(ast.parse(source), "rogue.py") != []
    # The same form inside a function is still a finding in a file that has other readers.
    wrapped = ast.parse("def not_a_reader():\n    " + source.replace("\n", "\n    "))
    assert _label_findings(wrapped, "generation_pipeline.py") != []


@pytest.mark.parametrize(
    "source",
    [
        'DeliverableLabel("unverified", ("why",))',
        'DeliverableLabel.from_record({"label": "not_met"})',
        'status = "passed"',
        'check = {"status": "passed"}',
        "DeliverableLabel(label)",
    ],
)
def test_the_passed_detector_ignores_other_labels_and_unrelated_statuses(source: str) -> None:
    assert _passed_constructions(ast.parse(source)) == []


@pytest.mark.parametrize(
    "source",
    [
        'object.__setattr__(self, "label", label)',
        'record["label"] = label',
        'record["status"] = "passed"',
        'headers["X-Other"] = "passed"',
        'text = "pass" + "word"',
        "def keep(label: DeliverableLabel) -> DeliverableLabel:\n    return label",
        "class Holder:\n    label: DeliverableLabel",
        "from image_correction.deliverable_label import DeliverableLabel",
    ],
)
def test_the_label_detector_ignores_annotations_imports_and_unrelated_writes(source: str) -> None:
    assert _label_findings(ast.parse(source), "rogue.py") == []


def test_a_listed_reading_function_may_name_the_label_class_and_no_other_may() -> None:
    reader = "def _correction_image(offer):\n    return DeliverableLabel.from_record(offer)"
    assert _label_findings(ast.parse(reader), "generation_pipeline.py") == []
    assert _label_findings(ast.parse(reader), "other_module.py") != []
    other = reader.replace("_correction_image", "_somewhere_else")
    assert _label_findings(ast.parse(other), "generation_pipeline.py") != []
    # A listed reader that also writes a literal pass is still a finding.
    mixed = reader + '\n    return DeliverableLabel("passed")'
    assert _label_findings(ast.parse(mixed), "generation_pipeline.py") != []


# Display-only readers of the passed token, by path under ``src/image_correction``: the test UI maps
# a stage record to an outcome word for its page and never builds a label or a header. The
# class and writer checks (``_label_findings``) still run on these files.
PASSED_TOKEN_DISPLAY_READERS: frozenset[str] = frozenset({"test_ui/outcome.py"})


def test_only_the_label_function_names_passed_in_the_source_tree() -> None:
    """Single writer: no other function in ``src`` decides that a delivered image passed."""

    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "deliverable_label.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders.extend(f"{path.name}:{line}" for line in _label_findings(tree, path.name))
        if path.relative_to(SRC).as_posix() in PASSED_TOKEN_DISPLAY_READERS:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "LABEL_PASSED":
                offenders.append(f"{path.name}:{node.lineno}")
            if isinstance(node, ast.ImportFrom) and any(
                alias.name == "LABEL_PASSED" for alias in node.names
            ):
                offenders.append(f"{path.name}:{node.lineno}")
            if isinstance(node, ast.Attribute) and node.attr == "LABEL_PASSED":
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []

    module = ast.parse((SRC / "deliverable_label.py").read_text(encoding="utf-8"))
    writers = {
        node.name
        for node in ast.walk(module)
        if isinstance(node, ast.FunctionDef) and _passed_constructions(node)
    }
    # Only the two flow label functions construct a passed label; the class validates one.
    # R3-ALWAYS-IMAGE (S0.6): was {"edit_label_for"}; the generation flow got its own writer.
    assert writers == {"edit_label_for", "generation_label_for"}
    assert vocabulary.LABEL_PASSED == "passed"


# --- the generation flow's label (R3-ALWAYS-IMAGE B1, decisions 382 and 384) ----------------

GENERATION_STATES = (
    "completed",
    "completed_unverified",
    "needs_review",
    "not_completed",
    "awaiting_selection",
    "failed",  # R3-ALWAYS-IMAGE B2 (Q2): a failed job's stored candidate, never a pass
)
reason_tuples = st.lists(reason_tokens, max_size=4).map(tuple)
id_tuples = st.lists(requirement_ids, max_size=4).map(tuple)


def test_a_clean_gate_pass_is_the_only_generation_pass() -> None:
    assert generation_label_for("completed", gate_passed=True) == DeliverableLabel(LABEL_PASSED)
    for state in GENERATION_STATES[1:]:
        assert not generation_label_for(state, gate_passed=True).is_pass, state


@pytest.mark.parametrize(
    "contradiction",
    [
        {"gate_passed": False},
        {"gate_passed": True, "defect_reasons": ("odd",)},
        {"gate_passed": True, "cap_reasons": ("verification_timeout",)},
        {"gate_passed": True, "violated_requirement_ids": ("R1",)},
        {"gate_passed": True, "unmet_list_available": False},
    ],
)
def test_a_completed_state_with_any_contradiction_is_not_a_pass(
    contradiction: dict[str, object],
) -> None:
    label = generation_label_for("completed", **contradiction)  # type: ignore[arg-type]
    assert not label.is_pass and REASON_COMPLETED_WITH_DEFECTS in label.reason_codes
    if contradiction["gate_passed"] is False:
        assert REASON_PASS_GATE_NOT_MET in label.reason_codes


def test_not_completed_is_not_met_only_with_a_measured_unmet_list() -> None:
    measured = generation_label_for(
        "not_completed", gate_passed=False, violated_requirement_ids=("R1", "R2")
    )
    assert (measured.label, measured.unmet_requirement_ids) == (LABEL_NOT_MET, ("R1", "R2"))
    unmeasured = generation_label_for("not_completed", gate_passed=False)
    assert unmeasured.label == LABEL_UNVERIFIED
    assert unmeasured.reason_codes == (REASON_REASON_NOT_RECORDED,)
    too_many = generation_label_for(
        "not_completed",
        gate_passed=False,
        violated_requirement_ids=tuple(f"R{i}" for i in range(MAX_UNMET_REQUIREMENTS + 1)),
    )
    assert too_many.label == LABEL_UNVERIFIED
    assert REASON_UNMET_LIST_UNAVAILABLE in too_many.reason_codes


def test_a_long_unmet_list_is_marked_truncated_in_the_header_budget() -> None:
    ids = tuple(long_id(i) for i in range(WHOLE_IDS + 1))
    label = generation_label_for("not_completed", gate_passed=False, violated_requirement_ids=ids)
    assert label.label == LABEL_NOT_MET and REASON_UNMET_LIST_TRUNCATED in label.reason_codes
    header = label.headers(DIGEST)[HEADER_UNMET_REQUIREMENTS].split(",")
    assert len(header) == WHOLE_IDS
    # Short ids all fit: a long list of them is neither cut nor flagged.
    short = generation_label_for(
        "not_completed",
        gate_passed=False,
        violated_requirement_ids=tuple(f"R{i}" for i in range(MAX_UNMET_REQUIREMENTS)),
    )
    assert REASON_UNMET_LIST_TRUNCATED not in short.reason_codes
    assert HEADER_UNMET_TRUNCATED not in short.headers(DIGEST)


def test_a_wait_is_awaiting_review_whatever_the_gate_says() -> None:
    for gate in (True, False):
        label = generation_label_for("awaiting_selection", gate_passed=gate)
        assert label.label == LABEL_AWAITING_REVIEW and not label.is_pass


def test_reason_tokens_are_bounded_and_a_cut_is_never_silent() -> None:
    many = tuple(f"reason_{i}" for i in range(40))
    bounded = bounded_reasons(many)
    assert len(bounded) == vocabulary.MAX_REASON_CODES and bounded[-1] == REASON_REASONS_TRUNCATED
    assert bounded_reasons(("a", "a", "b")) == ("a", "b")
    dropped = bounded_reasons(("fine", "Not A Token"))
    assert dropped == ("fine", REASON_REASONS_TRUNCATED)


def test_ranking_prefers_passed_over_unverified_over_not_met_and_ties_keep_the_first() -> None:
    passed = DeliverableLabel(LABEL_PASSED)
    unverified = DeliverableLabel(LABEL_UNVERIFIED, ("why",))
    not_met = DeliverableLabel(LABEL_NOT_MET, ("why",), ("R1",))
    edit_only = DeliverableLabel(LABEL_NOT_EDITED, ("why",))
    assert [label_rank(item) for item in (passed, unverified, not_met, edit_only)] == [3, 2, 1, 0]
    assert prefer_second(not_met, unverified) and prefer_second(unverified, passed)
    assert not prefer_second(unverified, unverified) and not prefer_second(passed, passed)
    assert not prefer_second(passed, unverified) and not prefer_second(unverified, not_met)
    assert not prefer_second(not_met, edit_only)


def test_demote_unbound_takes_a_pass_away_and_leaves_other_labels() -> None:
    demoted = demote_unbound(DeliverableLabel(LABEL_PASSED), ("from_record",))
    assert demoted.label == LABEL_UNVERIFIED
    assert demoted.reason_codes == (REASON_PASS_NOT_BOUND, "from_record")
    other = DeliverableLabel(LABEL_NOT_MET, ("why",), ("R1",))
    assert demote_unbound(other, ()) is other


@given(
    state=st.sampled_from(GENERATION_STATES),
    gate_passed=st.booleans(),
    defects=reason_tuples,
    caps=reason_tuples,
    violated=id_tuples,
    available=st.booleans(),
)
def test_property_a_generation_pass_needs_the_gate_and_nothing_against_it(
    state: str,
    gate_passed: bool,
    defects: tuple[str, ...],
    caps: tuple[str, ...],
    violated: tuple[str, ...],
    available: bool,
) -> None:
    label = generation_label_for(
        state,  # type: ignore[arg-type]
        gate_passed=gate_passed,
        defect_reasons=defects,
        cap_reasons=caps,
        violated_requirement_ids=violated,
        unmet_list_available=available,
    )
    clean = gate_passed and available and not (defects or caps or violated)
    assert label.is_pass == (state == "completed" and clean)
    assert (label.label == LABEL_AWAITING_REVIEW) == (state == "awaiting_selection")
    assert (label.label == LABEL_NOT_MET) == bool(label.unmet_requirement_ids)
    assert DeliverableLabel.from_record(label.record()) == label
    assert (HEADER_UNMET_REQUIREMENTS in label.headers(DIGEST)) == (label.label == LABEL_NOT_MET)


@given(
    first=st.sampled_from(sorted(DELIVERABLE_LABELS)),
    second=st.sampled_from(sorted(DELIVERABLE_LABELS)),
)
def test_property_a_replacement_is_never_a_downgrade_and_never_a_tie(
    first: str, second: str
) -> None:
    def build(name: str) -> DeliverableLabel:
        if name == LABEL_PASSED:
            return DeliverableLabel(name)
        return DeliverableLabel(name, ("why",), ("R1",) if name == LABEL_NOT_MET else ())

    one, two = build(first), build(second)
    if prefer_second(one, two):
        assert label_rank(two) > label_rank(one)
    assert not prefer_second(one, one)
    assert not (prefer_second(one, two) and prefer_second(two, one))
