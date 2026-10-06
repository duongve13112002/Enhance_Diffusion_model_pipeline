"""R3-A3 keyword extraction from the trusted ledger (invariant I2; ATK-NEG-01/02/03/06).

Ledgers are real: structured tag ledgers, or reviewed planner ledgers built by the
existing reviewed-ledger test helper. Plans are structural doubles holding only edits.
"""

from __future__ import annotations

import pytest
from auto_reference_doubles import plan_double
from hypothesis import given
from hypothesis import strategies as st

import image_correction.auto_reference_keywords as keywords_module
from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_keywords import extract_reference_keywords
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope, _settings

SETTINGS = _settings()


def _tags(text: str) -> tuple[PromptEnvelope, RequirementLedger]:
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    return original, build_structured_requirement_ledger(original, max_atomic_excerpt_units=4)


def _extract(original, ledger, plan=None, *, max_keywords=8):  # type: ignore[no-untyped-def]
    return extract_reference_keywords(
        ledger,
        plan_double({}) if plan is None else plan,
        original=original,
        planner_settings=SETTINGS,
        max_keywords=max_keywords,
    )


def test_one_keyword_per_affirmative_entity_in_ledger_order() -> None:
    original, ledger = _tags("entity:cat, entity:police officer, scene:park")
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
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "hat"},
            {"segment": 0, "kind": "attribute", "excerpt": "Red", "depends_on": [0]},
        ],
    )
    result = _extract(original, ledger)
    assert [(item.query, item.status) for item in result.candidates] == [("red hat", "request")]


def test_enhanced_prompt_never_creates_a_keyword_d6() -> None:
    original, _ledger = _tags("entity:cat")
    enhanced = build_prompt_envelope(
        prompt_id="enhanced-prompt",
        role=PromptRole.ENHANCED,
        raw_content="entity:cat, entity:golden crown",
        declared_format=PromptFormat.TAGS,
    )
    with_enhanced = build_structured_requirement_ledger(
        original, enhanced, max_atomic_excerpt_units=4
    )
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
def test_a_negated_entity_never_yields_a_keyword_neg_01(tag: str) -> None:
    original, ledger = _tags(f"entity:cat, {tag}")
    result = _extract(original, ledger)
    assert result.failure is None
    assert [item.query for item in result.candidates] == ["cat"]
    assert [item.reason for item in result.excluded] == ["negated"]


@pytest.mark.parametrize(
    "tag", ["entity:lacking hat", "entity:hat except brim", "entity:cannot dog"]
)
def test_unsupported_denial_refuses_every_keyword_neg_06(tag: str) -> None:
    original, ledger = _tags(f"entity:cat, {tag}")
    result = _extract(original, ledger)
    assert result.failure == "negation_scope_unproven"
    assert result.candidates == () and result.excluded == ()


def test_negative_requirement_taints_its_target_and_segment_neg_01() -> None:
    original = _envelope("Hat. No dog.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "Hat"},
            {"segment": 1, "kind": "negative", "excerpt": "No dog", "depends_on": [2]},
            {"segment": 1, "kind": "entity", "excerpt": "dog"},
        ],
    )
    result = _extract(original, ledger)
    assert [item.query for item in result.candidates] == ["hat"]
    assert [item.reason for item in result.excluded] == ["negated"]


def test_a_removed_entity_never_yields_a_keyword_neg_02() -> None:
    original, ledger = _tags("entity:cat, entity:dog")
    dog = ledger.requirements[1].id
    plan = plan_double({}, [("edit-1", EditOperationKind.REMOVE, [dog])])
    result = _extract(original, ledger, plan)
    assert [item.query for item in result.candidates] == ["cat"]
    assert [(item.requirement_id, item.reason) for item in result.excluded] == [(dog, "removed")]


def test_a_trusted_count_of_at_least_one_keeps_the_keyword_neg_03() -> None:
    # One keyword per entity whatever its count: the reference count never encodes
    # the semantic count (the A1 compiler states multiplicity in text).
    original = _envelope("Two cats.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cats"},
            {"segment": 0, "kind": "count", "excerpt": "Two cats", "depends_on": [0]},
        ],
    )
    assert [item.query for item in _extract(original, ledger).candidates] == ["cats"]


@pytest.mark.parametrize("text", ["0 cats.", "Several cats."])
def test_an_unproven_count_yields_no_keyword(text: str) -> None:
    original = _envelope(text)
    count = text[:-1]
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cats"},
            {"segment": 0, "kind": "count", "excerpt": count, "depends_on": [0]},
        ],
    )
    result = _extract(original, ledger)
    assert result.candidates == ()
    assert [item.reason for item in result.excluded] == ["count_unproven"]


def test_a_zero_count_yields_no_keyword(monkeypatch: pytest.MonkeyPatch) -> None:
    # A trusted zero cannot be spelled through the reviewed builder without a cue word
    # ("zero", "no" taint the segment first); the exclusion is pinned on the counter.
    original = _envelope("Two cats.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cats"},
            {"segment": 0, "kind": "count", "excerpt": "Two cats", "depends_on": [0]},
        ],
    )
    monkeypatch.setattr(keywords_module, "trusted_count", lambda *_args, **_kwargs: 0)
    result = _extract(original, ledger)
    assert result.candidates == ()
    assert [item.reason for item in result.excluded] == ["count_zero"]


def test_mixed_script_query_is_recorded_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    # The reviewed recognition view already refuses this prompt as a whole (fail closed).
    original, ledger = _tags("entity:cat, entity:red шляпа")
    assert _extract(original, ledger).failure == "negation_scope_unproven"
    # Past that view, a query the knowledge contract would refuse is recorded, not sent.
    original, ledger = _tags("entity:cat, entity:hat")
    monkeypatch.setattr(
        keywords_module,
        "letter_script_families",
        lambda query: frozenset({"latin", "cyrillic"} if query == "hat" else {"latin"}),
    )
    result = _extract(original, ledger)
    assert [(item.keyword_id, item.status) for item in result.candidates] == [
        ("K1", "request"),
        ("K2", "query_unsupported"),
    ]
    assert result.requested == result.candidates[:1]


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


def test_untrusted_ledger_offsets_make_the_scope_unproven(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction.reviewed_ledger import ReviewedLedgerError

    original, ledger = _tags("entity:cat")

    def refuse(*_args: object, **_kwargs: object) -> frozenset[str]:
        raise ReviewedLedgerError("ledger_source_offsets_missing")

    monkeypatch.setattr(keywords_module, "reviewed_negative_scope", refuse)
    result = _extract(original, ledger)
    assert result.failure == "negation_scope_unproven" and result.candidates == ()
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED


_NOUNS = ("cat", "hat", "police officer", "red scarf", "mug", "áo dài")
_CUES = (
    "no",
    "not",
    "without",
    "never",
    "none",
    "free of",
    "isn't",
    "dont",
    "không",
    "chưa",
    "没有",
    "不",
    "zero",
    "removed",
    "remove",
    "nothing",
    "lacking",
    "except",
    "missing",
)


@given(
    entries=st.lists(
        st.tuples(st.sampled_from(_NOUNS), st.one_of(st.none(), st.sampled_from(_CUES))),
        min_size=1,
        max_size=5,
    ),
    cue_after=st.booleans(),
)
def test_negation_never_yields_a_keyword_property(
    entries: list[tuple[str, str | None]], cue_after: bool
) -> None:
    tags = []
    for noun, cue in entries:
        if cue is None:
            tags.append(f"entity:{noun}")
        elif cue_after and cue.isascii() and " " not in cue:
            tags.append(f"entity:{noun} {cue}")
        else:
            tags.append(f"entity:{cue} {noun}")
    original, ledger = _tags(", ".join(tags))
    if not ledger.requirements:
        return
    result = _extract(original, ledger)
    by_id = {item.id: item for item in ledger.requirements}
    for candidate in result.candidates:
        text = by_id[candidate.requirement_id].text
        assert not any(cue in text for cue in _CUES if cue is not None), text
    if result.failure is not None:
        assert result.candidates == ()
    else:
        affirmative = [
            item.id
            for item in ledger.requirements
            if item.kind.value == "entity" and not any(cue in item.text for cue in _CUES)
        ]
        assert [item.requirement_id for item in result.candidates] == affirmative
