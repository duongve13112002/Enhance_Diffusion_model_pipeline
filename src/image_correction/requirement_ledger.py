"""Trusted, source-bound requirement ledger contracts and structured extraction."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.audit_plan import RequirementKind
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, TagToken, XmlNode

LEDGER_CONTRACT_VERSION: Literal["1"] = "1"
MAX_LEDGER_REQUIREMENTS = 512
MAX_LEDGER_TEXT = 4_096

# These are safety-bound grammatical operators, not domain vocabulary or user settings.
_SEMANTIC_TOKEN = re.compile(r"\b[\w'-]+\b", re.UNICODE)
_NOMINAL_DETERMINERS = frozenset({"a", "an", "the", "this", "that", "these", "those"})
_COUNT_OPERATORS = frozenset(
    {
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "dozen",
        "exactly",
    }
)
_NEGATION_OPERATORS = frozenset({"no", "not", "never", "without"})
_RELATION_OPERATOR_SEQUENCES = (
    ("in", "front", "of"),
    ("next", "to"),
    ("to", "the", "left", "of"),
    ("to", "the", "right", "of"),
    ("above",),
    ("across",),
    ("behind",),
    ("below",),
    ("beneath",),
    ("beside",),
    ("between",),
    ("inside",),
    ("near",),
    ("on",),
    ("opposite",),
    ("outside",),
    ("over",),
    ("under",),
)
_IDENTITY_INTRODUCERS = frozenset({"called", "named"})
_COPULAR_AUXILIARIES = frozenset({"am", "are", "be", "been", "being", "is", "was", "were"})
_BINDING_CONTEXT_TOKENS = _NOMINAL_DETERMINERS | _COPULAR_AUXILIARIES
_GLOBAL_SCOPE_NOUNS = frozenset(
    {"background", "composition", "foreground", "frame", "image", "lighting", "scene"}
)
_NOMINAL_BOUNDARY_OPERATORS = frozenset({"with"} | _IDENTITY_INTRODUCERS | _COPULAR_AUXILIARIES)
_CLAUSE_JOINERS = frozenset({"and", "but", "or", "while"})
_HARD_CLAUSE_SEPARATOR = re.compile(r"[.!?;]+")
_MIN_COMPOSITE_SOURCE_TOKENS = 2
_MIN_PROCESS_TOKEN_LENGTH = 5
_PROCESS_SUFFIXES = ("ing",)
_COPULAR_PARTICIPLE_SUFFIXES = ("ing", "ed")


@dataclass(frozen=True, slots=True)
class _SemanticCue:
    kind: RequirementKind
    start: int
    end: int


class LedgerModel(BaseModel):
    """Immutable model used at the trusted planner boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class LedgerStatus(StrEnum):
    COMPLETE = "complete"
    NEEDS_REVIEW = "needs_review"


class ExtractionMethod(StrEnum):
    STRUCTURED = "structured"
    QWEN = "qwen"
    GEMINI_FLASH_LITE = "gemini_flash_lite"


class PlannerAttemptKind(StrEnum):
    NORMAL = "normal"
    REPAIR = "repair"
    REEVALUATION = "reevaluation"
    FALLBACK = "fallback"


class PlannerAttemptOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    RESPONSE_FAILURE = "response_failure"
    SCHEMA_FAILURE = "schema_failure"
    DOMAIN_FAILURE = "domain_failure"
    INCOMPLETE_COVERAGE = "incomplete_coverage"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    RATE_LIMITED = "rate_limited"
    SAFETY_BLOCKED = "safety_blocked"
    PROVIDER_FAILURE = "provider_failure"


class LedgerDiagnostic(LedgerModel):
    code: RegistryId
    message: Annotated[str, Field(min_length=1, max_length=256)]


class PlannerAttemptEvidence(LedgerModel):
    """Redacted provider evidence; raw prompts and responses are never stored here."""

    provider_id: RegistryId
    model_id: RegistryId
    attempt: PlannerAttemptKind
    outcome: PlannerAttemptOutcome
    response_sha256: Sha256Digest | None = None


class RequirementSourceSpan(LedgerModel):
    """Exact authoritative source evidence for one requirement."""

    prompt_id: RegistryId
    prompt_sha256: Sha256Digest
    locator: Annotated[str, Field(min_length=1, max_length=2_048)]
    start: StrictInt | None = Field(default=None, ge=0)
    end: StrictInt | None = Field(default=None, ge=0)
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]
    excerpt_sha256: Sha256Digest
    extraction_method: ExtractionMethod
    provider_id: RegistryId | None = None

    @field_validator("excerpt")
    @classmethod
    def excerpt_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirement source excerpt must not be blank")
        return value

    @model_validator(mode="after")
    def validate_span_and_provenance(self) -> Self:
        if (self.start is None) != (self.end is None):
            raise ValueError("source offsets must be supplied together")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("source offsets must identify a non-empty span")
        if hashlib.sha256(self.excerpt.encode("utf-8")).hexdigest() != self.excerpt_sha256:
            raise ValueError("source excerpt hash does not match")
        provider_authored = self.extraction_method is not ExtractionMethod.STRUCTURED
        if provider_authored != (self.provider_id is not None):
            raise ValueError("only provider-authored requirements identify a provider")
        return self


class LedgerRequirement(LedgerModel):
    id: RegistryId
    kind: RequirementKind
    text: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT)]
    mandatory: Literal[True] = True
    source: RequirementSourceSpan
    depends_on: Annotated[
        tuple[RegistryId, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]

    @field_validator("text")
    @classmethod
    def text_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirement text must not be blank")
        return value

    @field_validator("depends_on")
    @classmethod
    def dependencies_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("requirement dependencies must be unique")
        return value


class RequirementLedger(LedgerModel):
    """Canonical mandatory obligations whose IDs are application-owned and stable."""

    contract_version: Literal["1"] = LEDGER_CONTRACT_VERSION
    stage: Literal["requirement_ledger"] = "requirement_ledger"
    ledger_id: RegistryId
    original_prompt_id: RegistryId
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_id: RegistryId | None = None
    enhanced_prompt_sha256: Sha256Digest | None = None
    status: LedgerStatus
    requirements: Annotated[
        tuple[LedgerRequirement, ...], Field(max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    diagnostics: Annotated[
        tuple[LedgerDiagnostic, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]
    planner_attempts: Annotated[tuple[PlannerAttemptEvidence, ...], Field(default=(), max_length=3)]

    @model_validator(mode="after")
    def validate_complete_graph(self) -> Self:
        if (self.enhanced_prompt_id is None) != (self.enhanced_prompt_sha256 is None):
            raise ValueError("enhanced prompt identity and digest must be supplied together")
        if self.enhanced_prompt_id == self.original_prompt_id:
            raise ValueError("original and enhanced prompts require distinct provenance IDs")
        requirement_ids = [item.id for item in self.requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("ledger requirement IDs must be unique")
        known = set(requirement_ids)
        graph: dict[str, tuple[str, ...]] = {}
        for item in self.requirements:
            if (
                item.source.prompt_id != self.original_prompt_id
                or item.source.prompt_sha256 != self.original_prompt_sha256
            ):
                raise ValueError("ledger requirements must come from the original prompt")
            if item.id in item.depends_on:
                raise ValueError("ledger requirements may not depend on themselves")
            if not set(item.depends_on).issubset(known):
                raise ValueError("ledger requirement dependency is unknown")
            graph[item.id] = item.depends_on
        _require_acyclic(graph)
        if self.status is LedgerStatus.COMPLETE:
            if not self.requirements:
                raise ValueError("a complete ledger requires at least one requirement")
            if self.diagnostics:
                raise ValueError("a complete ledger cannot retain unresolved diagnostics")
        elif not self.diagnostics:
            raise ValueError("an incomplete ledger requires a review diagnostic")
        attempt_pairs = [(item.provider_id, item.attempt) for item in self.planner_attempts]
        if len(attempt_pairs) != len(set(attempt_pairs)):
            raise ValueError("planner attempts must be unique per provider and attempt kind")
        return self

    @property
    def sha256(self) -> str:
        """Return a deterministic digest used to bind later observations."""

        payload = self.model_dump(mode="json", exclude={"planner_attempts"})
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class RequirementDraft(LedgerModel):
    """Provider response shape before application-owned IDs are minted."""

    kind: RequirementKind
    text: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT)]
    source_excerpt: Annotated[str, Field(min_length=1, max_length=MAX_LEDGER_TEXT, repr=False)]
    source_start: StrictInt | None = Field(default=None, ge=0)
    source_end: StrictInt | None = Field(default=None, ge=0)
    source_locator: Annotated[str, Field(min_length=1, max_length=2_048)]
    depends_on_indices: Annotated[
        tuple[StrictInt, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]

    @field_validator("text", "source_excerpt")
    @classmethod
    def text_fields_are_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("planner requirement text must not be blank")
        return value

    @model_validator(mode="after")
    def validate_offsets(self) -> Self:
        if (self.source_start is None) != (self.source_end is None):
            raise ValueError("planner source offsets must be supplied together")
        if (
            self.source_start is not None
            and self.source_end is not None
            and self.source_end <= self.source_start
        ):
            raise ValueError("planner source offsets must identify a non-empty span")
        if len(self.depends_on_indices) != len(set(self.depends_on_indices)):
            raise ValueError("planner dependency indices must be unique")
        return self


class RequirementPlannerPayload(LedgerModel):
    """Strict text-output schema shared by local and external planner providers."""

    contract_version: Literal["1"] = LEDGER_CONTRACT_VERSION
    stage: Literal["requirement_planning"] = "requirement_planning"
    requirements: Annotated[tuple[RequirementDraft, ...], Field(max_length=MAX_LEDGER_REQUIREMENTS)]
    coverage_complete: StrictBool
    unresolved_reasons: Annotated[
        tuple[RegistryId, ...], Field(default=(), max_length=MAX_LEDGER_REQUIREMENTS)
    ]

    @model_validator(mode="after")
    def validate_coverage_claim(self) -> Self:
        if len(self.unresolved_reasons) != len(set(self.unresolved_reasons)):
            raise ValueError("planner unresolved reasons must be unique")
        if self.coverage_complete:
            if not self.requirements:
                raise ValueError("complete planner coverage requires requirements")
            if self.unresolved_reasons:
                raise ValueError("complete planner coverage cannot retain unresolved reasons")
        elif not self.unresolved_reasons:
            raise ValueError("incomplete planner coverage requires a reason")
        for index, item in enumerate(self.requirements):
            if index in item.depends_on_indices:
                raise ValueError("planner requirements may not depend on themselves")
            if any(
                dependency < 0 or dependency >= len(self.requirements)
                for dependency in item.depends_on_indices
            ):
                raise ValueError("planner dependency index is out of range")
        return self


def build_structured_requirement_ledger(
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None = None,
) -> RequirementLedger:
    """Extract only lossless, explicitly typed structured obligations."""

    _validate_prompt_roles(original, enhanced)
    requirements: list[LedgerRequirement] = []
    diagnostics: list[LedgerDiagnostic] = []
    if original.parse_status.value != "parsed":
        diagnostics.append(
            LedgerDiagnostic(
                code="source_not_losslessly_parsed",
                message="The authoritative prompt was not parsed losslessly.",
            )
        )
    elif original.declared_format is PromptFormat.TAGS:
        requirements, diagnostics = _extract_typed_tags(original)
    elif original.declared_format is PromptFormat.JSON:
        requirements, diagnostics = _extract_json(original)
    elif original.declared_format is PromptFormat.XML:
        requirements, diagnostics = _extract_xml(original)
    else:
        diagnostics.append(
            LedgerDiagnostic(
                code="unstructured_prompt_requires_planner",
                message="Natural-language or opaque content requires a bounded planner.",
            )
        )
    if requirements and not diagnostics:
        bindings = tuple(
            (
                item.source.start,
                item.source.end,
                item.kind,
            )
            for item in requirements
            if item.source.start is not None and item.source.end is not None
        )
        if not semantic_decomposition_is_complete(
            original.raw_content,
            bindings,
            provider_authored=False,
        ):
            diagnostics.append(_semantic_decomposition_diagnostic())
    status = (
        LedgerStatus.COMPLETE if requirements and not diagnostics else LedgerStatus.NEEDS_REVIEW
    )
    return RequirementLedger(
        ledger_id=_ledger_id(original.sha256),
        original_prompt_id=original.prompt_id,
        original_prompt_sha256=original.sha256,
        enhanced_prompt_id=None if enhanced is None else enhanced.prompt_id,
        enhanced_prompt_sha256=None if enhanced is None else enhanced.sha256,
        status=status,
        requirements=tuple(requirements),
        diagnostics=tuple(diagnostics),
        planner_attempts=(),
    )


def ledger_from_planner_payload(
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    payload: RequirementPlannerPayload,
    extraction_method: ExtractionMethod,
    provider_id: str,
    attempts: tuple[PlannerAttemptEvidence, ...],
) -> RequirementLedger:
    """Validate provider source bindings and mint stable application IDs."""

    _validate_prompt_roles(original, enhanced)
    if extraction_method is ExtractionMethod.STRUCTURED:
        raise ValueError("provider payloads require a provider extraction method")
    provisional: list[tuple[RequirementDraft, RequirementSourceSpan, str]] = []
    for draft in payload.requirements:
        start, end = _validated_provider_span(original.raw_content, draft)
        source = _source(
            original,
            locator=draft.source_locator,
            excerpt=draft.source_excerpt,
            start=start,
            end=end,
            method=extraction_method,
            provider_id=provider_id,
        )
        canonical_text = draft.source_excerpt
        requirement_id = _requirement_id(
            original.sha256,
            source.locator,
            draft.kind,
            canonical_text,
        )
        provisional.append((draft, source, requirement_id))
    identifiers = [item[2] for item in provisional]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("planner requirements collapse to duplicate stable IDs")
    semantic_bindings: list[tuple[int, int, RequirementKind]] = []
    for draft, source, _requirement_id_value in provisional:
        if source.start is None or source.end is None:
            raise ValueError("provider requirements require exact source offsets")
        semantic_bindings.append((source.start, source.end, draft.kind))
    semantic_coverage_complete = semantic_decomposition_is_complete(
        original.raw_content,
        semantic_bindings,
        provider_authored=True,
    )
    requirements = tuple(
        LedgerRequirement(
            id=requirement_id,
            kind=draft.kind,
            text=source.excerpt,
            source=source,
            depends_on=tuple(identifiers[index] for index in draft.depends_on_indices),
        )
        for draft, source, requirement_id in provisional
    )
    diagnostics: tuple[LedgerDiagnostic, ...]
    if payload.coverage_complete and not semantic_coverage_complete:
        diagnostics = (_semantic_decomposition_diagnostic(),)
    elif payload.coverage_complete:
        diagnostics = ()
    else:
        diagnostics = tuple(
            LedgerDiagnostic(
                code=reason,
                message="The planner reported incomplete authoritative-prompt coverage.",
            )
            for reason in payload.unresolved_reasons
        )
    complete = payload.coverage_complete and semantic_coverage_complete
    return RequirementLedger(
        ledger_id=_ledger_id(original.sha256),
        original_prompt_id=original.prompt_id,
        original_prompt_sha256=original.sha256,
        enhanced_prompt_id=None if enhanced is None else enhanced.prompt_id,
        enhanced_prompt_sha256=None if enhanced is None else enhanced.sha256,
        status=(LedgerStatus.COMPLETE if complete else LedgerStatus.NEEDS_REVIEW),
        requirements=requirements,
        diagnostics=diagnostics,
        planner_attempts=attempts,
    )


_JSON_KIND_KEYS: Mapping[str, RequirementKind] = {
    "entity": RequirementKind.ENTITY,
    "object": RequirementKind.ENTITY,
    "subject": RequirementKind.ENTITY,
    "attribute": RequirementKind.ATTRIBUTE,
    "detail": RequirementKind.ATTRIBUTE,
    "count": RequirementKind.COUNT,
    "identity": RequirementKind.IDENTITY,
    "relation": RequirementKind.RELATION,
    "event": RequirementKind.EVENT,
    "action": RequirementKind.EVENT,
    "global": RequirementKind.GLOBAL,
    "scene": RequirementKind.GLOBAL,
    "context": RequirementKind.GLOBAL,
    "negative": RequirementKind.NEGATIVE,
    "negation": RequirementKind.NEGATIVE,
    "forbidden": RequirementKind.NEGATIVE,
}


def _extract_typed_tags(
    original: PromptEnvelope,
) -> tuple[list[LedgerRequirement], list[LedgerDiagnostic]]:
    parsed = original.parsed_content
    if not isinstance(parsed, tuple):
        return [], [_untyped_diagnostic()]
    requirements: list[LedgerRequirement] = []
    diagnostics: list[LedgerDiagnostic] = []
    for index, token in enumerate(parsed, start=1):
        if not isinstance(token, TagToken):
            diagnostics.append(_untyped_diagnostic())
            continue
        separator = ":" if ":" in token.value else "=" if "=" in token.value else None
        if separator is None:
            diagnostics.append(_untyped_diagnostic())
            continue
        kind_text, value = token.value.split(separator, 1)
        kind = _JSON_KIND_KEYS.get(kind_text.strip().casefold())
        if kind is None or not value.strip():
            diagnostics.append(_untyped_diagnostic())
            continue
        text = value.strip()
        value_offset = token.value.index(value) + (len(value) - len(value.lstrip()))
        start = token.start + value_offset
        end = start + len(text)
        requirements.append(
            _structured_requirement(
                original,
                kind=kind,
                text=text,
                locator=f"tag[{index}]",
                excerpt=text,
                start=start,
                end=end,
            )
        )
    return requirements, _unique_diagnostics(diagnostics)


def _extract_json(
    original: PromptEnvelope,
) -> tuple[list[LedgerRequirement], list[LedgerDiagnostic]]:
    value = original.parsed_content
    if not isinstance(value, (Mapping, tuple)):
        return [], [_untyped_diagnostic()]
    found: list[tuple[RequirementKind, str, str]] = []
    diagnostics: list[LedgerDiagnostic] = []

    def visit(current: Any, pointer: str, key_kind: RequirementKind | None = None) -> None:
        if isinstance(current, Mapping):
            if set(current).issuperset({"kind", "text"}):
                try:
                    kind = RequirementKind(str(current["kind"]))
                except (TypeError, ValueError):
                    diagnostics.append(_untyped_diagnostic())
                    return
                text = current.get("text")
                if not isinstance(text, str) or not text.strip():
                    diagnostics.append(_untyped_diagnostic())
                    return
                found.append((kind, text, f"{pointer}/text"))
                return
            for key, child in current.items():
                escaped = str(key).replace("~", "~0").replace("/", "~1")
                child_pointer = f"/{escaped}" if pointer == "/" else f"{pointer}/{escaped}"
                child_kind = _JSON_KIND_KEYS.get(str(key).casefold())
                visit(child, child_pointer, child_kind)
            return
        if isinstance(current, tuple):
            for index, child in enumerate(current):
                child_pointer = f"/{index}" if pointer == "/" else f"{pointer}/{index}"
                visit(child, child_pointer, key_kind)
            return
        if isinstance(current, str) and current.strip() and key_kind is not None:
            found.append((key_kind, current, pointer))
        elif current is not None:
            diagnostics.append(_untyped_diagnostic())

    visit(value, "/")
    requirements = [
        _structured_requirement_from_excerpt(original, kind=kind, text=text, locator=locator)
        for kind, text, locator in found
    ]
    if not requirements:
        diagnostics.append(_untyped_diagnostic())
    return requirements, _unique_diagnostics(diagnostics)


def _extract_xml(
    original: PromptEnvelope,
) -> tuple[list[LedgerRequirement], list[LedgerDiagnostic]]:
    root = original.parsed_content
    if not isinstance(root, XmlNode):
        return [], [_untyped_diagnostic()]
    requirements: list[LedgerRequirement] = []
    diagnostics: list[LedgerDiagnostic] = []

    def visit(node: XmlNode, xpath: str) -> None:
        text = "" if node.text is None else node.text.strip()
        kind_value = node.attributes.get("kind")
        kind: RequirementKind | None = None
        if kind_value is not None:
            try:
                kind = RequirementKind(kind_value)
            except ValueError:
                diagnostics.append(_untyped_diagnostic())
        if kind is None:
            kind = _JSON_KIND_KEYS.get(node.tag.casefold())
        if text:
            if kind is None:
                diagnostics.append(_untyped_diagnostic())
            else:
                requirements.append(
                    _structured_requirement_from_excerpt(
                        original,
                        kind=kind,
                        text=text,
                        locator=xpath,
                    )
                )
        sibling_counts: dict[str, int] = {}
        for child in node.children:
            sibling_counts[child.tag] = sibling_counts.get(child.tag, 0) + 1
            visit(child, f"{xpath}/{child.tag}[{sibling_counts[child.tag]}]")

    visit(root, f"/{root.tag}[1]")
    if not requirements:
        diagnostics.append(_untyped_diagnostic())
    return requirements, _unique_diagnostics(diagnostics)


def _structured_requirement_from_excerpt(
    original: PromptEnvelope,
    *,
    kind: RequirementKind,
    text: str,
    locator: str,
) -> LedgerRequirement:
    start = original.raw_content.find(text)
    if start < 0:
        start_value: int | None = None
        end_value: int | None = None
    else:
        start_value = start
        end_value = start + len(text)
    return _structured_requirement(
        original,
        kind=kind,
        text=text,
        locator=locator,
        excerpt=text,
        start=start_value,
        end=end_value,
    )


def _structured_requirement(
    original: PromptEnvelope,
    *,
    kind: RequirementKind,
    text: str,
    locator: str,
    excerpt: str,
    start: int | None,
    end: int | None,
) -> LedgerRequirement:
    source = _source(
        original,
        locator=locator,
        excerpt=excerpt,
        start=start,
        end=end,
        method=ExtractionMethod.STRUCTURED,
    )
    return LedgerRequirement(
        id=_requirement_id(original.sha256, locator, kind, text),
        kind=kind,
        text=text,
        source=source,
        depends_on=(),
    )


def _source(
    original: PromptEnvelope,
    *,
    locator: str,
    excerpt: str,
    start: int | None,
    end: int | None,
    method: ExtractionMethod,
    provider_id: str | None = None,
) -> RequirementSourceSpan:
    if start is not None and end is not None and original.raw_content[start:end] != excerpt:
        raise ValueError("source offsets do not match the authoritative prompt")
    return RequirementSourceSpan(
        prompt_id=original.prompt_id,
        prompt_sha256=original.sha256,
        locator=locator,
        start=start,
        end=end,
        excerpt=excerpt,
        excerpt_sha256=hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
        extraction_method=method,
        provider_id=provider_id,
    )


def _validated_provider_span(raw: str, draft: RequirementDraft) -> tuple[int, int]:
    if draft.source_start is not None and draft.source_end is not None:
        if (
            draft.source_end > len(raw)
            or raw[draft.source_start : draft.source_end] != draft.source_excerpt
        ):
            raise ValueError("planner source offsets do not match the authoritative prompt")
        return draft.source_start, draft.source_end
    starts = list(_all_occurrences(raw, draft.source_excerpt))
    if len(starts) != 1:
        raise ValueError("planner source excerpt requires unambiguous exact offsets")
    return starts[0], starts[0] + len(draft.source_excerpt)


def _all_occurrences(text: str, fragment: str) -> Iterable[int]:
    start = 0
    while True:
        index = text.find(fragment, start)
        if index < 0:
            return
        yield index
        start = index + 1


def _validate_prompt_roles(original: PromptEnvelope, enhanced: PromptEnvelope | None) -> None:
    if original.role is not PromptRole.ORIGINAL or not original.authoritative:
        raise ValueError("the ledger requires an authoritative original prompt")
    if enhanced is not None and (
        enhanced.role is not PromptRole.ENHANCED or enhanced.authoritative
    ):
        raise ValueError("the enhanced prompt must remain non-authoritative")
    if enhanced is not None and enhanced.prompt_id == original.prompt_id:
        raise ValueError("original and enhanced prompts require distinct provenance IDs")


def semantic_decomposition_is_complete(
    source_text: str,
    bindings: Iterable[tuple[int, int, RequirementKind]],
    *,
    provider_authored: bool,
) -> bool:
    """Require deterministic semantic cues to have localized, kind-correct bindings.

    The validator recognizes only grammatical and visual-scope operators. It does
    not infer object classes or semantic facts from domain vocabulary. Ambiguous
    compound text therefore remains reviewable instead of being accepted as one
    catch-all requirement.
    """

    normalized_bindings = tuple(bindings)
    if not normalized_bindings:
        return False
    meaningful_tokens = tuple(_SEMANTIC_TOKEN.finditer(source_text))
    cues = _semantic_cues(source_text)
    if (
        provider_authored
        and len(meaningful_tokens) >= _MIN_COMPOSITE_SOURCE_TOKENS
        and (not cues or _contains_non_ascii_letters(source_text))
    ):
        return False
    semantic_start = meaningful_tokens[0].start() if meaningful_tokens else 0
    semantic_end = meaningful_tokens[-1].end() if meaningful_tokens else len(source_text)
    for start, end, _kind in normalized_bindings:
        if start < 0 or end <= start or end > len(source_text):
            return False
        if provider_authored and (
            len(meaningful_tokens) >= _MIN_COMPOSITE_SOURCE_TOKENS
            and start <= semantic_start
            and end >= semantic_end
        ):
            return False
        if provider_authored and _binding_crosses_clause_boundary(source_text, start, end):
            return False

    if provider_authored:
        bound_cue_indexes: set[int] = set()
        for start, end, kind in normalized_bindings:
            enclosed_cues = tuple(
                (index, cue)
                for index, cue in enumerate(cues)
                if start <= cue.start and cue.end <= end
            )
            if len(enclosed_cues) != 1:
                return False
            cue_index, cue = enclosed_cues[0]
            if (
                cue.kind is not kind
                or cue_index in bound_cue_indexes
                or not _binding_has_only_allowed_context(source_text, start, end, cue)
            ):
                return False
            bound_cue_indexes.add(cue_index)
        return len(bound_cue_indexes) == len(cues)

    return all(
        any(
            kind is cue.kind
            and start <= cue.start
            and cue.end <= end
            and sum(
                1
                for other in cues
                if start <= other.start
                and other.end <= end
                and (provider_authored or other.kind is cue.kind)
            )
            == 1
            for start, end, kind in normalized_bindings
        )
        for cue in cues
    )


def _binding_has_only_allowed_context(
    source_text: str,
    start: int,
    end: int,
    cue: _SemanticCue,
) -> bool:
    """Reject content words hidden inside another semantic cue's binding."""

    outside_content: list[re.Match[str]] = []
    for token in _SEMANTIC_TOKEN.finditer(source_text, start, end):
        if cue.start <= token.start() and token.end() <= cue.end:
            continue
        if token.group(0).casefold() in _BINDING_CONTEXT_TOKENS:
            continue
        outside_content.append(token)
    if cue.kind in {RequirementKind.COUNT, RequirementKind.NEGATIVE}:
        return len(outside_content) == 1 and outside_content[0].start() >= cue.end
    return not outside_content


def _contains_non_ascii_letters(value: str) -> bool:
    return any(character.isalpha() and not character.isascii() for character in value)


def _semantic_cues(source_text: str) -> tuple[_SemanticCue, ...]:
    tokens = tuple(_SEMANTIC_TOKEN.finditer(source_text))
    values = tuple(token.group(0).casefold() for token in tokens)
    cues: list[_SemanticCue] = []

    index = 0
    while index < len(tokens):
        value = values[index]
        if value in _COUNT_OPERATORS or value.isdecimal():
            end_index = index
            while end_index + 1 < len(tokens):
                following = values[end_index + 1]
                if following not in _COUNT_OPERATORS and not following.isdecimal():
                    break
                end_index += 1
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.COUNT,
                    start=tokens[index].start(),
                    end=tokens[end_index].end(),
                )
            )
            index = end_index + 1
            continue
        if value in _NEGATION_OPERATORS:
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.NEGATIVE,
                    start=tokens[index].start(),
                    end=tokens[index].end(),
                )
            )
        index += 1

    relation_starts: set[int] = set()
    for token_index in range(len(tokens)):
        for sequence in _RELATION_OPERATOR_SEQUENCES:
            if values[token_index : token_index + len(sequence)] != sequence:
                continue
            relation_starts.add(token_index)
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.RELATION,
                    start=tokens[token_index].start(),
                    end=tokens[token_index + len(sequence) - 1].end(),
                )
            )
            break

    event_indices: set[int] = set()
    for token_index, value in enumerate(values):
        has_process_suffix = (
            len(value) >= _MIN_PROCESS_TOKEN_LENGTH
            and value.endswith(_PROCESS_SUFFIXES)
            and value not in _GLOBAL_SCOPE_NOUNS
        )
        follows_copula = (
            token_index > 0
            and values[token_index - 1] in _COPULAR_AUXILIARIES
            and len(value) >= _MIN_PROCESS_TOKEN_LENGTH
            and value.endswith(_COPULAR_PARTICIPLE_SUFFIXES)
        )
        if has_process_suffix or follows_copula:
            event_indices.add(token_index)
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.EVENT,
                    start=tokens[token_index].start(),
                    end=tokens[token_index].end(),
                )
            )

    for token_index, value in enumerate(values):
        if value in _IDENTITY_INTRODUCERS and token_index + 1 < len(tokens):
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.IDENTITY,
                    start=tokens[token_index].start(),
                    end=tokens[token_index + 1].end(),
                )
            )
        if value in _GLOBAL_SCOPE_NOUNS:
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.GLOBAL,
                    start=tokens[token_index].start(),
                    end=tokens[token_index].end(),
                )
            )

    for token_index, value in enumerate(values):
        if value not in _NOMINAL_DETERMINERS:
            continue
        phrase_start = token_index + 1
        phrase_end = phrase_start
        while phrase_end < len(tokens):
            if phrase_end in relation_starts or phrase_end in event_indices:
                break
            candidate = values[phrase_end]
            if (
                candidate in _NOMINAL_DETERMINERS
                or candidate in _NOMINAL_BOUNDARY_OPERATORS
                or candidate in _CLAUSE_JOINERS
            ):
                break
            if phrase_end > phrase_start and _tokens_cross_punctuation(
                source_text,
                tokens[phrase_end - 1].end(),
                tokens[phrase_end].start(),
            ):
                break
            phrase_end += 1
        if phrase_end <= phrase_start:
            continue
        head_index = phrase_end - 1
        head_kind = (
            RequirementKind.GLOBAL
            if values[head_index] in _GLOBAL_SCOPE_NOUNS
            else RequirementKind.ENTITY
        )
        cues.append(
            _SemanticCue(
                kind=head_kind,
                start=tokens[head_index].start(),
                end=tokens[head_index].end(),
            )
        )
        modifier_indices = [
            item
            for item in range(phrase_start, head_index)
            if values[item] not in _COUNT_OPERATORS
            and values[item] not in _NEGATION_OPERATORS
            and not values[item].isdecimal()
        ]
        if modifier_indices:
            cues.append(
                _SemanticCue(
                    kind=RequirementKind.ATTRIBUTE,
                    start=tokens[modifier_indices[0]].start(),
                    end=tokens[modifier_indices[-1]].end(),
                )
            )

    unique = {(cue.kind, cue.start, cue.end): cue for cue in cues}
    ordered_keys = sorted(unique, key=lambda item: (item[1], item[2], item[0]))
    return tuple(unique[key] for key in ordered_keys)


def _tokens_cross_punctuation(source_text: str, left_end: int, right_start: int) -> bool:
    return bool(_HARD_CLAUSE_SEPARATOR.search(source_text[left_end:right_start]))


def _binding_crosses_clause_boundary(source_text: str, start: int, end: int) -> bool:
    excerpt = source_text[start:end]
    for separator in _HARD_CLAUSE_SEPARATOR.finditer(excerpt):
        if _SEMANTIC_TOKEN.search(excerpt[: separator.start()]) and _SEMANTIC_TOKEN.search(
            excerpt[separator.end() :]
        ):
            return True
    excerpt_tokens = tuple(_SEMANTIC_TOKEN.finditer(excerpt))
    for index, token in enumerate(excerpt_tokens):
        if token.group(0).casefold() not in _CLAUSE_JOINERS:
            continue
        if index > 0 and index + 1 < len(excerpt_tokens):
            return True
    return False


def _semantic_decomposition_diagnostic() -> LedgerDiagnostic:
    return LedgerDiagnostic(
        code="semantic_decomposition_incomplete",
        message="Deterministic source cues were not bound to atomic requirement kinds.",
    )


def _untyped_diagnostic() -> LedgerDiagnostic:
    return LedgerDiagnostic(
        code="structured_semantics_unresolved",
        message="Structured content contains an obligation whose kind is not explicit.",
    )


def _unique_diagnostics(values: list[LedgerDiagnostic]) -> list[LedgerDiagnostic]:
    by_code = {item.code: item for item in values}
    return list(by_code.values())


def _ledger_id(prompt_sha256: str) -> str:
    return f"ledger_{prompt_sha256[:24]}"


def _requirement_id(
    prompt_sha256: str,
    locator: str,
    kind: RequirementKind,
    text: str,
) -> str:
    encoded = f"{prompt_sha256}\x00{locator}\x00{kind.value}\x00{text}".encode()
    return f"req_{hashlib.sha256(encoded).hexdigest()[:24]}"


def _require_acyclic(graph: Mapping[str, tuple[str, ...]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ValueError("ledger requirement dependencies must be acyclic")
        if node in visited:
            return
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)
