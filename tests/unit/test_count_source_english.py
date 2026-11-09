"""SAM takes English only: the relative COUNT source count never queries it in the claim's language.

G2i and G2j class sweep, relative COUNT route (method B, ``sam_cross_check``). The planner's tags
read the claim; ``sam_count_route.concept_source`` is the only place that decides: an exactly
English claim is its own concept (no call), every other claim (Vietnamese, Russian, Chinese,
German, a mixed claim) goes through the conversion the ``sam`` route uses (``concepts_for``,
``vlm_english_v1``, its provenance record) and SAM is asked the converted phrase. A claim with no
accepted phrase is a ``concept_refused`` record that is never sent, and no stored record lifts a
row unless it holds that concept for the plan's own tags and the configured translator. The
languages are fixtures of the claim, not rules of the code: no word list is read here.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_relative_count_method import (
    BASIS,
    EN,
    SAM,
    SOURCE,
    TRANSLATOR,
    ConceptUse,
    ScriptedSam,
    count,
    real_plan,
    record,
    stored_evidence,
)

from image_correction.count_removal import CountBinding
from image_correction.count_source import (
    SAM_CROSS_CHECK,
    ConceptBasis,
    CountSourceRecord,
    count_source_references,
    plan_relative_targets,
    stored_count_source,
)
from image_correction.count_source import concept_held as _concept_held
from image_correction.count_source import reusable as _reusable
from image_correction.sam_count_route import verbatim_concept as _verbatim_concept
from tests.support.count_model_context import explicit_count_models, model_readings  # noqa: F401

pytestmark = pytest.mark.usefixtures("explicit_count_models")


def concept_held(
    record: CountSourceRecord,
    languages: frozenset[str],
    *,
    translator_sha256: str | None,
    verbatim_languages: frozenset[str] = EN,
) -> bool:
    # Test-only default: the committed profiles' ``sam.verbatim_languages``.
    return _concept_held(
        record,
        languages,
        translator_sha256=translator_sha256,
        verbatim_languages=verbatim_languages,
    )


def reusable(item: CountSourceRecord, **key: Any) -> bool:
    return _reusable(item, **({"verbatim_languages": EN} | key))


def verbatim_concept(**fields: Any) -> Any:
    return _verbatim_concept(**({"verbatim_languages": EN} | fields))


def test_the_verbatim_languages_decide_which_stored_concept_is_held() -> None:
    # A non-default profile value: with Vietnamese verbatim a Vietnamese claim is its own concept,
    # and an English one is converted; no tag is special.
    vi = frozenset({"vi"})
    own = _verbatim_concept(job_id="job-1", entity="cups", languages=vi, verbatim_languages=vi)
    held = record(concept=own)
    assert _concept_held(held, vi, translator_sha256=None, verbatim_languages=vi)
    assert not _concept_held(held, vi, translator_sha256=None, verbatim_languages=EN)
    assert not _concept_held(held, EN, translator_sha256=None, verbatim_languages=vi)
    with pytest.raises(ValueError, match="verbatim language"):
        _verbatim_concept(job_id="job-1", entity="cups", languages=vi, verbatim_languages=EN)


# (language tags of the claim, the entity text as the claim wrote it)
NON_ENGLISH = [
    pytest.param(frozenset({"vi"}), "con mèo", id="vi"),
    pytest.param(frozenset({"ru"}), "кошки", id="ru"),
    pytest.param(frozenset({"zh"}), "猫", id="zh"),
    pytest.param(frozenset({"de"}), "Katzen", id="de"),
    pytest.param(frozenset({"vi", "en"}), "con cat", id="mixed-vi-en"),
    pytest.param(frozenset({"und"}), "cats", id="und"),
]


def converted(
    languages: frozenset[str], entity: str, phrase: str = "red mugs"
) -> CountSourceRecord:
    """The real record of a converted claim: SAM answered the English phrase."""

    sam = ScriptedSam(("detected", 3))
    (item,) = count(
        sam,
        (("q1", entity),),
        languages=languages,
        convert=ConceptUse({entity: phrase}),
    )
    assert item.status == "counted"
    return item


@pytest.mark.parametrize(("languages", "entity"), NON_ENGLISH)
def test_a_claim_in_any_language_reaches_sam_as_its_english_concept(
    languages: frozenset[str], entity: str
) -> None:
    sam = ScriptedSam(("detected", 3))
    use = ConceptUse({entity: "red mugs"})
    (item,) = count(sam, (("q1", entity),), languages=languages, convert=use)
    (request,) = sam.requests
    (query,) = request.queries
    # The text SAM saw is the converted English phrase, never the claim's own words.
    assert query.text == "red mugs" and query.text != entity
    assert use.client.calls == [(entity, tuple(sorted(languages)))]
    assert item.status == "counted" and item.count == 3
    concept = item.concept
    assert concept is not None and concept.phrase == query.text
    # The provenance record the sam route writes: the model call, its prompt and its reply.
    assert concept.concept_source == "vlm_english_v1"
    assert concept.languages == tuple(sorted(languages))
    assert concept.vlm_identity_sha256 == TRANSLATOR and concept.response_sha256
    assert concept.prompt_revision == "SAM_CONCEPT_EN_V02" and concept.prompt_sha256


@pytest.mark.parametrize(
    ("replies", "refusal"),
    [
        (None, "sam_concept_unavailable"),
        ("cups\x00", "sam_concept_phrase_refused"),
        ("", "sam_concept_phrase_refused"),
        ("cups\n", "sam_concept_phrase_refused"),
    ],
)
def test_a_converted_claim_without_an_accepted_phrase_is_never_sent(
    replies: str | None, refusal: str
) -> None:
    sam = ScriptedSam(("detected", 3))
    (item,) = count(
        sam,
        (("q1", "mèo"),),
        languages=frozenset({"vi"}),
        convert=ConceptUse({"mèo": replies}),
    )
    assert sam.requests == []
    assert item.status == "concept_refused" and item.count is None
    assert item.sam_provenance is None and item.sam_response_sha256 is None
    assert item.concept is not None and item.concept.phrase is None
    assert item.concept.refusal == refusal


def test_a_translator_that_cannot_answer_refuses_the_claim_without_a_query() -> None:
    sam = ScriptedSam(("detected", 3))
    use = ConceptUse({})  # no scripted reply: the client double raises KeyError, a failed call
    (item,) = count(sam, (("q1", "con mèo"),), languages=frozenset({"vi"}), convert=use)
    assert sam.requests == []
    assert item.status == "concept_refused"
    assert item.concept is not None and item.concept.refusal == "sam_concept_vlm_failed"


def test_an_english_claim_asks_sam_the_phrase_of_its_concept_with_no_model_call() -> None:
    sam = ScriptedSam(("detected", 3))
    use = ConceptUse({})
    (item,) = count(sam, (("q1", "Red  Cups"),), convert=use)
    (request,) = sam.requests
    (query,) = request.queries
    assert item.concept is not None and item.concept.phrase == "Red  Cups"
    assert query.text == item.concept.phrase == item.entity_text
    assert item.concept.concept_source == "verbatim_en" and item.concept.languages == ("en",)
    assert item.status == "counted" and item.count == 3
    assert use.client.calls == []


def test_a_model_stated_verbatim_phrase_is_not_vetoed_for_accents() -> None:
    sam = ScriptedSam(("detected", 3))
    (item,) = count(sam, (("q1", "tazón"),))
    assert sam.requests[0].queries[0].text == "tazón"
    assert item.status == "counted" and item.concept is not None
    assert item.concept.phrase == "tazón" and item.concept.refusal is None


@pytest.mark.parametrize("phrase", ["Tazón de café", "mèo", "meo", "B52", "東京"])
def test_a_bound_model_conversion_has_no_spelling_or_script_veto(phrase: str) -> None:
    item = converted(frozenset({"vi"}), "con mèo", phrase)
    assert item.concept is not None and item.concept.phrase == phrase


def test_one_refused_target_does_not_stop_the_others() -> None:
    sam = ScriptedSam(("detected", 2))
    first, second = count(sam, (("q1", "cups"), ("q2", "tazón\x00")))
    (request,) = sam.requests
    assert [query.text for query in request.queries] == ["cups"]
    assert (first.status, first.count) == ("counted", 2)
    assert second.status == "concept_refused" and second.requirement_id == "q2"


def test_a_conversion_that_answers_another_claim_is_refused_loudly() -> None:
    def other_job(keys: Any) -> Any:
        return ConceptUse({"cups": "mugs"}, job_id="job-2")(keys)

    with pytest.raises(ValueError, match="another claim"):
        count(ScriptedSam(("detected", 1)), (("q1", "cups"),), convert=other_job)


def test_the_language_set_of_a_claim_is_the_tags_as_stated() -> None:
    required = ConceptBasis(TRANSLATOR, tags_required=True, verbatim_languages=EN)
    off = ConceptBasis(TRANSLATOR, tags_required=False, verbatim_languages=EN)
    assert required.languages(["en-GB"]) == EN == off.languages(["en"])
    assert required.languages(["vi", "en"]) == frozenset({"vi", "en"})
    # No tag: ``required`` has no language (a doubtful reading converts); ``off`` carries none and
    # its grammar reads English only. A tag that is stated but malformed is no language anywhere.
    assert required.languages([]) == frozenset()
    assert off.languages([]) == EN
    assert off.languages(["not a tag"]) == frozenset() == required.languages(["not a tag"])


def test_a_stored_record_without_its_concept_never_lifts_a_row() -> None:
    plan = real_plan()
    readings = model_readings(plan)
    ((requirement_id, _),) = plan_relative_targets(plan, readings)
    # A record minted before the concept existed parses, but is not served.
    legacy = record(requirement_id=requirement_id, concept=None)
    assert concept_held(legacy, EN, translator_sha256=TRANSLATOR) is False
    kwargs: dict[str, Any] = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "plan": plan,
        "languages": ["en"],
        "basis": BASIS,
        "readings": readings,
    }
    served = count_source_references(
        SAM_CROSS_CHECK, (record(requirement_id=requirement_id),), **kwargs
    )
    assert served == {requirement_id: 3}
    assert count_source_references(SAM_CROSS_CHECK, (legacy,), **kwargs) == {}
    # No configured basis (no identifiable translator): no SAM record serves.
    assert (
        count_source_references(
            SAM_CROSS_CHECK, (record(requirement_id=requirement_id),), **(kwargs | {"basis": None})
        )
        == {}
    )
    assert reusable(legacy, **_key(legacy), languages=EN) is False


@pytest.mark.parametrize(("languages", "entity"), NON_ENGLISH)
def test_an_english_record_is_not_replayed_under_other_tags(
    languages: frozenset[str], entity: str
) -> None:
    english = record()
    assert concept_held(english, languages, translator_sha256=TRANSLATOR) is False
    assert reusable(english, **_key(english), languages=languages) is False
    binding = CountBinding(("cups",), True)
    kwargs: dict[str, Any] = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "automatic_reviewer_id": "automatic-mode",
        "method": SAM_CROSS_CHECK,
        "basis": BASIS,
    }
    evidence = stored_evidence(english, count_languages=sorted(languages))
    assert stored_count_source(evidence, "q1", binding, **kwargs) is None
    # The same record under the English tags is read.
    assert stored_count_source(stored_evidence(english), "q1", binding, **kwargs) == 3


@pytest.mark.parametrize(("languages", "entity"), NON_ENGLISH)
def test_a_converted_record_lifts_a_row_only_for_its_tags_and_translator(
    languages: frozenset[str], entity: str
) -> None:
    item = converted(languages, entity)
    other = ConceptBasis("8" * 64, tags_required=True, verbatim_languages=EN)
    assert concept_held(item, languages, translator_sha256=TRANSLATOR) is True
    # Another translator, no configured translator, other tags or the English tag: not held.
    assert concept_held(item, languages, translator_sha256=other.translator_sha256) is False
    assert concept_held(item, languages, translator_sha256=None) is False
    assert concept_held(item, EN, translator_sha256=TRANSLATOR) is False
    assert concept_held(item, languages | {"fr"}, translator_sha256=TRANSLATOR) is False
    binding = CountBinding((entity,), True)
    kwargs: dict[str, Any] = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "automatic_reviewer_id": "automatic-mode",
        "method": SAM_CROSS_CHECK,
    }
    tags = sorted(languages)
    held = stored_count_source(
        stored_evidence(item, count_languages=tags), "q1", binding, **kwargs, basis=BASIS
    )
    assert held == 3
    for basis in (other, None):
        assert (
            stored_count_source(
                stored_evidence(item, count_languages=tags), "q1", binding, **kwargs, basis=basis
            )
            is None
        )
    assert stored_count_source(stored_evidence(item), "q1", binding, **kwargs, basis=BASIS) is None


def test_a_converted_concept_forged_from_a_verbatim_one_is_not_held() -> None:
    verbatim = record().concept
    assert verbatim is not None
    forged = verbatim.model_copy(
        update={
            "concept_source": "vlm_english_v1",
            "prompt_revision": "SAM_CONCEPT_EN_V01",
            "prompt_sha256": "a" * 64,
            "vlm_identity_sha256": TRANSLATOR,
            "response_sha256": "c" * 64,
            "languages": ("vi",),
        }
    )
    held = record(concept=forged)
    # A converted concept is held for its own tags and translator; the same fields under the
    # English tag (which decides verbatim) are not.
    assert concept_held(held, frozenset({"vi"}), translator_sha256=TRANSLATOR) is True
    assert concept_held(held, EN, translator_sha256=TRANSLATOR) is False
    assert concept_held(held, frozenset({"vi"}), translator_sha256="b" * 64) is False


def test_a_forged_concept_of_another_entity_or_job_or_source_is_not_held() -> None:
    good = record()
    assert concept_held(good, EN, translator_sha256=None)
    other_job = verbatim_concept(job_id="job-2", entity="cups", languages=EN)
    other_entity = verbatim_concept(job_id="job-1", entity="mugs", languages=EN)
    for forged in (other_job, other_entity):
        with pytest.raises(ValueError, match="own entity text"):
            record(concept=forged)


def _key(item: CountSourceRecord) -> dict[str, Any]:
    return {
        "job_id": item.job_id,
        "source_sha256": item.source_sha256,
        "requirement_id": item.requirement_id,
        "entity_text": item.entity_text,
        "provenance": SAM,
    }


@given(
    tags=st.frozensets(st.sampled_from(["en", "vi", "ru", "zh", "und", "en-GB"]), max_size=3),
)
def test_property_sam_is_only_ever_asked_an_accepted_english_phrase(tags: frozenset[str]) -> None:
    from image_correction.count_qualification import tag_languages

    sam = ScriptedSam(("detected", 1))
    languages = tag_languages(tags)
    (item,) = count(
        sam, (("q1", "cups"),), languages=languages, convert=ConceptUse({"cups": "red mugs"})
    )
    # ``cups`` converted to ``red mugs`` for every claim not read as exactly English; the empty
    # set is a doubtful reading and converts too. Either way the query is an accepted phrase.
    assert len(sam.requests) == 1
    (query,) = sam.requests[0].queries
    expected = "cups" if languages == EN else "red mugs"
    assert query.text == expected == (item.concept.phrase if item.concept else None)
    assert item.status == "counted"
