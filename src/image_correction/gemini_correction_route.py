"""Reviewed, request-owned Gemini candidate execution for evaluation routes."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from image_correction.auto_reference_execution import (
    attach_user_references,
    finalize_auto_reference_result,
    prepare_auto_reference_support,
)
from image_correction.candidate_coordinator import (
    CandidateExecutionContext,
    CandidateRouteRefusalError,
)
from image_correction.candidate_text import text_scope_plan_digest, text_shadow_from_settings
from image_correction.cloud_mark_judge import MarkJobScope
from image_correction.composite_transport import is_planned_sent_source
from image_correction.config import (
    ResolvedRuntimeSettings,
    placement_host_contact_base_fraction,
    placement_host_contact_fraction,
)
from image_correction.contracts import (
    require_supported_cloud_logical_calls,
)
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_external_sam_executor,
    global_structure_decides_from,
    global_structure_parameters_from,
    optional_check_policy_from,
)
from image_correction.correction_pipeline import (
    CorrectionPipelineResult,
    SourceGeometryBounds,
    route_size_multiple,
)
from image_correction.correction_runtime import DurableCorrectionRuntime
from image_correction.count_source_counter import editor_count_source_references
from image_correction.csv_glossary import require_optional_compiled_glossary
from image_correction.deterministic_composite import VERIFIER_SLOT_UNAVAILABLE
from image_correction.edit_compiler import CompiledEditorInstruction
from image_correction.edit_rewrite_execution import prepare_edit_rewrite_support
from image_correction.edit_rounds import run_edit_rounds
from image_correction.editor_contracts import (
    SOFT_MASK_TRANSPORTS,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    MaskTransport,
)
from image_correction.editor_placed_exterior import editor_placed_verification
from image_correction.gemini_editor import (
    GeminiEditorAdapter,
    gemini_adapter_settings_from_runtime,
)
from image_correction.openai_edit_reference_media import (
    OPENAI_EDIT_REFERENCES_UNSUPPORTED,
    EditReferenceMediaError,
    LiveEditReferenceMedia,
    bind_route_edit_reference_media,
)
from image_correction.reference_pass_execution import run_reference_passes
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.requirement_runtime import gemini_call_ledger_from_runtime
from image_correction.reviewed_authorizations import (
    DestinationDispatchAdmission,
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.sam3_client import Sam3ExternalClient
from image_correction.secrets import SecretLoader
from image_correction.user_supplied_references import (
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserReferenceError,
    UserSuppliedReference,
    sendable_user_references,
    user_reference_cloud_allowed,
)
from image_correction.verifier_attestation import configured_verifier_rule
from image_correction.visual_composition import visual_pipeline_verifier_from_settings
from image_correction.vlm_provider_ids import PROVIDER_OPENAI
from image_correction.wait_limits import bounded_wait


class GeminiCorrectionRouteError(RuntimeError):
    """A reviewed cloud route lost an exact safety or lifecycle binding."""


class VerifierSlotRefusalError(GeminiCorrectionRouteError, CandidateRouteRefusalError):
    """No verifier slot was available before any editor work (edf1008b).

    Nothing was sent, so the coordinator settles the job under ``code``; the slot's own
    cause is only in the message.
    """

    code = VERIFIER_SLOT_UNAVAILABLE


class _TransportGate:
    """Share bounded hosted-call capacity across request-owned event loops."""

    def __init__(self, capacity: int) -> None:
        if type(capacity) is not int or capacity < 1:
            raise ValueError("Gemini transport capacity is invalid")
        self._capacity = capacity
        self._active = 0
        self._condition = threading.Condition()

    def acquire(self, *, deadline: float, cancelled: Callable[[], bool]) -> bool:
        with self._condition:
            while self._active >= self._capacity:
                if cancelled():
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(timeout=bounded_wait(remaining))
            if cancelled() or time.monotonic() >= deadline:
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._condition:
            if self._active < 1:
                raise GeminiCorrectionRouteError("Gemini transport lease accounting changed")
            self._active -= 1
            self._condition.notify_all()

    def wake(self) -> None:
        with self._condition:
            self._condition.notify_all()


def gemini_logical_edit_id(job_id: str, service_id: str, ordinal: int) -> str:
    """Bind one charged logical edit to the durable candidate cursor."""

    if (
        not isinstance(job_id, str)
        or not job_id
        or not isinstance(service_id, str)
        or not service_id
        or type(ordinal) is not int
        or ordinal < 0
    ):
        raise ValueError("Gemini candidate identity is invalid")
    digest = hashlib.sha256(
        f"gemini-candidate-v1\0{job_id}\0{service_id}\0{ordinal}".encode()
    ).hexdigest()
    return f"gemini-edit-{digest}"


@dataclass(slots=True)
class _OwnedGeminiCall:
    cancelled: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    loop: asyncio.AbstractEventLoop | None = None
    task: asyncio.Task[EditorResult] | None = None
    wake_waiters: Callable[[], None] | None = None
    close_callbacks: list[Callable[[], None]] = field(default_factory=list)

    def own_cleanup(self, callback: Callable[[], None]) -> None:
        with self.lock:
            if not self.cancelled.is_set():
                self.close_callbacks.append(callback)
                return
        callback()

    def cancel(self) -> None:
        self.cancelled.set()
        if self.wake_waiters is not None:
            self.wake_waiters()
        with self.lock:
            loop, task = self.loop, self.task
            callbacks = tuple(reversed(self.close_callbacks))
            self.close_callbacks.clear()
        if loop is not None and task is not None and not task.done():
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                if not loop.is_closed():
                    raise
        first_error: Exception | None = None
        for callback in callbacks:
            try:
                callback()
            except Exception as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error

    def register(self, loop: asyncio.AbstractEventLoop, task: asyncio.Task[EditorResult]) -> None:
        with self.lock:
            self.loop, self.task = loop, task
            cancelled = self.cancelled.is_set()
        if cancelled:
            task.cancel()

    def clear(self) -> None:
        with self.lock:
            self.loop, self.task = None, None


class GeminiCorrectionRouteExecutor:
    """Execute an exact evaluated route while owning the async call to completion."""

    def __init__(
        self,
        *,
        resolved: ResolvedRuntimeSettings,
        service_id: str,
        capabilities: EditorCapabilities,
        registry: ReviewedExecutionRegistry,
        runtime_loader: Callable[[], DurableCorrectionRuntime],
        technical_profile: TechnicalVerificationProfile,
        sam_client_factory: Callable[[], Sam3ExternalClient],
    ) -> None:
        self._require_route(resolved, service_id, capabilities)
        self._resolved = resolved
        self._service_id = service_id
        self._capabilities = capabilities
        self._registry = registry
        self._runtime_loader = runtime_loader
        self._technical_profile = technical_profile
        # The Gemini route has no configured source envelope; its route and its
        # sent-source check share this one geometry (WP12-A2 hardening P3-e).
        self._source_geometry: SourceGeometryBounds | None = None
        self._sam_client_factory = sam_client_factory
        self._transport_slots = _TransportGate(self._bind_service())
        self._lock = threading.Lock()
        self._calls: dict[str, _OwnedGeminiCall] = {}

    # The methods down to ``_edit_once`` are what a hosted service differs in. The OpenAI image
    # route overrides them and shares every authorization, deadline and lifecycle check below.

    def _require_route(
        self, resolved: ResolvedRuntimeSettings, service_id: str, capabilities: EditorCapabilities
    ) -> None:
        selected = resolved.settings.editor.services[service_id]
        if (
            selected.protocol != "gemini_interactions"
            or not selected.enabled
            or not selected.evaluation_only
            or selected.production_eligible
            or not resolved.settings.policy.allow_cloud
            or capabilities.provider_id != "gemini"
            or capabilities.model_id != selected.model_id
            or capabilities.mask_transport.value != selected.gemini_mask_transport
            or capabilities.mask_transport not in {MaskTransport.NONE, MaskTransport.VISUAL_HINT}
        ):
            raise GeminiCorrectionRouteError("Gemini route identity or cloud policy differs")

    def _bind_service(self) -> int:
        """Take the service's settings and return how many calls may be in flight."""

        self._ledger = gemini_call_ledger_from_runtime(self._resolved)
        gemini_settings = self._resolved.settings.editor.gemini
        if gemini_settings is None:
            raise GeminiCorrectionRouteError("Gemini editor settings are missing")
        self._gemini_settings = gemini_settings
        return min(
            gemini_settings.max_concurrent_requests, self._capabilities.max_concurrent_requests
        )

    def _attempts_agree(self, context: CandidateExecutionContext) -> bool:
        return context.max_safe_transport_attempts == 1 + self._gemini_settings.transport_retries

    def _request_timeout_seconds(self) -> float:
        return self._gemini_settings.request_timeout_seconds

    def _check_sent_mask(self, request: EditRequest) -> None:
        if request.selected_mask_transport is MaskTransport.VISUAL_HINT:
            if request.region_guide is None:
                raise GeminiCorrectionRouteError("Gemini reviewed guide is missing")
        elif request.region_guide is not None or request.native_mask is not None:
            raise GeminiCorrectionRouteError("Gemini instruction-only route gained a mask")

    def _soft_support(self, request: EditRequest) -> bytes | None:
        """The support picture this route's transport sends, or ``None`` when it lacks one."""

        return None if request.region_guide is None else request.region_guide.image.data

    def _compiler(self) -> Callable[..., CompiledEditorInstruction]:
        # R3-A1: Gemini's interleaved captions and final text.
        return compile_gemini_instruction

    def _logical_edit_id(self, context: CandidateExecutionContext) -> str:
        return gemini_logical_edit_id(context.job_id, context.service_id, context.ordinal)

    def _cancelled_result(self, request: EditRequest) -> EditorResult:
        return _cancelled_result(request)

    async def _edit_once(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        *,
        job_id: str,
        timeout_seconds: float,
        deadline: float,
        prepare: Callable[[], None],
        validate: Callable[[], None],
    ) -> EditorResult:
        """One logical edit. ``validate`` runs last before the bytes leave."""

        adapter = GeminiEditorAdapter(
            gemini_adapter_settings_from_runtime(self._resolved).model_copy(
                update={"timeout_seconds": timeout_seconds}
            ),
            SecretLoader(self._resolved.project_paths),
            self._ledger,
        )
        return await adapter.edit(
            request,
            instruction,
            pre_dispatch_validate=validate,
            pre_dispatch_prepare=prepare,
            deadline=deadline,
        )

    def supports(self, job_id: str) -> bool:
        authorization = self._registry.for_job_route(job_id, self._service_id)
        return authorization is not None and authorization.capability_id == (
            self._capabilities.capability_id
        )

    def _revalidate(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        source_sha256: str,
        user_mask_sink: list[bytes] | None = None,
        user_reference_sink: list[UserSuppliedReference] | None = None,
        text_plan_sink: list[str] | None = None,
        verifier_reference_sink: list[LiveEditReferenceMedia] | None = None,
    ) -> bytes:
        """Re-verify the stored request; a verified user mask and the verified user-supplied
        references are appended to their sinks."""

        correction = self._resolved.settings.correction
        if (
            correction is not None
            and correction.references is not None
            and correction.references.mode == "auto"
        ):
            self._registry.require_auto_reference_current(authorization.job_id)
        runtime = self._runtime_loader()
        assets = runtime.load_request_assets(
            authorization.job_id,
            cloud_editor=True,
            evaluated_at=datetime.now(UTC),
        )
        if (
            not assets.request.policy.allow_cloud
            or hashlib.sha256(assets.source_bytes).hexdigest() != source_sha256
            or authorization.support_request.policy != assets.request.policy
            or authorization.support_request.capabilities != self._capabilities
        ):
            raise GeminiCorrectionRouteError("Gemini source, policy or capability changed")
        if any(item.required for item in assets.user_references):
            rule = configured_verifier_rule(self._resolved.settings.verification.provider_id)
            if rule is None or (
                rule.cloud
                and not user_reference_cloud_allowed(
                    assets.request.upstream_metadata,
                    tuple(item.sha256 for item in assets.user_references),
                )
            ):
                raise GeminiCorrectionRouteError(USER_REFERENCES_CLOUD_NOT_ALLOWED)
        self._registry.validate_destination_now(
            authorization,
            destination_references=assets.references,
        )
        if (
            verifier_reference_sink is not None
            and self._resolved.settings.verification.provider_id == PROVIDER_OPENAI
        ):
            try:
                media = bind_route_edit_reference_media(
                    self._resolved,
                    runtime,
                    assets,
                    job_id=authorization.job_id,
                    request_sha256=authorization.request_sha256,
                    cloud_editor=True,
                )
            except EditReferenceMediaError as refused:
                raise VerifierSlotRefusalError(
                    f"{VERIFIER_SLOT_UNAVAILABLE}:{refused.code}"
                ) from None
            if media is not None:
                verifier_reference_sink.append(media)
        if user_mask_sink is not None and assets.user_mask is not None:
            user_mask_sink.append(assets.user_mask)
        if user_reference_sink is not None:
            user_reference_sink.extend(assets.user_references)
        if text_plan_sink is not None:
            digest = text_scope_plan_digest(assets.request.upstream_metadata or {})
            if digest is not None:
                text_plan_sink.append(digest)
        return assets.source_bytes

    def execute(self, context: CandidateExecutionContext) -> CorrectionPipelineResult:
        dispatch_cancel_requested = context.dispatch_cancel_requested
        if dispatch_cancel_requested is None:
            raise GeminiCorrectionRouteError("Gemini synchronous cancellation admission missing")
        try:
            require_supported_cloud_logical_calls("Gemini cloud editor", context.max_logical_calls)
        except ValueError as exc:
            raise GeminiCorrectionRouteError(str(exc)) from exc
        authorization = self._registry.for_job_route(context.job_id, self._service_id)
        execution = self._resolved.settings.execution
        if (
            authorization is None
            or context.service_id != self._service_id
            or authorization.authorization_id != context.authorization_id
            or authorization.capability_id != context.capability_id
            or context.capability_id != self._capabilities.capability_id
            or not self._attempts_agree(context)
            or context.retry_ambiguous_outcomes
            or context.gpu_ids != execution.gpu_ids
            or context.max_gpu_workers != execution.max_gpu_workers
        ):
            raise GeminiCorrectionRouteError("Gemini candidate controls or review changed")
        if (
            context.cancel_requested()
            or time.monotonic() >= context.deadline_monotonic
            or time.monotonic() >= context.support_deadline_monotonic
        ):
            raise GeminiCorrectionRouteError("Gemini candidate deadline is unavailable")
        source_sha256 = authorization.support_request.reviewed_plan.provenance.source_sha256
        verified_mask: list[bytes] = []
        verified_references: list[UserSuppliedReference] = []
        verified_text_plan: list[str] = []
        verifier_references: list[LiveEditReferenceMedia] = []
        self._revalidate(
            authorization,
            source_sha256=source_sha256,
            user_mask_sink=verified_mask,
            user_reference_sink=verified_references,
            text_plan_sink=verified_text_plan,
            verifier_reference_sink=verifier_references,
        )
        edit_references = verifier_references[0] if verifier_references else None
        owned = _OwnedGeminiCall(wake_waiters=self._transport_slots.wake)
        with self._lock:
            if context.job_id in self._calls:
                raise GeminiCorrectionRouteError("Gemini job already owns a candidate call")
            self._calls[context.job_id] = owned
        sam: Sam3ExternalClient | None = None
        visual = None
        try:
            sam = self._sam_client_factory()
            owned.own_cleanup(sam.close)
            runtime_settings = self._resolved.settings
            authority = self._registry.resolve_authority(authorization)
            visual = visual_pipeline_verifier_from_settings(
                self._resolved,
                context=authorization.visual_context,
                reviewed_plan=authorization.support_request.reviewed_plan,
                authority=authority,
                allow_cloud=authorization.support_request.policy.allow_cloud,
                escalation_job_id=context.job_id,
                count_source_references=editor_count_source_references(
                    runtime_settings, authorization.support_request
                ),
                cancel_requested=lambda: owned.cancelled.is_set() or context.cancel_requested(),
                dispatch_cancel_requested=lambda: (
                    owned.cancelled.is_set() or dispatch_cancel_requested()
                ),
                openai_edit_references=edit_references,
            )
            owned.own_cleanup(visual.close)
            # Edf1008: no editor work without a verifier slot (fail before the GPU, not after).
            slot_refusal = visual.verification_slot_refusal()
            if slot_refusal is not None:
                raise VerifierSlotRefusalError(f"{VERIFIER_SLOT_UNAVAILABLE}:{slot_refusal}")
            pass_source: bytes | None = None

            def select_pass_source(source: bytes, deadline: float) -> None:
                nonlocal pass_source, context
                pass_source = source
                context = replace(
                    context, deadline_monotonic=deadline, support_deadline_monotonic=deadline
                )

            def edit(request: EditRequest, instruction: CompiledEditorInstruction) -> EditorResult:
                if owned.cancelled.is_set() or context.cancel_requested():
                    return self._cancelled_result(request)
                if time.monotonic() >= context.deadline_monotonic:
                    raise TimeoutError("Gemini candidate deadline expired before transport")
                # Decision 35: a downscaling route sends a derived source; the durable
                # store is always revalidated against the reviewed source digest, and
                # QA P3-5 re-derives the planned downscale so no other image is sent.
                # The size multiple comes from the route's source geometry, exactly as
                # the pipeline derives it when planning the sent source.
                reviewed_source = self._revalidate(authorization, source_sha256=source_sha256)
                if not is_planned_sent_source(
                    request.source.data,
                    reviewed_source if pass_source is None else pass_source,
                    self._technical_profile.preservation,
                    size_multiple=route_size_multiple(self._source_geometry),
                ):
                    raise GeminiCorrectionRouteError("Gemini source changed")
                if request.capabilities != self._capabilities:
                    raise GeminiCorrectionRouteError("Gemini assembled capability changed")
                self._check_sent_mask(request)
                bounded = min(
                    self._request_timeout_seconds(),
                    context.deadline_monotonic - time.monotonic(),
                )
                if bounded <= 0:
                    raise TimeoutError("Gemini candidate deadline expired before transport")

                admission: DestinationDispatchAdmission | None = None

                def prepare_dispatch() -> None:
                    nonlocal admission
                    if context.cancel_requested():
                        raise GeminiCorrectionRouteError("Gemini candidate was cancelled")
                    assets = self._runtime_loader().load_request_assets(
                        authorization.job_id,
                        cloud_editor=True,
                        evaluated_at=datetime.now(UTC),
                    )
                    if (
                        not assets.request.policy.allow_cloud
                        or hashlib.sha256(assets.source_bytes).hexdigest() != source_sha256
                        or authorization.support_request.policy != assets.request.policy
                        or authorization.support_request.capabilities != self._capabilities
                    ):
                        raise GeminiCorrectionRouteError(
                            "Gemini source, policy or capability changed"
                        )
                    admission = self._registry.prepare_destination_dispatch(
                        authorization, destination_references=assets.references
                    )

                def validate_dispatch() -> None:
                    """Commit the synchronous SDK handoff (decision 176a).

                    Revocation observed at token admission, or cancellation/deadline
                    observed by this final guard, refuses dispatch. Already-admitted
                    work is not recalled: another thread may complete revocation
                    after token admission and before that one SDK invocation.
                    A cancel written only to the store by another process is checked
                    during preparation, not here. This is not an egress-owner gate.
                    """
                    if owned.cancelled.is_set() or dispatch_cancel_requested():
                        raise GeminiCorrectionRouteError("Gemini candidate was cancelled")
                    if (
                        time.monotonic() >= context.deadline_monotonic
                        or time.monotonic() >= context.support_deadline_monotonic
                    ):
                        raise GeminiCorrectionRouteError("Gemini candidate deadline expired")
                    if admission is None:
                        raise GeminiCorrectionRouteError("Gemini dispatch preparation missing")
                    self._registry.admit_destination_dispatch(admission, authorization)
                    # Recheck live controls after authority admission, still without a yield.
                    if owned.cancelled.is_set() or dispatch_cancel_requested():
                        raise GeminiCorrectionRouteError("Gemini candidate was cancelled")
                    if (
                        time.monotonic() >= context.deadline_monotonic
                        or time.monotonic() >= context.support_deadline_monotonic
                    ):
                        raise GeminiCorrectionRouteError("Gemini candidate deadline expired")

                async def run_call() -> EditorResult:
                    loop = asyncio.get_running_loop()
                    task = asyncio.create_task(
                        self._edit_once(
                            request,
                            instruction,
                            job_id=context.job_id,
                            timeout_seconds=float(bounded),
                            deadline=min(
                                context.deadline_monotonic, context.support_deadline_monotonic
                            ),
                            prepare=prepare_dispatch,
                            validate=validate_dispatch,
                        )
                    )
                    owned.register(loop, task)
                    try:
                        return await task
                    except asyncio.CancelledError:
                        return self._cancelled_result(request)
                    finally:
                        owned.clear()

                if not self._transport_slots.acquire(
                    deadline=context.deadline_monotonic,
                    cancelled=lambda: owned.cancelled.is_set() or context.cancel_requested(),
                ):
                    if owned.cancelled.is_set() or context.cancel_requested():
                        return self._cancelled_result(request)
                    raise TimeoutError("Gemini transport capacity deadline expired")
                try:
                    if owned.cancelled.is_set() or context.cancel_requested():
                        return self._cancelled_result(request)
                    self._revalidate(authorization, source_sha256=source_sha256)
                    return asyncio.run(run_call())
                finally:
                    self._transport_slots.release()

            assert sam is not None and visual is not None
            composer = ReviewedCorrectionComposer(
                route_resolver=lambda capabilities: (
                    CorrectionEditorRoute(
                        capabilities=self._capabilities,
                        editor=edit,
                        technical_profile=self._technical_profile,
                        visual_verifier=visual,
                        cancel_and_cleanup=owned.cancel,
                        verify_with_diagnostic_support=self._resolved.settings.editor.services[
                            self._service_id
                        ].verify_with_diagnostic_support,
                        source_geometry=self._source_geometry,
                        compiler=functools.partial(
                            self._compiler(),
                            glossary=require_optional_compiled_glossary(
                                getattr(self._resolved, "glossary", None)
                            ),
                        ),
                        # Decision 289a: a soft-guide route is mask-bound, never editor-placed.
                        editor_placed=editor_placed_verification(
                            self._resolved.settings, visual.complete_inline
                        )
                        if self._capabilities.mask_transport is MaskTransport.NONE
                        else None,
                    )
                    if capabilities == self._capabilities
                    else None
                ),
                sam_executor=adapt_external_sam_executor(sam.segment),
                min_host_contact_fraction=placement_host_contact_fraction(self._resolved.settings),
                host_contact_base_fraction=placement_host_contact_base_fraction(
                    self._resolved.settings
                ),
                optional_policy=optional_check_policy_from(self._resolved.settings),
                global_structure=global_structure_parameters_from(self._resolved.settings),
                global_structure_decides=global_structure_decides_from(self._resolved.settings),
                text_mark_shadow=text_shadow_from_settings(
                    self._resolved,
                    mark_scope=lambda: MarkJobScope(
                        job_id=context.job_id,
                        allow_cloud=authorization.support_request.policy.allow_cloud,
                        original_prompt_sha256=authorization.visual_context.original_prompt_sha256,
                        generated_source=authority.generated_source,
                        cancelled=lambda: owned.cancelled.is_set() or context.cancel_requested(),
                        dispatch_cancelled=lambda: (
                            owned.cancelled.is_set() or dispatch_cancel_requested()
                        ),
                    ),
                ),
                text_plan_sha256=verified_text_plan[0] if verified_text_plan else None,
            )
            support_remaining = context.support_deadline_monotonic - time.monotonic()
            if support_remaining <= 0:
                raise GeminiCorrectionRouteError("Gemini support deadline expired")
            support = replace(
                authorization.support_request,
                sam_timeout_seconds=min(
                    authorization.support_request.sam_timeout_seconds,
                    support_remaining,
                ),
                deadline_monotonic=context.support_deadline_monotonic,
                user_mask=verified_mask[0] if verified_mask else None,
            )
            try:
                support = attach_user_references(
                    support,
                    sendable_user_references(
                        self._registry,
                        authorization.job_id,
                        verified_references,
                        self._capabilities,
                    ),
                    cloud_route=True,
                )
            except UserReferenceError as error:
                raise GeminiCorrectionRouteError(error.code) from error
            multipass = run_reference_passes(
                composer=composer,
                registry=self._registry,
                authorization=authorization,
                resolved=self._resolved,
                support=support,
                service_id=self._service_id,
                visual=visual,
                deadline_monotonic=context.deadline_monotonic,
                cancelled=lambda: owned.cancelled.is_set() or context.cancel_requested(),
                select_transport_source=select_pass_source,
                single_pass_refusal=None
                if edit_references is None
                else OPENAI_EDIT_REFERENCES_UNSUPPORTED,
            )
            if multipass is not None:
                return multipass
            # R3-A3: a cloud route never receives a local bundle (D4); the overlay
            # records every drop and the result is capped. Identity when off.
            support, auto_references = prepare_auto_reference_support(
                registry=self._registry,
                authorization=authorization,
                support=support,
                resolved=self._resolved,
                service_id=self._service_id,
                capabilities=self._capabilities,
                deadline_monotonic=context.deadline_monotonic,
            )
            if edit_references is not None and auto_references is not None:
                raise VerifierSlotRefusalError(
                    f"{VERIFIER_SLOT_UNAVAILABLE}:{OPENAI_EDIT_REFERENCES_UNSUPPORTED}"
                )
            # R3-MERGED-VLM M3b: the first full-plan pass alone carries the bound edit rewrite
            # (the identity when the merged step is off); rounds below get ``support`` without it.
            first_support, _ = prepare_edit_rewrite_support(
                registry=self._registry,
                authorization=authorization,
                support=support,
                resolved=self._resolved,
                route_has_rewrite_form=True,
            )
            binding = composer.compose(
                context.authorization_id,
                first_support,
                auto_reference_store=(
                    self._registry.store if auto_references is not None else None
                ),
                external_cancel_requested=lambda: (
                    owned.cancelled.is_set() or context.cancel_requested()
                ),
                placement_authority=self._registry.resolve_placement(
                    authorization.job_id, actor_id=authorization.actor_id
                ),
            )
            # Assembly owns the support budget; subsequent stages own the candidate budget.
            work = binding.work.model_copy(
                update={"deadline_monotonic": context.deadline_monotonic}
            )
            if work.edit_request is not None:
                if edit_references is not None:
                    try:
                        edit_references.media.require_editor_references(
                            work.edit_request.references
                        )
                    except EditReferenceMediaError as refused:
                        raise VerifierSlotRefusalError(
                            f"{VERIFIER_SLOT_UNAVAILABLE}:{refused.code}"
                        ) from None
                if work.diagnostic_support_mask_png is None:
                    raise GeminiCorrectionRouteError("Gemini support diagnostics are missing")
                if (
                    self._capabilities.mask_transport in SOFT_MASK_TRANSPORTS
                    and self._soft_support(work.edit_request) != work.diagnostic_support_mask_png
                ):
                    raise GeminiCorrectionRouteError("Gemini soft guide differs from support")
                request = work.edit_request.model_copy(
                    update={"request_id": self._logical_edit_id(context)}
                )
                work = work.model_copy(update={"edit_request": request})
            first = finalize_auto_reference_result(
                binding.runner(work),
                auto_references,
                registry=self._registry,
                authorization=authorization,
                resolved=self._resolved,
                support=support,
                judge=None if auto_references is None else visual.complete_inline,
                owner_run_id=f"{context.job_id}.auto-reference-identity",
                deadline_monotonic=context.deadline_monotonic,
            )
            # Decision 282c: same-editor rounds re-edit only the failed edits.
            return run_edit_rounds(
                first=first,
                first_binding=binding,
                auto_references=auto_references,
                composer=composer,
                registry=self._registry,
                authorization=authorization,
                resolved=self._resolved,
                support=support,
                deadline_monotonic=context.deadline_monotonic,
                cancelled=lambda: owned.cancelled.is_set() or context.cancel_requested(),
                select_transport_source=select_pass_source,
                single_pass_user_references=edit_references is not None,
            )
        finally:
            try:
                owned.cancel()
            finally:
                with self._lock:
                    self._calls.pop(context.job_id, None)

    def cancel_and_cleanup(self, job_id: str) -> None:
        with self._lock:
            owned = self._calls.get(job_id)
        if owned is not None:
            owned.cancel()


def _cancelled_result(request: EditRequest) -> EditorResult:
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.CANCELLED,
        reason_codes=("gemini_candidate_cancelled",),
    )


__all__ = ["GeminiCorrectionRouteError", "GeminiCorrectionRouteExecutor", "gemini_logical_edit_id"]
