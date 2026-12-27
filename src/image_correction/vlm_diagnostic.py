"""Evaluation-only Gemini diagnostic arm for the Qwen VLM stages (R2 WP9).

The arm answers one question: does a stronger hosted model follow the same stage
prompt, images and schema that Qwen receives? Every call is labelled third-party
evaluation evidence and is never a production fallback. The Qwen-first rule and
the planner backend binding (decision 1011) are untouched; nothing in the production service
composition imports this module.

Budget. Each logical call reserves one slot of the durable ``diagnostic`` role in
a project-local ``GeminiCallLedger`` before any network work, claims its single
transport attempt and settles a bounded outcome afterwards. A call at the cap is
refused without network work, and a ledger failure fails closed.

Evidence. Every stage result, for every arm, is written by the same writer: the
raw reply, the parsed JSON object, the shared validator's outcome, latency, token
usage and provider/model/stage labels. Refusals, blocks and schema failures are
recorded as failures; nothing is repaired or retried.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol, cast

import yaml
from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, TimeoutException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.call_limits import ledger_ceiling
from image_correction.config import (
    GEMINI_INLINE_REQUEST_BYTE_LIMIT,
    VLM_DIAGNOSTIC_STAGES,
    VlmDiagnosticSettings,
)
from image_correction.count_observation import change_of
from image_correction.gemini_call_ledger import (
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_client_pin import (
    gemini_retry_at,
    pinned_gemini_client_from_options,
    wait_for_gemini_retry,
)
from image_correction.gemini_flash_lite_planner import GEMINI_PLANNER_RUNTIME_REVISION
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.language_fields import ledger_count_readings
from image_correction.observation_audit import (
    ANCHOR_OBSERVE_REVISION,
    BOUND_CONSTRAINT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    observation_anchor_ids,
    parse_observations,
    render_observation_prompt,
)
from image_correction.observation_verify import (
    BOUND_CONSTRAINT_SYSTEM_TEXT,
    COUNT_SYSTEM_TEXT,
    SOURCE_COUNT_SYSTEM_TEXT,
    VERIFY_SYSTEM_TEXT,
    asks_count,
    asks_source,
    assemble_verification_payload,
    edit_revision,
    render_verification_user_text,
    verification_schema,
)
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.qwen_client import (
    InlineImageAttachment,
    QwenClient,
    QwenClientError,
    parse_single_json_object,
)
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptKind,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
    negative_requirement_label,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION,
    PlannerImage,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
    require_prompt_source_image,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.secrets import LoadedSecret
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationPayload,
    VerificationValidationContext,
)
from image_correction.vlm_prompts import ImageManifestEntry
from image_correction.vlm_provider_ids import PROVIDER_LOCAL
from image_correction.vlm_runtime import VlmStageRole
from image_correction.wait_limits import bounded_wait

# Artifact-bound: the SDK release whose request surface this client was checked against.
VLM_DIAGNOSTIC_RUNTIME_REVISION: Literal["google-genai-2.23.0"] = GEMINI_PLANNER_RUNTIME_REVISION
# v2 adds the projected provider schema and the provider's HTTP error status and message.
EVIDENCE_SCHEMA = "r2-wp9-vlm-diagnostic-call-v2"
DiagnosticArm = Literal["qwen_thinking_off", "qwen_thinking_on", "gemini_diagnostic"]
DIAGNOSTIC_ARMS: tuple[DiagnosticArm, ...] = (
    "qwen_thinking_off",
    "qwen_thinking_on",
    "gemini_diagnostic",
)
# Protocol-bound: bounded identifiers used in evidence paths and logical call IDs.
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
# Parser bound for a recorded validation message (the model's own reply text).
_MAX_ERROR_MESSAGE_CHARACTERS = 1_024
_LOGGER = logging.getLogger(__name__)

# The Gemini ``responseJsonSchema`` subset documented at
# https://ai.google.dev/gemini-api/docs/structured-output and in the
# GenerationConfig API reference. ``const`` becomes a one-value ``enum``.
_FORWARDED_SCHEMA_KEYWORDS = frozenset(
    {
        "$defs",
        "$ref",
        "type",
        "title",
        "description",
        "enum",
        "items",
        "prefixItems",
        "minimum",
        "maximum",
        "anyOf",
        "properties",
        "additionalProperties",
        "required",
    }
)
# Constraints Gemini does not document, or documents but rejects. They are dropped
# from the provider schema and re-checked on every arm's reply by
# ``check_schema_constraints`` and ``check_structural_constraints``.
# ``minItems``/``maxItems`` are documented, but gemini-3.1-flash-lite answered the
# planner schema with HTTP 400 INVALID_ARGUMENT until they were left out
# (runs/wp9-gemini-diagnostic/probe-*, 2026-09-26).
_LOCAL_ONLY_SCHEMA_KEYWORDS = frozenset(
    {
        "default",
        "pattern",
        "minItems",
        "maxItems",
        "minLength",
        "maxLength",
        "uniqueItems",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
    }
)
_SAFETY_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "PROHIBITED_CONTENT",
        "BLOCKLIST",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_RECITATION",
    }
)


class DiagnosticOutcome(StrEnum):
    """Bounded outcome of one diagnostic stage call."""

    VALID = "valid"
    SCHEMA_INVALID = "schema_invalid"
    REFUSED = "refused"
    RESPONSE_FAILURE = "response_failure"
    PROVIDER_FAILURE = "provider_failure"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CREDENTIAL_FAILURE = "credential_failure"
    REQUEST_REJECTED_LOCALLY = "request_rejected_locally"


class VlmDiagnosticError(RuntimeError):
    """The diagnostic cannot proceed safely; nothing further may be dispatched."""


class DiagnosticRoutingError(VlmDiagnosticError):
    """A stage was sent to a provider its configuration does not select."""


class DiagnosticSchemaError(ValueError):
    """A stage schema cannot be expressed in the documented Gemini subset."""


class SecretSource(Protocol):
    """The project secret loader surface this module needs."""

    def load(self, configured_path: str | Path) -> LoadedSecret: ...


class _AsyncModels(Protocol):
    async def generate_content(self, **kwargs: Any) -> Any: ...


class _AsyncClient(Protocol):
    @property
    def models(self) -> _AsyncModels: ...

    async def aclose(self) -> None: ...


class _GeminiClient(Protocol):
    @property
    def aio(self) -> _AsyncClient: ...

    def close(self) -> None: ...


class GeminiClientFactory(Protocol):
    def __call__(self, *, api_key: str, http_options: types.HttpOptions) -> _GeminiClient: ...


StageValidator = Callable[[Mapping[str, Any]], object]


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _require_identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{label} must match {_IDENTIFIER.pattern}")
    return value


@dataclass(frozen=True, slots=True, repr=False)
class VlmStageRequest:
    """One stage's exact prompt, ordered images and response schema.

    The same object is sent to every arm, so prompt revision, text, images and
    schema are identical by construction.
    """

    stage_role: VlmStageRole
    stage_name: str
    prompt_revision: str
    system_text: str
    user_text: str
    images: tuple[InlineImageAttachment, ...]
    response_schema_json: str

    def __post_init__(self) -> None:
        if self.stage_role not in VLM_DIAGNOSTIC_STAGES:
            raise ValueError("stage_role is not a diagnostic VLM stage")
        _require_identifier(self.stage_name, "stage_name")
        _require_identifier(self.prompt_revision, "prompt_revision")
        if not self.system_text.strip() or not self.user_text.strip():
            raise ValueError("stage prompt text must not be blank")
        if not all(isinstance(image, InlineImageAttachment) for image in self.images):
            raise TypeError("stage images must be validated inline attachments")
        image_ids = [image.image_id for image in self.images]
        if len(image_ids) != len(set(image_ids)):
            raise ValueError("stage image identifiers must be unique")
        schema = loads_bounded(self.response_schema_json, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(schema, dict) or _canonical_json(schema) != self.response_schema_json:
            raise ValueError("response schema must be canonical JSON of one object")

    @classmethod
    def build(
        cls,
        *,
        stage_role: VlmStageRole,
        stage_name: str,
        prompt_revision: str,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        response_schema: Mapping[str, Any],
    ) -> VlmStageRequest:
        return cls(
            stage_role=stage_role,
            stage_name=stage_name,
            prompt_revision=prompt_revision,
            system_text=system_text,
            user_text=user_text,
            images=tuple(images),
            response_schema_json=_canonical_json(dict(response_schema)),
        )

    def response_schema(self) -> dict[str, Any]:
        """Return a fresh copy of the stage schema."""

        return cast(
            dict[str, Any],
            loads_bounded(self.response_schema_json, max_depth=MAX_STORED_JSON_DEPTH),
        )

    @property
    def prompt_sha256(self) -> str:
        return _sha256_text(f"{self.prompt_revision}\n{self.system_text}\n{self.user_text}")

    @property
    def response_schema_sha256(self) -> str:
        return _sha256_text(self.response_schema_json)

    @property
    def image_bytes(self) -> int:
        return sum(len(image.data) for image in self.images)

    def image_manifest(self) -> list[dict[str, Any]]:
        return [
            {
                "order": order,
                "label": image.label,
                "image_id": image.image_id,
                "sha256": image.sha256,
                "media_type": image.media_type,
                "width": image.width,
                "height": image.height,
                "bytes": len(image.data),
            }
            for order, image in enumerate(self.images)
        ]

    def __repr__(self) -> str:
        return (
            f"VlmStageRequest(stage_role={self.stage_role!r}, stage_name={self.stage_name!r}, "
            f"prompt_revision={self.prompt_revision!r}, prompt_sha256={self.prompt_sha256!r}, "
            f"image_count={len(self.images)}, prompt=<redacted>)"
        )


@dataclass(frozen=True, slots=True)
class ProjectedSchema:
    """The provider-facing schema plus what the projection changed."""

    schema: dict[str, Any]
    sha256: str
    dropped_keywords: tuple[str, ...]
    converted_keywords: tuple[str, ...]


def project_gemini_response_schema(
    schema: Mapping[str, Any], *, omit: frozenset[str] = frozenset()
) -> ProjectedSchema:
    """Project a Qwen stage schema into the documented Gemini JSON Schema subset.

    Documented keywords pass unchanged, ``const`` becomes a one-value ``enum``, and
    the undocumented string/number constraints are dropped from the provider schema;
    ``evaluate_reply`` re-checks them against the original schema on every arm's
    reply. Anything else fails before any budget is reserved.

    ``omit`` names documented keyword groups (``PROVIDER_SCHEMA_OMISSIONS``) that a
    diagnostic run also leaves out, to locate a provider rejection. They are recorded
    as dropped and re-checked locally in the same way.
    """

    unknown = set(omit) - PROVIDER_SCHEMA_OMISSIONS
    if unknown:
        raise DiagnosticSchemaError(f"unknown provider schema omission {sorted(unknown)[0]!r}")
    dropped: set[str] = set()
    converted: set[str] = set()
    definitions = schema.get("$defs", {})
    if not isinstance(definitions, Mapping):
        raise DiagnosticSchemaError("schema definitions must be an object")
    projected = _project_node(schema, definitions, dropped, converted, depth=0, omit=omit)
    return ProjectedSchema(
        schema=projected,
        sha256=_sha256_text(_canonical_json(projected)),
        dropped_keywords=tuple(sorted(dropped)),
        converted_keywords=tuple(sorted(converted)),
    )


# Protocol-bound names of the documented keyword groups a diagnostic may omit.
PROVIDER_SCHEMA_OMISSIONS = frozenset({"integer_enum", "array_bounds", "additional_properties"})
_NUMERIC_TYPES = frozenset({"integer", "number"})


def _omitted(keyword: str, node: Mapping[str, Any], omit: frozenset[str]) -> bool:
    if keyword in {"enum", "const"}:
        return "integer_enum" in omit and node.get("type") in _NUMERIC_TYPES
    if keyword in {"minItems", "maxItems"}:
        return "array_bounds" in omit
    return keyword == "additionalProperties" and "additional_properties" in omit


# Parser bound: schema nesting depth accepted by the projection.
_MAX_SCHEMA_DEPTH = 32


def _project_node(
    node: object,
    definitions: Mapping[str, Any],
    dropped: set[str],
    converted: set[str],
    *,
    depth: int,
    omit: frozenset[str],
) -> dict[str, Any]:
    if depth > _MAX_SCHEMA_DEPTH:
        raise DiagnosticSchemaError("schema nesting exceeds its bound")
    if not isinstance(node, Mapping):
        raise DiagnosticSchemaError("schema node must be an object")
    if "$ref" in node:
        reference = node["$ref"]
        if (
            set(node) != {"$ref"}
            or not isinstance(reference, str)
            or not reference.startswith("#/$defs/")
            or reference.removeprefix("#/$defs/") not in definitions
        ):
            raise DiagnosticSchemaError("schema reference is invalid")
        return {"$ref": reference}
    projected: dict[str, Any] = {}
    for keyword, value in node.items():
        if _omitted(keyword, node, omit):
            dropped.add(keyword)
        elif keyword == "const":
            if (
                "enum" in node
                or isinstance(value, bool)
                or not isinstance(value, (str, int, float))
            ):
                raise DiagnosticSchemaError("schema constant cannot become a Gemini enum")
            projected["enum"] = [value]
            converted.add("const")
        elif keyword in _LOCAL_ONLY_SCHEMA_KEYWORDS:
            dropped.add(keyword)
        elif keyword not in _FORWARDED_SCHEMA_KEYWORDS:
            raise DiagnosticSchemaError(f"schema keyword {keyword!r} is not documented for Gemini")
        elif keyword in {"properties", "$defs"}:
            if not isinstance(value, Mapping):
                raise DiagnosticSchemaError("schema map must be an object")
            projected[keyword] = {
                name: _project_node(
                    child, definitions, dropped, converted, depth=depth + 1, omit=omit
                )
                for name, child in value.items()
            }
        elif keyword == "items":
            projected[keyword] = _project_node(
                value, definitions, dropped, converted, depth=depth + 1, omit=omit
            )
        elif keyword in {"anyOf", "prefixItems"}:
            if not isinstance(value, list):
                raise DiagnosticSchemaError("schema alternatives must be an array")
            projected[keyword] = [
                _project_node(child, definitions, dropped, converted, depth=depth + 1, omit=omit)
                for child in value
            ]
        elif keyword == "additionalProperties":
            if value is not False:
                raise DiagnosticSchemaError("schema objects must forbid additional properties")
            projected[keyword] = False
        else:
            projected[keyword] = value
    return projected


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Provider-reported token counts; ``None`` when a counter was not reported."""

    prompt_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    total_tokens: int | None

    def as_json(self) -> dict[str, int | None]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "total_tokens": self.total_tokens,
        }


_NO_USAGE = TokenUsage(None, None, None, None)


@dataclass(frozen=True, slots=True, repr=False)
class DiagnosticStageResult:
    """One stage call's labelled, redaction-free evaluation result."""

    case_id: str
    arm: DiagnosticArm
    provider: str
    model: str
    stage_role: VlmStageRole
    stage_name: str
    outcome: DiagnosticOutcome
    failure_code: str | None
    finish_reason: str | None
    raw_text: str | None
    parsed: dict[str, Any] | None
    value: object | None
    validation_error: str | None
    latency_seconds: float | None
    usage: TokenUsage
    paid_call_dispatched: bool
    ledger_sequence: int | None = None
    logical_call_sha256: str | None = None
    request_settings: Mapping[str, Any] = field(default_factory=dict)
    provider_schema: ProjectedSchema | None = None
    # The provider's own error status and bounded, key-redacted message for an HTTP failure.
    provider_error: Mapping[str, str | None] | None = None
    evidence_path: Path | None = None

    @property
    def valid(self) -> bool:
        return self.outcome is DiagnosticOutcome.VALID

    def __repr__(self) -> str:
        return (
            f"DiagnosticStageResult(case_id={self.case_id!r}, arm={self.arm!r}, "
            f"stage_role={self.stage_role!r}, outcome={self.outcome.value!r}, "
            f"failure_code={self.failure_code!r}, raw_text=<redacted>)"
        )


class SchemaConstraintError(ValueError):
    """A reply violates a constraint of the original stage schema."""


def check_schema_constraints(instance: object, schema: Mapping[str, Any]) -> None:
    """Check a parsed reply against the original schema's string and number constraints.

    The Gemini projection drops ``pattern``, ``minLength``, ``maxLength`` and the other
    local-only keywords, and the stage validators do not re-check all of them (for
    example the audit ``EVIDENCE_PATTERN``). Every arm is checked here against the full
    original schema, so Qwen and Gemini are judged by the same contract. ``type`` is
    checked too, because it selects the ``anyOf`` alternative that applies.
    """

    _raise_constraint_error(instance, schema, structural=False)


def check_structural_constraints(instance: object, schema: Mapping[str, Any]) -> None:
    """Also check ``enum``, ``const``, ``required``, ``additionalProperties`` and array bounds.

    A diagnostic schema omission can leave these out of the Gemini schema. Every arm
    runs this after its stage validator accepts the reply, so the omitted keywords stay
    part of the shared contract without changing which validator reports a failure.
    """

    _raise_constraint_error(instance, schema, structural=True)


def _raise_constraint_error(
    instance: object, schema: Mapping[str, Any], *, structural: bool
) -> None:
    definitions = schema.get("$defs", {})
    error = _constraint_error(
        instance,
        schema,
        definitions if isinstance(definitions, Mapping) else {},
        "$",
        0,
        structural=structural,
    )
    if error is not None:
        raise SchemaConstraintError(error)


_JSON_TYPES: Mapping[str, Callable[[object], bool]] = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "null": lambda value: value is None,
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
}


def _type_matches(instance: object, declared: object) -> bool:
    names = declared if isinstance(declared, list) else [declared]
    return any(
        isinstance(name, str) and name in _JSON_TYPES and _JSON_TYPES[name](instance)
        for name in names
    )


def _ecma_pattern(pattern: str) -> re.Pattern[str]:
    """Compile a JSON Schema pattern; ``$`` outside a class means the absolute end.

    Python's ``$`` also matches before a trailing newline, which would let
    ``"text\\n"`` pass an anchored pattern that the ECMA dialect rejects.
    """

    translated: list[str] = []
    escaped = in_class = False
    for character in pattern:
        if escaped:
            translated.append(character)
            escaped = False
        elif character == "\\":
            translated.append(character)
            escaped = True
        elif character == "[":
            in_class = True
            translated.append(character)
        elif character == "]":
            in_class = False
            translated.append(character)
        elif character == "$" and not in_class:
            translated.append(r"\Z")
        else:
            translated.append(character)
    return re.compile("".join(translated))


def _constraint_error(
    instance: object,
    node: object,
    definitions: Mapping[str, Any],
    path: str,
    depth: int,
    *,
    structural: bool,
) -> str | None:
    if depth > _MAX_SCHEMA_DEPTH:
        return f"{path}: schema nesting exceeds its bound"
    if not isinstance(node, Mapping):
        return None
    reference = node.get("$ref")
    if reference is not None:
        name = reference.removeprefix("#/$defs/") if isinstance(reference, str) else None
        if name is None or name not in definitions:
            return f"{path}: schema reference is unresolved"
        return _constraint_error(
            instance, definitions[name], definitions, path, depth + 1, structural=structural
        )
    if "type" in node and not _type_matches(instance, node["type"]):
        return f"{path}: type does not match"
    alternatives = node.get("anyOf")
    if isinstance(alternatives, list) and alternatives:
        errors = [
            _constraint_error(instance, branch, definitions, path, depth + 1, structural=structural)
            for branch in alternatives
        ]
        if all(error is not None for error in errors):
            return f"{path}: no alternative matches ({errors[0]})"
    if structural:
        error = _value_error(instance, node, path)
        if error is not None:
            return error
    if isinstance(instance, str):
        return _string_error(instance, node, path)
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        return _number_error(instance, node, path)
    if isinstance(instance, dict):
        properties = node.get("properties")
        if structural:
            error = _object_error(instance, node, path)
            if error is not None:
                return error
        if isinstance(properties, Mapping):
            for key, child in properties.items():
                if key in instance:
                    error = _constraint_error(
                        instance[key],
                        child,
                        definitions,
                        f"{path}.{key}",
                        depth + 1,
                        structural=structural,
                    )
                    if error is not None:
                        return error
    if isinstance(instance, list):
        if structural:
            error = _array_bounds_error(instance, node, path)
            if error is not None:
                return error
        if node.get("uniqueItems") is True:
            encoded = [_canonical_json(item) for item in instance]
            if len(encoded) != len(set(encoded)):
                return f"{path}: items must be unique"
        prefix = node.get("prefixItems")
        prefix_nodes = prefix if isinstance(prefix, list) else []
        for index, item in enumerate(instance):
            child = prefix_nodes[index] if index < len(prefix_nodes) else node.get("items")
            error = _constraint_error(
                item, child, definitions, f"{path}[{index}]", depth + 1, structural=structural
            )
            if error is not None:
                return error
    return None


def _value_error(instance: object, node: Mapping[str, Any], path: str) -> str | None:
    choices = node.get("enum")
    if isinstance(choices, list) and not any(_same_json(instance, item) for item in choices):
        return f"{path}: value is not one of the schema enum"
    if "const" in node and not _same_json(instance, node["const"]):
        return f"{path}: value differs from the schema const"
    return None


def _object_error(instance: dict[str, Any], node: Mapping[str, Any], path: str) -> str | None:
    required = node.get("required")
    if isinstance(required, list):
        missing = [name for name in required if name not in instance]
        if missing:
            return f"{path}: required property {missing[0]!r} is missing"
    properties = node.get("properties")
    if node.get("additionalProperties") is False and isinstance(properties, Mapping):
        extra = [name for name in instance if name not in properties]
        if extra:
            return f"{path}: additional property {extra[0]!r} is not allowed"
    return None


def _array_bounds_error(instance: list[Any], node: Mapping[str, Any], path: str) -> str | None:
    fewest = node.get("minItems")
    if type(fewest) is int and len(instance) < fewest:
        return f"{path}: array has fewer than minItems {fewest}"
    most = node.get("maxItems")
    if type(most) is int and len(instance) > most:
        return f"{path}: array has more than maxItems {most}"
    return None


def _same_json(left: object, right: object) -> bool:
    # JSON equality: booleans never equal numbers, and 1 equals 1.0.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    return left == right


def _string_error(value: str, node: Mapping[str, Any], path: str) -> str | None:
    minimum = node.get("minLength")
    if type(minimum) is int and len(value) < minimum:
        return f"{path}: string is shorter than minLength {minimum}"
    maximum = node.get("maxLength")
    if type(maximum) is int and len(value) > maximum:
        return f"{path}: string is longer than maxLength {maximum}"
    pattern = node.get("pattern")
    if pattern is not None:
        try:
            compiled = _ecma_pattern(pattern) if isinstance(pattern, str) else None
        except re.error:
            compiled = None
        if compiled is None:
            return f"{path}: schema pattern cannot be checked"
        if compiled.search(value) is None:
            return f"{path}: string does not match the schema pattern"
    return None


def _number_error(value: float, node: Mapping[str, Any], path: str) -> str | None:
    lower = node.get("exclusiveMinimum")
    if isinstance(lower, (int, float)) and not value > lower:
        return f"{path}: number is not above exclusiveMinimum"
    upper = node.get("exclusiveMaximum")
    if isinstance(upper, (int, float)) and not value < upper:
        return f"{path}: number is not below exclusiveMaximum"
    step = node.get("multipleOf")
    if isinstance(step, (int, float)) and step > 0 and (value / step) % 1 != 0:
        return f"{path}: number is not a multiple of multipleOf"
    return None


def evaluate_reply(
    text: str,
    validator: StageValidator,
    *,
    max_response_bytes: int,
    response_schema: Mapping[str, Any],
) -> tuple[DiagnosticOutcome, dict[str, Any] | None, object | None, str | None]:
    """Apply the one parse, schema-constraint and validate path that every arm shares."""

    try:
        parsed = parse_single_json_object(text, max_response_bytes)
    except (QwenClientError, ValueError) as error:
        return DiagnosticOutcome.SCHEMA_INVALID, None, None, _error_label(error)
    try:
        check_schema_constraints(parsed, response_schema)
    except SchemaConstraintError as error:
        return DiagnosticOutcome.SCHEMA_INVALID, parsed, None, _error_label(error)
    try:
        value = validator(parsed)
    except (ValueError, TypeError, ValidationError, KeyError) as error:
        return DiagnosticOutcome.SCHEMA_INVALID, parsed, None, _error_label(error)
    try:
        check_structural_constraints(parsed, response_schema)
    except SchemaConstraintError as error:
        return DiagnosticOutcome.SCHEMA_INVALID, parsed, None, _error_label(error)
    return DiagnosticOutcome.VALID, parsed, value, None


def _error_label(error: BaseException) -> str:
    message = " ".join(str(error).split())[:_MAX_ERROR_MESSAGE_CHARACTERS]
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


class DiagnosticEvidenceWriter:
    """Write per-call evidence below one run directory under ``runs/``.

    Files are created exclusively, so a repeated stage or a reused run identifier
    fails instead of overwriting evidence. Any write failure raises.
    """

    def __init__(self, project_root: str | Path, directory: str | Path, *, run_id: str) -> None:
        self._root = resolve_project_root(project_root)
        self.run_id = _require_identifier(run_id, "run_id")
        try:
            base = resolve_project_path(self._root, directory, approved_directories={"runs"})
        except ProjectPathError as error:
            raise VlmDiagnosticError("diagnostic evidence must stay under runs/") from error
        self.directory = base / self.run_id

    def write(
        self,
        *,
        request: VlmStageRequest,
        result: DiagnosticStageResult,
        labels: Mapping[str, Any],
    ) -> Path:
        case_dir = self.directory / result.case_id / result.arm
        stem = request.stage_role
        record_path = case_dir / f"{stem}.json"
        reply_path = case_dir / f"{stem}.reply.txt"
        record: dict[str, Any] = {
            "schema": EVIDENCE_SCHEMA,
            **dict(labels),
            "run_id": self.run_id,
            "case_id": result.case_id,
            "arm": result.arm,
            "provider": result.provider,
            "model": result.model,
            "stage_role": result.stage_role,
            "stage_name": result.stage_name,
            "prompt_revision": request.prompt_revision,
            "prompt_sha256": request.prompt_sha256,
            "response_schema_sha256": request.response_schema_sha256,
            "provider_schema": None
            if result.provider_schema is None
            else {
                "sha256": result.provider_schema.sha256,
                "dropped_keywords": list(result.provider_schema.dropped_keywords),
                "converted_keywords": list(result.provider_schema.converted_keywords),
                "schema": result.provider_schema.schema,
            },
            "provider_error": None
            if result.provider_error is None
            else dict(result.provider_error),
            "images": request.image_manifest(),
            "request_settings": dict(result.request_settings),
            "outcome": result.outcome.value,
            "failure_code": result.failure_code,
            "finish_reason": result.finish_reason,
            "paid_call_dispatched": result.paid_call_dispatched,
            "ledger": {
                "sequence": result.ledger_sequence,
                "logical_call_sha256": result.logical_call_sha256,
            },
            "reply": None
            if result.raw_text is None
            else {
                "file": reply_path.name,
                "sha256": _sha256_text(result.raw_text),
                "utf8_bytes": len(result.raw_text.encode("utf-8")),
            },
            "parsed": result.parsed,
            "validation": {
                "passed": result.valid,
                "error": result.validation_error,
            },
            "latency_seconds": None
            if result.latency_seconds is None
            else round(result.latency_seconds, 3),
            "usage": result.usage.as_json(),
        }
        try:
            encoded = (json.dumps(record, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
            case_dir.mkdir(parents=True, exist_ok=True)
            resolve_project_path(self._root, case_dir, approved_directories={"runs"})
            if result.raw_text is not None:
                with reply_path.open("xb") as handle:
                    handle.write(result.raw_text.encode("utf-8"))
            with record_path.open("xb") as handle:
                handle.write(encoded)
        except (OSError, TypeError, ValueError, ProjectPathError) as error:
            raise VlmDiagnosticError("diagnostic evidence could not be written") from error
        return record_path


def _field(value: object, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _enum_value(value: object) -> str | None:
    raw = getattr(value, "value", value)
    return raw if isinstance(raw, str) else None


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _gemini_usage(response: object) -> TokenUsage:
    usage = _field(response, "usage_metadata")
    if usage is None:
        return _NO_USAGE
    return TokenUsage(
        prompt_tokens=_count(_field(usage, "prompt_token_count")),
        output_tokens=_count(_field(usage, "candidates_token_count")),
        reasoning_tokens=_count(_field(usage, "thoughts_token_count")),
        total_tokens=_count(_field(usage, "total_token_count")),
    )


@dataclass(frozen=True, slots=True)
class _GeminiReply:
    text: str | None
    finish_reason: str | None
    outcome: DiagnosticOutcome | None
    failure_code: str | None


def _gemini_reply(response: object, max_response_bytes: int) -> _GeminiReply:
    """Read the answer text; a block or refusal is a recorded failure, never repaired."""

    block_reason = _enum_value(_field(_field(response, "prompt_feedback"), "block_reason"))
    if block_reason is not None:
        return _GeminiReply(None, None, DiagnosticOutcome.REFUSED, f"prompt_blocked:{block_reason}")
    candidates = _field(response, "candidates")
    if not isinstance(candidates, list) or len(candidates) != 1:
        return _GeminiReply(None, None, DiagnosticOutcome.RESPONSE_FAILURE, "candidate_count")
    candidate = candidates[0]
    finish_reason = _enum_value(_field(candidate, "finish_reason"))
    parts = _field(_field(candidate, "content"), "parts")
    # Joining the non-thought text parts in order matches the SDK's own ``text``.
    texts = [
        _field(part, "text")
        for part in (parts if isinstance(parts, list) else [])
        if _field(part, "thought") is not True and isinstance(_field(part, "text"), str)
    ]
    text = "".join(texts) or None
    if text is not None and len(text.encode("utf-8")) > max_response_bytes:
        return _GeminiReply(None, finish_reason, DiagnosticOutcome.RESPONSE_FAILURE, "too_large")
    if finish_reason in _SAFETY_FINISH_REASONS:
        return _GeminiReply(text, finish_reason, DiagnosticOutcome.REFUSED, "finish_blocked")
    if finish_reason == "MAX_TOKENS":
        return _GeminiReply(text, finish_reason, DiagnosticOutcome.RESPONSE_FAILURE, "truncated")
    if finish_reason not in {None, "STOP"}:
        return _GeminiReply(text, finish_reason, DiagnosticOutcome.RESPONSE_FAILURE, "finish_state")
    if text is None:
        return _GeminiReply(None, finish_reason, DiagnosticOutcome.RESPONSE_FAILURE, "no_text")
    return _GeminiReply(text, finish_reason, None, None)


def _api_status(error: object) -> int | None:
    for attribute in ("code", "status_code"):
        value = getattr(error, attribute, None)
        if type(value) is int and 100 <= value <= 599:
            return value
    value = getattr(getattr(error, "response", None), "status_code", None)
    return value if type(value) is int and 100 <= value <= 599 else None


# Parser bound: characters of a provider error message kept as evidence.
MAX_PROVIDER_ERROR_CHARACTERS = 2048


def provider_error_evidence(error: object, api_key: str) -> dict[str, str | None]:
    """Keep the provider's error status and message so a rejection can be diagnosed.

    The key is redacted before the message is bounded, and control characters are
    replaced; the message is written only to evidence, never to logs.
    """

    status = getattr(error, "status", None)
    message = getattr(error, "message", None)
    if not isinstance(message, str):
        message = str(error)
    if api_key:
        message = message.replace(api_key, "<redacted>")
    message = "".join(
        character if character.isprintable() or character in "\n\t" else " "
        for character in message
    )
    return {
        "status": status if isinstance(status, str) else None,
        "message": message[:MAX_PROVIDER_ERROR_CHARACTERS],
    }


def _http_options(timeout_seconds: float, *, trust_env: bool) -> types.HttpOptions:
    # google-genai 2.23.0 maps attempts=1 to tenacity.stop_after_attempt(1). ``trust_env`` is the
    # profile value (decision 479) the pinned client reads back from both argument dicts.
    return types.HttpOptions(
        timeout=int(bounded_wait(timeout_seconds) * 1000),
        retry_options=types.HttpRetryOptions(attempts=1),
        client_args={"follow_redirects": False, "trust_env": trust_env},
        async_client_args={"follow_redirects": False, "trust_env": trust_env},
    )


def gemini_contents(request: VlmStageRequest) -> types.Content:
    """Mirror the Qwen message order: each image after its label, then the user text."""

    parts: list[types.Part] = []
    for image in request.images:
        parts.append(types.Part.from_text(text=f"IMAGE_LABEL: {image.label}"))
        parts.append(types.Part.from_bytes(data=image.data, mime_type=image.media_type))
    parts.append(types.Part.from_text(text=request.user_text))
    return types.Content(role="user", parts=parts)


def estimated_inline_request_bytes(
    request: VlmStageRequest, projected: ProjectedSchema | None
) -> int:
    """Estimate the inline request size: base64 images (4/3 inflation) plus the text."""

    images = sum(4 * ((len(image.data) + 2) // 3) for image in request.images)
    labels = sum(len(f"IMAGE_LABEL: {image.label}".encode()) for image in request.images)
    text = len(request.system_text.encode()) + len(request.user_text.encode())
    schema = 0 if projected is None else len(_canonical_json(projected.schema).encode())
    return images + labels + text + schema


def diagnostic_logical_call_id(run_id: str, case_id: str, stage_role: VlmStageRole) -> str:
    """Return the application-owned identity of one paid logical call."""

    return (
        f"vlm-diagnostic:{_require_identifier(run_id, 'run_id')}:"
        f"{_require_identifier(case_id, 'case_id')}:{stage_role}"
    )


class GeminiDiagnosticStageClient:
    """One no-retry Gemini call per stage, accounted in the durable diagnostic role."""

    def __init__(
        self,
        settings: VlmDiagnosticSettings,
        *,
        ledger: GeminiCallLedger,
        secret_loader: SecretSource,
        evidence: DiagnosticEvidenceWriter,
        client_factory: GeminiClientFactory | None = None,
        provider_schema_omissions: frozenset[str] = frozenset(),
    ) -> None:
        if not isinstance(settings, VlmDiagnosticSettings) or not settings.enabled:
            raise VlmDiagnosticError("the Gemini diagnostic requires an enabled profile")
        if not provider_schema_omissions <= PROVIDER_SCHEMA_OMISSIONS:
            raise VlmDiagnosticError("unknown provider schema omission")
        if provider_schema_omissions and settings.response_format_mode != "provider_json_schema":
            raise VlmDiagnosticError("schema omissions need the provider_json_schema format")
        self._omissions = frozenset(provider_schema_omissions)
        try:
            limit = ledger.limit_for(GeminiCallRole.DIAGNOSTIC)
        except GeminiCallLedgerError as error:
            raise VlmDiagnosticError("the ledger has no diagnostic role") from error
        if limit != ledger_ceiling(settings.max_paid_calls):
            raise VlmDiagnosticError("the ledger limit differs from vlm_diagnostic.max_paid_calls")
        self._settings = settings
        self._ledger = ledger
        self._secret_loader = secret_loader
        self._evidence = evidence
        self._client_factory = client_factory or cast(
            GeminiClientFactory, pinned_gemini_client_from_options
        )

    def __repr__(self) -> str:
        return (
            f"GeminiDiagnosticStageClient(model={self._settings.model!r}, secret_loader=<redacted>)"
        )

    async def _request_settings(self) -> dict[str, Any]:
        try:
            identity = await self._ledger.read_sqlite_identity()
        except GeminiCallLedgerError as error:
            raise VlmDiagnosticError("the diagnostic call ledger failed closed") from error
        settings = self._settings
        return {
            "thinking_level": settings.thinking_level,
            "sampling_temperature": settings.sampling_temperature,
            "max_output_tokens": settings.max_output_tokens,
            "response_format_mode": settings.response_format_mode,
            "provider_schema_omissions": sorted(self._omissions),
            "request_timeout_seconds": settings.request_timeout_seconds,
            "transport_retries": settings.transport_retries,
            "max_attempts_per_call": settings.max_attempts_per_call,
            "sqlite_identity": identity.as_dict(),
            "runtime_revision": VLM_DIAGNOSTIC_RUNTIME_REVISION,
        }

    def _labels(self) -> dict[str, Any]:
        return {
            "evidence_class": "cloud_live",
            "purpose": self._settings.purpose,
            "data_boundary": self._settings.data_boundary,
            "provider_api": self._settings.provider,
        }

    def _record(
        self, request: VlmStageRequest, result: DiagnosticStageResult
    ) -> DiagnosticStageResult:
        path = self._evidence.write(request=request, result=result, labels=self._labels())
        return _with_evidence(result, path)

    async def _local_failure(
        self,
        request: VlmStageRequest,
        case_id: str,
        outcome: DiagnosticOutcome,
        failure_code: str,
        projected: ProjectedSchema | None,
    ) -> DiagnosticStageResult:
        return DiagnosticStageResult(
            case_id=case_id,
            arm="gemini_diagnostic",
            provider="gemini",
            model=self._settings.model,
            stage_role=request.stage_role,
            stage_name=request.stage_name,
            outcome=outcome,
            failure_code=failure_code,
            finish_reason=None,
            raw_text=None,
            parsed=None,
            value=None,
            validation_error=None,
            latency_seconds=None,
            usage=_NO_USAGE,
            paid_call_dispatched=False,
            request_settings=await self._request_settings(),
            provider_schema=projected,
        )

    async def complete(
        self,
        request: VlmStageRequest,
        *,
        case_id: str,
        validator: StageValidator,
    ) -> DiagnosticStageResult:
        """Run one stage through Gemini, or record why no paid call was made."""

        if not isinstance(request, VlmStageRequest):
            raise TypeError("request must be a VlmStageRequest")
        case_id = _require_identifier(case_id, "case_id")
        if self._settings.stage_routes.provider_for(request.stage_role) != "gemini_diagnostic":
            raise DiagnosticRoutingError(
                f"stage {request.stage_role} is not routed to the Gemini diagnostic"
            )
        logical_call_id = diagnostic_logical_call_id(
            self._evidence.run_id, case_id, request.stage_role
        )
        # Every local precondition is checked before a budget slot is reserved.
        projected: ProjectedSchema | None = None
        if self._settings.response_format_mode == "provider_json_schema":
            try:
                projected = project_gemini_response_schema(
                    request.response_schema(), omit=self._omissions
                )
            except DiagnosticSchemaError:
                return self._record(
                    request,
                    await self._local_failure(
                        request,
                        case_id,
                        DiagnosticOutcome.REQUEST_REJECTED_LOCALLY,
                        "schema_projection_failed",
                        None,
                    ),
                )
        if request.image_bytes > self._settings.max_total_image_bytes:
            return self._record(
                request,
                await self._local_failure(
                    request,
                    case_id,
                    DiagnosticOutcome.REQUEST_REJECTED_LOCALLY,
                    "image_budget_exceeded",
                    projected,
                ),
            )
        if estimated_inline_request_bytes(request, projected) > GEMINI_INLINE_REQUEST_BYTE_LIMIT:
            return self._record(
                request,
                await self._local_failure(
                    request,
                    case_id,
                    DiagnosticOutcome.REQUEST_REJECTED_LOCALLY,
                    "inline_request_too_large",
                    projected,
                ),
            )
        try:
            api_key = self._secret_loader.load(self._settings.api_key_file).value
        except Exception:
            return self._record(
                request,
                await self._local_failure(
                    request,
                    case_id,
                    DiagnosticOutcome.CREDENTIAL_FAILURE,
                    "credential_unavailable",
                    projected,
                ),
            )
        try:
            reservation = await self._ledger.reserve(GeminiCallRole.DIAGNOSTIC, logical_call_id)
        except GeminiBudgetExhaustedError:
            return self._record(
                request,
                await self._local_failure(
                    request, case_id, DiagnosticOutcome.BUDGET_EXHAUSTED, "cap_reached", projected
                ),
            )
        except GeminiCallLedgerError as error:
            raise VlmDiagnosticError("the diagnostic call ledger failed closed") from error
        if not reservation.created:
            raise VlmDiagnosticError("this diagnostic logical call was already recorded")
        deadline = asyncio.get_running_loop().time() + bounded_wait(
            self._settings.request_timeout_seconds
        )
        try:
            claimed = await self._ledger.claim_transport_attempt(
                reservation, max_attempts=self._settings.max_attempts_per_call
            )
        except GeminiCallLedgerError as error:
            raise VlmDiagnosticError("the diagnostic call ledger failed closed") from error
        if not claimed:
            raise VlmDiagnosticError("the diagnostic transport attempt could not be claimed")
        result = await self._dispatch(
            request, case_id, api_key, projected, reservation, validator, deadline
        )
        return self._record(request, result)

    async def _claim_rate_limit_retry(
        self,
        failure: tuple[DiagnosticOutcome, str] | None,
        reservation: GeminiCallReservation,
        retry_at: float | None,
        deadline: float,
    ) -> bool:
        """Claim one more counted attempt after a recorded 429, if the budget allows it."""

        if failure is None or failure[0] is not DiagnosticOutcome.RATE_LIMITED or retry_at is None:
            return False
        limit = self._settings.max_attempts_per_call
        try:
            if await self._ledger.attempts_used(reservation) >= limit:
                return False
            await self._ledger.require_transport_retry_budget(reservation.role)
            if not await wait_for_gemini_retry(retry_at, deadline):
                return False
            if not await self._ledger.mark_retryable_failure(reservation, "rate_limited"):
                return False
            if asyncio.get_running_loop().time() >= deadline:
                return False
            return await self._ledger.claim_transport_attempt(reservation, max_attempts=limit)
        except GeminiBudgetExhaustedError:
            return False
        except GeminiCallLedgerError as error:
            raise VlmDiagnosticError("the diagnostic call ledger failed closed") from error

    async def _dispatch(
        self,
        request: VlmStageRequest,
        case_id: str,
        api_key: str,
        projected: ProjectedSchema | None,
        reservation: GeminiCallReservation,
        validator: StageValidator,
        deadline: float,
    ) -> DiagnosticStageResult:
        settings = self._settings
        timeout = settings.request_timeout_seconds
        loop = asyncio.get_running_loop()
        response: object | None = None
        failure: tuple[DiagnosticOutcome, str] | None = None
        provider_error: dict[str, str | None] | None = None
        ledger_state = "failed"
        client: _GeminiClient | None = None
        # True once the request is handed to the SDK; earlier failures made no network I/O.
        # The reserved slot is spent either way (conservative accounting).
        dispatched = False
        started = time.monotonic()
        try:
            while True:
                remaining = min(timeout, deadline - loop.time())
                if remaining <= 0:
                    if failure is None:
                        failure = (DiagnosticOutcome.TIMEOUT, "deadline_exceeded")
                        ledger_state = "timed_out"
                    break
                retry_at = None
                http_options = _http_options(remaining, trust_env=settings.trust_env)
                try:
                    contents = gemini_contents(request)
                    config = types.GenerateContentConfig(
                        system_instruction=request.system_text,
                        response_mime_type=("application/json" if projected is not None else None),
                        response_json_schema=None if projected is None else projected.schema,
                        temperature=settings.sampling_temperature,
                        max_output_tokens=settings.max_output_tokens,
                        thinking_config=types.ThinkingConfig(
                            thinking_level=types.ThinkingLevel[settings.thinking_level.upper()],
                            include_thoughts=False,
                        ),
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(
                            disable=True
                        ),
                        http_options=http_options,
                    )
                    client = self._client_factory(api_key=api_key, http_options=http_options)
                    remaining = min(remaining, deadline - loop.time())
                    if remaining <= 0:
                        if failure is None:
                            failure = (DiagnosticOutcome.TIMEOUT, "deadline_exceeded")
                            ledger_state = "timed_out"
                        break
                    failure, provider_error = None, None
                    dispatched = True
                    async with asyncio.timeout(bounded_wait(remaining)):
                        response = await client.aio.models.generate_content(
                            model=settings.model, contents=contents, config=config
                        )
                    ledger_state = "completed"
                except (TimeoutError, TimeoutException):
                    failure = (DiagnosticOutcome.TIMEOUT, "deadline_exceeded")
                    ledger_state = "timed_out"
                except (genai_errors.APIError, nextgen_errors.APIError) as error:
                    status = _api_status(error)
                    if status == 429:
                        retry_at = gemini_retry_at(error)
                    _LOGGER.warning("vlm_diagnostic_http_failure http_status=%s", status)
                    provider_error = provider_error_evidence(error, api_key)
                    if status == 429:
                        failure = (DiagnosticOutcome.RATE_LIMITED, "http_429")
                    elif status in {408, 504}:
                        failure = (DiagnosticOutcome.TIMEOUT, f"http_{status}")
                    else:
                        failure = (DiagnosticOutcome.PROVIDER_FAILURE, f"http_{status}")
                except NetworkError:
                    failure = (DiagnosticOutcome.PROVIDER_FAILURE, "network")
                except Exception:
                    _LOGGER.warning("vlm_diagnostic_local_failure")
                    failure = (
                        DiagnosticOutcome.PROVIDER_FAILURE,
                        "local_transport_error" if dispatched else "local_request_error",
                    )
                finally:
                    if client is not None:
                        await _close_client(client)
                if not await self._claim_rate_limit_retry(failure, reservation, retry_at, deadline):
                    break
                # A recorded 429 is the only retry-safe outcome; the next dispatch is a fresh,
                # separately claimed paid attempt (decision 319(7)).
                response, client = None, None
        except asyncio.CancelledError:
            with suppress(GeminiCallLedgerError):
                await self._ledger.settle(reservation, "cancelled")
            raise
        latency = time.monotonic() - started
        try:
            await self._ledger.settle(reservation, ledger_state)
        except GeminiCallLedgerError as error:
            raise VlmDiagnosticError("the diagnostic call ledger failed closed") from error
        base: dict[str, Any] = {
            "case_id": case_id,
            "arm": "gemini_diagnostic",
            "provider": "gemini",
            "model": settings.model,
            "stage_role": request.stage_role,
            "stage_name": request.stage_name,
            "latency_seconds": latency,
            "paid_call_dispatched": dispatched,
            "ledger_sequence": reservation.sequence_number,
            "logical_call_sha256": reservation.logical_call_sha256,
            "request_settings": await self._request_settings(),
            "provider_schema": projected,
        }
        if failure is not None or response is None:
            outcome, code = failure or (DiagnosticOutcome.PROVIDER_FAILURE, "no_response")
            return DiagnosticStageResult(
                outcome=outcome,
                failure_code=code,
                finish_reason=None,
                raw_text=None,
                parsed=None,
                value=None,
                validation_error=None,
                usage=_NO_USAGE,
                provider_error=provider_error,
                **base,
            )
        reply = _gemini_reply(response, settings.max_response_bytes)
        usage = _gemini_usage(response)
        if reply.outcome is not None:
            return DiagnosticStageResult(
                outcome=reply.outcome,
                failure_code=reply.failure_code,
                finish_reason=reply.finish_reason,
                raw_text=reply.text,
                parsed=None,
                value=None,
                validation_error=None,
                usage=usage,
                **base,
            )
        assert reply.text is not None
        outcome, parsed, value, validation_error = evaluate_reply(
            reply.text,
            validator,
            max_response_bytes=settings.max_response_bytes,
            response_schema=request.response_schema(),
        )
        return DiagnosticStageResult(
            outcome=outcome,
            failure_code=None if outcome is DiagnosticOutcome.VALID else "validation_failed",
            finish_reason=reply.finish_reason,
            raw_text=reply.text,
            parsed=parsed,
            value=value,
            validation_error=validation_error,
            usage=usage,
            **base,
        )


def _with_evidence(result: DiagnosticStageResult, path: Path) -> DiagnosticStageResult:
    values = {name: getattr(result, name) for name in DiagnosticStageResult.__slots__}
    values["evidence_path"] = path
    return DiagnosticStageResult(**values)


async def _close_client(client: _GeminiClient) -> None:
    try:
        await client.aio.aclose()
    except Exception:
        pass
    finally:
        with suppress(Exception):
            await run_non_abandonable_thread(client.close)


def run_qwen_stage(
    client: QwenClient,
    request: VlmStageRequest,
    *,
    case_id: str,
    arm: DiagnosticArm,
    owner_run_id: str,
    validator: StageValidator,
    max_response_bytes: int,
    request_settings: Mapping[str, Any],
    evidence: DiagnosticEvidenceWriter,
) -> DiagnosticStageResult:
    """Run one stage through a leased Qwen client and record it like the Gemini arm."""

    if arm == "gemini_diagnostic":
        raise DiagnosticRoutingError("run_qwen_stage serves only the Qwen arms")
    case_id = _require_identifier(case_id, "case_id")
    started = time.monotonic()
    raw_text: str | None = None
    model = "unreported"
    finish_reason: str | None = None
    usage = _NO_USAGE
    failure: tuple[DiagnosticOutcome, str] | None = None
    try:
        owned = client.request_inline_completion(
            system_text=request.system_text,
            user_text=request.user_text,
            images=request.images,
            owner_run_id=owner_run_id,
            stage=request.stage_name,
            response_schema=request.response_schema(),
        )
    except QwenClientError as error:
        failure = (
            DiagnosticOutcome.TIMEOUT
            if error.code == "deadline_exceeded"
            else DiagnosticOutcome.RESPONSE_FAILURE,
            error.code,
        )
        # A completion that failed a post-answer check keeps its recorded content.
        kept = error.raw_responses[-1] if error.raw_responses else None
        if kept is not None:
            raw_text, model, finish_reason = kept.content, kept.model, kept.finish_reason
            usage = _qwen_usage(kept.usage)
    else:
        raw_text, model, finish_reason = owned.content, owned.model, owned.finish_reason
        usage = _qwen_usage(owned.usage)
    latency = time.monotonic() - started
    parsed: dict[str, Any] | None = None
    value: object | None = None
    validation_error: str | None = None
    if failure is None:
        assert raw_text is not None
        outcome, parsed, value, validation_error = evaluate_reply(
            raw_text,
            validator,
            max_response_bytes=max_response_bytes,
            response_schema=request.response_schema(),
        )
        failure_code = None if outcome is DiagnosticOutcome.VALID else "validation_failed"
    else:
        outcome, failure_code = failure
    result = DiagnosticStageResult(
        case_id=case_id,
        arm=arm,
        # Decision 456: the OpenAI-compatible family is ``local`` whatever model it serves (the
        # model field names it); the retired ``qwen`` is never written by a new record.
        provider=PROVIDER_LOCAL,
        model=model,
        stage_role=request.stage_role,
        stage_name=request.stage_name,
        outcome=outcome,
        failure_code=failure_code,
        finish_reason=finish_reason,
        raw_text=raw_text,
        parsed=parsed,
        value=value,
        validation_error=validation_error,
        latency_seconds=latency,
        usage=usage,
        paid_call_dispatched=False,
        request_settings=dict(request_settings),
    )
    path = evidence.write(
        request=request,
        result=result,
        labels={
            "evidence_class": "gpu_live",
            "purpose": "evaluation_only",
            "data_boundary": "local",
            "provider_api": "configured_vision",
        },
    )
    return _with_evidence(result, path)


def _qwen_usage(usage: object) -> TokenUsage:
    if usage is None:
        return _NO_USAGE
    prompt = _count(_field(usage, "prompt_tokens"))
    completion = _count(_field(usage, "completion_tokens"))
    return TokenUsage(
        prompt_tokens=prompt,
        output_tokens=completion,
        reasoning_tokens=_count(_field(usage, "reasoning_tokens")),
        total_tokens=None if prompt is None or completion is None else prompt + completion,
    )


@dataclass(frozen=True, slots=True)
class PlannerStageValue:
    """The planner reply bound to exact source spans, plus its coverage verdict."""

    ledger: RequirementLedger
    complete: bool
    blocking_issue_codes: tuple[str, ...]
    advisory_issue_codes: tuple[str, ...]


_ARM_EXTRACTION: Mapping[DiagnosticArm, tuple[ExtractionMethod, str]] = {
    "qwen_thinking_off": (ExtractionMethod.LOCAL, "qwen-diagnostic-thinking-off"),
    "qwen_thinking_on": (ExtractionMethod.LOCAL, "qwen-diagnostic-thinking-on"),
    "gemini_diagnostic": (ExtractionMethod.GEMINI, "gemini-vlm-diagnostic"),
}


def planner_stage(
    invocation: RequirementPlanningInvocation,
    *,
    include_source_image: bool,
) -> tuple[VlmStageRequest, Callable[[DiagnosticArm], StageValidator]]:
    """Render the production planner prompt (normal attempt) and its shared validator."""

    prompt = render_requirement_planner_prompt(
        invocation,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=include_source_image,
        language_fields=False,
    )
    source = require_prompt_source_image(invocation, prompt)
    images = (
        ()
        if source is None
        else (
            InlineImageAttachment(
                label=source.label,
                image_id=source.image_id,
                sha256=source.sha256,
                media_type=source.media_type,
                width=source.width,
                height=source.height,
                data=source.data,
            ),
        )
    )
    request = VlmStageRequest.build(
        stage_role="planner",
        stage_name=f"requirement_{PlannerAttemptKind.NORMAL.value}",
        prompt_revision=PLANNER_PROMPT_REVISION,
        system_text=prompt.system_text,
        user_text=prompt.user_text,
        images=images,
        response_schema=prompt.response_schema,
    )

    def validator_for(arm: DiagnosticArm) -> StageValidator:
        method, provider_id = _ARM_EXTRACTION[arm]

        def validate(payload: Mapping[str, Any]) -> PlannerStageValue:
            parsed = RequirementPlannerPayload.model_validate(payload)
            _bound, issues = resolve_planner_payload(
                invocation.original_prompt,
                parsed,
                edit_instruction=invocation.edit_instruction,
            )
            ledger = ledger_from_planner_payload(
                original=invocation.original_prompt,
                enhanced=invocation.enhanced_prompt,
                payload=parsed,
                extraction_method=method,
                provider_id=provider_id,
                attempts=(),
                edit_instruction=invocation.edit_instruction,
                order_verdicts=None,
            )
            return PlannerStageValue(
                ledger=ledger,
                complete=ledger.status is LedgerStatus.COMPLETE,
                blocking_issue_codes=tuple(item.code for item in issues if item.blocking),
                advisory_issue_codes=tuple(item.code for item in issues if not item.blocking),
            )

        return validate

    return request, validator_for


def audit_stage(
    ledger: RequirementLedger,
    *,
    original_prompt: str,
    source: InlineImageAttachment,
    not_applicable_kinds: tuple[str, ...],
) -> tuple[VlmStageRequest, StageValidator]:
    """Render the observation-first audit verdict call; ``not_applicable_kinds`` is the
    profile's ``requirement_planner.audit_not_applicable_kinds`` (decision 930)."""

    manifest = ImageManifestEntry(
        label=source.label,
        image_id=source.image_id,
        sha256=source.sha256,
        width=source.width,
        height=source.height,
    )
    prompt, schema = render_observation_prompt(
        ledger=ledger,
        original_prompt=original_prompt,
        source=manifest,
        not_applicable_kinds=not_applicable_kinds,
    )
    request = VlmStageRequest.build(
        stage_role="audit",
        stage_name=prompt.stage,
        prompt_revision=(
            ANCHOR_OBSERVE_REVISION
            if observation_anchor_ids(ledger)
            else BOUND_CONSTRAINT_OBSERVE_REVISION
            if ledger.edit_job is not None
            and any(item.negative_target == "predicate" for item in ledger.requirements)
            else OBSERVATION_AUDIT_OBSERVE_REVISION
        ),
        system_text=prompt.system_text,
        user_text=prompt.user_text,
        images=(source,),
        response_schema=schema,
    )

    def validate(payload: Mapping[str, Any]) -> object:
        return parse_observations(
            ledger,
            payload,
            not_applicable_kinds=not_applicable_kinds,
            anchor_source_sha256=manifest.sha256,
        )

    return request, validate


def verification_requirements(ledger: RequirementLedger) -> tuple[tuple[str, str], ...]:
    """Return ``(requirement_id, text)`` pairs, phrasing negatives as the audit does."""

    carriers = ledger.negative_carrier_ids()
    texts = {item.id: item.text for item in ledger.requirements}
    return tuple(
        (
            item.id,
            negative_requirement_label(
                item.text, item.negative_target, item.depends_on, texts, compare_source=True
            )
            if item.negative_target is not None
            else (
                f"must NOT appear: {item.text}"
                if item.kind is RequirementKind.NEGATIVE
                else item.text
            ),
        )
        for item in ledger.requirements
        if item.id not in carriers
    )


def verification_stage(
    ledger: RequirementLedger,
    *,
    original_prompt: str,
    source: InlineImageAttachment,
    candidate: InlineImageAttachment,
    preservation_goals: Sequence[str],
    change_scope: Mapping[str, Any],
) -> tuple[VlmStageRequest, StageValidator]:
    """Render the observation-first verification call with kind-aware answers."""

    if source.label != "SOURCE" or candidate.label != "CANDIDATE":
        raise ValueError("verification images must be labelled SOURCE and CANDIDATE")
    requirements = verification_requirements(ledger)
    kinds = {item.id: item.kind for item in ledger.requirements}
    entity_texts = {
        item.id: item.text for item in ledger.requirements if item.kind is RequirementKind.ENTITY
    }
    # A COUNT item is bound by id to the ENTITY items it depends on (I3), never by its text,
    # and reads SOURCE only when a checked model field states a relative change (302c).
    count_entities = {
        item.id: tuple(entity_texts[target] for target in item.depends_on)
        for item in ledger.requirements
        if item.kind is RequirementKind.COUNT
        and item.depends_on
        and all(target in entity_texts for target in item.depends_on)
    }
    readings = ledger_count_readings(ledger)
    count_sources = frozenset(
        item.id
        for item in ledger.requirements
        if item.id in count_entities
        and change_of(
            item.text,
            count_entities[item.id],
            fields=item.id in readings,
            reading=readings.get(item.id),
        )
        is not None
    )
    goals = tuple(preservation_goals)
    rows = tuple((text, True, kinds[identifier]) for identifier, text in requirements)
    sources = frozenset(
        index for index, (identifier, _) in enumerate(requirements) if identifier in count_sources
    )
    bound_constraints = {
        item.id: item.depends_on
        for item in ledger.requirements
        if item.negative_target == "predicate"
    }
    index_by_id = {identifier: index for index, (identifier, _) in enumerate(requirements)}
    constraints = {
        index_by_id[identifier]: tuple(index_by_id[participant] for participant in participants)
        for identifier, participants in bound_constraints.items()
    }
    schema = verification_schema(
        rows, goals, sources=sources, bound_constraints=frozenset(constraints)
    )
    manifest = [
        {
            "order": order,
            "label": image.label,
            "image_id": image.image_id,
            "sha256": image.sha256,
            "media_type": image.media_type,
            "dimensions": {"width": image.width, "height": image.height},
        }
        for order, image in enumerate((source, candidate))
    ]
    user_text = render_verification_user_text(
        original_prompt=original_prompt,
        requirements=rows,
        preservation_goals=goals,
        change_scope=dict(change_scope),
        image_manifest=manifest,
        schema=schema,
        sources=sources,
        bound_constraints=constraints,
    )
    request = VlmStageRequest.build(
        stage_role="verification",
        stage_name="verify",
        prompt_revision=edit_revision(
            rows, structural=False, sources=sources, bound_constraints=bool(constraints)
        ),
        system_text=VERIFY_SYSTEM_TEXT
        + ("\n\n" + COUNT_SYSTEM_TEXT if asks_count(rows, sources) else "")
        + ("\n\n" + SOURCE_COUNT_SYSTEM_TEXT if asks_source(rows, sources) else "")
        + ("\n\n" + BOUND_CONSTRAINT_SYSTEM_TEXT if constraints else ""),
        user_text=user_text,
        images=(source, candidate),
        response_schema=schema,
    )
    preservation = tuple((f"preserve-{index}", text) for index, text in enumerate(goals))
    context = VerificationValidationContext(
        requirements=tuple(
            FrozenRequirement(requirement_id=identifier, mandatory=True)
            for identifier, _ in requirements
        ),
        preservation_goals=tuple(
            FrozenPreservationGoal(preservation_id=identifier, mandatory=True)
            for identifier, _ in preservation
        ),
    )

    def validate(payload: Mapping[str, Any]) -> VerificationPayload:
        assembled = assemble_verification_payload(
            payload,
            requirements=tuple(
                (identifier, text, True, True, kinds[identifier])
                for identifier, text in requirements
            ),
            preservation_goals=tuple((identifier, text, True) for identifier, text in preservation),
            count_entities=count_entities,
            count_readings=readings,
            count_sources=count_sources,
            bound_constraints=bound_constraints,
        )
        return VerificationPayload.validate_payload(assembled, context=context)

    return request, validate


# Parser bounds for one diagnostic case file and its images.
MAX_DIAGNOSTIC_CASES = 16
MAX_CASE_PROMPT_CHARACTERS = 4_096
MAX_CASE_IMAGE_BYTES = 33_554_432
MAX_CASE_IMAGE_PIXELS = 67_108_864
MAX_CASES_FILE_BYTES = 262_144
CASES_SCHEMA = "r2-wp9-diagnostic-cases-v1"
# Case inputs are project-local evaluation images, never configuration or secrets.
_CASE_IMAGE_DIRECTORIES = frozenset({"runs", "outputs"})


class _CaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


class DiagnosticVerificationInput(_CaseModel):
    """A stored candidate plus what the verifier must keep from SOURCE."""

    candidate: str = Field(min_length=1, max_length=512)
    preservation_goals: tuple[str, ...] = Field(max_length=16)
    change_scope: dict[str, str] = Field(max_length=16)


class DiagnosticCase(_CaseModel):
    """One WP9 case: a stored source image and the original prompt."""

    # Pydantic patterns use search semantics, so the identifier is anchored here.
    case_id: str = Field(pattern=f"^{_IDENTIFIER.pattern}$", max_length=64)
    role: Literal["finding", "control"]
    source: str = Field(min_length=1, max_length=512)
    prompt: str = Field(min_length=1, max_length=MAX_CASE_PROMPT_CHARACTERS)
    verification: DiagnosticVerificationInput | None


class DiagnosticCaseFile(_CaseModel):
    schema_id: Literal["r2-wp9-diagnostic-cases-v1"] = Field(alias="schema")
    cases: tuple[DiagnosticCase, ...] = Field(min_length=1, max_length=MAX_DIAGNOSTIC_CASES)


def load_diagnostic_cases(project_root: str | Path, path: str | Path) -> tuple[DiagnosticCase, ...]:
    """Load a case file under ``configs/``; every case needs a unique identifier."""

    root = resolve_project_root(project_root)
    try:
        resolved = resolve_project_path(
            root, path, approved_directories={"configs"}, require_exists=True
        )
        encoded = resolved.read_bytes()
        if len(encoded) > MAX_CASES_FILE_BYTES:
            raise ValueError("diagnostic case file exceeds its size bound")
        raw = yaml.safe_load(encoded.decode("utf-8"))
        cases = DiagnosticCaseFile.model_validate(raw).cases
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError, ValueError) as error:
        raise VlmDiagnosticError("diagnostic case file is invalid") from error
    identifiers = [case.case_id for case in cases]
    if len(identifiers) != len(set(identifiers)):
        raise VlmDiagnosticError("diagnostic case identifiers must be unique")
    return cases


def load_case_image(
    project_root: str | Path,
    path: str | Path,
    *,
    label: str,
    image_id: str,
) -> InlineImageAttachment:
    """Read one project-local evaluation image and bind its digest and dimensions."""

    root = resolve_project_root(project_root)
    try:
        resolved = resolve_project_path(
            root, path, approved_directories=_CASE_IMAGE_DIRECTORIES, require_exists=True
        )
        if resolved.stat().st_size > MAX_CASE_IMAGE_BYTES:
            raise ValueError("case image exceeds its byte bound")
        data = resolved.read_bytes()
        header = read_encoded_image_header(data, max_image_pixels=MAX_CASE_IMAGE_PIXELS)
        return InlineImageAttachment(
            label=label,
            image_id=image_id,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=header.media_type,
            width=header.width,
            height=header.height,
            data=data,
        )
    except (OSError, ProjectPathError, ValueError) as error:
        raise VlmDiagnosticError(f"case image {image_id} is unavailable or invalid") from error


def case_planning_invocation(
    case: DiagnosticCase, source: InlineImageAttachment
) -> RequirementPlanningInvocation:
    """Build the planner invocation the production format detector would produce."""

    original = build_verified_prompt_envelope(
        request_id=case.case_id, role=PromptRole.ORIGINAL, raw_content=case.prompt, evidence=None
    )
    return RequirementPlanningInvocation(
        request_id=case.case_id,
        allow_cloud=True,
        original_prompt=original,
        enhanced_prompt=None,
        # The diagnostic harness has no job kind (decision 561): the fold stays off.
        edit_instruction=False,
        source_image=PlannerImage(
            image_id=source.image_id,
            sha256=source.sha256,
            media_type=cast(Literal["image/png", "image/jpeg", "image/webp"], source.media_type),
            width=source.width,
            height=source.height,
            data=source.data,
        ),
    )


def structured_case_ledger(invocation: RequirementPlanningInvocation) -> RequirementLedger:
    """Retain application structure without granting model-reading authority."""

    return build_structured_requirement_ledger(
        invocation.original_prompt,
        invocation.enhanced_prompt,
    )


PlannedStatus = Literal["planned", "not_applicable", "not_run"]


@dataclass(frozen=True, slots=True)
class PlannedStage:
    """One case stage in the plan; ``gemini`` marks a planned paid call."""

    case_id: str
    stage_role: VlmStageRole
    status: PlannedStatus
    reason: str | None
    gemini: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "stage_role": self.stage_role,
            "status": self.status,
            "reason": self.reason,
            "gemini_paid_call_planned": self.gemini,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticPlan:
    """The upper bound of calls one run may make; audit and verification are contingent."""

    stages: tuple[PlannedStage, ...]

    @property
    def gemini_calls(self) -> int:
        return sum(stage.gemini for stage in self.stages)

    @property
    def qwen_calls(self) -> int:
        # Two Qwen arms (thinking off and on) per planned stage.
        return 2 * sum(stage.status == "planned" for stage in self.stages)


def plan_diagnostic(
    cases: Sequence[DiagnosticCase],
    *,
    settings: VlmDiagnosticSettings,
    structured_complete: Mapping[str, bool],
) -> DiagnosticPlan:
    """Plan every case stage without network, credential, ledger or GPU access."""

    stages: list[PlannedStage] = []
    for case in cases:
        for stage in VLM_DIAGNOSTIC_STAGES:
            status: PlannedStatus = "planned"
            reason: str | None = None
            if stage == "planner" and structured_complete[case.case_id]:
                status, reason = "not_applicable", "structured_ledger_complete"
            elif stage == "audit":
                reason = "contingent_on_a_complete_ledger"
            elif stage == "verification":
                if case.verification is None:
                    status, reason = "not_run", "no_verification_candidate"
                else:
                    reason = "contingent_on_a_complete_ledger"
            routed = settings.stage_routes.provider_for(stage) == "gemini_diagnostic"
            stages.append(
                PlannedStage(
                    case_id=case.case_id,
                    stage_role=stage,
                    status=status,
                    reason=reason,
                    gemini=routed and status == "planned",
                )
            )
    return DiagnosticPlan(stages=tuple(stages))
