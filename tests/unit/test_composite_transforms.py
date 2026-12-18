"""CPU contract tests for composite mask dilation and route resolution (R2 WP12-A2).

Decision 30 (``mask_dilation_px``) and decision 35 (``max_resolution``) through the real
support assembly, composer, sent-request builder, pipeline, technical verifier, composite
primitive and re-verification on small synthetic rasters. Evidence class: mock_contract.
The editor and visual verifier are explicit test doubles; no model, GPU or network runs.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
import test_support_assembly as assembly_fixtures
from PIL import Image
from test_composite_pipeline import Visual
from test_support_assembly import _capabilities, _request

from image_correction.candidate_coordinator import (
    StoredCompositeError,
    _has_bound_raw_candidate,
    _may_advance,
    _result_summary,
    verify_stored_composite,
)
from image_correction.composite_transport import _sent_image_id, plan_sent_edit
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    PipelineTechnicalVerifier,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_contract_editor,
)
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_pipeline import (
    CompositeRecord,
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    SourceGeometryBounds,
    route_capability_preflight,
)
from image_correction.deterministic_composite import (
    COMPOSITE_PRECALL_REFUSALS,
    NATIVE_ONLY_PRESERVATION,
    CandidateColorMetadata,
    CompositeCode,
    CompositeInputs,
    CompositeOutcome,
    CompositeProvenance,
    CompositeRefusalError,
    CompositeResize,
    PreservationStrategy,
    PreservationStrategyName,
    RestoreResample,
    canonical_rgba8,
    deterministic_composite,
    dilate_mask,
    downscaled_png,
    encode_mask_png,
    resize_mask,
    resize_rgb,
    sent_geometry,
    verify_composite_outcome,
)
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    RawCandidateProvenance,
    ReferenceSupport,
)
from image_correction.masking import encode_binary_mask
from image_correction.references import BindingDecision
from image_correction.support_assembly import (
    ReferenceImageEvidence,
    assemble_correction_pipeline_input,
)

WIDTH, HEIGHT = 160, 96
PIXELS = WIDTH * HEIGHT
BYTE_BOUND = 1024 * 1024
MULTIPLE = 8
MAX_RESOLUTION = 80
SENT = (80, 48)
CANDIDATE_COLOR = (200, 40, 40)
# The placement region of the shared fixture plan, [0.25, 0.75] normalised.
PLACEMENT_BOX = (40, 24, 120, 72)


def _png(image: Image.Image) -> bytes:
    with io.BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _source_image() -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT))
    image.putdata(
        [((x * 3) % 256, (y * 5) % 256, (x * y) % 256) for y in range(HEIGHT) for x in range(WIDTH)]
    )
    return image


SOURCE = _png(_source_image())


def _mask(box: tuple[int, int, int, int], size: tuple[int, int] = (WIDTH, HEIGHT)) -> bytes:
    image = Image.new("L", size, 0)
    image.paste(255, box)
    return encode_binary_mask(image)


def _decoded(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as opened:
        return opened.convert("RGBA")


def _strategy(
    *,
    dilation: int = 0,
    max_resolution: int | None = None,
    feather: int = 0,
    restore_resample: RestoreResample = "bicubic",
) -> PreservationStrategy:
    return PreservationStrategy(
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=feather,
        png_compress_level=6,
        max_final_bytes=BYTE_BOUND,
        max_image_pixels=PIXELS,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNTAGGED,
        restore_resample=restore_resample,
        mask_dilation_px=dilation,
        max_resolution=max_resolution,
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
        max_image_pixels=PIXELS,
        preservation=strategy,
    )


# The route's own envelope admits only the downscaled canvas, as a managed route would.
BOUNDS = SourceGeometryBounds(min_side=8, max_side=80, max_pixels=4096, size_multiple=MULTIPLE)


class SizedEditor:
    """Return a solid candidate on exactly the canvas it received; record each request."""

    def __init__(self) -> None:
        self.requests: list[EditRequest] = []

    def pixels(self, width: int, height: int) -> Image.Image:
        return Image.new("RGB", (width, height), CANDIDATE_COLOR)

    def __call__(self, request: EditRequest) -> EditorResult:
        self.requests.append(request)
        size = request.source.descriptor.size
        data = _png(self.pixels(size.width, size.height))
        sha = hashlib.sha256(data).hexdigest()
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="candidate-1",
                role=ImageRole.CANDIDATE,
                sha256=sha,
                media_type=ImageMediaType.PNG,
                size=size,
                byte_count=len(data),
            ),
            data=data,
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
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
            ),
        )


@pytest.fixture
def large_source(monkeypatch: pytest.MonkeyPatch) -> bytes:
    monkeypatch.setattr(assembly_fixtures, "SOURCE", SOURCE)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(SOURCE).hexdigest())
    return SOURCE


class TexturedEditor(SizedEditor):
    """A candidate whose pixels differ by resampling filter (a solid one does not)."""

    def pixels(self, width: int, height: int) -> Image.Image:
        image = Image.new("RGB", (width, height))
        image.putdata(
            [
                ((x * 37) % 251, (y * 53) % 241, ((x + y) * 29) % 239)
                for y in range(height)
                for x in range(width)
            ]
        )
        return image


def _compose(
    strategy: PreservationStrategy,
    *,
    editor: SizedEditor | None = None,
    kind: str = "footprint",
    mask: MaskTransport = MaskTransport.NATIVE_MASK,
    bounds: SourceGeometryBounds | None = BOUNDS,
) -> tuple[Any, SizedEditor, Visual]:
    capability = _capabilities(mask)
    request = replace(_request(kind, capabilities=capability), max_image_pixels=PIXELS)
    editor = editor or SizedEditor()
    visual = Visual()
    route = CorrectionEditorRoute(
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=_profile(strategy),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        source_geometry=bounds,
        verify_with_diagnostic_support=mask is not MaskTransport.NATIVE_MASK,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        host_contact_base_fraction=None,
    ).compose("execution-1", request)
    visual.work = binding.work
    return binding, editor, visual


def _direct(
    strategy: PreservationStrategy,
    work: CorrectionPipelineInput,
    *,
    bounds: SourceGeometryBounds | None = BOUNDS,
) -> tuple[CorrectionPipelineResult, SizedEditor]:
    editor = SizedEditor()
    result = CorrectionPipeline(
        editor=adapt_contract_editor(editor),
        technical_verifier=PipelineTechnicalVerifier(
            _profile(strategy), diagnostic_support_mask_png=work.diagnostic_support_mask_png
        ),
        visual_verifier=Visual(work),
        preservation=strategy,
        capability_preflight=route_capability_preflight(bounds),
        size_multiple=MULTIPLE if bounds is not None else 1,
    ).run(work)
    return result, editor


def _inside(box: tuple[int, int, int, int], x: int, y: int) -> bool:
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def test_downscaled_route_restores_the_candidate_and_keeps_every_outside_pixel(
    large_source: bytes,
) -> None:
    binding, editor, visual = _compose(_strategy(max_resolution=MAX_RESOLUTION))
    result = binding.runner(binding.work)

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    (sent,) = editor.requests
    size = sent.source.descriptor.size
    assert (size.width, size.height) == SENT
    assert sent.source.descriptor.media_type is ImageMediaType.PNG
    assert sent.source.descriptor.image_id == "source-1.sent"
    assert {region.source_sha256 for region in sent.regions} == {sent.source.descriptor.sha256}
    # The mask is resampled nearest-neighbour, so it stays strictly binary.
    assert sent.native_mask is not None
    sent_mask = Image.open(io.BytesIO(sent.native_mask.image.data))
    assert sent_mask.size == SENT
    histogram = sent_mask.histogram()
    assert sum(histogram[1:255]) == 0 and histogram[0] and histogram[255]
    # The sent source is exactly the bicubic downscale of the reviewed source.
    expected_sent = resize_rgb(_source_image(), SENT, "bicubic")
    assert _decoded(sent.source.data).convert("RGB").tobytes() == expected_sent.tobytes()

    composite = result.composite
    assert composite is not None and result.editor_result is not None
    provenance = composite.provenance
    assert (provenance.sent_width, provenance.sent_height) == SENT
    assert (provenance.sent_scale_x, provenance.sent_scale_y) == (0.5, 0.5)
    assert (provenance.max_resolution, provenance.size_multiple) == (MAX_RESOLUTION, MULTIPLE)
    assert provenance.sent_source_sha256 == sent.source.descriptor.sha256
    assert provenance.restore_resample == "bicubic"
    assert provenance.source_sha256 == hashlib.sha256(large_source).hexdigest()
    # The raw candidate was verified in sent space, against the sent source.
    assert composite.raw_technical_report.source_sha256 == provenance.sent_source_sha256
    raw = result.editor_result.candidate
    assert raw is not None and raw.descriptor.size.width == SENT[0]

    final = _decoded(composite.final.data)
    source = _decoded(large_source)
    restored = resize_rgb(_decoded(raw.data), (WIDTH, HEIGHT), "bicubic").convert("RGBA")
    assert final.size == (WIDTH, HEIGHT)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            expected = restored if _inside(PLACEMENT_BOX, x, y) else source
            assert final.getpixel((x, y)) == expected.getpixel((x, y)), (x, y)
    restored_digest = hashlib.sha256(
        WIDTH.to_bytes(4, "big") + HEIGHT.to_bytes(4, "big") + restored.tobytes()
    ).hexdigest()
    assert provenance.restored_candidate_sha256 == restored_digest
    assert visual.judged == [provenance.final_sha256]
    assert _has_bound_raw_candidate(result)

    rechecked = verify_composite_outcome(
        CompositeInputs(
            source_bytes=large_source,
            raw_candidate_bytes=raw.data,
            support_mask_png=composite.support_mask_png,
            expected_source_sha256=None,
            expected_raw_candidate_sha256=None,
            expected_support_mask_sha256=None,
        ),
        CompositeOutcome(final_png=composite.final.data, provenance=provenance),
        max_image_pixels=PIXELS,
    )
    assert rechecked.outside_mismatch_pixels == 0


def test_without_max_resolution_the_same_source_is_refused_before_the_editor(
    large_source: bytes,
) -> None:
    binding, editor, _ = _compose(NATIVE_ONLY_PRESERVATION)
    result = binding.runner(binding.work)
    assert editor.requests == []
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("source_geometry_unsupported",)

    tight_min = SourceGeometryBounds(
        min_side=56, max_side=80, max_pixels=4096, size_multiple=MULTIPLE
    )
    composite_binding, composite_editor, _ = _compose(_strategy(), bounds=tight_min)
    composite_result = composite_binding.runner(composite_binding.work)
    assert composite_editor.requests == []
    assert composite_result.status is PipelineStatus.UNSUPPORTED
    assert composite_result.reason_codes == ("source_geometry_unsupported",)


def test_without_max_resolution_a_composite_route_downscales_to_route_bounds(
    large_source: bytes,
) -> None:
    binding, editor, _ = _compose(_strategy())
    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    (sent,) = editor.requests
    assert (sent.source.descriptor.size.width, sent.source.descriptor.size.height) == SENT
    assert result.sent_resize == CompositeResize(
        sent_width=SENT[0],
        sent_height=SENT[1],
        size_multiple=MULTIPLE,
        max_resolution=BOUNDS.max_side,
        sent_source_sha256=sent.source.descriptor.sha256,
        source_resample="bicubic",
        max_pixels=BOUNDS.max_pixels,
    )


def test_a_source_within_max_resolution_is_sent_unchanged(large_source: bytes) -> None:
    binding, editor, _ = _compose(_strategy(max_resolution=256), bounds=None)
    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    (sent,) = editor.requests
    assert sent.source.data == large_source
    assert binding.work.edit_request is not None
    assert sent == binding.work.edit_request
    assert result.composite is not None
    assert result.composite.provenance.sent_width is None
    assert result.composite.provenance.restored_candidate_sha256 is None


def _compose_with(strategy: PreservationStrategy, editor: Any, bounds: SourceGeometryBounds) -> Any:
    capability = _capabilities(MaskTransport.NATIVE_MASK)
    request = replace(_request("footprint", capabilities=capability), max_image_pixels=PIXELS)
    route = CorrectionEditorRoute(
        verify_with_diagnostic_support=False,
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=_profile(strategy),
        visual_verifier=Visual(),
        cancel_and_cleanup=lambda: None,
        source_geometry=bounds,
    )
    return ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        host_contact_base_fraction=None,
    ).compose("execution-1", request)


class FailingEditor(SizedEditor):
    def __call__(self, request: EditRequest) -> EditorResult:
        self.requests.append(request)
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.FAILED,
            reason_codes=("dummy_editor_failure",),
        )


def test_every_downscaled_terminal_result_carries_the_resize_record(
    large_source: bytes,
) -> None:
    """WP12-A2 QA P3-6: a failed or refused downscaled attempt names the sent canvas."""

    strategy = _strategy(max_resolution=MAX_RESOLUTION)
    binding, editor, _ = _compose(strategy)
    passed = binding.runner(binding.work)
    (sent,) = editor.requests
    expected = CompositeResize(
        sent_width=SENT[0],
        sent_height=SENT[1],
        size_multiple=MULTIPLE,
        max_resolution=MAX_RESOLUTION,
        sent_source_sha256=sent.source.descriptor.sha256,
        source_resample="bicubic",
        max_pixels=BOUNDS.max_pixels,
    )
    assert passed.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert passed.sent_resize == expected

    failing = FailingEditor()
    failed_binding = _compose_with(strategy, failing, BOUNDS)
    failed = failed_binding.runner(failed_binding.work)
    assert failed.status is PipelineStatus.FAILED and failed.composite is None
    assert failing.requests and failed.sent_resize == expected
    summary = _result_summary(failed, composite_artifact_id=None)
    assert summary["sent_resize"] == {
        "sent_width": SENT[0],
        "sent_height": SENT[1],
        "size_multiple": MULTIPLE,
        "max_resolution": MAX_RESOLUTION,
        "sent_source_sha256": expected.sent_source_sha256,
        "source_resample": expected.source_resample,
        "max_pixels": BOUNDS.max_pixels,
    }
    json.dumps(summary)

    # The deferred preflight refuses the sent canvas itself; the record still names it.
    narrow = SourceGeometryBounds(min_side=56, max_side=80, max_pixels=4096, size_multiple=MULTIPLE)
    unused = SizedEditor()
    refused_binding = _compose_with(strategy, unused, narrow)
    refused = refused_binding.runner(refused_binding.work)
    assert refused.status is PipelineStatus.UNSUPPORTED and unused.requests == []
    assert refused.sent_resize == expected

    # A route that sends the reviewed canvas records nothing and keeps the summary shape.
    unchanged_binding, _, _ = _compose(_strategy(max_resolution=256), bounds=None)
    unchanged = unchanged_binding.runner(unchanged_binding.work)
    assert unchanged.sent_resize is None
    assert "sent_resize" not in _result_summary(unchanged, composite_artifact_id=None)


def test_planned_sent_source_accepts_only_the_exact_downscale() -> None:
    """QA P3-5: the helper behind both route callbacks, branch by branch."""

    from image_correction.composite_transport import is_planned_sent_source

    strategy = _strategy(max_resolution=MAX_RESOLUTION)
    decoded = canonical_rgba8(SOURCE, max_image_pixels=PIXELS, role="source")
    planned = downscaled_png(
        decoded,
        SENT,
        6,
        source_resample="bicubic",
    )
    assert is_planned_sent_source(SOURCE, SOURCE, strategy, size_multiple=MULTIPLE)
    assert is_planned_sent_source(planned, SOURCE, strategy, size_multiple=MULTIPLE)
    # Another size multiple plans another canvas, so the same bytes are refused.
    assert not is_planned_sent_source(planned, SOURCE, strategy, size_multiple=32)
    # No downscale is planned without a bound, on native_only, or when the source fits.
    assert not is_planned_sent_source(planned, SOURCE, _strategy(), size_multiple=MULTIPLE)
    assert not is_planned_sent_source(
        planned, SOURCE, NATIVE_ONLY_PRESERVATION, size_multiple=MULTIPLE
    )
    fits = _strategy(max_resolution=WIDTH)
    assert not is_planned_sent_source(planned, SOURCE, fits, size_multiple=MULTIPLE)
    # A reviewed source that cannot be decoded exactly, or a bound that rounds a
    # side to zero, plans nothing.
    assert not is_planned_sent_source(planned, b"not a png", strategy, size_multiple=MULTIPLE)
    assert not is_planned_sent_source(planned, SOURCE, strategy, size_multiple=64)


def test_a_sent_resize_must_match_its_composite(large_source: bytes) -> None:
    binding, _, _ = _compose(_strategy(max_resolution=MAX_RESOLUTION))
    result = binding.runner(binding.work)
    assert result.sent_resize is not None
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    other = replace(result.sent_resize, sent_source_sha256="0" * 64)
    with pytest.raises(ValueError, match="another composite"):
        CorrectionPipelineResult(**{**fields, "sent_resize": other})
    with pytest.raises(ValueError, match="deterministic_composite"):
        CorrectionPipelineResult(
            **{
                **fields,
                "composite": None,
                "technical_report": None,
                "visual_report": None,
                "final_decision": None,
                "preservation_strategy": PreservationStrategyName.NATIVE_ONLY,
            }
        )


def test_dilated_route_permits_only_the_recorded_band(large_source: bytes) -> None:
    binding, editor, _ = _compose(_strategy(dilation=2), bounds=None)
    work = binding.work
    result = binding.runner(work)

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    reviewed = work.diagnostic_support_mask_png
    assert reviewed is not None
    dilated_box = (
        PLACEMENT_BOX[0] - 2,
        PLACEMENT_BOX[1] - 2,
        PLACEMENT_BOX[2] + 2,
        PLACEMENT_BOX[3] + 2,
    )
    (sent,) = editor.requests
    assert sent.source == work.edit_request.source  # type: ignore[union-attr]
    assert sent.native_mask is not None
    sent_mask = Image.open(io.BytesIO(sent.native_mask.image.data))
    assert sent_mask.getbbox() == dilated_box
    composite = result.composite
    assert composite is not None
    provenance = composite.provenance
    assert provenance.mask_dilation_px == 2
    assert provenance.reviewed_support_mask_sha256 == hashlib.sha256(reviewed).hexdigest()
    assert composite.reviewed_support_mask_png == reviewed
    assert composite.support_mask_png == sent.native_mask.image.data
    band = (dilated_box[2] - dilated_box[0]) * (dilated_box[3] - dilated_box[1]) - (
        (PLACEMENT_BOX[2] - PLACEMENT_BOX[0]) * (PLACEMENT_BOX[3] - PLACEMENT_BOX[1])
    )
    assert provenance.dilation_band_pixels == band
    assert provenance.dilation_band_changed_pixels == band
    final = _decoded(composite.final.data)
    source = _decoded(large_source)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            expected = (
                (*CANDIDATE_COLOR, 255) if _inside(dilated_box, x, y) else source.getpixel((x, y))
            )
            assert final.getpixel((x, y)) == expected, (x, y)

    summary = _result_summary(
        result,
        composite_artifact_id="final-1",
        support_mask_artifact_id="mask-1",
        reviewed_support_mask_artifact_id="reviewed-1",
    )
    linked = summary["composite"]
    assert isinstance(linked, dict)
    assert linked["reviewed_support_mask_artifact_id"] == "reviewed-1"
    plain = _result_summary(result, composite_artifact_id="final-1")
    assert "reviewed_support_mask_artifact_id" not in plain["composite"]  # type: ignore[operator]

    with pytest.raises(ValueError, match="reviewed mask does not match"):
        CompositeRecord(
            final=composite.final,
            provenance=provenance,
            raw_technical_report=composite.raw_technical_report,
            support_mask_png=composite.support_mask_png,
        )


def test_dilation_and_downscale_compose(large_source: bytes) -> None:
    binding, editor, _ = _compose(_strategy(dilation=2, max_resolution=MAX_RESOLUTION))
    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    (sent,) = editor.requests
    assert sent.native_mask is not None
    assert composite_mask_nearest(result) == sent.native_mask.image.data
    assert result.composite is not None
    provenance = result.composite.provenance
    assert provenance.mask_dilation_px == 2 and provenance.sent_width == SENT[0]


def test_region_guide_route_receives_the_dilated_downscaled_guide(large_source: bytes) -> None:
    # A Gemini-style visual-hint route: the guide follows the same transform as a mask.
    binding, editor, _ = _compose(
        _strategy(dilation=2, max_resolution=MAX_RESOLUTION), mask=MaskTransport.VISUAL_HINT
    )
    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    (sent,) = editor.requests
    assert sent.native_mask is None and sent.region_guide is not None
    assert sent.region_guide.image.descriptor.role is ImageRole.REGION_GUIDE
    assert composite_mask_nearest(result) == sent.region_guide.image.data


def composite_mask_nearest(result: CorrectionPipelineResult) -> bytes:
    assert result.composite is not None
    dilated = Image.open(io.BytesIO(result.composite.support_mask_png))
    return encode_mask_png(resize_mask(dilated, SENT), 6)


class _FakeStore:
    def __init__(self, source: bytes) -> None:
        self.artifacts: dict[str, bytes] = {}
        self.items: list[Any] = []
        self.add("source", CorrectionArtifactKind.SOURCE_IMAGE, source)

    def add(self, artifact_id: str, kind: CorrectionArtifactKind, data: bytes) -> str:
        self.artifacts[artifact_id] = data
        self.items.append(
            SimpleNamespace(
                artifact_id=artifact_id, kind=kind, sha256=hashlib.sha256(data).hexdigest()
            )
        )
        return artifact_id

    def read_artifact(self, artifact_id: str) -> bytes:
        return self.artifacts[artifact_id]

    def artifacts_for_job(self, _job_id: str) -> list[Any]:
        return list(self.items)


def test_stored_dilated_and_downscaled_composite_rechecks_from_artifacts(
    large_source: bytes,
) -> None:
    binding, _, _ = _compose(_strategy(dilation=1, max_resolution=MAX_RESOLUTION))
    result = binding.runner(binding.work)
    composite = result.composite
    assert composite is not None and result.editor_result is not None
    raw = result.editor_result.candidate
    assert raw is not None
    store = _FakeStore(large_source)
    store.add("raw", CorrectionArtifactKind.RAW_CANDIDATE, raw.data)
    store.add("final", CorrectionArtifactKind.COMPOSITE_CANDIDATE, composite.final.data)
    store.add("mask", CorrectionArtifactKind.SUPPORT_MASK, composite.support_mask_png)
    assert composite.reviewed_support_mask_png is not None
    store.add("reviewed", CorrectionArtifactKind.SUPPORT_MASK, composite.reviewed_support_mask_png)
    summary = _result_summary(
        result,
        composite_artifact_id="final",
        support_mask_artifact_id="mask",
        reviewed_support_mask_artifact_id="reviewed",
    )
    store.artifacts["report"] = json.dumps(summary).encode()
    # The verifier rehashes the exact report bytes it scans (R3-D), so the record binds them.
    record = SimpleNamespace(
        job_id="job-1",
        result_artifact_id="report",
        result_sha256=hashlib.sha256(store.artifacts["report"]).hexdigest(),
        raw_candidate_artifact_id="raw",
    )
    measured = verify_stored_composite(
        store,  # type: ignore[arg-type]
        record,  # type: ignore[arg-type]
        max_image_pixels=PIXELS,
    )
    assert measured.outside_mismatch_pixels == 0

    # Report bytes that differ from the bound digest are refused before parsing.
    store.artifacts["report"] = json.dumps(summary).encode() + b" "
    with pytest.raises(StoredCompositeError, match="candidate report hash mismatch"):
        verify_stored_composite(store, record, max_image_pixels=PIXELS)  # type: ignore[arg-type]

    unlinked = dict(summary)
    unlinked["composite"] = {
        key: value
        for key, value in summary["composite"].items()  # type: ignore[union-attr]
        if key != "reviewed_support_mask_artifact_id"
    }
    store.artifacts["report"] = json.dumps(unlinked).encode()
    record.result_sha256 = hashlib.sha256(store.artifacts["report"]).hexdigest()
    with pytest.raises(StoredCompositeError, match="reviewed mask is not linked"):
        verify_stored_composite(store, record, max_image_pixels=PIXELS)  # type: ignore[arg-type]

    # The undilated mask in place of the reviewed one fails the bound digest.
    swapped = json.loads(json.dumps(summary))
    swapped["composite"]["reviewed_support_mask_artifact_id"] = "mask"
    store.artifacts["report"] = json.dumps(swapped).encode()
    record.result_sha256 = hashlib.sha256(store.artifacts["report"]).hexdigest()
    with pytest.raises(CompositeRefusalError, match="composite_hash_mismatch"):
        verify_stored_composite(store, record, max_image_pixels=PIXELS)  # type: ignore[arg-type]


def test_global_edit_larger_than_max_resolution_is_refused_before_the_editor(
    large_source: bytes,
) -> None:
    binding, editor, _ = _compose(
        _strategy(max_resolution=MAX_RESOLUTION), kind="global", mask=MaskTransport.NONE
    )
    result = binding.runner(binding.work)
    assert editor.requests == []
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == ("composite_resolution_unsupported",)
    assert _may_advance(result, None)  # type: ignore[arg-type]


def _instruction_only_work() -> CorrectionPipelineInput:
    binding, _, _ = _compose(_strategy(), mask=MaskTransport.NONE, bounds=None)
    return binding.work


def test_a_mask_lost_by_the_downscale_is_an_advanceable_refusal(large_source: bytes) -> None:
    # Pillow nearest samples odd source pixels at a 2x downscale; one even pixel vanishes.
    work = _instruction_only_work().model_copy(
        update={"diagnostic_support_mask_png": _mask((10, 10, 11, 11))}
    )
    result, editor = _direct(_strategy(max_resolution=MAX_RESOLUTION), work)
    assert editor.requests == []
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("composite_resolution_mask_lost",)
    assert set(result.reason_codes) <= COMPOSITE_PRECALL_REFUSALS
    assert _may_advance(result, None)  # type: ignore[arg-type]


def test_a_dilation_that_fills_the_canvas_is_refused(large_source: bytes) -> None:
    work = _instruction_only_work().model_copy(
        update={"diagnostic_support_mask_png": _mask((1, 1, WIDTH - 1, HEIGHT - 1))}
    )
    result, editor = _direct(_strategy(dilation=1), work, bounds=None)
    assert editor.requests == []
    assert result.reason_codes == ("composite_support_mask_full",)
    assert result.status is PipelineStatus.UNSUPPORTED


def test_instruction_only_route_checks_the_raw_against_the_sent_mask(large_source: bytes) -> None:
    work = _instruction_only_work()
    seen: list[bytes | None] = []
    inner = PipelineTechnicalVerifier(
        _profile(_strategy(max_resolution=MAX_RESOLUTION)),
        diagnostic_support_mask_png=work.diagnostic_support_mask_png,
    )

    def verifier(request: EditRequest, result: EditorResult, **kwargs: Any) -> Any:
        seen.append(kwargs.get("raw_support_mask_png"))
        return inner(request, result, **kwargs)

    result = CorrectionPipeline(
        editor=adapt_contract_editor(SizedEditor()),
        technical_verifier=verifier,
        visual_verifier=Visual(work),
        preservation=_strategy(max_resolution=MAX_RESOLUTION),
        capability_preflight=route_capability_preflight(BOUNDS),
        size_multiple=MULTIPLE,
    ).run(work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    raw_mask = seen[0]
    assert raw_mask is not None
    assert Image.open(io.BytesIO(raw_mask)).size == SENT
    # The final check runs on the reviewed canvas without the sent-canvas mask.
    assert seen[1] is None


def test_sent_request_builder_guards() -> None:
    work = _instruction_only_work()
    request = work.edit_request
    mask = work.diagnostic_support_mask_png
    assert request is not None and mask is not None
    with pytest.raises(TypeError, match="deterministic_composite"):
        plan_sent_edit(request, mask, NATIVE_ONLY_PRESERVATION, size_multiple=1)
    identity = plan_sent_edit(request, mask, _strategy(), size_multiple=1)
    assert identity.request is request and not identity.transformed
    assert identity.support_mask_png == mask and identity.resize is None


def _reference_work(reference: bytes) -> CorrectionPipelineInput:
    """Assemble a reviewed 8x8 visual-guide edit that carries one accepted reference."""

    capabilities = _capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.MULTIPLE)
    executor = assembly_fixtures.SamExecutor((assembly_fixtures._mask((1, 1, 7, 7)),))
    request = replace(_request(reference=True, capabilities=capabilities), max_image_pixels=PIXELS)
    assert request.evidence is not None
    binding = assembly_fixtures._reference_binding(BindingDecision.ACCEPTED).model_copy(
        update={"reference_sha256": hashlib.sha256(reference).hexdigest()}
    )
    request = replace(
        request,
        evidence=replace(
            request.evidence,
            reference_bindings=(binding,),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", reference)
            },
        ),
    )
    request = assembly_fixtures._approved(request, executor)
    return assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=_strategy(),
        host_contact_base_fraction=1.0,
    )


def test_an_oversized_reference_follows_the_same_downscale_rule() -> None:
    """Decision 35: references use the source rule, even when the source already fits."""

    reference_image = Image.new("RGB", (160, 80))
    reference_image.putdata(
        [((x * 7) % 256, (y * 3) % 256, 90) for y in range(80) for x in range(160)]
    )
    reference = _png(reference_image)
    work = _reference_work(reference)
    request, mask = work.edit_request, work.diagnostic_support_mask_png
    assert request is not None and mask is not None
    sent = plan_sent_edit(request, mask, _strategy(max_resolution=64), size_multiple=MULTIPLE)
    # The 8x8 source is within the bound, so it and its mask are sent unchanged.
    assert sent.request.source == request.source and sent.resize is None
    assert sent.support_mask_png == mask and not sent.transformed
    (bound,) = sent.request.references
    assert bound.reference_id == "ref1" and bound.edit_ids == request.references[0].edit_ids
    assert bound.image.descriptor.size.width == 64 and bound.image.descriptor.size.height == 32
    assert bound.image.descriptor.image_id.endswith(".sent")
    expected = downscaled_png(
        canonical_rgba8(reference, max_image_pixels=PIXELS, role="source"),
        (64, 32),
        6,
        source_resample="bicubic",
    )
    assert bound.image.data == expected
    assert bound.image.descriptor.sha256 == hashlib.sha256(expected).hexdigest()
    # A reference that already fits is forwarded as the same binding.
    small = plan_sent_edit(request, mask, _strategy(max_resolution=256), size_multiple=MULTIPLE)
    assert small.request is request


def test_a_reference_that_cannot_be_resampled_exactly_is_refused() -> None:
    reference = _png(Image.new("RGBA", (160, 80), (10, 20, 30, 128)))
    work = _reference_work(reference)
    request, mask = work.edit_request, work.diagnostic_support_mask_png
    assert request is not None and mask is not None
    with pytest.raises(CompositeRefusalError) as refused:
        plan_sent_edit(request, mask, _strategy(max_resolution=64), size_multiple=MULTIPLE)
    assert refused.value.code is CompositeCode.RESOLUTION_UNSUPPORTED
    assert CompositeCode.RESOLUTION_UNSUPPORTED in COMPOSITE_PRECALL_REFUSALS


def test_a_long_sent_image_id_stays_within_the_contract_limit() -> None:
    assert _sent_image_id("source-1") == "source-1.sent"
    long_id = "i" * 128
    sent_id = _sent_image_id(long_id)
    assert len(sent_id) == 128 and sent_id.endswith(".sent")
    assert _sent_image_id("j" * 128) != sent_id


def test_technical_verifier_guards_the_sent_mask(large_source: bytes) -> None:
    binding, _, _ = _compose(_strategy(max_resolution=MAX_RESOLUTION))
    result = binding.runner(binding.work)
    request = binding.work.edit_request
    assert request is not None and result.composite is not None
    assert result.editor_result is not None
    verifier = PipelineTechnicalVerifier(_profile(_strategy()))
    with pytest.raises(ValueError, match="reviewed canvas only"):
        verifier(
            request,
            result.editor_result,
            final_candidate=result.composite.final,
            composite_support_mask_png=result.composite.support_mask_png,
            raw_support_mask_png=result.composite.support_mask_png,
        )
    native = PipelineTechnicalVerifier(
        TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=BYTE_BOUND,
            max_image_pixels=PIXELS,
            preservation=NATIVE_ONLY_PRESERVATION,
        )
    )
    with pytest.raises(ValueError, match="requires the composite strategy"):
        native(request, result.editor_result, raw_support_mask_png=b"mask")


def test_pipeline_rejects_an_invalid_size_multiple() -> None:
    with pytest.raises(ValueError, match="size multiple"):
        CorrectionPipeline(
            editor=SizedEditor(),  # type: ignore[arg-type]
            technical_verifier=PipelineTechnicalVerifier(_profile(_strategy())),
            visual_verifier=Visual(),
            preservation=_strategy(),
            size_multiple=0,
        )


# Primitive-level checks (decisions 30 and 35).


@pytest.mark.parametrize(
    ("size", "max_resolution", "multiple", "expected"),
    [
        ((160, 96), None, 8, (160, 96)),
        ((160, 96), 160, 8, (160, 96)),
        ((160, 96), 80, 8, (80, 48)),
        ((1000, 600), 512, 16, (512, 304)),
        ((600, 1000), 512, 16, (304, 512)),
        ((1001, 7), 100, 1, (100, 0)),
    ],
)
def test_sent_geometry_downscales_only_and_rounds_down(
    size: tuple[int, int],
    max_resolution: int | None,
    multiple: int,
    expected: tuple[int, int],
) -> None:
    if 0 in expected:
        with pytest.raises(CompositeRefusalError, match="composite_resolution_unsupported"):
            sent_geometry(*size, max_resolution, multiple)
        return
    assert sent_geometry(*size, max_resolution, multiple) == expected


def test_sent_geometry_rejects_an_invalid_multiple() -> None:
    with pytest.raises(ValueError, match="size multiple"):
        sent_geometry(10, 10, None, 0)


def test_restore_resample_override_uses_the_configured_filter() -> None:
    image = _source_image()
    assert (
        resize_rgb(image, SENT, "lanczos").tobytes()
        == image.resize(SENT, Image.Resampling.LANCZOS).tobytes()
    )
    assert (
        resize_rgb(image, SENT, "bilinear").tobytes()
        == image.resize(SENT, Image.Resampling.BILINEAR).tobytes()
    )
    assert (
        resize_rgb(image, SENT, "lanczos").tobytes() != resize_rgb(image, SENT, "bicubic").tobytes()
    )


@pytest.mark.parametrize("filter_name", ["lanczos", "bilinear"])
def test_route_restore_resample_restores_and_records_the_configured_filter(
    large_source: bytes, filter_name: RestoreResample
) -> None:
    binding, editor, _ = _compose(
        _strategy(max_resolution=MAX_RESOLUTION, restore_resample=filter_name),
        editor=TexturedEditor(),
    )
    result = binding.runner(binding.work)

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    composite = result.composite
    assert composite is not None and result.editor_result is not None
    assert composite.provenance.restore_resample == filter_name
    raw = result.editor_result.candidate
    assert raw is not None
    restored = resize_rgb(_decoded(raw.data), (WIDTH, HEIGHT), filter_name).convert("RGBA")
    digest = hashlib.sha256(
        WIDTH.to_bytes(4, "big") + HEIGHT.to_bytes(4, "big") + restored.tobytes()
    ).hexdigest()
    assert composite.provenance.restored_candidate_sha256 == digest
    other = resize_rgb(_decoded(raw.data), (WIDTH, HEIGHT), "bicubic").convert("RGBA")
    assert other.tobytes() != restored.tobytes()
    # The sent source is still the bicubic downscale the digest binds.
    (sent,) = editor.requests
    assert (
        _decoded(sent.source.data).convert("RGB").tobytes()
        == resize_rgb(_source_image(), SENT, "bicubic").tobytes()
    )


def test_composite_strategy_refuses_a_missing_or_unknown_restore_filter() -> None:
    for bad in (None, "nearest"):
        with pytest.raises(ValueError, match="restore resample"):
            _strategy(restore_resample=bad)  # type: ignore[arg-type]


def test_resize_filters_are_bicubic_and_nearest() -> None:
    image = _source_image()
    assert (
        resize_rgb(image, SENT, "bicubic").tobytes()
        == image.resize(SENT, Image.Resampling.BICUBIC).tobytes()
    )
    assert (
        resize_rgb(image, SENT, "bicubic").tobytes()
        != image.resize(SENT, Image.Resampling.LANCZOS).tobytes()
    )
    # RGBA input is resized as opaque RGB, so no premultiplied path runs.
    assert resize_rgb(image.convert("RGBA"), SENT, "bicubic").mode == "RGB"
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    mask.paste(255, (3, 3, 50, 41))
    resized = resize_mask(mask, SENT)
    assert sum(resized.histogram()[1:255]) == 0
    assert resized.tobytes() == mask.resize(SENT, Image.Resampling.NEAREST).tobytes()


def test_dilate_mask_grows_a_chessboard_square_and_stops_at_the_border() -> None:
    mask = Image.new("L", (9, 9), 0)
    mask.putpixel((4, 4), 255)
    assert dilate_mask(mask, 2).getbbox() == (2, 2, 7, 7)
    corner = Image.new("L", (9, 9), 0)
    corner.putpixel((0, 0), 255)
    assert dilate_mask(corner, 3).getbbox() == (0, 0, 4, 4)
    assert dilate_mask(mask, 0).tobytes() == mask.tobytes()
    # No source ceiling (decision 315): a dilation above the former 64 cap is the profile's choice.
    assert dilate_mask(mask, 65).getbbox() == (0, 0, 9, 9)
    for invalid in (-1, 1.5, True):
        with pytest.raises(ValueError, match="dilation"):
            dilate_mask(mask, invalid)  # type: ignore[arg-type]


def _inputs(
    *,
    candidate: bytes,
    mask: bytes,
    reviewed: bytes | None = None,
    resize: CompositeResize | None = None,
) -> CompositeInputs:
    return CompositeInputs(
        source_bytes=SOURCE,
        raw_candidate_bytes=candidate,
        support_mask_png=mask,
        expected_source_sha256=hashlib.sha256(SOURCE).hexdigest(),
        expected_raw_candidate_sha256=hashlib.sha256(candidate).hexdigest(),
        expected_support_mask_sha256=hashlib.sha256(mask).hexdigest(),
        reviewed_support_mask_png=reviewed,
        resize=resize,
    )


REVIEWED = _mask((40, 24, 120, 72))
DILATED = _mask((38, 22, 122, 74))
FULL_CANDIDATE = _png(Image.new("RGB", (WIDTH, HEIGHT), CANDIDATE_COLOR))
SENT_CANDIDATE = _png(Image.new("RGB", SENT, CANDIDATE_COLOR))
RESIZE = CompositeResize(
    sent_width=SENT[0],
    sent_height=SENT[1],
    size_multiple=MULTIPLE,
    max_resolution=MAX_RESOLUTION,
    # The sent source is re-derived from the reviewed source during verification.
    sent_source_sha256=hashlib.sha256(
        downscaled_png(
            canonical_rgba8(SOURCE, max_image_pixels=PIXELS, role="source"),
            SENT,
            6,
            source_resample="bicubic",
        )
    ).hexdigest(),
    source_resample="bicubic",
)


@pytest.mark.parametrize(
    ("mask", "reviewed", "dilation"),
    [
        (DILATED, None, 2),
        (REVIEWED, REVIEWED, 0),
        (_mask((39, 22, 122, 74)), REVIEWED, 2),
        (DILATED, REVIEWED, 1),
    ],
)
def test_dilation_mismatch_is_refused(mask: bytes, reviewed: bytes | None, dilation: int) -> None:
    with pytest.raises(CompositeRefusalError, match="composite_dilation_mismatch"):
        deterministic_composite(
            _inputs(candidate=FULL_CANDIDATE, mask=mask, reviewed=reviewed),
            _strategy(dilation=dilation),
        )


def test_resize_evidence_is_checked_against_the_strategy_and_the_candidate() -> None:
    strategy = _strategy(max_resolution=MAX_RESOLUTION)
    # A full-size candidate for a route that must downscale this source.
    with pytest.raises(CompositeRefusalError, match="composite_verification_failed"):
        deterministic_composite(_inputs(candidate=FULL_CANDIDATE, mask=REVIEWED), strategy)
    with pytest.raises(CompositeRefusalError, match="composite_candidate_canvas_mismatch"):
        deterministic_composite(
            _inputs(candidate=FULL_CANDIDATE, mask=REVIEWED, resize=RESIZE), strategy
        )
    for changed in (
        replace(RESIZE, sent_width=72),
        replace(RESIZE, max_resolution=96),
        replace(RESIZE, sent_source_sha256="not-a-digest"),
        # A candidate made from any other image than the bound downscale.
        replace(RESIZE, sent_source_sha256="a" * 64),
    ):
        with pytest.raises(CompositeRefusalError, match="composite_verification_failed"):
            deterministic_composite(
                _inputs(candidate=SENT_CANDIDATE, mask=REVIEWED, resize=changed), strategy
            )
    outcome = deterministic_composite(
        _inputs(candidate=SENT_CANDIDATE, mask=REVIEWED, resize=RESIZE), strategy
    )
    inputs = _inputs(candidate=SENT_CANDIDATE, mask=REVIEWED)
    assert verify_composite_outcome(inputs, outcome, max_image_pixels=PIXELS).support_pixels
    with pytest.raises(CompositeRefusalError, match="composite_verification_failed"):
        verify_composite_outcome(
            replace(inputs, resize=replace(RESIZE, sent_source_sha256="b" * 64)),
            outcome,
            max_image_pixels=PIXELS,
        )
    tampered = outcome.provenance.model_copy(update={"restored_candidate_sha256": "c" * 64})
    with pytest.raises(CompositeRefusalError, match="composite_verification_failed"):
        verify_composite_outcome(
            inputs, CompositeOutcome(outcome.final_png, tampered), max_image_pixels=PIXELS
        )


@pytest.mark.parametrize("filter_name", ["lanczos", "bilinear"])
def test_reverification_restores_with_the_recorded_filter_and_refuses_another(
    filter_name: RestoreResample,
) -> None:
    ramp = Image.new("RGB", SENT)
    ramp.putdata(
        [
            ((x * 3) % 256, (y * 5) % 256, (x * y) % 256)
            for y in range(SENT[1])
            for x in range(SENT[0])
        ]
    )
    candidate = _png(ramp)
    strategy = _strategy(max_resolution=MAX_RESOLUTION, restore_resample=filter_name)
    outcome = deterministic_composite(
        _inputs(candidate=candidate, mask=REVIEWED, resize=RESIZE), strategy
    )
    assert outcome.provenance.restore_resample == filter_name
    inputs = _inputs(candidate=candidate, mask=REVIEWED)
    # The stored final is re-derived with the filter its provenance names, not a fixed one.
    assert verify_composite_outcome(inputs, outcome, max_image_pixels=PIXELS).support_pixels
    other = "bicubic"
    swapped = outcome.provenance.model_copy(update={"restore_resample": other})
    with pytest.raises(CompositeRefusalError, match="composite_verification_failed"):
        verify_composite_outcome(
            inputs, CompositeOutcome(outcome.final_png, swapped), max_image_pixels=PIXELS
        )


def test_reverification_checks_the_dilation_band_and_reviewed_mask() -> None:
    outcome = deterministic_composite(
        _inputs(candidate=FULL_CANDIDATE, mask=DILATED, reviewed=REVIEWED), _strategy(dilation=2)
    )
    inputs = _inputs(candidate=FULL_CANDIDATE, mask=DILATED, reviewed=REVIEWED)
    verify_composite_outcome(inputs, outcome, max_image_pixels=PIXELS)
    with pytest.raises(CompositeRefusalError, match="composite_hash_mismatch"):
        verify_composite_outcome(
            replace(inputs, reviewed_support_mask_png=None), outcome, max_image_pixels=PIXELS
        )
    tampered = outcome.provenance.model_copy(update={"dilation_band_changed_pixels": 0})
    with pytest.raises(CompositeRefusalError, match="composite_verification_failed"):
        verify_composite_outcome(
            inputs, CompositeOutcome(outcome.final_png, tampered), max_image_pixels=PIXELS
        )


def _provenance_payload() -> dict[str, Any]:
    outcome = deterministic_composite(
        _inputs(candidate=SENT_CANDIDATE, mask=REVIEWED, resize=RESIZE),
        _strategy(max_resolution=MAX_RESOLUTION),
    )
    return outcome.provenance.model_dump(mode="json")


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"sent_width": None}, "complete or absent"),
        ({"restore_resample": None}, "complete or absent"),
        ({"sent_scale_x": 0.4}, "resize geometry"),
        ({"sent_height": 40}, "resize geometry"),
        ({"max_resolution": 160}, "resize geometry"),
        ({"mask_dilation_px": 1}, "reviewed mask is recorded"),
        ({"reviewed_support_mask_sha256": "d" * 64}, "reviewed mask is recorded"),
        ({"dilation_band_pixels": 5}, "no dilation band"),
        ({"restore_resample": "nearest"}, "restore_resample"),
    ],
)
def test_provenance_rejects_inconsistent_transform_evidence(
    update: dict[str, Any], message: str
) -> None:
    payload = {**_provenance_payload(), **update}
    with pytest.raises(ValueError, match=message):
        CompositeProvenance.model_validate(payload)


def test_provenance_round_trips_through_json() -> None:
    payload = _provenance_payload()
    restored = CompositeProvenance.model_validate(json.loads(json.dumps(payload)))
    assert restored.sent_scale_x == 0.5 and restored.sent_scale_y == 0.5


def _build_scoped_pipeline_request(
    *,
    mode: str,
    width: int = 160,
    height: int = 96,
    user_mask: bytes | None = None,
):  # type: ignore[no-untyped-def]
    import base64 as _b64
    import hashlib
    import io
    from dataclasses import replace as _replace

    from PIL import Image, ImageDraw

    import image_correction.support_assembly as assembly_module
    from image_correction.audit_plan import (
        AuditPlan,
        AuditPlanValidationContext,
    )
    from image_correction.editor_contracts import (
        CancellationSupport,
        CanvasMode,
        CapabilityEvidenceBinding,
        ConcurrencyMode,
        EditorCapabilities,
        IdempotencySupport,
        MaskExecutionEvidence,
        MaskTransport,
        ReferenceSupport,
    )
    from image_correction.evaluation_replay import (
        PlannerEvidenceSource,
        ReviewedPlanProvenance,
        ReviewedPlanReplay,
        canonical_plan_sha256,
    )
    from image_correction.resources import configured_tf32
    from image_correction.sam3_contracts import (
        PixelBox,
        SamCandidate,
        SamProvenance,
        SamQueryResult,
        SamResponse,
    )
    from image_correction.support_assembly import (
        CandidateApproval,
        CorrectionPolicy,
        SupportAssemblyEvidence,
        SupportAssemblyRequest,
        policy_sha256,
    )
    from image_correction.support_preview import SupportPreviewSettings

    src_buf = io.BytesIO()
    Image.new("RGB", (width, height), (20, 30, 40)).save(src_buf, format="PNG")
    source_png = src_buf.getvalue()
    source_sha = hashlib.sha256(source_png).hexdigest()

    def rect_mask(box: tuple[int, int, int, int]) -> bytes:
        img = Image.new("L", (width, height), 0)
        ImageDraw.Draw(img).rectangle([box[0], box[1], box[2] - 1, box[3] - 1], fill=255)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    is_placement = mode == "placement"
    policy = CorrectionPolicy(
        allow_layout_change=is_placement,
        allow_pose_change=is_placement,
        allow_global_edit=False,
        preservation_mode="semantic",
        placement_approval="approved_scope" if is_placement else "review_required",
        max_extra_vlm_calls=1,
    )
    if mode == "remove_roi":
        # Center [0.4, 0.375, 0.6, 0.625] on 160x96 = (64, 36, 96, 60); +16px dilation fits.
        selector = [0.4, 0.375, 0.6, 0.625]
        plan_payload = {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": "q1",
                    "kind": "entity",
                    "text": "Remove the sticker from the bottle.",
                    "source": {
                        "kind": "user_prompt",
                        "ref": "original_prompt",
                        "span": "no sticker",
                    },
                    "depends_on": [],
                    "status": "violated",
                    "evidence": "A sticker is visible on the bottle.",
                    "observation_type": "visible",
                }
            ],
            "entities": [
                {
                    "id": "e1",
                    "description": "The sticker.",
                    "visibility": "visible",
                    "box_xyxy_norm": selector,
                }
            ],
            "knowledge_decisions": [],
            "regions": [
                {
                    "id": "r1",
                    "kind": "existing",
                    "target_entity_ids": ["e1"],
                    "sam_text": "sticker",
                    "selection": "roi",
                    "selector_box_xyxy_norm": selector,
                    "source_selector_box_xyxy_norm": selector,
                    "parent_region_id": None,
                    "box_xyxy_norm": None,
                    "purpose": "Select the sticker inside its source selector.",
                }
            ],
            "edits": [
                {
                    "id": "ed1",
                    "requirement_ids": ["q1"],
                    "operation": "remove",
                    "target_entity_ids": ["e1"],
                    "region_ids": ["r1"],
                    "reference_ids": [],
                    "change_instruction": "Remove the visible sticker.",
                    "preserve_content": ["The bottle and table."],
                }
            ],
            "retrieval_requests": [],
            "recommendation": "edit",
            "open_questions": [],
            "coverage_notes": "Pure remove with source selector.",
        }
        prompt_text = "a bottle with no sticker"
        sam_masks = (rect_mask((64, 36, 96, 60)),)
    elif mode == "replace":
        plan_payload = {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": "q1",
                    "kind": "entity",
                    "text": "Replace the blue mug with a ceramic vase.",
                    "source": {
                        "kind": "user_prompt",
                        "ref": "original_prompt",
                        "span": "ceramic vase",
                    },
                    "depends_on": [],
                    "status": "violated",
                    "evidence": "A blue mug sits on the desk.",
                    "observation_type": "visible",
                }
            ],
            "entities": [
                {
                    "id": "e1",
                    "description": "The mug.",
                    "visibility": "visible",
                    "box_xyxy_norm": [0.4, 0.375, 0.6, 0.625],
                }
            ],
            "knowledge_decisions": [],
            "regions": [
                {
                    "id": "r1",
                    "kind": "existing",
                    "target_entity_ids": ["e1"],
                    "sam_text": "mug",
                    "selection": "one",
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None,
                    "box_xyxy_norm": None,
                    "purpose": "Select the mug.",
                }
            ],
            "edits": [
                {
                    "id": "ed1",
                    "requirement_ids": ["q1"],
                    "operation": "replace",
                    "target_entity_ids": ["e1"],
                    "region_ids": ["r1"],
                    "reference_ids": [],
                    "change_instruction": "Replace the blue mug with a ceramic vase.",
                    "preserve_content": ["The desk and background."],
                }
            ],
            "retrieval_requests": [],
            "recommendation": "edit",
            "open_questions": [],
            "coverage_notes": "Replace edit.",
        }
        prompt_text = "a ceramic vase on a desk"
        sam_masks = (rect_mask((64, 36, 96, 60)),)
    elif mode == "mixed":
        plan_payload = {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": "q1",
                    "kind": "entity",
                    "text": "Remove the label on the desk.",
                    "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "no label"},
                    "depends_on": [],
                    "status": "violated",
                    "evidence": "A label is on the desk.",
                    "observation_type": "visible",
                },
                {
                    "id": "q2",
                    "kind": "attribute",
                    "text": "The mug is red.",
                    "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "red mug"},
                    "depends_on": [],
                    "status": "violated",
                    "evidence": "The mug is blue.",
                    "observation_type": "visible",
                },
            ],
            "entities": [
                {
                    "id": "e1",
                    "description": "The label.",
                    "visibility": "visible",
                    "box_xyxy_norm": [0.25, 0.25, 0.35, 0.4],
                },
                {
                    "id": "e2",
                    "description": "The mug.",
                    "visibility": "visible",
                    "box_xyxy_norm": [0.5, 0.375, 0.7, 0.625],
                },
            ],
            "knowledge_decisions": [],
            "regions": [
                {
                    "id": "r1",
                    "kind": "existing",
                    "target_entity_ids": ["e1"],
                    "sam_text": "label",
                    "selection": "one",
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None,
                    "box_xyxy_norm": None,
                    "purpose": "Select the label.",
                },
                {
                    "id": "r2",
                    "kind": "existing",
                    "target_entity_ids": ["e2"],
                    "sam_text": "mug",
                    "selection": "one",
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None,
                    "box_xyxy_norm": None,
                    "purpose": "Select the mug.",
                },
            ],
            "edits": [
                {
                    "id": "ed1",
                    "requirement_ids": ["q1"],
                    "operation": "remove",
                    "target_entity_ids": ["e1"],
                    "region_ids": ["r1"],
                    "reference_ids": [],
                    "change_instruction": "Remove the label.",
                    "preserve_content": ["The desk."],
                },
                {
                    "id": "ed2",
                    "requirement_ids": ["q2"],
                    "operation": "attribute",
                    "target_entity_ids": ["e2"],
                    "region_ids": ["r2"],
                    "reference_ids": [],
                    "change_instruction": "Recolor the mug red.",
                    "preserve_content": ["The desk."],
                },
            ],
            "retrieval_requests": [],
            "recommendation": "edit",
            "open_questions": [],
            "coverage_notes": "Mixed remove and attribute edits.",
        }
        prompt_text = "a red mug on a desk with no label"
        sam_masks = (rect_mask((40, 24, 56, 38)), rect_mask((80, 36, 112, 60)))
    elif mode == "placement":
        plan_payload = {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": "q1",
                    "kind": "entity",
                    "text": "Move the small cup to the center of the desk.",
                    "source": {
                        "kind": "user_prompt",
                        "ref": "original_prompt",
                        "span": "small cup",
                    },
                    "depends_on": [],
                    "status": "violated",
                    "evidence": "The cup is off-center on the desk.",
                    "observation_type": "visible",
                }
            ],
            "entities": [
                {
                    "id": "e1",
                    "description": "The cup.",
                    "visibility": "visible",
                    "box_xyxy_norm": [0.05, 0.05, 0.25, 0.3],
                }
            ],
            "knowledge_decisions": [],
            "regions": [
                {
                    "id": "r1",
                    "kind": "placement",
                    "target_entity_ids": ["e1"],
                    "sam_text": None,
                    "selection": None,
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None,
                    "box_xyxy_norm": [0.4, 0.375, 0.6, 0.625],
                    "purpose": "Move the cup to the approved footprint.",
                }
            ],
            "edits": [
                {
                    "id": "ed1",
                    "requirement_ids": ["q1"],
                    "operation": "reshape_pose",
                    "target_entity_ids": ["e1"],
                    "region_ids": ["r1"],
                    "reference_ids": [],
                    "change_instruction": "Move the small cup inside the footprint box.",
                    "preserve_content": ["The desk."],
                }
            ],
            "retrieval_requests": [],
            "recommendation": "edit",
            "open_questions": [],
            "coverage_notes": "Placement spatial edit.",
        }
        prompt_text = "a small cup on a desk"
        sam_masks = ()
    else:
        raise AssertionError(mode)

    validated = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(original_prompt=prompt_text, policy=policy),
    )
    digest = canonical_plan_sha256(validated)
    replay = ReviewedPlanReplay(
        plan=validated,
        provenance=ReviewedPlanProvenance(
            replay_id=f"replay-{mode}",
            plan_id=f"plan-{mode}",
            evidence_source=PlannerEvidenceSource.QWEN_LIVE,
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            prompt_revision="V06",
            prompt_sha256="a" * 64,
            source_sha256=source_sha,
            config_sha256="c" * 64,
            plan_sha256=digest,
            reviewed=True,
            frozen=True,
            reviewed_by="reviewer-1",
        ),
    )
    caps = EditorCapabilities(
        reference_manifest_required=False,
        capability_id="cap-1",
        backend_id="backend-1",
        provider_id="provider-1",
        model_id="model-1",
        model_revision="rev-1",
        runtime_revision="rt-1",
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=CapabilityEvidenceBinding(
                evidence_id="ev-mask-1",
                report_sha256="b" * 64,
                backend_id="backend-1",
                model_revision="rev-1",
                runtime_revision="rt-1",
            ),
            convention="white_editable_black_preserved",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
    )
    sam_prov = SamProvenance(
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cpu",
        dtype="float32",
        tf32=configured_tf32(False),
    )
    preview_settings = SupportPreviewSettings(
        envelope_dilation_px=0,
        max_envelope_fraction=0.4,
        max_plural_candidates=4,
        preview_max_side=128,
        relation_envelope_mode="disabled",
        same_instance_min_overlap=0.5,
        relation_envelope_fraction_ceiling=0.4,
        source_selector_box_margin_fraction=0.1,
        source_selector_min_mask_inside_fraction=0.85,
        expected_external_sam_provenance=None,
    )
    base_evidence = SupportAssemblyEvidence(
        evidence_id="support-evidence-1",
        source_image_id="source-1",
        source_sha256=source_sha,
        plan_sha256=digest,
        policy_sha256=policy_sha256(policy),
        config_sha256="c" * 64,
        reviewed_by="reviewer-1",
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        approved_placement_region_ids=frozenset({"r1"}) if is_placement else frozenset(),
    )
    base_request = SupportAssemblyRequest(
        job_id="job-1",
        source_image_id="source-1",
        source_bytes=source_png,
        reviewed_plan=replay,
        capabilities=caps,
        policy=policy,
        user_mask=user_mask,
        expected_sam_provenance=sam_prov,
        max_image_pixels=width * height,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
        support_preview_settings=preview_settings,
        evidence=base_evidence,
    )

    class MultiSam:
        def __init__(self, masks: tuple[bytes, ...]) -> None:
            self._masks = masks
            self.calls = 0

        def response_for(self, work_item: Any) -> SamResponse:
            results = []
            for query, mask_bytes in zip(work_item.request.queries, self._masks, strict=True):
                with Image.open(io.BytesIO(mask_bytes)) as opened:
                    gray = opened.convert("L")
                    bbox = gray.getbbox()
                    assert bbox is not None
                    area = sum(1 for value in gray.tobytes() if value)
                results.append(
                    SamQueryResult(
                        query_id=query.query_id,
                        status="detected",
                        candidates=(
                            SamCandidate(
                                candidate_id="candidate-1",
                                query_id=query.query_id,
                                score=0.95,
                                box=PixelBox(x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3]),
                                area_pixels=area,
                                mask_png_base64=_b64.b64encode(mask_bytes).decode("ascii"),
                                mask_sha256=hashlib.sha256(mask_bytes).hexdigest(),
                            ),
                        ),
                    )
                )
            return SamResponse(
                request_id=work_item.request.request_id,
                image_id=work_item.request.image_id,
                results=tuple(results),
                provenance=sam_prov,
            )

        def segment(self, work_item: Any, *, timeout_seconds: float | None = None) -> Any:
            self.calls += 1
            return self.response_for(work_item)

    sam = MultiSam(sam_masks)
    if sam_masks:
        source = assembly_module._source_payload(base_request)
        existing = tuple(region for region in validated.regions if region.kind.name == "EXISTING")
        work_item = assembly_module._sam_work_item(base_request, source, existing)
        response_sha = assembly_module._sam_response_sha256(sam.response_for(work_item))
        accepted = {
            region.id: CandidateApproval("candidate-1", response_sha)
            for region in validated.regions
        }
        request = _replace(
            base_request,
            evidence=_replace(base_request.evidence, accepted_candidates=accepted),
        )
    else:
        request = base_request
    return request, sam, caps, width, height, rect_mask


def _run_scoped_pipeline(
    request,
    sam,
    caps,
    *,
    width: int,
    height: int,
    strategy: PreservationStrategy,
):  # type: ignore[no-untyped-def]
    import hashlib
    import io

    from PIL import Image

    from image_correction.contracts import ImageSize
    from image_correction.correction_composition import (
        CorrectionEditorRoute,
        ReviewedCorrectionComposer,
        TechnicalVerificationProfile,
        adapt_contract_editor,
    )
    from image_correction.editor_contracts import (
        EditorResult,
        EditorResultStatus,
        ImageDescriptor,
        ImageMediaType,
        ImagePayload,
        ImageRole,
        RawCandidateProvenance,
    )
    from image_correction.verification_contracts import (
        VerificationPayload,
        VerificationProvenance,
        VerificationReport,
        VerificationValidationContext,
    )

    sent_masks: list[bytes] = []
    cand_buf = io.BytesIO()
    Image.new("RGB", (width, height), (210, 140, 80)).save(cand_buf, format="PNG")
    cand_png = cand_buf.getvalue()
    cand_sha = hashlib.sha256(cand_png).hexdigest()

    def editor(edit_request) -> EditorResult:  # type: ignore[no-untyped-def]
        assert edit_request.native_mask is not None
        sent_masks.append(edit_request.native_mask.image.data)
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="cand-1",
                role=ImageRole.CANDIDATE,
                sha256=cand_sha,
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=width, height=height),
                byte_count=len(cand_png),
            ),
            data=cand_png,
        )
        return EditorResult(
            request_id=edit_request.request_id,
            capability_id=edit_request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="prov-1",
                request_id=edit_request.request_id,
                capability_id=edit_request.capabilities.capability_id,
                raw_candidate_image_id="cand-1",
                raw_candidate_sha256=cand_sha,
                raw_candidate_byte_count=len(cand_png),
                raw_candidate_retained=True,
            ),
        )

    class VisualDouble:
        def __init__(self) -> None:
            self.work = None

        def __call__(
            self,
            edit_request: Any,
            editor_result: Any,
            technical: Any,
            *,
            final_candidate: Any = None,
        ) -> Any:
            assert self.work is not None and editor_result.candidate is not None
            judged = final_candidate or editor_result.candidate
            context = VerificationValidationContext(
                requirements=tuple(
                    {
                        "requirement_id": item.requirement_id,
                        "mandatory": item.mandatory,
                        "applicable": item.applicable,
                    }
                    for item in self.work.requirements
                ),
                preservation_goals=tuple(
                    {"preservation_id": item.preservation_id, "mandatory": item.mandatory}
                    for item in self.work.preservation_goals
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
                            "evidence": "Observed satisfied.",
                        }
                        for item in self.work.requirements
                    ],
                    "preservation_checks": [
                        {
                            "preservation_id": item.preservation_id,
                            "status": "passed",
                            "evidence": "Preserved outside support.",
                        }
                        for item in self.work.preservation_goals
                    ],
                    "new_issues": [],
                    "uncertainties": [],
                    "recommendation": "accept",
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
                    prompt_sha256=self.work.reviewed_plan.provenance.prompt_sha256,
                    source_sha256=edit_request.source.descriptor.sha256,
                    candidate_sha256=judged.descriptor.sha256,
                ),
            )

    visual = VisualDouble()
    route = CorrectionEditorRoute(
        capabilities=caps,
        editor=adapt_contract_editor(editor),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=1 << 20,
            max_image_pixels=width * height,
            preservation=strategy,
        ),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=False,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == caps else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    ).compose("exec-1", request)
    visual.work = binding.work
    result = binding.runner(binding.work)
    return binding.work, result, sent_masks


def test_remove_only_scope_dilates_pure_remove_roi_clipped_to_user_mask() -> None:
    import io
    from dataclasses import replace as _replace

    from PIL import Image, ImageDraw

    from image_correction.correction_pipeline import PipelineStatus

    # First build a zero-pixel user mask slightly wider than SAM (64, 36, 96, 60) but tighter
    # than 16 px on the right edge (x2=106 < 96+16=112) to verify user-mask clipping.
    img = Image.new("L", (160, 96), 0)
    ImageDraw.Draw(img).rectangle([40, 12, 105, 84], fill=255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    user_mask_png = buf.getvalue()

    request, sam, caps, width, height, _ = _build_scoped_pipeline_request(
        mode="remove_roi", user_mask=user_mask_png
    )
    strategy = _replace(
        _strategy(dilation=16),
        max_image_pixels=width * height,
        max_feather_pixel_passes=2 * 16 * width * height,
        mask_dilation_scope="remove_only",
    )
    work, result, sent_masks = _run_scoped_pipeline(
        request, sam, caps, width=width, height=height, strategy=strategy
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert work.diagnostic_support_mask_png is not None
    assert len(sent_masks) == 1
    with Image.open(io.BytesIO(sent_masks[0])) as sent_img:
        sent_bbox = sent_img.getbbox()
    # Left/top/bottom expand by full 16px from (64, 36, 96, 60); right clips to user_mask x2=106.
    assert sent_bbox == (48, 20, 106, 76)
    assert result.composite is not None
    prov = result.composite.provenance
    assert prov.mask_dilation_px == 16
    assert prov.reviewed_support_mask_sha256 is not None
    assert prov.dilation_band_pixels > 0
    assert prov.outside_mismatch_pixels == 0


def test_operation_list_scope_dilates_replace_with_feather_and_keeps_outside_exact() -> None:
    """Decision 1004: a listed REPLACE grows the support by the band that holds the ramp."""

    import io
    from dataclasses import replace as _replace

    from PIL import Image

    from image_correction.audit_plan import EditOperationKind
    from image_correction.correction_pipeline import PipelineStatus

    request, sam, caps, width, height, _ = _build_scoped_pipeline_request(mode="replace")
    strategy = _replace(
        _strategy(dilation=16, feather=12),
        max_image_pixels=width * height,
        max_feather_pixel_passes=(12 + 2 * 16) * width * height,
        mask_dilation_scope=(EditOperationKind.REMOVE, EditOperationKind.REPLACE),
    )
    _work, result, sent_masks = _run_scoped_pipeline(
        request, sam, caps, width=width, height=height, strategy=strategy
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(sent_masks) == 1
    with Image.open(io.BytesIO(sent_masks[0])) as sent_img:
        # The SAM box (64, 36, 96, 60) grows by 16 px on every side.
        assert sent_img.getbbox() == (48, 20, 112, 76)
    assert result.composite is not None
    prov = result.composite.provenance
    assert prov.mask_dilation_px == 16
    assert prov.inner_feather_px == 12
    assert prov.dilation_band_pixels > 0
    assert prov.outside_mismatch_pixels == 0
    assert prov.core_mismatch_pixels == 0


@pytest.mark.parametrize("mode", ["replace", "mixed", "placement"])
def test_operation_list_scope_without_the_edit_kind_keeps_zero_dilation(mode: str) -> None:
    from dataclasses import replace as _replace

    from image_correction.audit_plan import EditOperationKind
    from image_correction.correction_pipeline import PipelineStatus

    request, sam, caps, width, height, _ = _build_scoped_pipeline_request(mode=mode)
    # ADD and ATTRIBUTE are listed, REPLACE is not: no plan here is dilated. A pass budget that
    # covers the feather only would refuse any growth before the composite pre-call.
    strategy = _replace(
        _strategy(dilation=16, feather=12),
        max_image_pixels=width * height,
        max_feather_pixel_passes=12 * width * height,
        mask_dilation_scope=(EditOperationKind.ADD, EditOperationKind.ATTRIBUTE),
    )
    work, result, sent_masks = _run_scoped_pipeline(
        request, sam, caps, width=width, height=height, strategy=strategy
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert sent_masks[0] == work.diagnostic_support_mask_png
    assert result.composite is not None
    prov = result.composite.provenance
    assert prov.mask_dilation_px == 0
    assert prov.reviewed_support_mask_sha256 is None
    assert prov.dilation_band_pixels == 0


@pytest.mark.parametrize("mode", ["replace", "mixed", "placement"])
def test_remove_only_scope_downgrades_non_remove_edits_to_zero_dilation(mode: str) -> None:
    from dataclasses import replace as _replace

    from image_correction.correction_pipeline import PipelineStatus

    request, sam, caps, width, height, _ = _build_scoped_pipeline_request(mode=mode)
    # Zero feather-pass budget proves effective dilation is 0 even before composite pre-call.
    strategy = _replace(
        _strategy(dilation=16),
        max_image_pixels=width * height,
        max_feather_pixel_passes=0,
        mask_dilation_scope="remove_only",
    )
    work, result, sent_masks = _run_scoped_pipeline(
        request, sam, caps, width=width, height=height, strategy=strategy
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(sent_masks) == 1
    assert sent_masks[0] == work.diagnostic_support_mask_png
    assert result.composite is not None
    prov = result.composite.provenance
    assert prov.mask_dilation_px == 0
    assert prov.reviewed_support_mask_sha256 is None
    assert prov.dilation_band_pixels == 0
