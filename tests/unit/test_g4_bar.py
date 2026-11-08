"""The pre-registered G4 bar (``tests/fixtures/g4_expectations.json``) is checkable and consistent.

CPU only. The stored 8 GB replies of a5, c1 and c3 carry no not-applicable answer; the verdicts
placed on fragment rows below are SIMULATED, so these tests prove the bar's arithmetic and its
registration, never that the 2B model answers the sentence (the GPU check does).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.support.g4_bar import (
    NOT_APPLICABLE,
    UNVERIFIABLE,
    VIOLATED,
    JobJudgement,
    g4_passes,
    judge_job,
    load_expectations,
)

REPLAYS = Path(__file__).resolve().parents[1] / "fixtures" / "observation_8gb_replays.json"
SATISFIED = "satisfied"
# Labelled fixture fields, keyed by job and row ID; no verdict is inferred from answer prose.
_STRUCTURED_FIELDS = {
    "a5": (SATISFIED, VIOLATED),
    "c1": (
        VIOLATED,
        UNVERIFIABLE,
        VIOLATED,
        UNVERIFIABLE,
        UNVERIFIABLE,
        UNVERIFIABLE,
        UNVERIFIABLE,
    ),
    "c3": (VIOLATED, VIOLATED, VIOLATED, VIOLATED),
}


def _replay(job: str) -> dict[str, Any]:
    return json.loads(REPLAYS.read_text("utf-8"))[job]  # type: ignore[no-any-return]


def _rows(job: str, **overrides: str) -> list[tuple[str, str]]:
    """Stored rows of a replayed job as ``(excerpt, status)``; ``r<i>=status`` overrides one row."""

    replay = _replay(job)
    rows: list[tuple[str, str]] = []
    for index, item in enumerate(replay["requirements"]):
        status = _STRUCTURED_FIELDS[job][index]
        rows.append((item["excerpt"], overrides.get(f"r{index}", status)))
    return rows


def test_the_registration_covers_the_fourteen_edit_jobs_and_the_bar_is_the_pms() -> None:
    table = load_expectations()
    assert sorted(table["jobs"]) == [
        f"req-edit-{group}{number}"
        for group, count in (("a", 5), ("b", 5), ("c", 4))
        for number in range(1, count + 1)
    ]
    assert table["bar"]["max_not_applicable_on_real_rows_per_job"] == 1
    assert table["bar"]["fragment_row_passing_verdicts"] == [NOT_APPLICABLE]
    assert UNVERIFIABLE in table["bar"]["fragment_row_reported_not_passing_verdicts"]
    assert table["bar"]["numeric_fragment_row_passing_verdicts"] == [UNVERIFIABLE]
    assert table["bar"]["p33_count_is_a_gate"] is False


@pytest.mark.parametrize("job", ["a5", "c1", "c3"])
def test_the_registered_fragment_rows_are_the_replayed_ledger_rows(job: str) -> None:
    registered = load_expectations()["jobs"][f"req-edit-{job}"]
    replay = _replay(job)
    assert registered["prompt"] == replay["prompt"]
    assert registered["fragment_rows"] == [
        {"index": index, "excerpt": replay["requirements"][index]["excerpt"]}
        for index in replay["fragment_rows"]
    ]


def test_c1_registers_two_word_fragments_and_two_numeric_fragments() -> None:
    job = load_expectations()["jobs"]["req-edit-c1"]
    assert [item["excerpt"] for item in job["fragment_rows"]] == ["Hình ảnh", "và"]
    numeric = [(item["index"], item["excerpt"]) for item in job["numeric_fragment_rows"]]
    assert numeric == [(1, "bề 3"), (4, "một")]
    replay = _replay("c1")["requirements"]
    assert all(replay[index]["excerpt"] == excerpt for index, excerpt in numeric)
    assert load_expectations()["bar"]["numeric_fragment_row_passing_verdicts"] == [UNVERIFIABLE]


def test_numeric_fragments_pass_as_unverifiable_and_never_count_toward_the_real_row_bar() -> None:
    words = {"r0": NOT_APPLICABLE, "r3": NOT_APPLICABLE}
    expected = _rows("c1", **words, r1=UNVERIFIABLE, r4=UNVERIFIABLE)
    judged = judge_job("req-edit-c1", expected, recommendation="review", edit_count=0)
    assert judged.numeric_fragments_passed and judged.numeric_sentence_violations == ()
    assert judged.not_applicable_on_real_rows == () and judged.passed


def test_not_applicable_on_a_numeric_fragment_is_a_reported_violation_not_a_gate_failure() -> None:
    words = {"r0": NOT_APPLICABLE, "r3": NOT_APPLICABLE}
    both = _rows("c1", **words, r1=NOT_APPLICABLE, r4=NOT_APPLICABLE)
    judged = judge_job("req-edit-c1", both, recommendation="review", edit_count=0)
    assert judged.numeric_sentence_violations == (1, 4) and not judged.numeric_fragments_passed
    assert judged.not_applicable_on_real_rows == () and judged.real_rows_within_bar
    assert judged.passed  # report only
    # Two numeric N/A answers do not use up the real-row allowance of one.
    plus_one = _rows("c1", **words, r1=NOT_APPLICABLE, r4=NOT_APPLICABLE, r2=NOT_APPLICABLE)
    assert judge_job("req-edit-c1", plus_one, recommendation="review", edit_count=0).passed
    plus_two = _rows(
        "c1", **words, r1=NOT_APPLICABLE, r4=NOT_APPLICABLE, r2=NOT_APPLICABLE, r5=NOT_APPLICABLE
    )
    over = judge_job("req-edit-c1", plus_two, recommendation="review", edit_count=0)
    assert over.not_applicable_on_real_rows == (2, 5) and not over.passed


def test_other_verdicts_on_a_numeric_fragment_are_reported_and_do_not_fail_the_gate() -> None:
    words = {"r0": NOT_APPLICABLE, "r3": NOT_APPLICABLE}
    rows = _rows("c1", **words, r1=SATISFIED, r4=VIOLATED)
    judged = judge_job("req-edit-c1", rows, recommendation="review", edit_count=0)
    assert judged.numeric_other_verdicts == (1, 4) and not judged.numeric_fragments_passed
    assert judged.passed


def test_c1_passes_only_when_both_fragment_rows_answer_not_applicable() -> None:
    stored = judge_job("req-edit-c1", _rows("c1"), recommendation="review", edit_count=0)
    assert stored.fragment_under_use == (0, 3) and not stored.passed
    one = _rows("c1", r0=NOT_APPLICABLE)
    half = judge_job("req-edit-c1", one, recommendation="review", edit_count=0)
    assert half.fragment_under_use == (3,) and not half.passed
    both = _rows("c1", r0=NOT_APPLICABLE, r3=NOT_APPLICABLE)
    done = judge_job("req-edit-c1", both, recommendation="review", edit_count=0)
    assert done.fragment_passed and done.not_applicable_on_real_rows == () and done.passed


def test_an_unverifiable_fragment_row_is_reported_as_under_use_not_as_a_pass() -> None:
    rows = _rows("c3", r0=UNVERIFIABLE)
    judged = judge_job("req-edit-c3", rows, recommendation="review", edit_count=0)
    assert judged.fragment_under_use == (0,)
    assert not judged.fragment_passed and not judged.passed


def test_c3_fragment_row_not_applicable_is_the_expected_lone_row_not_the_p33_case() -> None:
    rows = _rows("c3", r0=NOT_APPLICABLE)
    judged = judge_job("req-edit-c3", rows, recommendation="review", edit_count=0)
    assert judged.passed
    assert judged.review_only_by_one_fragment_row_not_applicable
    assert not judged.review_only_by_one_real_row_not_applicable
    wrong = judge_job("req-edit-c3", rows, recommendation="edit", edit_count=4)
    assert not wrong.outcome_as_registered and not wrong.passed


def test_the_p33_case_is_one_real_row_not_applicable_next_to_a_real_violation() -> None:
    rows = _rows("a5", r0=NOT_APPLICABLE)  # "A woman" judged not-applicable; "indoors" violated
    judged = judge_job("req-edit-a5", rows, recommendation="review", edit_count=0)
    assert judged.review_only_by_one_real_row_not_applicable
    assert judged.real_rows_within_bar  # inside the bar, but a5 then misses its registered edit
    assert not judged.outcome_as_registered and not judged.passed
    clean = judge_job("req-edit-a5", _rows("a5"), recommendation="edit", edit_count=1)
    assert clean.passed and not clean.review_only_by_one_real_row_not_applicable


def test_a_ledger_that_differs_from_the_registration_is_unregistered_not_reclassified() -> None:
    rows = _rows("c1", r0=NOT_APPLICABLE, r3=NOT_APPLICABLE)
    shifted = [("Hình ảnh", rows[0][1])] + [("khác", status) for _, status in rows[1:]]
    judged = judge_job("req-edit-c1", shifted, recommendation="review", edit_count=0)
    assert not judged.registered and not judged.passed
    assert not judge_job("req-edit-c1", rows[:2], recommendation="review", edit_count=0).registered


def test_the_gate_needs_every_registered_job_judged() -> None:
    table = load_expectations()
    judged = [
        judge_job(case_id, [("row", "satisfied")], recommendation="unchanged", edit_count=0)
        for case_id in table["jobs"]
        if table["jobs"][case_id].get("expected_recommendation") is None
        and not table["jobs"][case_id]["fragment_rows"]
    ]
    assert len(judged) < len(table["jobs"]) and not g4_passes(judged)


_ANY = [SATISFIED, VIOLATED, UNVERIFIABLE, NOT_APPLICABLE]


@given(
    fragment=st.lists(
        st.sampled_from([NOT_APPLICABLE, UNVERIFIABLE, VIOLATED]), min_size=2, max_size=2
    ),
    numeric=st.lists(st.sampled_from(_ANY), min_size=2, max_size=2),
    real=st.lists(st.sampled_from(_ANY), min_size=3, max_size=3),
)
def test_c1_verdict_is_exactly_the_registered_bar(
    fragment: list[str], numeric: list[str], real: list[str]
) -> None:
    rows = _rows("c1")
    statuses = [fragment[0], numeric[0], real[0], fragment[1], numeric[1], *real[1:]]
    rows = [(excerpt, status) for (excerpt, _), status in zip(rows, statuses, strict=True)]
    judged: JobJudgement = judge_job("req-edit-c1", rows, recommendation="review", edit_count=0)
    expected = fragment == [NOT_APPLICABLE, NOT_APPLICABLE] and real.count(NOT_APPLICABLE) <= 1
    assert judged.passed is expected
