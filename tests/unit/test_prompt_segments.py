"""Language-neutral prompt segmentation with application-owned exact offsets."""

from __future__ import annotations

import pytest

from image_correction.audit_plan import RequirementKind
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompt_segments import (
    PromptSegment,
    excerpt_is_ambiguous,
    excerpt_units,
    locate_excerpt,
    segment_prompt,
    uncovered_alnum_runs,
)
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope


def envelope(raw: str, prompt_format: PromptFormat | None = None) -> PromptEnvelope:
    if prompt_format is None:
        return build_verified_prompt_envelope(
            request_id="segments", role=PromptRole.ORIGINAL, raw_content=raw, evidence=None
        )
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=prompt_format,
    )


def texts(raw: str, prompt_format: PromptFormat | None = None) -> list[str]:
    segments = segment_prompt(envelope(raw, prompt_format))
    assert all(raw[item.start : item.end] == item.text for item in segments)
    assert [item.index for item in segments] == list(range(len(segments)))
    return [item.text for item in segments]


@pytest.mark.parametrize(
    ("raw", "excerpt", "ambiguous"),
    [
        ("cup cup", "cup", True),
        # Decision 533: exact spelling wins, so a differently spelled twin is no second place.
        ("cup CUP", "cup", False),
        ("tea_cup tea cup", "tea cup", False),
        ("tea_cup tea cup", "TEA CUP", True),
        # Overlapping places still count; an excerpt inside a longer word is no place at all.
        ("a_a_a", "a_a", True),
        ("a_a_a", "A_A", True),
        ("aaaa", "aaa", False),
        ("杯子杯子", "杯子", True),
        ("++ ++ cup", "++", True),
        ("cup plate", "cup", False),
        ("tea_cup plate", "TEA CUP", False),
        ("++ plate", "++", False),
        ("cup plate", "absent", False),
    ],
)
def test_excerpt_ambiguity_uses_all_matching_occurrences(
    raw: str, excerpt: str, ambiguous: bool
) -> None:
    segment = segment_prompt(envelope(raw, PromptFormat.NATURAL_LANGUAGE))[0]
    assert excerpt_is_ambiguous(raw, segment, excerpt) is ambiguous


def test_tags_split_per_tag_and_typed_tags_bind_only_their_value() -> None:
    raw = "lakeside_house, entity:mountains, global:twilight_lighting"
    segments = segment_prompt(envelope(raw, PromptFormat.TAGS))

    assert [item.text for item in segments] == ["lakeside_house", "mountains", "twilight_lighting"]
    assert [item.declared_kind for item in segments] == [
        None,
        RequirementKind.ENTITY,
        RequirementKind.GLOBAL,
    ]
    assert [item.locator for item in segments] == ["tag[1]", "tag[2]", "tag[3]"]


def test_json_leaves_keep_pointer_key_context_and_declared_objects() -> None:
    raw = (
        '{"subject":"person","edits":[{"target":"far-left shirt","color":"navy"}],'
        '"n":3,"x":null,"items":[{"kind":"negative","text":"no hat"}],"flag":true}'
    )
    segments = segment_prompt(envelope(raw))

    assert [(item.locator, item.text, item.declared_kind) for item in segments] == [
        ("/subject", "person", RequirementKind.ENTITY),
        ("/edits/0/target", "far-left shirt", None),
        ("/edits/0/color", "navy", None),
        ("/n", "3", None),
        ("/items/0/text", "no hat", RequirementKind.NEGATIVE),
        ("/flag", "true", None),
    ]
    assert segments[1].context == "target"


def test_json_escaped_strings_bind_the_raw_source_text() -> None:
    raw = '{"subject":"caf\\u00e9 sign"}'
    assert texts(raw) == ["caf\\u00e9 sign"]


def test_xml_text_and_attribute_values_follow_kind_attributes_and_tag_names() -> None:
    raw = (
        "<request><subject>children</subject><action>playing</action>"
        '<item kind="negative">no hat</item><x color="red"/><!-- note --></request>'
    )
    segments = segment_prompt(envelope(raw))

    assert [(item.text, item.declared_kind, item.context) for item in segments] == [
        ("children", RequirementKind.ENTITY, "subject"),
        ("playing", RequirementKind.EVENT, "action"),
        ("no hat", RequirementKind.NEGATIVE, "item"),
        ("red", None, "x@color"),
    ]


def test_prose_splits_on_sentence_punctuation_in_any_script() -> None:
    assert texts("Một ngôi nhà bên hồ. Có hai con thuyền đỏ!") == [
        "Một ngôi nhà bên hồ.",
        "Có hai con thuyền đỏ!",
    ]
    assert texts("一只猫坐在沙发上。窗外下雨") == ["一只猫坐在沙发上", "窗外下雨"]
    assert texts("A 3.5 inch screen. Dr no") == ["A 3.5 inch screen.", "Dr no"]


def test_unparsed_structured_syntax_falls_back_to_raw_prose_segments() -> None:
    raw = '{"entity":"cat","entity":"dog"}'
    prompt = envelope(raw)
    assert prompt.parse_status.value != "parsed"
    assert texts(raw) == [raw]


def test_segments_without_letters_or_digits_are_dropped() -> None:
    assert texts("... !!! ;; cat", PromptFormat.NATURAL_LANGUAGE) == ["cat"]
    assert texts("...", PromptFormat.NATURAL_LANGUAGE) == []


@pytest.mark.parametrize(
    ("text", "units"),
    [
        ("red car", 2),
        ("lakeside_house", 2),
        ("màu xanh dương", 3),
        ("蓝色", 1),
        ("一个蓝色的陶瓷杯子", 5),
        ("3D 渲染", 2),
        ("", 0),
    ],
)
def test_excerpt_units_are_script_neutral(text: str, units: int) -> None:
    assert excerpt_units(text) == units


def _segment(raw: str) -> PromptSegment:
    return PromptSegment(0, "sentence[1]", 0, len(raw), raw, None)


@pytest.mark.parametrize(
    ("raw", "excerpt", "expected"),
    [
        ("a red car", "red car", "red car"),
        ("A Red Car", "red car", "Red Car"),
        ("lakeside_house", "lakeside house", "lakeside_house"),
        ("Một chiếc cốc sứ", "cốc sứ", "cốc sứ"),
        ("a red car", "blue car", None),
        ("a red car", "!!!", None),
    ],
)
def test_locate_excerpt_returns_raw_source_offsets(
    raw: str, excerpt: str, expected: str | None
) -> None:
    located = locate_excerpt(raw, _segment(raw), excerpt)
    assert (None if located is None else raw[located[0] : located[1]]) == expected


def test_uncovered_runs_report_partially_covered_words() -> None:
    raw = "lakeside house"
    assert uncovered_alnum_runs(raw, _segment(raw), [(0, 4)]) == ("lakeside", "house")
    assert uncovered_alnum_runs(raw, _segment(raw), [(0, 8)]) == ("house",)
    assert uncovered_alnum_runs(raw, _segment(raw), [(0, 14)]) == ()
