"""The pre-registered pass/fail bar of GPU check G4, as a pure function of a run's output.

``tests/fixtures/g4_expectations.json`` holds the registration (fragment rows per job and the
bar); ``judge_job`` applies it to one job's row verdicts and plan outcome, so a reader can decide
pass or fail from the run output alone. No model, no I/O beyond reading the registration.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EXPECTATIONS = Path(__file__).resolve().parents[1] / "fixtures" / "g4_expectations.json"
NOT_APPLICABLE = "not_applicable"
UNVERIFIABLE = "unverifiable"
VIOLATED = "violated"


def load_expectations() -> dict[str, Any]:
    return json.loads(EXPECTATIONS.read_text("utf-8"))  # type: ignore[no-any-return]


def _same(left: str, right: str) -> bool:
    def fold(text: str) -> str:
        return " ".join(unicodedata.normalize("NFC", text).casefold().split())

    return fold(left) == fold(right)


@dataclass(frozen=True)
class JobJudgement:
    case_id: str
    registered: bool  # the run's ledger matches the registered fragment rows (index and text)
    fragment_passed: bool  # every word-fragment row answered not-applicable
    fragment_under_use: tuple[int, ...]  # word-fragment rows with another verdict (reported)
    numeric_fragments_passed: bool  # every numeric-fragment row unverifiable (report only)
    numeric_sentence_violations: tuple[int, ...]  # numeric-fragment rows answered N/A
    numeric_other_verdicts: tuple[int, ...]  # numeric-fragment rows neither (reported)
    not_applicable_on_real_rows: tuple[int, ...]
    real_rows_within_bar: bool
    outcome_as_registered: bool  # recommendation and edit count, where the job registers them
    review_only_by_one_real_row_not_applicable: bool  # the P3-3 case; report only
    review_only_by_one_fragment_row_not_applicable: bool  # expected by design; report only

    # The gate ignores numeric-fragment rows: they never count toward the real-row bar and an
    # N/A on one is a reported sentence violation, not a failure.
    @property
    def passed(self) -> bool:
        return (
            self.registered
            and self.fragment_passed
            and self.real_rows_within_bar
            and self.outcome_as_registered
        )


def judge_job(
    case_id: str,
    rows: Sequence[tuple[str, str]],
    *,
    recommendation: str,
    edit_count: int,
    expectations: dict[str, Any] | None = None,
) -> JobJudgement:
    """Judge one job: ``rows`` are ``(excerpt, status)`` in ledger order."""

    table = expectations if expectations is not None else load_expectations()
    bar = table["bar"]
    job = table["jobs"][case_id]
    fragments = {int(item["index"]): str(item["excerpt"]) for item in job["fragment_rows"]}
    numeric = {
        int(item["index"]): str(item["excerpt"]) for item in job.get("numeric_fragment_rows", [])
    }
    registered = all(
        index < len(rows) and _same(rows[index][0], text)
        for index, text in (fragments | numeric).items()
    )
    passing = set(bar["fragment_row_passing_verdicts"])
    under_use = tuple(
        index for index in sorted(fragments) if index >= len(rows) or rows[index][1] not in passing
    )
    numeric_passing = set(bar["numeric_fragment_row_passing_verdicts"])
    numeric_rows = [(index, rows[index][1]) for index in sorted(numeric) if index < len(rows)]
    numeric_na = tuple(index for index, status in numeric_rows if status == NOT_APPLICABLE)
    numeric_other = tuple(
        index
        for index, status in numeric_rows
        if status not in numeric_passing and status != NOT_APPLICABLE
    )
    real_na = tuple(
        index
        for index, (_, status) in enumerate(rows)
        if index not in fragments and index not in numeric and status == NOT_APPLICABLE
    )
    expected = job.get("expected_recommendation")
    outcome_ok = expected is None or (
        recommendation == expected and edit_count == job["expected_edit_count"]
    )
    statuses = [status for _, status in rows]
    unresolved = [
        index for index, status in enumerate(statuses) if status in (NOT_APPLICABLE, UNVERIFIABLE)
    ]
    lone_na = (
        recommendation == "review"
        and len(unresolved) == 1
        and statuses[unresolved[0]] == NOT_APPLICABLE
        and VIOLATED in statuses
    )
    return JobJudgement(
        case_id=case_id,
        registered=registered,
        fragment_passed=registered and not under_use,
        fragment_under_use=under_use,
        numeric_fragments_passed=registered
        and len(numeric_rows) == len(numeric)
        and all(status in numeric_passing for _, status in numeric_rows),
        numeric_sentence_violations=numeric_na,
        numeric_other_verdicts=numeric_other,
        not_applicable_on_real_rows=real_na,
        real_rows_within_bar=len(real_na) <= int(bar["max_not_applicable_on_real_rows_per_job"]),
        outcome_as_registered=outcome_ok,
        review_only_by_one_real_row_not_applicable=lone_na
        and unresolved[0] not in fragments
        and unresolved[0] not in numeric,
        review_only_by_one_fragment_row_not_applicable=lone_na and unresolved[0] in fragments,
    )


def g4_passes(
    judgements: Sequence[JobJudgement], expectations: dict[str, Any] | None = None
) -> bool:
    """G4 passes when all registered jobs are judged and every one passes."""

    table = expectations if expectations is not None else load_expectations()
    return {item.case_id for item in judgements} == set(table["jobs"]) and all(
        item.passed for item in judgements
    )
