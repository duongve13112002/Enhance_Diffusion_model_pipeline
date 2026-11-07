"""The planner sees the whole key path; polarity under a key comes from the model (G5k).

Invariants: (1) a segment under any undeclared ancestor key, declared or not, is sent to the planner
with its full key path (verbatim keys, never cut); only a segment whose whole path is declared stays
unsent; (2) a structured prompt's keys are never judged by name in generation: only the declared
protocol (``DECLARED_KIND_KEYS``, a ``kind`` member) denies, and an undeclared key means what the
planner types its items; (3) a ledger without the checked planner record refuses with its true
reason. Planner replies are labelled doubles: a test that keeps a cat under an undeclared key rests
on the model's stated polarity, not on code (decisions 576, 577, 589; S27).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from image_correction.audit_plan import RequirementKind
from image_correction.generation_keywords import (
    NEGATION_SCOPE_UNPROVEN,
    extract_generation_keywords,
)
from image_correction.generation_retrieval import keyword_gate
from image_correction.polarity_authority import typed_by_structure
from image_correction.prompt_segments import (
    MAX_PATH_GROWTH,
    PromptSegmentationError,
    segment_prompt,
)
from image_correction.prompts import (
    ParseStatus,
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.requirement_ledger import (
    ExtractionMethod,
    PlannerAttemptKind,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
    planner_segments,
    untyped_planner_segments,
)
from image_correction.requirement_planner import render_requirement_planner_prompt_for_envelopes
from tests.support.generation_polarity import carry, stated_ledger, with_fields
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings

UNITS = PLANNER.max_atomic_excerpt_units


def envelope(raw: str, prompt_format: PromptFormat) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=prompt_format,
    )


def sent(raw: str, prompt_format: PromptFormat) -> list[tuple[str, tuple[str, ...]]]:
    return [
        (item.text, item.path)
        for item in untyped_planner_segments(
            envelope(raw, prompt_format), max_atomic_excerpt_units=UNITS
        )
    ]


@pytest.mark.parametrize(
    ("raw", "prompt_format", "expected"),
    [
        ('{"tránh": {"x": "cat"}}', PromptFormat.JSON, [("cat", ("tránh", "x"))]),
        ('{"tránh": {"entity": "cat"}}', PromptFormat.JSON, [("cat", ("tránh", "entity"))]),
        (
            '{"a": {"b": {"entity": "cat"}}}',
            PromptFormat.JSON,
            [("cat", ("a", "b", "entity"))],
        ),
        (
            '{"items": [{"kind": "entity", "text": "cat"}]}',
            PromptFormat.JSON,
            [("cat", ("items", "text"))],
        ),
        (
            "<prompt><entity>cat</entity></prompt>",
            PromptFormat.XML,
            [("cat", ("prompt", "entity"))],
        ),
        (
            '<scene><entity a="dog">cat</entity></scene>',
            PromptFormat.XML,
            [("dog", ("scene", "entity@a"))],
        ),
    ],
)
def test_a_segment_under_an_undeclared_ancestor_is_sent_with_its_whole_path(
    raw: str, prompt_format: PromptFormat, expected: list[tuple[str, tuple[str, ...]]]
) -> None:
    assert sent(raw, prompt_format) == expected


@pytest.mark.parametrize(
    ("raw", "prompt_format"),
    [
        ('{"entity": "cat"}', PromptFormat.JSON),
        ('{"entity": ["cat", "dog"]}', PromptFormat.JSON),
        ('{"scene": {"entity": "cat"}}', PromptFormat.JSON),
        ('{"negative": {"entity": "cat"}}', PromptFormat.JSON),
        ('{"kind": "entity", "text": "cat"}', PromptFormat.JSON),
        ("<scene><entity>cat</entity></scene>", PromptFormat.XML),
        ("entity: cat", PromptFormat.TAGS),
    ],
)
def test_a_segment_whose_whole_path_is_declared_stays_unsent(
    raw: str, prompt_format: PromptFormat
) -> None:
    assert sent(raw, prompt_format) == []
    assert all(item.path_declared for item in segment_prompt(envelope(raw, prompt_format)))


def test_the_declared_kind_under_an_undeclared_ancestor_is_dropped_for_the_planner_only() -> None:
    raw = '{"tránh": {"entity": "cat"}}'
    original = envelope(raw, PromptFormat.JSON)
    (raw_segment,) = segment_prompt(original)
    (planned,) = planner_segments(original, max_atomic_excerpt_units=UNITS)
    assert raw_segment.declared_kind is RequirementKind.ENTITY
    assert not raw_segment.path_declared
    assert planned.declared_kind is None
    # The structured builder binds nothing it cannot trust: the planner must read the key above.
    ledger = build_structured_requirement_ledger(original, max_atomic_excerpt_units=UNITS)
    assert not ledger.requirements
    assert [item.code for item in ledger.diagnostics] == ["structured_semantics_unresolved"]


def test_the_planner_prompt_carries_the_full_key_path_verbatim() -> None:
    key = 'tránh "x" / \\ 避免'
    raw = json.dumps({key: {"entity": "cat"}}, ensure_ascii=False)
    original = envelope(raw, PromptFormat.JSON)
    rendered = render_requirement_planner_prompt_for_envelopes(
        original,
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        max_atomic_excerpt_units=UNITS,
    )
    (segment,) = json.loads(rendered.user_text)["segments"]
    assert segment["field"] == "entity"
    assert segment["field_path"] == [key, "entity"]
    # A flat segment keeps the payload it always had: no path key.
    flat = render_requirement_planner_prompt_for_envelopes(
        envelope('{"x": "cat"}', PromptFormat.JSON),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        max_atomic_excerpt_units=UNITS,
    )
    assert json.loads(flat.user_text)["segments"] == [{"segment": 0, "text": "cat", "field": "x"}]


def test_deep_key_paths_are_refused_never_cut() -> None:
    keys = [f"{index:03d}" + "k" * 120 for index in range(16)]
    opening = "".join(f'{{"{key}":' for key in keys)
    leaves = ",".join(f'"l{index}":"a"' for index in range(600))
    raw = f"{opening}{{{leaves}}}{'}' * len(keys)}"
    deep = envelope(raw, PromptFormat.JSON)
    assert deep.parse_status is ParseStatus.PARSED
    with pytest.raises(PromptSegmentationError, match="key paths"):
        segment_prompt(deep)
    # The same shape at a reasonable depth is segmented and every path is whole.
    fine = '{"a":{"b":{"c":"x","d":"y"}}}'
    paths = [item.path for item in segment_prompt(envelope(fine, PromptFormat.JSON))]
    assert paths == [("a", "b", "c"), ("a", "b", "d")]
    assert MAX_PATH_GROWTH >= 1


def planned(
    raw: str,
    prompt_format: PromptFormat,
    entries: list[tuple[str, str, str]],
    *,
    record: bool = True,
) -> tuple[PromptEnvelope, RequirementLedger]:
    """A labelled planner double: ``(kind, excerpt, polarity)`` items, bound by the real code."""

    original = envelope(raw, prompt_format)
    segments = planner_segments(original, max_atomic_excerpt_units=UNITS)
    requirements: list[dict[str, Any]] = []
    for kind, excerpt, polarity in entries:
        index = next(item.index for item in segments if excerpt in item.text)
        entry: dict[str, Any] = {
            "segment": index,
            "kind": kind,
            "excerpt": excerpt,
            "polarity": polarity,
        }
        if polarity == "negative":
            entry["negation_quote"] = excerpt.split()[0]
        requirements.append(entry)
    payload = RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "requirements": with_fields(requirements)}
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        max_atomic_excerpt_units=UNITS,
        min_blocking_uncovered_run_units=PLANNER.min_blocking_uncovered_run_units,
        max_uncovered_unit_fraction=PLANNER.max_uncovered_unit_fraction,
        order_verdicts=None,
    )
    return original, carry(ledger, payload, original) if record else ledger


def wanted(original: PromptEnvelope, ledger: RequirementLedger) -> tuple[list[str], list[str]]:
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=keyword_gate(retrieval_settings(keyword_scripts=("latin", "han", "cyrillic"))),
        max_keywords=8,
    )
    texts = {item.id: item.text for item in ledger.requirements}
    return (
        [texts[item.requirement_id] for item in extraction.candidates],
        [item.reason for item in extraction.excluded],
    )


@pytest.mark.parametrize("inner", ["x", "entity"])
@pytest.mark.parametrize("key", ["tránh", "avoid", "避免", "без"])
def test_an_undeclared_key_typed_negative_by_the_planner_denies_the_entity(
    key: str, inner: str
) -> None:
    original, ledger = planned(
        json.dumps({key: {inner: "cat"}}, ensure_ascii=False),
        PromptFormat.JSON,
        [("entity", "cat", "negative")],
    )
    assert wanted(original, ledger) == ([], [NEGATION_SCOPE_UNPROVEN])


@pytest.mark.parametrize("inner", ["x", "entity"])
def test_the_same_key_typed_positive_by_the_planner_keeps_the_entity(inner: str) -> None:
    # This rests on the MODEL: the planner double states the polarity of the item under the key.
    # No code reads the key; a wrong model reading is the model's, caught by the second reader.
    original, ledger = planned(
        json.dumps({"tránh": {inner: "cat"}}, ensure_ascii=False),
        PromptFormat.JSON,
        [("entity", "cat", "affirmative")],
    )
    assert wanted(original, ledger) == (["cat"], [])


@pytest.mark.parametrize("inner", ["x", "entity"])
def test_a_ledger_without_the_checked_record_refuses_with_its_true_reason(inner: str) -> None:
    original, ledger = planned(
        json.dumps({"tránh": {inner: "cat"}}, ensure_ascii=False),
        PromptFormat.JSON,
        [("entity", "cat", "affirmative")],
        record=False,
    )
    assert ledger.language_fields is None
    assert wanted(original, ledger) == ([], [NEGATION_SCOPE_UNPROVEN])


def test_a_structure_typed_ledger_over_an_undeclared_key_earns_nothing_from_its_typing() -> None:
    original, ledger = planned(
        '{"tránh": {"entity": "cat"}}',
        PromptFormat.JSON,
        [("entity", "cat", "affirmative")],
        record=False,
    )
    typed = ledger.model_copy(
        update={
            "requirements": [
                item.model_copy(
                    update={
                        "source": item.source.model_copy(
                            update={"extraction_method": ExtractionMethod.STRUCTURED}
                        )
                    }
                )
                for item in ledger.requirements
            ]
        }
    )
    assert not typed_by_structure(typed, original)
    assert wanted(original, typed) == ([], [NEGATION_SCOPE_UNPROVEN])
    flat = envelope('{"entity": "cat"}', PromptFormat.JSON)
    assert typed_by_structure(
        build_structured_requirement_ledger(flat, max_atomic_excerpt_units=UNITS), flat
    )


def stated(raw: str, prompt_format: PromptFormat) -> tuple[PromptEnvelope, RequirementLedger]:
    original = envelope(raw, prompt_format)
    ledger = build_structured_requirement_ledger(original, max_atomic_excerpt_units=UNITS)
    return original, stated_ledger(ledger)


def test_a_declared_entity_keeps_the_cat() -> None:
    assert wanted(*stated("entity: cat", PromptFormat.TAGS)) == (["cat"], [])
    assert wanted(*stated('{"entity": "cat"}', PromptFormat.JSON)) == (["cat"], [])
    assert wanted(*stated("<scene><entity>cat</entity></scene>", PromptFormat.XML)) == (["cat"], [])


@pytest.mark.parametrize(
    ("raw", "prompt_format", "reasons"),
    [
        # The cat is typed NEGATIVE by the declared key: no ENTITY requirement is left to exclude.
        ("entity: dog, negative: cat", PromptFormat.TAGS, []),
        ('{"entity": "dog", "negative": "cat"}', PromptFormat.JSON, []),
        # A declared NEGATIVE ancestor above a declared entity: the whole branch is denied.
        ('{"entity": "dog", "negative": {"entity": "cat"}}', PromptFormat.JSON, ["negated"]),
        ('{"entity": "dog", "forbidden": [{"object": "cat"}]}', PromptFormat.JSON, ["negated"]),
        (
            "<scene><entity>dog</entity><negation><entity>cat</entity></negation></scene>",
            PromptFormat.XML,
            ["negated"],
        ),
    ],
)
def test_a_declared_negative_key_or_ancestor_denies_the_cat_and_keeps_the_dog(
    raw: str, prompt_format: PromptFormat, reasons: list[str]
) -> None:
    keywords, excluded = wanted(*stated(raw, prompt_format))
    assert keywords == ["dog"]
    assert excluded == reasons


def test_an_undeclared_ancestor_leaves_the_whole_prompt_to_the_planner() -> None:
    original = envelope(
        '{"entity": "dog", "list": {"kind": "negative", "text": "cat"}}', PromptFormat.JSON
    )
    ledger = build_structured_requirement_ledger(original, max_atomic_excerpt_units=UNITS)
    assert not ledger.requirements
    assert [item.code for item in ledger.diagnostics] == ["structured_semantics_unresolved"]
