"""CPU-only tests for safe prompt envelopes."""

from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from image_correction.prompts import (
    ParseStatus,
    PromptEnvelope,
    PromptFormat,
    PromptParseLimits,
    PromptRole,
    XmlNode,
    build_prompt_envelope,
)


def test_original_natural_language_is_lossless_and_authoritative() -> None:
    raw = "  Một hồ nước với tháp cổ.  \n"
    envelope = build_prompt_envelope(
        prompt_id="prompt-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )

    assert envelope.raw_content == raw
    assert envelope.sha256 == hashlib.sha256(raw.encode("utf-8")).hexdigest()
    assert envelope.authoritative is True
    assert envelope.parse_status is ParseStatus.PARSED
    assert envelope.source_locators[0].start == 0
    assert envelope.source_locators[0].end == len(raw)
    assert raw not in repr(envelope)


def test_enhanced_prompt_is_marked_non_authoritative() -> None:
    envelope = build_prompt_envelope(
        prompt_id="prompt-2",
        role=PromptRole.ENHANCED,
        raw_content="detailed lake scene",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )

    assert envelope.authoritative is False
    with pytest.raises(ValidationError):
        PromptEnvelope.model_validate({**envelope.model_dump(), "authoritative": True})


def test_prompt_validation_errors_hide_raw_input() -> None:
    private_value = "private-prompt-value"
    envelope = build_prompt_envelope(
        prompt_id="redaction-1",
        role=PromptRole.ORIGINAL,
        raw_content=private_value,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )

    with pytest.raises(ValidationError) as captured:
        PromptEnvelope.model_validate({**envelope.model_dump(), "sha256": "0" * 64})

    assert private_value not in str(captured.value)


def test_tags_retain_order_duplicates_values_and_source_spans() -> None:
    raw = " red coat, blue hat; red coat\nnight scene "
    envelope = build_prompt_envelope(
        prompt_id="tags-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.TAGS,
    )

    values = [token.value for token in envelope.parsed_content]
    assert values == ["red coat", "blue hat", "red coat", "night scene"]
    assert [raw[token.start : token.end] for token in envelope.parsed_content] == values


def test_json_parser_keeps_raw_and_emits_json_pointer_locators() -> None:
    raw = '{"scene":{"objects":["tower", "lake"]},"count":2}'
    envelope = build_prompt_envelope(
        prompt_id="json-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.JSON,
    )

    assert envelope.raw_content == raw
    assert envelope.parsed_content["scene"]["objects"][1] == "lake"
    assert {item.locator for item in envelope.source_locators} >= {
        "/scene/objects/0",
        "/scene/objects/1",
        "/count",
    }


def test_json_depth_and_malformed_json_return_redacted_review_diagnostics() -> None:
    secret_fragment = "do-not-repeat-private-value"
    malformed = build_prompt_envelope(
        prompt_id="json-bad",
        role=PromptRole.ORIGINAL,
        raw_content=f'{{"caption":"{secret_fragment}"',
        declared_format=PromptFormat.JSON,
    )
    too_deep = build_prompt_envelope(
        prompt_id="json-deep",
        role=PromptRole.ORIGINAL,
        raw_content='[[["x"]]]',
        declared_format=PromptFormat.JSON,
        limits=PromptParseLimits(max_nesting=2),
    )

    assert malformed.parse_status is ParseStatus.NEEDS_REVIEW
    assert too_deep.parse_status is ParseStatus.NEEDS_REVIEW
    diagnostic_text = " ".join(
        item.message for item in malformed.diagnostics + too_deep.diagnostics
    )
    assert secret_fragment not in diagnostic_text


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "1e999"])
def test_json_non_finite_numbers_require_review(raw: str) -> None:
    envelope = build_prompt_envelope(
        prompt_id="json-number",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.JSON,
    )

    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.parsed_content is None


def test_empty_declared_tags_require_review() -> None:
    envelope = build_prompt_envelope(
        prompt_id="tags-empty",
        role=PromptRole.ORIGINAL,
        raw_content=", ; ,",
        declared_format=PromptFormat.TAGS,
    )

    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.parsed_content == ()


@pytest.mark.parametrize("raw", ["cat,,dog", ",cat", "cat,", "entity:cat; ;entity:dog"])
def test_declared_tags_with_empty_delimited_segment_require_review(raw: str) -> None:
    envelope = build_prompt_envelope(
        prompt_id="tags-malformed",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.TAGS,
    )
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.parsed_content is None
    assert {item.code for item in envelope.diagnostics} == {"tags_malformed"}


def test_xml_is_parsed_without_network_capable_objects() -> None:
    envelope = build_prompt_envelope(
        prompt_id="xml-1",
        role=PromptRole.ORIGINAL,
        raw_content='<scene mood="calm"><object>tower</object></scene>',
        declared_format=PromptFormat.XML,
    )

    assert envelope.parse_status is ParseStatus.PARSED
    assert isinstance(envelope.parsed_content, XmlNode)
    assert envelope.parsed_content.children[0].text == "tower"
    assert [locator.locator for locator in envelope.source_locators] == [
        "/scene[1]",
        "/scene[1]/object[1]",
    ]


def test_xml_dtd_and_entities_are_disabled_with_redacted_diagnostic() -> None:
    secret_fragment = "private-entity-value"
    raw = '<!DOCTYPE scene [<!ENTITY leak "' + secret_fragment + '">]><scene>&leak;</scene>'
    envelope = build_prompt_envelope(
        prompt_id="xml-unsafe",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.XML,
    )

    assert envelope.raw_content == raw
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.parsed_content is None
    assert secret_fragment not in " ".join(item.message for item in envelope.diagnostics)

    external = build_prompt_envelope(
        prompt_id="xml-external",
        role=PromptRole.ORIGINAL,
        raw_content=(
            '<!DOCTYPE scene SYSTEM "https://example.invalid/private.dtd"><scene>tower</scene>'
        ),
        declared_format=PromptFormat.XML,
    )
    assert external.parse_status is ParseStatus.NEEDS_REVIEW
    assert external.parsed_content is None


def test_opaque_content_is_preserved_but_not_executed_or_parsed() -> None:
    raw = "custom-format::run=this-is-data-only"
    envelope = build_prompt_envelope(
        prompt_id="opaque-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.OPAQUE,
    )

    assert envelope.raw_content == raw
    assert envelope.parse_status is ParseStatus.OPAQUE
    assert envelope.parsed_content is None


def test_prompt_length_is_bounded_before_parsing() -> None:
    with pytest.raises(ValueError, match="character limit"):
        build_prompt_envelope(
            prompt_id="too-long",
            role=PromptRole.ORIGINAL,
            raw_content="abcdef",
            declared_format=PromptFormat.JSON,
            limits=PromptParseLimits(max_characters=5),
        )


def test_parsed_prompt_content_is_deeply_immutable_and_serializable() -> None:
    envelope = build_prompt_envelope(
        prompt_id="prompt-immutable",
        role=PromptRole.ORIGINAL,
        raw_content='{"items":[{"name":"lake"}]}',
        declared_format=PromptFormat.JSON,
    )

    with pytest.raises(TypeError):
        envelope.parsed_content["new"] = True  # type: ignore[index]
    with pytest.raises(TypeError):
        envelope.parsed_content["items"][0]["new"] = True  # type: ignore[index]
    assert envelope.model_dump(mode="json")["parsed_content"] == {"items": [{"name": "lake"}]}


def test_prompt_limits_reject_type_coercion() -> None:
    with pytest.raises(ValidationError):
        PromptParseLimits(max_nodes=True)


def test_overlong_json_locator_returns_review_without_losing_raw_prompt() -> None:
    raw = '{"' + "k" * 2_050 + '":1}'
    envelope = build_prompt_envelope(
        prompt_id="json-long-locator",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.JSON,
    )

    assert envelope.raw_content == raw
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.diagnostics[0].code == "json_limit_exceeded"


def test_overlong_xml_locator_returns_review_without_losing_raw_prompt() -> None:
    tag = "t" * 1_025
    raw = f"<{tag}>value</{tag}>"
    envelope = build_prompt_envelope(
        prompt_id="xml-long-locator",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.XML,
    )

    assert envelope.raw_content == raw
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.diagnostics[0].code == "xml_limit_exceeded"


def test_tag_overflow_returns_review_without_losing_raw_prompt() -> None:
    raw = "one,two,three"
    envelope = build_prompt_envelope(
        prompt_id="tags-overflow",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.TAGS,
        limits=PromptParseLimits(max_nodes=2),
    )

    assert envelope.raw_content == raw
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert envelope.diagnostics[0].code == "tags_limit_exceeded"
