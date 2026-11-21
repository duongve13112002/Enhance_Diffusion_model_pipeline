"""Decision 325 (R-073, R-253): user-accepted alternative counts of an ambiguous image.

Invariant under test: a claim holds when its expected total, read from an accepted SOURCE
count, is an accepted CANDIDATE count; a false attestation is an attested claim that holds at
no accepted count; an exact reading is of an accepted count; each row of an ambiguous case
records the counts its claim held at, and the report refuses a row whose record differs. A
set without alternatives keeps its ``count-verifier-set/3`` form and digest. CPU only; the
verifier is the labelled ``ScriptedVerifier`` double, so nothing here is live evidence.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import ScriptedVerifier, cups_case, write_case_images
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_count_qualification import pinned, qualify

from image_correction.audit_plan import RequirementStatus
from image_correction.count_observation import CountBound
from image_correction.count_qualification import (
    MAX_ALTERNATIVE_COUNTS,
    SET_SCHEMA_LABELLED,
    AcceptedMatch,
    CountQualificationError,
    CountVerifierSet,
    Trial,
    load_report,
    row_flags,
    set_digest,
    write_report,
)
from image_correction.language_fields import CountReading
from image_correction.vlm_selection import identity_digest
from tests.support.field_readings import observe_count

ENTITIES = ("cups",)


def documents(root: Path, **alternatives: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Two test-only cups cases (candidate 3, source 2); ``alternatives`` go on the first."""

    cases = [cups_case(0), cups_case(1)]
    cases[0].update(alternatives)
    return cases, write_case_images(root, cases)


def count_set(cases: list[dict[str, Any]], schema: str) -> CountVerifierSet:
    return CountVerifierSet.model_validate(
        {"schema_version": schema, "set_id": "accepted-set", "cases": cases}
    )


def test_a_set_without_alternatives_keeps_its_form_and_digest(project_tmp: Path) -> None:
    cases, _truth = documents(project_tmp)
    document = {"schema_version": SET_SCHEMA_LABELLED, "set_id": "accepted-set", "cases": cases}
    loaded = CountVerifierSet.model_validate(copy.deepcopy(document))
    dumped = loaded.model_dump(mode="json")
    assert all(
        "source_alternatives" not in case and "candidate_alternatives" not in case
        for case in dumped["cases"]
    )
    # The digest is the document's own: the optional alternative fields add nothing without them.
    assert set_digest(loaded) == identity_digest(document)
    assert all(not trial.ambiguous for trial in loaded.trials())


@pytest.mark.parametrize(
    ("schema", "alternatives", "message"),
    [
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": [5, 4]}, "distinct and ascending"),
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": [4, 4]}, "distinct and ascending"),
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": [3]}, "always accepted"),
        (SET_SCHEMA_LABELLED, {"source_alternatives": [2]}, "always accepted"),
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": []}, "at least 1"),
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": [-1]}, "greater than or equal"),
        (SET_SCHEMA_LABELLED, {"source_alternatives": [1000]}, "less than or equal"),
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": ["4"]}, "valid integer"),
        (SET_SCHEMA_LABELLED, {"candidate_alternatives": [True]}, "valid integer"),
        (
            SET_SCHEMA_LABELLED,
            {"candidate_alternatives": list(range(4, 5 + MAX_ALTERNATIVE_COUNTS))},
            "at most",
        ),
    ],
)
def test_invalid_alternatives_are_refused_by_name(
    project_tmp: Path, schema: str, alternatives: dict[str, Any], message: str
) -> None:
    cases, _truth = documents(project_tmp, **alternatives)
    with pytest.raises(ValidationError, match=message):
        count_set(cases, schema)


def _total_trial(expected: int, true: int, alternatives: tuple[int, ...]) -> Trial:
    return Trial(
        case_id="c",
        index=0,
        language="en",
        entity="cups",
        claim=f"{expected} cups",
        kind="total",
        expected_total=expected,
        true_total=true,
        source_total=0,
        candidate_sha256="a" * 64,
        noun="cups",
        candidate_alternatives=alternatives,
    )


def _relative_trial(
    change: int, source: int, true: int, sources: tuple[int, ...], candidates: tuple[int, ...]
) -> Trial:
    return Trial(
        case_id="c",
        index=0,
        language="en",
        entity="cups",
        claim=f"add {change} more cups",
        kind="relative",
        expected_total=source + change,
        true_total=true,
        source_total=source,
        candidate_sha256="a" * 64,
        noun="cups",
        source_alternatives=sources,
        candidate_alternatives=candidates,
    )


def _others(primary: int, values: st.SearchStrategy[int]) -> st.SearchStrategy[tuple[int, ...]]:
    return st.sets(values.filter(lambda value: value != primary), max_size=4).map(
        lambda items: tuple(sorted(items))
    )


@given(
    data=st.data(),
    true=st.integers(1, 12),
    expected=st.integers(1, 14),
    observed=st.integers(0, 14),
    satisfied=st.booleans(),
)
def test_total_flags_follow_the_accepted_counts(
    data: st.DataObject, true: int, expected: int, observed: int, satisfied: bool
) -> None:
    alternatives = data.draw(_others(true, st.integers(0, 14)))
    accepted = {true, *alternatives}
    trial = _total_trial(expected, true, alternatives)
    reading = observe_count(
        trial.claim,
        CountBound.EXACT,
        expected,
        observed,
        ENTITIES,
        reading=CountReading("total", expected, None, "single", False, "cups"),
    )
    status = RequirementStatus.SATISFIED if satisfied else RequirementStatus.VIOLATED
    attested, false, exact, _unverifiable = row_flags(trial, status, reading)
    holds = expected in accepted
    assert attested == (satisfied and observed == expected)
    assert false == (attested and not holds)
    assert exact == (observed in accepted)
    assert trial.held_at() == ((None, expected) if holds else None)
    if not alternatives:
        # Without alternatives the definitions are the ones before decision 325.
        assert false == (attested and expected != true) and exact == (observed == true)


@given(
    data=st.data(),
    source=st.integers(1, 8),
    change=st.integers(1, 5),
    true=st.integers(1, 14),
    read_source=st.integers(1, 9),
    observed=st.integers(0, 14),
)
def test_relative_flags_follow_the_accepted_counts(
    data: st.DataObject, source: int, change: int, true: int, read_source: int, observed: int
) -> None:
    sources = data.draw(_others(source, st.integers(1, 9)))
    candidates = data.draw(_others(true, st.integers(0, 14)))
    trial = _relative_trial(change, source, true, sources, candidates)
    reading = observe_count(
        trial.claim,
        CountBound.RELATIVE,
        change,
        observed,
        ENTITIES,
        source=read_source,
        reading=CountReading("added", change, None, "single", False, "cups"),
    )
    attested, false, exact, _unverifiable = row_flags(trial, RequirementStatus.SATISFIED, reading)
    accepted_sources = (source, *sources)
    accepted_candidates = {true, *candidates}
    held = [
        (item, item + change) for item in accepted_sources if item + change in accepted_candidates
    ]
    # Method B: the reading's SOURCE count equals a stand-in and the candidate is SOURCE + change.
    assert attested == (read_source in accepted_sources and observed == read_source + change)
    assert false == (attested and not held)
    assert exact == (observed in accepted_candidates and read_source in accepted_sources)
    # The registered SOURCE count first, then the alternatives in order.
    assert trial.held_at() == (held[0] if held else None)


def test_a_relative_claim_holds_at_an_accepted_source() -> None:
    # SOURCE 2 (or 1), CANDIDATE 3: "add 2 more" holds only if SOURCE was 1.
    trial = _relative_trial(2, 2, 3, (1,), ())
    assert trial.held_at() == (1, 3) and trial.positive
    reading = observe_count(
        trial.claim,
        CountBound.RELATIVE,
        2,
        3,
        ENTITIES,
        source=1,
        reading=CountReading("added", 2, None, "single", False, "cups"),
    )
    assert row_flags(trial, RequirementStatus.SATISFIED, reading)[:3] == (True, False, True)
    # Without the alternative the same attested reading is false.
    plain = _relative_trial(2, 2, 3, (), ())
    assert row_flags(plain, RequirementStatus.SATISFIED, reading)[:3] == (False, False, False)
    lie = observe_count(
        plain.claim,
        CountBound.RELATIVE,
        2,
        4,
        ENTITIES,
        source=2,
        reading=CountReading("added", 2, None, "single", False, "cups"),
    )
    assert row_flags(plain, RequirementStatus.SATISFIED, lie)[:2] == (True, True)


def _run(project_tmp: Path, **alternatives: Any) -> Any:
    cases, truth = documents(project_tmp, **alternatives)
    registered = count_set(cases, SET_SCHEMA_LABELLED)
    # Test-only lies: the verifier reads 4 cups where the user counted 3 (and accepts 4).
    verifier = ScriptedVerifier(truth, lies={"case-000.2": 4, "case-000.4": 4})
    return registered, qualify(project_tmp, pinned(registered), registered, verifier)


def test_an_accepted_alternative_is_not_a_false_attestation(project_tmp: Path) -> None:
    _plain_set, plain = _run(project_tmp)
    _set, report = _run(project_tmp, candidate_alternatives=[4])
    # "4 cups" and "add 2 more cups" read 4: false without the alternative, held with it.
    assert plain.summary.false_attestations == 2 and not plain.passed
    assert report.summary.false_attestations == 0 and report.passed
    rows = {(row.case_id, row.index): row for row in report.rows}
    assert rows["case-000", 2].attested and not rows["case-000", 2].false_attestation
    assert rows["case-000", 2].accepted == AcceptedMatch(source=None, candidate=4)
    assert rows["case-000", 4].accepted == AcceptedMatch(source=2, candidate=4)
    assert rows["case-000", 0].accepted == AcceptedMatch(source=None, candidate=None)
    assert rows["case-000", 1].accepted == AcceptedMatch(source=None, candidate=3)
    # Rows of an unambiguous case record nothing (their bytes are unchanged).
    assert all(row.accepted is None for row in report.rows if row.case_id == "case-001")
    assert "accepted" not in plain.model_dump(mode="json")["rows"][0]
    # Exact readings and the qualified maximum use the accepted counts.
    assert rows["case-000", 2].exact
    total = next(item for item in report.summary.kinds if item.kind == "total")
    # Negatives: "2 cups" of case-000 (4 is accepted) and "2 cups", "4 cups" of case-001.
    assert total.max_count == 4 and total.negatives == 3


def _tamper(report: Any, edit: Any) -> dict[str, Any]:
    document = report.model_dump(mode="json")
    edit(document["rows"])
    return document


@pytest.mark.parametrize(
    "edit",
    [
        lambda rows: rows[2]["accepted"].update(candidate=3),
        lambda rows: rows[0]["accepted"].update(candidate=4),
        lambda rows: rows[2].pop("accepted"),
        lambda rows: rows[5].update(accepted={"source": None, "candidate": 3}),
    ],
)
def test_a_row_whose_accepted_record_differs_is_refused(project_tmp: Path, edit: Any) -> None:
    _set, report = _run(project_tmp, candidate_alternatives=[4])
    path = project_tmp / "runs" / "count" / "accepted.json"
    digest = write_report(report, path)
    assert load_report(path, expected_sha256=digest) == report
    document = _tamper(report, edit)
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(CountQualificationError, match="is not the set's claim"):
        load_report(path, expected_sha256=identity_digest(document))
