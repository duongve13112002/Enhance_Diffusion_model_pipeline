"""R3-OBJECT-FIT (decisions 473, 474): the object-fit margin geometry and its support wiring.

CPU only. The SAM executor is the labelled double of ``test_support_assembly``; no model, GPU
or provider runs. The option is off in every committed profile, so the off path is proved
identical to a request that never heard of it.
"""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageChops

from image_correction.audit_plan import EditOperationKind
from image_correction.config import ObjectFitSettings
from image_correction.correction_pipeline import SupportStatus, _support_identity_sha256
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategy,
)
from image_correction.editor_contracts import MaskTransport
from image_correction.masking import ValidatedMask, encode_binary_mask, validate_mask_png
from image_correction.object_fit import (
    CLIP_FRAME,
    CLIP_HOST_REGION,
    CLIP_OTHER_REGION,
    CLIP_PER_SIDE_CAP,
    CLIP_PROTECTED,
    CLIP_USER_MASK,
    OBJECT_FIT_DILATION_FORBIDDEN,
    OBJECT_FIT_MASK_UNSUPPORTED,
    OBJECT_FIT_MIXED_OPERATIONS,
    OBJECT_FIT_SCOPE_UNSUPPORTED,
    fit_object,
)
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.unit.test_deterministic_composite import _strategy
from tests.unit.test_support_assembly import (
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _request,
    with_operation,
    with_plan,
)

WIDTH, HEIGHT = 100, 80


def settings(
    factor: float = 1.5, *, cap: int | None = None, keep_aspect: bool = False
) -> ObjectFitSettings:
    return ObjectFitSettings(
        enabled=True, factor=factor, per_side_cap_px=cap, keep_aspect=keep_aspect
    )


def rectangle(box: tuple[int, int, int, int], *, width: int = WIDTH, height: int = HEIGHT) -> bytes:
    image = Image.new("L", (width, height), 0)
    image.paste(255, box)
    return encode_binary_mask(image)


def silhouette(
    box: tuple[int, int, int, int], *, width: int = WIDTH, height: int = HEIGHT
) -> ValidatedMask:
    return validate_mask_png(rectangle(box, width=width, height=height), width=width, height=height)


def pixels(png: bytes) -> Image.Image:
    with Image.open(io.BytesIO(png)) as decoded:
        return decoded.convert("L")


def fit(
    box: tuple[int, int, int, int],
    config: ObjectFitSettings,
    *,
    allowed: bytes | None = None,
    host: bytes | None = None,
    protected: bytes | None = None,
    others: bytes | None = None,
):
    return fit_object(
        silhouette(box),
        region_id="r-obj",
        settings=config,
        allowed_png=allowed,
        host_png=host,
        protected_png=protected,
        others_png=others,
    )


def test_a_centred_margin_scales_the_bounding_box_by_the_factor() -> None:
    result = fit((40, 30, 60, 50), settings(1.5))
    assert result.evidence.original_box_xyxy == (40, 30, 60, 50)
    assert result.evidence.requested_box_xyxy == (35, 25, 65, 55)
    assert result.evidence.applied_box_xyxy == (35, 25, 65, 55)
    assert result.evidence.clip_reasons == ()
    assert result.mask.area_pixels == 30 * 30 == result.evidence.applied_area_pixels
    assert result.evidence.original_area_pixels == 400
    assert result.evidence.applied_mask_sha256 == result.mask.sha256
    assert (result.evidence.factor, result.evidence.region_id) == (1.5, "r-obj")


def test_an_irregular_silhouette_is_kept_whole_inside_its_scaled_box() -> None:
    image = Image.new("L", (WIDTH, HEIGHT), 0)
    image.paste(255, (40, 30, 60, 34))
    image.paste(255, (48, 30, 52, 50))
    original = validate_mask_png(encode_binary_mask(image), width=WIDTH, height=HEIGHT)
    result = fit_object(
        original,
        region_id="r-obj",
        settings=settings(2.0),
        allowed_png=None,
        host_png=None,
        protected_png=None,
        others_png=None,
    )
    assert result.evidence.applied_box_xyxy == (30, 20, 70, 60)
    assert ImageChops.subtract(image, pixels(result.mask.png)).getbbox() is None


def test_the_frame_clips_each_side_alone_and_the_request_keeps_the_unclipped_box() -> None:
    result = fit((2, 30, 22, 50), settings(2.0))
    assert result.evidence.requested_box_xyxy == (-8, 20, 32, 60)
    assert result.evidence.applied_box_xyxy == (0, 20, 32, 60)
    assert result.evidence.clip_reasons == (CLIP_FRAME,)


def test_the_per_side_cap_limits_how_far_one_side_grows() -> None:
    result = fit((40, 30, 60, 50), settings(2.0, cap=3))
    assert result.evidence.requested_box_xyxy == (30, 20, 70, 60)
    assert result.evidence.applied_box_xyxy == (37, 27, 63, 53)
    assert result.evidence.clip_reasons == (CLIP_PER_SIDE_CAP,)


def test_keep_aspect_shrinks_the_scale_uniformly_instead_of_clipping_one_side() -> None:
    free = fit((2, 30, 22, 50), settings(2.0))
    kept = fit((2, 30, 22, 50), settings(2.0, keep_aspect=True))
    assert free.evidence.applied_box_xyxy == (0, 20, 32, 60)
    assert kept.evidence.applied_box_xyxy == (0, 28, 24, 52)
    assert kept.evidence.clip_reasons == (CLIP_FRAME,)
    capped = fit((40, 30, 60, 50), settings(2.0, cap=4, keep_aspect=True))
    assert capped.evidence.applied_box_xyxy == (36, 26, 64, 54)
    assert capped.evidence.clip_reasons == (CLIP_PER_SIDE_CAP,)


def test_the_user_mask_only_narrows_the_margin() -> None:
    allowed = rectangle((38, 0, 100, 80))
    result = fit((40, 30, 60, 50), settings(1.5), allowed=allowed)
    assert result.evidence.clip_reasons == (CLIP_USER_MASK,)
    assert result.evidence.applied_box_xyxy == (38, 25, 65, 55)
    assert pixels(result.mask.png).crop((0, 0, 38, 80)).getbbox() is None


def test_a_hosted_margin_stays_on_its_host() -> None:
    result = fit((40, 30, 60, 50), settings(1.5), host=rectangle((30, 28, 100, 52)))
    assert result.evidence.clip_reasons == (CLIP_HOST_REGION,)
    assert result.evidence.applied_box_xyxy == (35, 28, 65, 52)


def test_protected_and_other_region_pixels_never_enter_the_margin() -> None:
    protected = rectangle((62, 0, 100, 80))
    other = rectangle((0, 0, 100, 27))
    result = fit((40, 30, 60, 50), settings(1.5), protected=protected, others=other)
    assert result.evidence.clip_reasons == (CLIP_PROTECTED, CLIP_OTHER_REGION)
    assert result.evidence.applied_box_xyxy == (35, 27, 62, 55)
    fitted = pixels(result.mask.png)
    assert ImageChops.darker(fitted, pixels(protected)).getbbox() is None
    assert ImageChops.darker(fitted, pixels(other)).getbbox() is None


def test_a_margin_that_is_fully_clipped_leaves_the_silhouette_and_says_why() -> None:
    result = fit((40, 30, 60, 50), settings(1.5), allowed=rectangle((40, 30, 60, 50)))
    assert result.mask.png == rectangle((40, 30, 60, 50))
    assert result.evidence.applied_box_xyxy == result.evidence.original_box_xyxy
    assert result.evidence.clip_reasons == (CLIP_USER_MASK,)


def test_a_disabled_block_cannot_reach_the_geometry() -> None:
    off = ObjectFitSettings(enabled=False, factor=None, per_side_cap_px=None, keep_aspect=None)
    with pytest.raises(ValueError, match="enabled"):
        fit((40, 30, 60, 50), off)


def rects(width: int, height: int) -> st.SearchStrategy[tuple[int, int, int, int]]:
    return st.tuples(
        st.integers(0, width - 1),
        st.integers(0, height - 1),
        st.integers(1, width),
        st.integers(1, height),
    ).map(lambda v: (v[0], v[1], max(v[0] + 1, v[2]), max(v[1] + 1, v[3])))


@given(
    box=rects(32, 24),
    guard=st.one_of(st.none(), rects(32, 24)),
    other=st.one_of(st.none(), rects(32, 24)),
    allowed=st.one_of(st.none(), rects(32, 24)),
    host=st.one_of(st.none(), rects(32, 24)),
    factor=st.floats(1.01, 6.0, allow_nan=False),
    cap=st.one_of(st.none(), st.integers(1, 12)),
    keep=st.booleans(),
)
def test_property_the_margin_never_leaves_what_was_already_free(
    box: tuple[int, int, int, int],
    guard: tuple[int, int, int, int] | None,
    other: tuple[int, int, int, int] | None,
    allowed: tuple[int, int, int, int] | None,
    host: tuple[int, int, int, int] | None,
    factor: float,
    cap: int | None,
    keep: bool,
) -> None:
    def png(value: tuple[int, int, int, int] | None) -> bytes | None:
        return None if value is None else rectangle(value, width=32, height=24)

    original = silhouette(box, width=32, height=24)
    result = fit_object(
        original,
        region_id="r-obj",
        settings=settings(factor, cap=cap, keep_aspect=keep),
        allowed_png=png(allowed),
        host_png=png(host),
        protected_png=png(guard),
        others_png=png(other),
    )
    before, after = pixels(original.png), pixels(result.mask.png)
    # Never smaller, and every added pixel was free: allowed, unprotected, no other region's.
    assert ImageChops.subtract(before, after).getbbox() is None
    added = ImageChops.subtract(after, before)
    for blocked in (guard, other):
        if blocked is not None:
            assert ImageChops.darker(added, pixels(png(blocked) or b"")).getbbox() is None
    for kept in (allowed, host):
        if kept is not None:
            assert ImageChops.subtract(added, pixels(png(kept) or b"")).getbbox() is None
    # Inside the scaled box and, per side, never beyond the cap.
    requested = result.evidence.requested_box_xyxy
    applied = result.evidence.applied_box_xyxy
    assert requested[0] <= applied[0] and applied[2] <= requested[2]
    assert requested[1] <= applied[1] and applied[3] <= requested[3]
    if cap is not None:
        grown = (box[0] - applied[0], applied[2] - box[2], box[1] - applied[1], applied[3] - box[3])
        assert max(grown) <= cap
    assert result.mask.area_pixels == result.evidence.applied_area_pixels


# --- support assembly wiring (8 x 8 source of the shared fixture) ---------------------------


def build(
    config: ObjectFitSettings | None,
    *,
    box: tuple[int, int, int, int] = (3, 3, 5, 5),
    user_mask: bytes | None = None,
    protected: tuple[bytes, ...] = (),
    strategy: PreservationStrategy = NATIVE_ONLY_PRESERVATION,
    operation: str = "replace",
    capabilities: Any = None,
):
    executor = SamExecutor((_mask(box),))
    request = _approved(with_operation(_request(), operation), executor)
    assert request.evidence is not None
    request = replace(
        request,
        evidence=replace(request.evidence, protected_masks=protected),
        object_fit_settings=config,
        user_mask=user_mask,
        capabilities=capabilities or request.capabilities,
    )
    return assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=strategy,
        host_contact_base_fraction=1.0,
    )


OFF = ObjectFitSettings(enabled=False, factor=None, per_side_cap_px=None, keep_aspect=None)


def test_replacing_with_the_option_on_widens_the_native_mask_and_the_diagnostic_support() -> None:
    work = build(settings(2.0))
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert work.edit_request.native_mask.image.data == _mask((2, 2, 6, 6))
    assert work.diagnostic_support_mask_png == _mask((2, 2, 6, 6))
    (record,) = work.object_fit
    assert record.region_id == "r-host" and record.factor == 2.0
    assert record.original_box_xyxy == (3, 3, 5, 5)
    assert record.requested_box_xyxy == record.applied_box_xyxy == (2, 2, 6, 6)
    assert (record.original_area_pixels, record.applied_area_pixels) == (4, 16)
    assert (
        record.applied_mask_sha256
        == validate_mask_png(_mask((2, 2, 6, 6)), width=8, height=8).sha256
    )


def test_the_margin_respects_the_frame_the_user_mask_and_protected_masks_end_to_end() -> None:
    clipped = build(settings(6.0), box=(1, 1, 3, 3))
    assert clipped.edit_request is not None and clipped.edit_request.native_mask is not None
    assert clipped.object_fit[0].requested_box_xyxy == (-4, -4, 8, 8)
    assert clipped.object_fit[0].applied_box_xyxy == (0, 0, 8, 8)
    assert clipped.object_fit[0].clip_reasons == (CLIP_FRAME,)
    user = build(settings(2.0), user_mask=_mask((3, 3, 8, 8)))
    assert user.object_fit[0].clip_reasons == (CLIP_USER_MASK,)
    assert user.diagnostic_support_mask_png == _mask((3, 3, 6, 6))
    guarded = build(settings(2.0), protected=(_mask((5, 2, 6, 6)),))
    assert guarded.object_fit[0].clip_reasons == (CLIP_PROTECTED,)
    assert guarded.diagnostic_support_mask_png is not None
    ring = pixels(guarded.diagnostic_support_mask_png)
    assert ImageChops.darker(ring, pixels(_mask((5, 2, 6, 6)))).getbbox() is None


def test_off_is_identical_to_a_request_that_never_heard_of_the_option() -> None:
    baseline = build(None)
    for config in (OFF, None):
        work = build(config)
        assert work.object_fit == ()
        assert work == baseline
        assert work.diagnostic_support_mask_png == baseline.diagnostic_support_mask_png
        assert _support_identity_sha256(work) == _support_identity_sha256(baseline)
        assert baseline.edit_request is not None and work.edit_request is not None
        # The editor sees nothing but the edit request, so equal requests are equal calls.
        assert work.edit_request == baseline.edit_request
    assert baseline.edit_request is not None and baseline.edit_request.native_mask is not None
    assert baseline.edit_request.native_mask.image.data == _mask((3, 3, 5, 5))


def test_an_enabled_option_changes_only_the_mask_bytes_and_the_record() -> None:
    off = build(OFF)
    on = build(settings(2.0))
    assert off.edit_request is not None and on.edit_request is not None
    swapped = on.edit_request.model_copy(update={"native_mask": off.edit_request.native_mask})
    assert swapped == off.edit_request
    assert _support_identity_sha256(off) != _support_identity_sha256(on)
    assert on.object_fit[0].clip_reasons == ()


def test_only_replacements_are_widened() -> None:
    work = build(settings(2.0), operation="attribute")
    assert work.support_status is SupportStatus.READY and work.object_fit == ()
    assert work.diagnostic_support_mask_png == _mask((3, 3, 5, 5))


@pytest.mark.parametrize(
    ("label", "reason"),
    [
        ("plural", OBJECT_FIT_SCOPE_UNSUPPORTED),
        ("mixed", OBJECT_FIT_MIXED_OPERATIONS),
        ("hint", OBJECT_FIT_MASK_UNSUPPORTED),
        ("dilation", OBJECT_FIT_DILATION_FORBIDDEN),
    ],
)
def test_unsupported_shapes_are_refused_by_name_never_skipped(label: str, reason: str) -> None:
    executor = SamExecutor((_mask((3, 3, 5, 5)),))
    request = _request()
    if label == "plural":
        selection = "all"

        def mutate(payload: dict[str, Any]) -> None:
            payload["edits"][0]["operation"] = "replace"
            payload["regions"][0]["selection"] = selection

        request = _approved(with_plan(request, mutate), executor)
        # Plural regions need frozen previews; the support layer's own earlier
        # refusals may fire first, so the fit refusal is proved on the function directly.
        from image_correction import support_assembly as module

        plan = request.reviewed_plan.plan
        request = replace(request, object_fit_settings=settings(2.0))
        size = module._source_payload(request).descriptor.size
        failure = module._apply_object_fit(
            request,
            NATIVE_ONLY_PRESERVATION,
            module._source_payload(request),
            {
                "r-host": validate_mask_png(
                    _mask((3, 3, 5, 5)), width=size.width, height=size.height
                )
            },
            (),
            plan,
        )
        assert isinstance(failure, module._SupportFailure)
        assert (failure.status, failure.reason) == (SupportStatus.UNSUPPORTED, reason)
        return
    if label == "mixed":

        def add_edit(payload: dict[str, Any]) -> None:
            payload["edits"][0]["operation"] = "replace"
            second = dict(payload["edits"][0], id="ed2", operation="attribute")
            payload["edits"].append(second)

        request = _approved(with_plan(request, add_edit), executor)
        work = assemble_correction_pipeline_input(
            replace(request, object_fit_settings=settings(2.0)),
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
    else:
        request = _approved(with_operation(request, "replace"), executor)
        strategy = NATIVE_ONLY_PRESERVATION
        capabilities = request.capabilities
        if label == "hint":
            capabilities = _capabilities(MaskTransport.VISUAL_HINT)
        if label == "dilation":
            strategy = replace(_strategy(), mask_dilation_px=2)
        work = assemble_correction_pipeline_input(
            replace(request, object_fit_settings=settings(2.0), capabilities=capabilities),
            sam_executor=executor,
            preservation_strategy=strategy,
            host_contact_base_fraction=1.0,
        )
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == reason
    assert work.edit_request is None and work.object_fit == ()


def test_the_dilation_route_keeps_its_own_mutual_exclusion_with_placement() -> None:
    # R-194: the option never takes the placement-dilation path; ADD is refused as before.
    work = build(settings(2.0), operation="add")
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"
    assert work.object_fit == ()


def test_the_operation_kind_the_option_keys_on_is_replace() -> None:
    assert EditOperationKind.REPLACE.value == "replace"


def test_a_stored_authorization_keeps_its_bytes_when_off_and_carries_the_value_when_on(
    tmp_path: Path,
) -> None:
    from image_correction.reviewed_authorizations import (
        _decode_authorization,
        _encode_authorization,
    )
    from tests.unit.test_auto_reference_execution import Stored, _support

    stored = Stored(tmp_path, _support())
    authority = stored.placement_authority

    def encoded(config: ObjectFitSettings | None) -> bytes:
        support = replace(stored.authorization.support_request, object_fit_settings=config)
        return _encode_authorization(
            replace(stored.authorization, support_request=support), placement_authority=authority
        )

    baseline = encoded(None)
    assert encoded(OFF) == baseline and b"object_fit" not in baseline
    on = encoded(settings(1.3, cap=7, keep_aspect=True))
    assert on != baseline and b"object_fit_settings" in on
    restored = _decode_authorization(on, placement_authority=authority)
    assert restored.support_request.object_fit_settings == settings(1.3, cap=7, keep_aspect=True)
