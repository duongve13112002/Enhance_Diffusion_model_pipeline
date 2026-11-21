"""A model's bound concept is authoritative; spelling never vetoes a SAM count."""

from pathlib import Path

import pytest
from count_qualification_doubles import label

from image_correction.audit_plan import RequirementStatus
from image_correction.count_qualification import concept_guard, route_identity, sam_count_identity
from image_correction.sam_count_route import concept_phrase
from tests.unit.test_sam_count_route import (
    ScriptedConcepts,
    ScriptedSam,
    concept,
    registered,
    run_sam,
    runtime,
    sam_document,
    words_case,
)


@pytest.mark.parametrize(
    "entity,language", [("taco", "es"), ("tasses", "fr"), ("F-16", "vi"), ("東京2", "ja")]
)
def test_equal_spelling_model_conversion_is_not_a_veto(entity: str, language: str) -> None:
    result = concept(ScriptedConcepts({entity: entity}), entity, frozenset({language}))
    assert result.phrase == entity and result.refusal is None
    assert result.response_sha256 is not None and result.entity_text == entity


@pytest.mark.parametrize(
    "phrase", ["F-16 aircraft", "iPhone 15", "東京タワー tower", "one two three four five six"]
)
def test_wire_validation_does_not_read_letters_digits_or_words(phrase: str) -> None:
    assert concept_phrase(phrase) == phrase


@pytest.mark.parametrize("phrase", [None, "", "  ", "a\x00b", "a\u200bb", "x" * 513])
def test_structural_phrase_failures_are_refused(phrase: object) -> None:
    assert concept_phrase(phrase) is None


def test_zero_count_is_not_erased_by_model_translation_spelling(project_tmp: Path) -> None:
    case = words_case(1)
    case.update(
        language="es",
        entity="taco",
        source_count=1,
        candidate_count=0,
        claims=[label("un taco", "total", 1, "taco"), label("dos taco", "total", 2, "taco")],
    )
    count_set = registered(project_tmp, [case])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    truth = {
        count_set.cases[0].candidate_sha256: {"taco": 0},
        count_set.cases[0].source_sha256: {"taco": 1},
    }
    report = run_sam(
        project_tmp, count_set, ScriptedSam(identity, truth), ScriptedConcepts({"taco": "taco"})
    )
    assert report.rows[0].status is RequirementStatus.VIOLATED
    observed = report.rows[0].sam
    assert observed is not None and observed.candidate is not None
    assert observed.candidate.count == 0


def test_legacy_copy_guard_evidence_requires_requalification() -> None:
    sam = route_identity(runtime(sam_document()))["sam"]
    assert "copy_guard" not in sam["concept"]
    sam["concept"]["copy_guard"] = {"rule": "entity_copy_v3", "max_distance": 0}
    with pytest.raises(ValueError, match=r"retired.*requalification"):
        concept_guard(sam)
