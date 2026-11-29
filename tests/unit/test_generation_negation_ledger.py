"""The planner's stated polarity and one judge decide negation, not word suffixes or cue lifts.

T-LANG-MODEL-FIRST G5 (decisions 576, 577), migrated from R3-FIX-282-B F1 (decision 282g).
Retired, named, with their reason: ``test_an_affirmative_planner_entity_lifts_a_liftable_cue``,
``test_a_privative_compound_is_lifted_and_not_denied_to_a_caller``,
``test_a_word_lift_needs_every_occurrence_lifted``,
``test_a_core_cue_inside_an_affirmative_entity_is_never_lifted``,
``test_a_cjk_compound_stays_over_refused_residual``,
``test_property_a_full_waiver_lifts_only_the_liftable_class``,
``test_a_waiver_for_another_offset_or_word_lifts_nothing``,
``test_a_former_stem_word_needs_no_lift_and_an_absent_minded_entity_is_lifted``,
``test_an_unmarked_chan_dung_entity_is_lifted_from_the_text_after_its_span`` and
``test_an_unbound_core_cue_stays_unproven`` pinned ``CueWaiver``, ``waived_cues`` and a gate that
refused a cue word until a lift accounted for it; all three are deleted. The same intents
now read: a word that looks like a denial is never matched (a typed entity that holds it is
requested and the second reader decides, in five languages below), a segment the model states as
a removal withholds every member, and an unproven or untrusted ledger admits nothing. Ledgers
come from the labelled planner double ``_prose``; the judge is ``JudgeDouble``; no model runs.
"""

from __future__ import annotations

import pytest

from image_correction import generation_keywords
from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_keywords import KeywordExtraction
from image_correction.generation_keyword_gate import KeywordGate
from image_correction.generation_keywords import (
    extract_generation_keywords,
    generation_negative_scope,
)
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.generation_retrieval import build_generation_keyword_set
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import CoverageVerdict, RequirementLedger
from tests.support.generation_polarity import JudgeDouble
from tests.unit.test_generation_polarity_admission import _judge, _runtime
from tests.unit.test_generation_retrieval import PLANNER, _tags, retrieval_settings
from tests.unit.test_generation_retrieval_attacks import Item, _prose

GATE = KeywordGate(max_characters=128)


Extracted = tuple[PromptEnvelope, RequirementLedger, KeywordExtraction, dict[str, str]]


def _extract(
    text: str,
    items: list[Item],
    gate: KeywordGate = GATE,
    *,
    negation_quotes: dict[int, str] | None = None,
    negative_items: dict[int, str] | None = None,
    negative_targets: dict[int, int] | None = None,
) -> Extracted:
    original, ledger = _prose(
        text,
        items,
        negation_quotes=negation_quotes,
        negative_items=negative_items,
        negative_targets=negative_targets,
    )
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=gate,
        max_keywords=8,
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    return original, ledger, extraction, by_id


def _requested(extraction: KeywordExtraction, by_id: dict[str, str]) -> list[str]:
    return [
        by_id[item.requirement_id] for item in extraction.candidates if item.status == "request"
    ]


def _excluded(extraction: KeywordExtraction, by_id: dict[str, str]) -> list[tuple[str, str]]:
    return [(by_id[item.requirement_id], item.reason) for item in extraction.excluded]


def test_a_carried_total_of_zero_excludes_its_entity(monkeypatch: pytest.MonkeyPatch) -> None:
    # Labelled double: stands for the planner's checked zero of the COUNT item.
    def zero(ledger: RequirementLedger) -> dict[str, CountReading]:
        counted = (item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
        return {item.id: CountReading("total", 0, None, "single", False) for item in counted}

    monkeypatch.setattr(generation_keywords, "ledger_count_readings", zero)
    _, _, extraction, by_id = _extract(
        "A dog. Two cats.",
        [("entity", "A dog", []), ("entity", "cats", []), ("count", "Two", [1])],
    )
    assert _requested(extraction, by_id) == ["A dog"]
    assert _excluded(extraction, by_id) == [("cats", "count_zero")]


def test_a_bystander_beside_a_bound_negative_is_requested() -> None:
    _, _, extraction, by_id = _extract(
        "A dog. No hat.",
        [("entity", "A dog", []), ("negative", "No hat", [2]), ("entity", "hat", [])],
        negation_quotes={1: "No hat"},
        negative_items={2: "hat"},
        negative_targets={1: 2},
    )
    assert _requested(extraction, by_id) == ["A dog"]
    assert _excluded(extraction, by_id) == [("hat", "negated")]


def test_an_entity_beside_a_bound_negative_in_the_same_clause_is_requested() -> None:
    # The polarity record is read per planner item (G5e): the removal covers "without a clasp",
    # so the earrings of the same clause stay requested and the clasp never is; no word is read.
    _, _, extraction, by_id = _extract(
        "Drop earrings without a clasp.",
        [
            ("entity", "Drop earrings", []),
            ("negative", "without a clasp", [2]),
            ("entity", "a clasp", []),
        ],
        negation_quotes={1: "without a clasp"},
        negative_items={2: "a clasp"},
        negative_targets={1: 2},
    )
    assert _requested(extraction, by_id) == ["Drop earrings"]
    assert ("a clasp", "negated") in _excluded(extraction, by_id)


def test_a_typed_negative_wins_over_an_entity_on_the_same_words() -> None:
    # The planner typed the same words both ways: the NEGATIVE wins and nothing is requested.
    original, ledger, extraction, by_id = _extract(
        "Drop the earrings.",
        [("negative", "Drop the earrings", [1]), ("entity", "the earrings", [])],
        negation_quotes={0: "Drop"},
        negative_items={1: "the earrings"},
        negative_targets={0: 1},
    )
    assert _requested(extraction, by_id) == []
    scope = generation_negative_scope(ledger, original=original, planner_settings=PLANNER)
    assert {by_id[item] for item in scope} == {"the earrings", "Drop the earrings"}


def test_a_negative_short_of_its_segment_end_denies_only_the_item_it_covers() -> None:
    _, _, extraction, by_id = _extract(
        "A dog, no hat or scarf.",
        [
            ("entity", "A dog", []),
            ("negative", "no hat", [2]),
            ("entity", "hat", []),
            ("entity", "or scarf", []),
        ],
        negation_quotes={1: "no hat"},
        negative_items={2: "hat"},
        negative_targets={1: 2},
    )
    # Per planner item (G5e): the removal covers "no hat" only. The dog and the scarf it does not
    # cover stay requested, and the second reader is the one that can still deny "or scarf" (the
    # reply's own boundary is the model's; no word is read to widen it). The hat is withheld.
    assert _requested(extraction, by_id) == ["A dog", "or scarf"]
    assert ("hat", "negated") in _excluded(extraction, by_id)


# (prompt, typed entity, other excerpt): each entity holds a word an old cue table refused. No
# table is read any more; the second reader is the only judge of such an entity.
FORMER_CUE_ENTITIES = [
    ("Drop earrings on a velvet cushion.", "Drop earrings", "on a velvet cushion"),
    ("Gluten-free bread on a table.", "Gluten-free bread", "on a table"),
    ("Bánh không đường trên bàn.", "Bánh không đường", "trên bàn"),
    ("无糖蛋糕在桌子上。", "无糖蛋糕", "在桌子上"),
    ("Торт без сахара на столе.", "Торт без сахара", "на столе"),  # noqa: RUF001
    ("Şekersiz kek masada duruyor.", "Şekersiz kek", "masada duruyor"),
]


def _entity_keyword_set(prompt: str, entity: str, other: str):
    original, ledger = _prose(prompt, [("entity", entity, []), ("relation", other, [])])
    return build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(),
    )


@pytest.mark.parametrize(("prompt", "entity", "other"), FORMER_CUE_ENTITIES)
def test_an_entity_holding_a_former_cue_word_is_judged_never_matched(
    prompt: str, entity: str, other: str
) -> None:
    keyword_set = _entity_keyword_set(prompt, entity, other)
    assert len(keyword_set.requested) == 1 and keyword_set.excluded == ()
    kept, _ = _judge(_runtime(JudgeDouble({"N1": "affirmed"})), prompt, keyword_set)
    assert len(kept.requested) == 1
    gone, _ = _judge(_runtime(JudgeDouble({"N1": "negated"})), prompt, keyword_set)
    assert gone.requested == ()
    assert {item.reason for item in gone.excluded} == {"negated_by_judge"}


def test_a_user_typed_tag_with_a_former_cue_word_reaches_the_judge_like_any_other() -> None:
    # STRUCTURED is the caller's typing; no word list lifts or refuses it, the judge decides.
    original, ledger = _tags("entity:drop earrings, entity:gluten-free bread, entity:lamp")
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    assert _requested(extraction, by_id) == ["drop earrings", "gluten-free bread", "lamp"]


def test_an_untrusted_ledger_requests_nothing() -> None:
    original, ledger = _prose(
        "An absent-minded professor.", [("entity", "An absent-minded professor", [])]
    )
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    extraction = extract_generation_keywords(
        untrusted,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
    )
    assert extraction.candidates == () and extraction.failure == LEDGER_UNTRUSTED


def test_a_cat_without_a_hat_mistyped_as_one_entity_reaches_the_judge_which_excludes_it() -> None:
    # The planner mistyped the denial as one affirmative ENTITY. No word is read at extraction,
    # so the entity is requested; the second reader says the sentence removes the hat and the
    # keyword is excluded. An untrusted ledger requests nothing at all.
    prompt = "A cat without a hat."
    original, ledger = _prose(prompt, [("entity", "A cat without a hat", [])])
    by_id = {item.id: item.text for item in ledger.requirements}
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
    )
    assert _requested(extraction, by_id) == ["A cat without a hat"]
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(),
    )
    gone, _ = _judge(_runtime(JudgeDouble({"N1": "negated"})), prompt, keyword_set)
    assert gone.requested == ()
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    refused = extract_generation_keywords(
        untrusted,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
    )
    assert refused.candidates == () and refused.failure == LEDGER_UNTRUSTED
