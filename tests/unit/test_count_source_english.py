"""SAM takes English only: the relative COUNT source count never queries it in the claim's language.

G2i class sweep, relative COUNT route (method B, ``sam_cross_check``). A claim the planner's tags
read in exactly English asks SAM the phrase of its verbatim concept record; every other claim
(Vietnamese, Russian, Chinese, a mixed claim, no tags) is a ``concept_refused`` record that is never
sent, and no stored record lifts a row unless it holds that concept for the plan's own tags. The
languages are fixtures of the claim, not rules of the code: no word list is read here. A converted
(non-English) concept cannot be served on this path: the source counter has no configured translator
(``count_verification.sam`` carries no concept block when SAM is only the source counter), so the
refusal is the contract until a profile value exists.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_relative_count_method import (
    EN,
    SAM,
    SOURCE,
    ScriptedSam,
    count,
    real_plan,
    record,
    stored_evidence,
)

from image_correction.count_removal import CountBinding
from image_correction.count_source import (
    SAM_CROSS_CHECK,
    CountSourceRecord,
    concept_held,
    count_source_references,
    plan_relative_targets,
    reusable,
    stored_count_source,
)
from image_correction.sam_count_route import verbatim_concept

# (language tags of the claim, the entity text as the claim wrote it)
NON_ENGLISH = [
    pytest.param(frozenset({"vi"}), "con mèo", id="vi"),
    pytest.param(frozenset({"ru"}), "кошки", id="ru"),
    pytest.param(frozenset({"zh"}), "猫", id="zh"),
    pytest.param(frozenset({"de"}), "Katzen", id="de"),
    pytest.param(frozenset({"vi", "en"}), "con cat", id="mixed-vi-en"),
    pytest.param(frozenset(), "cats", id="no-tags"),
    pytest.param(frozenset({"und"}), "cats", id="und"),
]


@pytest.mark.parametrize(("languages", "entity"), NON_ENGLISH)
def test_a_claim_that_is_not_exactly_english_never_reaches_sam(
    languages: frozenset[str], entity: str
) -> None:
    sam = ScriptedSam(("detected", 3))
    (item,) = count(sam, (("q1", entity),), languages=languages)
    assert sam.requests == []
    assert item.status == "concept_refused" and item.count is None
    assert item.sam_provenance is None and item.sam_response_sha256 is None
    assert item.concept is None and item.entity_text == entity


def test_an_english_claim_asks_sam_the_phrase_of_its_concept() -> None:
    sam = ScriptedSam(("detected", 3))
    (item,) = count(sam, (("q1", "Red  Cups"),))
    (request,) = sam.requests
    (query,) = request.queries
    # The text SAM saw is the concept record's folded English phrase, not the claim's own spelling.
    assert item.concept is not None and item.concept.phrase == "red cups"
    assert query.text == item.concept.phrase != item.entity_text
    assert item.concept.concept_source == "verbatim_en" and item.concept.languages == ("en",)
    assert item.status == "counted" and item.count == 3


def test_a_claim_with_a_phrase_sam_cannot_take_is_refused_with_its_refusal_kept() -> None:
    sam = ScriptedSam(("detected", 3))
    # Accented text tagged English is not an accepted concept phrase (ASCII letters only).
    (item,) = count(sam, (("q1", "tazón"),))
    assert sam.requests == []
    assert item.status == "concept_refused" and item.concept is not None
    assert item.concept.phrase is None and item.concept.refusal == "sam_concept_phrase_refused"


def test_one_refused_target_does_not_stop_the_others() -> None:
    sam = ScriptedSam(("detected", 2))
    first, second = count(sam, (("q1", "cups"), ("q2", "tazón")))
    (request,) = sam.requests
    assert [query.text for query in request.queries] == ["cups"]
    assert (first.status, first.count) == ("counted", 2)
    assert second.status == "concept_refused" and second.requirement_id == "q2"


def test_a_stored_record_without_its_concept_never_lifts_a_row() -> None:
    plan = real_plan()
    ((requirement_id, _),) = plan_relative_targets(plan)
    # A record minted before the concept existed parses, but is not served.
    legacy = record(requirement_id=requirement_id, concept=None)
    assert concept_held(legacy, EN) is False
    kwargs: dict[str, Any] = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "plan": plan,
        "languages": ["en"],
    }
    served = count_source_references(
        SAM_CROSS_CHECK, (record(requirement_id=requirement_id),), **kwargs
    )
    assert served == {requirement_id: 3}
    assert count_source_references(SAM_CROSS_CHECK, (legacy,), **kwargs) == {}
    assert reusable(legacy, **_key(legacy), languages=EN) is False


@pytest.mark.parametrize(("languages", "entity"), NON_ENGLISH)
def test_no_record_lifts_a_row_for_a_claim_that_is_not_exactly_english(
    languages: frozenset[str], entity: str
) -> None:
    # An English-tagged record cannot be replayed under the plan's other tags.
    english = record()
    assert concept_held(english, languages) is False
    assert reusable(english, **_key(english), languages=languages) is False
    binding = CountBinding(("cups",), True)
    tags = sorted(languages)
    kwargs: dict[str, Any] = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "automatic_reviewer_id": "automatic-mode",
        "method": SAM_CROSS_CHECK,
    }
    evidence = stored_evidence(english, count_languages=tags)
    assert stored_count_source(evidence, "q1", binding, **kwargs) is None
    # The same record under the English tags is read.
    assert stored_count_source(stored_evidence(english), "q1", binding, **kwargs) == 3


def _key(item: CountSourceRecord) -> dict[str, Any]:
    return {
        "job_id": item.job_id,
        "source_sha256": item.source_sha256,
        "requirement_id": item.requirement_id,
        "entity_text": item.entity_text,
        "provenance": SAM,
    }


def test_a_forged_concept_of_another_entity_or_job_or_source_is_not_held() -> None:
    good = record()
    assert concept_held(good, EN)
    other_job = verbatim_concept(job_id="job-2", entity="cups", languages=EN)
    other_entity = verbatim_concept(job_id="job-1", entity="mugs", languages=EN)
    for forged in (other_job, other_entity):
        with pytest.raises(ValueError, match="own entity text"):
            record(concept=forged)


def test_a_converted_concept_is_not_held_on_this_path() -> None:
    converted = record().concept
    assert converted is not None
    # A model-converted concept needs a configured translator identity; none exists here.
    forged = converted.model_copy(
        update={
            "concept_source": "vlm_english_v1",
            "prompt_revision": "SAM_CONCEPT_EN_V01",
            "prompt_sha256": "a" * 64,
            "vlm_identity_sha256": "b" * 64,
            "response_sha256": "c" * 64,
            "languages": ("vi",),
        }
    )
    held = record(concept=forged)
    assert concept_held(held, frozenset({"vi"})) is False


@given(
    tags=st.frozensets(st.sampled_from(["en", "vi", "ru", "zh", "und", "en-GB"]), max_size=3),
)
def test_property_only_the_exact_english_set_is_ever_sent(tags: frozenset[str]) -> None:
    sam = ScriptedSam(("detected", 1))
    (item,) = count(sam, (("q1", "cups"),), languages=tags)
    sent = len(sam.requests)
    assert sent == (1 if tags == EN else 0)
    assert (item.status == "counted") == (tags == EN)
