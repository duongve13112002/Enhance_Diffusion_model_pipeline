"""Production composition between visual verification, Qwen, and the sync pipeline."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from threading import RLock
from typing import TYPE_CHECKING, Any, Literal, Protocol, Self, cast

from pydantic import (
    Field,
    JsonValue,
    ModelWrapValidatorHandler,
    StrictBool,
    ValidationInfo,
    field_validator,
    model_validator,
)

from image_correction.admitted_threads import OperationGroup, run_admitted_thread
from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_audit import inline_judgement
from image_correction.config import (
    GenerationPipelineSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    VerificationSettings,
)
from image_correction.contracts import FrozenJsonMapping, RegistryId, Sha256Digest
from image_correction.count_removal import CountBinding, count_bindings
from image_correction.editor_contracts import (
    EditorReferenceBinding,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImagePayload,
    ImageRole,
    RegionBinding,
)
from image_correction.editor_projection import attribute_edit_subject_ids, preservation_bindings
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.image_transfer import IMAGE_TRANSFER_CODES, ImageTransferLog
from image_correction.immutables import deep_thaw
from image_correction.language_fields import CountReading
from image_correction.named_edit_manifest import sha256
from image_correction.named_edit_verification import (
    EditCandidateBinding,
    bind_edit_candidate,
    current_edit_source,
    named_edit_visual_slot,
)
from image_correction.openai_edit_reference_media import (
    OPENAI_EDIT_REFERENCES_UNSUPPORTED,
    EditReferenceMediaError,
)
from image_correction.qwen_client import (
    InlineImageAttachment,
    ManagedQwenClientPool,
    OwnedRawResponse,
    QwenClient,
    QwenClientError,
    managed_qwen_client_pool_from_settings,
    qwen_client_from_settings,
)
from image_correction.requirement_ledger import negative_requirement_label
from image_correction.requirement_reconciliation import plan_inapplicable_requirement_ids
from image_correction.technical_verifier import (
    TechnicalOutcome,
    TechnicalVerificationReport,
    is_editor_placed_shape,
    is_source_reuse_shape,
)
from image_correction.user_supplied_references import is_user_supplied_binding
from image_correction.verification_contracts import VerificationModel, VerificationReport
from image_correction.verifier_attestation import (
    VERIFIER_NOT_LISTED_REASON,
    require_listed_verifier,
    verifier_may_attest,
)
from image_correction.visual_verifier import (
    VerificationCountReading,
    VerificationCountSource,
    VerificationPreservationInput,
    VerificationReference,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerificationUnverifiedError,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierError,
    VisualVerifierSettings,
)
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)
from image_correction.window_refusal import is_window_refusal

if TYPE_CHECKING:
    from image_correction.claude_escalation import ClaudeEscalationController
    from image_correction.openai_edit_reference_media import LiveEditReferenceMedia
    from image_correction.reviewed_authorizations import RegistryResolvedReview


class VisualCompositionError(RuntimeError):
    """A fixed composition failure that never includes provider payload data."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _ParsedVisualContext(VerificationModel):
    """Reviewed planner facts absent from the provider-neutral EditRequest."""

    plan_id: RegistryId
    plan_sha256: Sha256Digest
    prompt_revision: Literal["V06"] = "V06"
    original_prompt: str = Field(min_length=1, repr=False)
    original_prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    config_sha256: Sha256Digest
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    requirement_kinds: tuple[tuple[RegistryId, RequirementKind], ...]
    reviewed_requirement_kinds: tuple[tuple[RegistryId, RequirementKind], ...]
    inapplicable_requirement_ids: tuple[RegistryId, ...] = ()
    applicable_knowledge: FrozenJsonMapping = Field(default_factory=dict)
    reviewed: StrictBool
    frozen: StrictBool

    @field_validator("original_prompt")
    @classmethod
    def prompt_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reviewed visual prompt must not be blank")
        return value

    @model_validator(mode="after")
    def context_is_reviewed_and_hash_bound(self, info: ValidationInfo) -> Self:
        reviewed_plan = info.context
        if isinstance(reviewed_plan, tuple) and len(reviewed_plan) == 2:
            reviewed_plan = reviewed_plan[0]
        if not isinstance(reviewed_plan, ReviewedPlanReplay):
            raise ValueError("visual context requires the bound reviewed plan")
        provenance = reviewed_plan.provenance
        if (
            not provenance.reviewed
            or not provenance.frozen
            or canonical_plan_sha256(reviewed_plan.plan) != provenance.plan_sha256
        ):
            raise ValueError("reviewed plan hash or review state changed")
        if (
            self.plan_id != provenance.plan_id
            or self.plan_sha256 != provenance.plan_sha256
            or self.original_prompt_sha256 != provenance.prompt_sha256
            or self.source_sha256 != provenance.source_sha256
            or self.config_sha256 != provenance.config_sha256
            or self.planner_provider_id != provenance.planner_provider_id
            or self.planner_model_id != provenance.planner_model_id
            or self.prompt_revision != provenance.prompt_revision
        ):
            raise ValueError("visual context differs from bound reviewed plan")
        if not self.reviewed or not self.frozen:
            raise ValueError("visual context must be reviewed and frozen")
        if hashlib.sha256(self.original_prompt.encode("utf-8")).hexdigest() != (
            self.original_prompt_sha256
        ):
            raise ValueError("reviewed visual prompt hash changed")
        if len(self.inapplicable_requirement_ids) != len(set(self.inapplicable_requirement_ids)):
            raise ValueError("inapplicable visual requirement IDs must be unique")
        if len({item[0] for item in self.requirement_kinds}) != len(self.requirement_kinds):
            raise ValueError("visual requirement kind bindings must be unique")
        plan_kinds = tuple((item.id, item.kind) for item in reviewed_plan.plan.requirements)
        if self.requirement_kinds != plan_kinds or self.reviewed_requirement_kinds != plan_kinds:
            raise ValueError("visual requirement kinds differ from reviewed plan")
        plan_inapplicable = plan_inapplicable_requirement_ids(reviewed_plan.plan)
        if self.inapplicable_requirement_ids != plan_inapplicable:
            raise ValueError("visual applicability differs from reviewed plan")
        return self


class ReviewedVisualContext(_ParsedVisualContext):
    """Visual facts validated against registry-resolved review authority."""

    @model_validator(mode="wrap")
    @classmethod
    def require_registry_authority(
        cls, value: object, handler: ModelWrapValidatorHandler[Self], info: ValidationInfo
    ) -> Self:
        from image_correction.reviewed_authorizations import RegistryResolvedReview

        if not isinstance(info.context, tuple) or len(info.context) != 2:
            raise ValueError("visual context requires the bound reviewed plan and review authority")
        reviewed_plan, authority = info.context
        if not isinstance(authority, RegistryResolvedReview):
            raise ValueError("visual context requires registry-resolved review authority")
        if not isinstance(reviewed_plan, ReviewedPlanReplay):
            raise ValueError("visual context requires the bound reviewed plan")
        if reviewed_plan.provenance.plan_sha256 != authority.audit_plan_sha256:
            raise ValueError("reviewed plan differs from review authority binding")
        return handler(value)

    @classmethod
    def from_reviewed_plan(
        cls,
        reviewed_plan: ReviewedPlanReplay,
        *,
        authority: RegistryResolvedReview,
        original_prompt: str,
        applicable_knowledge: FrozenJsonMapping | None = None,
    ) -> ReviewedVisualContext:
        """Derive visual context only from an imported reviewed-plan identity."""

        if not isinstance(reviewed_plan, ReviewedPlanReplay):
            raise TypeError("reviewed_plan must be an imported ReviewedPlanReplay")
        provenance = reviewed_plan.provenance
        return cls.model_validate(
            {
                "plan_id": provenance.plan_id,
                "plan_sha256": provenance.plan_sha256,
                "prompt_revision": provenance.prompt_revision,
                "original_prompt": original_prompt,
                "original_prompt_sha256": provenance.prompt_sha256,
                "source_sha256": provenance.source_sha256,
                "config_sha256": provenance.config_sha256,
                "planner_provider_id": provenance.planner_provider_id,
                "planner_model_id": provenance.planner_model_id,
                "requirement_kinds": tuple(
                    (item.id, item.kind) for item in reviewed_plan.plan.requirements
                ),
                "reviewed_requirement_kinds": tuple(
                    (item.id, item.kind) for item in reviewed_plan.plan.requirements
                ),
                "inapplicable_requirement_ids": plan_inapplicable_requirement_ids(
                    reviewed_plan.plan
                ),
                "applicable_knowledge": (
                    deep_thaw(applicable_knowledge) if applicable_knowledge is not None else {}
                ),
                "reviewed": provenance.reviewed,
                "frozen": provenance.frozen,
            },
            context=(reviewed_plan, authority),
        )


@dataclass(frozen=True, slots=True, repr=False)
class VisualRawEvidence:
    """One private raw completion bound to the exact visual prompt and image manifest."""

    request_id: str
    prompt_sha256: str
    image_manifest_sha256: str
    response: OwnedRawResponse = field(repr=False)

    def __post_init__(self) -> None:
        if (
            self.response.owner_run_id != self.request_id
            or self.response.stage != "verify"
            or hashlib.sha256(self.response.content.encode("utf-8")).hexdigest()
            != self.response.sha256
        ):
            raise ValueError("visual raw evidence ownership or hash is invalid")

    def __repr__(self) -> str:
        return (
            "VisualRawEvidence("
            f"request_id={self.request_id!r}, prompt_sha256={self.prompt_sha256!r}, "
            f"image_manifest_sha256={self.image_manifest_sha256!r}, response=<redacted>)"
        )


class VisualEvidenceStore:
    """Thread-safe one-attempt evidence ownership without logging raw content."""

    def __init__(self) -> None:
        self._records: dict[str, VisualRawEvidence] = {}
        self._lock = RLock()

    def register(self, evidence: VisualRawEvidence) -> None:
        with self._lock:
            if evidence.request_id in self._records:
                raise VisualCompositionError(
                    "duplicate_visual_attempt",
                    "Visual verification already retained an attempt for this request.",
                )
            self._records[evidence.request_id] = evidence

    def for_request(self, request_id: str) -> VisualRawEvidence | None:
        with self._lock:
            return self._records.get(request_id)


ClientContextFactory = Callable[[], AbstractContextManager[QwenClient]]


class QwenVisualVerifierTransport:
    """Map one VisualVerifierCall to one selected Qwen client completion."""

    def __init__(
        self,
        *,
        client_context: ClientContextFactory,
        expected_model_id: str,
        evidence_store: VisualEvidenceStore | None = None,
        owned_clients: ManagedQwenClientPool | None = None,
    ) -> None:
        if not callable(client_context) or not expected_model_id:
            raise ValueError("Qwen visual transport configuration is invalid")
        self._client_context = client_context
        self._expected_model_id = expected_model_id
        self._evidence = evidence_store or VisualEvidenceStore()
        self._transfers = ImageTransferLog()
        self._owned_clients = owned_clients
        self._closed = False
        self._lock = RLock()
        self._operations = OperationGroup()

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence

    @property
    def image_transfers(self) -> ImageTransferLog:
        """What each completed call sent per image, by owner (request) id."""

        return self._transfers

    async def __call__(self, call: VisualVerifierCall) -> object:
        with self._lock:
            if self._closed:
                raise VisualCompositionError(
                    "visual_transport_closed", "Visual verification transport is closed."
                )
        if call.model_id != self._expected_model_id or call.evidence_source != "local_live":
            raise VisualCompositionError(
                "visual_model_mismatch", "Visual verification model identity changed."
            )
        # One admission covers the call; cancelling the awaiting task, a lapsed
        # timeout or close() revokes it before the worker can release automatic bytes.
        with self._operations.operation():
            return await run_admitted_thread(self._execute, call)

    def _execute(self, call: VisualVerifierCall) -> str:
        attachments = tuple(
            InlineImageAttachment(
                label=image.label,
                image_id=image.image_id,
                sha256=image.sha256,
                media_type=image.media_type,
                width=image.width,
                height=image.height,
                data=image.content,
            )
            for image in call.images
        )
        try:
            with self._client_context() as client:
                timeout = (
                    None
                    if call.deadline_monotonic is None
                    else call.deadline_monotonic - time.monotonic()
                )
                if timeout is not None and timeout <= 0:
                    raise TimeoutError("Qwen visual deadline expired before dispatch")
                raw = client.request_inline_completion(
                    system_text=call.system_text,
                    user_text=call.user_text,
                    images=attachments,
                    owner_run_id=call.request_id,
                    stage="verify",
                    response_schema=call.response_schema,
                    **({"timeout_seconds": timeout} if timeout is not None else {}),
                )
        except QwenClientError as error:
            for response in error.raw_responses:
                self._record(call, response)
            if error.code == "deadline_exceeded":
                raise TimeoutError("Qwen visual verification timed out") from error
            if error.code in IMAGE_TRANSFER_CODES:
                # The closed refusal of an image that cannot be fitted: kept as it is so the
                # verifier reports it as an input property, never as an outage.
                raise
            raise VisualCompositionError(
                "visual_qwen_failed", "Qwen visual verification failed."
            ) from error
        self._record(call, raw)
        self._transfers.add(call.request_id, "visual_verification", raw.image_transfers)
        return raw.content

    def complete_inline(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]:
        """One R3-A3 identity judgement through this route's selected Qwen client.

        Returns the raw content and its digest; the caller parses it strictly and
        treats any failure as an unknown identity. A failure that still received reply
        text raises ``JudgeReplyError`` so the reply is kept as evidence (T9).
        """

        with self._lock:
            if self._closed:
                raise VisualCompositionError(
                    "visual_transport_closed", "Visual verification transport is closed."
                )
        with self._operations.operation():
            return inline_judgement(
                self._client_context,
                stage="verify",
                system_text=system_text,
                user_text=user_text,
                images=images,
                owner_run_id=owner_run_id,
                response_schema=response_schema,
                deadline_monotonic=deadline_monotonic,
                on_transfers=lambda records: self._transfers.add(
                    owner_run_id, "identity_judgement", records
                ),
            )

    def _record(self, call: VisualVerifierCall, response: OwnedRawResponse) -> None:
        self._evidence.register(
            VisualRawEvidence(
                request_id=call.request_id,
                prompt_sha256=call.prompt_sha256,
                image_manifest_sha256=call.image_manifest_sha256,
                response=response,
            )
        )

    def close(self) -> None:
        # Revoke release admission for every in-flight call before any drain or stop.
        self._operations.begin_close()
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self._owned_clients is not None:
            self._owned_clients.stop()


class VisualProviderTransport(Protocol):
    @property
    def evidence_store(self) -> VisualEvidenceStore: ...

    async def __call__(self, call: VisualVerifierCall) -> object: ...

    def close(self) -> None: ...

    def complete_inline(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]: ...


class PipelineVisualVerifier:
    """Synchronous CorrectionPipeline adapter for a reviewed visual context."""

    def __init__(
        self,
        *,
        context: ReviewedVisualContext,
        reviewed_plan: ReviewedPlanReplay,
        authority: RegistryResolvedReview,
        verifier: VisualVerifier,
        transport: VisualProviderTransport,
        provider_attests: bool,
        allow_cloud: bool = False,
        count_source_references: Mapping[str, int] | None = None,
        not_applicable_kinds: frozenset[str] = frozenset(),
        count_readings: Mapping[str, CountReading] | None = None,
        named_edit_runtime: ResolvedRuntimeSettings | None = None,
        openai_edit_references: LiveEditReferenceMedia | None = None,
    ) -> None:
        # T-LANG-MODEL-FIRST G2: the ledger's checked counts; None keeps the word grammar.
        self._count_readings = count_readings
        # Decisions 457, 537: whether the profile's ``verification.attesting_providers`` lists the
        # verifier's provider. Required with no default, so an omitted flag can never attest.
        if type(provider_attests) is not bool:
            raise TypeError("provider_attests must be a bool")
        self._provider_attests = provider_attests
        # Decision 304 method B: the stored SAM count of each relative COUNT, validated
        # against the request's rows when the request is built.
        self._count_sources = tuple(
            VerificationCountSource(requirement_id=requirement_id, count=count)
            for requirement_id, count in sorted((count_source_references or {}).items())
        )
        # T-PLACE-NA: the profile's ledger kinds on which the reply may answer not_applicable.
        self._not_applicable_kinds = frozenset(not_applicable_kinds)
        self._context = context
        self._reviewed_plan = reviewed_plan
        self._authority = authority
        self._verifier = verifier
        self._transport = transport
        self._allow_cloud = allow_cloud is True
        self._named_edit_runtime = named_edit_runtime
        self._openai_edit_references = openai_edit_references

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._transport.evidence_store

    def verification_slot_refusal(self) -> str | None:
        """Read-only, before the edit runs (edf1008): the closed code when the cloud verifier
        could not be admitted for this job, so the editor never runs without a verifier slot.

        A local verifier books nothing and returns ``None``; a transport without the check keeps
        its reservation-time refusal.
        """

        if self._named_edit_runtime is not None:
            if self._named_edit_runtime.settings.verification.provider_id != PROVIDER_CLAUDE:
                return self._transport_refusal()
            from image_correction.named_edit_verification import edit_verification_slot_refusal

            return edit_verification_slot_refusal(self._named_edit_runtime)
        return self._transport_refusal()

    def _transport_refusal(self) -> str | None:
        check = getattr(self._transport, "verification_slot_refusal", None)
        if check is None:
            return None
        refusal = check()
        return None if refusal is None else str(refusal)

    def __call__(
        self,
        request: EditRequest,
        result: EditorResult,
        technical: TechnicalVerificationReport,
        *,
        final_candidate: ImagePayload | None = None,
        pending_requirement_ids: frozenset[str] = frozenset(),
        verification_suffix: str = "",
        verification_reference_inputs: tuple[EditorReferenceBinding, ...] | None = None,
        verification_region_inputs: tuple[RegionBinding, ...] | None = None,
        deadline_monotonic: float | None = None,
        withheld_requirement_ids: tuple[str, ...] = (),
        withheld_preservation_ids: tuple[str, ...] = (),
        placer_not_applicable_ids: frozenset[str] = frozenset(),
    ) -> VerificationReport:
        if getattr(self._verifier, "provider_id", None) == PROVIDER_OPENAI:
            if self._openai_edit_references is None:
                if request.references or verification_reference_inputs:
                    raise VisualVerificationUnverifiedError(OPENAI_EDIT_REFERENCES_UNSUPPORTED)
            else:
                if (
                    verification_suffix
                    or verification_reference_inputs is not None
                    or verification_region_inputs is not None
                    or pending_requirement_ids
                ):
                    raise VisualVerificationUnverifiedError(OPENAI_EDIT_REFERENCES_UNSUPPORTED)
                try:
                    self._openai_edit_references.media.require_editor_references(request.references)
                except EditReferenceMediaError as refused:
                    raise VisualVerificationUnverifiedError(refused.code) from None
        verification_request = build_visual_verification_request(
            self._context,
            request,
            result,
            technical,
            reviewed_plan=self._reviewed_plan,
            authority=self._authority,
            final_candidate=final_candidate,
            allow_cloud=self._allow_cloud,
            withheld_requirement_ids=withheld_requirement_ids,
            withheld_preservation_ids=withheld_preservation_ids,
            count_readings=self._count_readings,
        )
        updates: dict[str, Any] = {}
        if pending_requirement_ids:
            updates["requirements"] = tuple(
                item.model_copy(update={"applicable": False})
                if item.requirement_id in pending_requirement_ids
                else item
                for item in verification_request.requirements
            )
        if placer_not_applicable_ids:
            updates["requirements"] = self._open_rows(
                updates.get("requirements", verification_request.requirements),
                placer_not_applicable_ids,
                pending_requirement_ids,
            )
        if verification_suffix:
            updates["request_id"] = f"{verification_request.request_id}.{verification_suffix}"
        if verification_reference_inputs is not None:
            updates["references"] = tuple(
                VerificationReference(
                    reference_id=item.reference_id,
                    image=item.image,
                    role_description=_reference_role(item),
                    requirement_ids=item.requirement_ids,
                    preservation_ids=(),
                )
                for item in verification_reference_inputs
            )
        if verification_region_inputs is not None:
            updates["region_scope_summary"] = {
                region.region_id: {
                    "support_kind": region.support_kind.value,
                    "description": region.description,
                    "requirement_ids": list(region.requirement_ids),
                    "edit_ids": list(region.edit_ids),
                }
                for region in verification_region_inputs
            }
        if self._count_sources:
            updates["count_source_references"] = self._count_sources
        if updates:
            fields = {
                name: getattr(verification_request, name)
                for name in VisualVerificationRequest.model_fields
            }
            fields["applicable_knowledge"] = deep_thaw(verification_request.applicable_knowledge)
            if "region_scope_summary" not in updates:
                fields["region_scope_summary"] = deep_thaw(
                    verification_request.region_scope_summary
                )
            verification_request = VisualVerificationRequest(**(fields | updates))
        binding = None
        if self._named_edit_runtime is not None:
            source = current_edit_source()
            if (
                source is None
                or source.job.arm != "flux"
                or pending_requirement_ids
                or source.job.source_sha256 != sha256(verification_request.source.data)
                or source.job.prompt_sha256 != sha256(verification_request.original_prompt.encode())
            ):
                raise VisualVerificationUnverifiedError("named_edit_candidate_refused")
            binding = EditCandidateBinding(
                source,
                verification_request.candidate.descriptor.sha256,
                self._context.plan_sha256,
                named_edit_visual_slot(verification_suffix),
            )
            if not verification_suffix:
                from image_correction.codex_edit_verification import freeze_flux_plan

                freeze_flux_plan(
                    self._named_edit_runtime,
                    source,
                    verification_request,
                    plan_sha256=self._context.plan_sha256,
                )
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            with bind_edit_candidate(binding):
                return asyncio.run(self._verify(verification_request, deadline_monotonic))
        raise VisualCompositionError(
            "visual_sync_event_loop_active",
            "Synchronous visual verification must run in the pipeline worker thread.",
        )

    def _open_rows(
        self,
        rows: tuple[VerificationRequirementInput, ...],
        open_ids: frozenset[str],
        pending: frozenset[str],
    ) -> tuple[VerificationRequirementInput, ...]:
        """Apply the frozen open rows and the uniform ``not_applicable`` offer to the rows.

        A flagged row is asked like any other (applicable) and may be answered
        ``not_applicable``; the offer goes to every applicable plain row whose ledger kind the
        profile lists, flagged or not, so the reply cannot tell which rows the placer left
        open. A row pending a reference (not asked yet) is never opened.
        """

        if not open_ids <= {item.requirement_id for item in rows}:
            raise VisualCompositionError(
                "visual_input_binding_mismatch",
                "Placer-not_applicable rows name an unknown requirement.",
            )
        result = []
        for item in rows:
            flag = item.requirement_id in open_ids and item.requirement_id not in pending
            applicable = item.applicable or flag
            offer = (
                applicable
                and item.kind.value in self._not_applicable_kinds
                and item.kind not in (RequirementKind.NEGATIVE, RequirementKind.COUNT)
                and not item.count_source
            )
            result.append(
                VerificationRequirementInput.model_validate(
                    item.model_dump()
                    | {
                        "applicable": applicable,
                        "placer_not_applicable": flag,
                        "offer_not_applicable": offer,
                    }
                )
            )
        return tuple(result)

    async def _verify(
        self, request: VisualVerificationRequest, deadline_monotonic: float | None
    ) -> VerificationReport:
        if not self._provider_attests:
            # Before any call: a provider the profile does not list attests nothing, so the edit
            # stays unverified and no other verifier answers in its place (decision 537).
            raise VisualVerificationUnverifiedError(VERIFIER_NOT_LISTED_REASON)
        deadline = {} if deadline_monotonic is None else {"deadline_monotonic": deadline_monotonic}
        # Decision 1011: the one bound verifier; a failure is the result's, never another model's.
        try:
            return await self._verifier.verify_live(request, **deadline)
        except VisualVerifierError as refused:
            if (
                self._named_edit_runtime is not None
                or getattr(self._verifier, "provider_id", None) == PROVIDER_OPENAI
            ):
                raise VisualVerificationUnverifiedError(refused.reason or refused.code) from None
            # A window that did not admit the call leaves the result unverified; the codes
            # are the closed ones only a window-bound transport raises (decisions 526, 527),
            # for whichever provider owns the window.
            if is_window_refusal(refused.code, refused.reason):
                raise VisualVerificationUnverifiedError(cast("str", refused.reason)) from None
            raise

    def complete_inline(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]:
        """Delegate an R3-A3 identity judgement to the verification transport."""

        if not self._provider_attests:
            raise ValueError("the profile does not list the verification provider as an attester")
        return self._transport.complete_inline(
            system_text=system_text,
            user_text=user_text,
            images=images,
            owner_run_id=owner_run_id,
            response_schema=response_schema,
            **(
                {"deadline_monotonic": deadline_monotonic} if deadline_monotonic is not None else {}
            ),
        )

    def close(self) -> None:
        self._transport.close()


def build_visual_verification_request(
    context: ReviewedVisualContext,
    request: EditRequest,
    result: EditorResult,
    technical: TechnicalVerificationReport,
    *,
    reviewed_plan: ReviewedPlanReplay,
    authority: RegistryResolvedReview,
    final_candidate: ImagePayload | None = None,
    allow_cloud: bool = False,
    withheld_requirement_ids: tuple[str, ...] = (),
    withheld_preservation_ids: tuple[str, ...] = (),
    count_readings: Mapping[str, CountReading] | None = None,
) -> VisualVerificationRequest:
    """Build exact verification inputs without adding planning or transfer permissions.

    ``count_readings`` (T-LANG-MODEL-FIRST G2) are the ledger's checked counts by requirement id
    (``language_fields.ledger_count_readings``); ``None`` is a ledger without them, which keeps
    the word grammar until the cutover removes it.

    ``final_candidate`` is a deterministic composite final built from ``result``'s raw
    candidate; the verifier then judges that final, whose digest the technical report binds.

    The pipeline supplies the frozen requirement and preservation IDs omitted from the editor
    projection. Their rows come from the bound reviewed plan.
    """

    if not isinstance(context, ReviewedVisualContext):
        raise TypeError("context must be ReviewedVisualContext")
    if not isinstance(reviewed_plan, ReviewedPlanReplay):
        raise TypeError("reviewed_plan must be the bound ReviewedPlanReplay")
    try:
        ReviewedVisualContext.model_validate(
            context.model_dump(mode="python")
            | {"applicable_knowledge": deep_thaw(context.applicable_knowledge)},
            context=(reviewed_plan, authority),
        )
    except ValueError as error:
        mismatch_code = (
            "visual_requirement_kind_mismatch"
            if "requirement kinds" in str(error)
            else "visual_input_binding_mismatch"
        )
        raise VisualCompositionError(
            mismatch_code, "Visual context differs from the bound reviewed plan."
        ) from error
    if not isinstance(request, EditRequest) or not isinstance(result, EditorResult):
        raise TypeError("visual composition requires editor request and result contracts")
    if not isinstance(technical, TechnicalVerificationReport):
        raise TypeError("technical must be a TechnicalVerificationReport")
    if final_candidate is not None and (
        not isinstance(final_candidate, ImagePayload)
        or final_candidate.descriptor.role is not ImageRole.CANDIDATE
        or result.candidate is None
    ):
        raise VisualCompositionError(
            "visual_input_binding_mismatch",
            "A processed final requires a completed raw candidate and the candidate role.",
        )
    candidate = result.candidate if final_candidate is None else final_candidate
    if (
        context.plan_id != request.plan_id
        or context.plan_sha256 != request.plan_sha256
        or context.prompt_revision != request.prompt_revision
        or context.source_sha256 != request.source.descriptor.sha256
        or result.request_id != request.request_id
        or result.capability_id != request.capabilities.capability_id
        or result.status is not EditorResultStatus.COMPLETED
        or candidate is None
        or (
            technical.outcome is not TechnicalOutcome.PASSED
            and not is_editor_placed_shape(technical)
            and not (final_candidate is not None and is_source_reuse_shape(technical))
        )
        or technical.source_sha256 != request.source.descriptor.sha256
        or technical.candidate_sha256 != candidate.descriptor.sha256
    ):
        raise VisualCompositionError(
            "visual_input_binding_mismatch",
            "Visual verification inputs do not share one reviewed execution identity.",
        )
    known_requirement_ids = {item.requirement_id for item in request.requirements} | set(
        withheld_requirement_ids
    )
    if not set(context.inapplicable_requirement_ids).issubset(known_requirement_ids):
        raise VisualCompositionError(
            "visual_input_binding_mismatch",
            "Reviewed applicability names an unknown requirement.",
        )
    references = tuple(
        VerificationReference(
            reference_id=reference.reference_id,
            image=reference.image,
            role_description=_reference_role(reference),
            requirement_ids=reference.requirement_ids,
            # Edit co-occurrence is not authority for a reference-to-preservation
            # relation; a future reviewed contract must add that edge explicitly.
            preservation_ids=(),
        )
        for reference in request.references
    )
    region_scope: dict[str, JsonValue] = {
        region.region_id: {
            "support_kind": region.support_kind.value,
            "description": region.description,
            "requirement_ids": list(region.requirement_ids),
            "edit_ids": list(region.edit_ids),
        }
        for region in request.regions
    }
    kinds = dict(context.requirement_kinds)
    if context.requirement_kinds != context.reviewed_requirement_kinds:
        raise VisualCompositionError(
            "visual_requirement_kind_mismatch",
            "Visual requirement kinds differ from the reviewed plan.",
        )
    plan_by_id = {item.id: item for item in reviewed_plan.plan.requirements}
    plan_texts = {identifier: item.text for identifier, item in plan_by_id.items()}
    in_request = {item.requirement_id for item in request.requirements}
    withheld = tuple(withheld_requirement_ids)
    if (
        len(set(withheld)) != len(withheld)
        or not set(withheld) <= set(plan_texts)
        or set(withheld) & in_request
    ):
        raise VisualCompositionError(
            "visual_requirement_kind_mismatch",
            "Withheld requirements must be reviewed ones the editor request omits.",
        )
    if set(kinds) != in_request | set(withheld):
        raise VisualCompositionError(
            "visual_requirement_kind_mismatch",
            "Reviewed requirement kinds do not match editor bindings.",
        )
    # Withheld rows follow the request's, and every reviewed requirement is mandatory.
    active_edit_ids = {item.edit_id for item in request.edits}
    attribute_subjects = attribute_edit_subject_ids(
        reviewed_plan.plan,
        tuple(edit for edit in reviewed_plan.plan.edits if edit.id in active_edit_ids),
    )
    rows = (
        *(
            (
                item.requirement_id,
                plan_texts[item.requirement_id]
                if item.requirement_id in attribute_subjects
                else item.text,
                item.mandatory,
            )
            for item in request.requirements
        ),
        *((value, plan_texts[value], True) for value in withheld),
    )
    preservation = request.preservation
    if withheld_preservation_ids:
        plan_goals, _ = preservation_bindings(reviewed_plan.plan.edits)
        goal_by_id = {item.preservation_id: item for item in plan_goals}
        withheld_goals = set(withheld_preservation_ids)
        if (
            len(withheld_goals) != len(withheld_preservation_ids)
            or not withheld_goals <= goal_by_id.keys()
            or any(item.preservation_id in withheld_goals for item in preservation)
        ):
            raise VisualCompositionError(
                "visual_input_binding_mismatch",
                "Withheld preservation must name distinct reviewed goals omitted by the editor.",
            )
        preservation += tuple(goal_by_id[value] for value in withheld_preservation_ids)
    # I3 and decision 302c: the count binding comes from the bound plan's ids, never from the
    # requirement text; a requirement whose text differs from the plan's stays unbound.
    bindings = count_bindings(reviewed_plan.plan, count_readings)
    return VisualVerificationRequest(
        request_id=request.request_id,
        original_prompt=context.original_prompt,
        allow_cloud=allow_cloud,
        requirements=tuple(
            VerificationRequirementInput(
                requirement_id=requirement_id,
                kind=kinds[requirement_id],
                text=(
                    negative_requirement_label(
                        text,
                        plan_by_id[requirement_id].negative_target,
                        plan_by_id[requirement_id].depends_on,
                        plan_texts,
                        compare_source=True,
                    )
                    if plan_by_id[requirement_id].negative_target is not None
                    else text
                ),
                mandatory=mandatory,
                applicable=requirement_id not in context.inapplicable_requirement_ids,
                predicate_participants=(
                    plan_by_id[requirement_id].depends_on
                    if plan_by_id[requirement_id].negative_target == "predicate"
                    and requirement_id not in context.inapplicable_requirement_ids
                    else ()
                ),
                **_count_fields(bindings, plan_texts, requirement_id, text),
            )
            for requirement_id, text, mandatory in rows
        ),
        preservation_goals=tuple(
            VerificationPreservationInput(
                preservation_id=item.preservation_id,
                text=item.text,
                mandatory=item.mandatory,
            )
            for item in preservation
        ),
        applicable_knowledge=deep_thaw(context.applicable_knowledge),
        region_scope_summary=region_scope,
        source=request.source,
        candidate=candidate,
        references=references,
        planner_provider_id=context.planner_provider_id,
        planner_model_id=context.planner_model_id,
    )


def _count_fields(
    bindings: Mapping[str, CountBinding],
    plan_texts: Mapping[str, str],
    requirement_id: str,
    text: str,
) -> dict[str, Any]:
    """The count fields of one verification row: bound only through the plan (I3)."""

    binding = bindings.get(requirement_id)
    if binding is None or plan_texts.get(requirement_id) != text:
        return {}
    reading = binding.reading
    return {
        "count_text": text,
        "count_entities": binding.entities,
        "count_source": binding.source,
        # Decision 306a: a merged removal's member only.
        **({} if binding.merged_change is None else {"count_merged_change": binding.merged_change}),
        # T-LANG-MODEL-FIRST G2: the ledger's checked reading, bound by position; a row without
        # one is read as unverifiable by the verifier, never from its words.
        **({"count_fields": True} if binding.fields else {}),
        **(
            {}
            if reading is None
            else {
                "count_reading": VerificationCountReading(
                    basis=reading.basis,  # type: ignore[arg-type]  # checked upstream
                    value=reading.value,
                    value_high=reading.value_high,
                    unit=reading.unit,  # type: ignore[arg-type]
                    digit_bound=reading.digit_bound,
                    noun_quote=reading.noun,
                )
            }
        ),
    }


def _watermark_check_from_settings(settings: RuntimeSettings) -> Literal["off", "vlm_prompt"]:
    """Read candidate leak watermark mode from runtime settings or narrow test doubles."""

    gp: GenerationPipelineSettings | None = getattr(settings, "generation_pipeline", None)
    return "off" if gp is None else gp.acceptance.candidate_leak_check.watermark_check


def visual_verifier_settings_from_runtime(
    settings: RuntimeSettings,
    *,
    protocol: Literal["observation_first_v1", "full_payload_v06"] | None = None,
    arm_window: bool = False,
    selection: VerificationSettings | None = None,
    verifier_role: Literal["edit_verifier", "generation_verifier"] = "edit_verifier",
) -> VisualVerifierSettings:
    """Build the verifier settings from ``verification.*`` and the selected provider's budgets.

    Provider, model, protocol and timeout come only from the verification selection; the
    provider section supplies byte and image budgets. ``protocol`` is for a caller bound to
    one prompt contract (reviewed V06 replay); it never changes provider or model.
    ``arm_window`` is the edit verifier booked inside the primary arm's window (decision 527):
    it needs no ``claude.roles.verification`` role, the window's own grant was checked by the
    transport composition.
    """

    selection = settings.verification if selection is None else selection
    backend_max_images = _verifier_backend_max_images(settings, verifier_role, selection)
    selected_protocol = selection.protocol if protocol is None else protocol
    capture_directory, capture_max_bytes = _failure_capture_fields(selection)
    watermark_check = _watermark_check_from_settings(settings)
    if selection.provider_id == PROVIDER_OPENAI:
        require_listed_verifier(PROVIDER_OPENAI, selection.attesting_providers)
        return VisualVerifierSettings(
            independence_scope=selection.independence_scope,
            verifier_provider_id=PROVIDER_OPENAI,
            verifier_model_id=selection.model_id,
            protocol=selected_protocol,
            timeout_seconds=selection.timeout_seconds,
            max_response_bytes=selection.max_response_bytes,
            max_prompt_bytes=selection.max_prompt_bytes,
            max_images=selection.max_images,
            backend_max_images=backend_max_images,
            transport_error_retries=selection.transport_error_retries,
            failure_capture_directory=capture_directory,
            failure_capture_max_bytes=capture_max_bytes,
            watermark_check=watermark_check,
        )
    if selection.provider_id == PROVIDER_CLAUDE:
        claude = settings.claude
        if (
            claude is None
            or not claude.enabled
            or not (arm_window or claude.roles.verification.enabled)
        ):
            raise ValueError("Claude verification is not enabled by the runtime profile")
        from image_correction.claude_runtime import verified_claude_runtime_revision

        return VisualVerifierSettings(
            independence_scope=selection.independence_scope,
            verifier_provider_id=PROVIDER_CLAUDE,
            verifier_model_id=selection.model_id,
            verifier_runtime_revision=verified_claude_runtime_revision(),
            protocol=selected_protocol,
            timeout_seconds=selection.timeout_seconds,
            max_response_bytes=selection.max_response_bytes,
            max_prompt_bytes=selection.max_prompt_bytes,
            max_images=selection.max_images,
            backend_max_images=backend_max_images,
            transport_error_retries=selection.transport_error_retries,
            failure_capture_directory=capture_directory,
            failure_capture_max_bytes=capture_max_bytes,
            watermark_check=watermark_check,
        )
    if selection.provider_id == PROVIDER_LOCAL:
        settings.require_vision()
        return VisualVerifierSettings(
            independence_scope=selection.independence_scope,
            verifier_provider_id=PROVIDER_LOCAL,
            verifier_model_id=selection.model_id,
            protocol=selected_protocol,
            timeout_seconds=selection.timeout_seconds,
            max_response_bytes=selection.max_response_bytes,
            max_prompt_bytes=selection.max_prompt_bytes,
            max_images=selection.max_images,
            backend_max_images=backend_max_images,
            transport_error_retries=selection.transport_error_retries,
            failure_capture_directory=capture_directory,
            failure_capture_max_bytes=capture_max_bytes,
            watermark_check=watermark_check,
        )
    if selection.provider_id == PROVIDER_GEMINI:
        block = settings.gemini_vlm
        if (
            block is None
            or not block.enabled
            or block.images is None
            # Protocol-bound: each verifier role books under the stage of its own name.
            or verifier_role not in block.stages
        ):
            raise ValueError("Gemini verification is not enabled by the runtime profile")
        return VisualVerifierSettings(
            independence_scope=selection.independence_scope,
            verifier_provider_id=PROVIDER_GEMINI,
            verifier_model_id=selection.model_id,
            protocol=selected_protocol,
            timeout_seconds=selection.timeout_seconds,
            max_response_bytes=selection.max_response_bytes,
            max_prompt_bytes=selection.max_prompt_bytes,
            max_images=selection.max_images,
            backend_max_images=backend_max_images,
            transport_error_retries=selection.transport_error_retries,
            failure_capture_directory=capture_directory,
            failure_capture_max_bytes=capture_max_bytes,
            watermark_check=watermark_check,
        )
    raise ValueError("verification provider is not allowlisted")


def _verifier_backend_max_images(
    settings: RuntimeSettings, role: str, selection: VerificationSettings
) -> int | None:
    from .vlm_backends import bound_backend

    backend = bound_backend(settings, role)
    if backend is None:
        return None
    if (backend.provider, backend.model_id) != (selection.provider_id, selection.model_id):
        raise ValueError("verification role backend differs from the selected verifier")
    return backend.capabilities.max_images


def _failure_capture_fields(selection: VerificationSettings) -> tuple[str | None, int | None]:
    """The verifier's capture directory and byte bound from ``output_failure_capture``.

    ``(None, None)`` when the capture is off: the verifier then classifies the refused reply
    but writes nothing.
    """

    capture = selection.output_failure_capture
    if not capture.enabled:
        return None, None
    return capture.directory, capture.max_bytes


def qwen_visual_verifier_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    managed_clients: ManagedQwenClientPool | None = None,
    evidence_store: VisualEvidenceStore | None = None,
    verifier_role: Literal["edit_verifier", "generation_verifier"] = "edit_verifier",
) -> tuple[VisualVerifier, QwenVisualVerifierTransport]:
    """The configured Qwen verifier and its transport; the caller closes the transport.

    A managed-local profile without ``managed_clients`` gets its own pool, which the
    transport owns and stops on ``close``. The pipeline and the count-verifier
    qualification runner (R-073) share this one composition.
    """

    selection = (
        resolved.settings.generation_verification
        if verifier_role == "generation_verifier"
        else resolved.settings.verification
    )
    if selection.provider_id != PROVIDER_LOCAL:
        raise ValueError("verification provider is not local")
    from .vlm_backends import bound_backend
    from .vlm_selection import connection_payload, identity_digest, role_settings

    qwen_settings = visual_verifier_settings_from_runtime(
        resolved.settings, selection=selection, verifier_role=verifier_role
    )
    backend = bound_backend(resolved.settings, verifier_role)
    role = verifier_role if backend is not None and backend.connection != "vision" else None
    selected = role_settings(resolved, "verification", backend_role=role) if role else resolved
    vision = selected.settings.require_vision()
    owned_clients: ManagedQwenClientPool | None = None
    if vision.deployment_mode == "managed_local":
        clients = managed_clients
        if (
            role is not None
            and clients is not None
            and clients.connection_digest != identity_digest(connection_payload(vision))
        ):
            clients = None
        if clients is None:
            clients = managed_qwen_client_pool_from_settings(
                resolved, stage="verification", backend_role=role
            )
            owned_clients = clients
        client_context: ClientContextFactory = (
            clients.lease_factory("verification", backend_role=role)
            if role is not None
            else clients.lease_factory("verification")
        )
    else:

        def client_context() -> AbstractContextManager[QwenClient]:
            return qwen_client_from_settings(resolved, stage="verification", backend_role=role)

    transport = QwenVisualVerifierTransport(
        client_context=client_context,
        expected_model_id=qwen_settings.verifier_model_id,
        evidence_store=evidence_store,
        owned_clients=owned_clients,
    )
    return VisualVerifier(resolved.project_paths.root, qwen_settings, transport), transport


def _not_applicable_kinds(resolved: ResolvedRuntimeSettings) -> frozenset[str]:
    """The profile's ``post_edit_verification.not_applicable_kinds``; empty without the block."""

    correction = resolved.settings.correction
    automatic_add = None if correction is None else correction.review.automatic_add
    if automatic_add is None:
        return frozenset()
    return frozenset(automatic_add.post_edit_verification.not_applicable_kinds)


def visual_pipeline_verifier_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    context: ReviewedVisualContext,
    reviewed_plan: ReviewedPlanReplay,
    authority: RegistryResolvedReview,
    managed_clients: ManagedQwenClientPool | None = None,
    evidence_store: VisualEvidenceStore | None = None,
    allow_cloud: bool = False,
    escalation_job_id: str | None = None,
    count_source_references: Mapping[str, int] | None = None,
    count_readings: Mapping[str, CountReading] | None = None,
    named_edit_route_id: str | None = None,
    cancel_requested: Callable[[], bool] | None = None,
    dispatch_cancel_requested: Callable[[], bool] | None = None,
    openai_edit_references: LiveEditReferenceMedia | None = None,
) -> PipelineVisualVerifier:
    """Compose the one verifier named by ``verification.provider_id``.

    Allowlist dispatch: ``claude``, ``gemini`` or ``local``, nothing else. There is no implicit
    selection from the Claude role flags and no fallback to another provider on any error
    (decision 1011: a ``local`` verifier never escalates to Claude).
    ``count_source_references`` (decision 304 method B) is the stored SAM count of each
    relative COUNT (``count_source.count_source_references``); empty under method A.
    ``cancel_requested`` is the owning job's live predicate: the OpenAI transport owns its paid
    retries, so it reads the predicate before each send.
    """

    provider_id = resolved.settings.verification.provider_id
    named_edit = resolved.settings.named_edit_verification
    if openai_edit_references is not None and provider_id != PROVIDER_OPENAI:
        raise ValueError("OpenAI edit reference proof requires the configured OpenAI verifier")
    if provider_id in (PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI):
        if allow_cloud is not True:
            raise ValueError("Request policy forbids cloud verification")
        cloud_transport: VisualProviderTransport
        if provider_id == PROVIDER_OPENAI:
            from image_correction.openai_visual_verifier import OpenAIVisualTransport

            if (
                named_edit is not None
                or escalation_job_id is None
                or authority.job_id != escalation_job_id
            ):
                raise ValueError("OpenAI edit verification requires its reviewed job owner")
            cloud_settings = visual_verifier_settings_from_runtime(resolved.settings)
            cloud_transport = OpenAIVisualTransport(
                resolved,
                role="edit_verifier",
                job_id=escalation_job_id,
                original_sha256=context.original_prompt_sha256,
                allow_cloud=allow_cloud,
                evidence_store=evidence_store
                if evidence_store is not None
                else VisualEvidenceStore(),
                transfers=ImageTransferLog(),
                source_sha256=context.source_sha256,
                is_active=None if cancel_requested is None else lambda: not cancel_requested(),
                dispatch_is_active=None
                if dispatch_cancel_requested is None
                else lambda: not dispatch_cancel_requested(),
                generated_source=authority.generated_source,
                edit_references=openai_edit_references,
            )
        elif named_edit is not None:
            source = current_edit_source()
            if (
                resolved.settings.policy.allow_cloud is not True
                or escalation_job_id is None
                or source is None
                or source.job.arm != "flux"
                or source.owner != escalation_job_id
                or source.manifest_sha256 != named_edit.manifest.sha256
                or source.window != named_edit.window.reader_window
                or source.job.source_sha256 != context.source_sha256
                or source.job.prompt_sha256 != context.original_prompt_sha256
                or named_edit_route_id != named_edit.editor_route
            ):
                raise ValueError("named edit verification requires its owned candidate route")
            if provider_id == PROVIDER_CLAUDE:
                from image_correction.claude_runtime import NamedEditStageClient
                from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport

                claude = resolved.settings.claude
                if claude is None or not claude.enabled or not claude.roles.verification.enabled:
                    raise ValueError("named edit verification requires its owned candidate route")
                cloud_settings = visual_verifier_settings_from_runtime(resolved.settings)
                cloud_transport = ClaudeVisualVerifierTransport(
                    NamedEditStageClient(resolved, phase="verification"),
                    evidence_store,
                    allow_cloud=True,
                    reserve_before_credentials=True,
                )
            else:
                from image_correction.gemini_visual_transport import edit_gemini_transport
                from image_correction.named_edit_verification import gemini_edit_verifier_isolated

                if not gemini_edit_verifier_isolated(resolved.settings, check_bounds=True):
                    raise ValueError(
                        "named edit verification requires an isolated Gemini verifier route"
                    )
                cloud_settings = visual_verifier_settings_from_runtime(resolved.settings)
                cloud_transport = edit_gemini_transport(
                    resolved,
                    job_id=escalation_job_id,
                    original_prompt_sha256=context.original_prompt_sha256,
                    evidence_store=evidence_store,
                )
        elif provider_id == PROVIDER_GEMINI:
            # Decision 526: inside the ``gemini_vlm`` window only, booked as ``edit_verifier``.
            from image_correction.gemini_visual_transport import edit_gemini_transport

            if resolved.settings.policy.allow_cloud is not True or escalation_job_id is None:
                raise ValueError("the Gemini edit verifier needs the cloud policy and a job id")
            # Settings first: an unlisted verifier composes no transport at all.
            cloud_settings = visual_verifier_settings_from_runtime(resolved.settings)
            cloud_transport = edit_gemini_transport(
                resolved,
                job_id=escalation_job_id,
                original_prompt_sha256=context.original_prompt_sha256,
                evidence_store=evidence_store,
            )
        else:
            from image_correction.claude_runtime import claude_stage_client_from_settings
            from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport

            claude = resolved.settings.claude
            if claude is not None and claude.roles.verification.enabled:
                # The correction verifier on the evaluation budget; the loader refuses it beside
                # a declared arm window, where the edit verifier below books inside the window.
                cloud_settings = visual_verifier_settings_from_runtime(resolved.settings)
                cloud_transport = ClaudeVisualVerifierTransport(
                    claude_stage_client_from_settings(resolved),
                    evidence_store,
                    allow_cloud=allow_cloud,
                )
            else:
                # Decisions 526, 527: inside the arm's window only, never an evaluation-purpose
                # spend.
                from image_correction.edit_arm_verifier import edit_arm_transport

                if claude is None or escalation_job_id is None:
                    raise ValueError("the arm edit verifier needs the Claude profile and a job id")
                cloud_transport = edit_arm_transport(
                    resolved,
                    job_id=escalation_job_id,
                    original_prompt_sha256=context.original_prompt_sha256,
                    evidence_store=evidence_store,
                )
                cloud_settings = visual_verifier_settings_from_runtime(
                    resolved.settings, arm_window=True
                )
        verifier = VisualVerifier(resolved.project_paths.root, cloud_settings, cloud_transport)
        return PipelineVisualVerifier(
            context=context,
            reviewed_plan=reviewed_plan,
            authority=authority,
            verifier=verifier,
            transport=cloud_transport,
            provider_attests=verifier_may_attest(
                provider_id, resolved.settings.verification.attesting_providers
            ),
            allow_cloud=allow_cloud,
            count_source_references=count_source_references,
            count_readings=count_readings,
            not_applicable_kinds=_not_applicable_kinds(resolved),
            named_edit_runtime=resolved if named_edit is not None else None,
            openai_edit_references=openai_edit_references,
        )
    if named_edit is not None:
        raise ValueError(
            "named edit verification requires the configured Claude or Gemini verifier"
        )
    if provider_id != PROVIDER_LOCAL:
        raise ValueError("verification provider is not allowlisted")
    verifier, transport = qwen_visual_verifier_from_settings(
        resolved, managed_clients=managed_clients, evidence_store=evidence_store
    )
    return PipelineVisualVerifier(
        context=context,
        reviewed_plan=reviewed_plan,
        authority=authority,
        verifier=verifier,
        transport=transport,
        provider_attests=verifier_may_attest(
            provider_id, resolved.settings.verification.attesting_providers
        ),
        count_source_references=count_source_references,
        count_readings=count_readings,
        not_applicable_kinds=_not_applicable_kinds(resolved),
    )


def claude_verifier_settings_from_runtime(
    resolved: ResolvedRuntimeSettings,
    controller: ClaudeEscalationController,
    *,
    selection: VerificationSettings | None = None,
    verifier_role: Literal["edit_verifier", "generation_verifier"] = "generation_verifier",
) -> VisualVerifierSettings:
    """The Claude primary-arm verifier settings from validated configuration.

    Shared by correction and generation: the protocol is the profile's, the bounds are the
    Claude profile's, and the pinned SDK revision is the one the runtime verified.
    """

    from image_correction.claude_runtime import verified_claude_runtime_revision

    claude = resolved.settings.claude
    if claude is None:
        raise ValueError("Claude escalation needs the Claude profile")
    selection = resolved.settings.verification if selection is None else selection
    capture_directory, capture_max_bytes = _failure_capture_fields(selection)
    watermark_check = _watermark_check_from_settings(resolved.settings)
    return VisualVerifierSettings(
        independence_scope=selection.independence_scope,
        verifier_provider_id=PROVIDER_CLAUDE,
        verifier_model_id=controller.model_id,
        verifier_runtime_revision=verified_claude_runtime_revision(),
        protocol=selection.protocol,
        timeout_seconds=claude.request_timeout_seconds,
        max_response_bytes=claude.max_response_bytes,
        max_prompt_bytes=claude.max_prompt_bytes,
        max_images=claude.max_images,
        backend_max_images=_verifier_backend_max_images(
            resolved.settings, verifier_role, selection
        ),
        failure_capture_directory=capture_directory,
        failure_capture_max_bytes=capture_max_bytes,
        watermark_check=watermark_check,
    )


def _reference_role(reference: EditorReferenceBinding) -> str:
    from image_correction.model_text_contract import require_certified_editor_transfers

    require_certified_editor_transfers(reference)
    payload = {
        "role": reference.role.value,
        "description": reference.role_description,
        "allowed_transfers": list(reference.allowed_transfers),
        "do_not_transfer": list(reference.do_not_transfer),
    }
    if reference.subject is not None and is_user_supplied_binding(
        reference.reference_id, reference.role, reference.image.descriptor.sha256
    ):
        payload["user_label_data_only"] = reference.subject
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
