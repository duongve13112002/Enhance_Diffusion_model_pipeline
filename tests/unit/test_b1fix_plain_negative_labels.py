"""b1fix A3: negative row labels read by the local correction planner carry texts only.

The requirement ids stay in the row's structured fields; the label has no bracketed scaffold
and no opaque id, so the reader is never asked to resolve an id it cannot see.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from image_correction.audit_plan import RequirementKind
from image_correction.observation_audit import _requirement_label
from image_correction.requirement_ledger import (
    negative_requirement_label,
    negative_requirement_plain_label,
)


def texts() -> dict[str, str]:
    return {"req-7f3a": "a dog", "req-91bc": "a red ball", "req-c0de": "no barking"}


@pytest.mark.parametrize(
    ("target", "participants", "expected"),
    [
        (
            "predicate",
            ("req-7f3a", "req-91bc"),
            "no barking (forbidden state or action; keep visible: a dog; a red ball)",
        ),
        (
            "req-91bc",
            ("req-91bc", "req-7f3a"),
            "no barking (excluded: a red ball; keep visible: a dog)",
        ),
        ("req-91bc", ("req-91bc",), "no barking (excluded: a red ball)"),
        (None, (), "no barking (negative scope untyped)"),
    ],
)
def test_the_plain_label_names_texts_only(
    target: str | None, participants: tuple[str, ...], expected: str
) -> None:
    label = negative_requirement_plain_label("no barking", target, participants, texts())
    assert label == expected
    assert "[" not in label and "]" not in label
    assert not any(identifier in label for identifier in texts())
    assert "Forbidden predicate" not in label
    # The verifier label (not this reader's) keeps its ids: the A3 change is scoped.
    if target is not None:
        assert "[" in negative_requirement_label("no barking", target, participants, texts())


def test_the_audit_row_label_of_a_bound_negative_has_no_id_scaffold() -> None:
    """Labelled double: the ledger and the row carry only the fields the label reads."""

    ledger = SimpleNamespace(
        requirements=[SimpleNamespace(id=key, text=value) for key, value in texts().items()],
        edit_job=None,
    )
    item = SimpleNamespace(
        kind=RequirementKind.NEGATIVE,
        text="no barking",
        negative_target="predicate",
        depends_on=("req-7f3a",),
    )
    label = _requirement_label(ledger, item)  # type: ignore[arg-type]
    assert label == "no barking (forbidden state or action; keep visible: a dog)"
    unbound = SimpleNamespace(
        kind=RequirementKind.NEGATIVE, text="no rain", negative_target=None, depends_on=()
    )
    label = _requirement_label(ledger, unbound)  # type: ignore[arg-type]
    assert label == "must NOT appear: no rain"
