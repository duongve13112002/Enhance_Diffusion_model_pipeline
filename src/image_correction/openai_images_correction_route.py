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

from image_correction import best_effort_edit as effort
from image_correction.audit_plan import AuditPlan, EditOperationKind, RegionKind
from image_correction.auto_reference_execution import (
    attach_user_references,
    finalize_auto_reference_result,
    prepare_auto_reference_support,
)
from image_correction.best_effort_edit import BestEffortContext, BestEffortOutput
from image_correction.candidate_coordinator import (
    CandidateExecutionContext,
    CandidateRouteRefusalError,
)
from image_correction.composite_transport import is_planned_sent_source
from image_correction.config import (
    EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES,
    ResolvedRuntimeSettings,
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
from image_correction.correction_pipeline import CorrectionPipelineResult, SourceGeometryBounds
from image_correction.correction_runtime import CorrectionRequestAssets, DurableCorrectionRuntime
from image_correction.count_source_counter import editor_count_source_references
from image_correction.deterministic_composite import CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY
from image_correction.edit_compiler import CompiledEditorInstruction
from image_correction.edit_rewrite_execution import prepare_edit_rewrite_support
from image_correction.edit_rounds import run_edit_rounds
from image_correction.editor_contracts import (
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageRole,
    MaskTransport,
    RegionSupportKind,
)
from image_correction.editor_placed_exterior import editor_placed_verification
from image_correction.flux_prompt_tokens import FluxPromptTokenCounter, FluxPromptTokenizerError
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    OpenAIImagesEditConfig,
    compile_images_edit_instruction,
    openai_images_capabilities_from_config,
)
from image_correction.qwen_client import CredentialProvider
from image_correction.qwen_prompt_tokens import (
    QwenPromptCounter,
    QwenPromptError,
    prompt_sizing_plan,
)
from image_correction.reference_downscale import ReferenceCap
from image_correction.reference_pass_execution import run_reference_passes
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.sam3_client import Sam3ExternalClient
from image_correction.user_supplied_references import (
    UserReferenceError,
    UserSuppliedReference,
    sendable_user_references,
)
from image_correction.verifier_attestation import configured_verifier_rule
from image_correction.visual_composition import visual_pipeline_verifier_from_settings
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


def _editor_placed_add_plan(plan: AuditPlan) -> bool:
    """Whether a plan is the one job kind a capacity-one route serves (decision 300)."""

    return (
        bool(plan.regions)
        and bool(plan.edits)
        and all(region.kind is RegionKind.EDITOR_PLACED for region in plan.regions)
        and all(edit.operation is EditOperationKind.ADD for edit in plan.edits)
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
        prompt_token_counter: FluxPromptTokenCounter | QwenPromptCounter | None = None,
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
            or config.provider_id != images.provider_id
            or config.runtime_id != images.runtime_id
            or config.runtime_revision != images.runtime_revision
            or config.mask_encoding != images.mask_encoding
            or config.extension_fields != frozenset(images.extension_fields)
            or config.source_size_multiple != images.source_size_multiple
            or config.max_input_pixels != images.max_input_pixels
            or config.prompt_projection != images.prompt_projection
            or config.qwen_prompt_contract != images.qwen_prompt_contract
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
        # The route's evidence-bound envelope: both sides a multiple of the runtime's rule,
        # within the input pixel budget. A violating source is refused before any call.
        self._source_geometry = SourceGeometryBounds(
            min_side=multiple,
            max_side=config.max_input_pixels // multiple,
            max_pixels=config.max_input_pixels,
            size_multiple=multiple,
            # The adapter refuses any larger input image after it may already be
            # committed to this route; refusing here keeps the policy advanceable.
            # Decision 63: a capped route admits raw references up to its separate
            # ceiling, because the pipeline downscales them to the cap before transport.
            max_reference_pixels=(
                config.max_input_pixels
                if config.max_raw_reference_pixels is None
                else config.max_raw_reference_pixels
            ),
        )
        # Decision 55: references above the route's cap are downscaled by the pipeline
        # before transport, so a managed or remote provider receives the same bytes.
        # Decision 63: the decode bound is the raw ceiling itself. Preflight has admitted
        # every reference up to it, so a lower bound would refuse each one it admitted for
        # downscaling, and a higher one could never be reached.
        self._reference_cap = (
            None
            if config.reference_max_pixels is None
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
        if (
            config.requires_prompt_token_guard != (prompt_token_counter is not None)
            or (
                prompt_token_counter is not None
                and not isinstance(
                    prompt_token_counter, (FluxPromptTokenCounter, QwenPromptCounter)
                )
            )
            or (
                isinstance(prompt_token_counter, QwenPromptCounter)
                and (
                    config.qwen_prompt_contract is None
                    or prompt_token_counter.contract != config.qwen_prompt_contract
                )
            )
            or (
                isinstance(prompt_token_counter, FluxPromptTokenCounter)
                and (
                    prompt_token_counter.model_variant != config.model_variant
                    or config.flux_prompt_contract is None
                    or prompt_token_counter.limit != config.flux_prompt_contract.max_tokens
                    or prompt_token_counter.manifest_sha256
                    != config.flux_prompt_contract.manifest_sha256
                )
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
        )

    def _revalidate(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        source_sha256: str,
        user_mask_sink: list[bytes] | None = None,
        user_reference_sink: list[UserSuppliedReference] | None = None,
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
        assets = self._runtime_loader().load_request_assets(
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
        if user_mask_sink is not None and assets.user_mask is not None:
            user_mask_sink.append(assets.user_mask)
        if user_reference_sink is not None:
            user_reference_sink.extend(assets.user_references)
        return assets.source_bytes

    def _check_sent_source(self, request: EditRequest, reviewed_source: bytes) -> None:
        """Admit only the reviewed source or, on a downscaling route, its planned downscale.

        Decision 35: the pipeline sends a bicubic downscale of the reviewed source, and the
        composite re-derives it from the reviewed bytes to bind the raw candidate. QA P3-5:
        the sent bytes are re-derived here too, so no other image reaches the provider.
        """

        if not is_planned_sent_source(
            request.source.data,
            reviewed_source,
            self._technical_profile.preservation,
            size_multiple=self._source_geometry.size_multiple,
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit source changed")

    def _prompt_budget_refusal(
        self, request: EditRequest, instruction: CompiledEditorInstruction
    ) -> EditorResult | None:
        """The unsupported result of a prompt the route's token guard refuses, else ``None``."""

        if self._config.prompt_projection in {
            "flux_correction_compact_v1",
            "flux_reference_compact_v2",
        }:
            # R3-A1: the compiled instruction is the exact text sent.
            try:
                prompt = instruction.text
                fits = (
                    len(prompt) <= self._config.max_prompt_characters
                    and isinstance(self._prompt_token_counter, FluxPromptTokenCounter)
                    and (self._prompt_token_counter.fits(prompt))
                )
            except (TypeError, ValueError, FluxPromptTokenizerError):
                fits = False
            if not fits:
                return EditorResult(
                    request_id=request.request_id,
                    capability_id=request.capabilities.capability_id,
                    status=EditorResultStatus.UNSUPPORTED,
                    reason_codes=("flux_prompt_budget_unsupported",),
                )
        if self._config.model_variant == "qwen-image-2.1":
            try:
                counter = self._prompt_token_counter
                if not isinstance(counter, QwenPromptCounter):
                    raise ValueError("Qwen prompt counter is unavailable")
                sizes = [
                    (
                        request.source.descriptor.size.width,
                        request.source.descriptor.size.height,
                    ),
                    *(
                        (
                            reference.image.descriptor.size.width,
                            reference.image.descriptor.size.height,
                        )
                        for reference in request.references
                    ),
                ]
                sizing = prompt_sizing_plan(
                    counter.contract,
                    condition_sizes=sizes,
                    target_size=sizes[0],
                    max_side=self._config.max_input_pixels,
                    max_pixels=self._config.max_input_pixels,
                    max_reference_pixels=self._config.max_input_pixels
                    * self._config.max_reference_images,
                )
                counter.check(
                    instruction.text,
                    condition_sizes=sizes,
                    target_size=sizes[0],
                    max_prompt_characters=self._config.max_prompt_characters,
                    **({"sizing_plan": sizing} if sizing is not None else {}),
                )
            except (QwenPromptError, ValueError):
                return EditorResult(
                    request_id=request.request_id,
                    capability_id=request.capabilities.capability_id,
                    status=EditorResultStatus.UNSUPPORTED,
                    reason_codes=("qwen_prompt_budget_unsupported",),
                )
        return None

    def execute(self, context: CandidateExecutionContext) -> CorrectionPipelineResult:
        try:
            require_supported_cloud_logical_calls(
                "Images Edit cloud editor", context.max_logical_calls
            )
        except ValueError as exc:
            raise OpenAIImagesCorrectionRouteError(str(exc)) from exc
        authorization = self._registry.for_job_route(context.job_id, self._service_id)
        execution = self._resolved.settings.execution
        if (
            authorization is None
            or context.service_id != self._service_id
            or authorization.authorization_id != context.authorization_id
            or authorization.capability_id != context.capability_id
            or context.capability_id != self._capabilities.capability_id
            or context.max_safe_transport_attempts < 1
            or context.retry_ambiguous_outcomes
            or context.gpu_ids != execution.gpu_ids
            or context.max_gpu_workers != execution.max_gpu_workers
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit candidate controls changed")
        if self._editor_placed_only and not _editor_placed_add_plan(
            authorization.support_request.reviewed_plan.plan
        ):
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
        self._revalidate(
            authorization,
            source_sha256=source_sha256,
            user_mask_sink=verified_mask,
            user_reference_sink=verified_references,
        )
        owned = _OwnedImagesCall(wake_waiters=self._transport_slots.wake)
        with self._lock:
            if context.job_id in self._calls:
                raise OpenAIImagesCorrectionRouteError("Images Edit job already owns a call")
            self._calls[context.job_id] = owned
        try:
            sam = self._sam_client_factory()
            owned.own_cleanup(sam.close)
            runtime_settings = self._resolved.settings
            visual = visual_pipeline_verifier_from_settings(
                self._resolved,
                context=authorization.visual_context,
                reviewed_plan=authorization.support_request.reviewed_plan,
                authority=self._registry.resolve_authority(authorization),
                allow_cloud=authorization.support_request.policy.allow_cloud,
                escalation_job_id=context.job_id,
                named_edit_route_id=context.service_id,
                count_source_references=editor_count_source_references(
                    runtime_settings, authorization.support_request
                ),
            )
            owned.own_cleanup(visual.close)
            pass_source: bytes | None = None

            def select_pass_source(source: bytes, deadline: float) -> None:
                nonlocal pass_source, context
                pass_source = source
                context = replace(
                    context, deadline_monotonic=deadline, support_deadline_monotonic=deadline
                )

            def cancelled() -> bool:
                return owned.cancelled.is_set() or context.cancel_requested()

            def edit(request: EditRequest, instruction: CompiledEditorInstruction) -> EditorResult:
                if cancelled():
                    return _cancelled_result(request)
                if request.capabilities != self._capabilities:
                    raise OpenAIImagesCorrectionRouteError("Images Edit capability changed")
                if request.region_guide is not None or (
                    self._capabilities.mask_transport is MaskTransport.NONE
                    and request.native_mask is not None
                ):
                    raise OpenAIImagesCorrectionRouteError("Images Edit request gained a mask")
                if self._editor_placed_only and any(
                    region.support_kind is not RegionSupportKind.EDITOR_PLACED
                    for region in request.regions
                ):
                    raise CapacityOneRouteRefusalError(self._service_id, "request region")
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
                    reviewed_source = self._revalidate(authorization, source_sha256=source_sha256)
                    self._check_sent_source(
                        request, reviewed_source if pass_source is None else pass_source
                    )
                    bounded = min(
                        self._config.request_timeout_seconds,
                        context.deadline_monotonic - time.monotonic(),
                    )
                    if bounded <= 0:
                        raise TimeoutError("Images Edit deadline expired before transport")
                    budget_refusal = self._prompt_budget_refusal(request, instruction)
                    if budget_refusal is not None:
                        return budget_refusal
                    config = self._config.model_copy(
                        update={"request_timeout_seconds": float(bounded)}
                    )
                    if cancelled():
                        return _cancelled_result(request)
                    self._revalidate(authorization, source_sha256=source_sha256)
                    if time.monotonic() >= context.deadline_monotonic:
                        raise TimeoutError("Images Edit deadline expired before dispatch")
                    return asyncio.run(self._run_call(owned, config, request, instruction))
                finally:
                    self._transport_slots.release()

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
                optional_policy=optional_check_policy_from(self._resolved.settings),
                global_structure=global_structure_parameters_from(self._resolved.settings),
                global_structure_decides=global_structure_decides_from(self._resolved.settings),
            )
            support = replace(
                authorization.support_request,
                sam_timeout_seconds=min(
                    authorization.support_request.sam_timeout_seconds,
                    context.support_deadline_monotonic - time.monotonic(),
                ),
                deadline_monotonic=context.support_deadline_monotonic,
                user_mask=verified_mask[0] if verified_mask else None,
            )
            if support.sam_timeout_seconds <= 0:
                raise OpenAIImagesCorrectionRouteError("Images Edit support deadline expired")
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
                cancelled=cancelled,
                select_transport_source=select_pass_source,
            )
        finally:
            try:
                owned.cancel()
            finally:
                with self._lock:
                    self._calls.pop(context.job_id, None)

    def best_effort(self, context: BestEffortContext) -> BestEffortOutput:
        """One plan-less Images Edit call (R3-ALWAYS-IMAGE E5, E7, E8; decisions 375, 376, 384).

        No authorization, SAM or visual verifier exists for the job, so the request carries
        only the user's prompt and, for a masked job, exactly the request's mask on this
        route's own mask transport. The source geometry must already fit the route (nothing
        is downscaled here) and the request must be semantic with no reference. The caller
        proves the result against the stored source and mask and labels it ``unverified``.
        """

        try:
            require_supported_cloud_logical_calls(
                "Images Edit cloud editor", context.max_logical_calls
            )
        except ValueError as exc:
            raise OpenAIImagesCorrectionRouteError(str(exc)) from exc
        execution = self._resolved.settings.execution
        if (
            context.service_id != self._service_id
            or context.capability_id != self._capabilities.capability_id
            or context.max_safe_transport_attempts < 1
            or context.retry_ambiguous_outcomes
            or context.gpu_ids != execution.gpu_ids
            or context.max_gpu_workers != execution.max_gpu_workers
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit best-effort controls changed")
        if self._editor_placed_only:
            raise CapacityOneRouteRefusalError(self._service_id, "plan")
        if context.cancel_requested() or time.monotonic() >= context.deadline_monotonic:
            raise OpenAIImagesCorrectionRouteError("Images Edit best-effort deadline unavailable")
        assets = self._best_effort_assets(context.job_id)
        owned = _OwnedImagesCall(wake_waiters=self._transport_slots.wake)
        with self._lock:
            if context.job_id in self._calls:
                raise OpenAIImagesCorrectionRouteError("Images Edit job already owns a call")
            self._calls[context.job_id] = owned
        try:
            source = effort.image_payload(
                assets.source_bytes,
                image_id="best-effort-source",
                role=ImageRole.SOURCE,
                max_image_pixels=self._config.max_input_pixels,
            )
            multiple = self._source_geometry.size_multiple
            size = source.descriptor.size
            if (
                size.width % multiple
                or size.height % multiple
                or size.width * size.height > self._source_geometry.max_pixels
            ):
                raise OpenAIImagesCorrectionRouteError("Images Edit source geometry unsupported")
            request = effort.build_edit_request(
                job_id=context.job_id,
                prompt=assets.request.original_prompt,
                source=source,
                capabilities=self._capabilities,
                user_mask=assets.user_mask,
                max_image_pixels=self._config.max_input_pixels,
                allow_pose_change=assets.request.policy.allow_pose_change,
                allow_layout_change=assets.request.policy.allow_layout_change,
            )
            instruction = self._compile_instruction(request)

            def cancelled() -> bool:
                return owned.cancelled.is_set() or context.cancel_requested()

            if not self._transport_slots.acquire(
                deadline=context.deadline_monotonic, cancelled=cancelled
            ):
                if cancelled():
                    result = _cancelled_result(request)
                else:
                    raise ImagesEditAdmissionTimeoutError(
                        route_id=self._service_id, capacity=self._config.max_concurrent_requests
                    )
            else:
                try:
                    result = self._best_effort_dispatch(
                        context, owned, assets, request, instruction, cancelled
                    )
                finally:
                    self._transport_slots.release()
            return BestEffortOutput(
                result=result,
                source_sha256=hashlib.sha256(assets.source_bytes).hexdigest(),
                source_size=size,
                user_mask_sha256=(
                    None
                    if assets.user_mask is None
                    else hashlib.sha256(assets.user_mask).hexdigest()
                ),
                instruction_sha256=instruction.sha256,
                allow_pose_change=assets.request.policy.allow_pose_change,
                allow_layout_change=assets.request.policy.allow_layout_change,
            )
        finally:
            try:
                owned.cancel()
            finally:
                with self._lock:
                    self._calls.pop(context.job_id, None)

    def _best_effort_assets(self, job_id: str) -> CorrectionRequestAssets:
        """The re-verified stored inputs of a plan-less call; a forbidden shape is refused."""

        assets = self._runtime_loader().load_request_assets(
            job_id, cloud_editor=self._cloud_editor, evaluated_at=datetime.now(UTC)
        )
        policy = assets.request.policy
        if (
            (self._cloud_editor and not policy.allow_cloud)
            or policy.preservation_mode != "semantic"
            or assets.request.explicit_reference_ids
            or assets.references.editor_references
            # A plan-less call has no reference seam; user references are refused, never dropped.
            or assets.user_references
        ):
            raise OpenAIImagesCorrectionRouteError("Images Edit best-effort request is refused")
        return assets

    def _best_effort_dispatch(
        self,
        context: BestEffortContext,
        owned: _OwnedImagesCall,
        assets: CorrectionRequestAssets,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        cancelled: Callable[[], bool],
    ) -> EditorResult:
        if cancelled():
            return _cancelled_result(request)
        refusal = self._prompt_budget_refusal(request, instruction)
        if refusal is not None:
            return refusal
        bounded = min(
            self._config.request_timeout_seconds, context.deadline_monotonic - time.monotonic()
        )
        if bounded <= 0:
            raise TimeoutError("Images Edit deadline expired before transport")
        config = self._config.model_copy(update={"request_timeout_seconds": float(bounded)})
        # The inputs are re-verified immediately before dispatch, as on the planned path.
        fresh = self._best_effort_assets(context.job_id)
        if fresh.source_bytes != assets.source_bytes or fresh.user_mask != assets.user_mask:
            raise OpenAIImagesCorrectionRouteError("Images Edit best-effort inputs changed")
        if cancelled():
            return _cancelled_result(request)
        if time.monotonic() >= context.deadline_monotonic:
            raise TimeoutError("Images Edit deadline expired before dispatch")
        return asyncio.run(self._run_call(owned, config, request, instruction))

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
