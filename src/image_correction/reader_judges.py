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

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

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
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_LOCAL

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
    resolved: ResolvedRuntimeSettings, settings: ImageReaderSettings
) -> ReaderIdentity:
    """Resolve durable reader identity from current profile data without opening a client."""
    if settings.mode != "judge":
        raise ValueError("an off reader grants no durable model-text authority")
    runtime = resolved.settings
    if settings.provider_id == PROVIDER_LOCAL:
        if runtime.vlm is None:
            raise ValueError("the local reader has no configured VLM")
        return ReaderIdentity(PROVIDER_LOCAL, runtime.vlm.descriptor(settings.role).model_id)
    if settings.provider_id == PROVIDER_CLAUDE:
        if runtime.claude is None or not runtime.claude.enabled:
            raise ValueError("the Claude reader has no enabled profile")
        return ReaderIdentity(PROVIDER_CLAUDE, runtime.claude.model_id)
    if settings.provider_id == PROVIDER_GEMINI:
        if runtime.gemini_vlm is None or not runtime.gemini_vlm.enabled:
            raise ValueError("the Gemini reader has no enabled profile")
        return ReaderIdentity(PROVIDER_GEMINI, runtime.gemini_vlm.model)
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
    chain_kinds: Iterable[str],
    *,
    local: ReaderIdentity | None,
    claude: ReaderIdentity | None,
    gemini: ReaderIdentity | None,
) -> tuple[ReaderIdentity, ...]:
    """The identities of every planner chain member (the chain kinds name the provider)."""

    by_kind = {
        "local_vlm": local,
        "gemini": gemini,
        "claude": claude,
        "claude_escalation": claude,
    }
    found: list[ReaderIdentity] = []
    for kind in chain_kinds:
        identity = by_kind.get(kind)
        if identity is None:
            raise ValueError(f"the planner chain member {kind} has no configured model identity")
        if identity not in found:
            found.append(identity)
    return tuple(found)


def reader_relation(
    reader: ReaderIdentity, planners: Iterable[ReaderIdentity]
) -> VerificationRelation:
    """How the reader relates to the planner chain; ``same_model`` when it is any member's model."""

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
                    # The judge parses and checks its own reply strictly; the client only needs a
                    # JSON object.
                    validator=lambda payload: payload,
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
