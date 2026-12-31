"""n6fixb cause B: a round-skip annotation must not turn a reviewable failure into a terminal."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.edit_rounds as edit_rounds
import image_correction.reference_pass_execution as pass_execution
from image_correction.candidate_coordinator import _has_bound_raw_candidate, _is_reviewable
from image_correction.edit_round_reasons import (
    EDIT_ROUNDS_EXHAUSTED,
    ROUND_ANNOTATION_REASON_CODES,
    ROUND_KEEP_UNCHANGED_OFF,
    ROUND_SCOPE_UNSUPPORTED,
    ROUNDS_DEADLINE_UNAVAILABLE,
    ROUNDS_NOT_APPLICABLE_RESIZED,
    without_round_annotations,
)
from tests.unit.test_fix282_edit_rounds import _eligible, _rounds_without_editor, _unowned_support

ANNOTATIONS = sorted(ROUND_ANNOTATION_REASON_CODES)


def _bound(result: Any) -> bool:
    return _has_bound_raw_candidate(result) and _is_reviewable(result)


def test_the_annotation_set_is_exactly_the_named_round_codes() -> None:
    # Class sweep: every code the round loops append after the gate decided.
    named = {
        ROUND_SCOPE_UNSUPPORTED,
        ROUNDS_NOT_APPLICABLE_RESIZED,
        ROUNDS_DEADLINE_UNAVAILABLE,
        EDIT_ROUNDS_EXHAUSTED,
        ROUND_KEEP_UNCHANGED_OFF,
    }
    assert named == set(ROUND_ANNOTATION_REASON_CODES)


def test_the_fixture_is_a_bound_retry_shaped_failure() -> None:
    first = _eligible().first
    assert edit_rounds.retry_shaped(first) and _bound(first)
    assert first.final_decision is not None
    assert first.final_decision.reason_codes == first.reason_codes


@pytest.mark.parametrize("code", ANNOTATIONS)
@pytest.mark.parametrize("writer", [edit_rounds._with_reason, pass_execution._with_reason])
def test_every_round_annotation_keeps_the_failure_bound_and_reviewable(
    code: str, writer: Any
) -> None:
    annotated = writer(_eligible().first, code)
    assert code in annotated.reason_codes
    assert annotated.reason_codes != annotated.final_decision.reason_codes
    assert _bound(annotated)


def test_the_resized_skip_of_the_real_loop_stays_reviewable() -> None:
    # The reproduced lr779-edit-attr-02-r9 shape: a resized send ends the loop by name.
    eligible = _eligible()
    first = eligible.first.model_copy(update={"sent_resize": object()})
    result = _rounds_without_editor(first, eligible.support, 2)
    assert ROUNDS_NOT_APPLICABLE_RESIZED in result.reason_codes
    assert _bound(result)


def test_the_scope_skip_of_the_real_loop_stays_reviewable() -> None:
    eligible = _eligible()
    result = _rounds_without_editor(eligible.first, _unowned_support(), 2)
    assert ROUND_SCOPE_UNSUPPORTED in result.reason_codes
    assert _bound(result)


def test_an_unknown_extra_code_still_fails_closed() -> None:
    first = _eligible().first
    for extra in ("candidate_outcome_unknown", "edit_rounds_exhausted_extra", ""):
        tampered = first.model_copy(update={"reason_codes": (*first.reason_codes, extra)})
        assert not _has_bound_raw_candidate(tampered)


def test_a_missing_decision_code_still_fails_closed() -> None:
    first = _eligible().first
    assert first.final_decision is not None
    for kept in (first.reason_codes[:1], ()):
        shrunk = first.model_copy(update={"reason_codes": (*kept, ROUNDS_NOT_APPLICABLE_RESIZED)})
        assert not _has_bound_raw_candidate(shrunk)


def test_an_annotation_inside_the_gate_decision_is_not_set_aside() -> None:
    first = _eligible().first
    assert first.final_decision is not None
    decision = first.final_decision.model_copy(
        update={"reason_codes": (*first.reason_codes, ROUND_SCOPE_UNSUPPORTED)}
    )
    both = first.model_copy(
        update={
            "final_decision": decision,
            "reason_codes": (*first.reason_codes, ROUND_SCOPE_UNSUPPORTED),
        }
    )
    assert not _has_bound_raw_candidate(both)


@given(
    annotations=st.lists(st.sampled_from(ANNOTATIONS), max_size=6),
    extras=st.lists(
        st.text(alphabet="abcdefghij_", min_size=1, max_size=12).filter(
            lambda value: value not in ROUND_ANNOTATION_REASON_CODES
        ),
        max_size=2,
    ),
)
def test_property_only_named_annotations_are_set_aside(
    annotations: list[str], extras: list[str]
) -> None:
    first = _eligible().first
    decided = first.reason_codes
    codes = tuple(dict.fromkeys((*decided, *annotations, *extras)))
    # The helper is the whole rule: it removes the named codes and nothing else, in order.
    assert without_round_annotations(codes) == tuple(
        code for code in codes if code not in ROUND_ANNOTATION_REASON_CODES
    )
    candidate = first.model_copy(update={"reason_codes": codes})
    extras_left = [code for code in extras if code not in decided]
    assert _has_bound_raw_candidate(candidate) is (not extras_left)
