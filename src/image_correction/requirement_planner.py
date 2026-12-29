"""Provider-neutral requirement planning on the one backend the profile binds (decision 1011)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import threading
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import pairwise
from typing import (
    Annotated,
    Any,
    Final,
    Literal,
    NamedTuple,
    Protocol,
    Self,
    TypeGuard,
    cast,
    get_args,
)
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
    model_validator,
)

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.claude_capabilities import ClaudePreDispatchError
from image_correction.contracts import (
    PLANNER_ATTEMPT_PROTOCOL_LIMIT,
    PlannerWireRevision,
    RegistryId,
    Sha256Digest,
)
from image_correction.fold_order_check import (
    OrderCheckProvider,
    OrderCheckRun,
    run_order_check,
    supports_order_check,
    unsupported_order_check,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.language_fields import (
    LANGUAGE_FIELDS_MODES,
    LanguageFieldsMode,
    attach_language_record,
    refuse_ignored_fields,
)
from image_correction.planner_failure_capture import FailedReply, PlannerFailureCapture
from image_correction.planner_schema_diagnostics import (
    MAX_REFUSAL_PROBLEMS,
    PlannerSchemaClassification,
    classify_failed_planner_text,
    classify_planner_validation_error,
    planner_field_problems_of_text,
    planner_refusal_repairable,
    schema_evidence_fields,
)
from image_correction.planner_wire_schema import (
    NEGATION_WIRE_SUFFIX,
    excerpt_character_pattern,
    planner_wire_schema_revision,
    project_requirement_planner_wire_schema,
    require_generation_count_scopes,
    require_negation_inventories,
    requirement_planner_wire_schema_sha256,
)
from image_correction.prompts import PromptEnvelope, PromptRole
from image_correction.qwen_client import (
    JsonStructureError,
    QwenClientError,
    parse_single_json_object,
)
from image_correction.requirement_ledger import (
    ABSENT_NEGATIVE_SCOPE,
    LOCAL_PLANNER_PROVIDER_ID,
    NEGATIVE_REPAIR_SKIPPED,
    OPERATION_ISSUE_CODES,
    OPERATION_REPAIR_CHANGED,
    SELECTOR_REPAIR_SKIPPED,
    UNREADABLE_REPAIR_SCOPE,
    UNSAFE_NEGATIVE_SCOPE,
    UNSAFE_SELECTOR_SCOPE,
    WHOLE_REFUSAL_SCOPE,
    BoundRequirement,
    CoverageVerdict,
    ExtractionMethod,
    LanguageItemRecord,
    LedgerDiagnostic,
    LedgerRequirement,
    LedgerStatus,
    NegativeScopeBaseline,
    OperationRetagBaseline,
    OperationRetagEvidence,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerCaptureLabel,
    PlannerEscalationFailureCode,
    PlannerIssue,
    PlannerQwenFailureCode,
    PlannerReplyAnalysis,
    PlannerSchemaCode,
    RepairSkipReason,
    RequirementLedger,
    RequirementPlannerPayload,
    TextBaseline,
    admit_operation_retag,
    analyse_planner_reply,
    build_structured_requirement_ledger,
    carry_unbound_text,
    decode_contextual_repair_baseline,
    decode_planner_reply,
    escalation_failure_code_matches_outcome,
    flagged_event_spans,
    flagged_negative_spans,
    ledger_from_planner_payload,
    negative_scope_baseline,
    normalize_negation_inventory_reply,
    operation_issue_from_attempts,
    operation_retag_baseline,
    planner_order_candidates,
    planner_payload_version,
    qwen_failure_code_matches_outcome,
    raw_negative_scope_baseline,
    raw_selector_baseline,
    record_repair_skip,
    repair_changes_selectors,
    repair_changes_text,
    repair_raises_edit_command,
    repair_raises_edit_flag,
    repair_supplied_negative_targets,
    require_attempt_evidence,
    resolve_planner_payload,
    selector_baseline,
    text_baseline,
    uncarried_removal_targets,
    unparsed_domain_reason,
    unreadable_text_baseline,
    untyped_planner_segments,
    with_repaired_negative_targets,
    without_participantless_predicate_negatives,
)
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    stored_provider_id,
)

PLANNER_CONTRACT_VERSION: Literal["1"] = "1"
# V52 (n7fix6) = V35 plus the v15 structure sentences, the count-noun illustrations and, for a
# job that is not an edit, the generation sentence and the schema offer without removal/swap.
# V53 (n7fix7) adds two structure sentences: negatives sharing one clause use that whole clause,
# and a relation negative uses predicate with both participants in depends_on.
# V54 (n7fix8) drops that relation clause (a predicate negative may not depend on an excluded
# entity, ``planner_negative_target_participants``) and states the two admitted shapes instead.
PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V54"
PLANNER_REQUIRED_PROMPT_REVISION = PLANNER_PROMPT_REVISION
# The standalone v15 edit prompt includes per-segment coverage and bound preservation.
# V62 to V65 (keepfix) replace V58 to V61, retag repairs included: the edit planner is told that a
# keep clause is one predicate row naming every entity inside it (``negative_scope_fold``).
PLANNER_V15_EDIT_PROMPT_REVISION: Final = "REQUIREMENT_LEDGER_V62"
PLANNER_V16_EDIT_PROMPT_REVISION: Final = "REQUIREMENT_LEDGER_V63"
PLANNER_V15_ANCHOR_ROLE_REVISION: Final = "REQUIREMENT_LEDGER_V64"
PLANNER_V16_ANCHOR_ROLE_REVISION: Final = "REQUIREMENT_LEDGER_V65"
PLANNER_V15_ANCHOR_ROLE_RETAG_REVISION: Final = "REQUIREMENT_LEDGER_RETAG_REPAIR_V64"
PLANNER_V16_ANCHOR_ROLE_RETAG_REVISION: Final = "REQUIREMENT_LEDGER_RETAG_REPAIR_V65"
# Wire v16 generation (V47 before n7fix6) and the wire v16 retag repair (V48 before n7fix6).
PLANNER_V16_GENERATION_REVISION: Final = "REQUIREMENT_LEDGER_V51"
PLANNER_V16_RETAG_REPAIR_REVISION: Final = "REQUIREMENT_LEDGER_RETAG_REPAIR_V63"
# V23 = V22 plus the language-fields paragraph and wire-v10; only a profile with
# ``requirement_planner.language_fields.mode: required`` renders it. V24 (part 6) adds the
# language-neutral rule that a reference image named by number or position is not a count, and
# the depends_on sentence of the field repair text; V23 is retired (no profile pins it).
PLANNER_PROMPT_REVISION_V24 = "REQUIREMENT_LEDGER_V24"
# V25 (G2h) = V24 plus the count-noun sentence and wire-v11: the planner call's ``required`` render.
# The merged call shares the V24 text until its own revision.
PLANNER_PROMPT_REVISION_V25 = "REQUIREMENT_LEDGER_V25"
# V26 (G7b) = V25 plus the relation sentence and wire-v12: the ``required`` render of a request that
# asks for the relation fields (the planner and the merged call both do).
PLANNER_PROMPT_REVISION_V26 = "REQUIREMENT_LEDGER_V26"


def planner_prompt_revision(
    language_fields: bool, *, count_noun: bool = False, relation: bool = False
) -> str:
    """The prompt revision a request with (or without) the language fields is rendered under."""

    return PLANNER_REQUIRED_PROMPT_REVISION if language_fields else PLANNER_PROMPT_REVISION


# Protocol-bound diagnostic code of a repair that dropped or re-typed a first-reply item.
REPAIR_DROPPED_REQUIREMENT_CODE = "planner_repair_dropped_requirement"
REPAIR_CHANGED_NEGATIVE_SCOPE_CODE = "planner_repair_changed_negative_scope"
# T-E2d: a repair added, moved, widened, re-polarised or dropped a text carrier of the first reply.
REPAIR_CHANGED_TEXT_CODE = "planner_repair_changed_text"
REPAIR_UNTRUSTED_CODE = "planner_repair_untrusted"
_REPAIR_LINEAGE_CODES = frozenset(
    {
        OPERATION_REPAIR_CHANGED,
        EDIT_COUNT_VERDICT_REQUIRED,
        REPAIR_DROPPED_REQUIREMENT_CODE,
        REPAIR_CHANGED_NEGATIVE_SCOPE_CODE,
        REPAIR_CHANGED_TEXT_CODE,
        REPAIR_UNTRUSTED_CODE,
    }
)


class PlannerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class PlannerProviderKind(StrEnum):
    LOCAL = PROVIDER_LOCAL
    GEMINI = PROVIDER_GEMINI
    CLAUDE = PROVIDER_CLAUDE
    OPENAI = PROVIDER_OPENAI
    LUNA_AGENT_SIMULATION = "luna_agent_simulation"

    @classmethod
    def _missing_(cls, value: object) -> PlannerProviderKind | None:
        # Read side only: a stored record keeps its retired spelling (``qwen``,
        # ``gemini_flash_lite``) and resolves to the current member (decision 456).
        resolved = stored_provider_id(value) if isinstance(value, str) else None
        return cls(resolved) if resolved is not None and resolved != value else None


class PlannerDeploymentMode(StrEnum):
    MANAGED_LOCAL = "managed_local"
    EXTERNAL = "external"
    CLOUD_HOSTED = "cloud_hosted"
    EVALUATION_REPLAY = "evaluation_replay"


class PlannerProviderDescriptor(PlannerModel):
    """Versioned provider identity without a credential value, and what the provider can do.

    The three capability fields are stated by each provider adapter; the planner chain reads
    them and never the provider's name (``provider_kind`` is identity for evidence only).
    """

    contract_version: Literal["1"] = PLANNER_CONTRACT_VERSION
    provider_id: RegistryId
    provider_kind: PlannerProviderKind
    model_id: RegistryId
    runtime_revision: RegistryId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    deployment_mode: PlannerDeploymentMode
    production_eligible: StrictBool
    # The provider keeps its first reply for one bounded repair attempt when it stands first.
    structured_repair: StrictBool
    # The provider stands first only for a request that allows the cloud; a local member may
    # follow it, and no attempt is made or recorded without the permission.
    cloud_first: StrictBool
    # Its replies carry the local runtime's failure evidence, and its failed attempts may be
    # retried locally or escalated (a local planner).
    local_runtime: StrictBool
    endpoint: str | None = Field(default=None, min_length=1, max_length=2_048, repr=False)
    credential_ref: RegistryId | None = None

    @field_validator("endpoint")
    @classmethod
    def endpoint_is_redacted_https_boundary(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("external planner endpoint must be an HTTPS origin without secrets")
        path = parsed.path.rstrip("/")
        if path != "/v1":
            raise ValueError("external planner endpoint path must be exactly /v1")
        try:
            port = parsed.port
        except ValueError as error:
            raise ValueError("external planner endpoint port is invalid") from error
        authority = parsed.hostname.casefold()
        if port is not None:
            authority = f"{authority}:{port}"
        return urlunsplit(("https", authority, "/v1", "", ""))

    @model_validator(mode="after")
    def deployment_boundary_is_explicit(self) -> Self:
        if self.deployment_mode is PlannerDeploymentMode.EXTERNAL:
            if self.endpoint is None or self.credential_ref is None:
                raise ValueError("external planner service requires HTTPS and an opaque credential")
        elif self.endpoint is not None:
            raise ValueError("only an external planner service accepts an endpoint")
        if self.deployment_mode is PlannerDeploymentMode.CLOUD_HOSTED:
            if self.credential_ref is None:
                raise ValueError("cloud planner requires an opaque credential reference")
        elif self.deployment_mode is not PlannerDeploymentMode.EXTERNAL and self.credential_ref:
            raise ValueError("only external or cloud planners accept a credential reference")
        cloud = self.deployment_mode is PlannerDeploymentMode.CLOUD_HOSTED
        if self.cloud_first and not cloud:
            raise ValueError("a cloud-first planner must be cloud hosted")
        if self.local_runtime and (cloud or self.cloud_first or self.structured_repair):
            raise ValueError("a local-runtime planner is not cloud first and has no cloud repair")
        if self.provider_kind is PlannerProviderKind.LUNA_AGENT_SIMULATION:
            if (
                self.production_eligible
                or self.deployment_mode is not PlannerDeploymentMode.EVALUATION_REPLAY
            ):
                raise ValueError("Luna is permitted only as non-production evaluation replay")
        elif self.deployment_mode is PlannerDeploymentMode.EVALUATION_REPLAY:
            raise ValueError("production planner kinds cannot masquerade as evaluation replay")
        return self


class PlannerImage(PlannerModel):
    """Inline source image owned by one planner invocation."""

    label: Literal["SOURCE"] = "SOURCE"
    image_id: RegistryId
    sha256: Sha256Digest
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    data: Annotated[bytes, Field(min_length=1, max_length=134_217_728, repr=False)]

    @model_validator(mode="after")
    def data_matches_digest(self) -> Self:
        if hashlib.sha256(self.data).hexdigest() != self.sha256:
            raise ValueError("planner image hash does not match its bytes")
        return self


PLANNER_SOURCE_IMAGE_MISSING_CODE = "planner_source_image_missing"


class PlannerSourceImageMissingError(ValueError):
    """A planning call that owes SOURCE (an edit, or a prompt that shows it) has no image."""

    code = PLANNER_SOURCE_IMAGE_MISSING_CODE

    def __init__(self, message: str | None = None) -> None:
        # The optional message keeps copy and pickle round trips (args are re-fed to __init__).
        super().__init__(
            message
            or f"{PLANNER_SOURCE_IMAGE_MISSING_CODE}: include_source_image requires a source image"
        )


class RequirementPlanningInvocation(PlannerModel):
    """One planning request.

    ``source_image`` is required but nullable on purpose: correction always passes its
    SOURCE, and generation passes an explicit ``None`` because it has no source canvas.
    There is no default, so a correction caller that forgets the image fails validation
    instead of silently planning from text alone.
    """

    request_id: RegistryId
    allow_cloud: StrictBool
    original_prompt: PromptEnvelope
    enhanced_prompt: PromptEnvelope | None = None
    source_image: PlannerImage | None
    # Decision 561: True only for an Images Edit job (the request's typed ``edit_job``); no
    # default, so a caller that cannot know says False explicitly. Read only by the
    # edit-fragment fold of the ledger.
    edit_instruction: StrictBool
    # Decision 236 job whose escalation caps and window entry every role shares; a
    # service with escalation refuses an invocation without one (never per-call ids).
    escalation_job_id: RegistryId | None = None

    @model_validator(mode="after")
    def prompt_roles_are_fixed(self) -> Self:
        if (
            self.original_prompt.role is not PromptRole.ORIGINAL
            or not self.original_prompt.authoritative
        ):
            raise ValueError("planning requires the authoritative original prompt")
        if self.enhanced_prompt is not None:
            if (
                self.enhanced_prompt.role is not PromptRole.ENHANCED
                or self.enhanced_prompt.authoritative
            ):
                raise ValueError("enhanced prompt context must remain non-authoritative")
            if self.enhanced_prompt.prompt_id == self.original_prompt.prompt_id:
                raise ValueError("enhanced prompt provenance must use a distinct prompt ID")
        return self


# Artifact-bound identities of the negation-inventory prompt text, one per wire: decision 1155
# changed the v15 generation text only, so v16 keeps the revision its unchanged bytes have.
_NEGATION_PROMPT_SUFFIXES: Final[dict[PlannerWireRevision, str]] = {
    "v15": "_GEN_NEGATIONS_V04",
    "v16": "_GEN_NEGATIONS_V03",
}


@dataclass(frozen=True, slots=True)
class RenderedPlannerPrompt:
    stage: str
    system_text: str
    user_text: str
    response_schema: dict[str, Any]
    prompt_revision: str
    sha256: str
    include_source_image: bool
    wire_revision: PlannerWireRevision
    # 1-based position of a fresh attempt among the request's fresh attempts, 0 for every other
    # call; a provider reads it only to name that call apart from its siblings.
    fresh_ordinal: int = 0
    anchor_roles: bool = False

    @property
    def inventories(self) -> bool:
        return self.prompt_revision.endswith(tuple(_NEGATION_PROMPT_SUFFIXES.values()))


def supports_fresh_attempts(provider: object) -> bool:
    """True when ``provider`` can serve a further, separately named normal call of one request."""

    return getattr(provider, "fresh_attempts", False) is True


def shows_source_image(
    invocation: RequirementPlanningInvocation, *, include_source_image: bool
) -> bool:
    """Whether this call shows SOURCE under the profile's ``include_source_image``.

    The key applies to a call that carries an image (decision 1069): text-to-image
    generation has none by its nature and plans from text. An edit owes its image, so one
    that lost it is refused, never planned from text. A correction that is not an edit owes
    it too; the correction gate refuses that invocation before planning.
    """

    if not include_source_image:
        return False
    if invocation.source_image is not None:
        return True
    if invocation.edit_instruction:
        raise PlannerSourceImageMissingError()
    return False


def require_prompt_source_image(
    invocation: RequirementPlanningInvocation, prompt: RenderedPlannerPrompt
) -> PlannerImage | None:
    """Return the image a provider must send, or ``None`` when the prompt is text-only.

    The rendered prompt decides: an image is dereferenced only when the prompt says it
    includes SOURCE, and then it must exist. This is the single provider-side guard, so a
    text-only generation invocation never reaches an attribute of a missing image.
    """

    if not prompt.include_source_image:
        return None
    if invocation.source_image is None:
        raise PlannerSourceImageMissingError()
    return invocation.source_image


class PlannerLocalReplyBinding(PlannerModel):
    """Decision 1050: what a local planner adapter observed about one received reply.

    Minted only by the local Qwen adapter when the served model alias and the call identity
    matched its configuration and the received bytes re-hash to the client's digest. The
    artifact digest is the configured descriptor's, so in every deployment mode it is a
    configuration claim checked by the project, never a third-party attestation.
    """

    provider_id: RegistryId
    model_id: RegistryId
    runtime_revision: RegistryId
    artifact_identity_sha256: Sha256Digest
    reply_sha256: Sha256Digest


# Duck-typed attribute of a local planner adapter that carries its configured artifact digest
# (protocol-bound name; an adapter without it never mints or verifies a local reply binding).
LOCAL_REPLY_ARTIFACT_ATTRIBUTE: Final = "local_reply_artifact_sha256"
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


def is_sha256_hex(value: object) -> bool:
    """Whether ``value`` is a lowercase 64-digit hexadecimal SHA-256 digest string."""

    return type(value) is str and _SHA256_HEX.fullmatch(value) is not None


def configured_local_reply_artifact(provider: object) -> str | None:
    """The artifact digest a local planner adapter was configured with, or ``None``."""

    value = getattr(provider, LOCAL_REPLY_ARTIFACT_ATTRIBUTE, None)
    return value if is_sha256_hex(value) else None


class PlannerProviderCompletion(PlannerModel):
    provider_id: RegistryId
    model_id: RegistryId
    content: Annotated[str, Field(min_length=1, repr=False)]
    sha256: Sha256Digest
    # Decision 1050: set only by the local Qwen adapter (see ``PlannerLocalReplyBinding``).
    local_reply: PlannerLocalReplyBinding | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def content_matches_digest(self) -> Self:
        if hashlib.sha256(self.content.encode("utf-8")).hexdigest() != self.sha256:
            raise ValueError("planner completion hash does not match its content")
        return self


def provider_failure_detail(error: BaseException) -> str:
    """``APIStatusError:529``: the class name and HTTP status of a failed call, nothing else.

    Evidence that tells two ``provider_failure`` attempts apart without keeping any text of the
    exception: no message, body, URL or header. A class name outside the evidence grammar, or a
    status that is not an HTTP status code, is dropped to the safe part (``Exception``).
    """

    name = error.failure_type if isinstance(error, ClaudePreDispatchError) else type(error).__name__
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,47}", name) is None:
        name = "Exception"
    status = getattr(error, "status_code", None)
    if type(status) is int and 100 <= status <= 599:
        return f"{name}:{status}"
    return name


@dataclass(frozen=True, slots=True)
class PlannerRejectedResponseIdentity:
    """Observed provider, model and text digest of a reply refused by the payload validator."""

    provider_id: str
    model_id: str
    sha256: str


class PlannerProviderError(RuntimeError):
    """Redacted provider failure used for bounded routing decisions."""

    def __init__(
        self,
        outcome: PlannerAttemptOutcome,
        *,
        response_sha256: str | None = None,
        qwen_failure_code: PlannerQwenFailureCode | None = None,
        retry_safe: bool = False,
        retry_at: float | None = None,
        escalation_failure_code: PlannerEscalationFailureCode | None = None,
        schema_classification: PlannerSchemaClassification | None = None,
        schema_capture: PlannerCaptureLabel | None = None,
        response_identity: PlannerRejectedResponseIdentity | None = None,
        refused_content: str | None = None,
        provider_detail: str | None = None,
        request_sent: bool = True,
        pre_dispatch: ClaudePreDispatchError | None = None,
    ) -> None:
        if outcome is PlannerAttemptOutcome.SUCCEEDED:
            raise ValueError("provider failures cannot use a succeeded outcome")
        super().__init__("Requirement planner provider failed.")
        self.outcome = outcome
        # The exception class (and HTTP status) of a call that returned no reply; the grammar is
        # checked where the evidence is built, so a malformed value is refused there.
        self.provider_detail = provider_detail
        self.request_sent = request_sent
        self.pre_dispatch = pre_dispatch
        if pre_dispatch is not None and request_sent:
            raise ValueError("a pre-dispatch refusal cannot have sent a request")
        self.response_sha256 = response_sha256
        self.response_identity = response_identity
        # The text of a reply the payload model refused, so one repair can show it back (decision
        # 580). Held in memory for that repair only: never logged, never part of the message.
        if refused_content is not None and schema_classification is None:
            raise ValueError("a refused reply needs its schema classification")
        self.refused_content = refused_content
        if schema_capture is not None and schema_classification is None:
            raise ValueError("a saved failing reply needs its schema classification")
        # What the opt-in saved-reply write did (decision 551); a label, never the reply.
        self.schema_capture = schema_capture
        # Fixed labels of a reply the provider received and its validator refused (never text);
        # the outcome stays a response failure, so routing and repair rules do not change.
        if schema_classification is not None and (
            outcome is not PlannerAttemptOutcome.RESPONSE_FAILURE or response_sha256 is None
        ):
            raise ValueError("schema classification needs a received response failure")
        self.schema_classification = schema_classification
        if escalation_failure_code is not None and (
            not isinstance(escalation_failure_code, PlannerEscalationFailureCode)
            or not escalation_failure_code_matches_outcome(escalation_failure_code, outcome)
        ):
            raise ValueError("escalation failure code does not match planner outcome")
        self.escalation_failure_code = escalation_failure_code
        if qwen_failure_code is not None and not isinstance(
            qwen_failure_code, PlannerQwenFailureCode
        ):
            raise TypeError("Qwen failure code must be a fixed enum value")
        if not qwen_failure_code_matches_outcome(qwen_failure_code, outcome):
            raise ValueError("Qwen failure code does not match planner outcome")
        self.qwen_failure_code = qwen_failure_code
        if type(retry_safe) is not bool:
            raise TypeError("provider retry safety must be boolean")
        self.retry_safe = retry_safe
        self.retry_at = retry_at

    def verifies_response_identity(self, descriptor: PlannerProviderDescriptor) -> bool:
        identity = self.response_identity
        return (
            self.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
            and self.request_sent is True
            and self.provider_detail is None
            and self.escalation_failure_code is None
            and self.qwen_failure_code is None
            and self.schema_classification is not None
            and self.schema_classification.category == "payload_validation"
            and descriptor.provider_kind is PlannerProviderKind.CLAUDE
            and descriptor.provider_id == PROVIDER_CLAUDE
            and isinstance(identity, PlannerRejectedResponseIdentity)
            and identity.provider_id == descriptor.provider_id
            and identity.model_id == descriptor.model_id
            and identity.sha256 == self.response_sha256
        )


class PlannerProvider(Protocol):
    descriptor: PlannerProviderDescriptor

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion: ...


class PlannerServiceDecision(StrEnum):
    COMPLETE = "complete"
    NEEDS_REVIEW = "needs_review"


class RequirementPlanningResult(PlannerModel):
    ledger: RequirementLedger
    decision: PlannerServiceDecision
    fallback_used: bool

    @model_validator(mode="after")
    def decision_matches_ledger(self) -> Self:
        expected = (
            PlannerServiceDecision.COMPLETE
            if self.ledger.status is LedgerStatus.COMPLETE
            else PlannerServiceDecision.NEEDS_REVIEW
        )
        if self.decision is not expected:
            raise ValueError("planner decision must match ledger completeness")
        return self


@dataclass(frozen=True, slots=True)
class PlannerConcurrencySnapshot:
    admitted: int
    completed: int
    rejected: int
    active: int
    max_active: int


class PlannerBusyError(RuntimeError):
    """Raised when the bounded planner queue cannot admit more work."""


class _RepairSkippedError(RuntimeError):
    def __init__(self, reason: RepairSkipReason, *, fallback_used: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.fallback_used = fallback_used


class _OperationPlanningStoppedError(RuntimeError):
    """An incomplete operation has no further authorized call."""


class _PlanningAttempts(list[PlannerAttemptEvidence]):
    retag: OperationRetagBaseline | None = None
    first_ledger: RequirementLedger | None = None
    normalized_reply: tuple[str, str] | None = None


class RequirementPlannerService:
    """Run the one planner backend and its bounded retry or repair (decision 1011).

    ``primary`` is the provider of the backend ``vlm_role_backends.edit_planner`` binds. There is
    no fallback and no escalation: a failing backend ends in a review ledger from the attempts
    already made, and no second provider is ever called.
    """

    def __init__(
        self,
        *,
        primary: PlannerProvider,
        max_concurrency: int,
        max_queue_size: int,
        timeout_seconds: float,
        cleanup_timeout_seconds: float,
        max_response_bytes: int,
        include_source_image: bool,
        primary_repair_attempts: int,
        local_attempts: int,
        max_attempts: int,
        failure_capture: PlannerFailureCapture | None = None,
        order_check_timeout_seconds: float | None,
        language_fields_mode: LanguageFieldsMode,
        language_fields_max_quote_characters: int | None = None,
        wire_revision: PlannerWireRevision = "v15",
        scoped_generation: bool = False,
        predicate_generation: bool = False,
        stage_count_review: bool = False,
        primary_fresh_attempts: int = 0,
        primary_safety_reask_attempts: int = 0,
    ) -> None:
        if language_fields_mode not in LANGUAGE_FIELDS_MODES:
            raise ValueError("language_fields_mode must be off or required")
        # ``required`` judges every quote against the profile bound; ``off`` has nothing to judge,
        # so a bound beside it is an ignored value and refused (decision 315).
        if (language_fields_mode == "required") != (
            language_fields_max_quote_characters is not None
        ):
            raise ValueError("language_fields_max_quote_characters belongs to mode required only")
        if language_fields_max_quote_characters is not None and (
            type(language_fields_max_quote_characters) is not int
            or language_fields_max_quote_characters < 1
        ):
            raise ValueError("language_fields_max_quote_characters must be a positive integer")
        if order_check_timeout_seconds is not None and (
            isinstance(order_check_timeout_seconds, bool)
            or not isinstance(order_check_timeout_seconds, (int, float))
            or not math.isfinite(order_check_timeout_seconds)
            or not 0 < order_check_timeout_seconds < timeout_seconds
        ):
            raise ValueError("planner order check timeout must be positive and inside the deadline")
        if order_check_timeout_seconds is not None and not supports_order_check(primary):
            raise ValueError("the fold order check needs a primary planner that implements it")
        if type(max_attempts) is not int or not 1 <= max_attempts <= PLANNER_ATTEMPT_PROTOCOL_LIMIT:
            raise ValueError(
                f"planner attempt cap must be in [1, {PLANNER_ATTEMPT_PROTOCOL_LIMIT}]"
            )
        if type(primary_repair_attempts) is not int or primary_repair_attempts not in {0, 1}:
            raise ValueError("planner primary repair attempts must be 0 or 1")
        if type(local_attempts) is not int or local_attempts not in {1, 2}:
            raise ValueError("planner local attempts must be 1 or 2")
        if primary_repair_attempts and not primary.descriptor.structured_repair:
            raise ValueError(
                "planner primary repair attempts need a primary planner with the "
                "structured_repair capability"
            )
        if type(primary_fresh_attempts) is not int or primary_fresh_attempts < 0:
            raise ValueError("planner primary fresh attempts must be a non-negative integer")
        if type(primary_safety_reask_attempts) is not int or primary_safety_reask_attempts < 0:
            raise ValueError("planner safety re-ask attempts must be a non-negative integer")
        fresh_calls = primary_fresh_attempts + primary_safety_reask_attempts
        if fresh_calls:
            # Never an ignored value: only a cloud primary on the non-cloud-first path runs them.
            if (
                primary.descriptor.cloud_first
                or primary.descriptor.local_runtime
                or not supports_fresh_attempts(primary)
            ):
                raise ValueError(
                    "planner primary fresh attempts need a cloud primary planner that names a "
                    "further normal call (the Claude primary)"
                )
            if 1 + primary_repair_attempts + fresh_calls > max_attempts:
                raise ValueError(
                    "planner attempt cap is below the normal call, its repair and its fresh calls"
                )
        if not (
            primary.descriptor.local_runtime
            or primary.descriptor.deployment_mode is PlannerDeploymentMode.CLOUD_HOSTED
        ):
            raise ValueError(
                "the requirement planner must be a local-runtime or cloud-hosted planner"
            )
        if not primary.descriptor.production_eligible:
            raise ValueError("the requirement planner must be production eligible")
        if type(max_concurrency) is not int or max_concurrency < 1:
            raise ValueError("planner concurrency must be positive")
        if type(max_queue_size) is not int or max_queue_size < 0:
            raise ValueError("planner queue size must be non-negative")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or not timeout_seconds > 0
        ):
            raise ValueError("planner timeout must be finite and positive")
        if (
            isinstance(cleanup_timeout_seconds, bool)
            or not isinstance(cleanup_timeout_seconds, (int, float))
            or not math.isfinite(cleanup_timeout_seconds)
            or not 0 < cleanup_timeout_seconds < timeout_seconds
        ):
            raise ValueError("planner cleanup timeout must fit inside its absolute deadline")
        if type(max_response_bytes) is not int or max_response_bytes < 1:
            raise ValueError("planner response limit must be a positive integer")
        if type(include_source_image) is not bool:
            raise TypeError("planner source-image inclusion must be boolean")
        # No source ceiling on either unit count (decision 315): the profile chooses them.
        self._include_source_image = include_source_image
        self._primary = primary
        self._local_attempts = local_attempts
        self._primary_repair_attempts = primary_repair_attempts
        self._primary_fresh_attempts = primary_fresh_attempts
        self._primary_safety_reask_attempts = primary_safety_reask_attempts
        self._max_attempts = max_attempts
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._max_admitted = max_concurrency + max_queue_size
        self._timeout_seconds = float(timeout_seconds)
        self._cleanup_timeout_seconds = float(cleanup_timeout_seconds)
        self._max_response_bytes = max_response_bytes
        # ``None`` is ``requirement_planner.schema_failure_capture.enabled: false`` (decision 551).
        self._failure_capture = failure_capture
        # ``None`` is ``requirement_planner.edit_fold_check.mode: off`` (flag-only fold).
        self._order_check_timeout = (
            None if order_check_timeout_seconds is None else float(order_check_timeout_seconds)
        )
        # ``requirement_planner.language_fields.mode``: ``required`` renders prompt V24 / wire-v10.
        self._language_fields_mode: LanguageFieldsMode = language_fields_mode
        self._language_fields_max_quote = language_fields_max_quote_characters
        self._wire_revision = wire_revision
        self._scoped_generation = scoped_generation
        self._predicate_generation = predicate_generation and language_fields_mode == "required"
        self._stage_count_review = stage_count_review
        self._state_lock = threading.Lock()
        self._admitted = 0
        self._completed = 0
        self._rejected = 0
        self._inflight = 0
        self._active = 0
        self._max_active = 0

    @property
    def max_response_bytes(self) -> int:
        """Return the effective UTF-8 response ceiling used by every provider."""

        return self._max_response_bytes

    @property
    def include_source_image(self) -> bool:
        """Return whether this service shows SOURCE for a call that carries an image."""

        return self._include_source_image

    @property
    def cleanup_timeout_seconds(self) -> float:
        """Return the reserved portion of each admitted absolute deadline."""

        return self._cleanup_timeout_seconds

    @property
    def max_attempts(self) -> int:
        """Return the configured cap on provider attempts for one planning request."""

        return self._max_attempts

    @property
    def primary_provider(self) -> PlannerProvider:
        """The primary route (C11 e3: a split call is asked of the ledger's own identity)."""

        return self._primary

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        """Build one ledger on the one planner backend; a failure never reaches another provider."""

        if not isinstance(invocation, RequirementPlanningInvocation):
            raise TypeError("invocation must be a RequirementPlanningInvocation")
        # Refuse before admission and before the structured shortcut: an edit that must show
        # SOURCE never degrades to a text-only plan, and no slot or counter is touched.
        shows_source_image(invocation, include_source_image=self._include_source_image)
        with self._state_lock:
            if self._inflight >= self._max_admitted:
                self._rejected += 1
                raise PlannerBusyError("planner queue capacity is exhausted")
            self._inflight += 1
            self._admitted += 1
        attempts = _PlanningAttempts()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout_seconds
        work_deadline = deadline - self._cleanup_timeout_seconds
        try:
            try:
                result = await asyncio.wait_for(
                    self._plan_with_slot(
                        invocation,
                        attempts,
                        deadline=deadline,
                        work_deadline=work_deadline,
                    ),
                    timeout=self._timeout_seconds,
                )
            except _RepairSkippedError as skipped:
                ledger = _review_ledger(
                    build_structured_requirement_ledger(
                        invocation.original_prompt, invocation.enhanced_prompt
                    ),
                    attempts=tuple(attempts),
                    code=skipped.reason,
                    message=(
                        "The first reply did not establish a repairable negative scope."
                        if skipped.reason == NEGATIVE_REPAIR_SKIPPED
                        else "The first reply has no repairable source selector bindings."
                    ),
                    coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
                )
                result = RequirementPlanningResult(
                    ledger=ledger,
                    decision=PlannerServiceDecision.NEEDS_REVIEW,
                    fallback_used=skipped.fallback_used,
                )
            except _OperationPlanningStoppedError as stopped:
                result = RequirementPlanningResult(
                    ledger=_review_ledger(
                        build_structured_requirement_ledger(
                            invocation.original_prompt, invocation.enhanced_prompt
                        ),
                        attempts=tuple(attempts),
                        code=str(stopped),
                        message="The permitted repair did not resolve the declared operation.",
                    ),
                    decision=PlannerServiceDecision.NEEDS_REVIEW,
                    fallback_used=False,
                )
            except TimeoutError:
                ledger = _review_ledger(
                    build_structured_requirement_ledger(
                        invocation.original_prompt,
                        invocation.enhanced_prompt,
                    ),
                    attempts=tuple(attempts),
                    code="planner_deadline_exceeded",
                    message="The bounded planner sequence exceeded its deadline.",
                )
                result = RequirementPlanningResult(
                    ledger=ledger,
                    decision=PlannerServiceDecision.NEEDS_REVIEW,
                    fallback_used=False,
                )
            with self._state_lock:
                self._completed += 1
            return result
        finally:
            with self._state_lock:
                self._inflight -= 1

    async def _plan_with_slot(
        self,
        invocation: RequirementPlanningInvocation,
        attempts: _PlanningAttempts,
        *,
        deadline: float,
        work_deadline: float,
    ) -> RequirementPlanningResult:
        if work_deadline <= asyncio.get_running_loop().time():
            raise TimeoutError
        try:
            async with asyncio.timeout_at(work_deadline):
                await self._semaphore.acquire()
        except TimeoutError:
            raise
        try:
            with self._state_lock:
                self._active += 1
                self._max_active = max(self._max_active, self._active)
            try:
                return await self._plan_admitted(
                    invocation,
                    attempts,
                    deadline=deadline,
                    work_deadline=work_deadline,
                )
            finally:
                with self._state_lock:
                    self._active -= 1
        finally:
            self._semaphore.release()

    def snapshot(self) -> PlannerConcurrencySnapshot:
        with self._state_lock:
            return PlannerConcurrencySnapshot(
                admitted=self._admitted,
                completed=self._completed,
                rejected=self._rejected,
                active=self._active,
                max_active=self._max_active,
            )

    def _is_qwen_like(self, provider: PlannerProvider) -> bool:
        """Whether the provider's replies carry Qwen-style failure evidence.

        The configured primary always does; a local-runtime planner behind a cloud-first
        primary does too.
        """

        return provider is self._primary or provider.descriptor.local_runtime

    def _attempt_allowed(self, attempts: list[PlannerAttemptEvidence]) -> bool:
        """Return whether the configured attempt cap leaves room for one more provider call.

        A blocked attempt records nothing: the sequence ends in the review ledger built from
        the attempts already made, so the cap never invents evidence.
        """

        return len(attempts) < self._max_attempts

    def _primary_repair_due(
        self,
        outcome: PlannerAttemptOutcome,
        ledger: RequirementLedger | None,
        previous_content: str | None,
        attempts: list[PlannerAttemptEvidence],
    ) -> bool:
        """Return whether the configured repair of a cloud primary should run.

        Only a reply the application could read is repaired: a repairable failure,
        or a complete ledger whose coverage is not trusted. The repair is bounded by
        ``primary_repair_attempts``; provider refusals and response failures are not repaired,
        except a payload the model refused for one field's presence or bound (decision 580),
        whose text the provider kept for this one repair.
        """

        return (
            self._primary_repair_attempts >= 1
            and self._attempt_allowed(attempts)
            and self._primary.descriptor.structured_repair
            and previous_content is not None
            and (
                outcome in _QWEN_REPAIR_OUTCOMES
                or (
                    ledger is not None
                    and ledger.status is LedgerStatus.COMPLETE
                    and not _trusted(ledger)
                )
                or _field_refusal_repairable(outcome, ledger, attempts)
            )
        )

    def _fresh_due(self, attempts: list[PlannerAttemptEvidence]) -> bool:
        """Whether one more fresh call may follow the attempts made so far.

        Only after a reply that arrived and was not usable (the last recorded attempt is a
        response, schema, domain or coverage failure) or after a safety block (decision 1083),
        each under its own count. A rate limit, a deadline or a budget stop ends the sequence, so
        an exhausted budget is never asked again.
        """

        if not attempts or not self._attempt_allowed(attempts):
            return False
        if attempts[-1].outcome in _SAFETY_REASK_OUTCOMES:
            causes, limit = _SAFETY_REASK_OUTCOMES, self._primary_safety_reask_attempts
        elif attempts[-1].outcome in _QWEN_RETRY_OUTCOMES:
            causes, limit = _QWEN_RETRY_OUTCOMES, self._primary_fresh_attempts
        else:
            return False
        # A fresh call counts against the outcome right before it, which caused it.
        spent = sum(
            item.attempt is PlannerAttemptKind.FRESH and before.outcome in causes
            for before, item in pairwise(attempts)
        )
        return spent < limit

    async def _fresh_attempts(
        self,
        invocation: RequirementPlanningInvocation,
        attempts: _PlanningAttempts,
        *,
        deadline: float,
        work_deadline: float,
    ) -> tuple[PlannerAttemptOutcome, RequirementLedger | None]:
        """Make the configured fresh calls of the primary until one yields a plan.

        Returns the last ledger a fresh reply built, with or without a plan, or ``None``.
        """

        outcome = attempts[-1].outcome
        ledger: RequirementLedger | None = None
        while _no_plan_stands(ledger) and self._fresh_due(attempts):
            outcome, built, _, _ = await self._attempt(
                provider=self._primary,
                invocation=invocation,
                attempt=PlannerAttemptKind.FRESH,
                extraction_method=ExtractionMethod(self._primary.descriptor.provider_kind.value),
                previous_content=None,
                feedback=(),
                attempts=attempts,
                deadline=deadline,
                work_deadline=work_deadline,
            )
            ledger = ledger if built is None else built
        return outcome, ledger

    async def _plan_admitted(
        self,
        invocation: RequirementPlanningInvocation,
        attempts: _PlanningAttempts,
        *,
        deadline: float,
        work_deadline: float,
    ) -> RequirementPlanningResult:
        structured = build_structured_requirement_ledger(
            invocation.original_prompt,
            invocation.enhanced_prompt,
        )
        if structured.status is LedgerStatus.COMPLETE:
            return RequirementPlanningResult(
                ledger=structured,
                decision=PlannerServiceDecision.COMPLETE,
                fallback_used=False,
            )

        if self._primary.descriptor.cloud_first:
            return await self._plan_cloud_first(
                invocation,
                attempts,
                structured,
                deadline=deadline,
                work_deadline=work_deadline,
            )

        def accept_local(candidate: RequirementLedger | None) -> bool:
            return candidate is not None and candidate.status is LedgerStatus.COMPLETE

        outcome, ledger, previous_content, feedback = await self._attempt(
            provider=self._primary,
            invocation=invocation,
            attempt=PlannerAttemptKind.NORMAL,
            extraction_method=ExtractionMethod(self._primary.descriptor.provider_kind.value),
            previous_content=None,
            feedback=(),
            attempts=attempts,
            deadline=deadline,
            work_deadline=work_deadline,
        )
        if _repair_lineage_held(ledger):
            return RequirementPlanningResult(
                ledger=ledger, decision=PlannerServiceDecision.NEEDS_REVIEW, fallback_used=False
            )
        skipped: _RepairSkippedError | None = None
        if self._primary_repair_due(outcome, ledger, previous_content, attempts):
            # One configured repair of a Claude primary. The new reply replays the full
            # contract; `_attempt` trusts it only if every non-entity obligation of the
            # first reply survives it. A refused call (budget, deadline) leaves the first
            # ledger standing.
            try:
                repair_outcome, repaired, repair_content, repair_feedback = await self._attempt(
                    provider=self._primary,
                    invocation=invocation,
                    attempt=PlannerAttemptKind.REPAIR,
                    extraction_method=ExtractionMethod(
                        self._primary.descriptor.provider_kind.value
                    ),
                    previous_content=previous_content,
                    feedback=feedback,
                    attempts=attempts,
                    deadline=deadline,
                    work_deadline=work_deadline,
                )
            except _RepairSkippedError as error:
                # A repair that would weaken a negative scope is never run. Only a fresh call
                # can still settle a request that has no plan; otherwise it ends below.
                skipped = error
            else:
                if repaired is not None:
                    outcome, ledger, previous_content, feedback = (
                        repair_outcome,
                        _select_repair_ledger(ledger, repaired, tuple(attempts)),
                        repair_content,
                        repair_feedback,
                    )
                elif ledger is not None:
                    # The refused or unreadable repair is recorded on the standing ledger.
                    ledger = _with_attempts(ledger, tuple(attempts))
        if (
            _no_plan_stands(ledger) or _blocked_repair_of_partial_plan(invocation, ledger, attempts)
        ) and self._fresh_due(attempts):
            # No plan a job could use stands after the first reply and its repair step (skipped,
            # failed or not due): spend the configured fresh calls (same provider, model and
            # prompt; no repair follows). Without a plan from them the first ledger or its skipped
            # repair ends the job as before them, with every attempt recorded.
            outcome, fresh = await self._fresh_attempts(
                invocation, attempts, deadline=deadline, work_deadline=work_deadline
            )
            if ledger is None or not _no_plan_stands(fresh):
                ledger = fresh
            elif skipped is not None:
                raise skipped
            else:
                ledger = _with_attempts(ledger, tuple(attempts))
            if ledger is None and skipped is not None:
                raise skipped
        elif skipped is not None:
            raise skipped
        if _repair_lineage_held(ledger):
            return RequirementPlanningResult(
                ledger=ledger, decision=PlannerServiceDecision.NEEDS_REVIEW, fallback_used=False
            )
        if accept_local(ledger):
            assert ledger is not None
            return RequirementPlanningResult(
                ledger=ledger,
                decision=PlannerServiceDecision.COMPLETE,
                fallback_used=False,
            )

        retry_kind = (
            PlannerAttemptKind.REPAIR
            if previous_content is not None and outcome in _QWEN_REPAIR_OUTCOMES
            else PlannerAttemptKind.REEVALUATION
        )
        if (
            self._primary.descriptor.local_runtime
            and self._local_attempts >= 2
            and outcome in _QWEN_RETRY_OUTCOMES
            and self._attempt_allowed(attempts)
        ):
            outcome, retry_ledger, previous_content, feedback = await self._attempt(
                provider=self._primary,
                invocation=invocation,
                attempt=retry_kind,
                extraction_method=ExtractionMethod(self._primary.descriptor.provider_kind.value),
                previous_content=(
                    previous_content if retry_kind is PlannerAttemptKind.REPAIR else None
                ),
                feedback=feedback if retry_kind is PlannerAttemptKind.REPAIR else (),
                attempts=attempts,
                deadline=deadline,
                work_deadline=work_deadline,
            )
            if retry_ledger is not None:
                ledger = retry_ledger
                if _repair_lineage_held(ledger):
                    return RequirementPlanningResult(
                        ledger=ledger,
                        decision=PlannerServiceDecision.NEEDS_REVIEW,
                        fallback_used=False,
                    )
            if accept_local(ledger):
                assert ledger is not None
                return RequirementPlanningResult(
                    ledger=ledger,
                    decision=PlannerServiceDecision.COMPLETE,
                    fallback_used=False,
                )

        if (issue := operation_issue_from_attempts(attempts)) is not None:
            raise _OperationPlanningStoppedError(issue)
        # The one backend's bounded attempts (one call plus at most one retry or repair) failed:
        # the sequence ends in review from the attempts already made. No other provider is asked
        # (decision 1011).
        base = structured if ledger is None else ledger
        final = _review_ledger(
            base,
            attempts=tuple(attempts),
            code="trusted_ledger_incomplete",
            message="The bounded planner sequence did not establish complete coverage.",
        )
        return RequirementPlanningResult(
            ledger=final,
            decision=PlannerServiceDecision.NEEDS_REVIEW,
            fallback_used=False,
        )

    async def _plan_cloud_first(
        self,
        invocation: RequirementPlanningInvocation,
        attempts: _PlanningAttempts,
        structured: RequirementLedger,
        *,
        deadline: float,
        work_deadline: float,
    ) -> RequirementPlanningResult:
        """Run a cloud-first planner backend (decision 319(4)); it is the only provider asked.

        A cloud planner runs only for a request that allows the cloud. Without that
        permission no cloud attempt is made or recorded and the sequence ends in review
        (decision 1011: there is no local member to take over). After a failure the sequence
        also ends in review; a refusal or a rate limit never moves the job to another model.
        """

        ledger: RequirementLedger | None = None
        if not invocation.allow_cloud:
            return RequirementPlanningResult(
                ledger=_review_ledger(
                    structured,
                    attempts=tuple(attempts),
                    code=PLANNER_CLOUD_NOT_PERMITTED_CODE,
                    message="The request does not allow the cloud planner.",
                ),
                decision=PlannerServiceDecision.NEEDS_REVIEW,
                fallback_used=False,
            )
        outcome, ledger, content, feedback = await self._attempt(
            provider=self._primary,
            invocation=invocation,
            attempt=PlannerAttemptKind.NORMAL,
            extraction_method=ExtractionMethod(self._primary.descriptor.provider_kind.value),
            previous_content=None,
            feedback=(),
            attempts=attempts,
            deadline=deadline,
            work_deadline=work_deadline,
        )
        if _repair_lineage_held(ledger):
            return RequirementPlanningResult(
                ledger=ledger, decision=PlannerServiceDecision.NEEDS_REVIEW, fallback_used=False
            )
        if self._primary_repair_due(outcome, ledger, content, attempts):
            _, repaired, _, _ = await self._attempt(
                provider=self._primary,
                invocation=invocation,
                attempt=PlannerAttemptKind.REPAIR,
                extraction_method=ExtractionMethod(self._primary.descriptor.provider_kind.value),
                previous_content=content,
                feedback=feedback,
                attempts=attempts,
                deadline=deadline,
                work_deadline=work_deadline,
            )
            if repaired is not None:
                ledger = _select_repair_ledger(ledger, repaired, tuple(attempts))
            elif ledger is not None:
                ledger = _with_attempts(ledger, tuple(attempts))
            if _repair_lineage_held(ledger):
                return RequirementPlanningResult(
                    ledger=ledger,
                    decision=PlannerServiceDecision.NEEDS_REVIEW,
                    fallback_used=False,
                )
        if ledger is not None and ledger.status is LedgerStatus.COMPLETE:
            return RequirementPlanningResult(
                ledger=ledger,
                decision=PlannerServiceDecision.COMPLETE,
                fallback_used=False,
            )
        return RequirementPlanningResult(
            ledger=_review_ledger(
                structured if ledger is None else ledger,
                attempts=tuple(attempts),
                code="trusted_ledger_incomplete",
                message="The bounded planner sequence did not establish complete coverage.",
            ),
            decision=PlannerServiceDecision.NEEDS_REVIEW,
            fallback_used=False,
        )

    async def _order_check(
        self,
        *,
        provider: PlannerProvider,
        invocation: RequirementPlanningInvocation,
        payload: RequirementPlannerPayload,
        attempt: PlannerAttemptKind,
        deadline: float,
        work_deadline: float,
        fresh_ordinal: int = 0,
    ) -> OrderCheckRun | None:
        """The fold's second key (T-FOLD-RISKS); ``None`` when it is off or not an edit job.

        With the switch on, every failure yields an empty verdict object (every flagged event
        stays); a provider without ``check_order`` is recorded as ``provider_unsupported``.
        """

        if self._order_check_timeout is None or not invocation.edit_instruction:
            return None
        candidates = planner_order_candidates(
            invocation.original_prompt,
            payload,
        )
        if not candidates:
            return None
        if not supports_order_check(provider):
            return unsupported_order_check(candidates)
        return await run_order_check(
            cast("OrderCheckProvider", provider),
            request_id=invocation.request_id,
            allow_cloud=invocation.allow_cloud,
            attempt=(
                "repair"
                if attempt is PlannerAttemptKind.REPAIR
                else f"fresh{fresh_ordinal}"
                if fresh_ordinal
                else "normal"
            ),
            candidates=candidates,
            timeout_seconds=self._order_check_timeout,
            deadline=deadline,
            work_deadline=work_deadline,
            max_response_bytes=self._max_response_bytes,
        )

    async def _attempt(
        self,
        *,
        provider: PlannerProvider,
        invocation: RequirementPlanningInvocation,
        attempt: PlannerAttemptKind,
        extraction_method: ExtractionMethod,
        previous_content: str | None,
        feedback: tuple[PlannerIssue, ...],
        attempts: _PlanningAttempts,
        deadline: float,
        work_deadline: float,
        escalation_trigger: Literal["per_request", "failure_rate_window"] | None = None,
    ) -> tuple[
        PlannerAttemptOutcome,
        RequirementLedger | None,
        str | None,
        tuple[PlannerIssue, ...],
    ]:
        is_first_attempt = not attempts
        first_operation_issue = operation_issue_from_attempts(attempts)
        retag = attempts.retag if first_operation_issue is not None else None
        if first_operation_issue is not None and (
            attempt is not PlannerAttemptKind.REPAIR
            or retag is None
            or not retag.replays(previous_content, attempts)
            or attempts[-1].provider_id != provider.descriptor.provider_id
            or attempts[-1].model_id != provider.descriptor.model_id
        ):
            raise _OperationPlanningStoppedError(first_operation_issue)
        if attempts.normalized_reply is not None:
            wire_reply, normalized = attempts.normalized_reply
            if previous_content == wire_reply:
                previous_content = normalized
        negative_scopes = None
        if attempt is PlannerAttemptKind.REPAIR:
            negative_scopes = _reply_negative_scopes(
                invocation.original_prompt,
                previous_content,
                self._max_response_bytes,
                edit_instruction=invocation.edit_instruction,
                wire_revision=self._wire_revision,
            )
            if (
                negative_scopes.repair_skip_reason == SELECTOR_REPAIR_SKIPPED
                and _refused_as_whole_repairable(attempts)
            ):
                # Decisions 988, 990: a first reply the payload model refused as a whole, with
                # only repairable labels and unreadable selectors, has no selector baseline.
                # Nothing is read back or copied from it; the repaired reply's selectors are
                # validated as a fresh reply's.
                negative_scopes = WHOLE_REFUSAL_SCOPE
            skip_reason = negative_scopes.repair_skip_reason
            if skip_reason is not None:
                record_repair_skip(attempts, skip_reason)
                raise _RepairSkippedError(skip_reason, fallback_used=False)
        repair_baseline = None if negative_scopes is None else negative_scopes.repair_evidence
        # Every evidence record of an escalated attempt carries its trigger label.
        if asyncio.get_running_loop().time() >= work_deadline:
            outcome = PlannerAttemptOutcome.DEADLINE_EXCEEDED
            attempts.append(
                PlannerAttemptEvidence(
                    provider_id=provider.descriptor.provider_id,
                    model_id=provider.descriptor.model_id,
                    runtime_revision=provider.descriptor.runtime_revision,
                    attempt=attempt,
                    outcome=outcome,
                    response_sha256=None,
                    escalation_trigger=escalation_trigger,
                )
            )
            return outcome, None, previous_content, ()
        # Decision 580: the repair of a reply the payload model refused names each refused field and
        # the bound it broke (fixed wording, no value, no limit); every other repair prompt is
        # unchanged.
        inventories = (
            self._predicate_generation
            and invocation.source_image is None
            and not invocation.edit_instruction
        )
        refused_fields = (
            planner_field_problems_of_text(
                previous_content, self._max_response_bytes, inventories=inventories
            )
            if attempt is PlannerAttemptKind.REPAIR
            and previous_content is not None
            and _refused_field_attempt(attempts)
            else ()
        )
        # A fresh call asks the NORMAL question again; only its call name differs.
        fresh_ordinal = (
            1 + sum(item.attempt is PlannerAttemptKind.FRESH for item in attempts)
            if attempt is PlannerAttemptKind.FRESH
            else 0
        )
        prompt = render_requirement_planner_prompt(
            invocation,
            attempt=PlannerAttemptKind.NORMAL if fresh_ordinal else attempt,
            previous_content=previous_content,
            feedback=feedback,
            schema_error_codes=(
                attempts[-1].schema_error_codes
                if attempt is PlannerAttemptKind.REPAIR and attempts
                else ()
            ),
            schema_field_problems=refused_fields,
            include_source_image=self._include_source_image,
            language_fields=self._language_fields_mode == "required",
            count_noun=self._language_fields_mode == "required",
            relation=self._language_fields_mode == "required",
            scoped_generation=self._scoped_generation and not invocation.edit_instruction,
            predicate_generation=inventories,
            operation_retag_allowed=retag is not None,
            wire_revision=self._wire_revision,
        )
        if fresh_ordinal:
            prompt = replace(prompt, fresh_ordinal=fresh_ordinal)
        try:
            completion = await provider.complete(
                invocation=invocation,
                prompt=prompt,
                attempt=attempt,
                deadline=deadline,
                work_deadline=work_deadline,
            )
        except PlannerProviderError as error:
            refusal = error.pre_dispatch
            evidence = PlannerAttemptEvidence(
                provider_id=provider.descriptor.provider_id,
                model_id=provider.descriptor.model_id,
                runtime_revision=provider.descriptor.runtime_revision,
                attempt=attempt,
                outcome=error.outcome,
                response_sha256=error.response_sha256,
                response_identity_verified=error.verifies_response_identity(provider.descriptor),
                qwen_failure_code=(
                    error.qwen_failure_code if self._is_qwen_like(provider) else None
                ),
                escalation_trigger=escalation_trigger,
                escalation_failure_code=error.escalation_failure_code,
                no_detail_reason=unparsed_domain_reason(error.outcome),
                provider_failure_detail=error.provider_detail,
                provider_refusal_stage=None if refusal is None else refusal.stage,
                provider_refusal_code=None if refusal is None else refusal.refusal_code,
                negative_repair_baseline=repair_baseline,
                **schema_evidence_fields(error.schema_classification, error.schema_capture),
            )
            _record_attempt(attempts, evidence)
            return (
                error.outcome,
                None,
                previous_content if error.refused_content is None else error.refused_content,
                (),
            )
        if (
            completion.provider_id != provider.descriptor.provider_id
            or completion.model_id != provider.descriptor.model_id
        ):
            # Identity mismatches cannot become configured-Qwen output proof merely
            # because attempt records name the selected provider descriptor.
            outcome = (
                PlannerAttemptOutcome.RESPONSE_FAILURE
                if self._is_qwen_like(provider)
                else PlannerAttemptOutcome.DOMAIN_FAILURE
            )
            _record_attempt(
                attempts,
                PlannerAttemptEvidence(
                    provider_id=provider.descriptor.provider_id,
                    model_id=provider.descriptor.model_id,
                    runtime_revision=provider.descriptor.runtime_revision,
                    attempt=attempt,
                    outcome=outcome,
                    response_sha256=completion.sha256,
                    qwen_failure_code=(
                        PlannerQwenFailureCode.MODEL_MISMATCH
                        if self._is_qwen_like(provider)
                        else None
                    ),
                    escalation_trigger=escalation_trigger,
                    negative_repair_baseline=repair_baseline,
                    no_detail_reason=(
                        "identity_mismatch"
                        if outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
                        else None
                    ),
                ),
            )
            return outcome, None, completion.content, ()
        payload: RequirementPlannerPayload | None = None
        response_failure_code: PlannerQwenFailureCode | None = None
        unrequested_fields = False
        unrequested_inventory = False
        wrong_payload_version = False
        validation_failure: PlannerSchemaClassification | None = None
        try:
            raw = parse_single_json_object(completion.content, self._max_response_bytes)
            normalize = getattr(provider, "normalize_reply", None)
            if normalize is not None:
                # Remove provider placeholders while the original flat wire schema still applies.
                raw = normalize(raw, prompt)
                normalized = json.dumps(raw, ensure_ascii=False, separators=(",", ":"))
                attempts.normalized_reply = (completion.content, normalized)
            payload = decode_planner_reply(
                raw,
                self._wire_revision,
                inventories=prompt.inventories,
                anchor_roles=prompt.anchor_roles,
            )
            scoped = self._scoped_generation and not invocation.edit_instruction
            for row in payload.requirements:
                if scoped and row.kind is RequirementKind.COUNT:
                    # A missing or null scope would be counted as an unscoped row.
                    if row.count_scope in (None, "inapplicable"):
                        unrequested_fields = True
                elif row.count_scope != ("inapplicable" if scoped else None):
                    unrequested_fields = True
            if unrequested_fields or refuse_ignored_fields(payload, self._language_fields_mode):
                unrequested_fields = True
                payload = None
                outcome = PlannerAttemptOutcome.SCHEMA_FAILURE
        except ValidationError as error:
            # Classify against the requested wire. A downgraded reply can satisfy
            # the shared payload model while failing this generation contract.
            errors = error.errors(include_input=False)
            if prompt.inventories or prompt.anchor_roles:
                validation_failure = classify_planner_validation_error(error)
            else:
                # The legacy payload model treated the inventory key as an unknown extra.
                unrequested_inventory = any(
                    item["type"] == "extra_forbidden"
                    and item["loc"][:1] == ("requirements",)
                    and item["loc"][-1:] == ("negation_evidence",)
                    for item in errors
                )
            wrong_payload_version = any(
                item["type"] == "planner_binding_version" and item["loc"] == ("contract_version",)
                for item in errors
            )
            outcome = PlannerAttemptOutcome.SCHEMA_FAILURE
        except JsonStructureError:
            outcome = PlannerAttemptOutcome.SCHEMA_FAILURE
        except QwenClientError as error:
            outcome = PlannerAttemptOutcome.RESPONSE_FAILURE
            response_failure_code = (
                PlannerQwenFailureCode.RESPONSE_TOO_LARGE
                if error.code == PlannerQwenFailureCode.RESPONSE_TOO_LARGE.value
                else PlannerQwenFailureCode.OTHER_QWEN_FAILURE
            )
        if payload is None:
            category = None
            locations: tuple[str, ...] = ()
            codes: tuple[PlannerSchemaCode, ...] = ()
            saved: PlannerCaptureLabel | None = None
            if outcome is PlannerAttemptOutcome.SCHEMA_FAILURE and self._is_qwen_like(provider):
                # This refusal is a profile contract mismatch, although the shared
                # payload model accepts the fields in other configured modes.
                classified = (
                    PlannerSchemaClassification(
                        "payload_validation",
                        ("contract_version",) if wrong_payload_version else (),
                        ("binding_version",) if wrong_payload_version else (),
                    )
                    if unrequested_fields or wrong_payload_version
                    else PlannerSchemaClassification(
                        "payload_validation", ("requirements.item.unknown",), ("field_extra",)
                    )
                    if unrequested_inventory
                    else validation_failure
                    or classify_failed_planner_text(completion.content, self._max_response_bytes)
                )
                category = classified.category
                locations = classified.locations
                codes = classified.codes
                if self._failure_capture is not None:
                    saved = self._failure_capture.save(
                        FailedReply(
                            content=completion.content,
                            sha256=completion.sha256,
                            provider_id=provider.descriptor.provider_id,
                            model_id=provider.descriptor.model_id,
                            call_id=None,
                            attempt=("repair" if attempt is PlannerAttemptKind.REPAIR else "first"),
                            path="local",
                            classification=classified,
                            planner_payload_version=planner_payload_version(self._wire_revision),
                        ),
                        max_bytes=self._max_response_bytes,
                    )
            _record_attempt(
                attempts,
                PlannerAttemptEvidence(
                    provider_id=provider.descriptor.provider_id,
                    model_id=provider.descriptor.model_id,
                    runtime_revision=provider.descriptor.runtime_revision,
                    attempt=attempt,
                    outcome=outcome,
                    response_sha256=completion.sha256,
                    qwen_failure_code=(
                        response_failure_code
                        if outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                        and self._is_qwen_like(provider)
                        else None
                    ),
                    schema_error_category=category,
                    schema_error_locations=locations,
                    schema_error_codes=codes,
                    schema_failure_capture=saved,
                    negative_repair_baseline=repair_baseline,
                    escalation_trigger=escalation_trigger,
                    **_local_reply_fields(
                        provider,
                        completion,
                        bindable=outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
                        and category == "payload_validation"
                        and escalation_trigger is None,
                    ),
                ),
            )
            return outcome, None, completion.content, ()
        # Check the reply's evidence bounds before asking for a checker verdict. If a
        # verdict is returned, record scope with the same command discharge as the ledger.
        order_verdicts = None if retag is None else retag.order_verdicts
        analysis = analyse_planner_reply(
            invocation.original_prompt,
            payload,
            edit_instruction=invocation.edit_instruction,
            order_verdicts=order_verdicts,
        )
        order_run = None
        if retag is None and analysis.outcome is not PlannerAttemptOutcome.DOMAIN_FAILURE:
            order_run = await self._order_check(
                provider=provider,
                invocation=invocation,
                payload=payload,
                attempt=attempt,
                deadline=deadline,
                work_deadline=work_deadline,
                fresh_ordinal=fresh_ordinal,
            )
            if order_run is not None:
                order_verdicts = order_run.verdicts
                analysis = analyse_planner_reply(
                    invocation.original_prompt,
                    payload,
                    edit_instruction=invocation.edit_instruction,
                    order_verdicts=order_run.verdicts,
                )
        issues = analysis.issues
        outcome = analysis.outcome
        evidence = PlannerAttemptEvidence(
            provider_id=provider.descriptor.provider_id,
            model_id=provider.descriptor.model_id,
            runtime_revision=provider.descriptor.runtime_revision,
            attempt=attempt,
            outcome=outcome,
            response_sha256=completion.sha256,
            escalation_trigger=escalation_trigger,
            negative_repair_baseline=repair_baseline,
            **analysis.evidence_fields(),
        )
        if order_run is not None and order_run.evidence is not None:
            evidence = evidence.model_copy(update={"order_check": order_run.evidence})
        if (
            outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
            and self._failure_capture is not None
        ):
            # A schema-valid reply that fails coverage or binding is still model text worth
            # replaying offline: the schema capture never sees it (edplan).
            evidence = evidence.model_copy(
                update={
                    "schema_failure_capture": self._failure_capture.save(
                        FailedReply(
                            content=completion.content,
                            sha256=completion.sha256,
                            provider_id=provider.descriptor.provider_id,
                            model_id=provider.descriptor.model_id,
                            call_id=None,
                            attempt=("repair" if attempt is PlannerAttemptKind.REPAIR else "first"),
                            path=(
                                "claude"
                                if provider.descriptor.provider_id == PROVIDER_CLAUDE
                                else "local"
                                if provider.descriptor.local_runtime
                                else "other"
                            ),
                            classification=None,
                            planner_payload_version=planner_payload_version(self._wire_revision),
                            coverage_codes=tuple(
                                sorted({item.code for item in issues if item.blocking})
                            ),
                        ),
                        max_bytes=self._max_response_bytes,
                    )
                }
            )
        if outcome is PlannerAttemptOutcome.DOMAIN_FAILURE:
            # The detail overran a protocol bound: record it as cut and keep the plan untrusted.
            _record_attempt(attempts, evidence)
            return outcome, None, completion.content, issues
        prospective_attempts = (*attempts, evidence)
        try:
            ledger = ledger_from_planner_payload(
                original=invocation.original_prompt,
                enhanced=invocation.enhanced_prompt,
                payload=payload,
                extraction_method=extraction_method,
                provider_id=provider.descriptor.provider_id,
                attempts=prospective_attempts,
                edit_instruction=invocation.edit_instruction,
                order_verdicts=order_verdicts,
                analysis=analysis,
                stage_count_review=self._stage_count_review,
            )
        except (ValueError, ValidationError):
            outcome = PlannerAttemptOutcome.DOMAIN_FAILURE
            evidence = evidence.model_copy(update={"outcome": outcome})
            _record_attempt(attempts, evidence)
            return outcome, None, completion.content, issues
        uncarried = (
            uncarried_removal_targets(attempts, ledger.requirements)
            if attempt is PlannerAttemptKind.REPAIR
            else frozenset()
        )
        first_payload: RequirementPlannerPayload | None = None
        if attempt is PlannerAttemptKind.REPAIR and previous_content is not None:
            first_payload = _decode_reply_for_repair_baseline(
                previous_content,
                max_response_bytes=self._max_response_bytes,
                wire_revision=self._wire_revision,
            )
            if (
                not uncarried
                and attempts
                and attempts[0].detail is None
                and first_payload is not None
                and self._wire_revision == "v16"
                and invocation.edit_instruction
            ):
                first_analysis = analyse_planner_reply(
                    invocation.original_prompt,
                    without_participantless_predicate_negatives(first_payload),
                    edit_instruction=True,
                )
                baseline_attempt = attempts[0].model_copy(
                    update={
                        "attempt": PlannerAttemptKind.NORMAL,
                        **first_analysis.evidence_fields(),
                    }
                )
                uncarried = uncarried_removal_targets((baseline_attempt,), ledger.requirements)
        proof = None if retag is None else admit_operation_retag(retag, analysis, ledger)
        supplied = (
            repair_supplied_negative_targets(
                negative_scopes,
                ledger.requirements,
                uncarried_removals=uncarried,
                retag=proof,
            )
            if attempt is PlannerAttemptKind.REPAIR
            else None
        )
        stamped = with_repaired_negative_targets(evidence, supplied)
        if retag is not None and proof is None and not retag.keeps_declarations(analysis):
            outcome = PlannerAttemptOutcome.DOMAIN_FAILURE
            _record_attempt(attempts, stamped.model_copy(update={"outcome": outcome}))
            return (
                outcome,
                _review_ledger(
                    ledger,
                    attempts=tuple(attempts),
                    code=OPERATION_REPAIR_CHANGED,
                    message="The repair changed the first reply's operation declarations.",
                    coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
                ),
                completion.content,
                issues,
            )
        _record_attempt(attempts, stamped)
        if first_operation_issue is None and any(
            issue.code in OPERATION_ISSUE_CODES for issue in issues
        ):
            attempts.retag = operation_retag_baseline(analysis, ledger, attempts)
        if stamped is not evidence:
            ledger = _with_attempts(ledger, tuple(attempts))
        if attempt is PlannerAttemptKind.REPAIR:
            # Decision 276: every provider's repair is held to the first reply here, not at
            # a call site, so no repair path (Claude, Qwen or a later provider) can skip it. Under
            # decision 988 a first reply refused as a whole (``whole_reply_refused``) decodes to no
            # bindings, so only the selector, negative-target and flag comparisons lose their
            # baseline on this path (PM decision under 988, pending user review; see
            # ``_hold_repair_to_first_reply``).
            text = _reply_text_carriers(
                invocation.original_prompt,
                previous_content,
                max_response_bytes=self._max_response_bytes,
                wire_revision=self._wire_revision,
            )
            if text is not None and ledger.unbound_text_items:
                text = text.include(text_baseline(invocation.original_prompt, payload))
            bindings = FirstReplyBindings(
                _reply_obligations(
                    invocation.original_prompt,
                    previous_content,
                    max_response_bytes=self._max_response_bytes,
                    wire_revision=self._wire_revision,
                ),
                _reply_entity_kinds(
                    invocation.original_prompt,
                    previous_content,
                    max_response_bytes=self._max_response_bytes,
                    wire_revision=self._wire_revision,
                ),
                _reply_flagged_negatives(
                    invocation.original_prompt,
                    previous_content,
                    max_response_bytes=self._max_response_bytes,
                    wire_revision=self._wire_revision,
                ),
                text,
                flagged_events=_reply_flagged_events(
                    invocation.original_prompt,
                    previous_content,
                    max_response_bytes=self._max_response_bytes,
                    wire_revision=self._wire_revision,
                ),
            )
            ledger = _hold_repair_to_first_reply(
                ledger,
                bindings,
                tuple(attempts),
                invocation.original_prompt,
                supplied,
                retag=proof,
                edit_instruction=invocation.edit_instruction,
                declarations=None if proof is None else analysis.declared_requirements(),
                uncarried_removals=uncarried,
                scope_unread=negative_scopes is not None and negative_scopes.whole_reply_refused,
            )
            # The exact graph comparison includes all selector bindings for the approved retag.
            uncarried_spans = frozenset(
                (row.source.start, row.source.end)
                for row in ledger.requirements
                if row.id in uncarried
                and row.source.start is not None
                and row.source.end is not None
            )
            if (
                _trusted(ledger)
                and proof is None
                and repair_changes_selectors(
                    negative_scopes,
                    invocation.original_prompt,
                    payload,
                    first_payload=first_payload,
                    uncarried_removal_spans=uncarried_spans,
                    edit_instruction=invocation.edit_instruction,
                )
            ):
                ledger = _review_ledger(
                    ledger,
                    attempts=tuple(attempts),
                    code="planner_repair_changed_source_selectors",
                    message="The repair changed source-selector bindings or their declarations.",
                    coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
                )
        if proof is not None and _trusted(ledger):
            attempts[-1] = stamped.model_copy(update={"operation_retag": proof})
            ledger = _with_attempts(ledger, tuple(attempts))
        if self._language_fields_max_quote is not None:
            ledger = self._with_language_record(
                ledger, payload, invocation.original_prompt, analysis.source_spans
            )
            if prompt.anchor_roles:
                if is_first_attempt:
                    attempts.first_ledger = ledger
                else:
                    ledger, changed = _hold_anchor_roles(ledger, attempts.first_ledger)
                    if changed and _trusted(ledger):
                        outcome = PlannerAttemptOutcome.DOMAIN_FAILURE
                        attempts[-1] = attempts[-1].model_copy(update={"outcome": outcome})
                        ledger = _review_ledger(
                            ledger,
                            attempts=tuple(attempts),
                            code="planner_repair_changed_anchor_role",
                            message="The repair changed a checked relation anchor role or binding.",
                            coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
                        )
            if prompt.inventories:
                if is_first_attempt:
                    attempts.first_ledger = ledger
                else:
                    ledger = hold_negation_inventories(ledger, attempts.first_ledger)
        return outcome, ledger, completion.content, issues

    def _with_language_record(
        self,
        ledger: RequirementLedger,
        payload: RequirementPlannerPayload,
        original: PromptEnvelope,
        source_spans: tuple[tuple[int, int] | None, ...],
    ) -> RequirementLedger:
        """Carry the structure verdict of a ``required`` reply on the ledger it minted."""

        assert self._language_fields_max_quote is not None
        return attach_language_record(
            ledger,
            payload,
            original,
            max_quote_characters=self._language_fields_max_quote,
            source_spans=source_spans,
        )


def _refused_field_attempt(attempts: Sequence[PlannerAttemptEvidence]) -> bool:
    """Whether the standing attempt is a received reply refused for a field's presence or bound."""

    if not attempts:
        return False
    standing = attempts[-1]
    return (
        standing.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        and standing.attempt is not PlannerAttemptKind.REPAIR
        and planner_refusal_repairable(standing.schema_error_category, standing.schema_error_codes)
    )


def _refused_as_whole_repairable(attempts: Sequence[PlannerAttemptEvidence]) -> bool:
    """Whether the standing attempt is a first reply the payload model refused, all-repairable.

    Provider-neutral (decisions 988, 990): a Claude reply is a ``RESPONSE_FAILURE``, a local reply
    a ``SCHEMA_FAILURE``; both carry the fixed labels of the same payload model. A reply that also
    holds any final label stays final, so the whole code set must be repairable.
    """

    if not attempts:
        return False
    standing = attempts[-1]
    return (
        standing.outcome
        in (PlannerAttemptOutcome.RESPONSE_FAILURE, PlannerAttemptOutcome.SCHEMA_FAILURE)
        and standing.attempt is not PlannerAttemptKind.REPAIR
        and planner_refusal_repairable(standing.schema_error_category, standing.schema_error_codes)
    )


def _field_refusal_repairable(
    outcome: PlannerAttemptOutcome,
    ledger: RequirementLedger | None,
    attempts: Sequence[PlannerAttemptEvidence],
) -> bool:
    """The first reply was refused by the payload model for a field's presence or bound.

    Only a first attempt qualifies, so a refused repair is final (the unit ends as before). The
    repair itself is validated in full by ``_attempt`` like any reply.
    """

    return (
        outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        and ledger is None
        and _refused_field_attempt(attempts)
    )


_QWEN_RETRY_OUTCOMES = frozenset(
    {
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    }
)
# Decision 1083: the provider refused the request; only the same request can be asked again.
_SAFETY_REASK_OUTCOMES = frozenset({PlannerAttemptOutcome.SAFETY_BLOCKED})
_QWEN_REPAIR_OUTCOMES = frozenset(
    {
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    }
)
# Review code of a request that may not use the cloud when a cloud planner stands alone.
PLANNER_CLOUD_NOT_PERMITTED_CODE = "planner_cloud_not_permitted"
# Protocol-bound reason code of a job whose planner call the provider's safety filter refused.
PLANNER_SAFETY_BLOCKED: Final = "planner_safety_blocked"
# Decision 236 trigger (a) allowlist: response, schema and coverage failures of the
# bounded local attempt (an untrusted complete ledger also escalates). A refusal or a
# rate limit never escalates to another model. The planner no longer escalates (decision
# 1011); the merged step's escalation (T4) still reads this one allowlist.
_ESCALATION_TRIGGER_OUTCOMES = frozenset(
    {
        *_QWEN_RETRY_OUTCOMES,
        PlannerAttemptOutcome.PROVIDER_FAILURE,
        PlannerAttemptOutcome.DEADLINE_EXCEEDED,
    }
)
# The same allowlist for the merged step's escalation (R3-MERGED-VLM M4): one source of truth.
ESCALATION_TRIGGER_OUTCOMES = _ESCALATION_TRIGGER_OUTCOMES


def _trusted(ledger: RequirementLedger | None) -> bool:
    """The consumers' trust test (see ``is_trusted_generation_ledger``)."""

    return (
        ledger is not None
        and ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.TRUSTED
        and ledger.upgraded_from_version is None
    )


def hold_negation_inventories(
    later: RequirementLedger, first: RequirementLedger | None
) -> RequirementLedger:
    """Keep a later inventory only when the first reply bound the same evidence."""
    record = later.language_fields
    if record is None:
        return later

    first_rows: dict[tuple[int | None, int | None], LanguageItemRecord | None] = {}
    if (
        first is not None
        and first.language_fields is not None
        and first.original_prompt_sha256 == later.original_prompt_sha256
    ):
        bound = {
            (item.source.start, item.source.end)
            for item in first.requirements
            if item.kind is RequirementKind.NEGATIVE and item.negative_target == "predicate"
        }
        for row in first.language_fields.items:
            span = row.start, row.end
            if span in bound:
                first_rows[span] = None if span in first_rows else row

    rows: list[LanguageItemRecord] = []
    for row in record.items:
        before = first_rows.get((row.start, row.end))
        if row.negation_evidence is not None and (
            before is None
            or before.status != "ok"
            or before.reasons
            or before.polarity != "negative"
            or before.negation_evidence != row.negation_evidence
        ):
            # Preserve other checked fields while withholding neutral-clause authority.
            row = row.model_copy(update={"negation_evidence": None})
        rows.append(row)
    items = tuple(rows)
    if items == record.items:
        return later
    return later.model_copy(update={"language_fields": record.model_copy(update={"items": items})})


def _hold_anchor_roles(
    later: RequirementLedger, first: RequirementLedger | None
) -> tuple[RequirementLedger, bool]:
    """A repair cannot mint or change a vote that was absent or different in the first read."""
    from image_correction.language_fields import ledger_relation_readings

    record = later.language_fields
    if record is None:
        return later, False
    baseline = (
        ledger_relation_readings(first)
        if first is not None and first.original_prompt_sha256 == later.original_prompt_sha256
        else {}
    )
    current = ledger_relation_readings(later)
    changed = any(
        reading.anchor_role is not None and current.get(key) != reading
        for key, reading in baseline.items()
    )
    held_spans = {
        (req.source.start, req.source.end)
        for req in later.requirements
        if (reading := current.get(req.id)) is not None
        and reading.anchor_role is not None
        and baseline.get(req.id) == reading
    }
    items = tuple(
        row.model_copy(update={"relation": row.relation.model_copy(update={"anchor_role": None})})
        if row.relation is not None
        and row.relation.anchor_role is not None
        and (row.start, row.end) not in held_spans
        else row
        for row in record.items
    )
    if items == record.items:
        return later, changed
    return later.model_copy(
        update={"language_fields": record.model_copy(update={"items": items})}
    ), changed


class ReplyObligation(NamedTuple):
    """A bound model obligation every repair must retain (decisions 276, 630-631).

    Only an explicitly compound item may split into atomic spans (decision
    1103). In edit mode its change tag still binds every child.
    """

    start: int
    end: int
    kind: RequirementKind
    atomic: bool
    change_kind: ChangeKind | None
    split_source: tuple[str, str] | None = None


def _bound_obligation(item: BoundRequirement, original: PromptEnvelope) -> ReplyObligation:
    return ReplyObligation(
        item.start,
        item.end,
        item.kind,
        item.atomic,
        item.change_kind,
        (original.sha256, original.raw_content[item.start : item.end])
        if item.declared_non_atomic
        else None,
    )


def _split_covers(
    obligation: ReplyObligation, rows: tuple[LedgerRequirement, ...], *, edit_instruction: bool
) -> bool:
    """Only same-kind atomic subspans of this bound segment can discharge the item."""
    if obligation.atomic or obligation.split_source is None:
        return False
    prompt_digest, source = obligation.split_source
    spans: list[tuple[int, int]] = []
    for row in rows:
        start, end = row.source.start, row.source.end
        if (
            row.kind is obligation.kind
            and row.model_atomic is True
            and row.source.prompt_sha256 == prompt_digest
            and start is not None
            and end is not None
            and obligation.start <= start < end <= obligation.end
        ):
            # In an edit a tag grants permission. Even a redundant child must
            # inherit it exactly, including absence. Generation tags describe content.
            if edit_instruction and row.change_kind is not obligation.change_kind:
                return False
            spans.append((start, end))
    # Offsets are absolute in the same original. Its segments are disjoint.
    cursor = obligation.start
    for start, end in sorted(spans):
        if start > cursor and source[cursor - obligation.start : start - obligation.start].strip():
            return False
        cursor = max(cursor, end)
    return (
        len(spans) > 1
        and (obligation.start, obligation.end) not in spans
        and not source[cursor - obligation.start :].strip()
    )


class EntityKindBinding(NamedTuple):
    """The change kind the first reply gave an entity item (R-259).

    A repair must retain this declaration unless the first reply explicitly
    authorizes a fully covered split of the same entity (decision 1103).
    """

    start: int
    end: int
    change_kind: ChangeKind


class FirstReplyBindings(NamedTuple):
    """Everything a repair is held to: kept items and the change kinds bound to excerpts.

    ``flagged_negatives`` are the spans of the first reply's negative items that the planner
    flagged as an instruction to edit (F-REMOVAL). It is the only place a repair may keep a flag:
    a flag on any other span, including every flag when the first reply was unreadable, is
    refused.
    """

    obligations: frozenset[ReplyObligation]
    entity_kinds: frozenset[EntityKindBinding]
    flagged_negatives: frozenset[tuple[int, int]]
    # T-E2d: the joined text carrier spans and the unbound text count of the first reply; None when
    # it was unreadable (no baseline, a recorded residual shared with R-259), an empty carrier
    # set when it named no text.
    text_carriers: TextBaseline | None = None
    # Decision 561: the spans of the first reply's event items flagged ``edit_command``; a
    # repair may keep a fold of one, never raise the flag on another event.
    flagged_events: frozenset[tuple[int, int]] = frozenset()


def _unmet_obligations(
    obligations: frozenset[ReplyObligation],
    requirements: Iterable[LedgerRequirement],
    *,
    edit_instruction: bool = False,
    retagged_entity: str | None = None,
    retagged_removal_target: str | None = None,
    folded_fragments: Iterable[Any] = (),
    uncarried_removals: frozenset[str] = frozenset(),
    flagged_events: frozenset[tuple[int, int]] = frozenset(),
) -> frozenset[ReplyObligation]:
    requirement_rows = tuple(requirements)
    kept = [
        (
            item.source.start,
            item.source.end,
            item.kind,
            item.change_kind,
            item.id,
            item.negative_target,
        )
        for item in requirement_rows
        if item.source.start is not None and item.source.end is not None
    ]
    folded_edit_events = {
        (fragment.start, fragment.end, fragment.change_kind)
        for fragment in folded_fragments
        if getattr(fragment, "reason", None) == "edit_verb_event"
        and getattr(fragment, "kind", None) is RequirementKind.EVENT
        and getattr(fragment, "change_kind", None)
        in {ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE}
    }
    absorbed_remove_carriers = [
        (item.source.start, item.source.end)
        for item in requirement_rows
        if uncarried_removals
        and item.change_kind is ChangeKind.OBJECT_REMOVE
        and item.source.start is not None
        and item.source.end is not None
        and (
            (
                item.kind is RequirementKind.NEGATIVE
                and item.requested_edit
                and item.negative_target in uncarried_removals
            )
            or (
                item.kind is RequirementKind.COUNT
                and any(dep in uncarried_removals for dep in item.depends_on)
            )
        )
    ]

    def tag_ok(
        obligation: ReplyObligation, tag: ChangeKind | None, identifier: str, target: object
    ) -> bool:
        return (
            obligation.change_kind is None
            or tag is obligation.change_kind
            or (
                identifier == retagged_entity
                and obligation.kind is RequirementKind.ENTITY
                and obligation.change_kind is ChangeKind.OBJECT_REPLACE
                and tag is ChangeKind.ATTRIBUTE
            )
            or (
                # n7fix6: the removal negative of the retagged entity takes that entity's kind.
                retagged_removal_target is not None
                and target == retagged_removal_target
                and obligation.kind is RequirementKind.NEGATIVE
                and obligation.change_kind is ChangeKind.OBJECT_REMOVE
                and tag is ChangeKind.OBJECT_REPLACE
            )
        )

    def met(obligation: ReplyObligation) -> bool:
        if _split_covers(obligation, requirement_rows, edit_instruction=edit_instruction):
            return True
        if any(
            (start, end, kind) == (obligation.start, obligation.end, obligation.kind)
            and tag_ok(obligation, tag, identifier, target)
            for start, end, kind, tag, identifier, target in kept
        ):
            return True
        if (
            obligation.kind is RequirementKind.EVENT
            and obligation.change_kind in {ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE}
            and (obligation.start, obligation.end) in flagged_events
        ):
            if (obligation.start, obligation.end, obligation.change_kind) in folded_edit_events:
                return True
            if obligation.change_kind is ChangeKind.OBJECT_REMOVE and any(
                start <= obligation.start and obligation.end <= end
                for start, end in absorbed_remove_carriers
            ):
                return True
        return False

    return frozenset(obligation for obligation in obligations if not met(obligation))


def _retagged_entities(
    bindings: frozenset[EntityKindBinding],
    requirements: Iterable[LedgerRequirement],
    *,
    retagged_entity: str | None = None,
) -> frozenset[EntityKindBinding]:
    """First-reply change bindings without an identical retained declaration."""

    entities = [
        (item.source.start, item.source.end, item.change_kind, item.id)
        for item in requirements
        if item.kind is RequirementKind.ENTITY
        and item.source.start is not None
        and item.source.end is not None
    ]
    return frozenset(
        binding
        for binding in bindings
        if not any(
            (start, end) == (binding.start, binding.end)
            and (
                tag is binding.change_kind
                or (
                    identifier == retagged_entity
                    and binding.change_kind is ChangeKind.OBJECT_REPLACE
                    and tag is ChangeKind.ATTRIBUTE
                )
            )
            for start, end, tag, identifier in entities
        )
    )


def _repair_drops_bindings(
    bindings: FirstReplyBindings,
    requirements: tuple[LedgerRequirement, ...],
    retag: OperationRetagEvidence | None,
    edit_instruction: bool,
    *,
    folded_fragments: Iterable[Any] = (),
    uncarried_removals: frozenset[str] = frozenset(),
) -> bool:
    target = retag.entity_id if edit_instruction and retag is not None else None
    removal_form = retag is not None and retag.form == "removal_negative"
    # The entity hold duplicates the tag check for declared entities. A valid
    # split has no whole-span row to retag. Keep independent bindings exact.
    split_entities = {
        EntityKindBinding(row.start, row.end, row.change_kind)
        for row in bindings.obligations
        if row.kind is RequirementKind.ENTITY
        and row.change_kind is not None
        and _split_covers(row, requirements, edit_instruction=edit_instruction)
    }
    return bool(
        _unmet_obligations(
            bindings.obligations,
            requirements,
            edit_instruction=edit_instruction,
            retagged_entity=None if removal_form else target,
            retagged_removal_target=target if removal_form else None,
            folded_fragments=folded_fragments,
            uncarried_removals=uncarried_removals,
            flagged_events=bindings.flagged_events,
        )
        or _retagged_entities(
            bindings.entity_kinds - split_entities,
            requirements,
            retagged_entity=None if removal_form else target,
        )
    )


def merged_repair_drops_bindings(
    original: PromptEnvelope,
    first: RequirementPlannerPayload | None,
    repaired: RequirementLedger,
    retag: OperationRetagEvidence | None,
    *,
    edit_instruction: bool,
    declarations: tuple[LedgerRequirement, ...] | None = None,
    uncarried_removals: frozenset[str] = frozenset(),
) -> bool:
    """Apply the standalone obligation and entity-tag hold to a parsed hosted first reply."""
    if first is None:
        return False
    rows, _ = resolve_planner_payload(original, first)
    bindings = FirstReplyBindings(
        frozenset(_bound_obligation(row, original) for row in rows if row.provider_authored),
        frozenset(
            EntityKindBinding(row.start, row.end, row.change_kind)
            for row in rows
            if row.provider_authored
            and row.kind is RequirementKind.ENTITY
            and row.change_kind is not None
        ),
        frozenset(),
        flagged_events=frozenset(
            (row.start, row.end)
            for row in rows
            if row.provider_authored and row.kind is RequirementKind.EVENT and row.edit_command
        ),
    )
    return _repair_drops_bindings(
        bindings,
        declarations if declarations is not None else repaired.requirements,
        retag,
        edit_instruction,
        folded_fragments=repaired.folded_fragments,
        uncarried_removals=uncarried_removals,
    )


def _hold_repair_to_first_reply(
    repaired: RequirementLedger,
    bindings: FirstReplyBindings,
    attempts: tuple[PlannerAttemptEvidence, ...],
    original: PromptEnvelope,
    supplied_negative_targets: Mapping[str, tuple[int, ...]] | None,
    *,
    retag: OperationRetagEvidence | None = None,
    edit_instruction: bool = False,
    declarations: tuple[LedgerRequirement, ...] | None = None,
    uncarried_removals: frozenset[str] = frozenset(),
    scope_unread: bool = False,
) -> RequirementLedger:
    """Trust a repaired ledger only if it keeps every obligation of the first reply.

    The one check every REPAIR attempt of every provider goes through (``_attempt``),
    so a repair can never launder a dropped, re-typed or re-tagged (R-259) requirement, or a
    newly raised edit flag (F-REMOVAL), into a trusted ledger. ``scope_unread`` (decision 988) is
    a first reply refused as a whole: it decodes to no scope, flag or binding, so the selector,
    negative-target and flag comparisons have no baseline on this path and the repaired reply's
    flags stand as a fresh reply's (PM decision under 988, pending user review).
    """

    # A text the first reply could not bind stays unbound whatever the repair says (a repair that
    # leaves the item out must not turn "unverified" into "no text was asked").
    repaired = carry_unbound_text(repaired, bindings.text_carriers)
    if not _trusted(repaired):
        return repaired
    if supplied_negative_targets is None:
        return _review_ledger(
            repaired,
            attempts=attempts,
            code=REPAIR_CHANGED_NEGATIVE_SCOPE_CODE,
            message="The repair changed negative scope or the original scope could not be read.",
            coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        )
    dropped = bool(
        _repair_drops_bindings(
            bindings,
            declarations if declarations is not None else repaired.requirements,
            retag,
            edit_instruction,
            folded_fragments=repaired.folded_fragments,
            uncarried_removals=uncarried_removals,
        )
        or (
            not scope_unread
            and (
                repair_raises_edit_flag(
                    bindings.flagged_negatives,
                    (item for item in repaired.requirements if item.negative_target is None),
                )
                or repair_raises_edit_command(bindings.flagged_events, repaired.folded_fragments)
            )
        )
    )
    if not dropped and repair_changes_text(
        bindings.text_carriers,
        original,
        repaired.requirements,
        supplied_negative_ids=supplied_negative_targets,
    ):
        return _review_ledger(
            repaired,
            attempts=attempts,
            code=REPAIR_CHANGED_TEXT_CODE,
            message="The repair reply added, moved or dropped a text the first reply named.",
            coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        )
    if not dropped:
        return repaired
    return _review_ledger(
        repaired,
        attempts=attempts,
        code=REPAIR_DROPPED_REQUIREMENT_CODE,
        message=(
            "The repair reply dropped, re-typed, re-tagged (change kind) or newly flagged "
            "(requested edit) a requirement of the first reply."
        ),
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
    )


def _decode_reply_for_repair_baseline(
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> RequirementPlannerPayload | None:
    if content is None:
        return None
    try:
        raw = parse_single_json_object(content, max_response_bytes)
    except (JsonStructureError, QwenClientError):
        return None
    normalized = normalize_negation_inventory_reply(raw)
    try:
        return RequirementPlannerPayload.model_validate(normalized)
    except ValidationError:
        if wire_revision == "v16":
            return decode_contextual_repair_baseline(normalized)
        return None


def _reply_obligations(
    original: PromptEnvelope,
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> frozenset[ReplyObligation]:
    """Return every obligation a readable model reply bound to the prompt.

    A reply that never resolved into items imposes none. Every model-declared obligation,
    including an entity, must survive a repair with its bound source evidence.
    A non-atomic declaration cannot be replaced by an inferred subset of its prose.
    """

    obligations: set[ReplyObligation] = set()
    for item in _provider_items(
        original,
        content,
        max_response_bytes=max_response_bytes,
        wire_revision=wire_revision,
    ):
        if (
            item.kind is RequirementKind.NEGATIVE
            and item.negative_target == "predicate"
            and not item.explicit_dependencies
            and not item.requested_edit
        ):
            continue
        obligations.add(_bound_obligation(item, original))
    return frozenset(obligations)


def _reply_entity_kinds(
    original: PromptEnvelope,
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> frozenset[EntityKindBinding]:
    """Return the change kind the readable reply bound to each of its tagged entity items."""

    return frozenset(
        EntityKindBinding(item.start, item.end, item.change_kind)
        for item in _provider_items(
            original,
            content,
            max_response_bytes=max_response_bytes,
            wire_revision=wire_revision,
        )
        if item.kind is RequirementKind.ENTITY and item.change_kind is not None
    )


def _reply_flagged_negatives(
    original: PromptEnvelope,
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> frozenset[tuple[int, int]]:
    """Return the spans of the readable reply's negative items that carry the edit flag."""

    payload = _decode_reply_for_repair_baseline(
        content, max_response_bytes=max_response_bytes, wire_revision=wire_revision
    )
    return flagged_negative_spans(original, payload)


def _reply_negative_scopes(
    original: PromptEnvelope,
    content: str | None,
    max_response_bytes: int,
    *,
    edit_instruction: bool = False,
    merged: bool = False,
    decoded_plan: RequirementPlannerPayload | None = None,
    wire_revision: PlannerWireRevision = "v15",
) -> NegativeScopeBaseline:
    """Distinguish absent declarations from a scope that cannot safely be recovered."""
    plan = None
    if decoded_plan is None:
        if content is None:
            return UNREADABLE_REPAIR_SCOPE if wire_revision == "v16" else ABSENT_NEGATIVE_SCOPE
        try:
            raw = parse_single_json_object(content, max_response_bytes)
        except JsonStructureError as error:
            # Preserve refusals from the depth, encoding and duplicate-key guards.
            if wire_revision == "v16":
                return UNREADABLE_REPAIR_SCOPE
            if '"source_selectors"' in content:
                return UNSAFE_SELECTOR_SCOPE
            if error.__cause__ is None or isinstance(error.__cause__, json.JSONDecodeError):
                return ABSENT_NEGATIVE_SCOPE
            return UNSAFE_NEGATIVE_SCOPE
        except QwenClientError:
            return UNREADABLE_REPAIR_SCOPE if wire_revision == "v16" else UNSAFE_NEGATIVE_SCOPE
        plan = normalize_negation_inventory_reply(raw.get("plan") if merged else raw)
        if wire_revision == "v16":
            decoded_plan = decode_contextual_repair_baseline(plan)
        elif not merged:
            with suppress(ValidationError):
                decoded_plan = RequirementPlannerPayload.model_validate(plan)
    if decoded_plan is not None:
        if decoded_plan.source_selectors and not edit_instruction:
            return UNSAFE_SELECTOR_SCOPE
        bindings = negative_scope_baseline(
            original, decoded_plan, edit_instruction=edit_instruction
        )
        if bindings is not None:
            return bindings
        if wire_revision == "v16" and plan is None:
            plan = decoded_plan.model_dump(mode="json")
        if wire_revision != "v16":
            if (
                selector_baseline(original, decoded_plan, edit_instruction=edit_instruction).state
                == "unreadable"
            ):
                return UNSAFE_SELECTOR_SCOPE
            return UNSAFE_NEGATIVE_SCOPE
    if wire_revision == "v16":
        if not isinstance(plan, dict) or plan.get("contract_version") != "6":
            return UNREADABLE_REPAIR_SCOPE
        if "source_selectors" in plan and plan["source_selectors"] != []:
            return UNSAFE_SELECTOR_SCOPE
        selectors = raw_selector_baseline(original, plan, edit_instruction=edit_instruction)
        if selectors.protected_declarations is not None:
            return replace(ABSENT_NEGATIVE_SCOPE, selectors=selectors)
        requirements = plan.get("requirements")
        if isinstance(requirements, list) and any(
            isinstance(row, dict)
            and (
                row.get("kind") == RequirementKind.NEGATIVE.value
                or row.get("polarity") in ("negative", "mixed")
                or row.get("negation_quote") is not None
                or (
                    isinstance(row.get("negation_evidence"), dict)
                    and row["negation_evidence"].get("count") != 0
                )
            )
            for row in requirements
        ):
            return UNSAFE_NEGATIVE_SCOPE
        return UNREADABLE_REPAIR_SCOPE
    selectors = raw_selector_baseline(original, plan, edit_instruction=edit_instruction)
    if selectors.state == "unreadable" or (selectors.selectors and not edit_instruction):
        return UNSAFE_SELECTOR_SCOPE
    if not isinstance(plan, dict) or not isinstance(plan.get("requirements"), list):
        return ABSENT_NEGATIVE_SCOPE
    baseline = raw_negative_scope_baseline(original, plan, edit_instruction=edit_instruction)
    return UNSAFE_NEGATIVE_SCOPE if baseline is None else replace(baseline, selectors=selectors)


def _reply_flagged_events(
    original: PromptEnvelope,
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> frozenset[tuple[int, int]]:
    """Return the spans of the readable reply's event items that carry ``edit_command``."""

    payload = _decode_reply_for_repair_baseline(
        content, max_response_bytes=max_response_bytes, wire_revision=wire_revision
    )
    return flagged_event_spans(original, payload)


def _reply_text_carriers(
    original: PromptEnvelope,
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> TextBaseline | None:
    """Bind valid replies and retain unresolved declarations from bounded invalid objects."""

    if content is None:
        return None
    try:
        raw = parse_single_json_object(content, max_response_bytes)
    except (JsonStructureError, QwenClientError):
        return None
    normalized = normalize_negation_inventory_reply(raw)
    try:
        payload = RequirementPlannerPayload.model_validate(normalized)
    except ValidationError:
        if wire_revision == "v16":
            baseline_payload = decode_contextual_repair_baseline(normalized)
            if baseline_payload is not None:
                return text_baseline(original, baseline_payload)
        return unreadable_text_baseline(normalized)
    return text_baseline(original, payload)


def _provider_items(
    original: PromptEnvelope,
    content: str | None,
    *,
    max_response_bytes: int,
    wire_revision: PlannerWireRevision,
) -> list[BoundRequirement]:
    """The provider-authored items a readable reply bound to the prompt (none when unreadable)."""

    payload = _decode_reply_for_repair_baseline(
        content, max_response_bytes=max_response_bytes, wire_revision=wire_revision
    )
    if payload is None:
        return []
    bound, _ = resolve_planner_payload(original, payload)
    return [item for item in bound if item.provider_authored]


def _local_reply_fields(
    provider: PlannerProvider, completion: PlannerProviderCompletion, *, bindable: bool
) -> dict[str, Any]:
    """Decision 1050: the attempt fields of a refused local reply the adapter bound, else none.

    Fail closed: the binding counts only when this is a local-runtime adapter of the local
    planner id with a runtime revision and a configured artifact digest, and the adapter's
    binding names the same provider, model, revision, artifact digest and the completion's own
    (already re-verified) reply digest. Anything else records no binding.
    """

    binding = completion.local_reply
    expected = configured_local_reply_artifact(provider)
    descriptor = provider.descriptor
    if (
        not bindable
        or binding is None
        or expected is None
        or descriptor.provider_kind is not PlannerProviderKind.LOCAL
        or descriptor.provider_id != LOCAL_PLANNER_PROVIDER_ID
        or not descriptor.local_runtime
        or descriptor.runtime_revision is None
        or completion.provider_id != descriptor.provider_id
        or completion.model_id != descriptor.model_id
        or binding.provider_id != descriptor.provider_id
        or binding.model_id != descriptor.model_id
        or binding.runtime_revision != descriptor.runtime_revision
        or binding.artifact_identity_sha256 != expected
        or binding.reply_sha256 != completion.sha256
    ):
        return {}
    return {"local_reply_bound": True, "artifact_identity_sha256": expected}


def _record_attempt(
    attempts: list[PlannerAttemptEvidence], evidence: PlannerAttemptEvidence
) -> None:
    """Write one attempt; a parsed attempt without its detail is refused here, not recorded."""

    require_attempt_evidence(evidence)
    attempts.append(evidence)


def _with_attempts(
    ledger: RequirementLedger, attempts: tuple[PlannerAttemptEvidence, ...]
) -> RequirementLedger:
    """Rebind a ledger to the full attempt list; its digest excludes attempts."""

    return RequirementLedger.model_validate(
        {
            **ledger.model_dump(mode="python", exclude={"planner_attempts"}),
            "planner_attempts": attempts,
        }
    )


def _repair_lineage_held(ledger: RequirementLedger | None) -> TypeGuard[RequirementLedger]:
    return (
        ledger is not None
        and ledger.status is LedgerStatus.NEEDS_REVIEW
        and any(item.code in _REPAIR_LINEAGE_CODES for item in ledger.diagnostics)
    )


def _no_plan_stands(ledger: RequirementLedger | None) -> bool:
    """Whether nothing a job could use stands: no ledger, or one that holds no plan of any kind.

    A ledger with a requirement (a partial plan), a question for the user or an operation the
    planner refused is an answer, so it is never asked away (one exception:
    :func:`_blocked_repair_of_partial_plan`). ``edit_reply_unusable`` reads the same three facts
    when the pipeline decides that a reply was unusable.
    """

    return ledger is None or (
        not ledger.requirements
        and ledger.clarification is None
        and operation_issue_from_attempts(ledger.planner_attempts) is None
    )


def _blocked_repair_of_partial_plan(
    invocation: RequirementPlanningInvocation,
    ledger: RequirementLedger | None,
    attempts: Sequence[PlannerAttemptEvidence],
) -> bool:
    """Whether a job with an input image holds a partial plan whose repair was safety-blocked.

    Only a trusted plan lifts a block for such a job (:func:`safety_block_stands`), so the partial
    one is worth a re-ask from the safety count. A text-to-image job goes on from it instead, and
    a question or a refused operation is an answer that is never asked away.
    """

    return (
        invocation.source_image is not None
        and ledger is not None
        and bool(ledger.requirements)
        and not _trusted(ledger)
        and ledger.clarification is None
        and operation_issue_from_attempts(attempts) is None
        and attempts[-1].attempt is PlannerAttemptKind.REPAIR
        and attempts[-1].outcome in _SAFETY_REASK_OUTCOMES
    )


def safety_block_stands(ledger: RequirementLedger, *, trusted_plan_required: bool) -> bool:
    """Decision 1083: a planner call was safety-blocked and the request has no usable plan.

    The provider's refusal is never bypassed, so the caller stops with ``PLANNER_SAFETY_BLOCKED``.
    A usable plan from a later call lifts the block; an unusable reply after it does not. Every
    job with an input image needs a trusted plan (``trusted_plan_required``). A text-to-image job
    also goes on from a partial plan, a question or a refused operation (:func:`_no_plan_stands`).
    """

    usable = _trusted(ledger) if trusted_plan_required else not _no_plan_stands(ledger)
    return not usable and any(
        item.outcome is PlannerAttemptOutcome.SAFETY_BLOCKED for item in ledger.planner_attempts
    )


def _select_repair_ledger(
    first: RequirementLedger | None,
    repaired: RequirementLedger,
    attempts: tuple[PlannerAttemptEvidence, ...],
) -> RequirementLedger:
    """Keep a readable first reply when a repair fails to establish trusted coverage."""
    if first is None or _trusted(repaired) or _repair_lineage_held(repaired):
        return repaired
    if (
        not operation_issue_from_attempts(first.planner_attempts)
        and not first.unbound_text_items
        and not any(
            row.negative_target is not None
            or row.requested_edit
            or row.change_kind is ChangeKind.TEXT
            for row in first.requirements
        )
    ):
        return repaired
    return _review_ledger(
        first,
        attempts=attempts,
        code=REPAIR_UNTRUSTED_CODE,
        message="The repair did not establish trusted coverage of the first reply.",
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
    )


# Worked examples as data, so a test can replay each one as a reply: every index in the
# rendered text is derived from the item order and cannot drift from the items. Registered prompt
# data ``REQUIREMENT_PLANNER_ILLUSTRATIONS_V01`` (prompts/README.md): an English and a Chinese
# sentence (decision 534: the set is mixed-language, no single-language illustration); they teach
# the item shape and are never matched against a prompt. V02 (n7fix6): a count excerpt holds its
# counted noun, as the count-noun validator requires (``count_noun_not_in_item`` otherwise).
PLANNER_ILLUSTRATIONS_REVISION = "REQUIREMENT_PLANNER_ILLUSTRATIONS_V02"
PlannerIllustration = tuple[int, str, tuple[tuple[str, str, tuple[int, ...] | None], ...]]
PLANNER_ILLUSTRATIONS: tuple[PlannerIllustration, ...] = (
    (
        7,
        "A tall glass vase with three red tulips on a stone shelf, no water inside.",
        (
            ("A tall glass vase", "entity", None),
            ("tall", "attribute", (0,)),
            ("red tulips", "entity", None),
            ("three red tulips", "count", (2,)),
            ("with", "relation", (0, 2)),
            ("a stone shelf", "entity", None),
            ("on a stone shelf", "relation", (0, 5)),
            ("water", "entity", None),
            ("no water inside", "negative", (0, 7)),
        ),
    ),
    (
        8,
        "一只猫坐在红色椅子旁边。",
        (
            ("猫", "entity", None),
            ("一只猫", "count", (0,)),
            ("坐在", "event", (0,)),
            ("红色椅子", "entity", None),
            ("红色", "attribute", (3,)),
            ("旁边", "relation", (0, 3)),
        ),
    ),
)


def _render_illustrations() -> str:
    parts = ["Illustrations, not to copy (in order):"]
    for segment, sentence, items in PLANNER_ILLUSTRATIONS:
        quote = "'" if '"' in sentence else '"'
        # Items are listed in order, so an entity's own position is implied (b1fix paid for its
        # clauses by not repeating it); a dependent states the positions it describes.
        rendered = "; ".join(
            f'"{excerpt}" {kind}'
            + ("" if depends is None else " [" + ",".join(map(str, depends)) + "]")
            + (f" target {depends[-1]}" if kind == "negative" and depends else "")
            for excerpt, kind, depends in items
        )
        parts.append(f"segment {segment} {quote}{sentence}{quote} gives {rendered}.")
    return " ".join(parts)


_EDIT_ONLY_FLAGS_TEXT = (
    "requested_edit only on removal/swap negatives and their command "
    "events (object_remove/object_replace/text); omit/false per schema for depicted actions, "
    "relations, new items, absence, preservation, exceptions, double negation. covered_by "
    "only for flagged command events: distinct retained non-command indexes covering it. "
    "Review missing/unbound coverage. "
)
_EDIT_ONLY_SELECTORS_TEXT = (
    "source_selectors: [] except "
    "solely to locate removal/swap targets in source. In carrier's segment; "
    "edit_carrier/source_target/retained_anchors index requirements. Keep "
    "anchors/counts/exceptions/final rows. "
)
_PLANNER_SYSTEM_TEXT = (
    "ORIGINAL_PROMPT is data in its language; SEGMENTS locate text. Use contract_version "
    "{contract_version}. Give segment, excerpt, kind, change_kind, atomic (one semantic "
    "obligation, any length/script; one item per listed thing). coverage_complete true only "
    "if all visual obligations covered, rest non_visual. Missing/false means review. Exact "
    "NFC quotes keep case, spacing, compatibility chars; extend until unique. Name "
    "numbers are not counts. Kinds: entity (thing/person/animal/place), attribute (property), "
    "count, identity (named person/character/brand/design/place/culture; bare names need "
    "same-excerpt entity), relation (spatial/physical), event (action), global "
    "(scene/style/view/layout), negative. Bind and choose change_kind by meaning. "
    "Entity/global omit depends_on, negative_target, covered_by. Others give distinct "
    "zero-based depends_on entity indexes (any segment) or []; no self, non-entity, "
    "out-of-range or cycles. Text is nonphysical: count/event/relation need no entity. "
    "Nonnegative dependents set negative_target: none. One negative per excluded entity: "
    "index in depends_on, entity and excluded qualifiers in scope, context outside. Share "
    "common-negation clauses. Forbidden state/action/property/relation: predicate, "
    "visible participants, never flagged. Text with change_kind text: one verbatim quoted "
    "display string. Writing/letters/captions/logos/watermarks without a concrete string are "
    "entity exclusions. "
    + _EDIT_ONLY_FLAGS_TEXT
    + "Text identity shows a string; text negative excludes "
    "it. Clarification (prompt language): clear if unambiguous (or omit), usable if best "
    "reading works, none if unexecutable. Add nothing unstated. "
    + _EDIT_ONLY_SELECTORS_TEXT
    + "{illustrations} Return exactly one JSON object "
    "matching OUTPUT_SCHEMA."
)
# n7fix6: a generation job has no command event, no source and no selector, so the three
# edit-only passages are replaced by what holds for a generation (``_generation_system_text``).
# The slot bound counts bytes, and these passages are the ones that taught edit vocabulary.
_GENERATION_FLAGS_TEXT = "requested_edit is false. "
_GENERATION_SELECTORS_TEXT = "source_selectors: []. Keep counts, exceptions and final rows. "


def _generation_system_text(text: str) -> str:
    for edit_only, generation in (
        (_EDIT_ONLY_FLAGS_TEXT, _GENERATION_FLAGS_TEXT),
        (_EDIT_ONLY_SELECTORS_TEXT, _GENERATION_SELECTORS_TEXT),
    ):
        if edit_only not in text:
            raise RuntimeError("planner system text lost an edit-only passage")
        text = text.replace(edit_only, generation)
    return text


_CONTEXTUAL_PLANNER_TEXT = (
    " Wire v16: every requirement, non_visual row and source selector carries left_context and"
    " right_context. Copy those adjacent strings verbatim from the same segment. Use empty"
    " strings when unnecessary. If the focal excerpt occurs more than once, supply enough"
    " adjacent context to identify one occurrence. Only the focal excerpt states an obligation."
    " On each requirement declare role: final for a depicted or resulting fact, including every"
    " entity with change_kind object_add; retained only for an entity whose change_kind is not"
    " object_add, object_remove or object_replace; negative for an exclusion; preservation for"
    " a separate constraint against changing or adding content; command for a requested edit"
    " event with covered_by;"
    " counted_removal for a removed count with its count and noun quotations; swap for a"
    " replacement relation linking its separately tagged source and destination. A depicted"
    " count uses role final; counted_removal only with change_kind object_remove and"
    " count_basis removed. A requested"
    " replacement event is a command with explicit coverage and both endpoints."
    " A preservation constraint that names an entity is an unflagged negative (depends_on naming"
    " that entity, negative_target predicate); if it names no entity, list it under"
    " non_visual instead of negative. A negated quantity or count-limit"
    " boundary clause whose counted noun sits outside its focal excerpt uses kind negative,"
    " negative_target predicate, depends_on naming that entity, and requested_edit false"
    " (role preservation or negative); never use an integer negative_target unless that entity"
    " lies inside the negative item's own focal excerpt. A negative item whose negative_target"
    " is an entity index states only that entity's absence: it never carries count_basis,"
    " count_value, count_value_high, count_unit, count_quote or count_noun_quote. Keep leading"
    " quantifiers and"
    " classifiers out of entity spans whenever a count item covers the quantity phrase: the"
    " entity item owns only the noun phrase without the quantifier, and the count item owns"
    " the quantifier-plus-noun span with depends_on naming that entity and count_noun_quote"
    " matching it. Never emit a bare quantifier alone as a count excerpt without its counted"
    " noun inside that excerpt. A selector references a removal"
    " negative or a counted_removal carrier, never a command. Keep source-only qualifiers"
    " in selectors and represent their retained anchors separately. Keep actual final"
    " obligations, counts and entity-anchored preservation in requirements; put participantless"
    " clauses that keep or forbid change without naming a thing in non_visual."
)
# Wire v16 edit jobs only (the validator's undeclared-text rule applies to no other job): the
# rule as the validator applies it, and where an add command goes (edplan).
_PLANNER_EDIT_COVERAGE_TEXT = (
    " In an edit prompt every letter and digit lies inside a requirement excerpt or a non_visual"
    " row, the command word and each article included; an add command is a non_visual row, not a"
    " flagged event."
)
# planfail + edit-planner-v49: edit-only contract clarifications matching ledger invariants without
# weakening validation. A clause that keeps or forbids change without naming a thing cannot bind
# a participant (``planner_negative_target_participants``), so it is a non_visual row. A selector
# quote is source-only qualifier text overlapping only its listed ``retained_anchors``
# (``binding_selector_scope``); spatial locators for removed/replaced targets belong in
# ``source_selectors``, never in a ``relation`` row referencing a removed target or linking
# removed/replaced + retained (``binding_negative_scope``). An ``object_replace`` target's
# removal ``negative`` row must share ``change_kind="object_replace"``
# (``operation_attachment_conflict``); generic category descriptors on ``object_add``
# replacement targets stay in ``entity`` or ``attribute`` rather than ``identity``. Only schema
# keys exist (field_extra and v6 explicit-field rule). Each sentence restates a rule the
# validator already enforces.
_PLANNER_EDIT_REPLY_TEXT = (
    " For a named preservation constraint set role preservation and bind an unflagged"
    " predicate. Use role negative on an exclusion."
    " A clause that keeps or forbids change without naming a thing has no entity to be its"
    " participant: make it a non_visual row, never a negative. A selector quote is source-only"
    " qualifier text that overlaps no row except the retained anchors it lists: never quote the"
    " target's own words and never give the qualifier a relation row. When a spatial or positional"
    " locating phrase picks out an object_remove or object_replace entity relative to a retained"
    " object or place, keep the retained anchor as an entity row with role retained listed in"
    " retained_anchors, put that locating phrase only in source_selectors (edit_carrier,"
    " source_target, retained_anchors), and never emit a relation row referencing the removed"
    " entity or linking the removed or replaced target to the retained anchor (any relation"
    " depending on a removed entity triggers binding_negative_scope; a swap relation only links"
    " the replaced source and its added replacement). An object_remove edit needs a removal"
    " carrier, not just an entity and a command event: emit a negative row (role negative,"
    " change_kind object_remove, requested_edit true, negative_target naming the target entity"
    " index, depends_on naming it, excerpt containing that target entity) or a counted_removal"
    " count row (role counted_removal, change_kind object_remove, count_basis removed,"
    " depends_on naming the target entity index), and point any removal event's covered_by at it."
    " For an object_replace edit, when an entity has change_kind object_replace, its removal"
    " negative row (role negative, requested_edit true, negative_target pointing to that entity"
    " index) must use change_kind object_replace, never object_remove. Reserve kind identity"
    " strictly for proper named persons, characters, brands, designs, or places: keep generic"
    " category or type descriptors inside the entity excerpt or as an attribute row (kind"
    " attribute, change_kind attribute), never as a separate identity row on an object_add"
    " replacement entity. A quantity on an object_add replacement destination is a count row"
    " (change_kind count or object_add) whose depends_on names only that destination entity."
    " Each object has only the keys OUTPUT_SCHEMA lists and every key it"
    " requires, stage included."
)


# n7fix6 (n7rca6): the structural rules wire v16 already states (``_CONTEXTUAL_PLANNER_TEXT``),
# restated for wire v15, whose prompt had none and whose illustrations taught the opposite. Each
# sentence restates what ``language_fields._noun_problem`` and ``binding_negative_target_span``
# already enforce; no validator is relaxed.
_PLANNER_V15_STRUCTURE_TEXT = (
    " A count excerpt holds its quantity and counted noun, never a bare quantifier. A"
    " negative_target index names an entity inside the negative's own excerpt, a relation"
    " negative's excluded entity included; otherwise use predicate and name in depends_on only"
    " affirmative entities, never an excluded one. Negatives sharing one negation clause all use"
    " that whole clause as the excerpt."
)
# Standalone v15 edit coverage is by represented segment, not v16's undeclared-text rule.
# A preservation constraint on a named thing remains a visual requirement.
_PLANNER_V15_EDIT_COVERAGE_TEXT = (
    " Represent every SEGMENT with requirement or non_visual evidence. Keep named preservation,"
    " exclusions and every visual obligation even when SOURCE already satisfies them."
    " A scope-only instruction to retain the rest without a named visual participant belongs"
    " in non_visual."
)
_PLANNER_EDIT_PRESERVATION_TEXT = (
    " Preserve a named subject or its property with an unflagged negative row whose"
    " negative_target is predicate. One clause is one such row, however many things it names:"
    " its depends_on lists the entity row of every one of them, never one row per thing."
    " The requirement is to retain the bound subject or property from SOURCE. Its presence"
    " is required, so never use that participant's index as its negative_target. An entity"
    " exclusion uses the excluded entity's index. A predicate exclusion binds its visible"
    " participants and forbids the stated state, action, property or relation. Set requested_edit"
    " true on a removal carrier only when the user orders removal or replacement."
    " On a permitted attribute edit, bind the existing entity without the property being"
    " changed. Put that property in its own requirement. Keep independently named other"
    " properties and any explicit preservation constraint."
)
# n7fix6: a generation job describes an image to create. The schema offer drops object_remove,
# object_replace and any source selector for it (``offered_change_kinds``); this sentence says
# why, and how a negation is split, without naming any word of any language.
_PLANNER_GENERATION_TEXT = (
    " Not an edit: no change_kind object_remove or object_replace. A negation of a thing"
    " (no X, without X, not X but Y) is one negative for X; Y is its own entity."
)
_PLANNER_IMAGE_TEXT = (
    " SOURCE is shown only as context: report what the prompt requires, never what the image shows."
)
_PLANNER_EDIT_OPERATION_TEXT = (
    " Bind an object_replace source to a distinct object_add destination through a swap link "
    "(áo cũ → áo mới). An in-place attribute binds one retained entity (coat → green; áo → xanh)."
)
_PLANNER_OPERATION_REPAIR_TEXT = (
    " Preserve all declared operation roles and their bindings, including the edit kind."
)
# Artifact-bound instructions for the first repair of an eligible operation.
PLANNER_RETAG_REPAIR_REVISION: Final = "REQUIREMENT_LEDGER_RETAG_REPAIR_V62"
# The common envelope renderer retains its original bytes and evidence identity.
_SHARED_V15_RETAG_REPAIR_REVISION: Final = "REQUIREMENT_LEDGER_RETAG_REPAIR_V56"
OPERATION_RETAG_REPAIR_TEXT: Final = (
    " Reread the original request independently. If it asks for an in-place property change, "
    "you may change only the indicated entity's change_kind from object_replace to attribute. "
    "If a removal negative item and the entity it targets disagree on whether the edit is a "
    "removal or a swap, you may change only that negative item's change_kind to the entity's. "
    "Keep the same entity and every other declaration. If the request is a swap or unclear, "
    "keep the first declarations."
)
# T-LANG-MODEL-FIRST (decisions 576/577): appended only under ``language_fields.mode: required``.
# The model reads the prompt in whatever language it is written and reports structure; the
# application validates exact NFC quotes and structured output, never prose numerals.
_SINGLE_NEGATION_TEXT = "For negative and mixed copy the negating text exactly into negation_quote."
# Decision 1155, wire v15 generation only: the whole row rule of ``_negative_target_error`` and
# ``negative_scope_fold`` for a forbidden state, property, action or relation, stated once. The two
# exclusions that keep another target carry the excerpt boundary the binder enforces. A clause that
# names nothing has no participant to bind, so the opener sends it to the same rows as the
# ``planner_negative_target_participants`` message. Wire v16 has its own role and ``non_visual``
# rules (``_CONTEXTUAL_PLANNER_TEXT``) and never gets this text.
_NEGATION_ROW_TEXT = (
    "Kind negative is the row for a visual obligation that forbids or excludes something the "
    "prompt names. A clause that names neither a thing to depict nor a quoted display string is "
    "never a negative: a forbidden scene, style, view or layout is a global row, and a clause "
    "that only keeps or forbids change is a non_visual row. A forbidden state, "
    "property, action or relation of named things is a row of kind negative, never attribute, "
    "relation or event, whatever its polarity. Its negative_target is predicate. Give each of "
    "those things its own affirmative entity row, and list in depends_on every one of them and "
    "every other affirmative entity the excerpt names; with predicate, depends_on is never empty. "
    "Two exclusions keep another target. An excluded entity: its index, and every affirmative "
    "entity stays outside the excerpt. A forbidden concrete quoted display string: text, with "
    "change_kind text and no entity inside the excerpt. "
)
_NEGATION_INVENTORY_TEXT = (
    "For every requirement give negation_complete, negation_count and negation_quotes. "
    "Count every separate negation governing "
    "this requirement in the entire original prompt, including instructions outside the "
    "excerpt and cues inside it. Give the total in negation_count. In negation_quotes copy "
    "each cue verbatim once in source order, one distinct minimal quote per occurrence. "
    "Include both outer and inner cues even when they reverse each other. Include state cues. "
    "Do not merge cues, "
    "translate, invent offsets or drop repeated cues. Set negation_complete true only if the list "
    "covers the entire scope and every quote binds uniquely. Use negation_count 0 and "
    "negation_quotes [] for none. If unsure set negation_complete false and polarity unknown."
)
_PLANNER_FIELDS_TEXT = (
    " Every requirement states polarity: affirmative when the prompt asks for the thing to be "
    "present or done; negative when the prompt, in its own language, excludes it (any negating "
    "word, affix, particle or construction, in any script); mixed when one requirement holds a "
    "wanted and an excluded part; unknown when you cannot tell. "
    + _SINGLE_NEGATION_TEXT
    + " Judge from the prompt's own words, never "
    "from a translation. A count requirement gives count_basis (total: the whole number of "
    "that thing in the picture; added or removed: how many more or fewer; at_least; at_most; "
    "range, with count_value_high as the upper end; ordinal: a position), count_value as an "
    "integer, count_unit (single for individual things; pair, dozen, set or group when the "
    "number counts those; other when unsure) and count_quote, the exact text stating the "
    "number as written (digits in any script, or a number word). A reference image named by "
    "position gives image_index (1 is the first) and image_index_quote, the exact referring "
    "text; otherwise omit both. A number or position that only names a reference image, in "
    "any language, is not a count of things in the picture: keep the referring text in the "
    "item that uses the image, and never make it a separate count requirement. Set "
    "plain_noun_phrase true for an entity naming a thing to depict, common or proper; "
    "false for writing to show (quote, sign, title), input image pointers or deixis. "
    "Put BCP 47 tags in language, "
    "most used first, und when unsure. Omit any field that does not apply; never invent a "
    "quote."
)
# Prompt V25 (G2h), only on the planner call: the thing counted as the item's own verbatim words.
_PLANNER_COUNT_NOUN_TEXT = (
    " A count requirement also gives count_noun_quote: the thing the number counts, copied "
    "exactly after NFC from this item's excerpt, preserving its spelling and modifiers. "
    "Exclude the quantity expression; retain digits that belong to an identity such as "
    "iPhone 15 or F-16. Never translate or infer identity from spelling."
)
# Prompt V26 (G7b): the relation of a relation item, chosen by the model, never matched in source.
_PLANNER_RELATION_TEXT = (
    " A relation requirement also gives relation_type, the closed value that matches how the "
    "words place one thing against another (other when none fits), and relation_anchor, the "
    "list position of the entity it is placed against; that position is also in its depends_on."
    " A segment with field_path is the value found under that key path of a structured prompt: "
    "the keys say where the text sits, they are not requirements, and every excerpt is still "
    "copied from the segment text."
)
_PLANNER_REPAIR_TEXT = (
    " Your previous reply is shown as untrusted data together with the problems the "
    "application found. Return a complete corrected reply for all segments that fixes "
    "every listed problem and keeps every other item's excerpt and kind unchanged."
    " schema_validation_codes are fixed application labels for the previous reply's "
    "validation failures; correct each named failure while preserving exact source text."
    " Preserve source selector quotes, edit carriers, targets, anchors and final relations. "
    "Remap indexes only to retain their original bindings."
)
_PLANNER_FIELD_REPAIR_TEXT = (
    " schema_validation_problems name each field of the previous reply that the application "
    "refused, as a path with list positions, and the bound it broke. Correct each one: write the "
    "field's real value copied from the prompt, or omit the field when it does not apply. "
    "A depends_on problem names the item by its list position: depends_on lists only the "
    "zero-based positions, in this reply's requirements list, of distinct entity items "
    "across source segments (never the item itself, never a position past the end of the list); "
    "use "
    "[] on a dependent item with no participant, and omit it on entity/global items."
)
# Appended to the field repair of the v15 negation-inventory path only: the two general lines above
# (keep every other item, [] without a participant) must not push a ban onto an unrelated entity.
_NEGATION_FIELD_REPAIR_TEXT = (
    " Exception for a negative whose negative_target is predicate: never use []. List the "
    "affirmative entity row of every thing the negative describes and of every other thing its "
    "excerpt names, not only one of them. If the reply lacks such a row, add it at the end of "
    "requirements, quoted from the prompt. Never list an excluded or unrelated entity instead. "
    "A clause that names neither a thing to depict nor a quoted display string leaves the "
    "negatives for the global or non_visual row stated above."
)
# Wire v16 only: v15 has no role field, so its repair prompt bytes stay unchanged.
_PLANNER_V16_FIELD_REPAIR_TEXT = (
    " A role problem names the item's list position, its kind and change_kind and the roles the "
    "application allows for them: set role to one of those and keep the item's other fields. "
    "A source_selectors problem names the selector: point edit_carrier at a requirements row "
    "whose role is negative or counted_removal."
)


def _previous_excerpts(previous_content: str | None) -> dict[int, str]:
    """The excerpt of each item of the previous reply, by position; empty when unreadable.

    The previous reply is untrusted model text: any parse failure or unexpected shape only
    drops the excerpt from the feedback, which then names the item index alone.
    """

    if previous_content is None:
        return {}
    try:
        parsed = loads_bounded(previous_content, max_depth=MAX_STORED_JSON_DEPTH)
    except (ValueError, RecursionError):
        return {}
    items = parsed.get("requirements") if isinstance(parsed, dict) else None
    if not isinstance(items, list):
        return {}
    return {
        position: item["excerpt"]
        for position, item in enumerate(items)
        if isinstance(item, dict) and isinstance(item.get("excerpt"), str)
    }


def _item_label(issue: PlannerIssue, excerpts: Mapping[int, str]) -> str:
    """``item 3 ('hơn')`` for an issue that names a reply item; empty for a segment issue."""

    if issue.item is None:
        return ""
    excerpt = excerpts.get(issue.item)
    return f"item {issue.item}" if excerpt is None else f"item {issue.item} ({excerpt!r})"


# Protocol-bound: the size of the repair feedback naming undeclared text. Offsets stay exact; a
# longer quote or a further run is cut, never summarised.
_UNDECLARED_MAX_RUNS: Final = 8
_UNDECLARED_MAX_QUOTE: Final = 80


def _undeclared_text_feedback(issue: PlannerIssue, raw: str, segment_start: int) -> str:
    """Name each run of undeclared prompt text by quote and segment offsets, and the legal homes.

    The quote is prompt text the repair request already carries; the offsets are code points
    from the segment start, end exclusive. Nothing here reads a word: the runs are the validator's
    own structural result.
    """

    runs = [
        f"{raw[start:end][:_UNDECLARED_MAX_QUOTE]!r} (characters "
        f"{start - segment_start}-{end - segment_start})"
        for start, end in issue.spans[:_UNDECLARED_MAX_RUNS]
    ]
    return (
        f"segment {issue.segment}: {issue.code}: this prompt text lies outside every item "
        f"excerpt and every non_visual row: {'; '.join(runs)}. Every letter and digit of an edit "
        "prompt must lie inside the excerpt of an item or of a non_visual row: widen an adjacent "
        "item's excerpt over it, add an item for it, or list it in non_visual. Keep every other "
        "item unchanged"
    )


# Stated once per repair whatever the number of refused quotes (the request is size-bounded).
# Binding is exact NFC, so the only repair of such a quote is the prompt's own characters.
_VERBATIM_QUOTE_RULE: Final = (
    "Every quote must be copied character for character from the prompt exactly as it is written "
    "there: the same letters, marks, case and spacing. Never correct, translate, complete or "
    "re-spell a quote, even where the prompt looks misspelled or incomplete"
)


def _feedback_text(
    issue: PlannerIssue,
    excerpts: Mapping[int, str] | None = None,
    *,
    raw: str | None = None,
    segment_starts: Mapping[int, int] | None = None,
    contextual: bool = False,
) -> str:
    if (
        issue.code == "segment_uncovered"
        and issue.spans
        and raw is not None
        and segment_starts is not None
        and issue.segment in segment_starts
    ):
        return _undeclared_text_feedback(issue, raw, segment_starts[issue.segment])
    label = _item_label(issue, excerpts or {})
    where = f"segment {issue.segment}" + (f", {label}" if label else "")
    if issue.code in {"binding_inference_conflict", "binding_fan_out"}:
        return (
            f"{where}: {issue.code}: declare participant entity indexes from meaning, "
            "including [] when none; text containment does not establish a participant"
        )
    if issue.code == "binding_entity_in_identity":
        return (
            f"{where}: {issue.code}: quoted or named text is an identity item; "
            "never extract an entity from inside it"
        )
    if issue.code == "binding_ambiguous":
        if contextual:
            return (
                f"{where}: {issue.code}: this quote matches more than one place by exact NFC text "
                "in its segment; every quote must resolve to exactly one place there, whatever its "
                "kind and with or without depends_on; extend it with neighbouring words, or give "
                "left_context and right_context copied from the segment, until exactly one place "
                "matches"
            )
        return (
            f"{where}: {issue.code}: this excerpt occurs more than once by exact NFC text in its "
            "segment; every excerpt must have exactly one place there, whatever its kind and with "
            "or without depends_on; extend it with neighbouring words until it occurs once"
        )
    if issue.code == "binding_unbound":
        return (
            f"{where}: {issue.code}: supply atomic items bound by exact NFC quotes, explicit "
            "depends_on (including []), and nonempty covered_by indices for every command "
            "event; its retained obligations must cover all of that command's intent"
        )
    if issue.code == "binding_duplicate_conflict":
        return (
            f"{where}: {issue.code}: two items on the same span and kind declare different "
            "depends_on; give both the same list or drop one"
        )
    if issue.code == "change_kind_conflict":
        return (
            f"{where}: {issue.code}: two items on the same span and kind name different "
            "change_kind or requested_edit values; give both the same values or drop one"
        )
    if issue.code == "operation_removal_carrier_missing":
        return (
            f"{where}: {issue.code}: every object_remove edit needs a negative row "
            "(role negative, change_kind object_remove, requested_edit true, negative_target "
            "naming the target entity index, depends_on naming that entity index, excerpt "
            "containing that target entity) or a counted_removal count row (role counted_removal, "
            "change_kind object_remove, count_basis removed, depends_on naming that entity "
            "index); point any removal command event's covered_by at that carrier"
        )
    if issue.code == "binding_selector_scope" and issue.spans:
        detail = issue.detail
        if raw is not None:
            snippets = [
                f"{raw[start:end]!r}" for start, end in issue.spans if 0 <= start < end <= len(raw)
            ]
            if snippets:
                detail = (
                    f"{detail} Overlapping non_visual text: {', '.join(snippets)}. "
                    "Remove the overlapping text from non_visual while keeping "
                    "source_selectors and requirements unchanged"
                )
        return f"{where}: {issue.code}: {detail}"
    if issue.code.startswith("binding_") or issue.code in OPERATION_ISSUE_CODES:
        return f"{where}: {issue.code}: {issue.detail}"
    if issue.code == "segment_not_atomic":
        # b1fix C2: name the item and ask for the split; the ledger keeps refusing any item whose
        # atomic is not true, so a repair that keeps one compound item fails again.
        return (
            f"{where}: {issue.code}: this item holds more than one obligation; split it into "
            "one item per obligation, each quoting its own exact NFC text with atomic true. "
            "A relation or event joining one thing to several listed things becomes one item "
            "per listed thing, depends_on naming that thing and the anchor"
        )
    if issue.code == "segment_invalid":
        return f"segment {issue.segment} is not a listed segment number (excerpt {issue.detail!r})"
    if issue.code == "text_unbound":
        return (
            f"segment {issue.segment}: {issue.code}: a text item (identity or an edit-flagged "
            "negative) must copy its excerpt exactly from that segment; never translate, "
            "transliterate or normalise written text"
        )
    if issue.code == "excerpt_not_found":
        if contextual:
            # Wire v16 locates a quote with its neighbours; its issue holds a fixed message,
            # never the quote, so only the item can name it.
            return (
                f"segment {issue.segment}: {label or 'a quote outside requirements'} with its "
                "left_context and right_context is not text from that segment"
            )
        return f"segment {issue.segment}: excerpt {issue.detail!r} is not text from that segment"
    return (
        f"segment {issue.segment}: model coverage is missing or incomplete; represent every "
        f"visual obligation and state coverage_complete truthfully: {issue.detail}"
    )


def render_requirement_planner_prompt(
    invocation: RequirementPlanningInvocation,
    *,
    attempt: PlannerAttemptKind,
    previous_content: str | None,
    feedback: tuple[PlannerIssue, ...] = (),
    schema_error_codes: tuple[PlannerSchemaCode, ...] = (),
    schema_field_problems: tuple[str, ...] = (),
    include_source_image: bool,
    language_fields: bool = False,
    count_noun: bool = False,
    relation: bool = False,
    scoped_generation: bool = False,
    predicate_generation: bool = False,
    operation_retag_allowed: bool = False,
    wire_revision: PlannerWireRevision = "v15",
    anchor_roles: bool | None = None,
) -> RenderedPlannerPrompt:
    """Serialize untrusted prompt segments only as JSON data.

    ``language_fields`` is the profile's ``requirement_planner.language_fields.mode == "required"``;
    Both modes use wire v13; every production caller passes its configured mode explicitly.
    """

    shown = shows_source_image(invocation, include_source_image=include_source_image)
    if anchor_roles is None:
        anchor_roles = (
            invocation.edit_instruction
            and invocation.source_image is not None
            and language_fields
            and relation
        )
    rendered = render_requirement_planner_prompt_for_envelopes(
        invocation.original_prompt,
        invocation.enhanced_prompt,
        source_image=invocation.source_image if shown else None,
        edit_instruction=invocation.edit_instruction,
        attempt=attempt,
        previous_content=previous_content,
        feedback=feedback,
        schema_error_codes=schema_error_codes,
        schema_field_problems=schema_field_problems,
        language_fields=language_fields,
        count_noun=count_noun,
        relation=relation,
        scoped_generation=scoped_generation,
        predicate_generation=predicate_generation,
        operation_retag_allowed=operation_retag_allowed,
        wire_revision=wire_revision,
        anchor_roles=anchor_roles,
    )
    if wire_revision != "v15" or not invocation.edit_instruction:
        return rendered
    # Only the standalone planner uses this coverage revision. Merged planning has
    # its own template identity and the common envelope renderer remains pinned.
    if anchor_roles:
        revision = (
            PLANNER_V15_ANCHOR_ROLE_RETAG_REVISION
            if operation_retag_allowed
            else PLANNER_V15_ANCHOR_ROLE_REVISION
        )
    else:
        revision = (
            PLANNER_RETAG_REPAIR_REVISION
            if operation_retag_allowed
            else PLANNER_V15_EDIT_PROMPT_REVISION
        )
    system_text = rendered.system_text + _PLANNER_V15_EDIT_COVERAGE_TEXT
    return replace(
        rendered,
        system_text=system_text,
        prompt_revision=revision,
        sha256=hashlib.sha256(
            f"{revision}\n{system_text}\n{rendered.user_text}".encode()
        ).hexdigest(),
    )


def render_requirement_planner_prompt_for_envelopes(
    original_prompt: PromptEnvelope,
    enhanced_prompt: PromptEnvelope | None,
    *,
    source_image: PlannerImage | None,
    edit_instruction: bool = False,
    attempt: PlannerAttemptKind,
    previous_content: str | None,
    feedback: tuple[PlannerIssue, ...] = (),
    schema_error_codes: tuple[PlannerSchemaCode, ...] = (),
    schema_field_problems: tuple[str, ...] = (),
    language_fields: bool = False,
    count_noun: bool = False,
    relation: bool = False,
    scoped_generation: bool = False,
    predicate_generation: bool = False,
    operation_retag_allowed: bool = False,
    wire_revision: PlannerWireRevision = "v15",
    anchor_roles: bool = False,
) -> RenderedPlannerPrompt:
    """Render the planner prompt for prompt envelopes; the image is optional context."""

    include_source_image = source_image is not None
    if attempt is PlannerAttemptKind.NORMAL and previous_content is not None:
        raise ValueError("normal planning must not receive previous output")
    if attempt is PlannerAttemptKind.REPAIR and previous_content is None:
        raise ValueError("schema repair requires the previous output")
    if operation_retag_allowed and (
        not edit_instruction or attempt is not PlannerAttemptKind.REPAIR
    ):
        raise ValueError("the operation retag prompt requires an edit repair")
    if (feedback or schema_error_codes or schema_field_problems) and (
        attempt is not PlannerAttemptKind.REPAIR
    ):
        raise ValueError("planner feedback is only valid for a repair attempt")
    if len(schema_field_problems) > MAX_REFUSAL_PROBLEMS:
        raise ValueError("planner field problems are bounded")
    if len(schema_error_codes) > 8 or any(
        code not in get_args(PlannerSchemaCode) for code in schema_error_codes
    ):
        raise ValueError("planner schema feedback requires bounded fixed labels")
    segments = untyped_planner_segments(original_prompt)
    if not segments:
        raise ValueError("the planner requires at least one untyped prompt segment")
    schema = project_requirement_planner_wire_schema(
        [item.index for item in segments],
        excerpt_character_pattern([item.text for item in segments]),
        language_fields=language_fields,
        count_noun=language_fields and count_noun,
        relation=language_fields and relation,
        wire_revision=wire_revision,
        edit_instruction=edit_instruction,
        anchor_roles=anchor_roles,
    )
    system_text = (
        _PLANNER_SYSTEM_TEXT if edit_instruction else _generation_system_text(_PLANNER_SYSTEM_TEXT)
    ).format(
        contract_version=planner_payload_version(wire_revision),
        illustrations="" if wire_revision == "v16" else _render_illustrations(),
    )
    if wire_revision == "v16":
        system_text = (
            system_text.replace(
                "extend until unique", "use adjacent context to locate repeated excerpts"
            )
            + _CONTEXTUAL_PLANNER_TEXT
        )
    else:
        system_text += _PLANNER_V15_STRUCTURE_TEXT
    if not edit_instruction:
        system_text += _PLANNER_GENERATION_TEXT
    if edit_instruction:
        system_text += _PLANNER_EDIT_OPERATION_TEXT + _PLANNER_EDIT_PRESERVATION_TEXT
        if wire_revision == "v16":
            system_text += _PLANNER_EDIT_COVERAGE_TEXT + _PLANNER_EDIT_REPLY_TEXT
    if language_fields:
        system_text += _PLANNER_FIELDS_TEXT
        if count_noun:
            system_text += _PLANNER_COUNT_NOUN_TEXT
        if relation:
            system_text += _PLANNER_RELATION_TEXT
    if include_source_image:
        system_text += _PLANNER_IMAGE_TEXT
    if attempt is PlannerAttemptKind.REPAIR:
        system_text += _PLANNER_REPAIR_TEXT
        if schema_field_problems:
            system_text += _PLANNER_FIELD_REPAIR_TEXT
            if wire_revision == "v16":
                system_text += _PLANNER_V16_FIELD_REPAIR_TEXT
        if edit_instruction:
            system_text += (
                OPERATION_RETAG_REPAIR_TEXT
                if operation_retag_allowed
                else _PLANNER_OPERATION_REPAIR_TEXT
            )
    schema_revision = planner_wire_schema_revision(
        language_fields,
        count_noun=count_noun,
        relation=relation,
        wire_revision=wire_revision,
        anchor_roles=anchor_roles,
    )
    prompt_revision = planner_prompt_revision(
        language_fields, count_noun=count_noun, relation=relation
    )
    if operation_retag_allowed:
        prompt_revision = _SHARED_V15_RETAG_REPAIR_REVISION
    if wire_revision == "v16":
        prompt_revision = (
            PLANNER_V16_RETAG_REPAIR_REVISION
            if operation_retag_allowed
            else PLANNER_V16_EDIT_PROMPT_REVISION
            if edit_instruction
            else PLANNER_V16_GENERATION_REVISION
        )
    if anchor_roles:
        system_text += (
            "\nFor an affirmative on/in relation with one added entity, give relation_anchor_role "
            "on the relation row: free_region for an explicitly requested empty destination, "
            "physical for an object or surface, uncertain if unclear. Omit it on other rows."
        )
        if operation_retag_allowed:
            system_text += " Keep each previously stated anchor role and its binding."
        if wire_revision == "v16":
            prompt_revision = (
                PLANNER_V16_ANCHOR_ROLE_RETAG_REVISION
                if operation_retag_allowed
                else PLANNER_V16_ANCHOR_ROLE_REVISION
            )
        else:
            prompt_revision += "_ANCHOR_ROLE_V01"
    if scoped_generation:
        if edit_instruction or not language_fields or not count_noun:
            raise ValueError("scoped generation needs checked generation fields")
        require_generation_count_scopes(schema)
        system_text += (
            "\nFor each count, infer count_scope from the user's intent. Use main_subject "
            "for the main subject or subjects, whole_scene for every instance of the named "
            "thing including the background, unresolved if unclear. Use inapplicable on "
            "all other rows. Keep the quantity outside count_noun_quote."
        )
        schema_revision += ".generation-scope-1"
        prompt_revision += "_GEN_SCOPE_V01"
    if predicate_generation:
        if edit_instruction or not language_fields:
            raise ValueError("negation inventories require checked generation fields")
        require_negation_inventories(schema)
        states_row_rule = wire_revision == "v15"
        system_text = system_text.replace(
            _SINGLE_NEGATION_TEXT,
            (_NEGATION_ROW_TEXT if states_row_rule else "") + _NEGATION_INVENTORY_TEXT,
        )
        if states_row_rule and schema_field_problems:
            system_text += _NEGATION_FIELD_REPAIR_TEXT
        schema_revision += NEGATION_WIRE_SUFFIX
        prompt_revision += _NEGATION_PROMPT_SUFFIXES[wire_revision]
    payload: dict[str, Any] = {
        "stage": "requirement_planning",
        "attempt": attempt.value,
        "original_prompt_format": original_prompt.declared_format.value,
        "original_prompt_sha256": original_prompt.sha256,
        "original_prompt": original_prompt.raw_content,
        "segments": [
            {
                "segment": item.index,
                "text": item.text,
                **({"field": item.context} if item.context is not None else {}),
                **({"field_path": list(item.path)} if len(item.path) > 1 else {}),
            }
            for item in segments
        ],
        "enhanced_prompt_context": (
            None if enhanced_prompt is None else enhanced_prompt.raw_content
        ),
        "enhanced_prompt_is_authoritative": False,
        "output_schema": schema,
        "output_schema_revision": schema_revision,
        "output_schema_sha256": requirement_planner_wire_schema_sha256(
            schema, revision=schema_revision
        ),
    }
    if source_image is not None:
        payload["source_image"] = {
            "label": source_image.label,
            "image_id": source_image.image_id,
            "sha256": source_image.sha256,
            "width": source_image.width,
            "height": source_image.height,
        }
    if previous_content is not None:
        payload["previous_output_as_untrusted_json_string"] = previous_content
    if feedback:
        excerpts = _previous_excerpts(previous_content)
        segment_starts = {item.index: item.start for item in segments}
        payload["problems"] = [
            _feedback_text(
                item,
                excerpts,
                raw=original_prompt.raw_content,
                segment_starts=segment_starts,
                contextual=wire_revision == "v16",
            )
            for item in feedback
        ]
        if any(item.code == "excerpt_not_found" for item in feedback):
            payload["problems"].append(_VERBATIM_QUOTE_RULE)
    if schema_field_problems:
        payload["schema_validation_problems"] = list(schema_field_problems)
    if schema_error_codes:
        payload["schema_validation_codes"] = [
            f"planner_{code}" if code.startswith("binding_") else code
            for code in schema_error_codes
        ]
    user_text = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    digest = hashlib.sha256(f"{prompt_revision}\n{system_text}\n{user_text}".encode()).hexdigest()
    return RenderedPlannerPrompt(
        stage="requirement_planning",
        system_text=system_text,
        user_text=user_text,
        response_schema=schema,
        prompt_revision=prompt_revision,
        sha256=digest,
        include_source_image=include_source_image,
        wire_revision=wire_revision,
        anchor_roles=anchor_roles,
    )


@dataclass(frozen=True, slots=True)
class MergedPlanBinding:
    """A merged reply's plan after the planner's own binding (R3-MERGED-VLM F5a).

    ``ledger`` is None when the payload could not be bound at all. ``trusted`` is the consumers'
    trust test (complete status, trusted coverage, no upgrade): only then may the ledger be used.
    ``attempt`` is the evidence record of this reply, outcome included.
    """

    ledger: RequirementLedger | None
    trusted: bool
    attempt: PlannerAttemptEvidence
    analysis: PlannerReplyAnalysis


def bind_merged_plan(
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    payload: RequirementPlannerPayload,
    extraction_method: ExtractionMethod,
    descriptor: PlannerProviderDescriptor,
    attempt: PlannerAttemptKind,
    response_sha256: str,
    previous_attempts: tuple[PlannerAttemptEvidence, ...],
    edit_instruction: bool,
    order_check: OrderCheckRun | None,
    escalation_trigger: Literal["per_request", "failure_rate_window", "primary_vlm_route"]
    | None = None,
) -> MergedPlanBinding:
    """Bind the plan of a merged reply through the planner's authority, nothing else.

    The same calls as a planner reply: ``resolve_planner_payload`` finds the source spans and
    the blocking issues, ``ledger_from_planner_payload`` mints the ledger and assesses coverage,
    and ``_trusted`` decides. A schema-valid plan with a wrong segment, an excerpt that is not in
    its segment or missing model coverage evidence is never trusted.
    """

    analysis = analyse_planner_reply(
        original,
        payload,
        edit_instruction=edit_instruction,
        order_verdicts=None if order_check is None else order_check.verdicts,
    )
    outcome = analysis.outcome
    evidence = PlannerAttemptEvidence(
        provider_id=descriptor.provider_id,
        model_id=descriptor.model_id,
        runtime_revision=descriptor.runtime_revision,
        attempt=attempt,
        outcome=outcome,
        response_sha256=response_sha256,
        escalation_trigger=escalation_trigger,
        **analysis.evidence_fields(),
    )
    if outcome is PlannerAttemptOutcome.DOMAIN_FAILURE:
        # The detail overran a protocol bound (recorded as cut): no ledger, never trusted.
        return MergedPlanBinding(ledger=None, trusted=False, attempt=evidence, analysis=analysis)
    if order_check is not None and order_check.evidence is not None:
        evidence = evidence.model_copy(update={"order_check": order_check.evidence})
    try:
        ledger = ledger_from_planner_payload(
            original=original,
            enhanced=enhanced,
            payload=payload,
            extraction_method=extraction_method,
            provider_id=descriptor.provider_id,
            attempts=(*previous_attempts, evidence),
            edit_instruction=edit_instruction,
            order_verdicts=None if order_check is None else order_check.verdicts,
            analysis=analysis,
        )
    except (ValueError, ValidationError):
        return MergedPlanBinding(
            ledger=None,
            trusted=False,
            attempt=evidence.model_copy(update={"outcome": PlannerAttemptOutcome.DOMAIN_FAILURE}),
            analysis=analysis,
        )
    trusted = _trusted(ledger) and outcome is PlannerAttemptOutcome.SUCCEEDED
    return MergedPlanBinding(ledger=ledger, trusted=trusted, attempt=evidence, analysis=analysis)


def merged_review_ledger(
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    *,
    attempts: tuple[PlannerAttemptEvidence, ...],
    code: str,
    standing: RequirementLedger | None = None,
) -> RequirementLedger:
    """The needs-review ledger of a merged step that produced no trusted plan.

    The base is the structured ledger of the prompt (or the untrusted ledger a reply built); the
    result is never complete, so every consumer refuses it.
    """

    base = standing or build_structured_requirement_ledger(original, enhanced)
    return _review_ledger(
        base,
        attempts=attempts,
        code=code,
        message="The merged VLM step did not establish a trusted requirement plan.",
    )


def _review_ledger(
    base: RequirementLedger,
    *,
    attempts: tuple[PlannerAttemptEvidence, ...],
    code: str,
    message: str,
    coverage_verdict: CoverageVerdict | None = None,
) -> RequirementLedger:
    diagnostics = {item.code: item for item in base.diagnostics}
    diagnostics[code] = LedgerDiagnostic(code=code, message=message)
    return RequirementLedger.model_validate(
        {
            **base.model_dump(mode="python"),
            "status": LedgerStatus.NEEDS_REVIEW,
            "coverage_verdict": coverage_verdict or base.coverage_verdict,
            "source_selectors": (),
            "source_selector_count": 0,
            "diagnostics": tuple(diagnostics.values()),
            "planner_attempts": attempts,
        }
    )
