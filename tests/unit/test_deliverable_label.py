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
    LABEL_AWAITING_REVIEW,
    LABEL_NOT_EDITED,
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    MAX_HEADER_UNMET_REQUIREMENTS,
    MAX_UNMET_REQUIREMENTS,
    REASON_CANDIDATE_REPORT_UNREADABLE,
    REASON_COMPLETED_WITH_DEFECTS,
    REASON_COMPOSITE_NOT_CERTIFIED,
    REASON_REASON_NOT_RECORDED,
    REASON_UNMET_LIST_TRUNCATED,
    REASON_UNMET_LIST_UNAVAILABLE,
    DeliverableLabel,
    edit_label_for,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
DIGEST = "ab" * 32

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
        ("not_met", ("why",), tuple(f"R{index}" for index in range(65))),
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
    ids = tuple(f"R{index}" for index in range(MAX_HEADER_UNMET_REQUIREMENTS + 7))
    label = edit_label_for("completed_unverified", reason_code="why", violated_requirement_ids=ids)
    assert label.label == LABEL_NOT_MET
    assert label.unmet_requirement_ids == ids
    assert REASON_UNMET_LIST_TRUNCATED in label.reason_codes
    assert DeliverableLabel.from_record(label.record()).unmet_requirement_ids == ids
    headers = label.headers(DIGEST)
    assert headers[HEADER_UNMET_REQUIREMENTS] == ",".join(ids[:MAX_HEADER_UNMET_REQUIREMENTS])
    assert REASON_UNMET_LIST_TRUNCATED in headers[HEADER_REASON_CODES].split(",")
    # At the header budget nothing is cut and nothing is flagged.
    exact = edit_label_for(
        "completed_unverified",
        reason_code="why",
        violated_requirement_ids=ids[:MAX_HEADER_UNMET_REQUIREMENTS],
    )
    assert REASON_UNMET_LIST_TRUNCATED not in exact.reason_codes
    assert exact.headers(DIGEST)[HEADER_UNMET_REQUIREMENTS].count(",") + 1 == (
        MAX_HEADER_UNMET_REQUIREMENTS
    )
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


def _names_passed(node: ast.AST) -> bool:
    """True when the subtree names the passed label by constant or by literal."""

    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id == "LABEL_PASSED":
            return True
        if isinstance(child, ast.Attribute) and child.attr == "LABEL_PASSED":
            return True
        if isinstance(child, ast.Constant) and child.value == "passed":
            return True
    return False


def _call_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else ""


def _passed_constructions(tree: ast.AST) -> list[int]:
    """Lines that build a label naming ``passed``: any call form or a record literal."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            by_keyword = any(
                keyword.arg == "label" and _names_passed(keyword.value) for keyword in node.keywords
            )
            by_builder = _call_name(node) in {"DeliverableLabel", "from_record"} and any(
                _names_passed(part) for part in (*node.args, *(k.value for k in node.keywords))
            )
            if by_keyword or by_builder:
                lines.append(node.lineno)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if (
                    isinstance(key, ast.Constant)
                    and key.value == "label"
                    and value is not None
                    and _names_passed(value)
                ):
                    lines.append(node.lineno)
    return lines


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


def test_only_the_label_function_names_passed_in_the_source_tree() -> None:
    """Single writer: no other function in ``src`` decides that a delivered image passed."""

    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "deliverable_label.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders.extend(f"{path.name}:{line}" for line in _passed_constructions(tree))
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
    # Only the edit-flow label function constructs a passed label; the class validates one.
    assert writers == {"edit_label_for"}
    assert vocabulary.LABEL_PASSED == "passed"
