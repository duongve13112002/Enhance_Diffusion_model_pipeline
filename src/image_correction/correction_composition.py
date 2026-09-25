"""Production composition for reviewed correction API executions."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from image_correction.correction_api import ReviewedCorrectionBinding
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    EditorExecutor,
    SourceGeometryBounds,
    SupportStatus,
    TechnicalVerifier,
    VisualVerifier,
    route_capability_preflight,
)
from image_correction.edit_compiler import CompiledEditorInstruction, compile_edit_instruction
from image_correction.editor_contracts import (
    CanvasMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    RegionSupportKind,
)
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
    max_outside_support_change_ratio: float = 0.0
    max_protected_change_ratio: float = 0.0
    pixel_change_threshold: int = 0
    fixed_canvas_width: int | None = None
    fixed_canvas_height: int | None = None
    protected_mask_png: bytes | None = None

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
    ) -> TechnicalVerificationReport:
        candidate = result.candidate
        if result.status is not EditorResultStatus.COMPLETED or candidate is None:
            raise ValueError("technical verification requires one completed raw candidate")
        width, height = _expected_canvas(request, self._profile)
        native_mask = request.native_mask
        support_mask = (
            native_mask.image.data if native_mask is not None else self._diagnostic_support_mask_png
        )
        global_edit = any(
            region.support_kind is RegionSupportKind.GLOBAL for region in request.regions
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
                protected_mask_png=self._profile.protected_mask_png,
                global_edit=global_edit,
                pixel_change_threshold=self._profile.pixel_change_threshold,
                max_outside_support_change_ratio=(self._profile.max_outside_support_change_ratio),
                max_protected_change_ratio=self._profile.max_protected_change_ratio,
            )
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
            max_outside_support_change_ratio=(profile.max_outside_support_change_ratio),
            max_protected_change_ratio=profile.max_protected_change_ratio,
            pixel_change_threshold=profile.pixel_change_threshold,
            fixed_canvas_width=profile.fixed_canvas_width,
            fixed_canvas_height=profile.fixed_canvas_height,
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
    source_geometry: SourceGeometryBounds | None = None
    # An instruction-only route has no native mask; its outside-support check then uses
    # the assembled diagnostic support mask instead of reporting it unverifiable.
    verify_with_diagnostic_support: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.capabilities, EditorCapabilities):
            raise TypeError("route capabilities are invalid")
        if type(self.verify_with_diagnostic_support) is not bool:
            raise TypeError("route diagnostic-support flag is invalid")
        if self.source_geometry is not None and not isinstance(
            self.source_geometry, SourceGeometryBounds
        ):
            raise TypeError("route source geometry is invalid")
        if not callable(self.editor):
            raise TypeError("route editor must be callable")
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
    ) -> None:
        if not callable(route_resolver):
            raise TypeError("editor route resolver must be callable")
        self._resolve_route = route_resolver
        self._sam_executor = sam_executor

    def compose(
        self,
        execution_id: str,
        request: SupportAssemblyRequest,
        *,
        external_cancel_requested: Callable[[], bool] | None = None,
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

        work = assemble_correction_pipeline_input(
            request,
            sam_executor=self._sam_executor,
            cancel_requested=cancel_requested,
        )
        edit_request = work.edit_request
        if edit_request is None:
            pipeline = CorrectionPipeline(
                editor=cast(EditorExecutor, _unreachable_editor),
                technical_verifier=cast(TechnicalVerifier, _unreachable_technical_verifier),
                visual_verifier=cast(VisualVerifier, _unreachable_visual_verifier),
                cancel_requested=cancel_requested,
            )
            return ReviewedCorrectionBinding(execution_id, work, pipeline.run)

        route = self._resolve_route(edit_request.capabilities)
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

        pipeline = CorrectionPipeline(
            editor=route.editor,
            technical_verifier=PipelineTechnicalVerifier(
                route.technical_profile,
                diagnostic_support_mask_png=(
                    work.diagnostic_support_mask_png
                    if route.capabilities.provider_id == "gemini"
                    or route.verify_with_diagnostic_support
                    else None
                ),
            ),
            visual_verifier=route.visual_verifier,
            capability_preflight=route_capability_preflight(route.source_geometry),
            cancel_requested=cancel_requested,
        )
        return ReviewedCorrectionBinding(
            execution_id,
            work,
            pipeline.run,
            cancel_and_cleanup,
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
