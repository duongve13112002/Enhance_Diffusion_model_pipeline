"""Production composition for reviewed correction API executions."""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict, cast, get_args

from image_correction.bounded_drift import BoundedDriftSettings, route_profile_sha256
from image_correction.contracts import PreservationModeName
from image_correction.correction_api import ReviewedCorrectionBinding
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
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    CandidateColorMetadata,
    CompositeRefusalError,
    PreservationStrategy,
    PreservationStrategyName,
    canonical_rgba8,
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
from image_correction.reference_downscale import ReferenceCap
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


class _BoundedDriftRequestFields(TypedDict, total=False):
    """The ``TechnicalVerificationRequest`` fields set only in ``bounded_drift`` mode."""

    preservation_mode: PreservationModeName
    bounded_drift: BoundedDriftSettings | None
    route_profile_sha256: str | None
    protected_region_masks_png: tuple[bytes, ...]
    delivered_by_composite: bool
    seam_raw_candidate_bytes: bytes | None


@dataclass(frozen=True, slots=True)
class TechnicalVerificationProfile:
    """Application-owned limits and thresholds for raw-candidate verification."""

    max_candidate_bytes: int
    max_image_pixels: int
    # The route's explicit ``correction.preservation`` strategy; there is no default.
    preservation: PreservationStrategy
    max_outside_support_change_ratio: float = 0.0
    max_protected_change_ratio: float = 0.0
    pixel_change_threshold: int = 0
    fixed_canvas_width: int | None = None
    fixed_canvas_height: int | None = None
    protected_mask_png: bytes | None = None
    # R3-P: the route's bounded-drift thresholds and the digest of its whole
    # verification profile (see ``technical_profiles_from_runtime``), set together.
    bounded_drift: BoundedDriftSettings | None = None
    route_profile_sha256: str | None = None

    def __post_init__(self) -> None:
        if type(self.max_candidate_bytes) is not int or not 0 < self.max_candidate_bytes <= (
            512 * 1024 * 1024
        ):
            raise ValueError("technical candidate byte bound is invalid")
        if type(self.max_image_pixels) is not int or not 0 < self.max_image_pixels <= 268_435_456:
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
        if (self.bounded_drift is None) != (self.route_profile_sha256 is None):
            raise ValueError("bounded-drift thresholds and their route digest go together")
        if self.bounded_drift is not None and not isinstance(
            self.bounded_drift, BoundedDriftSettings
        ):
            raise TypeError("bounded-drift thresholds are invalid")
        if self.route_profile_sha256 is not None and (
            not isinstance(self.route_profile_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", self.route_profile_sha256) is None
        ):
            raise ValueError("bounded-drift route digest is invalid")


class PipelineTechnicalVerifier:
    """Map an editor result into the deterministic technical verifier contract."""

    def __init__(
        self,
        profile: TechnicalVerificationProfile,
        *,
        diagnostic_support_mask_png: bytes | None = None,
        preservation_mode: PreservationModeName = "pixel_exact",
        protected_region_masks: tuple[bytes, ...] = (),
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        """``preservation_mode`` is the job's requested mode. In ``bounded_drift`` mode
        the profile must carry thresholds; ``protected_region_masks`` (one reviewed mask
        per protected region) and ``should_stop`` (cancellation or the deadline) then
        bound the measurement.
        """

        if not isinstance(profile, TechnicalVerificationProfile):
            raise TypeError("profile must be a TechnicalVerificationProfile")
        if preservation_mode not in get_args(PreservationModeName):
            raise ValueError("preservation mode is invalid")
        if not isinstance(protected_region_masks, tuple) or any(
            type(item) is not bytes for item in protected_region_masks
        ):
            raise TypeError("protected region masks must be a tuple of bytes")
        if preservation_mode == "bounded_drift":
            if profile.bounded_drift is None:
                raise ValueError("bounded_drift preservation requires route thresholds")
            if profile.protected_mask_png is not None:
                raise ValueError("bounded_drift preservation takes one mask per protected region")
        elif protected_region_masks:
            raise ValueError("per-region protected masks require bounded_drift preservation")
        if should_stop is not None and not callable(should_stop):
            raise TypeError("should_stop must be callable")
        self._profile = profile
        self._diagnostic_support_mask_png = diagnostic_support_mask_png
        self._mode: PreservationModeName = preservation_mode
        self._protected_region_masks = protected_region_masks
        self._should_stop = should_stop

    def __call__(
        self,
        request: EditRequest,
        result: EditorResult,
        *,
        final_candidate: ImagePayload | None = None,
        composite_support_mask_png: bytes | None = None,
        raw_support_mask_png: bytes | None = None,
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
                request, final_candidate, composite_support_mask_png, raw
            )
        if raw_support_mask_png is not None and not self._profile.preservation.is_composite:
            raise ValueError("a sent-canvas support mask requires the composite strategy")
        candidate = raw
        width, height = _expected_canvas(request, self._profile)
        native_mask = request.native_mask
        # Decisions 30 and 35: a dilated or downscaled route checks its raw candidate
        # against the exact mask it sent, on the sent canvas.
        support_mask = (
            raw_support_mask_png
            if raw_support_mask_png is not None
            else native_mask.image.data
            if native_mask is not None
            else self._diagnostic_support_mask_png
        )
        global_edit = any(
            region.support_kind is RegionSupportKind.GLOBAL for region in request.regions
        )
        bounded = self._mode == "bounded_drift"
        # A composite route delivers its composite final (a global edit keeps the raw),
        # so that final, not this raw candidate, carries the preservation evidence.
        delivered_by_composite = (
            bounded and self._profile.preservation.is_composite and not global_edit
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
                protected_mask_png=None if bounded else self._profile.protected_mask_png,
                global_edit=global_edit,
                pixel_change_threshold=self._profile.pixel_change_threshold,
                max_outside_support_change_ratio=(self._profile.max_outside_support_change_ratio),
                max_protected_change_ratio=self._profile.max_protected_change_ratio,
                **self._bounded_drift_fields(
                    protected=not delivered_by_composite,
                    delivered_by_composite=delivered_by_composite,
                ),
            ),
            should_stop=self._should_stop,
        )

    def _bounded_drift_fields(
        self,
        *,
        protected: bool,
        delivered_by_composite: bool = False,
        seam_raw_candidate_bytes: bytes | None = None,
    ) -> _BoundedDriftRequestFields:
        if self._mode != "bounded_drift":
            return {}
        return {
            "preservation_mode": self._mode,
            "bounded_drift": self._profile.bounded_drift,
            "route_profile_sha256": self._profile.route_profile_sha256,
            "protected_region_masks_png": self._protected_region_masks if protected else (),
            "delivered_by_composite": delivered_by_composite,
            "seam_raw_candidate_bytes": seam_raw_candidate_bytes,
        }

    def _verify_composite_final(
        self,
        request: EditRequest,
        final: ImagePayload,
        support_mask_png: bytes | None,
        raw: ImagePayload,
    ) -> TechnicalVerificationReport:
        """Check a composite final on the source canvas with zero outside tolerance.

        The zero pixel threshold and zero outside ratio are safety-bound: the composite
        is accepted only when no decoded pixel outside the support mask differs. In
        ``bounded_drift`` mode the final also gets the drift, protected and seam
        checks; the seam compares it with the raw candidate across the mask boundary.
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
                protected_mask_png=(
                    None if self._mode == "bounded_drift" else self._profile.protected_mask_png
                ),
                global_edit=False,
                pixel_change_threshold=0,
                max_outside_support_change_ratio=0.0,
                max_protected_change_ratio=self._profile.max_protected_change_ratio,
                **self._bounded_drift_fields(protected=True, seam_raw_candidate_bytes=raw.data),
            ),
            should_stop=self._should_stop,
        )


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
        return NATIVE_ONLY_PRESERVATION
    if settings.candidate_color_metadata is None:
        raise ValueError("deterministic composite requires a candidate colour declaration")
    return PreservationStrategy(
        name=name,
        inner_feather_px=settings.inner_feather_px,
        png_compress_level=settings.png_compress_level,
        max_final_bytes=max_final_bytes,
        max_image_pixels=max_image_pixels,
        candidate_color_metadata=CandidateColorMetadata(settings.candidate_color_metadata),
        mask_dilation_px=settings.mask_dilation_px,
        max_resolution=settings.max_resolution,
    )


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
    return {
        service_id: TechnicalVerificationProfile(
            max_candidate_bytes=profile.max_candidate_bytes,
            max_image_pixels=profile.max_image_pixels,
            preservation=preservation_strategy_from_settings(
                correction.preservation[service_id],
                max_final_bytes=profile.max_candidate_bytes,
                max_image_pixels=profile.max_image_pixels,
            ),
            max_outside_support_change_ratio=(profile.max_outside_support_change_ratio),
            max_protected_change_ratio=profile.max_protected_change_ratio,
            pixel_change_threshold=profile.pixel_change_threshold,
            fixed_canvas_width=profile.fixed_canvas_width,
            fixed_canvas_height=profile.fixed_canvas_height,
            bounded_drift=profile.bounded_drift,
            route_profile_sha256=_route_profile_digest(
                service_id, profile, correction.preservation[service_id]
            ),
        )
        for service_id, profile in correction.technical_verification.items()
    }


def _route_profile_digest(service_id: str, technical: object, preservation: object) -> str | None:
    """Bind one route's identity, strategy, technical limits and thresholds (R3-P).

    Any change to these values changes the digest, so bounded-drift evidence measured
    under an earlier profile no longer passes the result gate.
    """

    from image_correction.config import (
        CorrectionPreservationSettings,
        CorrectionTechnicalVerificationSettings,
    )

    if not isinstance(technical, CorrectionTechnicalVerificationSettings) or not isinstance(
        preservation, CorrectionPreservationSettings
    ):
        raise TypeError("route verification settings are invalid")
    if technical.bounded_drift is None:
        return None
    flat: dict[str, int | float | str | None] = {}
    for prefix, values in (
        ("technical", technical.model_dump(mode="json", exclude={"bounded_drift"})),
        ("preservation", preservation.model_dump(mode="json")),
    ):
        for name, value in values.items():
            if value is not None and not isinstance(value, (int, float, str)):
                raise TypeError("route verification settings must be scalar")
            flat[f"{prefix}.{name}"] = value
    return route_profile_sha256(
        route_id=service_id,
        strategy=preservation.strategy,
        technical=flat,
        thresholds_sha256=technical.bounded_drift.thresholds_sha256(),
    )


@dataclass(frozen=True, slots=True)
class CorrectionEditorRoute:
    """One exact capability route with request-scoped lifecycle controls."""

    capabilities: EditorCapabilities
    editor: EditorExecutor
    technical_profile: TechnicalVerificationProfile
    visual_verifier: VisualVerifier
    cancel_and_cleanup: Callable[[], None]
    source_geometry: SourceGeometryBounds | None = None
    # An instruction-only route has no native mask; its outside-support check then uses
    # the assembled diagnostic support mask instead of reporting it unverifiable.
    verify_with_diagnostic_support: bool = False
    # R2 WP12-B2b decision 55: the route's per-reference pixel cap, or None.
    reference_cap: ReferenceCap | None = None
    compiler: InstructionCompiler = compile_edit_instruction

    def __post_init__(self) -> None:
        if not isinstance(self.capabilities, EditorCapabilities):
            raise TypeError("route capabilities are invalid")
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

    def __init__(self, edit: Callable[[EditRequest], EditorResult]) -> None:
        self._edit = edit

    def __call__(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult:
        if instruction != compile_edit_instruction(request):
            raise ValueError("compiled editor instruction identity changed")
        return self._edit(request)


def adapt_contract_editor(
    edit: Callable[[EditRequest], EditorResult],
) -> EditorExecutor:
    """Adapt either editor service/client while preserving exact instruction binding."""

    if not callable(edit):
        raise TypeError("editor callable is invalid")
    return _ContractEditorAdapter(edit)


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
    ) -> None:
        """``min_host_contact_fraction`` is the configured placement host contact
        (``placement_host_contact_fraction``); None routes hosted placements to review.
        """

        if not callable(route_resolver):
            raise TypeError("editor route resolver must be callable")
        self._resolve_route = route_resolver
        self._sam_executor = sam_executor
        self._min_host_contact_fraction = min_host_contact_fraction

    def compose(
        self,
        execution_id: str,
        request: SupportAssemblyRequest,
        *,
        external_cancel_requested: Callable[[], bool] | None = None,
        placement_authority: object = None,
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
            placement_authority=placement_authority,
        )
        edit_request = work.edit_request
        bounded = work.requested_preservation_mode == "bounded_drift"
        refusal = (
            None
            if edit_request is None or route is None or not bounded
            else _bounded_drift_precall_refusal(route, edit_request)
        )
        if refusal is not None:
            # Refused before any editor call; see _bounded_drift_precall_refusal.
            work = work.model_copy(
                update={
                    "support_status": SupportStatus.UNSUPPORTED,
                    "support_reason_code": refusal,
                    "edit_request": None,
                }
            )
            edit_request = None
        if edit_request is None:
            pipeline = CorrectionPipeline(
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
            if placement_authority is not None and request != edit_request:
                return EditorResult(
                    request_id=request.request_id,
                    capability_id=request.capabilities.capability_id,
                    status=EditorResultStatus.UNSUPPORTED,
                    reason_codes=("placement_support_transform_unqualified",),
                )
            return route.editor(request, instruction)

        deadline = work.deadline_monotonic

        def measurement_should_stop() -> bool:
            # Cancellation or the job deadline; an unusable control stops the work.
            try:
                if cancel_requested() is not False:
                    return True
                return deadline is not None and time.monotonic() >= deadline
            except Exception:
                return True

        pipeline = CorrectionPipeline(
            editor=editor_with_exact_placement_support,
            compiler=route.compiler,
            technical_verifier=PipelineTechnicalVerifier(
                route.technical_profile,
                diagnostic_support_mask_png=(
                    work.diagnostic_support_mask_png
                    if route.capabilities.provider_id == "gemini"
                    or route.verify_with_diagnostic_support
                    # Bounded drift needs the outside area of every local edit.
                    or bounded
                    else None
                ),
                preservation_mode=work.requested_preservation_mode,
                protected_region_masks=(
                    request.evidence.protected_masks
                    if bounded and request.evidence is not None
                    else ()
                ),
                should_stop=measurement_should_stop if bounded else None,
            ),
            visual_verifier=route.visual_verifier,
            preservation=strategy,
            capability_preflight=route_capability_preflight(route.source_geometry),
            cancel_requested=cancel_requested,
            size_multiple=route_size_multiple(route.source_geometry),
            reference_cap=route.reference_cap,
            bounded_drift_route_profile_sha256=(
                route.technical_profile.route_profile_sha256 if bounded else None
            ),
        )
        return ReviewedCorrectionBinding(
            execution_id,
            work,
            pipeline.run,
            cancel_and_cleanup,
        )


BOUNDED_DRIFT_THRESHOLDS_UNAVAILABLE = "bounded_drift_thresholds_unavailable"


def _bounded_drift_precall_refusal(
    route: CorrectionEditorRoute, request: EditRequest
) -> str | None:
    """Refuse a bounded-drift request before the editor call when it cannot pass.

    A route without thresholds is refused (a missing threshold never means pass). A
    raw delivered image (a native route, or a global edit on a composite route) also
    needs a source whose pixels have one unambiguous reading, the same gate the
    composite path applies before its call (PM triage 6). Both refusals stop at the
    support stage, so the ordered candidate policy does not advance past them.
    """

    profile = route.technical_profile
    if profile.bounded_drift is None or profile.route_profile_sha256 is None:
        return BOUNDED_DRIFT_THRESHOLDS_UNAVAILABLE
    global_edit = any(region.support_kind is RegionSupportKind.GLOBAL for region in request.regions)
    if profile.preservation.is_composite and not global_edit:
        # The composite pre-call checks the source and refuses with its own codes.
        return None
    try:
        canonical_rgba8(
            request.source.data, max_image_pixels=profile.max_image_pixels, role="source"
        )
    except CompositeRefusalError as refusal:
        return refusal.code.value
    return None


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
