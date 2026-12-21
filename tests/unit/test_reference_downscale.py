"""CPU tests of the correction-side per-reference pixel cap (R2 WP12-B2b decision 55)."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from test_correction_pipeline import (
    CONFIG_SHA256,
    PRESERVATIONS,
    PROMPT,
    PROMPT_SHA256,
    REQUIREMENTS,
    SOURCE_BYTES,
    SOURCE_SHA256,
    capabilities,
    edit_plan_payload,
    edit_request,
    editor_result,
    technical_report,
    visual_report,
)

from image_correction import reference_downscale
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.candidate_coordinator import _result_summary
from image_correction.config import (
    FLUX_REFERENCE_MAX_PIXELS,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ReferenceSizePolicy,
    load_runtime_settings,
)
from image_correction.contracts import ImageSize
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    SupportStatus,
    _with_sent_references,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.editor_contracts import (
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResult,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    ReferenceSupport,
    reference_input_manifest,
)
from image_correction.evaluation_replay import (
    ReplayExpectations,
    canonical_plan_sha256,
    import_reviewed_plan_replay,
)
from image_correction.reference_dispatch import (
    EditReferencePlan,
    EditReferencePlanMismatchError,
    PlannedEditReference,
    observe_edit_dispatch,
)
from image_correction.reference_downscale import (
    REFERENCE_ASPECT_DISTORTED,
    REFERENCE_DOWNSCALE_UNSUPPORTED,
    REFERENCE_GEOMETRY_MISMATCH,
    ReferenceAspectDistortedError,
    ReferenceCap,
    ReferenceDownscaleError,
    ReferenceGeometryMismatchError,
    SentReferenceRecord,
    _largest_reference_grid_pair,
    cap_reference,
    cap_request_references,
    downscale_reference_png,
    planned_reference_size,
    require_uniform_reference_sizes,
    sent_image_id,
)
from image_correction.references import ReferenceRole

REFERENCE_ID = "reference-1"


def _png(size: tuple[int, int], mode: str = "RGB", color: Any = (10, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    image = Image.new(mode, size, color)
    # A gradient, so a resize has real content to resample.
    for x in range(size[0]):
        image.putpixel((x, 0), (x % 256, 0, 0) if mode == "RGB" else (x % 256, 0, 0, 255))
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _cap(
    max_pixels: int, multiple: int = 16, policy: ReferenceSizePolicy = "one_size"
) -> ReferenceCap:
    return ReferenceCap(
        max_pixels=max_pixels,
        size_multiple=multiple,
        max_decode_pixels=1 << 24,
        max_aspect_error=0.02,
        size_policy=policy,
    )


@pytest.mark.parametrize(
    ("size", "cap", "multiple", "sent"),
    [
        ((32, 32), 1_024, 16, (32, 32)),
        ((32, 32), 256, 16, (16, 16)),
        # The r1-private served references (1536x1024) at 1 MP and at a 512x512 area.
        ((1_536, 1_024), 1_048_576, 16, (1_248, 832)),
        ((1_536, 1_024), 262_144, 16, (624, 416)),
        ((2_048, 1_024), 1_048_576, 16, (1_440, 720)),
        # WP12-B2e (Codex medium): a reference that fits but whose sides are not
        # multiples is rounded down to the multiple, even exactly at the cap; the pinned
        # pipeline would otherwise crop its edges.
        ((1_000, 1_000), 1_048_576, 16, (992, 992)),
        ((1_000, 1_000), 1_000_000, 16, (992, 992)),
        ((1_000, 1_000), 1_048_576, 64, (960, 960)),
        ((1_000, 1_000), 1_048_576, 8, (1_000, 1_000)),
        # The larger adjacent multiple preserves aspect and still fits the cap.
        ((256, 257), 65_536, 16, (256, 256)),
        # The C01/C13 fixture references (1254x1254) are over the 1 MP cap.
        ((1_254, 1_254), 1_048_576, 16, (1_024, 1_024)),
        ((1_254, 1_254), 262_144, 16, (512, 512)),
    ],
)
def test_planned_size_keeps_aspect_and_multiple_and_never_upscales(
    size: tuple[int, int], cap: int, multiple: int, sent: tuple[int, int]
) -> None:
    planned = planned_reference_size(*size, cap, multiple, 0.02)
    assert planned == sent
    assert planned[0] * planned[1] <= cap
    assert planned[0] % multiple == 0 and planned[1] % multiple == 0
    assert planned[0] <= size[0] and planned[1] <= size[1]


@pytest.mark.parametrize(
    ("size", "cap", "long_side", "expected"),
    [
        ((510, 720), 1_048_576, 1536, (496, 704)),
        ((720, 510), 1_048_576, 1536, (704, 496)),
        ((510, 720), 496 * 688, 1536, (480, 688)),
        ((510, 720), 1_048_576, 688, (480, 688)),
    ],
)
def test_grid_search_retains_the_largest_admissible_reference(
    size: tuple[int, int], cap: int, long_side: int, expected: tuple[int, int]
) -> None:
    assert planned_reference_size(*size, cap, 16, 0.02, long_side=long_side) == expected


@given(
    width=st.integers(1, 50),
    height=st.integers(1, 50),
    side_bound=st.integers(1, 50),
    cap=st.integers(1, 2500),
    grid=st.integers(1, 12),
    tolerance=st.sampled_from((0.01, 0.02, 0.125, 0.35)),
)
def test_grid_fallback_agrees_with_exhaustive_search(
    width: int, height: int, side_bound: int, cap: int, grid: int, tolerance: float
) -> None:
    targets = [
        (w * h, -abs(w * height / (h * width) - 1.0))
        for w in range(grid, min(width, side_bound) + 1, grid)
        for h in range(grid, min(height, side_bound) + 1, grid)
        if w * h <= cap and abs(w * height / (h * width) - 1.0) <= tolerance
    ]
    actual = _largest_reference_grid_pair(width, height, side_bound, cap, grid, tolerance)
    if actual is None:
        assert not targets
    else:
        w, h = actual
        assert grid <= w <= min(width, side_bound) and grid <= h <= min(height, side_bound)
        assert w % grid == h % grid == 0
        assert (w * h, -abs(w * height / (h * width) - 1.0)) == max(targets)


def test_planned_size_never_exceeds_the_cap_and_refuses_an_empty_side() -> None:
    for width in range(17, 3_000, 97):
        for height in (16, 17, 250, 999, 2_048):
            if width * height <= 4_096:
                continue
            try:
                sent = planned_reference_size(width, height, 4_096, 16, 0.02)
            except ReferenceDownscaleError:
                continue
            assert sent[0] * sent[1] <= 4_096 and min(sent) >= 16
    with pytest.raises(ReferenceDownscaleError, match="empty canvas") as caught:
        planned_reference_size(64, 16, 256, 16, 0.02)
    assert caught.value.code == REFERENCE_DOWNSCALE_UNSUPPORTED
    for values in ((0, 16, 256, 16), (16, 16, True, 16), (16, 16.0, 256, 16)):
        with pytest.raises(ValueError, match="positive integers"):
            planned_reference_size(*values, 0.02)  # type: ignore[arg-type]


@pytest.mark.parametrize("size", [(31, 33), (120, 31)])
def test_thin_reference_is_refused_before_transport(size: tuple[int, int]) -> None:
    with pytest.raises(ReferenceAspectDistortedError) as caught:
        planned_reference_size(*size, 1_048_576, 16, 0.02)
    assert caught.value.code == REFERENCE_ASPECT_DISTORTED


@pytest.mark.parametrize(
    ("size", "cap", "proposed"),
    [((31, 33), 1_048_576, (16, 32)), ((64, 16), 256, (16, 16))],
    ids=["adjacent-proposal", "fallback-proposal"],
)
def test_fallback_result_is_rechecked_with_the_shared_aspect_formula(
    monkeypatch: pytest.MonkeyPatch,
    size: tuple[int, int],
    cap: int,
    proposed: tuple[int, int],
) -> None:
    # Labelled double: the search returns an out-of-tolerance pair, as a one-ulp disagreement
    # with ``aspect_error`` at the exact boundary would; the planner must still refuse it.
    monkeypatch.setattr(
        "image_correction.reference_downscale._largest_reference_grid_pair",
        lambda *_: (16, 16),
    )
    with pytest.raises(ReferenceAspectDistortedError) as caught:
        planned_reference_size(*size, cap, 16, 0.02)
    assert caught.value.code == REFERENCE_ASPECT_DISTORTED
    assert caught.value.proposed == proposed


def test_non_default_aspect_tolerance_is_honoured() -> None:
    with pytest.raises(ReferenceAspectDistortedError):
        planned_reference_size(1_024, 992, 1_048_576, 64, 0.01)
    assert planned_reference_size(1_024, 992, 1_048_576, 64, 0.04) == (1_024, 960)


def test_aspect_refusal_retains_reviewed_reference_provenance() -> None:
    source = _png((31, 33))
    result, received = _run(source, (31, 33), _cap(1_048_576))
    assert received == []
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == (REFERENCE_ASPECT_DISTORTED,)
    record = result.reference_aspect_refusal
    assert record is not None
    assert record.reference_id == REFERENCE_ID
    assert record.original_sha256 == hashlib.sha256(source).hexdigest()
    assert (record.original_width, record.original_height) == (31, 33)
    assert (record.proposed_width, record.proposed_height) == (16, 32)
    assert record.relative_error > record.tolerance == 0.02
    assert _result_summary(result, composite_artifact_id=None)[
        "reference_aspect_refusal"
    ] == record.model_dump(mode="json")
    with pytest.raises(ValueError, match="aspect refusal does not match"):
        CorrectionPipelineResult.model_validate(
            {**result.model_dump(mode="python"), "status": PipelineStatus.FAILED}
        )
    with pytest.raises(ValueError, match="aspect refusal does not match"):
        CorrectionPipelineResult.model_validate(
            {**result.model_dump(mode="python"), "reference_aspect_refusal": None}
        )
    with pytest.raises(ValueError, match="aspect refusal does not match"):
        CorrectionPipelineResult.model_validate(
            {**result.model_dump(mode="python"), "reason_codes": ("unrelated",)}
        )


def test_aspect_tolerance_is_required_and_validated() -> None:
    root = Path(__file__).resolve().parents[2]
    dev = load_runtime_settings("configs/dev.yaml", root)
    binding = dev.settings.editor.openai_images_routes["flux2-klein-images-edit"]
    listener = dev.settings.editor.local_services["flux2-klein"]
    for model, original in (
        (OpenAIImagesEditorSettings, binding),
        (LocalEditorSettings, listener),
    ):
        payload = original.model_dump(mode="python")
        payload.pop("reference_max_aspect_error")
        with pytest.raises(
            ValueError, match=r"declare every setting explicitly|reference_max_aspect_error"
        ):
            model.model_validate(payload)
        for invalid in (0.0, 1.0, "0.02"):
            with pytest.raises(ValueError, match="reference_max_aspect_error"):
                model.model_validate({**payload, "reference_max_aspect_error": invalid})
        assert (
            model.model_validate(
                {**payload, "reference_max_aspect_error": 0.04}
            ).reference_max_aspect_error
            == 0.04
        )


def test_downscale_is_a_deterministic_lossless_png_of_the_target_size() -> None:
    original = _png((32, 32))
    first = downscale_reference_png(original, (16, 16), max_decode_pixels=1 << 20)
    assert first == downscale_reference_png(original, (16, 16), max_decode_pixels=1 << 20)
    with Image.open(io.BytesIO(first)) as sent:
        assert (sent.format, sent.size, sent.mode) == ("PNG", (16, 16), "RGB")
    opaque = downscale_reference_png(
        _png((32, 32), "RGBA", (1, 2, 3, 255)), (16, 16), max_decode_pixels=1 << 20
    )
    with Image.open(io.BytesIO(opaque)) as sent:
        assert sent.mode == "RGBA"
    for data, target, message in (
        (original, (64, 64), "never upscaled"),
        (b"not an image", (16, 16), "decoded unambiguously"),
        (_png((32, 32), "RGBA", (1, 2, 3, 128)), (16, 16), "decoded unambiguously"),
        (original, (16, 16), "decoded unambiguously"),
    ):
        bound = 16 if data is original and target == (16, 16) else 1 << 20
        with pytest.raises(ReferenceDownscaleError, match=message):
            downscale_reference_png(data, target, max_decode_pixels=bound)


def test_downscale_resamples_with_lanczos_like_the_pinned_pipeline() -> None:
    """Independent QA (WP12-B2b): pin the artifact-bound LANCZOS filter pixel for pixel.

    A uniform image resamples identically under every filter, so the content is a
    two-axis pattern whose downscale differs between LANCZOS, BICUBIC and BILINEAR.
    """

    image = Image.new("RGB", (64, 48))
    image.putdata(
        [
            ((x * 37 + y * 11) % 256, (x * y) % 256, (x * 5 + y * 29) % 256)
            for y in range(48)
            for x in range(64)
        ]
    )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    sent = downscale_reference_png(buffer.getvalue(), (32, 24), max_decode_pixels=1 << 20)
    expected = image.resize((32, 24), Image.Resampling.LANCZOS)
    others = [
        image.resize((32, 24), resample).tobytes()
        for resample in (Image.Resampling.BICUBIC, Image.Resampling.BILINEAR)
    ]
    with Image.open(io.BytesIO(sent)) as decoded:
        assert decoded.size == (32, 24)
        pixels = decoded.convert("RGB").tobytes()
    assert pixels == expected.tobytes()
    assert all(pixels != other for other in others)


def test_cap_and_record_validate_their_bounds() -> None:
    assert _cap(256).max_pixels == 256
    for max_pixels, multiple in ((255, 16), (FLUX_REFERENCE_MAX_PIXELS + 1, 16), (True, 16)):
        with pytest.raises(ValueError, match="reference cap"):
            ReferenceCap(
                max_pixels=max_pixels,
                size_multiple=multiple,
                max_decode_pixels=1,
                max_aspect_error=0.02,
                size_policy="one_size",
            )
    with pytest.raises(ValueError, match="positive integers"):
        ReferenceCap(
            max_pixels=256,
            size_multiple=16,
            max_decode_pixels=0,
            max_aspect_error=0.02,
            size_policy="one_size",
        )
    for invalid in (0.0, 1.0, 1, float("nan")):
        with pytest.raises(ValueError, match="aspect tolerance"):
            ReferenceCap(
                max_pixels=256,
                size_multiple=16,
                max_decode_pixels=256,
                max_aspect_error=invalid,  # type: ignore[arg-type]
                size_policy="one_size",
            )
    record = {
        "reference_id": REFERENCE_ID,
        "original_image_id": "reference-image",
        "original_sha256": "a" * 64,
        "original_width": 32,
        "original_height": 32,
        "original_byte_count": 100,
        "sent_image_id": "reference-image.sent",
        "sent_sha256": "b" * 64,
        "sent_width": 16,
        "sent_height": 16,
        "sent_byte_count": 60,
        "max_pixels": 256,
    }
    assert SentReferenceRecord.model_validate(record).downscaled is True
    for changed, message in (
        ({"sent_width": 32, "sent_height": 32, "max_pixels": 1_024}, "size and digest"),
        ({"sent_width": 32}, "exceeds its cap"),
        ({"original_width": 8, "sent_width": 16}, "never upscaled"),
        ({"max_pixels": FLUX_REFERENCE_MAX_PIXELS + 1}, "less than or equal"),
    ):
        with pytest.raises(ValueError, match=message):
            SentReferenceRecord.model_validate({**record, **changed})


def test_sent_image_id_stays_a_bounded_registry_id() -> None:
    assert sent_image_id("reference-image") == "reference-image.sent"
    long = "r" * 128
    derived = sent_image_id(long)
    assert len(derived) <= 128 and derived.endswith(".sent") and derived != sent_image_id("r" * 127)


def _audit_context() -> AuditPlanValidationContext:
    return AuditPlanValidationContext.model_validate(
        {
            "original_prompt": PROMPT,
            "user_selection_sources": {},
            "approved_standard_sources": {},
            "system_default_sources": {},
            "knowledge_candidate_ids": [],
            "reference_ids": [REFERENCE_ID],
            "reference_requirement_allowlist": {REFERENCE_ID: ["q1"]},
            "policy": {},
        }
    )


def _reference_replay() -> Any:
    payload = edit_plan_payload()
    payload["edits"][0]["reference_ids"] = [REFERENCE_ID]  # type: ignore[index]
    context = _audit_context()
    validated = AuditPlan.validate_payload(payload, context=context)
    artifact = {
        "plan": payload,
        "provenance": {
            "replay_id": "replay-1",
            "plan_id": "plan-1",
            "evidence_source": "qwen_live",
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen3.5-2b",
            "prompt_revision": "V06",
            "prompt_sha256": PROMPT_SHA256,
            "source_sha256": SOURCE_SHA256,
            "config_sha256": CONFIG_SHA256,
            "plan_sha256": canonical_plan_sha256(validated),
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }
    return import_reviewed_plan_replay(
        artifact,
        context=context,
        expected=ReplayExpectations(
            evidence_source="qwen_live",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=PROMPT_SHA256,
            source_sha256=SOURCE_SHA256,
            config_sha256=CONFIG_SHA256,
        ),
    )


def _reference_capabilities() -> EditorCapabilities:
    return EditorCapabilities.model_validate(
        {
            **capabilities().model_dump(mode="python"),
            "reference_support": ReferenceSupport.SINGLE,
            "max_reference_images": 1,
        }
    )


def _reference_request(replay: Any, data: bytes, size: tuple[int, int]) -> EditRequest:
    base = edit_request(replay)
    reference = EditorReferenceBinding(
        reference_id=REFERENCE_ID,
        image=ImagePayload(
            descriptor=ImageDescriptor(
                image_id="reference-image",
                role=ImageRole.REFERENCE,
                sha256=hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=size[0], height=size[1]),
                byte_count=len(data),
            ),
            data=data,
        ),
        role=ReferenceRole.ILLUSTRATION,
        role_description="Shows the requested cap color.",
        requirement_ids=("q1",),
        edit_ids=("ed1",),
        region_ids=("r1",),
        allowed_transfers=("color",),
        do_not_transfer=("identity",),
    )
    payload = base.model_dump(mode="python")
    payload["edits"][0]["reference_ids"] = (REFERENCE_ID,)
    payload.update(
        schema_version="0.2", references=(reference,), capabilities=_reference_capabilities()
    )
    return EditRequest.model_validate(payload)


def _run(
    data: bytes,
    size: tuple[int, int],
    cap: ReferenceCap | None,
    *,
    plan: EditReferencePlan | None = None,
    record_dispatch: bool = False,
) -> tuple[CorrectionPipelineResult, list[EditRequest]]:
    replay = _reference_replay()
    request = _reference_request(replay, data, size)
    received: list[EditRequest] = []

    def editor(sent: EditRequest, _instruction: Any) -> EditorResult:
        received.append(sent)
        if record_dispatch:
            observe_edit_dispatch(sent.references, source_sha256=sent.source.descriptor.sha256)
        result = editor_result()
        assert result.provenance is not None
        return result.model_copy(
            update={
                "provenance": result.provenance.model_copy(
                    update={"reference_inputs": reference_input_manifest(sent)}
                )
            }
        )

    work = CorrectionPipelineInput(
        job_id="job-1",
        reviewed_plan=replay,
        config_sha256=CONFIG_SHA256,
        support_status=SupportStatus.READY,
        support_reason_code=None,
        edit_request=request,
        requirements=REQUIREMENTS,
        preservation_goals=PRESERVATIONS,
        deadline_monotonic=None,
        requested_preservation_mode="semantic",
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
    )
    work._edit_reference_plan = plan
    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
        reference_cap=cap,
    ).run(work)
    return result, received


def test_pipeline_sends_the_capped_reference_and_records_its_provenance() -> None:
    original = _png((32, 32))
    result, received = _run(original, (32, 32), _cap(256), record_dispatch=True)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    (sent_request,) = received
    (sent,) = sent_request.references
    assert sent.reference_id == REFERENCE_ID
    assert (sent.image.descriptor.size.width, sent.image.descriptor.size.height) == (16, 16)
    assert sent.image.descriptor.image_id == "reference-image.sent"
    # The source is sent as reviewed; only the reference changed.
    assert sent_request.source.data == SOURCE_BYTES
    (record,) = result.sent_references
    assert record.downscaled and record.max_pixels == 256
    assert (record.original_width, record.original_height) == (32, 32)
    assert record.original_sha256 == hashlib.sha256(original).hexdigest()
    assert (record.sent_width, record.sent_height) == (16, 16)
    assert record.sent_sha256 == sent.image.descriptor.sha256
    # The compiled request and the candidate provenance bind the sent digest.
    assert result.compiled_instruction is not None
    compiled = [
        entry.descriptor.sha256
        for entry in result.compiled_instruction.images
        if entry.label.startswith("REFERENCE:")
    ]
    assert compiled == [record.sent_sha256]
    assert result.editor_result is not None and result.editor_result.provenance is not None
    (manifest,) = result.editor_result.provenance.reference_inputs
    assert manifest.sha256 == record.sent_sha256
    summary = _result_summary(result, composite_artifact_id=None)
    assert summary["sent_references"] == [record.model_dump(mode="json")]
    (receipt,) = result.editor_receipts
    assert (
        receipt.source_original_sha256
        == receipt.source_sha256
        == sent_request.source.descriptor.sha256
    )
    (binding,) = receipt.user
    assert binding.original_sha256 == record.original_sha256
    assert binding.sent_sha256 == record.sent_sha256
    # Records that name another request cannot be attached.
    other = record.model_copy(update={"sent_sha256": "f" * 64})
    stripped = CorrectionPipelineResult(
        **{
            **{name: getattr(result, name) for name in CorrectionPipelineResult.model_fields},
            "sent_references": (),
        }
    )
    with pytest.raises(ValueError, match="another compiled request"):
        _with_sent_references(stripped, (other,))


@pytest.mark.parametrize("grid, matches", [(8, True), (16, True), (32, False)])
def test_fallback_receives_the_planned_reference(grid: int, matches: bool) -> None:
    image = _png((32, 32))
    planned = downscale_reference_png(image, (16, 16), max_decode_pixels=1024)
    source = _reference_request(_reference_replay(), image, (32, 32)).source
    binding = EditReferencePlan(
        source_sha256=source.descriptor.sha256,
        ledger_sha256=CONFIG_SHA256,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id="primary",
        references=(
            PlannedEditReference(
                reference_id=REFERENCE_ID,
                automatic=False,
                original_sha256=hashlib.sha256(image).hexdigest(),
                requirement_ids=("q1",),
                sent_sha256=hashlib.sha256(planned).hexdigest(),
                sent_width=16,
                sent_height=16,
                sent_byte_count=len(planned),
            ),
        ),
    )
    result, received = _run(image, (32, 32), _cap(1024, multiple=grid), plan=binding)
    if matches:
        (request,) = received
        (reference,) = request.references
        assert reference.image.data == planned
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    else:
        assert not received, "the editor must not receive an image outside the planned roster"
        assert result.status is PipelineStatus.UNSUPPORTED
        assert result.reason_codes == ("edit_reference_plan_mismatch",)


def test_a_non_default_cap_changes_what_is_sent() -> None:
    original = _png((32, 32))
    result, received = _run(original, (32, 32), _cap(1_024))
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    (record,) = result.sent_references
    assert not record.downscaled and record.max_pixels == 1_024
    assert received[0].references[0].image.data == original
    uncapped, received = _run(original, (32, 32), None)
    assert uncapped.sent_references == ()
    assert received[0].references[0].image.data == original
    assert "sent_references" not in _result_summary(uncapped, composite_artifact_id=None)


@pytest.mark.parametrize(
    ("size", "sent"),
    [
        # Under the cap, but not a multiple of 16: rounded down, never cropped later.
        ((1_000, 1_000), (992, 992)),
        # Over the cap and not a multiple (the C01/C13 fixture reference size).
        ((1_254, 1_254), (1_024, 1_024)),
    ],
)
def test_the_pipeline_sends_every_reference_at_the_size_multiple(
    size: tuple[int, int], sent: tuple[int, int]
) -> None:
    """WP12-B2e (Codex medium): the decision-55 transform brings each side to the multiple."""

    original = _png(size)
    result, received = _run(original, size, _cap(FLUX_REFERENCE_MAX_PIXELS))
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    (sent_request,) = received
    (reference,) = sent_request.references
    descriptor = reference.image.descriptor
    assert (descriptor.size.width, descriptor.size.height) == sent
    with Image.open(io.BytesIO(reference.image.data)) as decoded:
        assert decoded.size == sent
    (record,) = result.sent_references
    assert record.downscaled and record.max_pixels == FLUX_REFERENCE_MAX_PIXELS
    assert (record.original_width, record.original_height) == size
    assert record.original_sha256 == hashlib.sha256(original).hexdigest()
    assert (record.sent_width, record.sent_height) == sent
    sent_sha256 = hashlib.sha256(reference.image.data).hexdigest()
    assert record.sent_sha256 == descriptor.sha256 == sent_sha256
    # The transform is the Lanczos resize of the whole image, not a crop.
    with Image.open(io.BytesIO(original)) as source:
        expected = source.convert("RGB").resize(sent, Image.Resampling.LANCZOS)
    with Image.open(io.BytesIO(reference.image.data)) as decoded:
        assert decoded.convert("RGB").tobytes() == expected.tobytes()


def test_a_reference_that_cannot_be_capped_stops_before_the_editor() -> None:
    result, received = _run(_png((64, 16)), (64, 16), _cap(256))
    assert received == []
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == (REFERENCE_DOWNSCALE_UNSUPPORTED,)
    assert result.sent_references == ()


def _many_reference_request(sizes: Sequence[tuple[int, int]]) -> EditRequest:
    """A request (MULTIPLE capability) with one reference per original size."""

    request = _reference_request(_reference_replay(), _png(sizes[0]), sizes[0])
    if len(sizes) == 1:
        return request
    first = request.references[0]
    references = [first]
    for index, size in enumerate(sizes[1:], start=2):
        data = _png(size, color=(200, 10, 10 * index))
        references.append(
            first.model_copy(
                update={
                    "reference_id": f"reference-{index}",
                    "image": ImagePayload(
                        descriptor=ImageDescriptor(
                            image_id=f"reference-image-{index}",
                            role=ImageRole.REFERENCE,
                            sha256=hashlib.sha256(data).hexdigest(),
                            media_type=ImageMediaType.PNG,
                            size=ImageSize(width=size[0], height=size[1]),
                            byte_count=len(data),
                        ),
                        data=data,
                    ),
                }
            )
        )
    payload = request.model_dump(mode="python")
    payload["references"] = tuple(references)
    payload["edits"][0]["reference_ids"] = (
        REFERENCE_ID,
        *(f"reference-{index}" for index in range(2, len(sizes) + 1)),
    )
    payload["capabilities"] = {
        **_reference_capabilities().model_dump(mode="python"),
        "reference_support": ReferenceSupport.MULTIPLE,
        "max_reference_images": len(sizes),
    }
    return EditRequest.model_validate(payload)


@pytest.mark.parametrize(
    ("target", "max_pixels", "long_side", "max_aspect_error", "max_decode_pixels"),
    [
        pytest.param((112, 64), 10_000, None, 0.4, 10_000, id="width-upscale"),
        pytest.param((96, 80), 10_000, None, 0.4, 10_000, id="height-upscale"),
        pytest.param((96, 64), 6_000, None, 0.4, 10_000, id="pixel-limit"),
        pytest.param((60, 48), 10_000, None, 0.4, 10_000, id="width-grid"),
        pytest.param((64, 44), 10_000, None, 0.4, 10_000, id="height-grid"),
        pytest.param((96, 64), 10_000, 80, 0.4, 10_000, id="long-side"),
        pytest.param((64, 64), 10_000, None, 0.02, 10_000, id="aspect"),
        pytest.param((48, 32), 10_000, None, 0.4, 6_000, id="decode-limit"),
    ],
)
def test_planned_target_is_refused_before_image_preparation(
    target: tuple[int, int],
    max_pixels: int,
    long_side: int | None,
    max_aspect_error: float,
    max_decode_pixels: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _many_reference_request(((96, 64),))
    reference = request.references[0]
    original = reference.image.descriptor
    plan = (
        PlannedEditReference(
            reference_id=reference.reference_id,
            automatic=False,
            requirement_ids=reference.requirement_ids,
            original_sha256=original.sha256,
            sent_sha256=original.sha256,
            sent_width=target[0],
            sent_height=target[1],
            sent_byte_count=original.byte_count,
        ),
    )
    cap = ReferenceCap(
        max_pixels=max_pixels,
        size_multiple=16,
        max_decode_pixels=max_decode_pixels,
        max_aspect_error=max_aspect_error,
        size_policy="per_reference",
        long_side=long_side,
    )

    def unexpected_preparation(*args: object, **kwargs: object) -> None:
        raise AssertionError("inadmissible planned target reached image preparation")

    monkeypatch.setattr(reference_downscale, "cap_reference", unexpected_preparation)
    with pytest.raises(EditReferencePlanMismatchError, match=r"^edit_reference_plan_mismatch$"):
        reference_downscale.cap_request_references(request, cap, planned=plan)


def _two_reference_request(sizes: tuple[tuple[int, int], tuple[int, int]]) -> EditRequest:
    """A two-reference request at the given original sizes."""

    return _many_reference_request(sizes)


@pytest.mark.parametrize(
    ("sizes", "cap", "sent"),
    [
        # Same original size, or different originals that plan to one sent size.
        (((32, 32), (32, 32)), 256, (16, 16)),
        (((32, 32), (16, 16)), 256, (16, 16)),
        (((64, 32), (32, 16)), 512, (32, 16)),
        # WP12-B2e: originals that differ only below the multiple share one sent size.
        (((1_000, 1_000), (992, 992)), FLUX_REFERENCE_MAX_PIXELS, (992, 992)),
        (((1_000, 1_000), (1_007, 1_000)), FLUX_REFERENCE_MAX_PIXELS, (992, 992)),
    ],
)
def test_references_that_share_one_sent_size_are_sent(
    sizes: tuple[tuple[int, int], tuple[int, int]], cap: int, sent: tuple[int, int]
) -> None:
    capped, records = cap_request_references(_two_reference_request(sizes), _cap(cap))
    assert [(item.sent_width, item.sent_height) for item in records] == [sent, sent]
    assert all(
        (item.image.descriptor.size.width, item.image.descriptor.size.height) == sent
        for item in capped.references
    )


@pytest.mark.parametrize(
    ("sizes", "cap"),
    [
        # Two aspect ratios under the default FLUX cap and under a non-default one.
        (((32, 32), (32, 16)), FLUX_REFERENCE_MAX_PIXELS),
        (((64, 64), (64, 32)), 1_024),
        # One aspect ratio, but the sent sizes still differ (one fits, one is capped).
        (((64, 64), (16, 16)), 1_024),
        # WP12-B2e: the check still applies after the multiple transform (992 vs 1008).
        (((1_000, 1_000), (1_000, 1_008)), FLUX_REFERENCE_MAX_PIXELS),
    ],
)
def test_references_of_different_sent_sizes_are_refused_before_any_decode(
    sizes: tuple[tuple[int, int], tuple[int, int]],
    cap: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP12-B2d (PM decision, fail closed): no common-canvas transform, no decode."""

    import image_correction.reference_downscale as downscale_module

    def never(*_args: Any, **_kwargs: Any) -> bytes:
        raise AssertionError("a mismatched reference set must be refused before any decode")

    monkeypatch.setattr(downscale_module, "downscale_reference_png", never)
    with pytest.raises(ReferenceGeometryMismatchError) as caught:
        cap_request_references(_two_reference_request(sizes), _cap(cap))
    assert caught.value.code == REFERENCE_GEOMETRY_MISMATCH == "reference_geometry_mismatch"
    assert isinstance(caught.value, ReferenceDownscaleError)
    require_uniform_reference_sizes([(8, 8)])
    require_uniform_reference_sizes([(8, 8), (8, 8), (8, 8)])
    with pytest.raises(ReferenceGeometryMismatchError):
        require_uniform_reference_sizes([(8, 8), (8, 8), (8, 16)])


def test_the_pipeline_stops_a_mismatched_reference_set_at_preflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The geometry refusal reaches correction as UNSUPPORTED at PREFLIGHT, like a cap error.

    The pipeline's reviewed plan names one reference, so the refusal is raised by a labelled
    test double of the request cap; the real refusal is tested above.
    """

    import image_correction.correction_pipeline as pipeline_module

    def mismatched(_request: EditRequest, _cap: ReferenceCap) -> Any:
        raise ReferenceGeometryMismatchError("test double: mismatched reference sizes")

    monkeypatch.setattr(pipeline_module, "cap_request_references", mismatched)
    result, received = _run(_png((32, 32)), (32, 32), _cap(256))
    assert received == []
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.PREFLIGHT
    assert result.reason_codes == (REFERENCE_GEOMETRY_MISMATCH,)


def test_pipeline_and_request_cap_refuse_an_invalid_cap() -> None:
    with pytest.raises(TypeError, match="ReferenceCap"):
        CorrectionPipeline(
            editor=lambda _request, _instruction: editor_result(),
            technical_verifier=lambda _request, _result: technical_report(),
            visual_verifier=lambda _request, _result, _technical: visual_report(),
            preservation=NATIVE_ONLY_PRESERVATION,
            reference_cap=256,  # type: ignore[arg-type]
        )
    replay = _reference_replay()
    request = _reference_request(replay, _png((32, 32)), (32, 32))
    with pytest.raises(TypeError, match="reference cap is invalid"):
        cap_request_references(request, 256)  # type: ignore[arg-type]
    unchanged, records = cap_request_references(request, _cap(1_024))
    assert unchanged is request and not records[0].downscaled
    capped, (record,) = cap_request_references(request, _cap(256))
    assert capped.references[0].image.descriptor.sha256 == record.sent_sha256
    sent, direct = cap_reference(request.references[0], _cap(256))
    assert direct == record and sent == capped.references[0]
    assert cap_request_references(edit_request(), _cap(256)) == (edit_request(), ())


def _sent_sizes(
    sizes: Sequence[tuple[int, int]], cap: int, policy: ReferenceSizePolicy
) -> list[tuple[int, int]]:
    capped, records = cap_request_references(_many_reference_request(sizes), _cap(cap, 16, policy))
    sent = [(item.sent_width, item.sent_height) for item in records]
    assert sent == [
        (ref.image.descriptor.size.width, ref.image.descriptor.size.height)
        for ref in capped.references
    ]
    return sent


@pytest.mark.parametrize(
    ("sizes", "expected"),
    [
        # Portrait then landscape, and the reverse: each keeps its own planned size.
        (((32, 64), (64, 32)), [(32, 64), (64, 32)]),
        (((64, 32), (32, 64)), [(64, 32), (32, 64)]),
        # Same size, a single reference and three mixed references.
        (((48, 48), (48, 48)), [(48, 48), (48, 48)]),
        (((48, 80),), [(48, 80)]),
        (((32, 64), (64, 32), (48, 48)), [(32, 64), (64, 32), (48, 48)]),
        # A degenerate (16 x N) aspect that still fits keeps its shape beside a square one.
        (((16, 256), (64, 64)), [(16, 256), (64, 64)]),
    ],
)
def test_per_reference_policy_keeps_each_reference_size(
    sizes: tuple[tuple[int, int], ...], expected: list[tuple[int, int]]
) -> None:
    assert _sent_sizes(sizes, FLUX_REFERENCE_MAX_PIXELS, "per_reference") == expected


def test_per_reference_policy_caps_each_reference_on_its_own_and_keeps_shapes() -> None:
    sent = _sent_sizes(((128, 256), (256, 128)), 8_192, "per_reference")
    assert sent == [(64, 128), (128, 64)]
    assert all(width * height <= 8_192 for width, height in sent)


def test_edit_cap_sends_recovered_mixed_sizes_with_bound_bytes() -> None:
    original = _many_reference_request(((510, 720), (720, 510)))
    capped, records = cap_request_references(original, _cap(1_048_576, policy="per_reference"))
    assert [(row.sent_width, row.sent_height) for row in records] == [(496, 704), (704, 496)]
    for source, sent, row in zip(original.references, capped.references, records, strict=True):
        assert row.original_sha256 == hashlib.sha256(source.image.data).hexdigest()
        assert row.sent_sha256 == hashlib.sha256(sent.image.data).hexdigest()


def test_one_size_policy_still_refuses_a_mixed_set_that_per_reference_admits() -> None:
    sizes = ((32, 64), (64, 32), (48, 48))
    with pytest.raises(ReferenceGeometryMismatchError):
        _sent_sizes(sizes, FLUX_REFERENCE_MAX_PIXELS, "one_size")
    assert len(_sent_sizes(sizes, FLUX_REFERENCE_MAX_PIXELS, "per_reference")) == 3
    # The same-size set and a single reference pass under both policies.
    for policy in ("one_size", "per_reference"):
        assert _sent_sizes(((48, 48),) * 3, FLUX_REFERENCE_MAX_PIXELS, policy) == [(48, 48)] * 3
        assert _sent_sizes(((48, 80),), FLUX_REFERENCE_MAX_PIXELS, policy) == [(48, 80)]


def test_per_reference_policy_still_refuses_a_degenerate_reference_that_cannot_be_capped() -> None:
    """The cap and aspect bounds stay per reference: 1024 x 16 has no admissible size."""

    with pytest.raises(ReferenceDownscaleError):
        _sent_sizes(((64, 64), (1_024, 16)), 256, "per_reference")


def test_reference_cap_refuses_a_missing_or_unknown_size_policy() -> None:
    for invalid in (None, "", "uniform", "per-reference"):
        with pytest.raises(ValueError, match="size policy"):
            ReferenceCap(
                max_pixels=256,
                size_multiple=16,
                max_decode_pixels=256,
                max_aspect_error=0.02,
                size_policy=invalid,  # type: ignore[arg-type]
            )
