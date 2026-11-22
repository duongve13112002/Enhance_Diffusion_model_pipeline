"""The /3 count set registers each claim's label as data (T-LANG-MODEL-FIRST G2).

Qualification truth (kind, expected total, entity quote) is user-registered and digest-bound; no
reader of any language labels a claim, and scoring never reads a claim by grammar.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import RequirementStatus
from image_correction.count_observation import CountBound, observe_count
from image_correction.count_qualification import (
    SET_SCHEMA_LABELLED,
    CountVerifierSet,
    row_flags,
    set_digest,
)
from image_correction.language_fields import CountReading

# (language tag, entity, text of "N entities", text of "add k more entities")
LANGUAGES = [
    ("en", "cups", "{n} cups", "add {k} more cups"),
    ("vi", "cốc", "{n} cốc", "thêm {k} cốc"),
    ("de", "Tassen", "{n} Tassen", "{k} Tassen hinzufügen"),
    ("zh", "杯子", "{n}个杯子", "再加{k}个杯子"),
    ("ar", "أكواب", "{n} أكواب", "أضف {k} أكواب"),
]


def label(text: str, kind: str, expected: int, noun: str) -> dict[str, Any]:
    # Test-only labelled example data: the declared noun quote is stated, never derived.
    return {"text": text, "kind": kind, "expected_total": expected, "noun_quote": noun}


def case_of(index: int, tag: str, entity: str, total: str, add: str) -> dict[str, Any]:
    """Source 2, candidate 3: totals 2, 3, 4 and the changes +1, +2 (N-1, N, N+1 probes)."""

    claims = [label(total.format(n=n), "total", n, entity) for n in (2, 3, 4)]
    claims += [label(add.format(k=k), "relative", 2 + k, entity) for k in (1, 2)]
    return {
        "case_id": f"case-{index:03d}",
        "language": tag,
        "entity": entity,
        "source_image": f"data/count-set/{index:03d}/source.png",
        "source_sha256": f"{index + 1:02x}" * 32,
        "source_count": 2,
        "candidate_image": f"data/count-set/{index:03d}/candidate.png",
        "candidate_sha256": f"{index + 101:02x}" * 32,
        "candidate_count": 3,
        "claims": claims,
    }


def document() -> dict[str, Any]:
    return {
        "schema_version": SET_SCHEMA_LABELLED,
        "set_id": "labelled-example",
        "cases": [case_of(i, *row) for i, row in enumerate(LANGUAGES)],
    }


def test_a_labelled_set_loads_every_language_with_its_registered_labels() -> None:
    loaded = CountVerifierSet.model_validate(document())
    trials = loaded.trials()
    assert len(trials) == 5 * len(LANGUAGES)
    # Decision 637: the reading carries the claim's registered noun quote (here the entity).
    for trial in trials:
        if trial.kind == "total":
            assert trial.reading == CountReading(
                "total", trial.expected_total, None, "single", False, noun=trial.entity
            )
        else:
            assert trial.reading == CountReading(
                "added", trial.expected_total - 2, None, "single", False, noun=trial.entity
            )


def test_the_registered_label_is_what_the_trial_reads_not_the_claim_text() -> None:
    # The same text with another registered total: the trial follows the data, the digest moves.
    documents = []
    for registered in (5, 6):
        changed = document()
        changed["cases"][0]["claims"].append(label("5 cups", "total", registered, "cups"))
        documents.append(CountVerifierSet.model_validate(changed))
    first, second = documents
    assert (first.trials()[5].claim, second.trials()[5].claim) == ("5 cups", "5 cups")
    assert (first.trials()[5].expected_total, second.trials()[5].expected_total) == (5, 6)
    assert set_digest(first) != set_digest(second)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda d: d["cases"][0]["claims"].__setitem__(0, "2 cups"), id="plain_claim"),
        pytest.param(
            lambda d: d["cases"][0]["claims"][0].__setitem__("text", "2 mugs"), id="no_entity_quote"
        ),
        pytest.param(
            lambda d: d["cases"][0]["claims"][3].__setitem__("expected_total", 2),
            id="change_of_zero",
        ),
        pytest.param(
            lambda d: d["cases"][0].__setitem__("source_count", 0), id="relative_no_source"
        ),
        pytest.param(
            lambda d: d["cases"][0]["claims"][0].__setitem__("kind", "word"), id="unknown_kind"
        ),
        pytest.param(
            lambda d: d["cases"][0]["claims"][0].__setitem__("expected_total", 0), id="zero_total"
        ),
        pytest.param(lambda d: d["cases"][0]["claims"][0].pop("expected_total"), id="no_total"),
        pytest.param(lambda d: d["cases"][0]["claims"][0].update(extra=1), id="extra_key"),
        pytest.param(
            lambda d: d.update(schema_version="count-verifier-set/1"), id="labels_in_a_v1_set"
        ),
    ],
)
def test_a_labelled_set_refuses_an_unregistered_or_inconsistent_claim(mutate: Any) -> None:
    broken = copy.deepcopy(document())
    mutate(broken)
    with pytest.raises(ValidationError):
        CountVerifierSet.model_validate(broken)


def test_a_labelled_case_cannot_mix_texts_and_labels() -> None:
    broken = document()
    broken["cases"][0]["claims"][1] = "3 cups"
    with pytest.raises(ValidationError):
        CountVerifierSet.model_validate(broken)


def test_a_plain_claim_set_is_refused_as_v1_and_as_v3() -> None:
    # Decisions 576, 577: the grammar that labelled plain texts is gone; a plain text set has no
    # registered label, so neither its own schema nor a promotion to /3 loads it.
    legacy = {
        "schema_version": "count-verifier-set/1",
        "set_id": "legacy",
        "cases": [
            {
                **case_of(0, "en", "cups", "{n} cups", "add {k} more cups"),
                "claims": ["2 cups", "3 cups", "4 cups", "add one more cups", "add two more cups"],
            }
        ],
    }
    with pytest.raises(ValidationError, match="plain text"):
        CountVerifierSet.model_validate(legacy)
    promoted = copy.deepcopy(legacy)
    promoted["schema_version"] = SET_SCHEMA_LABELLED
    with pytest.raises(ValidationError, match="plain text"):
        CountVerifierSet.model_validate(promoted)


@pytest.mark.parametrize(("tag", "entity", "total", "add"), LANGUAGES)
def test_scoring_reads_the_label_never_the_claim_in_any_language(
    tag: str, entity: str, total: str, add: str
) -> None:
    case = case_of(0, tag, entity, total, add)
    loaded = CountVerifierSet.model_validate(
        {"schema_version": SET_SCHEMA_LABELLED, "set_id": "one", "cases": [case]}
    )
    trial = next(t for t in loaded.trials() if t.kind == "total" and t.expected_total == 3)
    fields: dict[str, Any] = {"fields": True, "reading": trial.reading}
    exact = observe_count(trial.claim, CountBound.EXACT, 3, 3, (entity,), **fields)
    attested, false, exact_flag, _ = row_flags(trial, RequirementStatus.SATISFIED, exact)
    assert attested and not false and exact_flag
    wrong = observe_count(trial.claim, CountBound.EXACT, 3, 2, (entity,), **fields)
    assert not row_flags(trial, RequirementStatus.SATISFIED, wrong)[0]
    # A reading of another noun is never attested, whatever the verifier counted. Authority
    # comes from the reading's noun quote, never from the bound entity labels.
    other = {"fields": True, "reading": replace(trial.reading, noun="xyz")}
    foreign = observe_count(trial.claim, CountBound.EXACT, 3, 3, (entity,), **other)
    assert not foreign.typed and not row_flags(trial, RequirementStatus.SATISFIED, foreign)[0]
    nounless = {"fields": True, "reading": replace(trial.reading, noun=None)}
    assert not observe_count(trial.claim, CountBound.EXACT, 3, 3, (entity,), **nounless).typed
