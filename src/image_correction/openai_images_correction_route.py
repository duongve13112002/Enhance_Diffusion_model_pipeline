"""Reviewed, request-owned candidate execution through an OpenAI-compatible Images Edit route.

One executor serves any ``openai_images_edit`` route: a self-hosted vLLM-Omni or SGLang
Diffusion server, a third-party provider, or (planned for R2 WP12) the project's own
``editor-serve`` facade. Runtime differences live only in the route's validated
configuration and hash-bound capability evidence, never in branches here.
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from image_correction.audit_plan import AuditPlan, EditOperationKind, RegionKind
from image_correction.auto_reference_execution import (
    attach_user_references,
    finalize_auto_reference_result,
    prepare_auto_reference_support,
)
from image_correction.candidate_coordinator import (
    CandidateExecutionContext,
    CandidateRouteRefusalError,
    UnplannedInputs,
    read_unplanned_record,
)
from image_correction.candidate_text import text_scope_plan_digest, text_shadow_from_settings
from image_correction.cloud_mark_judge import MarkJobScope
from image_correction.composite_transport import is_planned_sent_source, plan_sent_edit
from image_correction.config import (
    EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES,
    LocalEditorSettings,
    ResolvedRuntimeSettings,
    placement_host_contact_base_fraction,
    placement_host_contact_fraction,
)
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    require_supported_cloud_logical_calls,
)
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    PipelineTechnicalVerifier,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_external_sam_executor,
    global_structure_decides_from,
    global_structure_parameters_from,
    optional_check_policy_from,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    SourceGeometryBounds,
    SupportStatus,
    route_capability_preflight,
    route_size_multiple,
)
from image_correction.correction_runtime import DurableCorrectionRuntime
from image_correction.count_source_counter import editor_count_source_references
from image_correction.csv_glossary import require_optional_compiled_glossary
from image_correction.deterministic_composite import (
    CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY,
    EDITOR_ENVELOPE_UNPROVEN,
    VERIFIER_SLOT_UNAVAILABLE,
    effective_preservation_strategy,
)
from image_correction.edit_compiler import CompiledEditorInstruction
from image_correction.edit_rewrite_execution import prepare_edit_rewrite_support
from image_correction.edit_rounds import run_edit_rounds
from image_correction.editor_contracts import (
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    MaskTransport,
    ReferenceSupport,
    RegionSupportKind,
)
from image_correction.editor_placed_exterior import editor_placed_verification
from image_correction.editor_projection import EditorTextPlan, unplanned_editor_text
from image_correction.editor_source_media import prepare_editor_source
from image_correction.global_edits import attested_global_removal_edit
from image_correction.masking import CandidateMaskSelection, build_edit_support
from image_correction.openai_edit_reference_media import (
    OPENAI_EDIT_REFERENCES_UNSUPPORTED,
    EditReferenceMediaError,
    LiveEditReferenceMedia,
    bind_route_edit_reference_media,
)
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    OpenAIImagesEditConfig,
    compile_images_edit_instruction,
    encode_route_mask,
    openai_images_capabilities_from_config,
)
from image_correction.planning_dispatch import (
    KEY_UNPLANNED_WITH_USER_SCOPE,
    MAX_EDITOR_DISPATCHES,
    REFUSED_RECORD_INVALID,
    REFUSED_SECOND_DISPATCH,
    REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
    UnplannedEditDispatch,
    build_unplanned_edit_request,
    enabled_extension_keys,
    enabled_generation_keys,
    record_keys_enabled,
    unplanned_instruction_fits,
)
from image_correction.prompt_budget import (
    PromptBudgetCounter,
    PromptBudgetFinding,
    SentEnvelope,
    counter_matches,
)
from image_correction.prompt_contract import PROMPT_BUDGET_UNSUPPORTED
from image_correction.qwen_client import CredentialProvider
from image_correction.reference_downscale import ReferenceCap, cap_request_references
from image_correction.reference_pass_execution import run_reference_passes
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.sam3_client import Sam3ExternalClient
from image_correction.user_supplied_references import (
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserReferenceError,
    UserSuppliedReference,
    sendable_user_references,
    user_reference_cloud_allowed,
    user_reference_id,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationReport,
)
from image_correction.verifier_attestation import configured_verifier_rule
from image_correction.visual_composition import visual_pipeline_verifier_from_settings
from image_correction.vlm_provider_ids import PROVIDER_OPENAI
from image_correction.wait_limits import bounded_wait

# Called with the route's prompt token counter as a keyword only on a guarded FLUX route.
AdapterFactory = Callable[..., AsyncOpenAIImagesEditorAdapter]

# Safety-bound (decision 56, WP12-B2b QA P3-4): a capacity-one endpoint answers a second
# concurrent request with 429, so waiting for its single slot here would silently
# serialize concurrent correction jobs. Configuration never orders such a route; the
# executor and its transport gate refuse one as well. The one exception (decision 299c)
# is the editor-placed primary of a primary-only placement job on the managed global
# projection (``RuntimeSettings.capacity_one_ordering_allowed``): the wait is then a
# bounded, typed client-side admission, never a silent queue. Decision 300 scopes it per
# job: such a route serves only an editor-placed ADD plan, and the executor refuses any
# other plan or request (``CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY``) besides the dispatch
# skip in ``route_ineligibility``.
_MIN_TRANSPORT_CAPACITY = 2


class OpenAIImagesCorrectionRouteError(RuntimeError):
    """A reviewed Images Edit route lost an exact safety or lifecycle binding."""


class EditorEnvelopeUnprovenError(CandidateRouteRefusalError):
    """The bound endpoint lacks a proved receiving edit envelope."""

    code = EDITOR_ENVELOPE_UNPROVEN


class CapacityOneRouteRefusalError(OpenAIImagesCorrectionRouteError, CandidateRouteRefusalError):
    """A capacity-one route refused a job other than an editor-placed ADD (decision 300).

    ``code`` names the refusal in a pipeline result that swallows the error, and in the
    coordinator's settlement when ``execute`` raises it (MASKFREE N2).
    """

    code = CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY

    def __init__(self, route_id: str, subject: str) -> None:
        self.route_id = route_id
        super().__init__(
            f"{CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY}: route {route_id!r} serves only an "
            f"editor-placed ADD ({subject})"
        )


class VerifierSlotRefusalError(OpenAIImagesCorrectionRouteError, CandidateRouteRefusalError):
    """No verifier slot was available before any editor work (edf1008b).

    Nothing was sent, so the coordinator settles the job under ``code``; the slot's own
    cause is only in the message.
    """

    code = VERIFIER_SLOT_UNAVAILABLE


class UnplannedRecordRefusalError(OpenAIImagesCorrectionRouteError, CandidateRouteRefusalError):
    """A plan-less dispatch did not re-verify against the store; nothing was sent."""

    code = REFUSED_RECORD_INVALID


class ImagesEditAdmissionTimeoutError(TimeoutError):
    """The route's bounded client-side admission expired before a slot opened."""

    reason = "images_edit_route_admission_timeout"

    def __init__(self, *, route_id: str, capacity: int) -> None:
        self.route_id = route_id
        self.capacity = capacity
        super().__init__(
            f"Images Edit transport capacity deadline expired "
            f"(route {route_id!r}, capacity {capacity})"
        )


class _TransportGate:
    """Share the route's bounded request capacity across request-owned event loops."""

    def __init__(self, capacity: int, *, allow_capacity_one: bool = False) -> None:
        if type(capacity) is not int or capacity < 1:
            raise ValueError("Images Edit transport capacity is invalid")
        if capacity < _MIN_TRANSPORT_CAPACITY and not allow_capacity_one:
            raise OpenAIImagesCorrectionRouteError(
                "a capacity-one Images Edit route never gets a waiting transport gate"
            )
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
                raise OpenAIImagesCorrectionRouteError("Images Edit lease accounting changed")
            self._active -= 1
            self._condition.notify_all()

    def wake(self) -> None:
        with self._condition:
            self._condition.notify_all()


@dataclass(slots=True)
class _OwnedImagesCall:
    """Thread-safe ownership of one job's async request and its cleanup callbacks."""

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


@dataclass(slots=True)
class _EditorAttempt:
    """What ``_send`` needs from one attempt: its ownership, deadline and own re-verification."""

    owned: _OwnedImagesCall
    context: CandidateExecutionContext
    # Re-verifies the stored inputs behind this very request; returns the reviewed source.
    revalidate: Callable[[EditRequest], bytes]
    global_removal_job: bool = False
    # The source a later reference pass sends instead of the reviewed one.
    pass_source: bytes | None = None
    editor_calls: int = 0

    def cancelled(self) -> bool:
        return self.owned.cancelled.is_set() or self.context.cancel_requested()


@dataclass(frozen=True, slots=True)
class _UnplannedWork:
    """One re-verified plan-less dispatch, rebuilt from the store."""

    descriptor: UnplannedEditDispatch
    request: EditRequest
    support_mask_png: bytes
    source: bytes
    user_mask: bytes | None
    keep_unchanged_requested: bool | None
    editor_text: EditorTextPlan | None
    allow_cloud: bool
    original_prompt_sha256: str


def _no_visual_report(*_args: object, **_kwargs: object) -> VerificationReport | None:
    """A plan-less dispatch has nothing to verify against, so it never has a visual report."""

    return None


def _editor_placed_add_plan(plan: AuditPlan) -> bool:
    """Whether a plan is the one job kind a capacity-one route serves (decision 300)."""

    return (
        bool(plan.regions)
        and bool(plan.edits)
        and all(region.kind is RegionKind.EDITOR_PLACED for region in plan.regions)
        and all(edit.operation is EditOperationKind.ADD for edit in plan.edits)
    )


def _global_removal_only_plan(plan: AuditPlan, attested_ids: frozenset[str]) -> bool:
    """Whether a plan is only decision-943 whole-image removals (the second job kind a
    capacity-one route serves): every edit a global ``object_remove`` over negatives that the
    authorization's bound attestation names."""

    requirements = {item.id: item for item in plan.requirements}
    return (
        bool(plan.edits)
        and all(
            attested_global_removal_edit(edit, requirements)
            and set(edit.requirement_ids) <= attested_ids
            for edit in plan.edits
        )
        and all(region.kind is RegionKind.GLOBAL for region in plan.regions)
    )


def listener_source_geometry(
    listener: LocalEditorSettings | None,
    *,
    max_input_pixels: int,
    max_raw_reference_pixels: int | None,
) -> SourceGeometryBounds | None:
    """Intersect the receiving edit listener's source envelope with its client limits."""
    if (
        listener is None
        or listener.source_min_side is None
        or listener.source_max_side is None
        or listener.source_max_pixels is None
        or listener.source_size_multiple is None
    ):
        return None
    return SourceGeometryBounds(
        min_side=listener.source_min_side,
        max_side=listener.source_max_side,
        max_pixels=min(listener.source_max_pixels, max_input_pixels),
        size_multiple=listener.source_size_multiple,
        max_reference_pixels=(
            max_input_pixels if max_raw_reference_pixels is None else max_raw_reference_pixels
        ),
    )


class OpenAIImagesCorrectionRouteExecutor:
    """Execute one evidence-bound Images Edit route and own its async call to completion."""

    def __init__(
        self,
        *,
        resolved: ResolvedRuntimeSettings,
        service_id: str,
        capabilities: EditorCapabilities,
        config: OpenAIImagesEditConfig,
        registry: ReviewedExecutionRegistry,
        runtime_loader: Callable[[], DurableCorrectionRuntime],
        technical_profile: TechnicalVerificationProfile,
        sam_client_factory: Callable[[], Sam3ExternalClient],
        credential_provider: CredentialProvider,
        adapter_factory: AdapterFactory = AsyncOpenAIImagesEditorAdapter,
        prompt_token_counter: PromptBudgetCounter | None = None,
    ) -> None:
        capacity_one_allowed = resolved.settings.capacity_one_ordering_allowed(service_id)
        if (
            isinstance(config, OpenAIImagesEditConfig)
            and config.max_concurrent_requests < _MIN_TRANSPORT_CAPACITY
            and not capacity_one_allowed
        ):
            raise OpenAIImagesCorrectionRouteError(
                "a capacity-one Images Edit route has no correction executor"
            )
        editor = resolved.settings.editor
        selected = editor.services.get(service_id)
        images = editor.openai_images_for_route(service_id)
        if (
            selected is None
            or images is None
            or selected.protocol != "openai_images_edit"
            or not selected.enabled
            or not isinstance(config, OpenAIImagesEditConfig)
            or config.model != selected.model_id
            or config.model != images.model
            or config.model_variant != images.model_variant
            or config.data_boundary != images.data_boundary
            or config.edit_source_orientation != images.edit_source_orientation
            or config.reference_transfer != images.reference_transfer
            or config.provider_id != images.provider_id
            or config.runtime_id != images.runtime_id
            or config.runtime_revision != images.runtime_revision
            or config.mask_encoding != images.mask_encoding
            or config.extension_fields != frozenset(images.extension_fields)
            or config.source_size_multiple != images.source_size_multiple
            or config.max_input_pixels != images.max_input_pixels
            or config.prompt_projection != images.prompt_projection
            or config.prompt_contract != images.prompt_contract
            or config.reference_max_pixels != images.reference_max_pixels
            or config.reference_size_policy != images.reference_size_policy
            or config.reference_long_side != images.reference_long_side
            or config.reference_max_aspect_error != images.reference_max_aspect_error
            or config.max_raw_reference_pixels != images.max_raw_reference_pixels
            or config.production_qualification != images.production_qualification
            or capabilities != openai_images_capabilities_from_config(config)
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit route identity differs")
        self._cloud_editor = editor.route_uses_cloud_boundary(service_id)
        if self._cloud_editor and not resolved.settings.policy.allow_cloud:
            raise OpenAIImagesCorrectionRouteError("third-party Images Edit needs cloud policy")
        if images.data_boundary in EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES and (
            selected.production_eligible or not selected.evaluation_only
        ):
            raise OpenAIImagesCorrectionRouteError("third-party Images Edit is evaluation-only")
        evidence = config.capability_evidence
        if selected.production_eligible and not (
            evidence.production_qualified
            and evidence.qualification_kind == "live_endpoint"
            and evidence.data_boundary == "self_hosted"
        ):
            raise OpenAIImagesCorrectionRouteError(
                "production Images Edit route lacks live endpoint qualification"
            )
        multiple = config.source_size_multiple
        self._listener = editor.managed_listener_for(images)
        self._source_geometry = listener_source_geometry(
            self._listener,
            max_input_pixels=config.max_input_pixels,
            max_raw_reference_pixels=config.max_raw_reference_pixels,
        )
        if self._source_geometry is None and config.reference_transfer is not None:
            self._source_geometry = SourceGeometryBounds(
                min_side=config.source_size_multiple,
                max_side=config.max_input_pixels // config.source_size_multiple,
                max_pixels=config.max_input_pixels,
                size_multiple=config.source_size_multiple,
                max_reference_pixels=min(
                    config.reference_transfer.max_decode_pixels,
                    config.max_raw_reference_pixels or config.reference_transfer.max_decode_pixels,
                ),
            )
        # Decision 55 keeps the pipeline cap for self-hosted routes. Hosted references
        # cross the permission gate as originals and the adapter applies the same route cap.
        # Decision 63: the decode bound is the raw ceiling itself. Preflight has admitted
        # every reference up to it, so a lower bound would refuse each one it admitted for
        # downscaling, and a higher one could never be reached.
        self._reference_cap = (
            None
            if config.reference_transfer is not None
            or config.reference_max_pixels is None
            or config.max_raw_reference_pixels is None
            or config.reference_size_policy is None
            else ReferenceCap(
                max_pixels=config.reference_max_pixels,
                size_multiple=multiple,
                max_decode_pixels=config.max_raw_reference_pixels,
                max_aspect_error=config.reference_max_aspect_error,
                size_policy=config.reference_size_policy,
                # Decision 349: no long side chosen refuses an over-bound reference.
                long_side=config.reference_long_side,
                shrink=config.reference_long_side is not None,
            )
        )
        if not callable(credential_provider) or not callable(adapter_factory):
            raise OpenAIImagesCorrectionRouteError("Images Edit route factories are invalid")
        # Decision 64: an external FLUX.2 Klein route counts every prompt with its approved
        # tokenizer before transport; a missing or foreign counter is a setup error here.
        if config.requires_prompt_token_guard != (prompt_token_counter is not None) or (
            prompt_token_counter is not None
            and not counter_matches(
                prompt_token_counter, config.prompt_contract, config.model_variant
            )
        ):
            raise OpenAIImagesCorrectionRouteError(
                "Images Edit route lacks its approved prompt token counter"
            )
        self._prompt_token_counter = prompt_token_counter
        self._resolved = resolved
        self._service_id = service_id
        self._capabilities = capabilities
        self._config = config
        self._registry = registry
        self._runtime_loader = runtime_loader
        self._technical_profile = technical_profile
        self._sam_client_factory = sam_client_factory
        self._credential_provider = credential_provider
        self._adapter_factory = adapter_factory
        self._transport_slots = _TransportGate(
            config.max_concurrent_requests, allow_capacity_one=capacity_one_allowed
        )
        self._editor_placed_only = resolved.settings.route_serves_editor_placed_only(service_id)
        self._lock = threading.Lock()
        self._calls: dict[str, _OwnedImagesCall] = {}

    def supports(self, job_id: str) -> bool:
        authorization = self._registry.for_job_route(job_id, self._service_id)
        return authorization is not None and authorization.capability_id == (
            self._capabilities.capability_id
        )

    def _compile_instruction(self, request: EditRequest) -> CompiledEditorInstruction:
        """Compile the route's exact sent prompt from the final ordered request (R3-A1)."""

        return compile_images_edit_instruction(
            request,
            projection=self._config.prompt_projection,
            reference_tag_style=self._config.reference_tag_style,
            glossary=require_optional_compiled_glossary(getattr(self._resolved, "glossary", None)),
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
            cloud_editor=self._cloud_editor,
            evaluated_at=datetime.now(UTC),
        )
        verifier_rule = configured_verifier_rule(self._resolved.settings.verification.provider_id)
        if verifier_rule is None:
            raise OpenAIImagesCorrectionRouteError("Verification provider is not allowlisted")
        if verifier_rule.cloud and not assets.request.policy.allow_cloud:
            raise OpenAIImagesCorrectionRouteError("Request policy forbids cloud verification")
        if (
            verifier_rule.cloud
            and any(item.required for item in assets.user_references)
            and not user_reference_cloud_allowed(
                assets.request.upstream_metadata,
                tuple(item.sha256 for item in assets.user_references),
            )
        ):
            raise OpenAIImagesCorrectionRouteError(USER_REFERENCES_CLOUD_NOT_ALLOWED)
        if (
            (self._cloud_editor and not assets.request.policy.allow_cloud)
            or hashlib.sha256(assets.source_bytes).hexdigest() != source_sha256
            or authorization.support_request.policy != assets.request.policy
            or authorization.support_request.capabilities != self._capabilities
        ):
            raise OpenAIImagesCorrectionRouteError(
                "Images Edit source, policy or capability changed"
            )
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
                    cloud_editor=self._cloud_editor,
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

    def _check_sent_source(self, request: EditRequest, reviewed_source: bytes) -> None:
        """Admit only the reviewed source or, on a downscaling route, its planned downscale.

        Decision 35: the pipeline sends a bicubic downscale of the reviewed source, and the
        composite re-derives it from the reviewed bytes to bind the raw candidate. QA P3-5:
        the sent bytes are re-derived here too, so no other image reaches the provider.
        """

        source_geometry = self._source_geometry
        if not is_planned_sent_source(
            request.source.data,
            reviewed_source,
            self._technical_profile.preservation,
            size_multiple=(
                self._config.source_size_multiple
                if source_geometry is None
                else source_geometry.size_multiple
            ),
            max_resolution=None if source_geometry is None else source_geometry.max_side,
            max_pixels=None if source_geometry is None else source_geometry.max_pixels,
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit source changed")

    def _prompt_budget_refusal(
        self, request: EditRequest, instruction: CompiledEditorInstruction
    ) -> EditorResult | None:
        """The unsupported result of a prompt the route's token guard refuses, else ``None``."""

        counter = self._prompt_token_counter
        if counter is None:
            return None
        # R3-A1: the compiled instruction is the exact text sent.
        sizes = [
            (request.source.descriptor.size.width, request.source.descriptor.size.height),
            *(
                (reference.image.descriptor.size.width, reference.image.descriptor.size.height)
                for reference in request.references
            ),
        ]
        listener = self._listener
        try:
            finding = counter.check_sent(
                instruction.text,
                sizes=sizes,
                max_prompt_characters=self._config.max_prompt_characters,
                envelope=(
                    SentEnvelope(
                        max_side=self._config.max_input_pixels,
                        max_pixels=self._config.max_input_pixels,
                        max_reference_pixels=self._config.max_input_pixels
                        * self._config.max_reference_images,
                    )
                    if listener is None
                    else SentEnvelope(
                        max_side=listener.source_max_side,
                        max_pixels=listener.source_max_pixels,
                        max_reference_pixels=listener.max_total_reference_pixels,
                    )
                ),
            )
        except (TypeError, ValueError):
            finding = PromptBudgetFinding("compile_failed")
        if finding is None:
            return None
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=(PROMPT_BUDGET_UNSUPPORTED,),
        )

    def _send(
        self,
        attempt: _EditorAttempt,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        """Send one editor request after every check that does not depend on having a plan.

        The one path to the provider, for a planned and a plan-less attempt alike, so no check
        can live in only one of them. The attempt's own ``revalidate`` runs twice: before the
        source comparison and again right before the call.
        """

        context, cancelled = attempt.context, attempt.cancelled
        if cancelled():
            return _cancelled_result(request)
        # Decision 1048 (Q5, safety-bound): a planning dispatch attempt sends at most one
        # editor request; any later call of the attempt is refused before transport.
        if context.single_editor_dispatch:
            if attempt.editor_calls >= MAX_EDITOR_DISPATCHES:
                return EditorResult(
                    request_id=request.request_id,
                    capability_id=request.capabilities.capability_id,
                    status=EditorResultStatus.UNSUPPORTED,
                    reason_codes=(REFUSED_SECOND_DISPATCH,),
                )
            attempt.editor_calls += 1
        if request.capabilities != self._capabilities:
            raise OpenAIImagesCorrectionRouteError("Images Edit capability changed")
        if request.region_guide is not None or (
            self._capabilities.mask_transport is MaskTransport.NONE
            and request.native_mask is not None
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit request gained a mask")
        if self._editor_placed_only and any(
            region.support_kind
            is not (
                RegionSupportKind.GLOBAL
                if attempt.global_removal_job
                else RegionSupportKind.EDITOR_PLACED
            )
            for region in request.regions
        ):
            raise CapacityOneRouteRefusalError(self._service_id, "request region")
        if (
            self._listener is not None
            and sum(
                reference.image.descriptor.size.width * reference.image.descriptor.size.height
                for reference in request.references
            )
            > self._listener.max_total_reference_pixels
        ):
            return EditorResult(
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                status=EditorResultStatus.UNSUPPORTED,
                reason_codes=("reference_pixel_budget_exceeded",),
            )
        if not self._transport_slots.acquire(
            deadline=context.deadline_monotonic, cancelled=cancelled
        ):
            if cancelled():
                return _cancelled_result(request)
            raise ImagesEditAdmissionTimeoutError(
                route_id=self._service_id, capacity=self._config.max_concurrent_requests
            )
        try:
            if cancelled():
                return _cancelled_result(request)
            reviewed_source = attempt.revalidate(request)
            self._check_sent_source(
                request,
                reviewed_source if attempt.pass_source is None else attempt.pass_source,
            )
            bounded = min(
                self._config.request_timeout_seconds,
                context.deadline_monotonic - time.monotonic(),
            )
            if bounded <= 0:
                raise TimeoutError("Images Edit deadline expired before transport")
            budget_refusal = (
                None
                if self._config.reference_transfer is not None and request.references
                else self._prompt_budget_refusal(request, instruction)
            )
            if budget_refusal is not None:
                return budget_refusal
            config = self._config.model_copy(update={"request_timeout_seconds": float(bounded)})
            if cancelled():
                return _cancelled_result(request)
            attempt.revalidate(request)
            if time.monotonic() >= context.deadline_monotonic:
                raise TimeoutError("Images Edit deadline expired before dispatch")
            return asyncio.run(self._run_call(attempt.owned, config, request, instruction))
        finally:
            self._transport_slots.release()

    def _controls_changed(self, context: CandidateExecutionContext) -> bool:
        """Whether the attempt's controls differ from this route's own configuration."""

        execution = self._resolved.settings.execution
        return (
            context.service_id != self._service_id
            or context.capability_id != self._capabilities.capability_id
            or context.max_safe_transport_attempts < 1
            or context.retry_ambiguous_outcomes
            or context.gpu_ids != execution.gpu_ids
            or context.max_gpu_workers != execution.max_gpu_workers
        )

    def _unplanned_editor_text(self, descriptor: UnplannedEditDispatch) -> EditorTextPlan | None:
        """The text record of a plan-less dispatch, from this route's profile (decision 1064)."""

        return unplanned_editor_text(
            self._resolved.settings,
            service_id=self._service_id,
            instruction=descriptor.instruction,
            reference_ids=tuple(user_reference_id(item.sha256) for item in descriptor.references),
        )

    def _unplanned_request(
        self,
        descriptor: UnplannedEditDispatch,
        *,
        request: CorrectionRequest | CorrectionRequestV06,
        source: bytes,
        user_mask: bytes | None,
        user_references: tuple[UserSuppliedReference, ...],
    ) -> tuple[EditRequest, bytes]:
        """The reviewed-canvas request of a plan-less dispatch and its support mask.

        The support is the user's own mask, or the full canvas of a whole-image scope. The user's
        references follow the source, as uploaded and in request order.
        """

        correction = self._resolved.settings.correction
        if correction is None:
            raise ValueError("correction settings are unavailable")
        size = request.source_size
        if user_mask is None:
            full = build_edit_support(
                CandidateMaskSelection("review_required", None, (), "no_candidates"),
                width=size.width,
                height=size.height,
                allow_global=True,
            ).mask
            if full is None:
                raise ValueError("whole-image support is unavailable")
            support = full.png
        else:
            support = user_mask
        built = build_unplanned_edit_request(
            descriptor,
            source_image_id=request.source_image_id,
            source=source,
            support_mask_png=support,
            editor_text=self._unplanned_editor_text(descriptor),
            allow_pose_change=request.policy.allow_pose_change,
            allow_layout_change=request.policy.allow_layout_change,
            capabilities=self._capabilities,
            max_image_pixels=size.width * size.height,
            reference_images=tuple(item.data for item in user_references),
            max_reference_pixels=correction.service.max_image_pixels,
        )
        return built, support

    def _unplanned_sent(self, request: EditRequest, user_mask: bytes | None) -> EditRequest:
        """The request the pipeline sends: itself, or its planned downscale on a composite route."""

        preservation = effective_preservation_strategy(self._technical_profile.preservation, None)
        if user_mask is None or not preservation.is_composite:
            return request
        geometry = self._source_geometry
        return plan_sent_edit(
            request,
            user_mask,
            preservation,
            size_multiple=route_size_multiple(geometry),
            max_resolution=None if geometry is None else geometry.max_side,
            max_pixels=None if geometry is None else geometry.max_pixels,
            user_mask_png=user_mask,
        ).request

    def unplanned_references_fit(
        self, descriptor: UnplannedEditDispatch, inputs: UnplannedInputs
    ) -> bool:
        """Check the roster and fixed media with zero editor calls.

        A self-hosted route requires uploads that already fit its reference geometry.
        Hosted derivatives are fitted at dispatch from the authorized original roster.
        """

        if not unplanned_instruction_fits(descriptor.instruction):
            # No request can carry this text, so nothing is decided about the references here:
            # ``unplanned_prompt_fits`` starts with the same rule and refuses the job by name.
            return True
        limit = inputs.request.policy.reference_budget(self._capabilities.max_reference_images)
        if inputs.user_references and (
            self._capabilities.reference_support is ReferenceSupport.NONE
            or len(inputs.user_references) > limit
        ):
            return False
        try:
            built, _ = self._unplanned_request(
                descriptor,
                request=inputs.request,
                source=inputs.source,
                user_mask=inputs.user_mask,
                user_references=inputs.user_references,
            )
            if self._reference_cap is not None:
                capped, _records = cap_request_references(built, self._reference_cap)
                if capped != built:
                    return False
            # A composite route may send a planned downscale of the source and the mask.
            sent = self._unplanned_sent(built, inputs.user_mask)
        except (RuntimeError, TypeError, ValueError):
            # Without references ``unplanned_prompt_fits`` builds the same request and refuses
            # the job by name, so only a job with references is refused here.
            return not inputs.user_references
        return self._sent_images_fit(sent)

    def _sent_images_fit(self, sent: EditRequest) -> bool:
        """The client's own image limits (``AsyncOpenAIImagesEditorAdapter``) on ``sent``."""

        config = self._config
        references = [item.image.descriptor for item in sent.references]
        try:
            source, _ = prepare_editor_source(
                sent, config.edit_source_orientation, max_image_pixels=config.max_input_pixels
            )
        except (OSError, ValueError):
            return False
        images = [source.descriptor]
        transfer = config.reference_transfer
        if transfer is None:
            images.extend(references)
        elif (
            sum(item.byte_count for item in references) > transfer.max_original_bytes
            or sum(item.size.width * item.size.height for item in references)
            > transfer.max_total_decode_pixels
        ):
            return False
        total = sum(item.byte_count for item in images)
        if sent.native_mask is not None:
            mask = sent.native_mask.image
            images.append(mask.descriptor)
            try:
                encoded = encode_route_mask(
                    mask.data,
                    encoding=config.mask_encoding,
                    width=mask.descriptor.size.width,
                    height=mask.descriptor.size.height,
                )
            except ValueError:
                return False
            if len(encoded) > config.max_input_image_bytes:
                return False
            # The client counts the encoded mask, never the project mask it was made from.
            total += len(encoded)
        if (
            total > config.max_total_input_bytes
            or any(item.byte_count > config.max_input_image_bytes for item in images)
            or any(item.size.width * item.size.height > config.max_input_pixels for item in images)
        ):
            return False
        return self._listener is None or (
            sum(item.size.width * item.size.height for item in references)
            <= self._listener.max_total_reference_pixels
        )

    def unplanned_prompt_fits(
        self, descriptor: UnplannedEditDispatch, inputs: UnplannedInputs
    ) -> bool:
        """Whether the user's whole instruction fits this route's prompt (zero editor calls).

        It compiles the exact text that would be sent and runs the send-time budget check on it;
        an instruction that does not fit is refused at admission, never cut.
        """

        if not unplanned_instruction_fits(descriptor.instruction):
            return False
        try:
            built, _ = self._unplanned_request(
                descriptor,
                request=inputs.request,
                source=inputs.source,
                user_mask=inputs.user_mask,
                user_references=inputs.user_references,
            )
            sent = self._unplanned_sent(built, inputs.user_mask)
            instruction = self._compile_instruction(sent)
            return len(instruction.text) <= self._config.max_prompt_characters and (
                (self._config.reference_transfer is not None and bool(sent.references))
                or self._prompt_budget_refusal(sent, instruction) is None
            )
        except (RuntimeError, TypeError, ValueError):
            # A token counter that cannot be set up (``PromptCounterSetupError``) proves no fit.
            return False

    def _revalidate_unplanned(
        self, context: CandidateExecutionContext, sent: EditRequest | None = None
    ) -> _UnplannedWork:
        """Re-verify a plan-less dispatch from the store, and the request about to be sent.

        Run at the start of the attempt and twice in ``_send``. Everything is read afresh: the
        record must be exactly what the stored request, source, mask, references and policy
        produce for this route, the permissions must still hold and ``sent`` must carry the
        original references. The hosted adapter fits them after this check.
        """

        settings = self._resolved.settings
        correction = settings.correction
        store = self._registry.store
        job = store.get_job(context.job_id)
        record = None if job is None else read_unplanned_record(store, job)
        if (
            job is None
            or record is None
            or correction is None
            or not correction.planning_dispatch.unplanned_with_user_scope
            or not record_keys_enabled(
                record,
                enabled_generation_keys(correction.planning_dispatch)
                | enabled_extension_keys(correction.planning_dispatch)
                | {KEY_UNPLANNED_WITH_USER_SCOPE},
            )
            or job.candidate_review_mode != "automatic"
            or job.state is not CorrectionJobState.CANDIDATE_RUNNING
            or record.descriptor.plan_id != context.authorization_id
            or record.descriptor.route_id != self._service_id
            or record.descriptor.capability_id != self._capabilities.capability_id
            or self._registry.for_job_route(context.job_id, self._service_id) is not None
        ):
            raise UnplannedRecordRefusalError("plan-less dispatch record does not re-verify")
        assets = self._runtime_loader().load_request_assets(
            context.job_id,
            cloud_editor=self._cloud_editor,
            evaluated_at=datetime.now(UTC),
        )
        descriptor, policy = record.descriptor, assets.request.policy
        if (
            hashlib.sha256(assets.source_bytes).hexdigest() != descriptor.source_sha256
            or (self._cloud_editor and not policy.allow_cloud)
            or tuple((item.sha256, item.subject) for item in assets.user_references)
            != tuple((item.sha256, item.subject) for item in descriptor.references)
            or (assets.user_mask is None and not settings.policy.allow_global_edit)
        ):
            raise UnplannedRecordRefusalError("plan-less dispatch inputs or permission changed")
        request, support = self._unplanned_request(
            descriptor,
            request=assets.request,
            source=assets.source_bytes,
            user_mask=assets.user_mask,
            user_references=assets.user_references,
        )
        if sent is not None and sent != self._unplanned_sent(request, assets.user_mask):
            raise UnplannedRecordRefusalError("plan-less dispatch request changed")
        return _UnplannedWork(
            descriptor=descriptor,
            request=request,
            support_mask_png=support,
            source=assets.source_bytes,
            user_mask=assets.user_mask,
            keep_unchanged_requested=policy.keep_unchanged,
            editor_text=self._unplanned_editor_text(descriptor),
            allow_cloud=policy.allow_cloud,
            original_prompt_sha256=hashlib.sha256(
                assets.request.original_prompt.encode("utf-8")
            ).hexdigest(),
        )

    def _execute_unplanned(self, context: CandidateExecutionContext) -> CorrectionPipelineResult:
        """Decision 1050 path B: one editor request on the user's own instruction and scope.

        No plan exists, so no SAM, reference pass, edit round or visual verifier runs: with no
        visual report the result gate can only end this attempt unverified. Preflight, compiler,
        composite, technical checks, result gate and ``_send`` are the planned path's own.
        """

        if not context.single_editor_dispatch or self._controls_changed(context):
            raise OpenAIImagesCorrectionRouteError("Images Edit candidate controls changed")
        if self._source_geometry is None:
            raise EditorEnvelopeUnprovenError(EDITOR_ENVELOPE_UNPROVEN)
        if self._editor_placed_only:
            raise CapacityOneRouteRefusalError(self._service_id, "plan-less dispatch")
        if context.cancel_requested() or time.monotonic() >= context.deadline_monotonic:
            raise OpenAIImagesCorrectionRouteError("Images Edit candidate deadline is unavailable")
        verified = self._revalidate_unplanned(context)
        owned = _OwnedImagesCall(wake_waiters=self._transport_slots.wake)
        with self._lock:
            if context.job_id in self._calls:
                raise OpenAIImagesCorrectionRouteError("Images Edit job already owns a call")
            self._calls[context.job_id] = owned
        try:
            attempt = _EditorAttempt(
                owned=owned,
                context=context,
                revalidate=lambda request: self._revalidate_unplanned(context, request).source,
            )
            preservation = self._technical_profile.preservation
            pipeline = CorrectionPipeline(
                editor=lambda request, instruction: self._send(attempt, request, instruction),
                compiler=self._compile_instruction,
                technical_verifier=PipelineTechnicalVerifier(
                    self._technical_profile,
                    diagnostic_support_mask_png=(
                        verified.support_mask_png
                        if self._resolved.settings.editor.services[
                            self._service_id
                        ].verify_with_diagnostic_support
                        else None
                    ),
                ),
                visual_verifier=_no_visual_report,
                preservation=preservation,
                capability_preflight=route_capability_preflight(self._source_geometry),
                keep_unchanged=self._technical_profile.keep_unchanged,
                cancel_requested=attempt.cancelled,
                size_multiple=route_size_multiple(self._source_geometry),
                reference_cap=self._reference_cap,
                reference_transfer_at_editor=self._config.reference_transfer is not None,
                optional_policy=optional_check_policy_from(self._resolved.settings),
                global_structure=global_structure_parameters_from(self._resolved.settings),
                global_structure_decides=global_structure_decides_from(self._resolved.settings),
                # A linked generation keeps its source proof with the reviewed plan this path does
                # not have, so an OpenAI grant that waits for that SOURCE refuses the call.
                text_mark_shadow=text_shadow_from_settings(
                    self._resolved,
                    mark_scope=lambda: MarkJobScope(
                        job_id=context.job_id,
                        allow_cloud=verified.allow_cloud,
                        original_prompt_sha256=verified.original_prompt_sha256,
                        cancelled=attempt.cancelled,
                        dispatch_cancelled=owned.cancelled.is_set,
                    ),
                ),
            )
            request = verified.request
            work = CorrectionPipelineInput(
                job_id=context.job_id,
                reviewed_plan=None,
                unplanned_dispatch=verified.descriptor,
                config_sha256=runtime_config_sha256(self._resolved),
                support_status=SupportStatus.READY,
                edit_request=request,
                diagnostic_support_mask_png=verified.support_mask_png,
                user_mask_png=verified.user_mask,
                keep_unchanged_requested=verified.keep_unchanged_requested,
                user_reference_ids=tuple(item.reference_id for item in request.references),
                requirements=tuple(
                    FrozenRequirement(requirement_id=item.requirement_id, mandatory=True)
                    for item in request.requirements
                ),
                preservation_goals=tuple(
                    FrozenPreservationGoal(preservation_id=item.preservation_id, mandatory=True)
                    for item in request.preservation
                ),
                # The only mode admission accepts, re-verified above through the policy digest.
                requested_preservation_mode="semantic",
                preservation_strategy=preservation.name,
                deadline_monotonic=context.deadline_monotonic,
            )
            work._editor_text = verified.editor_text
            return pipeline.run(work)
        finally:
            try:
                owned.cancel()
            finally:
                with self._lock:
                    self._calls.pop(context.job_id, None)

    def execute(self, context: CandidateExecutionContext) -> CorrectionPipelineResult:
        try:
            require_supported_cloud_logical_calls(
                "Images Edit cloud editor", context.max_logical_calls
            )
        except ValueError as exc:
            raise OpenAIImagesCorrectionRouteError(str(exc)) from exc
        if context.unplanned_dispatch:
            return self._execute_unplanned(context)
        authorization = self._registry.for_job_route(context.job_id, self._service_id)
        if (
            authorization is None
            or self._controls_changed(context)
            or authorization.authorization_id != context.authorization_id
            or authorization.capability_id != context.capability_id
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit candidate controls changed")
        if self._source_geometry is None:
            raise EditorEnvelopeUnprovenError(EDITOR_ENVELOPE_UNPROVEN)
        global_removal_job = False
        if self._editor_placed_only:
            reviewed = authorization.support_request.reviewed_plan.plan
            # Decision 943: the removal job kind needs both the plan shape and the request flag.
            global_removal_job = (
                authorization.support_request.policy.attested_global_removal
                and _global_removal_only_plan(
                    reviewed, authorization.audit_context.attested_requirement_ids
                )
            )
            if not _editor_placed_add_plan(reviewed) and not global_removal_job:
                raise CapacityOneRouteRefusalError(self._service_id, "plan")
        if (
            context.cancel_requested()
            or time.monotonic() >= context.deadline_monotonic
            or time.monotonic() >= context.support_deadline_monotonic
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit candidate deadline is unavailable")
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
        dispatch_cancel = context.dispatch_cancel_requested
        owned = _OwnedImagesCall(wake_waiters=self._transport_slots.wake)
        with self._lock:
            if context.job_id in self._calls:
                raise OpenAIImagesCorrectionRouteError("Images Edit job already owns a call")
            self._calls[context.job_id] = owned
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
                named_edit_route_id=context.service_id,
                count_source_references=editor_count_source_references(
                    runtime_settings, authorization.support_request
                ),
                cancel_requested=lambda: owned.cancelled.is_set() or context.cancel_requested(),
                dispatch_cancel_requested=None
                if dispatch_cancel is None
                else lambda: owned.cancelled.is_set() or dispatch_cancel(),
                openai_edit_references=edit_references,
            )
            owned.own_cleanup(visual.close)
            # Edf1008: no editor work without a verifier slot (fail before the GPU, not after).
            slot_refusal = visual.verification_slot_refusal()
            if slot_refusal is not None:
                raise VerifierSlotRefusalError(f"{VERIFIER_SLOT_UNAVAILABLE}:{slot_refusal}")
            single_dispatch = context.single_editor_dispatch
            attempt = _EditorAttempt(
                owned=owned,
                context=context,
                revalidate=lambda _request: self._revalidate(
                    authorization, source_sha256=source_sha256
                ),
                global_removal_job=global_removal_job,
            )
            cancelled = attempt.cancelled

            def select_pass_source(source: bytes, deadline: float) -> None:
                nonlocal context
                attempt.pass_source = source
                context = replace(
                    context, deadline_monotonic=deadline, support_deadline_monotonic=deadline
                )
                attempt.context = context

            def edit(request: EditRequest, instruction: CompiledEditorInstruction) -> EditorResult:
                return self._send(attempt, request, instruction)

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
                        reference_cap=self._reference_cap,
                        reference_transfer_at_editor=self._config.reference_transfer is not None,
                        compiler=self._compile_instruction,
                        # Decision 289a: only a mask-free route may run editor-placed ADDs.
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
                            owned.cancelled.is_set()
                            or (dispatch_cancel is not None and dispatch_cancel())
                        ),
                    ),
                ),
                text_plan_sha256=verified_text_plan[0] if verified_text_plan else None,
            )
            support_remaining = context.support_deadline_monotonic - time.monotonic()
            if support_remaining <= 0:
                raise OpenAIImagesCorrectionRouteError("Images Edit support deadline expired")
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
                    cloud_route=self._cloud_editor,
                )
            except UserReferenceError as error:
                raise OpenAIImagesCorrectionRouteError(error.code) from error
            # A planning dispatch is one single-pass request. Pass planning still runs, so every
            # refusal it owns (the per-request edit bound of decision 301d, the user-reference
            # budget of decision 506) applies unchanged; a plan that would need more than one
            # pass is refused before any editor call instead of being split or trimmed.
            single_pass_refusal = None
            if single_dispatch:
                single_pass_refusal = REFUSED_SINGLE_DISPATCH_UNSUPPORTED
            elif edit_references is not None:
                single_pass_refusal = OPENAI_EDIT_REFERENCES_UNSUPPORTED
            multipass = run_reference_passes(
                composer=composer,
                registry=self._registry,
                authorization=authorization,
                resolved=self._resolved,
                support=support,
                service_id=self._service_id,
                visual=visual,
                deadline_monotonic=context.deadline_monotonic,
                cancelled=cancelled,
                select_transport_source=select_pass_source,
                single_pass_refusal=single_pass_refusal,
            )
            if multipass is not None:
                return multipass
            # R3-A3: allocate the job's frozen automatic bundle to this route attempt;
            # the identity when references are off.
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
                # The SDXL CLIP string omits preservation text and has no room for a section.
                route_has_rewrite_form=self._config.prompt_projection != "sdxl_clip_v1",
            )
            binding = composer.compose(
                context.authorization_id,
                first_support,
                auto_reference_store=(
                    self._registry.store if auto_references is not None else None
                ),
                external_cancel_requested=cancelled,
                placement_authority=self._registry.resolve_placement(
                    authorization.job_id, actor_id=authorization.actor_id
                ),
            )
            # Assembly owns the support budget; subsequent stages own the candidate budget.
            work = binding.work.model_copy(
                update={"deadline_monotonic": context.deadline_monotonic}
            )
            if edit_references is not None and work.edit_request is not None:
                try:
                    edit_references.media.require_editor_references(work.edit_request.references)
                except EditReferenceMediaError as refused:
                    raise VerifierSlotRefusalError(
                        f"{VERIFIER_SLOT_UNAVAILABLE}:{refused.code}"
                    ) from None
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
            if single_dispatch:
                # Decision 1048: one dispatch, so no same-editor round follows the first.
                return first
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
                cancelled=cancelled,
                select_transport_source=select_pass_source,
                single_pass_user_references=edit_references is not None,
            )
        finally:
            try:
                owned.cancel()
            finally:
                with self._lock:
                    self._calls.pop(context.job_id, None)

    async def _run_call(
        self,
        owned: _OwnedImagesCall,
        config: OpenAIImagesEditConfig,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        adapter = (
            self._adapter_factory(config, self._credential_provider)
            if self._prompt_token_counter is None
            else self._adapter_factory(
                config,
                self._credential_provider,
                prompt_token_counter=self._prompt_token_counter,
            )
        )
        try:
            task = asyncio.create_task(adapter.edit(request, instruction))
            owned.register(asyncio.get_running_loop(), task)
            try:
                return await task
            except asyncio.CancelledError:
                return _cancelled_result(request)
            finally:
                owned.clear()
        finally:
            await adapter.close()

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
        reason_codes=("openai_images_candidate_cancelled",),
    )


__all__ = ["OpenAIImagesCorrectionRouteError", "OpenAIImagesCorrectionRouteExecutor"]
