"""The provider-aware judge of the independent readers (decisions 589, 454, 528).

Both second readers (``language_fields.reviewed_second_reader`` and
``language_fields.image_reader``) ask the one negation-judge call (``NegationJudgeCallable``). This
module builds that callable for the provider of the reader's ``role`` stage (``local``, ``claude``
or ``gemini``; a provider id from the profile, never a name in logic) and states how the reader
relates to the planner:

* ``local`` leases the stage's inline-completion client (``qwen_negation_judge``).
* ``claude`` and ``gemini`` go through the ``reader`` client of that provider
  (``request_validated`` with the reader call kind), so every call is one counted row of the
  provider's own ledger window (Claude role ``reader``, Gemini stage ``reader``; never the
  audit's) and follows the admission rule of that stage: the request digest must be the pinned
  job's, and a request that forbids the cloud sends nothing. There is no repair, no retry here and
  no fallback to another provider.

``reader_relation`` is the decision-528 shape: the reader may be the planner's own model (the
relation is then recorded as ``same_model``); a profile that sets ``require_different_model`` is
refused at assembly when the reader's provider and model are one of the planner's.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from image_correction.audit_provider_clients import READER_CALL_KIND
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    NegationJudgeError,
    NegationJudgeReply,
    qwen_negation_judge,
)

if TYPE_CHECKING:
    from image_correction.config import ImageReaderSettings, ResolvedRuntimeSettings
    from image_correction.generation_reference_verification import ReferenceVerifyCallable
    from image_correction.requirement_ledger import RequirementLedger
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.verification_contracts import (
    VerificationRelation,
    provider_lineage_identity,
    verification_relation,
)
from image_correction.vlm_prompts import RenderedVlmPrompt
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)

# Protocol-bound: closed failure codes of a refused cloud reader call (no text in a failure).
READER_CLOUD_NOT_ALLOWED: Final = "reader_cloud_not_allowed"
READER_REQUEST_UNBOUND: Final = "reader_request_unbound"
READER_REPLY_MISSING: Final = "reader_reply_missing"
READER_IMAGES_UNSUPPORTED: Final = "reader_images_unsupported"
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")

# A cloud reader requires an explicitly bound request policy; absent/False grants no call.
READER_REQUEST_ALLOW_CLOUD: ContextVar[bool | None] = ContextVar(
    "reader_request_allow_cloud", default=None
)
# The trusted generation adapter binds the original prompt independently of its reply schema.
_READER_ADMISSION_SHA256: ContextVar[str | None] = ContextVar(
    "reader_admission_sha256", default=None
)


def configured_reader_identity(
    resolved: ResolvedRuntimeSettings,
    settings: ImageReaderSettings,
    *,
    backend_role: str | None = None,
) -> ReaderIdentity:
    """Resolve durable reader identity from current profile data without opening a client."""
    if settings.mode != "judge":
        raise ValueError("an off reader grants no durable model-text authority")
    runtime = resolved.settings
    if settings.provider_id == PROVIDER_LOCAL:
        if runtime.vlm is None:
            raise ValueError("the local reader has no configured VLM")
        if backend_role is not None:
            from image_correction.vlm_backends import bound_backend

            backend = bound_backend(runtime, backend_role)
            if backend is not None and backend.provider == PROVIDER_LOCAL:
                return ReaderIdentity(PROVIDER_LOCAL, backend.model_id)
        return ReaderIdentity(PROVIDER_LOCAL, runtime.vlm.descriptor(settings.role).model_id)
    if settings.provider_id == PROVIDER_CLAUDE:
        if runtime.claude is None or not runtime.claude.enabled:
            raise ValueError("the Claude reader has no enabled profile")
        return ReaderIdentity(PROVIDER_CLAUDE, runtime.claude.model_id)
    if settings.provider_id == PROVIDER_GEMINI:
        if runtime.gemini_vlm is None or not runtime.gemini_vlm.enabled:
            raise ValueError("the Gemini reader has no enabled profile")
        return ReaderIdentity(PROVIDER_GEMINI, runtime.gemini_vlm.model)
    if settings.provider_id == PROVIDER_OPENAI and backend_role == "model_text_reader":
        from image_correction.vlm_backends import bound_backend

        backend = bound_backend(runtime, backend_role)
        if backend is not None and backend.provider == PROVIDER_OPENAI:
            return ReaderIdentity(backend.provider, backend.model_id)
    raise ValueError("the reader provider has no identity resolver")


@contextmanager
def bound_reader_request_policy(allow_cloud: bool) -> Iterator[None]:
    """Bind the request's ``policy.allow_cloud`` for reader calls made inside the block."""

    token = READER_REQUEST_ALLOW_CLOUD.set(allow_cloud is True)
    try:
        yield
    finally:
        READER_REQUEST_ALLOW_CLOUD.reset(token)


@dataclass(frozen=True, slots=True)
class ReaderJob:
    """Trusted caller identity and liveness for the metered text readers."""

    mode: Literal["generate", "edit"]
    job_id: str
    original_sha256: str
    active: Callable[[], bool]
    send_once: bool = False


READER_JOB: ContextVar[ReaderJob | None] = ContextVar("reader_job", default=None)


@contextmanager
def bound_reader_job(job: ReaderJob) -> Iterator[None]:
    token = READER_JOB.set(job)
    try:
        yield
    finally:
        READER_JOB.reset(token)


@dataclass(frozen=True, slots=True)
class ReaderIdentity:
    """One model identity: the provider id and the model id the profile configures."""

    provider_id: str
    model_id: str


def ledger_model_authors(ledger: RequirementLedger) -> tuple[ReaderIdentity, ...] | None:
    """Actual ledger-producing attempts, not every configured planner or the last failed route."""
    from image_correction.requirement_ledger import ExtractionMethod, PlannerAttemptOutcome

    authored = tuple(
        item
        for item in ledger.requirements
        if item.source.extraction_method is not ExtractionMethod.STRUCTURED
    )
    if not authored:
        return ()
    if any(not item.source.provider_id for item in authored):
        return None
    try:
        producers = {
            provider_lineage_identity(item.source.provider_id)
            for item in authored
            if item.source.provider_id is not None
        }
    except ValueError:
        return None
    authors_list = []
    for attempt in ledger.planner_attempts:
        if attempt.outcome not in {
            PlannerAttemptOutcome.SUCCEEDED,
            PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        }:
            continue
        if not attempt.provider_id or not attempt.model_id:
            return None
        try:
            if provider_lineage_identity(attempt.provider_id) not in producers:
                continue
        except ValueError:
            return None
        authors_list.append(ReaderIdentity(attempt.provider_id, attempt.model_id))
    authors = tuple(dict.fromkeys(authors_list))
    return authors if len(producers) <= 1 and len(authors) == 1 else None


def planner_identities(
    planner_provider_id: str,
    *,
    local: ReaderIdentity | None,
    claude: ReaderIdentity | None,
    gemini: ReaderIdentity | None,
) -> tuple[ReaderIdentity, ...]:
    """The identity of the one planner backend (decision 1011); a one-element tuple.

    The tuple shape stays so ``reader_relation`` reads a list of planner identities; there is no
    chain, so it never holds more than one.
    """

    by_provider = {PROVIDER_LOCAL: local, PROVIDER_GEMINI: gemini, PROVIDER_CLAUDE: claude}
    identity = by_provider.get(planner_provider_id)
    if identity is None:
        raise ValueError(
            f"the planner backend provider {planner_provider_id!r} has no configured model identity"
        )
    return (identity,)


def reader_relation(
    reader: ReaderIdentity, planners: Iterable[ReaderIdentity]
) -> VerificationRelation:
    """How the reader relates to the planner backend; ``same_model`` when it is that model."""

    relations = [
        verification_relation(
            planner.provider_id, planner.model_id, reader.provider_id, reader.model_id
        )
        for planner in planners
    ]
    if not relations:
        raise ValueError("a reader relation needs at least one planner identity")
    if "same_model" in relations:
        return "same_model"
    if "same_provider_different_model" in relations:
        return "same_provider_different_model"
    return "different_provider"


def require_reader_independence(
    name: str,
    reader: ReaderIdentity,
    planners: Iterable[ReaderIdentity],
    *,
    require_different_model: bool,
) -> VerificationRelation:
    """The reader's relation; refused when the profile requires a different model and it is not."""

    relation = reader_relation(reader, planners)
    if require_different_model and relation == "same_model":
        raise ValueError(
            f"language_fields.{name}.require_different_model is true but the reader "
            f"({reader.provider_id}, {reader.model_id}) is a planner model of this profile"
        )
    return relation


def reader_judge(
    provider_id: str,
    client_context: Callable[[], AbstractContextManager[Any]],
    *,
    profile_allow_cloud: bool,
) -> NegationJudgeCallable:
    """The judge of one provider's reader client; an unknown provider is refused, never mapped."""

    if provider_id == PROVIDER_LOCAL:
        return qwen_negation_judge(client_context)
    if provider_id in {PROVIDER_CLAUDE, PROVIDER_GEMINI}:
        return _cloud_negation_judge(client_context, profile_allow_cloud=profile_allow_cloud)
    if provider_id == PROVIDER_OPENAI:
        with client_context() as judge:
            return cast(NegationJudgeCallable, judge)
    raise ValueError(f"the reader provider {provider_id!r} has no judge adapter")


def _request_digest(schema: Mapping[str, Any]) -> str | None:
    """Return the schema's single reply pin, if valid."""

    properties = schema.get("properties")
    pinned = properties.get("request_sha256") if isinstance(properties, Mapping) else None
    values = pinned.get("enum") if isinstance(pinned, Mapping) else None
    if (
        isinstance(values, (list, tuple))
        and len(values) == 1
        and isinstance(values[0], str)
        and _SHA256.fullmatch(values[0])
    ):
        return values[0]
    return None


def _thaw_schema(node: object) -> Any:
    if isinstance(node, Mapping):
        return {key: _thaw_schema(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_thaw_schema(item) for item in node]
    return node


def _same_json_value(left: object, right: object) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    return left == right


def _json_type_matches(instance: object, declared: object) -> bool:
    names = declared if isinstance(declared, list) else [declared]
    for name in names:
        if name == "string" and isinstance(instance, str):
            return True
        if name == "integer" and isinstance(instance, int) and not isinstance(instance, bool):
            return True
        if (
            name == "number"
            and isinstance(instance, (int, float))
            and not isinstance(instance, bool)
        ):
            return True
        if name == "boolean" and isinstance(instance, bool):
            return True
        if name == "null" and instance is None:
            return True
        if name == "object" and isinstance(instance, dict):
            return True
        if name == "array" and isinstance(instance, list):
            return True
    return False


def _compile_schema_pattern(pattern: str) -> re.Pattern[str]:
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


# Every keyword ``_validate_schema_node`` enforces, plus pure annotations. A schema node using any
# other keyword would be silently unchecked, so it is refused instead (fail-closed allowlist).
_ENFORCED_SCHEMA_KEYWORDS = frozenset(
    {
        "$ref",
        "type",
        "anyOf",
        "enum",
        "const",
        "minLength",
        "maxLength",
        "pattern",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "required",
        "properties",
        "additionalProperties",
        "minItems",
        "maxItems",
        "uniqueItems",
        "prefixItems",
        "items",
    }
)
_ANNOTATION_SCHEMA_KEYWORDS = frozenset(
    {"$defs", "$schema", "$id", "$comment", "title", "description", "default", "examples"}
)


def _validate_schema_node(
    instance: object,
    node: object,
    definitions: Mapping[str, Any],
    active_refs: frozenset[str],
) -> None:
    if not isinstance(node, Mapping):
        return
    if not set(node) <= _ENFORCED_SCHEMA_KEYWORDS | _ANNOTATION_SCHEMA_KEYWORDS:
        raise ValueError("reader reply schema uses a keyword the reader check does not enforce")
    if "additionalProperties" in node and not isinstance(node["additionalProperties"], bool):
        raise ValueError("reader reply schema additionalProperties must be a boolean")
    reference = node.get("$ref")
    if reference is not None:
        name = reference.removeprefix("#/$defs/") if isinstance(reference, str) else None
        if name is None or name not in definitions or name in active_refs:
            raise ValueError("reader reply schema reference is unresolved")
        _validate_schema_node(instance, definitions[name], definitions, active_refs | {name})
        return
    if "type" in node and not _json_type_matches(instance, node["type"]):
        raise ValueError("reader reply type does not match schema")
    alternatives = node.get("anyOf")
    if isinstance(alternatives, list) and alternatives:
        for branch in alternatives:
            try:
                _validate_schema_node(instance, branch, definitions, active_refs)
                break
            except ValueError:
                continue
        else:
            raise ValueError("reader reply matches no schema alternative")
    choices = node.get("enum")
    if isinstance(choices, list) and not any(_same_json_value(instance, item) for item in choices):
        raise ValueError("reader reply value is outside schema enum")
    if "const" in node and not _same_json_value(instance, node["const"]):
        raise ValueError("reader reply value differs from schema const")
    if isinstance(instance, str):
        minimum_len = node.get("minLength")
        if type(minimum_len) is int and len(instance) < minimum_len:
            raise ValueError("reader reply string shorter than minLength")
        maximum_len = node.get("maxLength")
        if type(maximum_len) is int and len(instance) > maximum_len:
            raise ValueError("reader reply string longer than maxLength")
        pattern = node.get("pattern")
        if pattern is not None:
            if not isinstance(pattern, str):
                raise ValueError("reader reply schema pattern is invalid")
            try:
                compiled = _compile_schema_pattern(pattern)
            except re.error as error:
                raise ValueError("reader reply schema pattern is invalid") from error
            if compiled.search(instance) is None:
                raise ValueError("reader reply string does not match schema pattern")
    elif isinstance(instance, (int, float)) and not isinstance(instance, bool):
        min_val = node.get("minimum")
        if (
            isinstance(min_val, (int, float))
            and not isinstance(min_val, bool)
            and instance < min_val
        ):
            raise ValueError("reader reply number is below minimum")
        max_val = node.get("maximum")
        if (
            isinstance(max_val, (int, float))
            and not isinstance(max_val, bool)
            and instance > max_val
        ):
            raise ValueError("reader reply number is above maximum")
        ex_min = node.get("exclusiveMinimum")
        if (
            isinstance(ex_min, (int, float))
            and not isinstance(ex_min, bool)
            and not instance > ex_min
        ):
            raise ValueError("reader reply number is not above exclusiveMinimum")
        ex_max = node.get("exclusiveMaximum")
        if (
            isinstance(ex_max, (int, float))
            and not isinstance(ex_max, bool)
            and not instance < ex_max
        ):
            raise ValueError("reader reply number is not below exclusiveMaximum")
    elif isinstance(instance, dict):
        required = node.get("required")
        if isinstance(required, list) and any(name not in instance for name in required):
            raise ValueError("reader reply is missing a required property")
        properties = node.get("properties")
        declared = properties if isinstance(properties, Mapping) else {}
        if node.get("additionalProperties") is False and any(
            name not in declared for name in instance
        ):
            raise ValueError("reader reply contains an unexpected property")
        if isinstance(properties, Mapping):
            for key, child in properties.items():
                if key in instance:
                    _validate_schema_node(instance[key], child, definitions, active_refs)
    elif isinstance(instance, list):
        min_items = node.get("minItems")
        if type(min_items) is int and len(instance) < min_items:
            raise ValueError("reader reply array is shorter than minItems")
        max_items = node.get("maxItems")
        if type(max_items) is int and len(instance) > max_items:
            raise ValueError("reader reply array exceeds maxItems")
        if node.get("uniqueItems") is True:
            encoded = [
                json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                for item in instance
            ]
            if len(encoded) != len(set(encoded)):
                raise ValueError("reader reply array items must be unique")
        prefix = node.get("prefixItems")
        prefix_nodes = prefix if isinstance(prefix, list) else []
        for index, item in enumerate(instance):
            child = prefix_nodes[index] if index < len(prefix_nodes) else node.get("items")
            _validate_schema_node(item, child, definitions, active_refs)


def _validate_reader_payload(
    payload: Mapping[str, Any], schema: Mapping[str, Any]
) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("reader reply must be a JSON object")
    thawed = _thaw_schema(schema)
    definitions = thawed.get("$defs", {}) if isinstance(thawed, Mapping) else {}
    # Fail closed before the provider client treats an echoed schema or malformed JSON as valid.
    _validate_schema_node(
        dict(payload),
        thawed,
        definitions if isinstance(definitions, Mapping) else {},
        frozenset(),
    )
    return payload


def _cloud_negation_judge(
    client_context: Callable[[], AbstractContextManager[Any]], *, profile_allow_cloud: bool
) -> NegationJudgeCallable:
    def judge(
        *,
        system_text: str,
        user_text: str,
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> NegationJudgeReply:
        if profile_allow_cloud is not True or READER_REQUEST_ALLOW_CLOUD.get() is not True:
            raise NegationJudgeError(READER_CLOUD_NOT_ALLOWED)
        reply_sha256 = _request_digest(response_schema)
        if reply_sha256 is None:
            raise NegationJudgeError(READER_REQUEST_UNBOUND)
        # Direct readers pin their registered request in the schema. Generation with entity rows
        # pins the cohort there and binds the original prompt SHA separately.
        admission_sha256 = _READER_ADMISSION_SHA256.get() or reply_sha256
        prompt = RenderedVlmPrompt(
            stage=READER_CALL_KIND,
            system_text=system_text,
            user_text=user_text,
            images=(),
            templates=(),
            system_utf8_bytes=len(system_text.encode("utf-8")),
            user_utf8_bytes=len(user_text.encode("utf-8")),
        )
        try:
            with client_context() as client:
                result = client.request_validated(
                    prompt=prompt,
                    images=(),
                    owner_run_id=owner_run_id,
                    validator=lambda payload: _validate_reader_payload(payload, response_schema),
                    expected_schema=response_schema,
                    call_kind=READER_CALL_KIND,
                    original_prompt_sha256=admission_sha256,
                    allow_cloud=True,
                    timeout_seconds=timeout_seconds,
                )
        except QwenClientError as error:
            received = [
                NegationJudgeReply(content=item.content, sha256=item.sha256, model=item.model)
                for item in error.raw_responses
                if isinstance(item, OwnedRawResponse)
            ]
            raise NegationJudgeError(error.code, received[-1:]) from None
        raws = [item for item in result.raw_responses if isinstance(item, OwnedRawResponse)]
        if not raws:
            raise NegationJudgeError(READER_REPLY_MISSING)
        raw = raws[-1]
        # The reply's own text is re-serialised only by the provider; the digest is the client's.
        return NegationJudgeReply(
            content=raw.content,
            sha256=raw.sha256,
            model=raw.model,
            model_identity=raw.model_identity,
        )

    return judge


def reader_as_verifier(
    judge: NegationJudgeCallable | None, *, request_sha256: str
) -> ReferenceVerifyCallable | None:
    """The reader's judge behind the ``ReferenceVerifyCallable`` shape of the generation judge.

    The verified original prompt SHA binds cloud admission. The reply schema keeps the caller's
    cohort digest when present and pins the original prompt SHA for pattern-only callers.
    Images are refused. A missing reader returns ``None``.
    """
    from image_correction.generation_reference_verification import (
        ReferenceVerifierError,
        VerifierReply,
    )

    if judge is None:
        return None
    if _SHA256.fullmatch(request_sha256) is None:
        raise ValueError("a reader request digest must be a lowercase sha256")

    def verify(
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply:
        if images:
            raise ReferenceVerifierError(READER_IMAGES_UNSUPPORTED)
        properties = response_schema.get("properties")
        if not isinstance(properties, Mapping) or "request_sha256" not in properties:
            raise ReferenceVerifierError(READER_REQUEST_UNBOUND)
        digest_property = properties["request_sha256"]
        # The occurrence-aware judge pins its full cohort digest. Legacy callers supply a
        # pattern and keep the original prompt digest here.
        if not isinstance(digest_property, Mapping) or "enum" not in digest_property:
            digest_property = {"type": "string", "enum": [request_sha256]}
        pinned = {
            **response_schema,
            "properties": {
                **properties,
                "request_sha256": digest_property,
            },
        }
        token = _READER_ADMISSION_SHA256.set(request_sha256)
        try:
            reply = judge(
                system_text=system_text,
                user_text=user_text,
                owner_run_id=owner_run_id,
                response_schema=pinned,
                timeout_seconds=timeout_seconds,
            )
        except NegationJudgeError as error:
            raise ReferenceVerifierError(
                error.code, [item.sha256 for item in error.replies][-1:]
            ) from None
        finally:
            _READER_ADMISSION_SHA256.reset(token)
        return VerifierReply(content=reply.content, sha256=reply.sha256, model=reply.model)

    return verify


def reader_identity_record(
    reader: ReaderIdentity, relation: VerificationRelation, *, require_different_model: bool
) -> dict[str, Any]:
    """The evidence of one reader: its identity, relation (``same_model`` always visible) and
    whether the profile required a different model."""

    return {
        "provider_id": reader.provider_id,
        "model_id": reader.model_id,
        "relation": relation,
        "same_model": relation == "same_model",
        "require_different_model": require_different_model,
    }


__all__ = [
    "READER_CALL_KIND",
    "READER_CLOUD_NOT_ALLOWED",
    "READER_IMAGES_UNSUPPORTED",
    "READER_REQUEST_ALLOW_CLOUD",
    "READER_REQUEST_UNBOUND",
    "ReaderIdentity",
    "bound_reader_request_policy",
    "planner_identities",
    "reader_as_verifier",
    "reader_identity_record",
    "reader_judge",
    "reader_relation",
    "require_reader_independence",
]
