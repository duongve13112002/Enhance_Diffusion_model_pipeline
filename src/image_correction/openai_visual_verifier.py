"""OpenAI observation verification through the shared metered VLM provider."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from .audit_plan import RequirementKind
from .audit_receipt import LiveGeneratedSource
from .claude_capabilities import ClaudeSetupError, refuse_noncanonical_spatial_exif
from .correction_jobs import EditReferenceStoreBusyError
from .editor_contracts import ImagePayload
from .generation_count_projection import require_blind_generation_count
from .image_transfer import ImageTransferLog
from .immutables import deep_thaw
from .observation_audit import EVIDENCE_PATTERN
from .observation_verify import GEN_SCOPED_REVISION
from .openai_edit_reference_media import (
    OPENAI_EDIT_REFERENCE_BINDING,
    OPENAI_EDIT_REFERENCE_STORE_BUSY,
    OPENAI_EDIT_REFERENCES_UNSUPPORTED,
    EditReferenceMedia,
    EditReferenceMediaError,
    LiveEditReferenceMedia,
    require_edit_reference_slots,
)
from .openai_vlm_media import EXACT_USER_ROSTER
from .openai_vlm_settings import (
    COUNT_STAGE,
    GENERATION_COUNT_STAGE,
    CallAdmission,
    CountTrialGrant,
    JobGrant,
    JobKey,
    RuntimeSlot,
    StageContract,
)
from .qwen_client import OwnedRawResponse
from .requirement_ledger import PlannerAttemptOutcome
from .requirement_planner import PlannerProviderError
from .resources import run_non_abandonable_thread
from .route_a_reply_capture import ReplyCapture
from .verification_contracts import StructuralObjectCount
from .verifier_attestation import VERIFIER_NOT_LISTED_REASON, verifier_may_attest
from .visual_verifier import (
    GenerationVerificationRequest,
    ObservationPrompt,
    OpenAIGenerationCountEvidence,
    VisualImageAttachment,
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierError,
    VisualVerifierSettings,
    _attachment,
    _attachments,
    _canonical_json,
    _manifest_value,
    _validate_generation_output,
    _validate_observation_output,
    generation_prompt_sha256,
    observation_prompt,
)
from .vlm_backends import bound_backend
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings, VerificationSettings
    from .visual_composition import VisualEvidenceStore

VerifierRole = Literal["edit_verifier", "generation_verifier", "count", "generation_count"]
ObservationRequest = VisualVerificationRequest | GenerationVerificationRequest
# Protocol-bound: the refusal of a generated SOURCE without a proof that is true now.
SOURCE_PROVENANCE_REQUIRED = "openai_verifier_source_provenance_required"


def _selection(settings: RuntimeSettings, role: VerifierRole) -> VerificationSettings:
    if role == COUNT_STAGE:
        block = settings.openai_vlm
        count = settings.count_verification
        if (
            count is None
            or count.route != "openai"
            or block is None
            or block.capability.vision is None
        ):
            raise ValueError("the OpenAI edit count route needs its configured vision window")
        return settings.verification.model_copy(
            update={
                "provider_id": PROVIDER_OPENAI,
                "model_id": block.model,
                "protocol": "observation_first_v1",
                "timeout_seconds": block.timeout_seconds,
                "max_prompt_bytes": block.capability.vision.max_text_bytes,
                "max_response_bytes": block.max_response_bytes,
                "max_images": block.capability.vision.max_images,
            }
        )
    return settings.verification if role == "edit_verifier" else settings.generation_verification


def count_visual_settings(settings: RuntimeSettings) -> VisualVerifierSettings:
    selection = _selection(settings, COUNT_STAGE)
    backend = bound_backend(settings, COUNT_STAGE)
    if (
        backend is None
        or backend.provider != PROVIDER_OPENAI
        or backend.model_id != selection.model_id
        or not verifier_may_attest(PROVIDER_OPENAI, selection.attesting_providers)
    ):
        raise ValueError("OpenAI count needs its listed observation backend")
    return VisualVerifierSettings(
        independence_scope=selection.independence_scope,
        verifier_provider_id=selection.provider_id,
        verifier_model_id=selection.model_id,
        protocol=selection.protocol,
        timeout_seconds=selection.timeout_seconds,
        max_response_bytes=selection.max_response_bytes,
        max_prompt_bytes=selection.max_prompt_bytes,
        max_images=selection.max_images,
        backend_max_images=backend.capabilities.max_images,
    )


def _require_count_request(request: ObservationRequest) -> None:
    if type(request) is not VisualVerificationRequest or len(request.requirements) != 1:
        raise ValueError("OpenAI count requires one visual COUNT row")
    (row,) = request.requirements
    if (
        row.kind is not RequirementKind.COUNT
        or not row.mandatory
        or not row.applicable
        or not row.count_fields
        or row.count_reading is None
        or len(row.count_entities) != 1
        or row.count_merged_change is not None
        or request.references
        or request.preservation_goals
        or request.applicable_knowledge
        or request.region_scope_summary
        or row.count_source != bool(request.count_source_references)
    ):
        raise ValueError("OpenAI count requires one bound, blind COUNT row")


def _require_reference_media(
    request: ObservationRequest,
    role: VerifierRole,
    media: EditReferenceMedia | None,
    job_id: str | None,
) -> None:
    if media is None and not request.references:
        return
    if media is None or type(request) is not VisualVerificationRequest or role != "edit_verifier":
        raise VisualVerifierError(
            OPENAI_EDIT_REFERENCES_UNSUPPORTED,
            "The OpenAI picture verifier cannot transfer these comparison references.",
        )
    try:
        media.require_observation(media.job_id if job_id is None else job_id, request)
    except EditReferenceMediaError as refused:
        raise VisualVerifierError(
            refused.code, "OpenAI edit reference binding was refused."
        ) from None


def _images(request: ObservationRequest) -> tuple[VisualImageAttachment, ...]:
    candidate = request.candidate
    inputs = (
        (candidate,)
        if isinstance(request, GenerationVerificationRequest)
        else (
            request.source,
            candidate,
            *(reference.image for reference in request.references),
        )
    )
    for image in inputs:
        if type(image) is not ImagePayload:
            raise VisualVerifierError(
                OPENAI_EDIT_REFERENCES_UNSUPPORTED,
                "The OpenAI picture verifier requires original user reference bytes.",
            )
        try:
            refuse_noncanonical_spatial_exif(image.data)
        except ClaudeSetupError:
            raise VisualVerifierError(
                "visual_image_header_invalid", "The image orientation or header is invalid."
            ) from None
    if isinstance(request, GenerationVerificationRequest):
        return (_attachment(0, "CANDIDATE", candidate),)
    return _attachments(request)


def _wire_schema(node: dict[str, Any]) -> dict[str, Any]:
    """Send the supported schema subset. The original local contract verifies the reply."""

    result = node.copy()
    if result.get("pattern") == EVIDENCE_PATTERN:
        del result["pattern"]
    for children in ("properties", "$defs"):
        if children in result:
            result[children] = {key: _wire_schema(value) for key, value in result[children].items()}
    if "items" in result:
        result["items"] = _wire_schema(result["items"])
    if "anyOf" in result:
        result["anyOf"] = [_wire_schema(value) for value in result["anyOf"]]
    return result


def _observation_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    projected = _wire_schema(deep_thaw(schema))
    # The local StructuralObjectCount validator checks its registry ID grammar.
    if "StructuralObjectCount" in projected.get("$defs", {}):
        identity = projected["$defs"]["StructuralObjectCount"]["properties"]["object_id"]
        original = StructuralObjectCount.model_json_schema()["properties"]["object_id"]
        if identity.get("pattern") == original["pattern"]:
            del identity["pattern"]
    return projected


def _validate(text: str, request: ObservationRequest, max_response_bytes: int) -> None:
    if isinstance(request, GenerationVerificationRequest):
        _validate_generation_output(text, request=request, max_response_bytes=max_response_bytes)
    else:
        _validate_observation_output(text, request=request, max_response_bytes=max_response_bytes)


def _wire_images(images: tuple[VisualImageAttachment, ...]) -> tuple[ProviderImage, ...]:
    return tuple(ProviderImage(image.label, image.media_type, image.data) for image in images)


@dataclass(frozen=True, slots=True, kw_only=True)
class VisualStageRequest(ProviderRequest):
    observation: ObservationRequest = field(repr=False)
    count_original_sha256: str | None = field(default=None, repr=False)
    edit_reference_media: EditReferenceMedia | None = field(default=None, repr=False)


class VisualVerifierCodec:
    """Reconstruct the observation contract before the SDK can use credentials or spend."""

    # The exact requirement keys, choices and structural branch depend on the frozen job.
    schemas: tuple[dict[str, Any], ...] = ()

    def __init__(self, settings: RuntimeSettings, role: VerifierRole) -> None:
        self.role = role
        self.selection = _selection(settings, role)
        if settings.openai_vlm is None:
            raise ValueError("OpenAI picture verification needs its configured window")
        edit_verifier = settings.openai_vlm.edit_verifier
        self._reference_mode_enabled = (
            role == "edit_verifier"
            and edit_verifier is not None
            and edit_verifier.reference_media == EXACT_USER_ROSTER
        )
        if (
            self.selection.provider_id != PROVIDER_OPENAI
            or self.selection.protocol != "observation_first_v1"
            or not verifier_may_attest(PROVIDER_OPENAI, self.selection.attesting_providers)
        ):
            raise ValueError("OpenAI picture verification requires a listed observation verifier")
        pipeline = settings.generation_pipeline
        self.watermark_check = (
            "off" if pipeline is None else pipeline.acceptance.candidate_leak_check.watermark_check
        )

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        if type(request) is not VisualStageRequest or admission.role != self.role:
            raise ValueError("OpenAI verifier stage refused")
        visual = request.observation
        if self.role == COUNT_STAGE:
            _require_count_request(visual)
            original_sha256 = request.count_original_sha256
            trial = admission.count_trial
            if trial is not None and (
                trial.request_id != visual.request_id
                or trial.claim_sha256 != generation_prompt_sha256(visual.original_prompt)
                or trial.registration_sha256 != original_sha256
            ):
                raise ValueError("OpenAI COUNT qualification request differs from its registration")
        else:
            if request.count_original_sha256 is not None:
                raise ValueError("only OpenAI edit count binds a separate original job")
            original_sha256 = generation_prompt_sha256(visual.original_prompt)
        if visual.allow_cloud is not True or original_sha256 != admission.original_sha256:
            raise ValueError("OpenAI verifier prompt or consent refused")
        _require_reference_media(
            visual, self.role, request.edit_reference_media, admission.runtime_job
        )
        if request.edit_reference_media is not None and not self._reference_mode_enabled:
            raise ValueError("OpenAI edit verifier reference media mode refused")
        images = _images(visual)
        expected: ObservationPrompt | VisualVerifierCall
        if (
            type(visual) is GenerationVerificationRequest
            and self.role in ("generation_verifier", GENERATION_COUNT_STAGE)
            and admission.mode == "generate"
        ):
            if self.role == GENERATION_COUNT_STAGE:
                require_blind_generation_count(visual)
            expected = VisualVerifier.render_generation_observation(
                visual,
                images,
                watermark_check=self.watermark_check,
                model_id=self.selection.model_id,
                evidence_source="openai_live",
            )
        elif (
            type(visual) is VisualVerificationRequest
            and self.role in ("edit_verifier", COUNT_STAGE)
            and admission.mode == "edit"
        ):
            expected = observation_prompt(visual, images)
        else:
            raise ValueError("OpenAI verifier job mode refused")
        if (
            request.user_text != expected.user_text
            or request.images != _wire_images(images)
            or len(images) > self.selection.max_images
            or len(expected.system_text.encode()) + len(expected.user_text.encode())
            > self.selection.max_prompt_bytes
        ):
            raise ValueError("OpenAI verifier request binding refused")

        def validate(payload: Mapping[str, Any]) -> None:
            # The transport separately checks the raw byte bound before the document is reduced.
            _validate(_canonical_json(payload), visual, self.selection.max_response_bytes)

        return StageContract(
            expected.prompt_revision,
            expected.system_text,
            _observation_schema(expected.response_schema),
            tuple(image.label for image in images),
            validate,
        )


def edit_reference_store_busy_refusal() -> VisualVerifierError:
    return VisualVerifierError(
        "openai_verifier_request_refused",
        "The correction store is busy.",
        reason=OPENAI_EDIT_REFERENCE_STORE_BUSY,
    )


class OpenAIVisualTransport:
    """One job's immutable authorization and observed transfers."""

    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        *,
        role: VerifierRole,
        job_id: str,
        original_sha256: str,
        allow_cloud: bool,
        evidence_store: VisualEvidenceStore,
        transfers: ImageTransferLog,
        source_sha256: str | None = None,
        candidate_sha256s: Mapping[str, str] | None = None,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
        generated_source: LiveGeneratedSource | None = None,
        count_trial: CountTrialGrant | None = None,
        edit_references: LiveEditReferenceMedia | None = None,
    ) -> None:
        self._resolved = resolved
        self._role = role
        self._mode: Literal["edit", "generate"] = (
            "generate" if role in ("generation_verifier", GENERATION_COUNT_STAGE) else "edit"
        )
        self._job_id = job_id
        self._original = original_sha256
        self._allow_cloud = allow_cloud
        self._evidence_store = evidence_store
        self._transfers = transfers
        self._source_sha256 = source_sha256
        self._candidate_sha256s = None if candidate_sha256s is None else dict(candidate_sha256s)
        self._is_active = is_active
        self._dispatch_is_active = dispatch_is_active
        self._generated_source = generated_source
        self._count_trial = count_trial
        self._edit_references = edit_references
        self.ledger_calls: int | None = None
        self.count_variant_sha256: str | None = None
        self._generation_count_evidence: dict[str, OpenAIGenerationCountEvidence] = {}

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence_store

    def _grant(self) -> tuple[JobGrant | None, str | None]:
        settings = self._resolved.settings
        selection = _selection(settings, self._role)
        if not verifier_may_attest(selection.provider_id, selection.attesting_providers):
            return None, VERIFIER_NOT_LISTED_REASON
        block = settings.openai_vlm
        if (
            selection.provider_id != PROVIDER_OPENAI
            or selection.protocol != "observation_first_v1"
            or block is None
            or self._role not in block.window.role_limits
        ):
            return None, "openai_verifier_profile_invalid"
        if settings.policy.allow_cloud is not True or self._allow_cloud is not True:
            return None, "openai_cloud_not_allowed"
        try:
            grant = block.registered(self._resolved.project_paths).get((self._mode, self._original))
        except (OSError, ValueError):
            return None, "openai_verifier_grant_invalid"
        if (
            grant is None
            or self._role not in grant.roles
            or grant.count_trial != self._count_trial
            or (self._count_trial is not None and self._role != COUNT_STAGE)
        ):
            return None, "openai_verifier_job_not_registered"
        if self._mode == "edit" and self._source_sha256 is None:
            return None, "openai_verifier_image_binding"
        if self._role == "edit_verifier":
            media = None if self._edit_references is None else self._edit_references.media
            slots = grant.receipts(self._role)
            backend = bound_backend(settings, self._role)
            if (
                backend is None
                or len(slots) > min(selection.max_images, backend.capabilities.max_images)
                or (
                    media is not None
                    and (
                        media.job_id != self._job_id
                        or media.source_sha256 != self._source_sha256
                        or media.original_sha256 != self._original
                        or self._dispatch_is_active is None
                    )
                )
            ):
                return None, OPENAI_EDIT_REFERENCE_BINDING
            try:
                require_edit_reference_slots(slots, media)
            except EditReferenceMediaError as refused:
                return None, refused.code
        elif self._edit_references is not None:
            return None, OPENAI_EDIT_REFERENCE_BINDING
        runtime = {
            slot.runtime for slot in grant.receipts(self._role) if isinstance(slot, RuntimeSlot)
        }
        if runtime - {"candidate", "source"} or (
            "source" in runtime
            and (
                self._generated_origin(grant) is None
                or self._generated_source is None
                or self._generated_source.guard is None
                or not self._generated_source.current()
            )
        ):
            # Only the generation service's own proof, still true now, owns a runtime parent
            # source. The provider independently guards the debit and handoff.
            return None, SOURCE_PROVENANCE_REQUIRED
        return grant, None

    def _generated_origin(self, grant: JobGrant) -> JobKey | None:
        """The linked generation, if the proof names this job, this SOURCE and that parent."""

        generated = self._generated_source
        if (
            self._role != "edit_verifier"
            or type(generated) is not LiveGeneratedSource
            or self._source_sha256 is None
            or not generated.proof.binds(job_id=self._job_id, source_sha256=self._source_sha256)
        ):
            return None
        origin = JobKey(mode="generate", original_sha256=generated.proof.generation_prompt_sha256)
        parent = grant.parent
        same = parent is not None and (parent.mode, parent.original_sha256) == (
            origin.mode,
            origin.original_sha256,
        )
        return origin if same else None

    def verification_slot_refusal(self) -> str | None:
        return self._grant()[1]

    def require_reference_media(self, request: ObservationRequest) -> None:
        media = None if self._edit_references is None else self._edit_references.media
        _require_reference_media(request, self._role, media, self._job_id)

    def take_generation_count_evidence(
        self, request_id: str
    ) -> OpenAIGenerationCountEvidence | None:
        return self._generation_count_evidence.pop(request_id, None)

    async def __call__(self, call: VisualVerifierCall) -> str:
        from .openai_audit_enhancement import role_provider
        from .openai_vlm_provider import (
            EditReferencesNotCurrentError,
            StageImage,
            TransferNotCurrentError,
            transfer_receipt,
        )
        from .visual_composition import VisualRawEvidence

        visual = call.observation_request
        settings = self._resolved.settings
        selection = _selection(settings, self._role)
        if visual is None or self._allow_cloud is not True or call.allow_cloud is not True:
            raise VisualVerifierError(
                "openai_cloud_not_allowed", "OpenAI verification was refused."
            )
        if (
            call.model_id != selection.model_id
            or call.request_id != visual.request_id
            or (
                self._role != COUNT_STAGE
                and generation_prompt_sha256(visual.original_prompt) != self._original
            )
        ):
            raise VisualVerifierError("openai_verifier_job_binding", "OpenAI verifier job differs.")
        if isinstance(visual, VisualVerificationRequest):
            bound = self._mode == "edit" and (
                self._source_sha256 == visual.source.descriptor.sha256
            )
            if self._role == COUNT_STAGE:
                bound = (
                    bound
                    and self._candidate_sha256s is not None
                    and self._candidate_sha256s.get(visual.request_id)
                    == visual.candidate.descriptor.sha256
                )
        else:
            bound = (
                self._role in ("generation_verifier", GENERATION_COUNT_STAGE)
                and self._candidate_sha256s is not None
                and self._candidate_sha256s.get(visual.request_id)
                == visual.candidate.descriptor.sha256
            )
        if not bound:
            raise VisualVerifierError(
                "openai_verifier_image_binding", "The verifier image differs."
            )
        self.require_reference_media(visual)
        images = _images(visual)
        manifest = _canonical_json([_manifest_value(image) for image in images])
        prompt_bytes = call.system_text.encode() + b"\x00" + call.user_text.encode()
        if (
            call.images != images
            or call.evidence_source != "openai_live"
            or call.image_manifest_sha256 != hashlib.sha256(manifest.encode()).hexdigest()
            or call.prompt_sha256 != hashlib.sha256(prompt_bytes).hexdigest()
        ):
            raise VisualVerifierError("openai_verifier_job_binding", "OpenAI verifier job differs.")
        wire = _wire_images(images)
        remaining = selection.timeout_seconds
        if call.deadline_monotonic is not None:
            remaining = min(remaining, call.deadline_monotonic - time.monotonic())
        loop = asyncio.get_running_loop()
        deadline = loop.time() + remaining
        if remaining <= 0 or (self._is_active is not None and not self._is_active()):
            raise TimeoutError
        grant, refusal = await run_non_abandonable_thread(self._grant)
        if grant is None:
            raise VisualVerifierError(
                "openai_verifier_request_refused",
                "OpenAI verification was refused.",
                reason=refusal,
            )

        pending: dict[int, StageImage] = {}
        origin = JobKey(mode=self._mode, original_sha256=self._original)
        generated = self._generated_origin(grant)
        for index, (slot, image) in enumerate(zip(grant.receipts(self._role), wire, strict=True)):
            if isinstance(slot, RuntimeSlot):
                if slot.runtime == "source":
                    owner = generated
                    exact = image.label == "SOURCE" and (
                        hashlib.sha256(image.data).hexdigest() == self._source_sha256
                    )
                else:
                    owner = origin
                    exact = slot.runtime == "candidate" and image.label == "CANDIDATE"
                if owner is None or not exact:
                    raise VisualVerifierError(
                        "openai_verifier_image_binding", "The verifier image differs."
                    )
                live = self._generated_source if slot.runtime == "source" else None
                pending[index] = StageImage(
                    self._job_id,
                    owner,
                    slot.runtime,
                    index,
                    image,
                    generated_source=live,
                )
            elif transfer_receipt(index, image) != slot:
                raise VisualVerifierError(
                    "openai_verifier_image_binding", "The verifier image differs."
                )
        if deadline <= loop.time() or (self._is_active is not None and not self._is_active()):
            raise TimeoutError

        seen = ReplyCapture()
        transfers: tuple[Mapping[str, Any], ...] = ()
        raw: str | None = None

        def check_raw(text: str) -> None:
            nonlocal raw
            raw = text
            if len(text.encode()) > selection.max_response_bytes:
                raise ValueError("OpenAI verifier reply exceeds its byte allowance")

        provider = None
        try:
            provider = await run_non_abandonable_thread(
                role_provider, self._resolved, self._role, self._mode
            )
            refusal = provider.admission_refusal(
                allow_cloud=True,
                original_prompt_sha256=self._original,
                **({"count_trial": self._count_trial} if self._count_trial is not None else {}),
            )
            if refusal is not None:
                raise ProviderSetupError("OpenAI verifier job was not admitted")
            if self._role == GENERATION_COUNT_STAGE and not await provider.admits_one_attempt(
                self._job_id, self._original
            ):
                raise VisualVerifierError("count_projection_budget", "No approved attempt remains.")
            identity = provider.bind_transfers(job_id=self._job_id, produced=pending)
            request = VisualStageRequest(
                call_id=await provider.call_id(self._job_id, call.request_id),
                prompt_revision=call.prompt_revision,
                system_text=call.system_text,
                user_text=call.user_text,
                schema=_observation_schema(call.response_schema),
                images=wire,
                identity=identity,
                observation=visual,
                count_original_sha256=self._original if self._role == COUNT_STAGE else None,
                edit_reference_media=None
                if self._edit_references is None
                else self._edit_references.media,
            )
            block = settings.openai_vlm
            assert block is not None  # _grant checked the immutable settings.
            reply = await provider.complete(
                request,
                lambda _: None,
                job_id=self._job_id,
                deadline=deadline,
                role_cap=block.window.role_limits[self._role],
                seen=seen,
                send_once=self._role == GENERATION_COUNT_STAGE,
                capture_text=check_raw,
                is_active=self._is_active,
                dispatch_is_active=self._dispatch_is_active,
                edit_references=self._edit_references,
            )
        except EditReferenceStoreBusyError:
            raise edit_reference_store_busy_refusal() from None
        except EditReferencesNotCurrentError:
            raise VisualVerifierError(
                "openai_verifier_request_refused",
                "OpenAI verification was refused.",
                reason=OPENAI_EDIT_REFERENCE_BINDING,
            ) from None
        except TransferNotCurrentError:
            raise VisualVerifierError(
                "openai_verifier_request_refused",
                "OpenAI verification was refused.",
                reason=SOURCE_PROVENANCE_REQUIRED,
            ) from None
        except ProviderSetupError:
            raise VisualVerifierError(
                "openai_verifier_request_refused", "OpenAI verification was refused."
            ) from None
        except PlannerProviderError as failure:
            if failure.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
                raise TimeoutError from None
            if raw is not None and failure.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE:
                try:
                    _validate(raw, visual, selection.max_response_bytes)
                except VisualVerifierError as invalid:
                    if call.record_output_failure is not None:
                        call.record_output_failure(invalid, raw, call)
                    raise invalid from None
            reason = failure.escalation_failure_code
            raise VisualVerifierError(
                "openai_verifier_unavailable",
                "OpenAI verification did not produce an attested reply.",
                reason=failure.outcome.value if reason is None else reason.value,
            ) from None
        finally:
            if seen.image_transfers:
                transfers = tuple(dict(record) for record in seen.image_transfers)
                self._transfers.add(call.request_id, self._role, transfers)
            if provider is not None and self._mode == "generate":
                self.ledger_calls = await provider.reservations(self._job_id)
        if (
            reply.identity_verified is not True
            or hashlib.sha256(reply.content.encode()).hexdigest() != reply.sha256
            or reply.ledger_call_id is None
            or reply.request_sha256 is None
        ):
            raise VisualVerifierError(
                "openai_verifier_reply_unverified", "Unverified OpenAI reply."
            )
        call_id_sha256 = hashlib.sha256(reply.ledger_call_id.encode()).hexdigest()
        if self._role == COUNT_STAGE:
            assert provider is not None  # A reply came from this provider.
            self.count_variant_sha256 = provider.reviewed_variant_sha256
        count = settings.count_verification
        if (
            isinstance(visual, GenerationVerificationRequest)
            and count is not None
            and count.generation is not None
            and count.generation.route == PROVIDER_OPENAI
            and call.prompt_revision == GEN_SCOPED_REVISION
            and len(wire) == 1
            and seen.initial_response_id_sha256 is not None
            and seen.initial_wire_binding_sha256 is not None
            and seen.image_transfers
            and (self._is_active is None or self._is_active())
        ):
            assert provider is not None
            self._generation_count_evidence[call.request_id] = OpenAIGenerationCountEvidence(
                request_id=call.request_id,
                projection=self._role == GENERATION_COUNT_STAGE,
                candidate_sha256=visual.candidate.descriptor.sha256,
                original_prompt_sha256=self._original,
                prompt_sha256=call.prompt_sha256,
                candidate_receipt=transfer_receipt(0, wire[0]),
                variant_sha256=provider.reviewed_variant_sha256,
                manifest_sha256=block.window.job_manifest_sha256,
                wire_binding_sha256=seen.initial_wire_binding_sha256,
                request_sha256=reply.request_sha256,
                reply_sha256=reply.sha256,
                response_id_sha256=seen.initial_response_id_sha256,
                reservation_sha256=call_id_sha256,
            )
        self.evidence_store.register(
            VisualRawEvidence(
                call.request_id,
                call.prompt_sha256,
                call.image_manifest_sha256,
                OwnedRawResponse(
                    owner_run_id=call.request_id,
                    stage="verify",
                    content=reply.content,
                    sha256=reply.sha256,
                    utf8_bytes=len(reply.content.encode()),
                    response_id=None,
                    model=call.model_id,
                    finish_reason="stop",
                    image_transfers=transfers,
                    provider_id=PROVIDER_OPENAI,
                    request_sha256=reply.request_sha256,
                    call_id_sha256=call_id_sha256,
                    prompt_revision=call.prompt_revision,
                    identity_verified=True,
                ),
            )
        )
        return reply.content

    def complete_inline(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]:
        raise ValueError("OpenAI picture verification does not cover inline identity judgments")

    def close(self) -> None:
        """The shared SDK transport owns the lifetime of each request."""
