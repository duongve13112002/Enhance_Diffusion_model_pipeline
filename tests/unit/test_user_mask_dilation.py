"""A dilated composite never changes a pixel outside the person's mask (decision 384, PM Q2).

``mask_dilation_px`` is a deployment value, not an invalid user parameter, so a masked job on a
dilating route is not refused: the dilated support is clipped back (``AND``) to the user mask
and the composite verifier re-derives exactly that support.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import replace
from typing import Any

import pytest
import test_support_assembly as assembly_fixtures
from PIL import Image
from test_composite_pipeline import Visual
from test_composite_transforms import (
    CANDIDATE_COLOR,
    HEIGHT,
    PIXELS,
    PLACEMENT_BOX,
    SOURCE,
    WIDTH,
    SizedEditor,
    _decoded,
    _inside,
    _mask,
    _profile,
    _strategy,
)
from test_support_assembly import _capabilities, _request

from image_correction.composite_transport import plan_sent_edit
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    adapt_contract_editor,
)
from image_correction.correction_pipeline import PipelineStatus
from image_correction.deterministic_composite import (
    CompositeCode,
    CompositeInputs,
    CompositeOutcome,
    CompositeProvenance,
    CompositeRefusalError,
    PreservationStrategy,
    verify_composite_outcome,
)
from image_correction.editor_contracts import MaskTransport

# Wider than the plan on the left and top, narrower on the right and bottom, so the clip
# both permits growth into the mask and stops it at the mask edge.
USER_BOX = (30, 10, 100, 60)
CLIPPED_PLAN = (PLACEMENT_BOX[0], PLACEMENT_BOX[1], USER_BOX[2], USER_BOX[3])
DILATION = 2
FINAL_SUPPORT = (
    CLIPPED_PLAN[0] - DILATION,
    CLIPPED_PLAN[1] - DILATION,
    CLIPPED_PLAN[2],
    CLIPPED_PLAN[3],
)


@pytest.fixture
def large_source(monkeypatch: pytest.MonkeyPatch) -> bytes:
    monkeypatch.setattr(assembly_fixtures, "SOURCE", SOURCE)
    monkeypatch.setattr(assembly_fixtures, "SOURCE_SHA", hashlib.sha256(SOURCE).hexdigest())
    return SOURCE


def _masked(strategy: PreservationStrategy) -> tuple[Any, SizedEditor]:
    capability = _capabilities(MaskTransport.NATIVE_MASK)
    request = replace(
        _request("footprint", capabilities=capability),
        max_image_pixels=PIXELS,
        user_mask=_mask(USER_BOX),
    )
    editor = SizedEditor()
    route = CorrectionEditorRoute(
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=_profile(strategy),
        visual_verifier=Visual(),
        cancel_and_cleanup=lambda: None,
        source_geometry=None,
        verify_with_diagnostic_support=False,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        host_contact_base_fraction=None,
    ).compose("execution-1", request)
    route.visual_verifier.work = binding.work
    return binding, editor


def test_a_dilated_support_is_the_dilation_and_the_user_mask(large_source: bytes) -> None:
    binding, editor = _masked(_strategy(dilation=DILATION))
    work = binding.work
    assert work.user_mask_png == _mask(USER_BOX)
    # The reviewed (undilated) support is exactly the plan AND the user mask.
    assert work.diagnostic_support_mask_png is not None
    reviewed = Image.open(io.BytesIO(work.diagnostic_support_mask_png))
    assert reviewed.getbbox() == CLIPPED_PLAN
    assert sorted(value for _, value in reviewed.getcolors()) == [0, 255]
    result = binding.runner(work)

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    composite = result.composite
    assert composite is not None
    support = Image.open(io.BytesIO(composite.support_mask_png))
    assert support.getbbox() == FINAL_SUPPORT
    (sent,) = editor.requests
    assert (
        sent.native_mask is not None and sent.native_mask.image.data == composite.support_mask_png
    )
    assert composite.provenance.dilation_clip_sha256 == hashlib.sha256(_mask(USER_BOX)).hexdigest()

    final = _decoded(composite.final.data)
    source = _decoded(large_source)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if not _inside(USER_BOX, x, y):
                assert final.getpixel((x, y)) == source.getpixel((x, y)), (x, y)
            expected = (
                (*CANDIDATE_COLOR, 255) if _inside(FINAL_SUPPORT, x, y) else source.getpixel((x, y))
            )
            assert final.getpixel((x, y)) == expected, (x, y)
    # The unclipped dilation would have reached x=100 and y=60; the clip stopped it.
    assert final.getpixel((100, 40)) == source.getpixel((100, 40))
    assert final.getpixel((60, 60)) == source.getpixel((60, 60))


def test_the_stored_clipped_composite_reverifies_only_with_its_clip(large_source: bytes) -> None:
    binding, _ = _masked(_strategy(dilation=DILATION))
    work = binding.work
    result = binding.runner(work)
    composite = result.composite
    assert composite is not None and work.edit_request is not None
    raw = result.editor_result.candidate.data  # type: ignore[union-attr]

    def inputs(clip: bytes | None) -> CompositeInputs:
        return CompositeInputs(
            source_bytes=work.edit_request.source.data,  # type: ignore[union-attr]
            raw_candidate_bytes=raw,
            support_mask_png=composite.support_mask_png,
            expected_source_sha256=composite.provenance.source_sha256,
            expected_raw_candidate_sha256=composite.provenance.raw_candidate_sha256,
            expected_support_mask_sha256=composite.provenance.support_mask_sha256,
            reviewed_support_mask_png=composite.reviewed_support_mask_png,
            dilation_clip_png=clip,
        )

    outcome = CompositeOutcome(final_png=composite.final.data, provenance=composite.provenance)
    measured = verify_composite_outcome(inputs(_mask(USER_BOX)), outcome, max_image_pixels=PIXELS)
    assert measured.outside_mismatch_pixels == 0
    with pytest.raises(CompositeRefusalError) as missing:
        verify_composite_outcome(inputs(None), outcome, max_image_pixels=PIXELS)
    assert missing.value.code is CompositeCode.HASH_MISMATCH
    with pytest.raises(CompositeRefusalError) as other:
        verify_composite_outcome(inputs(_mask((0, 0, 100, 60))), outcome, max_image_pixels=PIXELS)
    assert other.value.code is CompositeCode.HASH_MISMATCH


def test_a_mask_free_dilation_is_unchanged_and_records_no_clip(large_source: bytes) -> None:
    request = _masked(_strategy(dilation=DILATION))[0].work.edit_request
    assert request is not None
    plain = plan_sent_edit(
        request, _mask(PLACEMENT_BOX), _strategy(dilation=DILATION), size_multiple=1
    )
    assert plain.dilation_clip_png is None
    assert Image.open(io.BytesIO(plain.support_mask_png)).getbbox() == (
        PLACEMENT_BOX[0] - DILATION,
        PLACEMENT_BOX[1] - DILATION,
        PLACEMENT_BOX[2] + DILATION,
        PLACEMENT_BOX[3] + DILATION,
    )


def test_a_clip_is_recorded_only_with_a_dilation(large_source: bytes) -> None:
    binding, _ = _masked(_strategy(dilation=0))
    result = binding.runner(binding.work)
    assert result.composite is not None
    base = result.composite.provenance.model_dump(mode="json")
    assert "dilation_clip_sha256" not in base
    with pytest.raises(ValueError, match="dilation clip"):
        CompositeProvenance.model_validate({**base, "dilation_clip_sha256": "a" * 64})
