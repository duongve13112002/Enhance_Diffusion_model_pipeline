"""CPU-only coverage for durable correction prompt-format routing."""

from __future__ import annotations

import hashlib

import pytest

from image_correction.contracts import PromptEvidenceIdentity
from image_correction.production_prompt_formats import (
    build_verified_prompt_envelope,
    classify_legacy_prompt_format,
)
from image_correction.prompts import ParseStatus, PromptFormat, PromptRole
from image_correction.requirement_ledger import build_structured_requirement_ledger


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("A red fox beside a blue car.", PromptFormat.NATURAL_LANGUAGE),
        ("cat, dog", PromptFormat.TAGS),
        ("lakeside_house, mountains, lake, twilight_lighting", PromptFormat.TAGS),
        (" foo_bar, baz; qux ", PromptFormat.TAGS),
        (" hồ_nước, núi\r\nánh_sáng ", PromptFormat.TAGS),
        ("cat,,dog", PromptFormat.NATURAL_LANGUAGE),
        ("cat,", PromptFormat.NATURAL_LANGUAGE),
        ("A red fox, beside a blue car.", PromptFormat.NATURAL_LANGUAGE),
        ("entity:cat, lighting:soft", PromptFormat.NATURAL_LANGUAGE),
        ("entity:cat; negative:rain", PromptFormat.TAGS),
        ('  {"entity":"cat"}', PromptFormat.JSON),
        ('\n [ {"entity":"cat"} ]', PromptFormat.JSON),
        ("  <entity>cat</entity>", PromptFormat.XML),
        ("{broken", PromptFormat.JSON),
        ("<broken", PromptFormat.XML),
    ],
)
def test_legacy_format_selection_is_conservative(raw: str, expected: PromptFormat) -> None:
    assert classify_legacy_prompt_format(raw) is expected


def test_legacy_natural_language_enters_planner_not_opaque_review() -> None:
    raw = "A red fox beside a blue car."
    envelope = build_verified_prompt_envelope(
        request_id="request-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        evidence=None,
    )
    ledger = build_structured_requirement_ledger(envelope, max_atomic_excerpt_units=4)
    assert envelope.raw_content == raw
    assert envelope.parse_status is ParseStatus.PARSED
    assert {item.code for item in ledger.diagnostics} == {"unstructured_prompt_requires_planner"}


@pytest.mark.parametrize("raw", ["{broken", "<broken"])
def test_malformed_structured_syntax_stays_reviewable(raw: str) -> None:
    envelope = build_verified_prompt_envelope(
        request_id="request-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        evidence=None,
    )
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert "source_not_losslessly_parsed" in {
        item.code
        for item in build_structured_requirement_ledger(
            envelope, max_atomic_excerpt_units=4
        ).diagnostics
    }


@pytest.mark.parametrize(
    "raw",
    [
        '{"entity":"cat","entity":"dog"}',
        '{"scene":{"entity":"cat","entity":"dog"}}',
        '{"entity":"cat","\\u0065ntity":"dog"}',
    ],
)
def test_duplicate_json_keys_cannot_drop_original_obligations(raw: str) -> None:
    envelope = build_verified_prompt_envelope(
        request_id="request-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        evidence=None,
    )
    assert envelope.declared_format is PromptFormat.JSON
    assert envelope.parse_status is ParseStatus.NEEDS_REVIEW
    assert {item.code for item in envelope.diagnostics} == {"json_malformed"}
    ledger = build_structured_requirement_ledger(envelope, max_atomic_excerpt_units=4)
    assert not ledger.requirements
    assert "source_not_losslessly_parsed" in {item.code for item in ledger.diagnostics}


def test_declared_evidence_is_reparsed_and_mismatch_rejected() -> None:
    raw = "cat, dog"
    evidence = PromptEvidenceIdentity(
        prompt_id="declared-original",
        role="original",
        sha256=hashlib.sha256(raw.encode()).hexdigest(),
        content_type="text/x-tags",
        declared_format="tags",
        detected_format="tags",
        parse_status="parsed",
        parser_name="image_correction.safe_prompt_parser",
        parser_revision="prompt-envelope-tags-v2",
        source_locator_count=2,
        diagnostic_codes=(),
    )
    envelope = build_verified_prompt_envelope(
        request_id="request-1",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        evidence=evidence,
    )
    assert envelope.declared_format is PromptFormat.TAGS
    assert envelope.prompt_id == "declared-original"
    with pytest.raises(ValueError, match="does not match"):
        build_verified_prompt_envelope(
            request_id="request-1",
            role=PromptRole.ORIGINAL,
            raw_content=raw,
            evidence=evidence.model_copy(update={"source_locator_count": 1}),
        )
    with pytest.raises(ValueError, match="does not match"):
        build_verified_prompt_envelope(
            request_id="request-1",
            role=PromptRole.ORIGINAL,
            raw_content=raw,
            evidence=evidence.model_copy(update={"parser_revision": "prompt-envelope-v1"}),
        )
