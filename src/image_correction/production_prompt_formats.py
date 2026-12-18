"""Conservative prompt-format routing for durable correction planning."""

from __future__ import annotations

from image_correction.contracts import PromptEvidenceIdentity
from image_correction.prompt_segments import declared_kind_keys
from image_correction.prompts import (
    ATOMIC_TAG_PATTERN,
    TAG_DELIMITER_PATTERN,
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)


def classify_legacy_prompt_format(raw_content: str) -> PromptFormat:
    """Route only unmistakable structured syntax to a structured parser.

    Wire 0.5 has no declared format. A list of at least two delimited atomic
    identifiers is a tag representation; mixed or prose syntax stays untyped.
    """

    leading = raw_content.lstrip()
    if leading.startswith(("{", "[")):
        return PromptFormat.JSON
    if leading.startswith("<"):
        return PromptFormat.XML
    segments = [part.strip() for part in TAG_DELIMITER_PATTERN.split(raw_content)]
    if segments and all(_is_recognized_typed_tag(segment) for segment in segments):
        return PromptFormat.TAGS
    if len(segments) >= 2 and all(ATOMIC_TAG_PATTERN.fullmatch(part) for part in segments):
        return PromptFormat.TAGS
    return PromptFormat.NATURAL_LANGUAGE


def build_verified_prompt_envelope(
    *,
    request_id: str,
    role: PromptRole,
    raw_content: str,
    evidence: PromptEvidenceIdentity | None,
) -> PromptEnvelope:
    """Reparse a stored 0.6 declaration and reject any identity mismatch."""

    declared_format = (
        classify_legacy_prompt_format(raw_content)
        if evidence is None
        else PromptFormat(evidence.declared_format)
    )
    envelope = build_prompt_envelope(
        prompt_id=f"{request_id}-{role.value}" if evidence is None else evidence.prompt_id,
        role=role,
        raw_content=raw_content,
        declared_format=declared_format,
        content_type=None if evidence is None else evidence.content_type,
    )
    if evidence is not None:
        observed = PromptEvidenceIdentity.model_validate(
            {
                "prompt_id": envelope.prompt_id,
                "role": envelope.role.value,
                "sha256": envelope.sha256,
                "content_type": envelope.content_type,
                "declared_format": envelope.declared_format.value,
                "detected_format": envelope.detected_format.value,
                "parse_status": envelope.parse_status.value,
                "parser_name": envelope.parser_name,
                "parser_revision": envelope.parser_revision,
                "source_locator_count": len(envelope.source_locators),
                "diagnostic_codes": tuple(item.code for item in envelope.diagnostics),
            }
        )
        if observed != evidence:
            raise ValueError("stored prompt evidence does not match verified parser output")
    return envelope


def _is_recognized_typed_tag(segment: str) -> bool:
    separator = ":" if ":" in segment else "=" if "=" in segment else None
    if separator is None:
        return False
    kind_text, value = segment.split(separator, 1)
    return kind_text.strip().casefold() in declared_kind_keys() and bool(value.strip())
