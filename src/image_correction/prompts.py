"""Lossless, bounded parsing for untrusted prompt representations."""

from __future__ import annotations

import hashlib
import json
import math
import re
from enum import StrEnum
from typing import Annotated, Any
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as SafeElementTree
from defusedxml.common import DefusedXmlException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictInt,
    StringConstraints,
    ValidationError,
    field_serializer,
    model_validator,
)

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.immutables import deep_freeze, deep_thaw

PARSER_REVISION = "prompt-envelope-v1"
TAG_PARSER_REVISION = "prompt-envelope-tags-v2"
# Protocol-bound stored JSON container ceiling, below recursive parser limits on
# both supported platforms. The root object/array counts as one container.
MAX_STORED_JSON_DEPTH = 64


class PromptRole(StrEnum):
    ORIGINAL = "original"
    ENHANCED = "enhanced"


class PromptFormat(StrEnum):
    NATURAL_LANGUAGE = "natural_language"
    TAGS = "tags"
    JSON = "json"
    XML = "xml"
    OPAQUE = "opaque"


class ParseStatus(StrEnum):
    PARSED = "parsed"
    OPAQUE = "opaque"
    NEEDS_REVIEW = "needs_review"


class PromptDiagnostic(BaseModel):
    """A redacted diagnostic that never contains source prompt fragments."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    code: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
    message: str = Field(min_length=1, max_length=256)


class SourceLocator(BaseModel):
    """A source pointer or exact character span in the raw prompt."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    locator: str = Field(min_length=1, max_length=2_048)
    start: StrictInt | None = Field(default=None, ge=0)
    end: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_span(self) -> SourceLocator:
        if (self.start is None) != (self.end is None):
            raise ValueError("start and end must be supplied together")
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError("source span end must not precede start")
        return self


class TagToken(BaseModel):
    """One ordered tag with its original source span."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    value: str = Field(min_length=1)
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=0)


class XmlNode(BaseModel):
    """Serializable XML evidence without executable parser objects."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    tag: str = Field(min_length=1, max_length=1_024)
    attributes: dict[str, str] = Field(default_factory=dict)
    text: str | None = None
    children: tuple[XmlNode, ...] = ()

    @model_validator(mode="after")
    def freeze_attributes(self) -> XmlNode:
        object.__setattr__(self, "attributes", deep_freeze(self.attributes))
        return self

    @field_serializer("attributes")
    def serialize_attributes(self, value: object) -> object:
        return deep_thaw(value)


class PromptEnvelope(BaseModel):
    """Internal prompt evidence; raw_content is always the authoritative record."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    prompt_id: RegistryId
    role: PromptRole
    content_type: str = Field(min_length=1, max_length=256)
    raw_content: str = Field(min_length=1, max_length=65_536, repr=False)
    sha256: Sha256Digest
    declared_format: PromptFormat
    detected_format: PromptFormat
    parse_status: ParseStatus
    parser_name: str = "image_correction.safe_prompt_parser"
    parser_revision: str = PARSER_REVISION
    source_locators: tuple[SourceLocator, ...] = ()
    diagnostics: tuple[PromptDiagnostic, ...] = ()
    parsed_content: str | list[TagToken] | XmlNode | JsonValue | None = Field(
        default=None,
        repr=False,
    )
    authoritative: StrictBool

    @model_validator(mode="after")
    def enforce_authority_and_hash(self) -> PromptEnvelope:
        expected_authority = self.role is PromptRole.ORIGINAL
        if self.authoritative is not expected_authority:
            raise ValueError("only the original prompt may be authoritative")
        digest = hashlib.sha256(self.raw_content.encode("utf-8")).hexdigest()
        if self.sha256 != digest:
            raise ValueError("prompt sha256 does not match raw_content")
        object.__setattr__(self, "parsed_content", deep_freeze(self.parsed_content))
        return self

    @field_serializer("parsed_content")
    def serialize_parsed_content(self, value: object) -> object:
        return deep_thaw(value)


class PromptParseLimits(BaseModel):
    """Resource bounds applied before structured prompt data is consumed."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    max_characters: StrictInt = Field(default=65_536, ge=1, le=65_536)
    max_utf8_bytes: StrictInt = Field(default=262_144, ge=1, le=262_144)
    max_nesting: StrictInt = Field(default=32, ge=1, le=256)
    max_nodes: StrictInt = Field(default=4_096, ge=1, le=100_000)


_TAG_PATTERN = re.compile(r"[^,;\r\n]+")
TAG_DELIMITER_PATTERN = re.compile(r"\r\n|[,;\r\n]")
ATOMIC_TAG_PATTERN = re.compile(r"[^\W_]+(?:_[^\W_]+)*", re.UNICODE)


def build_prompt_envelope(
    *,
    prompt_id: str,
    role: PromptRole,
    raw_content: str,
    declared_format: PromptFormat,
    content_type: str | None = None,
    limits: PromptParseLimits | None = None,
) -> PromptEnvelope:
    """Validate and safely parse an untrusted prompt without changing its bytes."""

    active_limits = limits or PromptParseLimits()
    _enforce_input_limits(raw_content, active_limits)

    detected_format = declared_format
    status = ParseStatus.PARSED
    parsed_content: Any = raw_content
    diagnostics: list[PromptDiagnostic] = []
    locators: list[SourceLocator] = []

    if declared_format is PromptFormat.JSON:
        parsed_content, locators, diagnostic = _parse_json(raw_content, active_limits)
        if diagnostic is not None:
            status = ParseStatus.NEEDS_REVIEW
            detected_format = PromptFormat.OPAQUE
            diagnostics.append(diagnostic)
    elif declared_format is PromptFormat.XML:
        parsed_content, locators, diagnostic = _parse_xml(raw_content, active_limits)
        if diagnostic is not None:
            status = ParseStatus.NEEDS_REVIEW
            detected_format = PromptFormat.OPAQUE
            diagnostics.append(diagnostic)
    elif declared_format is PromptFormat.TAGS:
        parsed_content, locators, diagnostic = _parse_tags(raw_content, active_limits)
        if diagnostic is not None:
            status = ParseStatus.NEEDS_REVIEW
            detected_format = PromptFormat.OPAQUE
            diagnostics.append(diagnostic)
        elif not parsed_content:
            status = ParseStatus.NEEDS_REVIEW
            detected_format = PromptFormat.OPAQUE
            diagnostics.append(
                PromptDiagnostic(
                    code="tags_empty",
                    message="Declared tag content did not contain a usable tag.",
                )
            )
    elif declared_format is PromptFormat.OPAQUE:
        status = ParseStatus.OPAQUE
        parsed_content = None
        detected_format = _detect_opaque_format(raw_content)
        diagnostics.append(
            PromptDiagnostic(
                code="opaque_unparsed",
                message="Content was preserved but intentionally not parsed.",
            )
        )
    else:
        locators.append(SourceLocator(locator="text", start=0, end=len(raw_content)))

    return PromptEnvelope(
        prompt_id=prompt_id,
        role=role,
        content_type=content_type or _default_content_type(declared_format),
        raw_content=raw_content,
        sha256=hashlib.sha256(raw_content.encode("utf-8")).hexdigest(),
        declared_format=declared_format,
        detected_format=detected_format,
        parse_status=status,
        parser_revision=(
            TAG_PARSER_REVISION if declared_format is PromptFormat.TAGS else PARSER_REVISION
        ),
        source_locators=tuple(locators),
        diagnostics=tuple(diagnostics),
        parsed_content=parsed_content,
        authoritative=role is PromptRole.ORIGINAL,
    )


def _enforce_input_limits(raw_content: str, limits: PromptParseLimits) -> None:
    if not raw_content.strip():
        raise ValueError("prompt must contain at least one non-whitespace character")
    if len(raw_content) > limits.max_characters:
        raise ValueError("prompt exceeds the configured character limit")
    if len(raw_content.encode("utf-8")) > limits.max_utf8_bytes:
        raise ValueError("prompt exceeds the configured UTF-8 byte limit")


def _parse_json(
    raw_content: str,
    limits: PromptParseLimits,
) -> tuple[Any, list[SourceLocator], PromptDiagnostic | None]:
    if _json_nesting_exceeds(raw_content, limits.max_nesting):
        return (
            None,
            [],
            PromptDiagnostic(
                code="json_limit_exceeded",
                message="JSON nesting exceeds the configured safe limit.",
            ),
        )
    try:
        value = json.loads(
            raw_content,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_unique_json_object,
        )
        if _contains_non_finite_number(value):
            raise ValueError("non-finite JSON number")
    except (json.JSONDecodeError, RecursionError, ValueError):
        return (
            None,
            [],
            PromptDiagnostic(
                code="json_malformed",
                message="Declared JSON could not be parsed safely.",
            ),
        )

    locators = _json_locators(value, limits.max_nodes)
    if locators is None:
        return (
            None,
            [],
            PromptDiagnostic(
                code="json_limit_exceeded",
                message="JSON structure exceeds the configured safe limits.",
            ),
        )
    return value, locators, None


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant: {value}")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _contains_non_finite_number(value: Any) -> bool:
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, float) and not math.isfinite(current):
            return True
        if isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return False


def require_stored_json_depth(payload: bytes) -> None:
    """Refuse excessive nesting before recursive decoding, ignoring string data."""
    text = payload.decode(json.detect_encoding(payload))
    if _json_nesting_exceeds(text, MAX_STORED_JSON_DEPTH):
        raise ValueError("JSON payload nesting is too deep")


def _json_nesting_exceeds(raw_content: str, maximum: int) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for character in raw_content:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > maximum:
                return True
        elif character in "]}":
            depth = max(0, depth - 1)
    return False


def _json_locators(value: Any, maximum_nodes: int) -> list[SourceLocator] | None:
    locators: list[SourceLocator] = []
    stack: list[tuple[str, Any]] = [("/", value)]
    nodes = 0
    while stack:
        pointer, current = stack.pop()
        nodes += 1
        if nodes > maximum_nodes:
            return None
        if isinstance(current, dict):
            for key, child in reversed(list(current.items())):
                escaped = str(key).replace("~", "~0").replace("/", "~1")
                child_pointer = f"/{escaped}" if pointer == "/" else f"{pointer}/{escaped}"
                stack.append((child_pointer, child))
        elif isinstance(current, list):
            for index in range(len(current) - 1, -1, -1):
                child_pointer = f"/{index}" if pointer == "/" else f"{pointer}/{index}"
                stack.append((child_pointer, current[index]))
        else:
            if len(pointer) > 2_048:
                return None
            locators.append(SourceLocator(locator=pointer))
    if not locators:
        locators.append(SourceLocator(locator="/"))
    return locators


def _parse_xml(
    raw_content: str,
    limits: PromptParseLimits,
) -> tuple[XmlNode | None, list[SourceLocator], PromptDiagnostic | None]:
    try:
        root = SafeElementTree.fromstring(
            raw_content,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DefusedXmlException, ParseError, ValueError):
        return (
            None,
            [],
            PromptDiagnostic(
                code="xml_unsafe_or_malformed",
                message="Declared XML was malformed or used a disabled XML feature.",
            ),
        )

    stack: list[tuple[Any, int, str]] = [(root, 1, f"/{root.tag}[1]")]
    locators: list[SourceLocator] = []
    nodes = 0
    while stack:
        element, depth, xpath = stack.pop()
        nodes += 1
        if depth > limits.max_nesting or nodes > limits.max_nodes:
            return (
                None,
                [],
                PromptDiagnostic(
                    code="xml_limit_exceeded",
                    message="XML structure exceeds the configured safe limits.",
                ),
            )
        if len(xpath) > 2_048 or len(element.tag) > 1_024:
            return (
                None,
                [],
                PromptDiagnostic(
                    code="xml_limit_exceeded",
                    message="XML structure exceeds the configured safe limits.",
                ),
            )
        locators.append(SourceLocator(locator=xpath))
        sibling_counts: dict[str, int] = {}
        children_with_paths: list[tuple[Any, int, str]] = []
        for child in list(element):
            sibling_counts[child.tag] = sibling_counts.get(child.tag, 0) + 1
            child_path = f"{xpath}/{child.tag}[{sibling_counts[child.tag]}]"
            children_with_paths.append((child, depth + 1, child_path))
        stack.extend(reversed(children_with_paths))
    try:
        parsed = _xml_node(root)
    except (RecursionError, ValidationError):
        return (
            None,
            [],
            PromptDiagnostic(
                code="xml_limit_exceeded",
                message="XML structure exceeds the configured safe limits.",
            ),
        )
    return parsed, locators, None


def _xml_node(element: Any) -> XmlNode:
    return XmlNode(
        tag=element.tag,
        attributes=dict(element.attrib),
        text=element.text,
        children=tuple(_xml_node(child) for child in list(element)),
    )


def _parse_tags(
    raw_content: str,
    limits: PromptParseLimits,
) -> tuple[list[TagToken] | None, list[SourceLocator], PromptDiagnostic | None]:
    segments = TAG_DELIMITER_PATTERN.split(raw_content)
    if any(segment.strip() for segment in segments) and any(
        not segment.strip() for segment in segments
    ):
        return (
            None,
            [],
            PromptDiagnostic(
                code="tags_malformed",
                message="Declared tags contain an empty delimited segment.",
            ),
        )
    tokens: list[TagToken] = []
    locators: list[SourceLocator] = []
    for match in _TAG_PATTERN.finditer(raw_content):
        segment = match.group(0)
        leading = len(segment) - len(segment.lstrip())
        trailing_end = len(segment.rstrip())
        if trailing_end <= leading:
            continue
        start = match.start() + leading
        end = match.start() + trailing_end
        token = TagToken(value=raw_content[start:end], start=start, end=end)
        tokens.append(token)
        locators.append(SourceLocator(locator=f"tag[{len(tokens)}]", start=start, end=end))
        if len(tokens) > limits.max_nodes:
            return (
                None,
                [],
                PromptDiagnostic(
                    code="tags_limit_exceeded",
                    message="Tag count exceeds the configured safe limit.",
                ),
            )
    return tokens, locators, None


def _detect_opaque_format(raw_content: str) -> PromptFormat:
    stripped = raw_content.lstrip()
    if stripped.startswith(("{", "[")):
        return PromptFormat.JSON
    if stripped.startswith("<"):
        return PromptFormat.XML
    return PromptFormat.OPAQUE


def _default_content_type(prompt_format: PromptFormat) -> str:
    return {
        PromptFormat.NATURAL_LANGUAGE: "text/plain",
        PromptFormat.TAGS: "text/x-tags",
        PromptFormat.JSON: "application/json",
        PromptFormat.XML: "application/xml",
        PromptFormat.OPAQUE: "application/octet-stream",
    }[prompt_format]
