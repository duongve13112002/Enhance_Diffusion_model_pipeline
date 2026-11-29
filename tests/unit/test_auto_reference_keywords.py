"""R3-A3 keyword extraction from the trusted ledger (invariant I2; ATK-NEG-01/02/03/06).

Ledgers are real: structured tag ledgers, or reviewed planner ledgers built by the
existing reviewed-ledger test helper. Plans are structural doubles holding only edits.
"""

from __future__ import annotations

from collections.abc import Collection

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.auto_reference_keywords as keywords_module
from image_correction.audit_plan import AuditPlan, EditOperationKind
from image_correction.auto_reference_keywords import KeywordExtraction, extract_reference_keywords
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    RequirementKind,
    RequirementLedger,
)
from tests.support.generation_polarity import required_planner, stated_ledger
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.unit.auto_reference_doubles import plan_double
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope, _settings

SETTINGS = required_planner(_settings())


def _tags(
    text: str, negative_indices: Collection[int] = ()
) -> tuple[PromptEnvelope, RequirementLedger]:
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    # Labelled double: a caller-typed tags ledger earns no reference keyword (decisions 576, 589),
    # so the fixture declares negative items by structural position, independently of prose.
    ledger = annotated_model_ledger(original)
    return original, stated_ledger(
        ledger, negative_ids=tuple(ledger.requirements[index].id for index in negative_indices)
    )


def _stated_build(
    original: PromptEnvelope, items: list[dict[str, object]], *, negative_indices=()
) -> RequirementLedger:
    """A reviewed-style ledger carrying the checked item record a served planner would state."""

    ledger = _build(original, items)
    entities = tuple(entry for entry in ledger.requirements if entry.kind is RequirementKind.ENTITY)
    return stated_ledger(
        ledger, negative_ids=tuple(entities[index].id for index in negative_indices)
    )


def _extract(
    original: PromptEnvelope,
    ledger: RequirementLedger,
    plan: AuditPlan | None = None,
    *,
    max_keywords: int = 8,
    frozen_requirement_ids: frozenset[str] | None = None,
) -> KeywordExtraction:
    return extract_reference_keywords(
        ledger,
        plan_double({}) if plan is None else plan,
        original=original,
        planner_settings=SETTINGS,
        max_keywords=max_keywords,
        frozen_requirement_ids=frozen_requirement_ids,
    )


def test_one_keyword_per_affirmative_entity_in_ledger_order() -> None:
    original, ledger = _tags("entity:cat, entity:police officer, global:park")
    result = _extract(original, ledger)
    assert result.failure is None
    assert [(item.keyword_id, item.query, item.status) for item in result.candidates] == [
        ("K1", "cat", "request"),
        ("K2", "police officer", "request"),
    ]
    entity_ids = [item.id for item in ledger.requirements if item.kind.value == "entity"]
    assert [item.requirement_id for item in result.candidates] == entity_ids
    assert result.excluded == ()


def test_query_is_the_entity_span_plus_its_attribute_spans() -> None:
    original = _envelope("Red hat.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "hat"},
            {"segment": 0, "kind": "attribute", "excerpt": "Red", "depends_on": [0]},
        ],
    )
    result = _extract(original, ledger)
    assert [(item.query, item.status) for item in result.candidates] == [("Red hat", "request")]


def test_enhanced_prompt_never_creates_a_keyword_d6() -> None:
    original, _ledger = _tags("entity:cat")
    enhanced = build_prompt_envelope(
        prompt_id="enhanced-prompt",
        role=PromptRole.ENHANCED,
        raw_content="entity:cat, entity:golden crown",
        declared_format=PromptFormat.TAGS,
    )
    with_enhanced = stated_ledger(annotated_model_ledger(original, enhanced))
    result = _extract(original, with_enhanced)
    assert [item.query for item in result.candidates] == ["cat"]


@pytest.mark.parametrize(
    "tag",
    [
        "entity:no dog",
        "entity:not a dog",
        "entity:dog-free hat",
        "entity:hatless head",
        "entity:without dog",
        "entity:không có chó",
        "entity:没有狗",
        "entity:remove the dog",
        "entity:zero dogs",
        "entity:nothing",
    ],
)
def test_a_denied_entity_without_a_typed_negative_never_yields_a_keyword_neg_01(tag: str) -> None:
    # Migrated by G1 and G5m (decisions 576, 591): no code reads denial words, so a tag whose
    # words deny the thing is excluded only because the checked planner item states it negative
    # (the double below). Not "negated" (no NEGATIVE requirement), so it is unproven, never a
    # keyword, and the job is capped; the other keyword is kept.
    original, ledger = _tags(f"entity:cat, {tag}", negative_indices=(1,))
    result = _extract(original, ledger)
    assert result.failure is None
    assert [item.query for item in result.candidates] == ["cat"]
    assert [item.reason for item in result.excluded] == ["negated"]


# Retired by G1, named: ``test_unsupported_denial_refuses_every_keyword_neg_06`` pinned the word
# lexicon's "unsupported denial" refusal of the whole job (lacking, except, cannot). Its cases
# moved into the list above (they exclude their keyword and cap the job); a whole-job refusal
# now comes only from a refused field shape (``test_reviewed_ledger_authority``).
@pytest.mark.parametrize(
    "tag", ["entity:lacking hat", "entity:hat except brim", "entity:cannot dog"]
)
def test_a_denial_form_without_a_typed_negative_excludes_only_its_keyword_neg_06(
    tag: str,
) -> None:
    original, ledger = _tags(f"entity:cat, {tag}", negative_indices=(1,))
    result = _extract(original, ledger)
    assert [item.query for item in result.candidates] == ["cat"]
    assert [item.reason for item in result.excluded] == ["negated"]


@pytest.mark.parametrize(
    "prompt,first,noun,denial",
    [
        ("Cat. No dog.", "Cat", "dog", "No dog"),
        ("Mèo. Không có chó.", "Mèo", "chó", "Không có chó"),
        ("猫。没有狗。", "猫", "狗", "没有狗"),
        ("Kedi. Köpek olmadan.", "Kedi", "Köpek", "Köpek olmadan"),
        ("Кошка. Без собаки.", "Кошка", "собаки", "Без собаки"),
    ],
)
def test_declared_negative_entity_is_excluded_in_any_language(prompt, first, noun, denial):
    original = _envelope(prompt)
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": first},
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": denial,
                "depends_on": [2],
                "negative_target": 2,
            },
            {"segment": 1, "kind": "entity", "excerpt": noun},
        ],
        negative_indices=(1,),
    )
    result = _extract(original, ledger)
    assert [item.query for item in result.candidates] == [first]
    assert [item.reason for item in result.excluded] == ["negated"]


def test_negative_dependency_never_changes_affirmative_model_entity():
    original = _envelope("Hat. Dog, not barking.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Hat"},
            {"segment": 1, "kind": "entity", "excerpt": "Dog"},
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": "not barking",
                "depends_on": [1],
                "negative_target": "predicate",
            },
        ],
    )
    result = _extract(original, ledger)
    assert [item.query for item in result.candidates] == ["Hat", "Dog"]
    assert result.excluded == ()


@pytest.mark.parametrize("allow_frozen", [False, True])
def test_a_removed_entity_never_yields_a_keyword_neg_02(allow_frozen: bool) -> None:
    original, ledger = _tags("entity:cat, entity:dog")
    dog = ledger.requirements[1].id
    plan = plan_double({}, [("edit-1", EditOperationKind.REMOVE, [dog])])
    result = _extract(
        original,
        ledger,
        plan,
        frozen_requirement_ids=frozenset({dog}) if allow_frozen else None,
    )
    assert [item.query for item in result.candidates] == ["cat"]
    assert [(item.requirement_id, item.reason) for item in result.excluded] == [(dog, "removed")]


def test_a_trusted_count_of_at_least_one_keeps_the_keyword_neg_03() -> None:
    # One keyword per entity whatever its count: the reference count never encodes
    # the semantic count (the A1 compiler states multiplicity in text).
    original = _envelope("Two cats.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cats"},
            {"segment": 0, "kind": "count", "excerpt": "Two cats", "depends_on": [0]},
        ],
    )
    assert [item.query for item in _extract(original, ledger).candidates] == ["cats"]


@pytest.mark.parametrize("allow_frozen", [False, True])
def test_a_zero_count_yields_no_keyword(
    monkeypatch: pytest.MonkeyPatch, allow_frozen: bool
) -> None:
    # A carried zero cannot be spelled through the reviewed builder without a cue word
    # ("zero", "no" taint the segment first); the exclusion is pinned on the carried reading.
    original = _envelope("Two cats.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cats"},
            {"segment": 0, "kind": "count", "excerpt": "Two cats", "depends_on": [0]},
        ],
    )
    count_id = next(item.id for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    carried = {count_id: CountReading("total", 0, None, "item", True)}
    monkeypatch.setattr(keywords_module, "ledger_count_readings", lambda _ledger: carried)
    result = _extract(
        original,
        ledger,
        frozen_requirement_ids=frozenset({ledger.requirements[0].id}) if allow_frozen else None,
    )
    assert result.candidates == ()
    assert [item.reason for item in result.excluded] == ["count_zero"]


def test_a_nonzero_or_missing_carried_count_never_excludes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Allowlist: a carried non-zero total and a count without a reading both keep the keyword.
    original = _envelope("Two cats.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cats"},
            {"segment": 0, "kind": "count", "excerpt": "Two cats", "depends_on": [0]},
        ],
    )
    count_id = next(item.id for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    two = {count_id: CountReading("total", 2, None, "item", True)}
    monkeypatch.setattr(keywords_module, "ledger_count_readings", lambda _ledger: two)
    assert _extract(original, ledger).excluded == ()
    monkeypatch.setattr(keywords_module, "ledger_count_readings", lambda _ledger: {})
    assert _extract(original, ledger).excluded == ()


def test_mixed_script_model_query_is_preserved_and_requested():
    original, ledger = _tags("entity:cat, entity:red шляпа")
    result = _extract(original, ledger)
    assert [(item.query, item.status) for item in result.candidates] == [
        ("cat", "request"),
        ("red шляпа", "request"),
    ]
    assert result.excluded == ()


def test_keywords_over_the_bound_are_recorded_not_dropped() -> None:
    original, ledger = _tags("entity:cat, entity:dog, entity:hat")
    result = _extract(original, ledger, max_keywords=2)
    assert [item.status for item in result.candidates] == [
        "request",
        "request",
        "keyword_limit_exceeded",
    ]
    with pytest.raises(ValueError, match="positive integer"):
        _extract(original, ledger, max_keywords=0)


def test_untrusted_ledger_offsets_make_the_scope_unproven():
    original, ledger = _tags("entity:cat")
    (item,) = ledger.requirements
    broken = item.model_copy(
        update={"source": item.source.model_copy(update={"start": None, "end": None})}
    )
    ledger = ledger.model_copy(update={"requirements": (broken,)})
    result = _extract(original, ledger)
    # C11 e2: the unbound requirement is unproven by itself (excluded), not the whole request.
    assert result.failure is None and result.candidates == ()
    assert [(item.requirement_id, item.reason) for item in result.excluded] == [
        (broken.id, "negation_scope_unproven")
    ]
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED


def test_stated_attributes_and_facets_come_from_trusted_attribute_dependents_t2() -> None:
    original = _envelope("Red hat. Officer, rank: sergeant.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "hat"},
            {"segment": 0, "kind": "attribute", "excerpt": "Red", "depends_on": [0]},
            {"segment": 1, "kind": "entity", "excerpt": "Officer"},
            {"segment": 1, "kind": "attribute", "excerpt": "rank: sergeant", "depends_on": [2]},
        ],
    )
    result = _extract(original, ledger)
    assert result.failure is None and result.excluded == ()
    hat, officer = result.candidates
    assert (hat.query, hat.stated_attributes, hat.facets) == ("Red hat", ("Red",), ())
    # "rank" is an A2 facet name, so the attribute is also sent as that facet; every
    # other facet name stays unconstrained (decision 157 Q1).
    assert officer.stated_attributes == ("rank: sergeant",)
    assert officer.facets == ()


def test_two_values_for_one_stated_facet_make_the_query_unsupported_t2() -> None:
    original = _envelope("Officer, rank: sergeant, rank: captain.")
    ledger = _stated_build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Officer"},
            {"segment": 0, "kind": "attribute", "excerpt": "rank: sergeant", "depends_on": [0]},
            {"segment": 0, "kind": "attribute", "excerpt": "rank: captain", "depends_on": [0]},
        ],
    )
    result = _extract(original, ledger)
    assert [(item.status, item.facets) for item in result.candidates] == [("request", ())]


@pytest.mark.parametrize(
    "tag",
    [
        "entity:Hut ohne Federn",
        "entity:sombrero sin plumas",
        "entity:cappello senza piume",
        "entity:chap\xe9u sem penas",
        "entity:hoed zonder veren",
        "entity:topi tanpa bulu",
        "entity:pălărie fără pene",
    ],
)
def test_an_unproven_clause_excludes_only_its_keyword_and_caps_t4(tag: str) -> None:
    from image_correction.auto_reference_evidence import (
        cap_reasons_for,
    )

    original, ledger = _tags(f"entity:cat, {tag}", negative_indices=(1,))
    result = _extract(original, ledger)
    assert result.failure is None
    assert [item.query for item in result.candidates] == ["cat"]
    assert [item.reason for item in result.excluded] == ["negated"]
    # The exclusion alone caps the job: no keyword outcome records it.
    assert cap_reasons_for((), retrieval_failure=None, excluded=result.excluded) == ()


# Retired by G1, named: the whole-job test "a cue the reviewed ledger already knows" (t4)
# pinned that the reviewed ledger's word lexicon refused "chapeau sans plumes" for the whole
# job. That lexicon is deleted; the same text now behaves like the other denial forms above (its
# keyword is excluded as unproven and the job is capped), and the failure-closed whole-job
# path stays pinned by ``test_untrusted_ledger_offsets_make_the_scope_unproven``.
def test_a_french_denial_form_is_excluded_as_unproven_and_caps_the_job_t4() -> None:
    from image_correction.auto_reference_evidence import (
        cap_reasons_for,
    )

    original, ledger = _tags("entity:cat, entity:chapeau sans plumes", negative_indices=(1,))
    result = _extract(original, ledger)
    assert [item.query for item in result.candidates] == ["cat"]
    assert [item.reason for item in result.excluded] == ["negated"]
    assert cap_reasons_for((), retrieval_failure=None, excluded=result.excluded) == ()


def test_vietnamese_entities_are_proven_and_requested_t4() -> None:
    original, ledger = _tags("entity:\xe1o d\xe0i, entity:con g\xe0, entity:n\xf3n l\xe1")
    result = _extract(original, ledger)
    assert result.failure is None and result.excluded == ()
    assert [item.status for item in result.candidates] == ["request"] * 3


@given(
    text=st.text(alphabet=st.characters(categories=("L", "N")), min_size=1, max_size=20),
    denied=st.booleans(),
)
def test_keyword_scope_follows_model_boolean_independently_of_unicode_spelling(text, denied):
    import unicodedata

    original = _envelope(text)
    ledger = _stated_build(
        original,
        [{"segment": 0, "kind": "entity", "excerpt": text}],
        negative_indices=(0,) if denied else (),
    )
    result = _extract(original, ledger)
    assert result.failure is None
    assert [item.query for item in result.candidates] == (
        [] if denied else [unicodedata.normalize("NFC", text)]
    )
    assert [item.reason for item in result.excluded] == (["negated"] if denied else [])
