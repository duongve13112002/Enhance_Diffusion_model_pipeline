"""Key paths preserve source context; model declarations alone decide polarity."""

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
from tests.support.generation_polarity import carry, with_fields
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings


def envelope(raw: str, prompt_format: PromptFormat) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=prompt_format,
    )


def sent(raw: str, prompt_format: PromptFormat) -> list[tuple[str, tuple[str, ...]]]:
    return [
        (item.text, item.path) for item in untyped_planner_segments(envelope(raw, prompt_format))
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
            [("dog", ("scene", "entity@a")), ("cat", ("scene", "entity"))],
        ),
    ],
)
def test_a_segment_under_an_undeclared_ancestor_is_sent_with_its_whole_path(
    raw: str, prompt_format: PromptFormat, expected: list[tuple[str, tuple[str, ...]]]
) -> None:
    assert sent(raw, prompt_format) == expected


def test_the_declared_kind_under_an_undeclared_ancestor_is_dropped_for_the_planner_only() -> None:
    raw = '{"tránh": {"entity": "cat"}}'
    original = envelope(raw, PromptFormat.JSON)
    (raw_segment,) = segment_prompt(original)
    (planned,) = planner_segments(original)
    assert raw_segment.declared_kind is RequirementKind.ENTITY
    assert not raw_segment.path_declared
    assert planned.declared_kind is None
    # The structured builder binds nothing it cannot trust: the planner must read the key above.
    ledger = build_structured_requirement_ledger(original)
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
    negation_quotes: dict[int, str] | None = None,
) -> tuple[PromptEnvelope, RequirementLedger]:
    """A labelled planner double: ``(kind, excerpt, polarity)`` items, bound by the real code."""

    original = envelope(raw, prompt_format)
    segments = planner_segments(original)
    requirements: list[dict[str, Any]] = []
    for kind, excerpt, polarity in entries:
        index = next(item.index for item in segments if excerpt in item.text)
        entry: dict[str, Any] = {
            "segment": index,
            "kind": kind,
            "excerpt": excerpt,
            "polarity": polarity,
        }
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
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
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
    if extraction.failure is not None:
        return [], [extraction.failure]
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
        negation_quotes={0: "cat"},
    )
    assert wanted(original, ledger) == ([], ["negated"])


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


def test_an_undeclared_ancestor_leaves_the_whole_prompt_to_the_planner() -> None:
    original = envelope(
        '{"entity": "dog", "list": {"kind": "negative", "text": "cat"}}', PromptFormat.JSON
    )
    ledger = build_structured_requirement_ledger(original)
    assert not ledger.requirements
    assert [item.code for item in ledger.diagnostics] == ["structured_semantics_unresolved"]
