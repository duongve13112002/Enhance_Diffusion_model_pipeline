"""CPU contract tests for ``deterministic_composite`` through the real correction pipeline.

Evidence class: mock_contract. Real support assembly, composer, pipeline, technical
verifier, result gate and candidate-coordinator helpers run on tiny synthetic rasters;
the editor, SAM and visual verifier are explicit test doubles.
"""

from __future__ import annotations

import hashlib
import io
import struct
import zlib
from dataclasses import replace

import pytest
import test_support_assembly as assembly_fixtures
from PIL import Image
from pydantic import TypeAdapter
from test_support_assembly import (
    SOURCE,
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _request,
)

import image_correction.deterministic_composite as composite_module
import image_correction.support_assembly as assembly_module
from image_correction.candidate_coordinator import (
    COMPOSITE_EMPTY_MASK_JOB_REASON,
    _has_bound_raw_candidate,
    _is_empty_mask_no_op,
    _is_reviewable,
    _may_advance,
    _result_summary,
)
from image_correction.contracts import RegistryId
from image_correction.correction_api import _receipt
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    PipelineTechnicalVerifier,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_contract_editor,
    preservation_strategy_from_settings,
)
from image_correction.correction_pipeline import (
    CompositeRecord,
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    _composite_image_id,
)
from image_correction.deterministic_composite import (
    COMPOSITE_PRECALL_REFUSALS,
    NATIVE_ONLY_PRESERVATION,
    CandidateColorMetadata,
    PreservationStrategy,
    PreservationStrategyName,
)
from image_correction.editor_contracts import (
    CanvasMode,
    CanvasRequest,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationMode,
    RawCandidateProvenance,
)
from image_correction.technical_verifier import TechnicalOutcome, TechnicalVerificationReport
from image_correction.verification_contracts import (
    PreservationStatus,
    StructuralComparison,
    StructuralObjectCount,
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)

MASK_BOX = (1, 1, 5, 6)
CANDIDATE_COLOR = (200, 40, 40)
PIXEL_BOUND = 64
BYTE_BOUND = 1024 * 1024


def _strategy(
    feather: int = 0,
    *,
    color: CandidateColorMetadata = CandidateColorMetadata.UNDECLARED,
    feather_budget: int = 1 << 30,
) -> PreservationStrategy:
    return PreservationStrategy(
        mask_dilation_px=0,
        max_resolution=None,
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=feather,
        png_compress_level=6,
        max_final_bytes=BYTE_BOUND,
        max_image_pixels=PIXEL_BOUND,
        max_feather_pixel_passes=feather_budget,
        candidate_color_metadata=color,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_scope="all",
    )


def _profile(strategy: PreservationStrategy) -> TechnicalVerificationProfile:
    return TechnicalVerificationProfile(
        preservation_metric=None,
        fixed_canvas_width=None,
        fixed_canvas_height=None,
        max_outside_support_change_ratio=0.0,
        max_protected_change_ratio=0.0,
        pixel_change_threshold=0,
        outside_support_mode="gate",
        max_candidate_bytes=BYTE_BOUND,
        max_image_pixels=PIXEL_BOUND,
        preservation=strategy,
    )


def _png(image: Image.Image) -> bytes:
    with io.BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _candidate_bytes(size: tuple[int, int] = (8, 8), mode: str = "RGB") -> bytes:
    # The whole canvas changes, so the raw candidate leaks outside the reviewed mask.
    image = Image.new(mode, size, CANDIDATE_COLOR if mode == "RGB" else (*CANDIDATE_COLOR, 128))
    return _png(image)


class Editor:
    def __init__(self, data: bytes | None = None) -> None:
        self.data = _candidate_bytes() if data is None else data
        self.calls = 0

    def __call__(self, request: EditRequest) -> EditorResult:
        self.calls += 1
        with Image.open(io.BytesIO(self.data)) as opened:
            size = {"width": opened.width, "height": opened.height}
        sha = hashlib.sha256(self.data).hexdigest()
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="candidate-1",
                role=ImageRole.CANDIDATE,
                sha256=sha,
                media_type=ImageMediaType.PNG,
                size=size,
                byte_count=len(self.data),
            ),
            data=self.data,
        )
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="candidate-provenance-1",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id=candidate.descriptor.image_id,
                raw_candidate_sha256=sha,
                raw_candidate_byte_count=len(self.data),
                raw_candidate_retained=True,
            ),
        )


class Visual:
    """Accepting judge double that records which image it was asked to judge."""

    def __init__(self, work: CorrectionPipelineInput | None = None) -> None:
        self.work = work
        self.judged: list[str] = []
        self.structure: StructuralComparison | None = None

    def __call__(
        self,
        request: EditRequest,
        result: EditorResult,
        technical: TechnicalVerificationReport,
        *,
        final_candidate: ImagePayload | None = None,
    ) -> VerificationReport:
        assert self.work is not None and result.candidate is not None
        judged = final_candidate or result.candidate
        self.judged.append(judged.descriptor.sha256)
        work = self.work
        context = VerificationValidationContext(
            requirements=tuple(
                {
                    "requirement_id": item.requirement_id,
                    "mandatory": item.mandatory,
                    "applicable": item.applicable,
                }
                for item in work.requirements
            ),
            preservation_goals=tuple(
                {"preservation_id": item.preservation_id, "mandatory": item.mandatory}
                for item in work.preservation_goals
            ),
        )
        payload = VerificationPayload.validate_payload(
            {
                "schema_version": "0.5",
                "stage": "verify",
                "checks": [
                    {
                        "requirement_id": item.requirement_id,
                        "status": "satisfied",
                        "evidence": "The requested repair is visible.",
                    }
                    for item in work.requirements
                ],
                "preservation_checks": [
                    {
                        "preservation_id": item.preservation_id,
                        "status": "passed",
                        "evidence": "The reviewed preservation goal remains satisfied.",
                    }
                    for item in work.preservation_goals
                ],
                "new_issues": [],
                "uncertainties": [],
                "recommendation": "accept",
                "structural_comparison": self.structure,
            },
            context=context,
        )
        return VerificationReport(
            payload=payload,
            provenance=VerificationProvenance(
                independence_scope="model",
                verifier_provider_id="gemini",
                verifier_model_id="verifier-model",
                planner_provider_id="qwen-requirement-planner",
                planner_model_id="qwen3.5-2b",
                evidence_source="live_service",
                prompt_revision="V06",
                prompt_sha256=work.reviewed_plan.provenance.prompt_sha256,
                source_sha256=request.source.descriptor.sha256,
                candidate_sha256=judged.descriptor.sha256,
            ),
        )


def _pixel_exact(request: assembly_module.SupportAssemblyRequest):  # type: ignore[no-untyped-def]
    policy = request.policy.model_copy(update={"preservation_mode": "pixel_exact"})
    assert request.evidence is not None
    evidence = replace(request.evidence, policy_sha256=assembly_module.policy_sha256(policy))
    return replace(request, policy=policy, evidence=evidence)


def _compose(
    strategy: PreservationStrategy,
    *,
    kind: str = "visible",
    mask_box: tuple[int, int, int, int] = MASK_BOX,
    pixel_exact: bool = False,
    editor: Editor | None = None,
    capabilities=None,  # type: ignore[no-untyped-def]
    profile: TechnicalVerificationProfile | None = None,
    verify_with_diagnostic_support: bool | None = None,
    keep_unchanged_requested: bool | None = None,
):  # type: ignore[no-untyped-def]
    sam = SamExecutor((_mask(mask_box),))
    capability = capabilities or _capabilities()
    request = _request(kind, capabilities=capability)
    if keep_unchanged_requested is not None:
        policy = request.policy.model_copy(update={"keep_unchanged": keep_unchanged_requested})
        assert request.evidence is not None
        evidence = replace(request.evidence, policy_sha256=assembly_module.policy_sha256(policy))
        request = replace(request, policy=policy, evidence=evidence)
    if kind != "global" and kind != "placement":
        request = _approved(request, sam)
    if pixel_exact:
        request = _pixel_exact(request)
    active_editor = editor or Editor()
    visual = Visual()
    if kind == "global":
        # Explicit accepting structural judge double, not live inventory evidence.
        visual.structure = StructuralComparison(
            schema_version="global-structure-v1",
            source_inventory_complete=True,
            candidate_inventory_complete=True,
            objects=(
                StructuralObjectCount(
                    object_id="scene-plane",
                    description="Synthetic scene plane",
                    source_count=1,
                    candidate_count=1,
                ),
            ),
            protected_identity=PreservationStatus.PASSED,
            layout=PreservationStatus.PASSED,
            inventory_evidence="Synthetic fixture observes one scene plane in each image.",
            identity_evidence="The synthetic plane identity is unchanged.",
            layout_evidence="Synthetic scene layout is unchanged.",
        )
    route = CorrectionEditorRoute(
        capabilities=capability,
        editor=adapt_contract_editor(active_editor),
        technical_profile=profile
        or (
            _profile(strategy)
            if strategy.is_composite
            else TechnicalVerificationProfile(
                preservation_metric=None,
                fixed_canvas_width=None,
                fixed_canvas_height=None,
                max_outside_support_change_ratio=0.0,
                max_protected_change_ratio=0.0,
                pixel_change_threshold=0,
                outside_support_mode="gate",
                max_candidate_bytes=BYTE_BOUND,
                max_image_pixels=PIXEL_BOUND,
                preservation=strategy,
            )
        ),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=(
            capability.mask_transport is not MaskTransport.NATIVE_MASK
            if verify_with_diagnostic_support is None
            else verify_with_diagnostic_support
        ),
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    ).compose("execution-1", request)
    visual.work = binding.work
    return binding, active_editor, visual


def _decoded(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as opened:
        return opened.convert("RGBA")


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("provider", ["gemini", "unseen-test-provider"])
def test_diagnostic_support_policy_controls_the_composed_verifier(
    monkeypatch, enabled, provider
) -> None:
    import image_correction.correction_composition as composition

    actual = composition.PipelineTechnicalVerifier
    seen = []

    def capture(profile, **kwargs):
        seen.append(kwargs.get("diagnostic_support_mask_png"))
        return actual(profile, **kwargs)

    monkeypatch.setattr(composition, "PipelineTechnicalVerifier", capture)
    capability = _capabilities().model_copy(update={"provider_id": provider})
    binding, _, _ = _compose(
        _strategy(), capabilities=capability, verify_with_diagnostic_support=enabled
    )
    assert binding.work.diagnostic_support_mask_png is not None
    assert seen == [binding.work.diagnostic_support_mask_png if enabled else None]


def test_local_composite_keeps_raw_and_delivers_exact_outside_pixels() -> None:
    binding, editor, visual = _compose(_strategy())
    work = binding.work
    assert work.preservation_strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE
    assert work.edit_request is not None
    assert work.edit_request.preservation_mode is PreservationMode.SEMANTIC

    result = binding.runner(work)

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert editor.calls == 1
    composite = result.composite
    assert composite is not None and result.editor_result is not None
    raw = result.editor_result.candidate
    assert raw is not None and raw.data == editor.data
    # The raw candidate leaked outside the mask; only the final is exact there.
    assert composite.raw_technical_report.outcome is TechnicalOutcome.NOT_COMPLETED
    assert result.technical_report is not None
    assert result.technical_report.outcome is TechnicalOutcome.PASSED
    assert result.technical_report.candidate_sha256 == composite.provenance.final_sha256
    assert visual.judged == [composite.provenance.final_sha256]
    assert result.final_decision is not None
    assert result.final_decision.candidate_retained_sha256 == composite.provenance.final_sha256
    final = _decoded(composite.final.data)
    source = _decoded(SOURCE)
    for y in range(8):
        for x in range(8):
            inside = MASK_BOX[0] <= x < MASK_BOX[2] and MASK_BOX[1] <= y < MASK_BOX[3]
            expected = (*CANDIDATE_COLOR, 255) if inside else source.getpixel((x, y))
            assert final.getpixel((x, y)) == expected
    provenance = composite.provenance
    assert provenance.editor_outside_preservation_claimed is False
    assert provenance.verification_schema == "decoded_composite_verification_v1"
    assert {"outside_mismatch_pixels", "core_mismatch_pixels", "band_out_of_range_pixels"}.issubset(
        provenance.model_fields_set
    )
    assert provenance.raw_candidate_sha256 == raw.descriptor.sha256
    assert (
        provenance.support_mask_sha256
        == hashlib.sha256(work.diagnostic_support_mask_png or b"").hexdigest()
    )
    assert composite.final.descriptor.image_id == "candidate-1.composite"

    assert _has_bound_raw_candidate(result) and _is_reviewable(result)
    summary = _result_summary(result, composite_artifact_id="artifact-9")
    assert summary["preservation_strategy"] == "deterministic_composite"
    assert summary["composite"]["artifact_id"] == "artifact-9"  # type: ignore[index]
    receipt = _receipt(result)
    assert receipt.candidate_sha256 == raw.descriptor.sha256
    assert receipt.composite_final_sha256 == provenance.final_sha256


def test_native_only_control_rejects_the_same_leaking_candidate() -> None:
    binding, editor, visual = _compose(NATIVE_ONLY_PRESERVATION)
    result = binding.runner(binding.work)
    assert editor.calls == 1 and visual.judged == []
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert result.composite is None
    assert result.preservation_strategy is PreservationStrategyName.NATIVE_ONLY
    assert _result_summary(result, composite_artifact_id=None)["composite"] is None


def test_inner_feather_is_recorded_and_stays_inside_the_mask() -> None:
    binding, _, _ = _compose(_strategy(feather=1))
    result = binding.runner(binding.work)
    assert result.composite is not None
    provenance = result.composite.provenance
    assert provenance.inner_feather_px == 1
    assert provenance.feather_band_pixels == 4 * 5 - 2 * 3
    assert provenance.outside_mismatch_pixels == 0


def test_pixel_exact_policy_is_met_only_by_the_verified_composite() -> None:
    binding, _, _ = _compose(_strategy(), pixel_exact=True)
    work = binding.work
    assert work.requested_preservation_mode == "pixel_exact"
    assert work.edit_request is not None
    assert work.edit_request.preservation_mode is PreservationMode.SEMANTIC
    result = binding.runner(work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes

    native, editor, _ = _compose(NATIVE_ONLY_PRESERVATION, pixel_exact=True)
    assert native.work.support_reason_code == "pixel_exact_unsupported"
    assert native.runner(native.work).status is PipelineStatus.UNSUPPORTED
    assert editor.calls == 0


def test_global_edit_keeps_the_raw_candidate_on_a_composite_route() -> None:
    capability = _capabilities(MaskTransport.NONE)
    binding, editor, visual = _compose(_strategy(), kind="global", capabilities=capability)
    result = binding.runner(binding.work)
    assert editor.calls == 1
    assert result.composite is None
    assert result.preservation_strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert result.editor_result is not None and result.editor_result.candidate is not None
    assert visual.judged == [result.editor_result.candidate.descriptor.sha256]

    refused, refused_editor, _ = _compose(
        _strategy(), kind="global", capabilities=capability, pixel_exact=True
    )
    assert refused.work.support_reason_code == "pixel_exact_unsupported"
    assert refused.runner(refused.work).status is PipelineStatus.UNSUPPORTED
    assert refused_editor.calls == 0


def test_full_support_mask_is_an_advanceable_precall_rejection() -> None:
    binding, editor, _ = _compose(_strategy(), mask_box=(0, 0, 8, 8))
    result = binding.runner(binding.work)
    assert editor.calls == 0
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == ("composite_support_mask_full",)
    assert set(result.reason_codes) <= COMPOSITE_PRECALL_REFUSALS
    assert _may_advance(result, None)  # type: ignore[arg-type]


def test_the_feather_pass_budget_refuses_before_the_editor_and_never_reduces_the_feather() -> None:
    # 8x8 source, feather 1: 64 passes. One under the budget is an advanceable pre-call refusal.
    binding, editor, _ = _compose(_strategy(feather=1, feather_budget=63))
    result = binding.runner(binding.work)
    assert editor.calls == 0
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == ("composite_feather_budget_exceeded",)
    assert set(result.reason_codes) <= COMPOSITE_PRECALL_REFUSALS
    assert _may_advance(result, None)  # type: ignore[arg-type]
    # Exactly at the budget the full feather runs.
    binding, editor, _ = _compose(_strategy(feather=1, feather_budget=64))
    result = binding.runner(binding.work)
    assert editor.calls == 1
    assert result.composite is not None and result.composite.provenance.inner_feather_px == 1


def _with_color_chunk(png: bytes, kind: bytes = b"sRGB", body: bytes = b"\x00") -> bytes:
    """Insert one colour chunk right after IHDR (signature 8 bytes plus a 25-byte IHDR)."""

    chunk = struct.pack(">I", len(body)) + kind + body
    chunk += struct.pack(">I", zlib.crc32(kind + body))
    return png[:33] + chunk + png[33:]


def test_untagged_route_refuses_a_color_tagged_source_before_the_editor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R2 WP12-A0 P3-A: the route declares untagged candidates, so a gAMA-tagged source
    # cannot match. The refusal happens before the editor call and advances.
    tagged = _with_color_chunk(assembly_fixtures.SOURCE, b"gAMA", struct.pack(">I", 45455))
    monkeypatch.setattr(assembly_fixtures, "SOURCE", tagged)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(tagged).hexdigest())

    binding, editor, _ = _compose(_strategy(color=CandidateColorMetadata.UNTAGGED))
    assert binding.work.edit_request is not None
    assert binding.work.edit_request.source.data == tagged
    result = binding.runner(binding.work)
    assert editor.calls == 0
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == ("composite_route_output_color_mismatch",)
    assert set(result.reason_codes) <= COMPOSITE_PRECALL_REFUSALS
    assert _may_advance(result, None)  # type: ignore[arg-type]

    # An undeclared route calls the editor; the post-call comparison still refuses.
    binding, editor, _ = _compose(_strategy(color=CandidateColorMetadata.UNDECLARED))
    result = binding.runner(binding.work)
    assert editor.calls == 1
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("composite_refused", "composite_candidate_color_mismatch")
    assert result.composite is None


def test_untagged_route_composites_an_srgb_chunk_only_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R2 WP12-A2 decision 25 (PM decision pending user review): an untagged candidate
    # is read as sRGB for a source whose only colour metadata is an sRGB chunk.
    tagged = _with_color_chunk(assembly_fixtures.SOURCE)
    monkeypatch.setattr(assembly_fixtures, "SOURCE", tagged)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(tagged).hexdigest())

    binding, editor, _ = _compose(_strategy(color=CandidateColorMetadata.UNTAGGED))
    result = binding.runner(binding.work)
    assert editor.calls == 1
    assert result.composite is not None, result.reason_codes
    provenance = result.composite.provenance
    assert provenance.candidate_color_interpretation == "untagged_as_srgb"
    assert provenance.color_chunks == ("sRGB",)
    assert provenance.outside_mismatch_pixels == 0


def test_untagged_route_accepts_an_untagged_source() -> None:
    binding, editor, _ = _compose(_strategy(color=CandidateColorMetadata.UNTAGGED))
    result = binding.runner(binding.work)
    assert editor.calls == 1
    assert result.composite is not None


def _direct(
    strategy: PreservationStrategy,
    work: CorrectionPipelineInput,
    *,
    editor: Editor | None = None,
    technical=None,  # type: ignore[no-untyped-def]
    cancel=lambda: False,  # type: ignore[no-untyped-def]
) -> tuple[CorrectionPipelineResult, Editor]:
    active = editor or Editor()
    verifier = technical or PipelineTechnicalVerifier(_profile(strategy))
    result = CorrectionPipeline(
        editor=adapt_contract_editor(active),
        technical_verifier=verifier,
        visual_verifier=Visual(work),
        preservation=strategy,
        cancel_requested=cancel,
    ).run(work)
    return result, active


def _instruction_only_work() -> CorrectionPipelineInput:
    binding, _, _ = _compose(_strategy(), capabilities=_capabilities(MaskTransport.NONE))
    return binding.work


def test_empty_missing_and_mismatched_masks_stop_before_the_editor() -> None:
    work = _instruction_only_work()
    empty = work.model_copy(update={"diagnostic_support_mask_png": _mask((0, 0, 0, 0))})
    result, editor = _direct(_strategy(), empty)
    assert (result.status, result.reason_codes) == (
        PipelineStatus.NO_OP,
        ("composite_support_mask_empty",),
    )
    assert editor.calls == 0
    # The coordinator pauses this verified no-op under its own job reason.
    assert _is_empty_mask_no_op(result)
    assert COMPOSITE_EMPTY_MASK_JOB_REASON == "candidate_support_mask_empty"

    missing = work.model_copy(update={"diagnostic_support_mask_png": None})
    result, editor = _direct(_strategy(), missing)
    assert not _is_empty_mask_no_op(result)
    assert (result.status, result.reason_codes) == (
        PipelineStatus.FAILED,
        ("composite_support_mask_missing",),
    )
    assert editor.calls == 0

    binding, _, _ = _compose(_strategy())
    other = binding.work.model_copy(update={"diagnostic_support_mask_png": _mask((2, 2, 4, 4))})
    result, editor = _direct(_strategy(), other)
    assert result.reason_codes == ("composite_support_mask_mismatch",)
    assert editor.calls == 0

    invalid = work.model_copy(update={"diagnostic_support_mask_png": b"not-a-mask"})
    result, _ = _direct(_strategy(), invalid)
    assert (result.status, result.reason_codes) == (
        PipelineStatus.FAILED,
        ("composite_support_mask_invalid",),
    )


def test_canvas_changes_are_refused_before_the_editor() -> None:
    fixed = _capabilities(MaskTransport.NONE).model_copy(
        update={"canvas_modes": frozenset({CanvasMode.FIXED_SIZE})}
    )
    binding, editor, _ = _compose(_strategy(), capabilities=fixed)
    result = binding.runner(binding.work)
    assert result.reason_codes == ("composite_canvas_unsupported",)
    assert editor.calls == 0

    explicit = _capabilities(MaskTransport.NONE).model_copy(
        update={"canvas_modes": frozenset({CanvasMode.EXPLICIT_SIZE})}
    )
    binding, _, _ = _compose(_strategy(), capabilities=explicit)
    request = binding.work.edit_request
    assert request is not None
    resized = request.model_copy(
        update={
            "canvas": CanvasRequest(mode=CanvasMode.EXPLICIT_SIZE, size={"width": 4, "height": 4})
        }
    )
    result, editor = _direct(_strategy(), binding.work.model_copy(update={"edit_request": resized}))
    assert result.reason_codes == ("composite_canvas_unsupported",)
    assert editor.calls == 0


def test_strategy_and_mode_bindings_fail_closed() -> None:
    binding, _, _ = _compose(_strategy())
    result, editor = _direct(NATIVE_ONLY_PRESERVATION, binding.work)
    assert result.reason_codes == ("preservation_strategy_mismatch",)
    assert editor.calls == 0

    native, _, _ = _compose(NATIVE_ONLY_PRESERVATION)
    forged = native.work.model_copy(update={"requested_preservation_mode": "pixel_exact"})
    result, editor = _direct(NATIVE_ONLY_PRESERVATION, forged)
    assert result.reason_codes == ("edit_request_preservation_mode_mismatch",)
    assert editor.calls == 0
    with pytest.raises(TypeError, match="explicit PreservationStrategy"):
        CorrectionPipeline(
            editor=Editor(),  # type: ignore[arg-type]
            technical_verifier=PipelineTechnicalVerifier(_profile(_strategy())),
            visual_verifier=Visual(),
            preservation="deterministic_composite",  # type: ignore[arg-type]
        )


def test_ambiguous_or_resized_candidates_fail_after_the_call() -> None:
    work = _compose(_strategy())[0].work
    result, _ = _direct(_strategy(), work, editor=Editor(_candidate_bytes(mode="RGBA")))
    assert result.status is PipelineStatus.FAILED
    assert result.terminal_stage is PipelineStage.TECHNICAL_VERIFY
    assert result.reason_codes == ("composite_refused", "composite_candidate_alpha_ambiguous")
    assert result.composite is None and result.technical_report is not None

    result, _ = _direct(_strategy(), work, editor=Editor(_candidate_bytes(size=(6, 8))))
    assert result.reason_codes == ("technical_verification_failed",)
    assert result.composite is None


class _FinalVerifier:
    def __init__(self, strategy: PreservationStrategy, mode: str) -> None:
        self.inner = PipelineTechnicalVerifier(_profile(strategy))
        self.mode = mode

    def __call__(self, request, result, **kwargs):  # type: ignore[no-untyped-def]
        report = self.inner(request, result, **kwargs)
        if not kwargs:
            return report
        if self.mode == "raise":
            raise RuntimeError("private final-verifier detail")
        if self.mode == "object":
            return object()
        assert report.pixel_metrics is not None
        metrics = report.pixel_metrics.model_copy(update={"outside_support_changed_pixels": 1})
        return report.model_copy(update={"pixel_metrics": metrics})


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("raise", "composite_final_verifier_failed"),
        ("object", "composite_verification_failed"),
        ("leak", "composite_verification_failed"),
    ],
)
def test_final_verification_failures_keep_only_raw_evidence(mode: str, reason: str) -> None:
    work = _compose(_strategy())[0].work
    result, _ = _direct(_strategy(), work, technical=_FinalVerifier(_strategy(), mode))
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == (reason,)
    assert result.composite is None
    assert result.technical_report is not None
    assert result.editor_result is not None and result.editor_result.candidate is not None
    assert result.technical_report.candidate_sha256 == (
        result.editor_result.candidate.descriptor.sha256
    )


def test_cancellation_between_composite_and_final_verification() -> None:
    work = _compose(_strategy())[0].work
    calls = {"count": 0}

    def cancel() -> bool:
        calls["count"] += 1
        return calls["count"] >= 4

    result, editor = _direct(_strategy(), work, cancel=cancel)
    assert editor.calls == 1
    assert result.status is PipelineStatus.CANCELLED
    assert result.terminal_stage is PipelineStage.TECHNICAL_VERIFY
    assert result.composite is None


class _FeatherLoopSwitch:
    """Flips a flag when the real feather loop starts, so a stop lands inside it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.entered = False
        original = composite_module.band_weights

        def wrapped(*args, **kwargs):  # type: ignore[no-untyped-def]
            self.entered = True
            return original(*args, **kwargs)

        monkeypatch.setattr(composite_module, "band_weights", wrapped)


def test_cancellation_or_deadline_stops_the_feather_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    work = _compose(_strategy(feather=2))[0].work
    switch = _FeatherLoopSwitch(monkeypatch)
    result, editor = _direct(_strategy(feather=2), work, cancel=lambda: switch.entered)
    assert switch.entered and editor.calls == 1
    assert result.status is PipelineStatus.CANCELLED
    assert result.terminal_stage is PipelineStage.TECHNICAL_VERIFY
    assert result.composite is None and result.technical_report is not None

    switch.entered = False
    timed = work.model_copy(update={"deadline_monotonic": 50.0})
    result = CorrectionPipeline(
        editor=adapt_contract_editor(Editor()),
        technical_verifier=PipelineTechnicalVerifier(_profile(_strategy(feather=2))),
        visual_verifier=Visual(timed),
        preservation=_strategy(feather=2),
        monotonic=lambda: 100.0 if switch.entered else 0.0,
    ).run(timed)
    assert switch.entered
    assert result.status is PipelineStatus.TIMED_OUT
    assert result.composite is None


def test_a_transient_stop_inside_the_feather_loop_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = _compose(_strategy(feather=2))[0].work
    switch = _FeatherLoopSwitch(monkeypatch)
    fired = {"count": 0}

    def cancel_once() -> bool:
        if switch.entered and fired["count"] == 0:
            fired["count"] = 1
            return True
        return False

    result, _ = _direct(_strategy(feather=2), work, cancel=cancel_once)
    # The loop stopped, but the stage check then saw no cancellation: never a success.
    assert fired["count"] == 1
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("composite_interrupted",)
    assert result.composite is None


def test_result_and_record_validators_bind_the_composite() -> None:
    binding, _, _ = _compose(_strategy())
    result = binding.runner(binding.work)
    composite = result.composite
    assert composite is not None
    values = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    with pytest.raises(ValueError, match="deterministic_composite strategy"):
        CorrectionPipelineResult(
            **{**values, "preservation_strategy": PreservationStrategyName.NATIVE_ONLY}
        )
    assert result.composite is not None and result.editor_result is not None
    with pytest.raises(ValueError, match="another candidate"):
        CorrectionPipelineResult(**{**values, "technical_report": composite.raw_technical_report})
    with pytest.raises(ValueError, match="another candidate"):
        CorrectionPipelineResult(**{**values, "editor_result": None})
    other_final = composite.final.model_copy(
        update={
            "descriptor": composite.final.descriptor.model_copy(
                update={"media_type": ImageMediaType.JPEG}
            )
        }
    )
    with pytest.raises(ValueError, match="does not match its provenance"):
        CompositeRecord(
            final=other_final,
            provenance=composite.provenance,
            raw_technical_report=composite.raw_technical_report,
            support_mask_png=composite.support_mask_png,
        )
    assert result.technical_report is not None
    with pytest.raises(ValueError, match="raw technical evidence"):
        CompositeRecord(
            final=composite.final,
            provenance=composite.provenance,
            raw_technical_report=result.technical_report,
            support_mask_png=composite.support_mask_png,
        )
    # The stored mask must be exactly the one the provenance binds.
    assert hashlib.sha256(composite.support_mask_png).hexdigest() == (
        composite.provenance.support_mask_sha256
    )
    with pytest.raises(ValueError, match="support mask does not match"):
        CompositeRecord(
            final=composite.final,
            provenance=composite.provenance,
            raw_technical_report=composite.raw_technical_report,
            support_mask_png=_mask((0, 0, 1, 1)),
        )


def test_technical_verifier_and_profile_guard_the_composite_contract() -> None:
    binding, _, _ = _compose(_strategy())
    result = binding.runner(binding.work)
    request = binding.work.edit_request
    assert request is not None and result.composite is not None
    assert result.editor_result is not None
    verifier = PipelineTechnicalVerifier(_profile(_strategy()))
    with pytest.raises(ValueError, match="required together"):
        verifier(request, result.editor_result, final_candidate=result.composite.final)
    native = PipelineTechnicalVerifier(_profile(NATIVE_ONLY_PRESERVATION))
    with pytest.raises(ValueError, match="deterministic_composite strategy"):
        native(
            request,
            result.editor_result,
            final_candidate=result.composite.final,
            composite_support_mask_png=binding.work.diagnostic_support_mask_png,
        )
    fixed = request.model_copy(update={"canvas": CanvasRequest(mode=CanvasMode.FIXED_SIZE)})
    with pytest.raises(ValueError, match="source canvas"):
        verifier(
            fixed,
            result.editor_result,
            final_candidate=result.composite.final,
            composite_support_mask_png=binding.work.diagnostic_support_mask_png,
        )
    with pytest.raises(TypeError, match="preservation strategy"):
        TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=BYTE_BOUND,
            max_image_pixels=PIXEL_BOUND,
            preservation="native_only",  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="technical bounds"):
        TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=BYTE_BOUND - 1,
            max_image_pixels=PIXEL_BOUND,
            preservation=_strategy(),
        )
    with pytest.raises(TypeError, match="preservation settings"):
        preservation_strategy_from_settings(
            {"strategy": "native_only"}, max_final_bytes=1, max_image_pixels=1
        )


@pytest.mark.parametrize("length", [1, 118, 119, 128])
def test_composite_image_id_stays_a_distinct_valid_registry_id(length: int) -> None:
    raw_id = "c" * length
    composite_id = _composite_image_id(raw_id)
    TypeAdapter(RegistryId).validate_python(composite_id)
    assert composite_id.endswith(".composite") and composite_id != raw_id
    if length <= 118:
        assert composite_id == raw_id + ".composite"
    else:
        # Long IDs keep a hash of the full raw ID, so two long IDs cannot collide.
        assert composite_id != _composite_image_id("d" + raw_id[1:])


def test_assembly_requires_an_explicit_strategy() -> None:
    with pytest.raises(TypeError, match="explicit preservation strategy"):
        assembly_module.assemble_correction_pipeline_input(
            _request(),
            preservation_strategy="native_only",
            host_contact_base_fraction=1.0,  # type: ignore[arg-type]
        )


def test_preservation_report_measures_the_raw_candidate_never_the_composite_final() -> None:
    # FP-01: the metric binds the raw editor candidate; the zero-tolerance composite-final
    # check stays the legacy pixel-ratio gate and never carries a metric report.
    from image_correction.preservation_metric import (
        PreservationMetricBinding,
        PreservationMetricParameters,
        PreservationMetricState,
    )

    parameters = PreservationMetricParameters(
        metric_id="aligned_tiled_residual_v1",
        tile_px=8,
        exterior_margin_px=0,
        max_registration_shift_px=2.0,
        registration_min_overlap_fraction=0.5,
        registration_trim_fraction=0.1,
        local_shift_radius_px=0,
        colour_fit_trim_fraction=0.1,
        colour_fit_max_samples=1024,
        max_colour_gain_deviation=0.2,
        max_colour_offset=20.0,
        min_exterior_tiles=1,
        min_tile_exterior_fraction=0.5,
        min_measured_exterior_fraction=0.5,
        tile_delta_e_threshold=2.3,
        tile_structure_threshold=2.0,
        pass_max_flagged_tile_ratio=0.0,
        reject_above_flagged_tile_ratio=0.1,
    )
    profile = TechnicalVerificationProfile(
        fixed_canvas_width=None,
        fixed_canvas_height=None,
        max_outside_support_change_ratio=0.0,
        max_protected_change_ratio=0.0,
        pixel_change_threshold=0,
        outside_support_mode="report",
        max_candidate_bytes=BYTE_BOUND,
        max_image_pixels=PIXEL_BOUND,
        preservation=_strategy(),
        preservation_metric=PreservationMetricBinding(parameters=parameters),
    )
    binding, _, _ = _compose(_strategy(), profile=profile)
    result = binding.runner(binding.work)

    composite = result.composite
    assert composite is not None and result.technical_report is not None
    raw_report = composite.raw_technical_report.preservation_report
    assert raw_report is not None
    assert raw_report.candidate_sha256 == composite.provenance.raw_candidate_sha256
    assert raw_report.candidate_sha256 != composite.provenance.final_sha256
    assert raw_report.state is not PreservationMetricState.WITHIN_CALIBRATED_BOUNDS
    assert raw_report.affects_outcome is False
    assert result.technical_report.candidate_sha256 == composite.provenance.final_sha256
    assert result.technical_report.preservation_report is None
