"""Production composition for reviewed correction API executions."""

from __future__ import annotations

import io
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal, cast

from PIL import Image

from image_correction.audit_plan import EditOperationKind
from image_correction.candidate_text import TextMarkShadow
from image_correction.correction_api import ReviewedCorrectionBinding
from image_correction.correction_jobs import CorrectionJobStore
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    EditorExecutor,
    InstructionCompiler,
    SourceGeometryBounds,
    SupportStatus,
    TechnicalVerifier,
    VisualVerifier,
    route_capability_preflight,
    route_size_multiple,
)
from image_correction.csv_glossary import CompiledGlossary, require_optional_compiled_glossary
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    CandidateColorMetadata,
    CompositeRefusalError,
    PreservationStrategy,
    PreservationStrategyName,
    decode_support_mask,
    resize_mask,
)
from image_correction.edit_compiler import CompiledEditorInstruction, compile_edit_instruction
from image_correction.editor_contracts import (
    CanvasMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImagePayload,
    RegionSupportKind,
)
from image_correction.editor_placed_exterior import EditorPlacedVerification
from image_correction.global_structure_metrics import GlobalStructureParameters
from image_correction.keep_unchanged import KeepUnchangedLimits, require_opencv
from image_correction.masking import combine_masks, encode_binary_mask
from image_correction.preservation_metric import PreservationMetricBinding
from image_correction.reference_downscale import ReferenceCap
from image_correction.reference_multipass import ReferencePassExecution, retarget_pass_source
from image_correction.result_gate import BLOCK_OPTIONAL_CHECKS, OptionalCheckPolicy
from image_correction.sam3_contracts import SamResponse, SamWorkItem
from image_correction.support_assembly import (
    SamSupportExecutor,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.technical_verifier import (
    TechnicalVerificationReport,
    TechnicalVerificationRequest,
    verify_raw_candidate,
)
from image_correction.verification_contracts import VerificationReport


@dataclass(frozen=True, slots=True)
class TechnicalVerificationProfile:
    """Application-owned limits and thresholds for raw-candidate verification."""

    max_candidate_bytes: int
    max_image_pixels: int
    # The route's explicit ``correction.preservation`` strategy; there is no default.
    preservation: PreservationStrategy
    outside_support_mode: Literal["off", "report", "gate"]
    max_outside_support_change_ratio: float
    max_protected_change_ratio: float
    pixel_change_threshold: int
    fixed_canvas_width: int | None
    fixed_canvas_height: int | None
    preservation_metric: PreservationMetricBinding | None
    protected_mask_png: bytes | None = None
    keep_unchanged: KeepUnchangedLimits | None = None

    def __post_init__(self) -> None:
        if self.outside_support_mode not in {"off", "report", "gate"}:
            raise ValueError("outside-support verification mode is invalid")
        if self.preservation_metric is not None:
            if not isinstance(self.preservation_metric, PreservationMetricBinding):
                raise TypeError("preservation metric binding is invalid")
            manifest = self.preservation_metric.calibration_manifest_sha256
            if self.outside_support_mode == "off" or (
                (self.outside_support_mode == "gate") != (manifest is not None)
            ):
                raise ValueError("preservation metric binding disagrees with the verification mode")
        if type(self.max_candidate_bytes) is not int or self.max_candidate_bytes < 1:
            raise ValueError("technical candidate byte bound is invalid")
        if type(self.max_image_pixels) is not int or self.max_image_pixels < 1:
            raise ValueError("technical image pixel bound is invalid")
        for value in (
            self.max_outside_support_change_ratio,
            self.max_protected_change_ratio,
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 <= value <= 1
            ):
                raise ValueError("technical change-ratio bound is invalid")
        if (
            type(self.pixel_change_threshold) is not int
            or not 0 <= self.pixel_change_threshold <= 255
        ):
            raise ValueError("technical pixel-change threshold is invalid")
        if (self.fixed_canvas_width is None) != (self.fixed_canvas_height is None):
            raise ValueError("fixed canvas dimensions must be configured together")
        if self.fixed_canvas_width is not None and (
            type(self.fixed_canvas_width) is not int
            or type(self.fixed_canvas_height) is not int
            or self.fixed_canvas_width < 1
            or self.fixed_canvas_height < 1
            or self.fixed_canvas_width * self.fixed_canvas_height > self.max_image_pixels
        ):
            raise ValueError("fixed canvas dimensions are invalid")
        if self.protected_mask_png is not None and type(self.protected_mask_png) is not bytes:
            raise ValueError("protected mask must be immutable bytes")
        if not isinstance(self.preservation, PreservationStrategy):
            raise TypeError("technical preservation strategy is invalid")
        if self.preservation.is_composite and (
            self.preservation.max_final_bytes != self.max_candidate_bytes
            or self.preservation.max_image_pixels != self.max_image_pixels
        ):
            raise ValueError("composite bounds must equal the route's technical bounds")


class PipelineTechnicalVerifier:
    """Map an editor result into the deterministic technical verifier contract."""

    def __init__(
        self,
        profile: TechnicalVerificationProfile,
        *,
        diagnostic_support_mask_png: bytes | None = None,
    ) -> None:
        if not isinstance(profile, TechnicalVerificationProfile):
            raise TypeError("profile must be a TechnicalVerificationProfile")
        self._profile = profile
        self._diagnostic_support_mask_png = diagnostic_support_mask_png

    def __call__(
        self,
        request: EditRequest,
        result: EditorResult,
        *,
        final_candidate: ImagePayload | None = None,
        composite_support_mask_png: bytes | None = None,
        raw_support_mask_png: bytes | None = None,
        diagnostic_support_mask_png: bytes | None = None,
        postprocessed_candidate: ImagePayload | None = None,
    ) -> TechnicalVerificationReport:
        raw = result.candidate
        if result.status is not EditorResultStatus.COMPLETED or raw is None:
            raise ValueError("technical verification requires one completed raw candidate")
        if (final_candidate is None) != (composite_support_mask_png is None):
            raise ValueError("a composite final and its support mask are required together")
        if final_candidate is not None:
            if raw_support_mask_png is not None:
                raise ValueError("a composite final is checked on the reviewed canvas only")
            return self._verify_composite_final(
                request, final_candidate, composite_support_mask_png
            )
        if raw_support_mask_png is not None and not self._profile.preservation.is_composite:
            raise ValueError("a sent-canvas support mask requires the composite strategy")
        candidate = raw if postprocessed_candidate is None else postprocessed_candidate
        width, height = _expected_canvas(request, self._profile)
        native_mask = request.native_mask
        # Decisions 30 and 35: a dilated or downscaled route checks its raw candidate
        # against the exact mask it sent, on the sent canvas.
        support_mask = (
            raw_support_mask_png
            if raw_support_mask_png is not None
            else diagnostic_support_mask_png
            if diagnostic_support_mask_png is not None
            else native_mask.image.data
            if native_mask is not None
            else self._diagnostic_support_mask_png
        )
        global_edit = any(
            region.support_kind is RegionSupportKind.GLOBAL for region in request.regions
        )
        # Decision 289a: any mask here would contradict the editor-placed request and is
        # refused by the verifier request (fail closed), never silently dropped.
        editor_placed = any(
            region.support_kind is RegionSupportKind.EDITOR_PLACED for region in request.regions
        )
        return verify_raw_candidate(
            TechnicalVerificationRequest(
                source_bytes=request.source.data,
                candidate_bytes=candidate.data,
                expected_source_sha256=request.source.descriptor.sha256,
                claimed_candidate_sha256=candidate.descriptor.sha256,
                claimed_candidate_media_type=candidate.descriptor.media_type.value,
                expected_width=width,
                expected_height=height,
                max_candidate_bytes=self._profile.max_candidate_bytes,
                max_image_pixels=self._profile.max_image_pixels,
                support_mask_png=support_mask,
                protected_mask_png=self._protected_mask_for_canvas(
                    width=width,
                    height=height,
                    sent_transformed=raw_support_mask_png is not None,
                ),
                global_edit=global_edit,
                outside_support_mode=self._profile.outside_support_mode,
                pixel_change_threshold=self._profile.pixel_change_threshold,
                max_outside_support_change_ratio=(self._profile.max_outside_support_change_ratio),
                max_protected_change_ratio=self._profile.max_protected_change_ratio,
                preservation_metric=self._profile.preservation_metric,
                editor_placed=editor_placed,
            )
        )

    def _verify_composite_final(
        self,
        request: EditRequest,
        final: ImagePayload,
        support_mask_png: bytes | None,
    ) -> TechnicalVerificationReport:
        """Check a composite final on the source canvas with zero outside tolerance.

        The zero pixel threshold and zero outside ratio are safety-bound: the composite
        is accepted only when no decoded pixel outside the support mask differs.
        """

        if not self._profile.preservation.is_composite:
            raise ValueError("a composite final requires the deterministic_composite strategy")
        if request.canvas.mode is CanvasMode.FIXED_SIZE:
            raise ValueError("a composite final requires the source canvas")
        size = request.source.descriptor.size
        return verify_raw_candidate(
            TechnicalVerificationRequest(
                source_bytes=request.source.data,
                candidate_bytes=final.data,
                expected_source_sha256=request.source.descriptor.sha256,
                claimed_candidate_sha256=final.descriptor.sha256,
                claimed_candidate_media_type=final.descriptor.media_type.value,
                expected_width=size.width,
                expected_height=size.height,
                max_candidate_bytes=self._profile.max_candidate_bytes,
                max_image_pixels=self._profile.max_image_pixels,
                support_mask_png=support_mask_png,
                protected_mask_png=self._profile.protected_mask_png,
                global_edit=False,
                outside_support_mode="gate",
                pixel_change_threshold=0,
                max_outside_support_change_ratio=0.0,
                max_protected_change_ratio=self._profile.max_protected_change_ratio,
            )
        )

    def _protected_mask_for_canvas(
        self,
        *,
        width: int,
        height: int,
        sent_transformed: bool,
    ) -> bytes | None:
        protected = self._profile.protected_mask_png
        if protected is None or not sent_transformed:
            return protected
        try:
            with Image.open(io.BytesIO(protected)) as image:
                if image.format != "PNG":
                    return protected
                mask_width, mask_height = image.size
                if (mask_width, mask_height) == (width, height):
                    return protected
                if mask_width * mask_height > self._profile.max_image_pixels:
                    return protected
            decoded = decode_support_mask(protected, width=mask_width, height=mask_height)
            return encode_binary_mask(resize_mask(decoded.image, (width, height)))
        except (CompositeRefusalError, OSError, ValueError):
            return protected


def preservation_strategy_from_settings(
    settings: object,
    *,
    max_final_bytes: int,
    max_image_pixels: int,
) -> PreservationStrategy:
    """Map one route's validated ``correction.preservation`` entry exactly."""

    from image_correction.config import CorrectionPreservationSettings

    if not isinstance(settings, CorrectionPreservationSettings):
        raise TypeError("route preservation settings are invalid")
    name = PreservationStrategyName(settings.strategy)
    if name is PreservationStrategyName.NATIVE_ONLY:
        if settings.mask_dilation_scope != "all":
            raise ValueError("native_only preservation cannot use a selective dilation scope")
        return NATIVE_ONLY_PRESERVATION
    if settings.candidate_color_metadata is None:
        raise ValueError("deterministic composite requires a candidate colour declaration")
    return PreservationStrategy(
        name=name,
        inner_feather_px=settings.inner_feather_px,
        png_compress_level=settings.png_compress_level,
        max_final_bytes=max_final_bytes,
        max_image_pixels=max_image_pixels,
        max_feather_pixel_passes=settings.max_feather_pixel_passes,
        candidate_color_metadata=CandidateColorMetadata(settings.candidate_color_metadata),
        restore_resample=settings.restore_resample,
        source_resample=settings.source_resample,
        mask_dilation_px=settings.mask_dilation_px,
        max_resolution=settings.max_resolution,
        mask_dilation_scope=(
            settings.mask_dilation_scope
            if isinstance(settings.mask_dilation_scope, str)
            else tuple(EditOperationKind(kind) for kind in settings.mask_dilation_scope)
        ),
    )


def optional_check_policy_from(settings: object) -> OptionalCheckPolicy:
    """Map ``correction.review`` optional-check settings exactly (decision 319(3))."""

    from image_correction.config import RuntimeSettings

    if not isinstance(settings, RuntimeSettings) or settings.correction is None:
        raise TypeError("optional check policy needs correction runtime settings")
    review = settings.correction.review
    return OptionalCheckPolicy(
        unverifiable=review.optional_check_policy, violated=review.optional_violation_policy
    )


def global_structure_parameters_from(settings: object) -> GlobalStructureParameters:
    """The profile's ``correction.global_structure`` block, exactly (R-028, decision 512)."""

    from image_correction.config import RuntimeSettings

    if not isinstance(settings, RuntimeSettings) or settings.correction is None:
        raise TypeError("global structure parameters need correction runtime settings")
    return settings.correction.global_structure


def global_structure_decides_from(settings: object) -> bool:
    """True only when the profile selects ``structure_verified`` (R-028, decision 512).

    Otherwise the pixel verdict is recorded in the receipt and changes no outcome.
    """

    from image_correction.config import RuntimeSettings

    if not isinstance(settings, RuntimeSettings) or settings.correction is None:
        raise TypeError("global structure mode needs correction runtime settings")
    return settings.correction.review.automatic_global_pass == "structure_verified"


def technical_profiles_from_runtime(
    resolved: object,
) -> dict[str, TechnicalVerificationProfile]:
    """Map every configured route's deterministic candidate limits exactly."""

    from image_correction.config import ResolvedRuntimeSettings

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    correction = resolved.settings.correction
    if correction is None:
        raise ValueError("correction runtime is not configured")
    for service_id, preservation in correction.preservation.items():
        require_opencv(
            preservation.keep_unchanged,
            setting_path=f"correction.preservation.{service_id}.keep_unchanged.enabled",
        )
    return {
        service_id: TechnicalVerificationProfile(
            max_candidate_bytes=profile.max_candidate_bytes,
            max_image_pixels=profile.max_image_pixels,
            preservation=preservation_strategy_from_settings(
                correction.preservation[service_id],
                max_final_bytes=profile.max_candidate_bytes,
                max_image_pixels=profile.max_image_pixels,
            ),
            outside_support_mode=profile.outside_support_mode,
            keep_unchanged=KeepUnchangedLimits(
                correction.preservation[service_id].keep_unchanged,
                profile.max_image_pixels,
                profile.max_candidate_bytes,
            ),
            max_outside_support_change_ratio=(profile.max_outside_support_change_ratio),
            max_protected_change_ratio=profile.max_protected_change_ratio,
            pixel_change_threshold=profile.pixel_change_threshold,
            fixed_canvas_width=profile.fixed_canvas_width,
            fixed_canvas_height=profile.fixed_canvas_height,
            preservation_metric=(
                None
                if profile.preservation_metric is None
                else PreservationMetricBinding(
                    parameters=profile.preservation_metric.parameters,
                    calibration_manifest_sha256=(
                        None
                        if profile.preservation_metric.calibration is None
                        else profile.preservation_metric.calibration.manifest_sha256
                    ),
                )
            ),
        )
        for service_id, profile in correction.technical_verification.items()
    }


@dataclass(frozen=True, slots=True)
class CorrectionEditorRoute:
    """One exact capability route with request-scoped lifecycle controls."""

    capabilities: EditorCapabilities
    editor: EditorExecutor
    technical_profile: TechnicalVerificationProfile
    visual_verifier: VisualVerifier
    cancel_and_cleanup: Callable[[], None]
    verify_with_diagnostic_support: bool
    source_geometry: SourceGeometryBounds | None = None
    # An instruction-only route has no native mask; its outside-support check then uses
    # the assembled diagnostic support mask instead of reporting it unverifiable.
    # R2 WP12-B2b decision 55: the route's per-reference pixel cap, or None.
    reference_cap: ReferenceCap | None = None
    compiler: InstructionCompiler = compile_edit_instruction
    # Decisions 289a/291a: the editor-placed pass policy of a mask-free route, or None.
    editor_placed: EditorPlacedVerification | None = None
    reference_transfer_at_editor: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.capabilities, EditorCapabilities):
            raise TypeError("route capabilities are invalid")
        if self.editor_placed is not None and not isinstance(
            self.editor_placed, EditorPlacedVerification
        ):
            raise TypeError("route editor-placed verification is invalid")
        if self.reference_cap is not None and not isinstance(self.reference_cap, ReferenceCap):
            raise TypeError("route reference cap is invalid")
        if type(self.verify_with_diagnostic_support) is not bool:
            raise TypeError("route diagnostic-support flag is invalid")
        if self.source_geometry is not None and not isinstance(
            self.source_geometry, SourceGeometryBounds
        ):
            raise TypeError("route source geometry is invalid")
        if not callable(self.editor):
            raise TypeError("route editor must be callable")
        if not callable(self.compiler):
            raise TypeError("route compiler must be callable")
        if not isinstance(self.technical_profile, TechnicalVerificationProfile):
            raise TypeError("route technical profile is invalid")
        if not callable(self.visual_verifier):
            raise TypeError("route visual verifier must be callable")
        if not callable(self.cancel_and_cleanup):
            raise TypeError("route cleanup must be callable")


EditorRouteResolver = Callable[[EditorCapabilities], CorrectionEditorRoute | None]


class _ContractEditorAdapter:
    """Bind a contract-native managed or external editor to the compiled pipeline."""

    def __init__(
        self,
        edit: Callable[[EditRequest], EditorResult],
        *,
        glossary: CompiledGlossary | None = None,
    ) -> None:
        self._edit = edit
        self._glossary = require_optional_compiled_glossary(glossary)

    def __call__(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        if instruction != compile_edit_instruction(request, glossary=self._glossary):
            raise ValueError("compiled editor instruction identity changed")
        return self._edit(request)


def adapt_contract_editor(
    edit: Callable[[EditRequest], EditorResult],
    *,
    glossary: CompiledGlossary | None = None,
) -> EditorExecutor:
    """Adapt either editor service/client while preserving exact instruction binding."""

    if not callable(edit):
        raise TypeError("editor callable is invalid")
    return _ContractEditorAdapter(
        edit,
        glossary=require_optional_compiled_glossary(glossary),
    )


class _ExternalSamTimeoutAdapter:
    """Apply assembly's remaining deadline to clients with request-owned timeouts."""

    def __init__(self, segment: Callable[[SamWorkItem], SamResponse]) -> None:
        self._segment = segment

    def segment(self, work_item: SamWorkItem, *, timeout_seconds: float) -> SamResponse:
        timeout = min(work_item.request.timeout_seconds, timeout_seconds)
        bounded = SamWorkItem(
            request=work_item.request.model_copy(update={"timeout_seconds": float(timeout)}),
            image_bytes=work_item.image_bytes,
            deadline_monotonic=work_item.deadline_monotonic,
        )
        return self._segment(bounded)


def adapt_external_sam_executor(
    segment: Callable[[SamWorkItem], SamResponse],
) -> SamSupportExecutor:
    """Adapt an external SAM client without changing the provider-neutral wire contract."""

    if not callable(segment):
        raise TypeError("external SAM segment callable is invalid")
    return _ExternalSamTimeoutAdapter(segment)


class ReviewedCorrectionComposer:
    """Assemble reviewed support and bind an exact runtime route for the API."""

    def __init__(
        self,
        *,
        route_resolver: EditorRouteResolver,
        sam_executor: SamSupportExecutor | None = None,
        min_host_contact_fraction: float | None = None,
        host_contact_base_fraction: float | None,
        optional_policy: OptionalCheckPolicy = BLOCK_OPTIONAL_CHECKS,
        global_structure: GlobalStructureParameters | None = None,
        global_structure_decides: bool = False,
        text_mark_shadow: TextMarkShadow | None = None,
        text_plan_sha256: str | None = None,
    ) -> None:
        """``min_host_contact_fraction`` is the configured placement host contact
        (``placement_host_contact_fraction``); None routes hosted placements to review.
        ``host_contact_base_fraction`` is required and is
        ``placement_host_contact_base_fraction(settings)`` in production; an explicit None
        (placement not configured) selects the neutral full-box check (``1.0``).
        ``optional_policy`` is ``optional_check_policy_from(settings)`` in production.
        ``global_structure`` is ``global_structure_parameters_from(settings)`` in production;
        None gathers no pixel structure evidence, so a global edit can never auto-pass.
        ``global_structure_decides`` is ``global_structure_decides_from(settings)``: false records
        the pixel verdict only.
        """

        if not callable(route_resolver):
            raise TypeError("editor route resolver must be callable")
        resolved_base_fraction = (
            1.0 if host_contact_base_fraction is None else host_contact_base_fraction
        )
        if (
            isinstance(resolved_base_fraction, bool)
            or not isinstance(resolved_base_fraction, (int, float))
            or not math.isfinite(resolved_base_fraction)
            or not 0.0 < resolved_base_fraction <= 1.0
        ):
            raise ValueError("support assembly host contact base fraction is invalid")
        self._resolve_route = route_resolver
        self._sam_executor = sam_executor
        self._min_host_contact_fraction = min_host_contact_fraction
        self._host_contact_base_fraction = float(resolved_base_fraction)
        self._optional_policy = optional_policy
        self._global_structure = global_structure
        self._global_structure_decides = global_structure_decides
        self._text_mark_shadow = text_mark_shadow
        self._text_plan_sha256 = text_plan_sha256

    def region_drop(
        self,
        request: SupportAssemblyRequest,
        *,
        external_cancel_requested: Callable[[], bool] | None = None,
        placement_authority: object = None,
    ) -> tuple[str, ...] | None:
        """The reviewed edits a masked job leaves unedited (B4a), or None when unknown.

        One full-plan assembly in discovery mode (``dropped_edit_ids`` unset), so the batch and
        multipass planners can plan from the kept edits. None means the assembly did not reach
        a READY input (a refusal the route answers itself); nothing is sent to an editor.
        """

        if not isinstance(request, SupportAssemblyRequest):
            raise TypeError("request must be a SupportAssemblyRequest")
        if request.dropped_edit_ids is not None:
            raise ValueError("region drop discovers the scope; the request must not declare one")
        route = None if request.capabilities is None else self._resolve_route(request.capabilities)
        work = assemble_correction_pipeline_input(
            request,
            preservation_strategy=(
                NATIVE_ONLY_PRESERVATION if route is None else route.technical_profile.preservation
            ),
            sam_executor=self._sam_executor,
            cancel_requested=external_cancel_requested or (lambda: False),
            min_host_contact_fraction=self._min_host_contact_fraction,
            host_contact_base_fraction=self._host_contact_base_fraction,
            placement_authority=placement_authority,
        )
        if work.support_status is not SupportStatus.READY:
            return None
        return work.dropped_edit_ids

    def compose(
        self,
        execution_id: str,
        request: SupportAssemblyRequest,
        *,
        external_cancel_requested: Callable[[], bool] | None = None,
        placement_authority: object = None,
        auto_reference_store: CorrectionJobStore | None = None,
        reference_pass: ReferencePassExecution | None = None,
    ) -> ReviewedCorrectionBinding:
        """Assemble trusted support and return an exact pre-registered API binding."""

        if not isinstance(execution_id, str) or not execution_id:
            raise ValueError("execution ID is invalid")
        if not isinstance(request, SupportAssemblyRequest):
            raise TypeError("request must be a SupportAssemblyRequest")
        if external_cancel_requested is not None and not callable(external_cancel_requested):
            raise TypeError("external cancellation predicate is invalid")
        cancelled = threading.Event()

        def cancel_requested() -> bool:
            return cancelled.is_set() or (
                external_cancel_requested is not None and external_cancel_requested()
            )

        # The route's explicit strategy decides the preservation mode that assembly asks
        # the editor for, so the route is resolved from the requested capability first.
        route = None if request.capabilities is None else self._resolve_route(request.capabilities)
        strategy = (
            NATIVE_ONLY_PRESERVATION if route is None else route.technical_profile.preservation
        )
        work = assemble_correction_pipeline_input(
            request,
            preservation_strategy=strategy,
            sam_executor=self._sam_executor,
            cancel_requested=cancel_requested,
            min_host_contact_fraction=self._min_host_contact_fraction,
            host_contact_base_fraction=self._host_contact_base_fraction,
            placement_authority=placement_authority,
            reference_pass=None if reference_pass is None else reference_pass.scope,
            text_plan_sha256=self._text_plan_sha256,
            text_mark_shadow=self._text_mark_shadow,
        )
        work._reference_pass = reference_pass
        edit_request = work.edit_request
        if edit_request is None:
            pipeline = CorrectionPipeline(
                auto_reference_store=auto_reference_store,
                editor=cast(EditorExecutor, _unreachable_editor),
                technical_verifier=cast(TechnicalVerifier, _unreachable_technical_verifier),
                visual_verifier=cast(VisualVerifier, _unreachable_visual_verifier),
                preservation=strategy,
                cancel_requested=cancel_requested,
            )
            return ReviewedCorrectionBinding(execution_id, work, pipeline.run)

        if route is None:
            work = work.model_copy(
                update={
                    "support_status": SupportStatus.UNSUPPORTED,
                    "support_reason_code": "editor_route_unavailable",
                    "edit_request": None,
                }
            )
            pipeline = CorrectionPipeline(
                auto_reference_store=auto_reference_store,
                editor=cast(EditorExecutor, _unreachable_editor),
                technical_verifier=cast(TechnicalVerifier, _unreachable_technical_verifier),
                visual_verifier=cast(VisualVerifier, _unreachable_visual_verifier),
                preservation=strategy,
                cancel_requested=cancel_requested,
            )
            return ReviewedCorrectionBinding(execution_id, work, pipeline.run)
        if route.capabilities != edit_request.capabilities:
            raise ValueError("editor route capability identity changed")

        cleanup_lock = threading.Lock()
        cleanup_called = False

        def cancel_and_cleanup() -> None:
            nonlocal cleanup_called
            cancelled.set()
            with cleanup_lock:
                if cleanup_called:
                    return
                cleanup_called = True
            route.cancel_and_cleanup()

        def editor_with_exact_placement_support(
            request: EditRequest, instruction: CompiledEditorInstruction
        ) -> EditorResult:
            # F4 currently qualifies source-canvas box support only. Compare after
            # every pipeline transform; resizing or mask drift needs a new proposal.
            expected_request = (
                edit_request
                if reference_pass is None
                else retarget_pass_source(
                    edit_request, reference_pass.previous_source, reference_pass
                )
            )
            if placement_authority is not None and request != expected_request:
                return EditorResult(
                    request_id=request.request_id,
                    capability_id=request.capabilities.capability_id,
                    status=EditorResultStatus.UNSUPPORTED,
                    reason_codes=("placement_support_transform_unqualified",),
                )
            return route.editor(request, instruction)

        protected_mask_png = work.protected_mask_png
        if route.technical_profile.protected_mask_png is not None:
            if protected_mask_png is None:
                protected_mask_png = route.technical_profile.protected_mask_png
            elif work.edit_request is not None:
                size = work.edit_request.source.descriptor.size
                protected_mask_png = combine_masks(
                    (route.technical_profile.protected_mask_png, protected_mask_png),
                    width=size.width,
                    height=size.height,
                ).png
        technical_profile = (
            route.technical_profile
            if protected_mask_png is None
            else replace(route.technical_profile, protected_mask_png=protected_mask_png)
        )
        pipeline = CorrectionPipeline(
            auto_reference_store=auto_reference_store,
            editor=editor_with_exact_placement_support,
            compiler=route.compiler,
            technical_verifier=PipelineTechnicalVerifier(
                technical_profile,
                diagnostic_support_mask_png=(
                    work.diagnostic_support_mask_png
                    if route.verify_with_diagnostic_support
                    else None
                ),
            ),
            visual_verifier=route.visual_verifier,
            preservation=strategy,
            capability_preflight=route_capability_preflight(route.source_geometry),
            keep_unchanged=technical_profile.keep_unchanged,
            cancel_requested=cancel_requested,
            size_multiple=route_size_multiple(route.source_geometry),
            reference_cap=route.reference_cap,
            reference_transfer_at_editor=route.reference_transfer_at_editor,
            editor_placed=route.editor_placed,
            optional_policy=self._optional_policy,
            global_structure=self._global_structure,
            global_structure_decides=self._global_structure_decides,
            text_mark_shadow=self._text_mark_shadow,
        )
        return ReviewedCorrectionBinding(
            execution_id,
            work,
            pipeline.run,
            cancel_and_cleanup,
            whole_verifier=pipeline.verify_multipass_whole,
        )


def _expected_canvas(
    request: EditRequest,
    profile: TechnicalVerificationProfile,
) -> tuple[int, int]:
    if request.canvas.mode is CanvasMode.SOURCE_SIZE:
        size = request.source.descriptor.size
        return size.width, size.height
    if request.canvas.mode is CanvasMode.EXPLICIT_SIZE:
        if request.canvas.size is None:
            raise ValueError("explicit output canvas is missing dimensions")
        return request.canvas.size.width, request.canvas.size.height
    if profile.fixed_canvas_width is None or profile.fixed_canvas_height is None:
        raise ValueError("fixed output canvas requires configured expected dimensions")
    return profile.fixed_canvas_width, profile.fixed_canvas_height


def _unreachable_editor(
    _request: EditRequest,
    _instruction: CompiledEditorInstruction,
) -> EditorResult:
    raise RuntimeError("an editor was called for a terminal pre-editor route")


def _unreachable_technical_verifier(
    _request: EditRequest,
    _result: EditorResult,
) -> TechnicalVerificationReport:
    raise RuntimeError("technical verification was called for a terminal pre-editor route")


def _unreachable_visual_verifier(
    _request: EditRequest,
    _result: EditorResult,
    _technical: TechnicalVerificationReport,
) -> VerificationReport | None:
    raise RuntimeError("visual verification was called for a terminal pre-editor route")
