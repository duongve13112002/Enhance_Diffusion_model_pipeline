"""Decisions 637 and 638, X01: a ``/3`` claim carries the plan-authored noun the strict count path
quotes, so a registered trial reading is bound to its noun and can attest.

Bug classes (pre-mortem fold): missing field, Unicode spelling (NFC, NFD, NFKC, controls,
combining boundaries), ambiguity (overlapping occurrences), per-claim binding, evidence binding
(set digest, report rows) and platform (LF, BOM, path separators). Test data only.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import bound_settings, cups_case, label
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_automatic_config import ROOT

from image_correction.config import load_runtime_settings
from image_correction.count_qualification import (
    SET_SCHEMA_LABELLED,
    ClaimLabel,
    CountQualificationReport,
    CountVerifierSet,
    Trial,
    _payload,
    _probe_png,
    _row,
    case_trials,
    noun_binding_problem,
    noun_occurrences,
    noun_quote_problem,
    set_digest,
    trial_request,
)
from image_correction.editor_contracts import ImageMediaType, ImageRole
from tests.support.tracked_configs import tracked_configs

DIGEST = "1" * 64  # test-only registered (non-zero) image digest
EXAMPLE = ROOT / "configs" / "evaluation" / "count-verifier-set.example.json"


def _case(claims: list[dict[str, Any]], *, entity: str = "cups", source: int = 2) -> dict[str, Any]:
    document = cups_case(0, source=source)
    document.update(entity=entity, claims=claims, source_sha256=DIGEST, candidate_sha256="2" * 64)
    return document


def _set(*cases: dict[str, Any]) -> CountVerifierSet:
    return CountVerifierSet.model_validate(
        {"schema_version": SET_SCHEMA_LABELLED, "set_id": "noun-set", "cases": list(cases)}
    )


def _totals(noun: str, template: str = "{n} cups") -> list[dict[str, Any]]:
    return [label(template.format(n=total), "total", total, noun) for total in (2, 3, 4)]


def test_a_labelled_claim_without_noun_quote_is_refused_naming_the_field() -> None:
    with pytest.raises(ValidationError, match="noun_quote"):
        ClaimLabel.model_validate({"text": "3 cups", "kind": "total", "expected_total": 3})


@pytest.mark.parametrize(
    ("noun", "problem"),
    [
        ("", "non-blank"),
        (" cups", "surrounding whitespace"),
        ("cups ", "surrounding whitespace"),
        ("café", "NFC"),
        ("cu​ps", "control, format"),
        ("cu\ud800ps", "control, format"),
        ("́cups", "combining mark"),
    ],
)
def test_a_noun_quote_of_a_refused_shape_is_refused(noun: str, problem: str) -> None:
    assert problem in (noun_quote_problem(noun) or "")
    with pytest.raises(ValidationError, match="noun_quote"):
        ClaimLabel.model_validate(
            {"text": f"3 {noun}", "kind": "total", "expected_total": 3, "noun_quote": noun}
        )


@pytest.mark.parametrize(
    ("claim", "noun"),
    [
        ("3 cups", "ｃｕｐｓ"),  # noqa: RUF001 (fullwidth on purpose: equal only under NFKC)
        ("3 ﬁsh", "fish"),  # ligature in the claim: equal only under NFKC
        ("3 cups", "Cups"),  # case differs
        ("3 cups", "mugs"),  # absent
    ],
)
def test_a_noun_not_in_the_claim_under_exact_nfc_is_refused(claim: str, noun: str) -> None:
    assert noun_binding_problem(claim, noun) == "does not occur in the claim (exact NFC)"


def test_an_nfd_claim_matches_its_nfc_noun_by_canonical_equivalence() -> None:
    assert noun_binding_problem("3 cafés", "cafés") is None


def test_a_match_ending_inside_a_combining_sequence_is_refused() -> None:
    assert "combining sequence" in (noun_binding_problem("3 q́s", "q") or "")


@pytest.mark.parametrize(
    ("claim", "noun", "count"),
    [("cups and cups", "cups", 2), ("aaa", "aa", 2), ("bananana", "anana", 2)],
)
def test_overlapping_and_repeated_occurrences_are_ambiguous(
    claim: str, noun: str, count: int
) -> None:
    assert len(noun_occurrences(claim, noun)) == count
    assert (
        noun_binding_problem(claim, noun) == f"is ambiguous: it occurs {count} times in the claim"
    )


@given(st.text(alphabet="ab", max_size=12), st.text(alphabet="ab", min_size=1, max_size=4))
def test_occurrences_equal_a_brute_force_overlapping_count(text: str, noun: str) -> None:
    expected = tuple(i for i in range(len(text)) if text.startswith(noun, i))
    assert noun_occurrences(text, noun) == expected


def test_the_noun_may_differ_from_the_entity_and_reaches_the_reading() -> None:
    count_set = _set(_case(_totals("red cups", "{n} red cups"), entity="cups"))
    trials = case_trials(count_set.cases[0])
    assert {trial.noun for trial in trials} == {"red cups"}
    assert {trial.reading.noun for trial in trials} == {"red cups"}


def test_a_noun_unlike_the_entity_survives_the_request_and_row_hops() -> None:
    # Class sweep (review P2-1): every hop after ``Trial.reading`` keeps the declared noun, so a
    # refill from the entity at the request builder or the row builder is caught.
    count_set = _set(_case(_totals("red cups", "{n} red cups"), entity="cups"))
    trial = next(t for t in case_trials(count_set.cases[0]) if t.expected_total == 3)
    assert (trial.entity, trial.claim, trial.noun) == ("cups", "3 red cups", "red cups")
    request = trial_request(
        request_id="noun.hop",
        trial_kind=trial.kind,
        claim=trial.claim,
        entity=trial.entity,
        source_total=trial.source_total,
        source=_payload(_probe_png(0), ImageRole.SOURCE, ImageMediaType.PNG, 1, 1),
        candidate=_payload(_probe_png(255), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1),
        provider_id="local",
        model_id="noun-test",
        reading=trial.reading,
    )
    requirement = request.requirements[0]
    assert requirement.count_entities == ("cups",)
    assert requirement.count_reading is not None
    assert requirement.count_reading.noun_quote == "red cups"
    row = _row(trial, "call_failed", "noun_hop_probe", None, None, None, 0.0)
    assert row.noun_quote == "red cups"


@pytest.mark.parametrize(("expected", "basis"), [(4, "added"), (1, "removed")])
def test_a_change_reading_carries_the_declared_noun_not_the_entity(
    expected: int, basis: str
) -> None:
    # Mutant M2 (finish): the change branch of ``Trial.reading`` must carry ``noun`` too.
    trial = Trial(
        "c", 0, "en", "cups", "x red cups", "relative", expected, expected, 2, "f" * 64, "red cups"
    )
    reading = trial.reading
    assert (reading.basis, reading.noun) == (basis, "red cups")


def test_a_numeral_in_the_noun_is_kept_verbatim() -> None:
    claims = _totals("iPhone 15", "{n} iPhone 15")
    trials = case_trials(_set(_case(claims, entity="iPhone 15")).cases[0])
    assert {trial.noun for trial in trials} == {"iPhone 15"}


def test_each_claim_binds_its_own_noun_and_swapped_nouns_are_refused() -> None:
    claims = _totals("red cups", "{n} red cups")
    claims[0] = label("2 blue cups", "total", 2, "red cups")
    with pytest.raises(ValidationError, match="noun_quote 'red cups' does not occur"):
        _set(_case(claims))


def test_a_changed_noun_changes_the_set_digest() -> None:
    first = _set(_case(_totals("cups", "{n} red cups")))
    second = _set(_case(_totals("red cups", "{n} red cups")))
    assert set_digest(first) != set_digest(second)


def test_a_report_row_with_a_tampered_noun_quote_is_refused(project_tmp: Path) -> None:
    bound_settings(load_runtime_settings("configs/dev.yaml", ROOT).settings, project_tmp)
    document = json.loads((project_tmp / "runs" / "count" / "q.json").read_text("utf-8"))
    CountQualificationReport.model_validate(document)
    tampered = copy.deepcopy(document)
    assert tampered["rows"][0]["noun_quote"] == "cups"
    tampered["rows"][0]["noun_quote"] = "cup"
    with pytest.raises(ValidationError, match="is not the set's claim"):
        CountQualificationReport.model_validate(tampered)


def _repository_json_files(directory: str) -> list[Path]:
    """Tracked ``configs/`` files (never an untracked local copy); the other trees as on disk."""

    if directory == "configs":
        return tracked_configs(ROOT, "*.json")
    base = ROOT / directory
    return sorted(base.rglob("*.json")) if base.is_dir() else []


def _check_labelled_sets(path: Path) -> bool:
    document = json.loads(path.read_bytes())
    if not isinstance(document, dict):
        return False
    sets = [
        value
        for value in (document, *document.values())
        if isinstance(value, dict) and value.get("schema_version") == SET_SCHEMA_LABELLED
    ]
    for count_set in sets:
        for case in count_set["cases"]:
            for claim in case["claims"]:
                assert isinstance(claim, dict) and claim.get("noun_quote"), (path, claim)
    return bool(sets)


def test_large_wrapped_set_with_an_escaped_schema_and_missing_quote_is_checked(
    tmp_path: Path,
) -> None:
    path = tmp_path / "large.json"
    claim: dict[str, str] = {}
    document = {
        "padding": " " * 4_000_001,
        "set": {"schema_version": SET_SCHEMA_LABELLED, "cases": [{"claims": [claim]}]},
    }
    escaped_label = f"\\u{ord(SET_SCHEMA_LABELLED[0]):04x}{SET_SCHEMA_LABELLED[1:]}"
    path.write_text(json.dumps(document).replace(SET_SCHEMA_LABELLED, escaped_label), "utf-8")
    with pytest.raises(AssertionError, match=r"large\.json"):
        _check_labelled_sets(path)
    claim["noun_quote"] = "cups"
    path.write_text(json.dumps(document), "utf-8")
    assert _check_labelled_sets(path)


def test_every_repository_set_declaring_schema_3_gives_each_claim_a_noun_quote() -> None:
    declared = [
        path
        for directory in ("configs", "data", "runs", "tests")
        for path in _repository_json_files(directory)
        if _check_labelled_sets(path)
    ]
    assert EXAMPLE in declared


def test_the_example_set_is_lf_without_bom_and_loads() -> None:
    raw = EXAMPLE.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in raw
    # The example carries zero digests, so it is not a registered set; each claim must still be a
    # valid /3 label with its noun bound.
    for case in json.loads(raw)["cases"]:
        for claim in case["claims"]:
            item = ClaimLabel.model_validate(claim)
            assert noun_binding_problem(item.text, item.noun_quote) is None


def test_a_windows_separator_image_path_is_refused() -> None:
    document = _case(_totals("cups"))
    document["source_image"] = "data\\count-set\\000\\source.png"
    with pytest.raises(ValidationError, match="source_image"):
        _set(document)
