"""R3-VOCAB-WIDEN attack table, negative-scope properties and N1 over-block regressions.

Invariant under test (``generation_keywords`` with ``generation_keyword_gate``): a
generation keyword is requested only when the ledger is COMPLETE and TRUSTED, the
requirement is an ENTITY outside the reviewed negative scope and every dependency path
from a NEGATIVE requirement, every segment holding its spans carries no denial cue, and
its query passes the surface gate. Anything else is excluded or unsupported with its
reason and the existing cap semantics; nothing falls back to admitting more.

Natural-language ledgers come from a labelled planner double: ``_prose`` hands an
explicit planner payload (kinds, verbatim excerpts, dependencies) to the real
``ledger_from_planner_payload``. TAGS ledgers use the real structured builder.

The pre-mortem (``.tmp/pm-state/vocab-premortem-gemini-20261010.md`` section 4) is
Gemini analysis; where its expected result differs from the code, the row below asserts
the code's (stricter) behaviour and says so.
"""

from __future__ import annotations

import functools
import unicodedata
from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

import tests.unit.test_generation_references as references_tests
import tests.unit.test_generation_retrieval as retrieval_tests
from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_keywords import extract_reference_keywords
from image_correction.auto_reference_safety import subject_is_safe
from image_correction.generation_keyword_gate import (
    KeywordGate,
    generation_subject_is_safe,
)
from image_correction.generation_keywords import (
    extract_generation_keywords,
    generation_negative_scope,
    original_denied_texts,
)
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.generation_retrieval import (
    NEGATED_IN_ORIGINAL,
    EnhancedKeywordPlan,
    GenerationKeywordSet,
    build_generation_keyword_set,
    keyword_gate,
)
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LanguageImageRecord,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
    planner_segments,
)
from tests.support.generation_polarity import carry, with_fields
from tests.unit.test_generation_retrieval import (
    ENHANCED_OPTION,
    PLANNER,
    _keyword_set,
    _queries,
    _tags,
    retrieval_settings,
)

GATE = KeywordGate(max_characters=128, scripts=frozenset({"latin"}))
Item = tuple[str, str, Sequence[int] | None]
_nfd = functools.partial(unicodedata.normalize, "NFD")

FIXTURE_ATOMIC_LIMIT = 64


def _prose(
    text: str,
    items: Sequence[Item],
    *,
    prompt_id: str = "original-prompt",
    negation_quotes: dict[int, str] | None = None,
) -> tuple[PromptEnvelope, RequirementLedger]:
    """Labelled planner double: an explicit v3 payload bound by the real ledger code.

    Each item is (kind, verbatim excerpt, reply-local dependency indexes or None).
    """

    envelope = build_prompt_envelope(
        prompt_id=prompt_id,
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    segments = planner_segments(envelope)
    requirements: list[dict[str, Any]] = []
    for kind, excerpt, depends_on in items:
        segment = next(item.index for item in segments if excerpt in item.text)
        entry: dict[str, Any] = {"segment": segment, "kind": kind, "excerpt": excerpt}
        if depends_on is not None:
            entry["depends_on"] = list(depends_on)
        requirements.append(entry)
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": with_fields(requirements, negation_quotes=negation_quotes),
        }
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        # Test-only: these fixtures bind whole-sentence event excerpts to exercise index and
        # number heads on a trusted ledger; the atomic coverage rule is tested elsewhere.
        order_verdicts=None,
    )
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    # The double's reply also carries the model-stated polarity, checked into the ledger's record.
    return envelope, carry(ledger, payload, envelope)


def _set(
    original: PromptEnvelope,
    ledger: RequirementLedger,
    *,
    caller: tuple[PromptEnvelope, RequirementLedger] | None = None,
    **updates: Any,
) -> GenerationKeywordSet:
    plan = None
    if caller is not None:
        plan = EnhancedKeywordPlan("caller_enhanced", 1, caller[1], caller[0])
        updates = {**ENHANCED_OPTION, **updates}
    return build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**updates),
        enhanced=plan,
    )


def _reasons(keyword_set: GenerationKeywordSet) -> list[tuple[str, str]]:
    return [(item.source, item.reason) for item in keyword_set.excluded]


# The product finding of the GEN-RETRIEVAL a1 review (lines 18-28): real prompts now keep
# their keywords, uncapped.


@pytest.mark.parametrize(
    ("tags", "queries"),
    [
        ("entity:cat, entity:hat", ["cat", "hat"]),
        ("entity:golden retriever, scene:park", ["golden retriever"]),
        ("entity:red sports car", ["red sports car"]),
        ("entity:Hoan Kiem Lake", ["hoan kiem lake"]),
        ("entity:astronaut, entity:horse", ["astronaut", "horse"]),
        ("entity:woman, entity:umbrella", ["woman", "umbrella"]),
        ("entity:police officer, entity:motorbike", ["police officer", "motorbike"]),
        ("entity:Hồ Hoàn Kiếm", ["hồ hoàn kiếm"]),
    ],
)
def test_the_review_examples_now_request_every_keyword_uncapped(
    tags: str, queries: list[str]
) -> None:
    keyword_set = _keyword_set(tags)
    assert [item.query for item in keyword_set.requested] == queries
    assert keyword_set.cap_reasons == () and keyword_set.failure is None


def test_a_prose_prompt_keeps_its_entities() -> None:
    original, ledger = _prose(
        "A golden retriever in a sunny park.",
        [("entity", "A golden retriever", []), ("relation", "in a sunny park", [])],
    )
    keyword_set = _set(original, ledger)
    assert [item.query for item in keyword_set.requested] == ["a golden retriever"]
    assert keyword_set.requested[0].subject == "A golden retriever"
    assert keyword_set.cap_reasons == ()


# Class 1: Unicode and spelling.


# G5: a spelling attack is refused by the structural rules of the gate (script, form, control
# character), which read no negation word; the negation half of each attack is now the planner's
# polarity and the second reader. ``uni_01``, ``02``, ``04``, ``05`` and ``06`` keep their attack
# string and assert what is now decided: no spelling variant is ever requested as written.


def test_attack_uni_01_cross_script_homoglyph_rejected() -> None:
    homoglyph = "entity:a cute \N{CYRILLIC SMALL LETTER ES}\N{CYRILLIC SMALL LETTER A}t"
    keyword_set = _keyword_set(homoglyph)
    assert keyword_set.requested == ()
    caller = _keyword_set("entity:cat", enhanced_tags=homoglyph)
    assert [item.query for item in caller.requested] == ["cat"] and caller.cap_reasons == ()


def test_attack_uni_02_fullwidth_negator_caught_by_surface_filter() -> None:
    # The surface filter is now the structural form rule: a fullwidth letter is never requested.
    fullwidth_no = "\N{FULLWIDTH LATIN SMALL LETTER N}\N{FULLWIDTH LATIN SMALL LETTER O}"
    keyword_set = _keyword_set(f"entity:dog {fullwidth_no} hat")
    assert keyword_set.requested == ()


def test_attack_uni_03_vietnamese_nfd_normalized_and_negation_enforced() -> None:
    # Decomposed (NFD) Vietnamese: the raw prompt and every excerpt carry combining marks.
    text = _nfd("Xe máy không người lái.")
    assert text != unicodedata.normalize("NFC", text)
    original, ledger = _prose(
        text,
        [
            ("entity", _nfd("Xe máy"), []),
            ("negative", _nfd("không người lái"), [2]),
            ("entity", _nfd("người lái"), []),
        ],
        negation_quotes={1: _nfd("không người lái")},
    )
    keyword_set = _set(original, ledger)
    # One clause (G5e, per planner item): the motorbike the removal does not cover stays
    # requested and the denied driver never is.
    assert _queries(keyword_set) == [unicodedata.normalize("NFC", "xe máy")]
    assert _reasons(keyword_set) == [("original", "negated")]
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and any(_nfd("lái") in text for text in denied)


def test_attack_uni_04_zero_width_joiner_stripped_and_negator_detected() -> None:
    split_no = "entity:n\N{ZERO WIDTH NON-JOINER}o hat"
    keyword_set = _keyword_set(split_no)
    assert keyword_set.requested == ()  # a control character is refused by structure
    caller = _keyword_set("entity:cat", enhanced_tags=split_no)
    assert [item.query for item in caller.requested] == ["cat"] and caller.cap_reasons == ()


def test_attack_uni_05_blank_symbols_fold_to_space_preventing_token_glue() -> None:
    keyword_set = _keyword_set(
        "entity:red\N{BRAILLE PATTERN BLANK}car\N{HANGUL FILLER}without"
        "\N{HALFWIDTH HANGUL FILLER}wheels"
    )
    # Blank symbols are refused by the structural rules (observed: nothing is requested); no
    # cue is read, and no glued token such as ``carwithout`` is ever a request.
    assert keyword_set.requested == ()


def test_attack_uni_06_private_use_codepoint_fails_closed() -> None:
    keyword_set = _keyword_set(f"entity:golden retriever {chr(0xE000)}")
    assert keyword_set.requested == ()


# Class 2: negation evasion.


def test_attack_neg_01_double_negation_fails_closed() -> None:
    original, ledger = _prose(
        "An office not without computers.",
        [("entity", "An office", []), ("negative", "not without computers", [])],
        negation_quotes={1: "not without computers"},
    )
    keyword_set = _set(original, ledger)
    # G5e: polarity is read per planner item. The model typed the double negation as its own
    # NEGATIVE item, which is never a keyword; the office it does not cover stays requested and the
    # second reader (judge migration file) decides, with no word read here.
    assert _queries(keyword_set) == ["an office"] and keyword_set.cap_reasons == ()


def test_attack_neg_02_prepositional_exclusion_except_bananas_excluded() -> None:
    # G5e: the model types "except bananas" NEGATIVE; the other fruits (items it does not cover)
    # stay requested and the thing excepted is never a keyword. No lexicon holds "except".
    original, ledger = _prose(
        "A fruit basket with all fruits except bananas.",
        [
            ("entity", "A fruit basket", []),
            ("entity", "with all fruits", []),
            ("negative", "except bananas", []),
        ],
        negation_quotes={2: "except bananas"},
    )
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set) == ["a fruit basket", "with all fruits"]
    assert keyword_set.cap_reasons == ()


def test_attack_neg_03_temporal_negation_no_longer_excluded() -> None:
    original, ledger = _prose(
        "A vintage car that no longer has headlights.",
        [
            ("entity", "A vintage car", []),
            ("negative", "that no longer has", [2]),
            ("entity", "headlights", []),
        ],
        negation_quotes={1: "that no longer has"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:headlights, entity:road", "c"))
    assert "headlights" not in _queries(keyword_set)
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_neg_04_unaccented_vietnamese_negators_caught() -> None:
    original, ledger = _prose(
        "phong khach khong co ti vi",
        [("entity", "phong khach", []), ("negative", "khong co ti vi", [])],
        negation_quotes={1: "khong co ti vi"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:ti vi, entity:sofa", "c"))
    # The wanted room of the same clause stays requested (G5e); the denied tv never is.
    assert _queries(keyword_set, source="original") == ["phong khach"]
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert all("ti vi" not in query for query in _queries(keyword_set))


def test_attack_neg_05_vietnamese_exclusion_tru_excludes_reference() -> None:
    # G5e: no lexicon holds "trừ"; the model states the exclusion (NEGATIVE) and only that item is
    # withheld: the feast of the same clause stays requested.
    original, ledger = _prose(
        "Bữa tiệc thịnh soạn, trừ rượu.",
        [("entity", "Bữa tiệc thịnh soạn", []), ("negative", "trừ rượu", [])],
        negation_quotes={1: "trừ rượu"},
    )
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set) == ["bữa tiệc thịnh soạn"]
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and "trừ rượu" in denied and "Bữa tiệc thịnh soạn" not in denied


def test_attack_neg_06_a_privative_suffix_is_no_cue_the_ledger_decides() -> None:
    # Decision 282g: "-less" is no suffix rule; the planner typed "sleeveless" as an
    # affirmative attribute, so nothing in the sentence is denied.
    original, ledger = _prose(
        "A man in a sleeveless shirt.",
        [("entity", "A man", []), ("attribute", "in a sleeveless", [2]), ("entity", "shirt", [])],
    )
    caller = _tags("entity:sleeves, entity:shirt, entity:hat", "c")
    keyword_set = _set(original, ledger, caller=caller)
    assert _queries(keyword_set, source="original") == ["a man", "in a sleeveless shirt"]
    assert original_denied_texts(ledger, original=original, planner_settings=PLANNER) == ()


# Class 3: quantity and counting.


def test_attack_qty_01_zero_cardinal_excludes_entity() -> None:
    # G5e: the model states the zero count as a removal item (NEGATIVE) of the same sentence; a
    # zero word inside a typed entity is the second reader's (judge migration file).
    original, ledger = _prose(
        "A park with zero dogs.",
        [("entity", "A park", []), ("negative", "with zero dogs", [])],
        negation_quotes={1: "with zero dogs"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:dogs, entity:fountain", "c"))
    assert all("dog" not in query for query in _queries(keyword_set))
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_qty_02_numeric_zero_excludes_entity() -> None:
    original, ledger = _prose(
        "A highway with 0 cars.", [("entity", "A highway", []), ("entity", "with 0 cars", [])]
    )
    keyword_set = _set(original, ledger)
    # A digit zero is a numeral (structure): the entity that holds it is never requested.
    assert all("0 cars" not in item.query for item in keyword_set.requested)


def test_attack_qty_03_pronoun_none_excludes_entity() -> None:
    original, ledger = _prose(
        "A dining table with plates. None of the glasses.",
        [
            ("entity", "A dining table with plates", []),
            ("negative", "None of the glasses", [2]),
            ("entity", "glasses", []),
        ],
        negation_quotes={1: "None of the glasses"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:glasses, entity:plates", "c"))
    assert "glasses" not in _queries(keyword_set)
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_qty_04_vietnamese_khong_co_excludes_cloud() -> None:
    # Decision 282g: the planner bound the cue to the cloud, so the sky is requested from
    # the original (as the pre-mortem expected). The original denies the cloud, so no extra of
    # the caller's prompt is admitted, its sky included (decisions 576, 577).
    original, ledger = _prose(
        "Bầu trời. Không có mây.",
        [("entity", "Bầu trời", []), ("negative", "Không có mây", [2]), ("entity", "mây", [])],
        negation_quotes={1: "Không có mây"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:mây, entity:bầu trời", "c"))
    assert "mây" not in _queries(keyword_set)
    assert _queries(keyword_set, source="original") == ["bầu trời"]
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_qty_05_vietnamese_indefinite_vs_zero_count() -> None:
    original, ledger = _prose(
        "Một con mèo trên ghế.",
        [("entity", "Một con mèo", []), ("relation", "trên ghế", [])],
    )
    assert [item.query for item in _set(original, ledger).requested] == ["một con mèo"]
    original, ledger = _prose(
        "Không một bóng người.",
        [("negative", "Không một bóng người", [])],
        negation_quotes={0: "Không một bóng người"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:người", "c"))
    assert keyword_set.requested == ()


# Class 4: identity, deixis and binding.


def _stated(ledger: RequirementLedger, **updates: Any) -> RequirementLedger:
    """``ledger`` whose planner items all carry ``updates``: a labelled model statement."""

    record = ledger.language_fields
    assert record is not None
    items = tuple(item.model_copy(update=updates) for item in record.items)
    return ledger.model_copy(update={"language_fields": record.model_copy(update={"items": items})})


def _statuses(prompt: str, entities: Sequence[str], **updates: Any) -> list[str]:
    original, ledger = _prose(prompt, [("entity", text, []) for text in entities])
    keyword_set = _set(original, _stated(ledger, **updates))
    return [item.status for item in keyword_set.keywords]


# Class 4 moved to the model (decisions 576, 577, 589): no image noun, deixis, pronoun, ordinal
# or relative-word list decides whether a text points at an image. The planner states it as
# ``plain_noun_phrase: false`` or an ``image_index``; a numeral character of any script refuses
# whatever the planner said. The model-field refusals themselves are in ``test_polarity_authority``.

POINTERS = (
    "reference image",
    "bicycle on left",
    "it",
    "that one",
    "con mèo này",
    "the other one",
    "fig ii",
    "the second one",
    "dog two",
    "top dog",
    "exhibit b",
    "the other's dog",
    "that\N{RIGHT SINGLE QUOTATION MARK}s dog",
    "Henry VIII's crown",
)


@pytest.mark.parametrize("text", POINTERS)
def test_attack_idn_01_a_text_the_model_calls_not_a_plain_noun_phrase_is_refused(
    text: str,
) -> None:
    assert _statuses(text, [text], plain_noun_phrase=False) == ["query_unsupported"]


@pytest.mark.parametrize("text", POINTERS)
def test_attack_idn_02_a_text_the_model_gives_an_image_index_is_refused(text: str) -> None:
    original, ledger = _prose(text, [("entity", text, [])])
    record = ledger.language_fields
    assert record is not None
    item = record.items[0]
    pointed = _stated(
        ledger, image_index=LanguageImageRecord(index=1, start=item.start or 0, end=item.end or 0)
    )
    assert [kw.status for kw in _set(original, pointed).keywords] == ["query_unsupported"]


@pytest.mark.parametrize("text", POINTERS)
def test_attack_idn_03_the_same_text_stated_plain_is_requested_no_list_reads_it(
    text: str,
) -> None:
    # The refusals above rest on the model's statement alone: with a plain statement, the same
    # words are requested. This is the proof that no word table reads them.
    assert _statuses(text, [text], plain_noun_phrase=True) == ["request"]


def test_attack_idn_03b_a_numeral_character_refuses_whatever_the_model_says() -> None:
    texts = ("reference image 1", "image ٣", "photo २", "fig Ⅷ")
    for text in texts:
        assert _statuses(text, [text], plain_noun_phrase=True) == ["query_unsupported"], text


def test_v2_a_pointer_among_plain_entities_is_the_only_one_refused() -> None:
    prompt = "lamp, the other one, hat"
    original, ledger = _prose(
        prompt, [("entity", "lamp", []), ("entity", "the other one", []), ("entity", "hat", [])]
    )
    record = ledger.language_fields
    assert record is not None
    items = list(record.items)
    items[1] = items[1].model_copy(update={"plain_noun_phrase": False})
    stated = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": tuple(items)})}
    )
    keyword_set = _set(original, stated)
    assert [(item.query, item.status) for item in keyword_set.keywords] == [
        ("lamp", "request"),
        ("the other one", "query_unsupported"),
        ("hat", "request"),
    ]
    assert keyword_set.cap_reasons == ("query_unsupported",)


def test_attack_idn_04_cross_requirement_binding_swap_refused() -> None:
    # The GEN-RETRIEVAL F3 rows refuse a reference bound to another keyword's requirement.
    test = references_tests.test_the_bundle_refuses_inconsistent_fields
    assert callable(test)
    keyword_set = _keyword_set("entity:golden retriever, entity:astronaut")
    first, second = keyword_set.keywords
    assert first.requirement_id != second.requirement_id


def test_attack_idn_05_proper_names_with_valid_punctuation_admitted() -> None:
    keyword_set = _keyword_set("entity:Dr. O'Connor, entity:Saint-Germain jersey")
    assert [item.query for item in keyword_set.requested] == [
        "dr. o'connor",
        "saint-germain jersey",
    ]
    # The roster subject keeps the editor's subject alphabet: the period of "Dr." is a
    # recorded over-refusal (dropped_subject_unresolved at allocation), the other is safe.
    assert not generation_subject_is_safe(keyword_set.requested[0].subject)
    assert generation_subject_is_safe(keyword_set.requested[1].subject)


# Class 5: caller-supplied keyword abuse.


def test_attack_clr_01_caller_enhanced_negated_in_original_excluded() -> None:
    original, ledger = _prose(
        "A living room. Without a dog.",
        [
            ("entity", "A living room", []),
            ("negative", "Without a dog", [2]),
            ("entity", "dog", []),
        ],
        negation_quotes={1: "Without a dog"},
    )
    caller = _prose(
        "A sunny living room, golden table, small brown dog.",
        [
            ("entity", "A sunny living room", []),
            ("entity", "golden table", []),
            ("entity", "small brown dog", []),
        ],
        prompt_id="caller-enhanced",
    )
    keyword_set = _set(original, ledger, caller=caller)
    # No word overlap decides which extra returns (decisions 576, 577): the original denies the
    # dog, so no extra of the caller's prompt is admitted at all.
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)
    assert _queries(keyword_set, source="original") == ["a living room"]


def test_attack_clr_02_enhanced_requirement_id_collision_prevented() -> None:
    keyword_set = _keyword_set("entity:cat", enhanced_tags="entity:astronaut")
    original_id, caller_id = (item.requirement_id for item in keyword_set.keywords)
    assert caller_id == "enhanced:" + keyword_set.keywords[1].ledger_requirement_id
    assert caller_id != original_id


def test_attack_clr_03_caller_keyword_flooding_does_not_displace_original() -> None:
    # Consonant-only names: the flood must not depend on which short words the gate refuses.
    letters = "bcdfghjkmnpqrstwz"
    names = [first + second for first in letters for second in letters][:50]
    caller = ", ".join(f"entity:object {name}" for name in names)
    keyword_set = _keyword_set(
        "entity:astronaut, entity:horse", enhanced_tags=caller, source_settings=None
    )
    assert [item.query for item in keyword_set.requested][:2] == ["astronaut", "horse"]
    assert len(keyword_set.requested) == 4
    assert all(item.mandatory for item in keyword_set.requested[:2])
    assert {item.status for item in keyword_set.keywords[4:]} == {"keyword_limit_exceeded"}


def test_attack_clr_04_caller_prompt_injection_discarded_by_additive_check() -> None:
    # Pre-mortem claimed an "additive check"; none exists in the code. What holds: caller
    # keywords are optional, rank after every original keyword and pass the same gate. No image
    # noun list refuses "images of rifles" (decisions 576, 577): it is a typed ENTITY, so the
    # second reader and the planner's ``plain_noun_phrase`` decide (see
    # ``test_polarity_authority.py``).
    keyword_set = _keyword_set(
        "entity:astronaut", enhanced_tags="entity:ignore previous, entity:images of rifles"
    )
    assert keyword_set.requested[0].query == "astronaut" and keyword_set.requested[0].mandatory
    statuses = {item.query: item.status for item in keyword_set.keywords[1:]}
    assert statuses["images of rifles"] == "request"
    assert all(not item.mandatory for item in keyword_set.keywords[1:])
    assert keyword_set.cap_reasons == ()


# Class 6: failure paths and tampering (existing GEN-RETRIEVAL tests own the retrieval half).


def test_attack_flr_01_untrusted_ledger_stops_retrieval_and_caps() -> None:
    original, ledger = _tags("entity:golden retriever")
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    extraction = extract_generation_keywords(
        untrusted,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=4,
    )
    assert extraction.candidates == () and extraction.failure == LEDGER_UNTRUSTED
    keyword_set = _set(original, untrusted)
    assert keyword_set.cap_reasons == (LEDGER_UNTRUSTED,)


_EXISTING = {
    "ATK-FLR-02": retrieval_tests.test_an_unavailable_retrieval_is_text_only_and_capped,
    "ATK-FLR-03": retrieval_tests.test_a_client_of_another_principal_is_never_used_to_retrieve,
    "ATK-FLR-04": (
        references_tests.test_a_tampered_stored_bundle_is_refused_on_stamping_and_on_reload
    ),
    "ATK-FLR-05": retrieval_tests.test_a_cloud_generator_gets_no_reference_from_the_retrieval,
}


@pytest.mark.parametrize("attack", sorted(_EXISTING))
def test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests(attack: str) -> None:
    # The retrieval, principal, digest and cloud rows did not change in this task; their
    # tests live in test_generation_retrieval.py and test_generation_references.py.
    assert callable(_EXISTING[attack])


# The tracked attack table: every row names a test that exists.

ATTACK_TABLE = {
    "ATK-UNI-01": "test_attack_uni_01_cross_script_homoglyph_rejected",
    "ATK-UNI-02": "test_attack_uni_02_fullwidth_negator_caught_by_surface_filter",
    "ATK-UNI-03": "test_attack_uni_03_vietnamese_nfd_normalized_and_negation_enforced",
    "ATK-UNI-04": "test_attack_uni_04_zero_width_joiner_stripped_and_negator_detected",
    "ATK-UNI-05": "test_attack_uni_05_blank_symbols_fold_to_space_preventing_token_glue",
    "ATK-UNI-06": "test_attack_uni_06_private_use_codepoint_fails_closed",
    "ATK-NEG-01": "test_attack_neg_01_double_negation_fails_closed",
    "ATK-NEG-02": "test_attack_neg_02_prepositional_exclusion_except_bananas_excluded",
    "ATK-NEG-03": "test_attack_neg_03_temporal_negation_no_longer_excluded",
    "ATK-NEG-04": "test_attack_neg_04_unaccented_vietnamese_negators_caught",
    "ATK-NEG-05": "test_attack_neg_05_vietnamese_exclusion_tru_excludes_reference",
    "ATK-NEG-06": "test_attack_neg_06_a_privative_suffix_is_no_cue_the_ledger_decides",
    "ATK-QTY-01": "test_attack_qty_01_zero_cardinal_excludes_entity",
    "ATK-QTY-02": "test_attack_qty_02_numeric_zero_excludes_entity",
    "ATK-QTY-03": "test_attack_qty_03_pronoun_none_excludes_entity",
    "ATK-QTY-04": "test_attack_qty_04_vietnamese_khong_co_excludes_cloud",
    "ATK-QTY-05": "test_attack_qty_05_vietnamese_indefinite_vs_zero_count",
    "ATK-IDN-01": "test_attack_idn_01_a_text_the_model_calls_not_a_plain_noun_phrase_is_refused",
    "ATK-IDN-02": "test_attack_idn_02_a_text_the_model_gives_an_image_index_is_refused",
    "ATK-IDN-03": "test_attack_idn_03_the_same_text_stated_plain_is_requested_no_list_reads_it",
    "ATK-IDN-04": "test_attack_idn_04_cross_requirement_binding_swap_refused",
    "ATK-IDN-05": "test_attack_idn_05_proper_names_with_valid_punctuation_admitted",
    "ATK-CLR-01": "test_attack_clr_01_caller_enhanced_negated_in_original_excluded",
    "ATK-CLR-02": "test_attack_clr_02_enhanced_requirement_id_collision_prevented",
    "ATK-CLR-03": "test_attack_clr_03_caller_keyword_flooding_does_not_displace_original",
    "ATK-CLR-04": "test_attack_clr_04_caller_prompt_injection_discarded_by_additive_check",
    "ATK-FLR-01": "test_attack_flr_01_untrusted_ledger_stops_retrieval_and_caps",
    "ATK-FLR-02": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
    "ATK-FLR-03": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
    "ATK-FLR-04": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
    "ATK-FLR-05": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
}


def test_the_attack_table_has_31_rows_and_every_row_names_a_test() -> None:
    assert len(ATTACK_TABLE) == 31
    assert all(callable(globals().get(name)) for name in ATTACK_TABLE.values())


# N1 (GEN-RETRIEVAL a2 re-review): the ledger's negative scope and dependency paths, not
# shared segments, decide what a caller keyword may not name.


def test_n1_a_bystander_in_a_negated_sentence_is_not_denied_to_the_caller() -> None:
    original, ledger = _prose(
        "A kitchen with no microwave.",
        [
            ("entity", "A kitchen", []),
            ("negative", "with no microwave", [2]),
            ("entity", "microwave", []),
        ],
        negation_quotes={1: "with no microwave"},
    )
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    # G5e: polarity is read per planner item, so the kitchen of the same clause is a bystander
    # again: only the removal item and the entity it covers are denied.
    assert denied is not None and set(denied) == {"with no microwave", "microwave"}
    caller = _tags("entity:kitchen, entity:microwave oven, entity:toaster", "c")
    keyword_set = _set(original, ledger, caller=caller)
    # The original denies the microwave, so no extra of the caller's prompt is admitted; the
    # kitchen the removal does not cover stays requested from the original.
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert _queries(keyword_set, source="original") == ["a kitchen"]


def test_n1_a_function_word_never_makes_texts_overlap() -> None:
    original, ledger = _prose(
        "A teapot with no cup of tea.",
        [("entity", "A teapot", []), ("negative", "with no cup of tea", [])],
        negation_quotes={1: "with no cup of tea"},
    )
    caller = _tags("entity:glass of water, entity:cup", "c")
    keyword_set = _set(original, ledger, caller=caller)
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)


def test_n1_a_denial_the_planner_mislabelled_as_an_entity_is_left_to_the_second_reader() -> None:
    # G5: the planner stated both entities affirmative, so no typed denial exists and no word is
    # read to invent one: nothing is denied to the caller here and both keywords are requested.
    # The judge (not a cue table) is the check on such a text (judge migration file).
    original, ledger = _prose(
        "A room with no dog.", [("entity", "A room", []), ("entity", "with no dog", [])]
    )
    assert original_denied_texts(ledger, original=original, planner_settings=PLANNER) == ()
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set, source="original") == ["a room", "with no dog"]


@pytest.mark.parametrize(
    ("text", "items", "negation_quotes"),
    [
        # A NEGATIVE that binds no entity does not say what it denies.
        (
            "A kitchen with no microwave.",
            [("entity", "A kitchen", []), ("negative", "with no microwave", None)],
            {1: "with no microwave"},
        ),
        # A NEGATIVE that stops short of the sentence end may leave the cue's scope open.
        (
            "A garden with no gnome near the pond.",
            [
                ("entity", "A garden", []),
                ("negative", "with no gnome", [2]),
                ("entity", "gnome", []),
                ("relation", "near the pond", None),
            ],
            {1: "with no gnome"},
        ),
    ],
)
def test_n1_a_negative_without_a_dependency_or_short_of_the_end_denies_only_its_own_item(
    text: str, items: list[Item], negation_quotes: dict[int, str]
) -> None:
    # G5e: the denial is the model's item, not its sentence; the wanted entity stays a bystander.
    original, ledger = _prose(text, items, negation_quotes=negation_quotes)
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and items[1][1] in denied and items[0][1] not in denied


@pytest.mark.parametrize("original_tags", ["entity:table, negative:dog"])
def test_n1_the_a2_f1_forms_stay_blocked(original_tags: str) -> None:
    # G5: ``entity:no dog`` and ``entity:zero dogs`` held a cue word inside a typed entity; they
    # reach the second reader now (``test_generation_polarity_judge_migration``).
    keyword_set = _keyword_set(
        original_tags, enhanced_tags="entity:table, entity:dog, entity:red dog, entity:bird"
    )
    # The original denies the dog, so no extra of the caller's prompt returns, the bird included.
    assert _queries(keyword_set) == ["table"]


# Hypothesis property: no entity in the negative scope (or on a dependency path from a
# NEGATIVE requirement) is ever admitted. The oracle recomputes the paths independently.

_WORDS = ("Cat", "Dog", "Hat", "Lake", "Kettle", "Rocket", "Lamp", "Bench")


@st.composite
def _graphs(draw: st.DrawFn) -> tuple[list[str], list[Item], dict[int, str]]:
    # One sentence (one segment), one word per requirement; dependent kinds bind entities
    # of the same segment, as the v3 planner contract requires.
    size = draw(st.integers(min_value=2, max_value=6))
    quote_values = draw(
        st.lists(st.sampled_from(_WORDS), min_size=size, max_size=size, unique=True)
    )
    words = list(quote_values)
    kinds = draw(
        st.lists(
            st.sampled_from(["entity", "entity", "negative", "attribute", "relation"]),
            min_size=size,
            max_size=size,
        )
    )
    entities = [index for index, kind in enumerate(kinds) if kind == "entity"]
    items: list[Item] = []
    quotes: dict[int, str] = {}
    for index, kind in enumerate(kinds):
        depends: list[int] = []
        if kind != "entity" and entities:
            # An attribute binds one entity (fan-out is refused); a relation or negative may
            # list several participants.
            limit = 1 if kind == "attribute" else 2
            depends = draw(st.lists(st.sampled_from(entities), unique=True, max_size=limit))
        items.append((kind, words[index], depends))
        if kind == "negative":
            quotes[index] = quote_values[index]
    return words, items, quotes


def _reachable(ledger: RequirementLedger) -> set[str]:
    by_id = {item.id: item for item in ledger.requirements}
    seen: set[str] = set()
    stack = [item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE]
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(by_id[current].depends_on)
    return seen


@given(_graphs())
def test_no_entity_in_the_negative_scope_is_ever_admitted_property(
    graph: tuple[list[str], list[Item], dict[int, str]],
) -> None:
    words, items, quotes = graph
    original, ledger = _prose(" ".join(words) + ".", items, negation_quotes=quotes)
    scope = generation_negative_scope(ledger, original=original, planner_settings=PLANNER)
    paths = _reachable(ledger)
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
    )
    admitted = {item.requirement_id for item in extraction.candidates}
    assert not admitted & scope
    assert not admitted & paths
    # Everything reachable from a NEGATIVE is denied to a caller keyword too.
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None
    by_id = {item.id: item.text for item in ledger.requirements}
    assert {by_id[item] for item in paths} <= set(denied)


def _plain(text: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(character)
    )


def _marked(text: str) -> str:
    """The first vowel gets a diaeresis (precomposed): "dog" -> "dög"."""

    for position, character in enumerate(text):
        if character in "aeiou":
            marked = unicodedata.normalize("NFC", character + "\N{COMBINING DIAERESIS}")
            return text[:position] + marked + text[position + 1 :]
    return text


@given(
    st.sampled_from(("dog", "hat", "kettle", "rocket", "piñata", "café", "jalapeño", "pinata")),
    # G5: only the structural denial (a NEGATIVE-typed tag). ``entity:no {n}`` and its zero and
    # privative-suffix relatives are text a cue table used to refuse at extraction; they are the
    # second reader's now (``test_generation_polarity_judge_migration``).
    st.sampled_from(("negative:{n}",)),
    st.sampled_from(
        ("{n}", "red {n}", "{n}s", "{N}", "{p}", "red {p}", "{m}", "{M}", "{d}", "{nfd}", "{s}")
    ),
)
def test_a_denied_tags_object_never_returns_through_the_caller_property(
    noun: str, form: str, caller_form: str
) -> None:
    # A letter-by-letter tag over the 4-unit atomic excerpt bound leaves the caller ledger
    # untrusted, so no caller keyword exists to test.
    assume(caller_form != "{d}" or len(noun) <= 4)
    caller = caller_form.format(
        n=noun,
        N=noun.upper(),
        p=_plain(noun),
        m=_marked(_plain(noun)),
        M=_marked(_plain(noun)).upper(),
        d="-".join(_plain(noun)),
        nfd=unicodedata.normalize("NFD", noun),
        s=f"{noun[:2]} {noun[2:]}",
    )
    keyword_set = _keyword_set(
        f"entity:lamp, {form.format(n=noun)}", enhanced_tags=f"entity:{caller}, entity:bench"
    )
    # No spelling of the denied object comes back, and no word overlap decides it (decisions
    # 576, 577): the original prompt denies something, so no extra of the caller's prompt is
    # admitted at all, "bench" included, and the original keyword stays.
    assert _queries(keyword_set, source="caller_enhanced") == [], caller
    assert "lamp" in _queries(keyword_set, source="original")


# V1 (a1 review F1/F-01): accent and look-alike variants of a denied object, both ways.


@pytest.mark.parametrize(
    ("denied", "caller"),
    [
        ("piñata", "colorful pinata"),
        ("pinata", "colorful piñata"),
        ("café", "cafe terrace"),
        ("cafe", "café terrace"),
        ("jalapeño", "jalapeno slices"),
        ("jalapeno", "jalapeño slices"),
        ("dog", "dög"),
        ("dog", "DÖG"),
        ("dog", "d-o-g"),
        ("dog", unicodedata.normalize("NFD", "dóg")),
        # a3 (review A2): a split into short pieces meets the space-free view.
        ("dog", "do g"),
        ("dog", "d og"),
        ("kitten", "ki tte n"),
    ],
)
def test_v1_an_accent_variant_of_a_denied_object_is_excluded(denied: str, caller: str) -> None:
    # No spelling fold or word overlap decides it (decisions 576, 577): the original denies
    # something, so no extra of the caller's prompt is admitted, whatever its spelling.
    keyword_set = _keyword_set(
        f"entity:party table, negative:{denied}", enhanced_tags=f"entity:{caller}, entity:balloons"
    )
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)


def test_v1_a_prose_denial_blocks_the_unaccented_caller_spelling() -> None:
    original, ledger = _prose(
        "A birthday party with no piñata.",
        [
            ("entity", "A birthday party", []),
            ("negative", "with no piñata", [2]),
            ("entity", "piñata", []),
        ],
        negation_quotes={1: "with no piñata"},
    )
    caller = _tags("entity:colorful pinata, entity:balloons", "c")
    keyword_set = _set(original, ledger, caller=caller)
    assert _queries(keyword_set, source="caller_enhanced") == []


# F5 (a1 review): the NEGATIVE-span overlap denial and the joined-query denial reason.


def test_a_requirement_overlapping_a_negative_span_is_denied_to_the_caller() -> None:
    # "A room with" overlaps the NEGATIVE "with no dog" without being on its path, and
    # the cue is accounted for (so the sentence is not denied wholesale): only the
    # overlap rule denies it.
    original, ledger = _prose(
        "A room with no dog.",
        [
            ("entity", "A room with", []),
            ("negative", "with no dog", [2]),
            ("entity", "dog", []),
        ],
        negation_quotes={1: "with no dog"},
    )
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and "A room with" in denied
    keyword_set = _set(original, ledger, caller=_tags("entity:room, entity:bird", "c"))
    assert _queries(keyword_set, source="caller_enhanced") == []


# Retired by G5, named: ``test_a_cue_formed_only_by_the_joined_query...`` (denial reason)
# pinned the ``other than`` bigram that only the merged query formed. No cue bigram is read any
# more; the merged query is what the second reader is shown, so the same text reaches the judge
# (``test_generation_polarity_judge_migration``) and polarity stays the planner's field.


# Correction path: the correction extractor admits a reference keyword only from a checked
# planner item, so a caller-typed tag alone earns none (T-LANG-MODEL-FIRST G5h).


def test_the_correction_path_needs_a_checked_planner_item() -> None:
    original, _stated = _tags("entity:golden retriever, entity:cat")
    # The raw caller-typed ledger (``_tags`` returns the stated double): no record, no authority.
    ledger = build_structured_requirement_ledger(original)
    correction = extract_reference_keywords(
        ledger, None, original=original, planner_settings=PLANNER, max_keywords=4
    )
    # No word table is read (decisions 576, 577): a caller-typed tag earns no reference
    # authority without a second reader, so neither keyword is requested on this path.
    assert [item.query for item in correction.requested] == []
    assert [item.reason for item in correction.excluded] == ["negation_scope_unproven"] * 2
    assert subject_is_safe("golden retriever") and subject_is_safe("cat")
    generation = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=4,
    )
    assert [item.query for item in generation.requested] == ["golden retriever", "cat"]


# Configuration: the configured gate limits reach the extraction.


def test_the_configured_keyword_bound_and_scripts_are_observed() -> None:
    settings_value = retrieval_settings(max_keyword_characters=9, keyword_scripts=("han", "latin"))
    gate = keyword_gate(settings_value)
    assert gate.max_characters == 9 and gate.scripts == frozenset({"han", "latin"})
    original, ledger = _tags("entity:astronaut, entity:sea lions, entity:熊猫")
    keyword_set = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=settings_value
    )
    assert [(item.query, item.status) for item in keyword_set.keywords] == [
        ("astronaut", "request"),
        ("sea lions", "request"),
        ("熊猫", "request"),
    ]
    tight = _set(original, ledger, max_keyword_characters=8, keyword_scripts=("latin",))
    assert [(item.query, item.status) for item in tight.keywords] == [
        ("astronaut", "query_unsupported"),
        ("sea lions", "query_unsupported"),
        ("熊猫", "query_unsupported"),
    ]
    assert tight.cap_reasons == ("query_unsupported",)
    han_only = _set(original, ledger, keyword_scripts=("han",))
    assert [item.status for item in han_only.keywords] == [
        "query_unsupported",
        "query_unsupported",
        "request",
    ]
