"""A denial word inside a caller-typed entity text is the second reader's to judge.

T-LANG-MODEL-FIRST G5d (decisions 576, 577). Before G5 a cue table refused such a text at
extraction (``entity:no dog``, ``entity:zero dogs``, ``lacking hat``). No word is read any more:
the planner's polarity record decides what a segment may earn and one judge call reads the rest.
These tests keep the intent of the retired extraction-level tests in five languages: the text
reaches the judge unchanged (and with the original request beside a caller keyword), a ``negated``
verdict excludes it, ``unknown`` excludes it as unproven. The judge is the labelled
``JudgeDouble``; nothing here is live model evidence.
"""

from __future__ import annotations

import pytest

from image_correction.generation_retrieval import (
    EnhancedKeywordPlan,
    build_generation_keyword_set,
)
from tests.support.generation_polarity import JudgeDouble
from tests.unit.test_generation_polarity_admission import ALL_SCRIPTS, _judge, _runtime
from tests.unit.test_generation_retrieval import (
    ENHANCED_OPTION,
    PLANNER,
    _tags,
    retrieval_settings,
)

# (language, original tags, a caller keyword naming the same object, a denial-bearing entity text)
DENIALS = [
    ("en", "entity:table, entity:no dog", "entity:dog", "no dog"),
    ("en-zero", "entity:table, entity:zero dogs", "entity:dogs", "zero dogs"),
    ("vi", "entity:cái bàn, entity:không có chó", "entity:chó", "không có chó"),
    ("zh", "entity:桌子, entity:没有狗", "entity:狗", "没有狗"),
    ("tr", "entity:masa, entity:köpek yok", "entity:köpek", "köpek yok"),
    ("ru", "entity:стол, entity:без собаки", "entity:собака", "без собаки"),
]


def _original_set(tags: str) -> tuple[str, object]:
    original, ledger = _tags(tags)
    return original.raw_content, build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(keyword_scripts=ALL_SCRIPTS),
    )


@pytest.mark.parametrize(("language", "tags", "caller", "denial"), DENIALS)
def test_a_denial_inside_a_typed_entity_text_reaches_the_judge_and_a_negated_verdict_excludes_it(
    language: str, tags: str, caller: str, denial: str
) -> None:
    prompt, keyword_set = _original_set(tags)
    queries = [item.query for item in keyword_set.requested]
    # No cue table refuses the text at extraction; a numeral (``zero dogs``) is a structural
    # refusal and never reaches the judge, which is also a refusal of the keyword.
    judged = [query for query in queries if denial.lower() in query.lower()]
    double = JudgeDouble(lambda text: "negated" if denial.lower() in text else "affirmed")
    after, _ = _judge(_runtime(double), prompt, keyword_set)
    assert all(denial.lower() not in item.query.lower() for item in after.requested), language
    if judged:
        assert {item.reason for item in after.excluded} >= {"negated_by_judge"}, language
    unknown, _ = _judge(_runtime(JudgeDouble({})), prompt, keyword_set)
    assert unknown.requested == (), language


@pytest.mark.parametrize(("language", "tags", "caller", "denial"), DENIALS)
def test_a_caller_keyword_is_judged_with_the_original_request_beside_it(
    language: str, tags: str, caller: str, denial: str
) -> None:
    original, ledger = _tags(tags)
    envelope, enhanced_ledger = _tags(f"{caller}, entity:bird", "caller-enhanced")
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**ENHANCED_OPTION, keyword_scripts=ALL_SCRIPTS),
        enhanced=EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger, envelope),
    )
    double = JudgeDouble(lambda text: "affirmed")
    _judge(_runtime(double), original.raw_content, keyword_set, enhanced=envelope.raw_content)
    assert double.calls == 1, language
    seen = double.payloads[0]
    # The judge is shown the original prompt (which holds the denial) and the caller prompt in
    # one call, so it can refuse a caller keyword naming what the original denies.
    assert denial in seen["request_text"], language
    assert seen["caller_prompt_text"] == envelope.raw_content, language
    assert "caller_prompt" in {segment["source"] for segment in seen["segments"]}, language
