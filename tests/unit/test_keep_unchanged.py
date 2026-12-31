"""Synthetic restoration checks. The editor and visual judge are test doubles."""

import asyncio
import builtins
import functools
import hashlib
import io
import struct
from dataclasses import replace

import numpy as np
import pytest
import test_support_assembly as assembly_fixtures
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageCms, PngImagePlugin
from pydantic import ValidationError
from test_composite_pipeline import Editor, _compose, _decoded, _png, _profile, _strategy

from image_correction.correction_pipeline import (
    PipelineReplayRecord,
    PipelineStage,
    PipelineStatus,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    RegionSupportKind,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.keep_unchanged import (
    KeepUnchangedEvidence,
    KeepUnchangedLimits,
    KeepUnchangedSettings,
    LimitedKeepUnchangedSettings,
    restore_candidate,
    restore_pixels,
)


def settings(**overrides: object) -> KeepUnchangedSettings:
    return KeepUnchangedSettings.model_validate(
        {
            "enabled": True,
            "difference_threshold": 15.0,
            "blur_sigma": 0.0,
            "transition_width": 2.0,
            "color_match": False,
            "max_global_restored_fraction": 0.0,
            "global_edit_policy": "restore_with_limit",
            "request_override": "allow",
            **overrides,
        }
    )


@pytest.mark.parametrize("field", list(KeepUnchangedSettings.model_fields))
def test_settings_require_every_value(field: str) -> None:
    payload = settings().model_dump(exclude={field})
    with pytest.raises(ValidationError, match=field):
        KeepUnchangedSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("enabled", 1),
        ("difference_threshold", 0),
        ("difference_threshold", 256),
        ("blur_sigma", float("inf")),
        ("transition_width", -1),
        ("color_match", "true"),
        ("max_global_restored_fraction", -0.01),
        ("max_global_restored_fraction", 1.01),
        ("max_global_restored_fraction", float("nan")),
        ("max_global_restored_fraction", True),
        ("global_edit_policy", "restore"),
        ("global_edit_policy", None),
        ("global_edit_policy", True),
    ],
)
def test_settings_refuse_invalid_values(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        settings(**{field: value})


def test_settings_override_changes_pixels() -> None:
    source = Image.new("RGB", (25, 25), (80, 80, 80))
    raw = Image.new("RGB", source.size, (90, 90, 90))
    raw.paste((240, 220, 200), (8, 8, 17, 17))
    standard = restore_pixels(source, raw, settings())
    assert restore_pixels(source, raw, settings(enabled=False)).image.tobytes() == raw.tobytes()
    assert (
        restore_pixels(source, raw, settings(difference_threshold=5)).image.tobytes()
        == raw.tobytes()
    )
    assert (
        restore_pixels(source, raw, settings(blur_sigma=2)).image.tobytes()
        != standard.image.tobytes()
    )
    assert (
        restore_pixels(source, raw, settings(transition_width=0)).image.tobytes()
        != standard.image.tobytes()
    )
    assert (
        restore_pixels(source, raw, settings(color_match=True)).image.tobytes()
        != standard.image.tobytes()
    )


@given(
    value=st.integers(min_value=0, max_value=140),
    width=st.integers(min_value=12, max_value=40),
    mode=st.sampled_from(("RGB", "RGBA")),
    feather=st.integers(min_value=0, max_value=4),
)
def test_identical_and_far_pixels_and_mode(value: int, width: int, mode: str, feather: int) -> None:
    import cv2

    source = Image.new("RGB", (width, width), (value,) * 3).convert(mode)
    chosen = settings(transition_width=feather)
    assert restore_pixels(source, source, chosen).image.tobytes() == source.tobytes()
    raw = Image.new("RGB", source.size, (value + 7,) * 3)
    raw.paste((255, 255, 255), (0, 0, 2, 2))
    raw = raw.convert(mode)
    result = restore_pixels(source, raw, chosen)
    assert result.image.mode == mode and result.image.size == source.size
    assert result.image.getpixel((width - 1, width - 1)) == source.getpixel((width - 1, width - 1))
    assert result.image.getpixel((0, 0)) == raw.getpixel((0, 0))
    core = np.zeros((width, width), dtype=bool)
    core[:2, :2] = True
    outside = (~core) & (cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 5) >= feather)
    assert np.array_equal(np.asarray(result.image)[outside], np.asarray(source)[outside])
    assert np.array_equal(np.asarray(result.image)[core], np.asarray(raw)[core])


def test_mask_keeps_small_intended_change_and_large_exterior_change() -> None:
    source = Image.new("RGB", (20, 20), (80, 80, 80))
    raw = Image.new("RGB", source.size, (89, 89, 89))
    raw.putpixel((19, 19), (210, 190, 210))
    mask = Image.new("L", source.size)
    mask.paste(255, (4, 4, 8, 8))
    result = restore_pixels(source, raw, settings(blur_sigma=2), mask)
    assert result.image.getpixel((5, 5)) == raw.getpixel((5, 5))
    assert result.image.getpixel((19, 19)) == raw.getpixel((19, 19))
    assert result.image.getpixel((0, 19)) == source.getpixel((0, 19))
    assert result.strong_outside_mask


def _native_profile(*, gate: bool = False, **overrides: object):
    return replace(
        _profile(NATIVE_ONLY_PRESERVATION),
        outside_support_mode="gate" if gate else "report",
        keep_unchanged=KeepUnchangedLimits(settings(**overrides), 4096, 65536),
    )


def _raw_for(binding, *, edit: bool = True) -> bytes:
    source = np.asarray(_decoded(binding.work.edit_request.source.data).convert("RGB")).astype(
        np.int16
    )
    raw = Image.fromarray(np.clip(source + 7, 0, 255).astype(np.uint8))
    if edit:
        raw.paste((240, 140, 170), (2, 2, 4, 4))
    return _png(raw)


@pytest.mark.parametrize("provider", ["local", "gemini", "openai"])
@pytest.mark.parametrize("enabled", [True, False])
def test_reviewed_pipeline_selects_one_image_for_verifiers_and_replay(
    enabled: bool, provider: str
) -> None:
    from test_support_assembly import _capabilities

    native = NATIVE_ONLY_PRESERVATION
    binding, editor, visual = _compose(
        native,
        profile=_native_profile(enabled=enabled),
        capabilities=_capabilities().model_copy(update={"provider_id": provider}),
    )
    editor.data = _raw_for(binding)
    result = binding.runner(binding.work)
    final = result.final_candidate
    evidence = result.keep_unchanged
    assert final is not None and evidence is not None
    assert evidence.settings.enabled is enabled
    assert result.editor_result.candidate.data == editor.data
    assert evidence.raw_technical_report.candidate_sha256 == evidence.raw_sha256
    assert (
        final.descriptor.sha256 == evidence.final_sha256 == result.technical_report.candidate_sha256
    )
    assert visual.judged == [evidence.final_sha256]
    if enabled:
        assert evidence.restored_fraction > 0
        assert _decoded(final.data).getpixel((7, 7)) == _decoded(
            binding.work.edit_request.source.data
        ).getpixel((7, 7))
    else:
        assert final.data == editor.data and evidence.skip_reason == "disabled"
    replay = PipelineReplayRecord(key=result.replay_key, result=result)
    repeated = binding.runner(binding.work, replay=replay)
    assert repeated.final_candidate == final
    assert editor.calls == 1


def test_whole_image_restyle_is_recorded_and_never_passes() -> None:
    native = NATIVE_ONLY_PRESERVATION
    binding, editor, visual = _compose(native, kind="global", profile=_native_profile())
    editor.data = _raw_for(binding, edit=False)
    result = binding.runner(binding.work)
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert "keep_unchanged_edit_lost" in result.reason_codes
    assert result.keep_unchanged.lost_edit
    assert visual.judged == [result.keep_unchanged.final_sha256]


@pytest.mark.parametrize(
    ("kind", "limit", "blocked"),
    [("global", 0.0, True), ("global", 0.9375, False), ("visible", 0.0, False)],
)
def test_partial_global_restoration_uses_route_limit(kind, limit, blocked) -> None:
    binding, editor, visual = _compose(
        NATIVE_ONLY_PRESERVATION,
        kind=kind,
        profile=_native_profile(transition_width=0.0, max_global_restored_fraction=limit),
    )
    editor.data = _raw_for(binding)
    result = binding.runner(binding.work)
    evidence = result.keep_unchanged
    assert evidence.restored_fraction == 0.9375 and not evidence.lost_edit
    assert ("keep_unchanged_global_edit_partially_lost" in result.reason_codes) is blocked
    assert (result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS) is not blocked
    assert visual.judged == [evidence.final_sha256]
    replay = PipelineReplayRecord(key=result.replay_key, result=result)
    assert binding.runner(binding.work, replay=replay).status is result.status
    assert editor.calls == 1


def _mixed_request(kind: str, **options):
    """A reviewed plan with one local edit followed by one whole-canvas edit."""
    from test_composite_pipeline import MASK_BOX

    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
    from image_correction.evaluation_replay import canonical_plan_sha256

    whole = assembly_fixtures._reviewed_plan("global")
    local = assembly_fixtures._reviewed_plan("visible").plan.model_dump(mode="json")
    plan = whole.plan.model_dump(mode="json")
    local["requirements"][0]["id"] = "q2"
    local["edits"][0] |= {"id": "ed2", "requirement_ids": ["q2"]}
    for name in ("requirements", "entities", "regions", "edits"):
        plan[name] = [*local[name], *plan[name]]
    mixed = AuditPlan.validate_payload(
        plan,
        context=AuditPlanValidationContext(
            original_prompt=assembly_fixtures.PROMPT,
            reference_ids=frozenset(),
            reference_requirement_allowlist={},
            policy=assembly_fixtures._policy("global"),
        ),
    )
    provenance = whole.provenance.model_copy(update={"plan_sha256": canonical_plan_sha256(mixed)})
    replay = type(whole)(plan=mixed, provenance=provenance)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(assembly_fixtures, "_reviewed_plan", lambda *_args, **_kwargs: replay)
        request = assembly_fixtures._request(kind, **options)
    executor = assembly_fixtures.SamExecutor((assembly_fixtures._mask(MASK_BOX),))
    return assembly_fixtures._approved(request, executor)


def _policy_run(
    kind: str,
    policy: str,
    *,
    mask: bool = False,
    mixed: bool = False,
    requested: bool | None = None,
    enabled: bool = True,
):
    """One edit with a drift of 7 levels everywhere and a strong 2 x 2 patch."""
    with pytest.MonkeyPatch.context() as patch:
        if mixed:
            patch.setattr("test_composite_pipeline._request", _mixed_request)
        binding, editor, visual = _compose(
            NATIVE_ONLY_PRESERVATION,
            kind=kind,
            profile=_native_profile(
                transition_width=0.0, global_edit_policy=policy, enabled=enabled
            ),
            keep_unchanged_requested=requested,
        )
    work = binding.work
    if mixed:
        assert [item.support_kind for item in work.edit_request.regions] == [
            RegionSupportKind.VISIBLE,
            RegionSupportKind.GLOBAL,
        ]
    if mask:
        user_mask = Image.new("L", (8, 8))
        user_mask.paste(255, (2, 2, 4, 4))
        work = work.model_copy(update={"user_mask_png": _png(user_mask)})
    visual.work = work
    editor.data = _raw_for(binding)
    return binding.runner(work), editor, visual, (binding, work)


@pytest.mark.parametrize(
    ("kind", "mask", "mixed"),
    [
        ("visible", False, False),
        ("global", False, False),
        ("global", True, False),
        ("global", False, True),
    ],
)
def test_requested_off_keeps_raw_for_each_scope(kind: str, mask: bool, mixed: bool) -> None:
    result, editor, visual, _ = _policy_run(
        kind, "restore_with_limit", mask=mask, mixed=mixed, requested=False
    )
    evidence = result.keep_unchanged
    assert evidence.requested is False and evidence.effective is False
    assert evidence.restored_fraction == 0.0
    assert evidence.skip_reason == "requested_off"
    assert result.final_candidate.data == editor.data
    assert visual.judged == [evidence.raw_sha256]
    assert result.replay_key.keep_unchanged_requested is False


@pytest.mark.parametrize("kind", ["visible", "global"])
def test_requested_on_enables_restoration_and_respects_the_global_limit(kind: str) -> None:
    result, editor, visual, _ = _policy_run(kind, "skip_restore", requested=True, enabled=False)
    evidence = result.keep_unchanged
    assert evidence.requested is True and evidence.effective is True
    assert evidence.restored_fraction == 0.9375
    assert evidence.skip_reason is None
    assert result.final_candidate.data != editor.data
    assert visual.judged == [evidence.final_sha256]
    globally_blocked = "keep_unchanged_global_edit_partially_lost" in result.reason_codes
    assert globally_blocked is (kind == "global")


@pytest.mark.parametrize("mixed", [False, True])
def test_skip_restore_keeps_a_global_edit_and_lets_it_pass(mixed: bool) -> None:
    result, editor, visual, (binding, work) = _policy_run("global", "skip_restore", mixed=mixed)
    evidence = result.keep_unchanged
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.restored_candidate is None
    assert result.final_candidate.data == editor.data
    assert evidence.global_edit is True and evidence.restored_fraction == 0.0
    assert evidence.skip_reason == evidence.delivery_skip_reason == "global_edit"
    assert visual.judged == [evidence.raw_sha256]
    replay = PipelineReplayRecord(key=result.replay_key, result=result)
    assert binding.runner(work, replay=replay).final_candidate == result.final_candidate
    assert editor.calls == 1

    limited, *_ = _policy_run("global", "restore_with_limit", mixed=mixed)
    assert limited.restored_candidate is not None
    assert limited.keep_unchanged.restored_fraction == 0.9375
    assert limited.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert "keep_unchanged_global_edit_partially_lost" in limited.reason_codes


@pytest.mark.parametrize("mask", [False, True])
def test_a_local_edit_is_restored_under_both_policies(mask: bool) -> None:
    results = [
        _policy_run("visible", policy, mask=mask)[0]
        for policy in ("restore_with_limit", "skip_restore")
    ]
    for result in results:
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
        assert result.keep_unchanged.skip_reason is None
        assert result.keep_unchanged.restored_fraction == 0.9375
    assert results[0].restored_candidate == results[1].restored_candidate


def test_a_user_mask_bounds_a_global_edit_so_skip_restore_still_restores_outside_it() -> None:
    result, editor, *_ = _policy_run("global", "skip_restore", mask=True)
    evidence = result.keep_unchanged
    assert evidence.global_edit is True and evidence.skip_reason is None
    final, raw = _decoded(result.restored_candidate.data), _decoded(editor.data)
    assert final.getpixel((2, 2)) == raw.getpixel((2, 2))
    assert final.getpixel((7, 7)) != raw.getpixel((7, 7))
    # The limit belongs to the other policy; nothing inside the mask was rolled back.
    assert evidence.blocking_reasons == ()


def test_a_recorded_global_skip_must_follow_from_the_bound_policy() -> None:
    skipped = _policy_run("global", "skip_restore")[0].keep_unchanged.model_dump(mode="json")
    limited = _policy_run("global", "restore_with_limit")[0].keep_unchanged.model_dump(mode="json")
    for document in (skipped, limited):
        assert KeepUnchangedEvidence.model_validate(document).model_dump(mode="json") == document
    for forged in (
        {**limited, "skip_reason": "global_edit"},
        {**skipped, "global_edit": False},
        {**skipped, "user_mask_sha256": "0" * 64},
        {**skipped, "skip_reason": None},
    ):
        with pytest.raises(ValidationError, match="differs from the global edit policy"):
            KeepUnchangedEvidence.model_validate(forged)


@given(fraction=st.floats(min_value=0, max_value=1), limit=st.floats(min_value=0, max_value=1))
def test_restore_with_limit_judges_exactly_like_the_settings_before_the_policy(
    fraction: float, limit: float
) -> None:
    document = _limited_global_evidence() | {"restored_fraction": fraction}
    document["settings"] = document["settings"] | {"max_global_restored_fraction": limit}
    current = KeepUnchangedEvidence.model_validate(document)
    before = dict(document["settings"])
    assert before.pop("global_edit_policy") == "restore_with_limit"
    assert before.pop("request_override") == "allow"
    document.pop("effective")
    old = KeepUnchangedEvidence.model_validate(document | {"settings": before})
    assert type(old.settings) is LimitedKeepUnchangedSettings
    assert current.blocking_reasons == old.blocking_reasons
    assert bool(old.blocking_reasons) is (fraction > limit)


@functools.cache
def _limited_global_evidence() -> dict:
    return _policy_run("global", "restore_with_limit")[0].keep_unchanged.model_dump(mode="json")


def _tagged_payload(image, fmt, role, **kwargs) -> ImagePayload:
    with io.BytesIO() as stream:
        image.save(stream, format=fmt, **kwargs)
        data = stream.getvalue()
    header = read_encoded_image_header(data, max_image_pixels=4096)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=role.value,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType(header.media_type),
            size={"width": header.width, "height": header.height},
            byte_count=len(data),
        ),
        data=data,
    )


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
@pytest.mark.parametrize("tagged_role", [ImageRole.SOURCE, ImageRole.CANDIDATE])
def test_restores_in_displayed_srgb_for_tagged_inputs(fmt, tagged_role) -> None:
    source = Image.new("RGB", (24, 32), (80, 80, 80))
    candidate = Image.new("RGB", source.size, (87, 87, 87))
    candidate.paste((245, 245, 245), (0, 0, 8, 8))
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

    def payload(image, role):
        if role is not tagged_role:
            return _tagged_payload(image, "PNG", role)
        stored = image.transpose(Image.Transpose.ROTATE_90)
        exif = stored.getexif()
        exif[274] = 6
        return _tagged_payload(stored, fmt, role, exif=exif, icc_profile=profile, lossless=True)

    raw = payload(candidate, ImageRole.CANDIDATE)
    data, pixels, skipped = restore_candidate(
        payload(source, ImageRole.SOURCE),
        raw,
        settings(color_match=True, transition_width=0.0),
        max_image_pixels=4096,
        max_candidate_bytes=65536,
        user_mask_png=None,
    )
    assert skipped is None and pixels is not None
    assert data != raw.data
    with Image.open(io.BytesIO(data)) as final:
        assert final.size == (24, 32)
        assert final.getpixel((2, 2)) == (245, 245, 245)
        assert final.getpixel((23, 31)) == (80, 80, 80)
        assert final.getexif().get(274) is None


def test_restores_in_srgb_for_png_gamma() -> None:
    info = PngImagePlugin.PngInfo()
    info.add(b"gAMA", struct.pack(">I", 50000))
    source = _tagged_payload(
        Image.new("RGB", (8, 8), (128,) * 3), "PNG", ImageRole.SOURCE, pnginfo=info
    )
    candidate = Image.new("RGB", (8, 8), (143,) * 3)
    candidate.putpixel((0, 0), (230,) * 3)
    raw = _tagged_payload(candidate, "PNG", ImageRole.CANDIDATE)
    data, pixels, skipped = restore_candidate(
        source,
        raw,
        settings(transition_width=0.0),
        max_image_pixels=4096,
        max_candidate_bytes=65536,
        user_mask_png=None,
    )
    assert skipped is None and pixels is not None
    assert data != raw.data and pixels.image.getpixel((7, 7)) == (137,) * 3


@pytest.mark.parametrize("role", [ImageRole.SOURCE, ImageRole.CANDIDATE])
def test_canonical_comparison_converts_non_srgb_rgb_icc(role) -> None:
    # Build an RGB ICC with a different red primary but the same profile description.
    # This catches classification based only on the embedded name.
    from image_correction.deterministic_composite import canonical_rgba8

    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    altered = bytearray(srgb.tobytes())
    count = struct.unpack_from(">I", altered, 128)[0]
    for index in range(count):
        signature, offset, _ = struct.unpack_from(">4sII", altered, 132 + index * 12)
        if signature == b"rXYZ":
            assert altered[offset : offset + 4] == b"XYZ "
            struct.pack_into(">i", altered, offset + 8, round(0.55 * 65536))
            break
    else:
        pytest.fail("the fixture ICC has no red colorant")
    profile = ImageCms.ImageCmsProfile(io.BytesIO(altered))
    image = Image.new("RGB", (8, 8), (170, 90, 60))
    expected = ImageCms.profileToProfile(
        image, profile, srgb, renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC
    )
    assert expected is not None and expected.tobytes() != image.tobytes()
    tagged = _tagged_payload(image, "PNG", role, icc_profile=bytes(altered))
    decoded = canonical_rgba8(
        tagged.data, role=role.value, max_image_pixels=4096, normalize_srgb=True
    )
    assert decoded.rgba.tobytes() == expected.convert("RGBA").tobytes()


def test_gamma_on_candidate_is_used_for_comparison() -> None:
    info = PngImagePlugin.PngInfo()
    info.add(b"gAMA", struct.pack(">I", 50000))
    source = _tagged_payload(Image.new("RGB", (8, 8), (132,) * 3), "PNG", ImageRole.SOURCE)
    edited = Image.new("RGB", (8, 8), (128,) * 3)
    edited.putpixel((0, 0), (230,) * 3)
    raw = _tagged_payload(edited, "PNG", ImageRole.CANDIDATE, pnginfo=info)
    _, pixels, skipped = restore_candidate(
        source,
        raw,
        settings(transition_width=0.0),
        max_image_pixels=4096,
        max_candidate_bytes=65536,
        user_mask_png=None,
    )
    assert skipped is None and pixels is not None
    assert pixels.image.getpixel((7, 7)) == (132,) * 3
    assert pixels.image.getpixel((0, 0)) != (230,) * 3


@pytest.mark.parametrize(
    "failure", [ModuleNotFoundError, ImportError, OSError, RuntimeError, ValueError]
)
def test_missing_opencv_refuses_enabled_route_before_editor(monkeypatch, failure) -> None:
    real_import = builtins.__import__

    def without_cv2(name, *args, **kwargs):
        if name == "cv2":
            raise failure("test cannot load cv2")
        return real_import(name, *args, **kwargs)

    editor = Editor()
    monkeypatch.setattr(builtins, "__import__", without_cv2)
    _compose(NATIVE_ONLY_PRESERVATION, profile=_native_profile(enabled=False), editor=editor)
    with pytest.raises(ValueError, match=r"keep_unchanged\.enabled.*opencv-python-headless"):
        _compose(NATIVE_ONLY_PRESERVATION, profile=_native_profile(), editor=editor)
    binding, _, _ = _compose(
        NATIVE_ONLY_PRESERVATION,
        profile=_native_profile(enabled=False),
        editor=editor,
        keep_unchanged_requested=True,
    )
    with pytest.raises(
        ValueError, match=r"request\.policy\.keep_unchanged.*opencv-python-headless"
    ):
        binding.runner(binding.work)
    assert editor.calls == 0


def test_final_byte_limit_keeps_raw_and_runs_ordinary_verification() -> None:
    profile = replace(
        _native_profile(transition_width=0.0),
        keep_unchanged=KeepUnchangedLimits(settings(transition_width=0.0), 4096, 1),
    )
    binding, editor, visual = _compose(NATIVE_ONLY_PRESERVATION, kind="global", profile=profile)
    editor.data = _raw_for(binding)
    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.final_candidate.data == editor.data
    assert result.keep_unchanged.skip_reason == "final_byte_limit"
    assert visual.judged == [result.keep_unchanged.raw_sha256]


@pytest.mark.parametrize("raw_is", ["source", "restyle"])
def test_only_an_edit_the_restoration_removed_is_reviewable(raw_is: str) -> None:
    """A returned source is a rejected source reuse; a restyle the restoration undid is not."""
    from image_correction.candidate_coordinator import _is_reviewable

    binding, editor, visual = _compose(
        NATIVE_ONLY_PRESERVATION, kind="global", profile=_native_profile()
    )
    source = binding.work.edit_request.source.data
    # Re-encoded: other bytes, the same pixels.
    editor.data = (
        _png(_decoded(source).convert("RGB"))
        if raw_is == "source"
        else _raw_for(binding, edit=False)
    )
    result = binding.runner(binding.work)
    evidence = result.keep_unchanged
    restyled = raw_is == "restyle"
    assert evidence.lost_edit
    assert evidence.edit_restored_away is restyled
    assert _is_reviewable(result) is restyled
    # The plain rejection is the one reason a job may answer with its next route.
    assert (result.reason_codes == ("technical_candidate_rejected",)) is not restyled
    assert ("keep_unchanged_edit_lost" in result.reason_codes) is restyled
    # The evidence keeps its reason: a whole-image check of a later pass compares with another
    # source, so only this reason stops a returned pass source there.
    assert "keep_unchanged_edit_lost" in evidence.blocking_reasons
    # A reused source is rejected before the visual judge, which would only spend a call on it.
    assert visual.judged == ([evidence.final_sha256] if restyled else [])
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS


def test_composite_records_skip_without_second_restore() -> None:
    strategy = _strategy()
    profile = replace(
        _profile(strategy), keep_unchanged=KeepUnchangedLimits(settings(), 4096, 65536)
    )
    binding, editor, _ = _compose(strategy, profile=profile, editor=Editor())
    result = binding.runner(binding.work)
    assert result.composite is not None
    assert result.keep_unchanged.skip_reason == "deterministic_composite"
    assert result.keep_unchanged.final_sha256 == result.composite.final.descriptor.sha256
    assert result.editor_result.candidate.data == editor.data


def _route_run(
    *,
    composite: bool,
    scope: str,
    choice: bool | None,
    override: str = "allow",
    policy: str = "skip_restore",
):
    """One edit of the given scope on a native or a composite route (editor and judge doubles)."""
    strategy = _strategy() if composite else NATIVE_ONLY_PRESERVATION
    chosen = settings(transition_width=0.0, global_edit_policy=policy, request_override=override)
    profile = replace(
        _profile(strategy),
        outside_support_mode="report",
        keep_unchanged=KeepUnchangedLimits(chosen, 4096, 65536),
    )
    binding, editor, visual = _compose(
        strategy,
        kind="global" if scope in {"whole_picture", "masked_whole"} else "visible",
        profile=profile,
        keep_unchanged_requested=choice,
    )
    work = binding.work
    if scope in {"masked", "masked_whole"}:
        mask = Image.new("L", (8, 8))
        mask.paste(255, (2, 2, 4, 4))
        work = work.model_copy(update={"user_mask_png": _png(mask)})
    visual.work = work
    editor.data = _raw_for(binding)
    return binding.runner(work), editor, visual, work


@pytest.mark.parametrize("policy", ["skip_restore", "restore_with_limit"])
@pytest.mark.parametrize("override", ["allow", "refuse"])
@pytest.mark.parametrize("choice", [None, True, False])
@pytest.mark.parametrize("scope", ["whole_picture", "local", "masked"])
@pytest.mark.parametrize("composite", [False, True], ids=["native", "composite"])
def test_every_route_scope_and_choice_records_what_was_delivered(
    composite: bool, scope: str, choice: bool | None, override: str, policy: str
) -> None:
    result, editor, visual, work = _route_run(
        composite=composite, scope=scope, choice=choice, override=override, policy=policy
    )
    evidence, final = result.keep_unchanged, result.final_candidate
    composited = composite and scope != "whole_picture"
    refusal = None
    if choice is not None and override == "refuse":
        refusal = "keep_unchanged_override_refused"
    elif choice is False and composited:
        refusal = "keep_unchanged_off_refused_by_composite"
    if refusal is not None:
        assert result.status is PipelineStatus.UNSUPPORTED
        assert result.reason_codes == (refusal,)
        assert editor.calls == 0 and visual.judged == []
        assert evidence is None and final is None
        return

    if composited:
        delivered, skip, effective = "composite", "deterministic_composite", True
    elif choice is False:
        delivered, skip, effective = "raw", "requested_off", False
    elif scope == "whole_picture" and choice is None and policy == "skip_restore":
        delivered, skip, effective = "raw", "global_edit", False
    else:
        delivered, skip, effective = "restored", None, True
    assert (evidence.requested, evidence.effective, evidence.skip_reason) == (
        choice,
        effective,
        skip,
    )
    pictures = {
        "raw": result.editor_result.candidate,
        "composite": None if result.composite is None else result.composite.final,
        "restored": result.restored_candidate,
    }
    assert {name for name, item in pictures.items() if item is not None} == {"raw", delivered}
    assert final == pictures[delivered]
    source = _decoded(work.edit_request.source.data).convert("RGB")
    outside = _decoded(final.data).convert("RGB").getpixel((7, 7))
    assert (outside == source.getpixel((7, 7))) is (delivered != "raw")
    assert evidence.restored_fraction == (0.9375 if delivered == "restored" else 0.0)
    limited = "keep_unchanged_global_edit_partially_lost"
    assert (limited in result.reason_codes) is (
        scope == "whole_picture" and delivered == "restored"
    )

    digest = hashlib.sha256(final.data).hexdigest()
    assert editor.calls == 1 and visual.judged == [digest]
    assert result.editor_result.candidate.data == editor.data
    assert evidence.raw_sha256 == hashlib.sha256(editor.data).hexdigest()
    assert evidence.final_sha256 == digest == result.technical_report.candidate_sha256
    assert evidence.source_sha256 == work.edit_request.source.descriptor.sha256
    assert evidence.user_mask_sha256 == (
        hashlib.sha256(work.user_mask_png).hexdigest() if scope == "masked" else None
    )


def test_a_record_names_a_composite_exactly_when_one_was_delivered() -> None:
    composited, *_ = _route_run(composite=True, scope="local", choice=None)
    raw, *_ = _route_run(composite=False, scope="local", choice=False)
    for result, forged in (
        (composited, {"skip_reason": "final_byte_limit"}),
        (raw, {"skip_reason": "deterministic_composite", "requested": None, "effective": True}),
    ):
        key = result.replay_key.model_copy(
            update={"keep_unchanged_requested": forged.get("requested")}
        )
        document = result.keep_unchanged.model_dump(mode="json") | forged
        other = result.model_copy(
            update={
                "replay_key": key,
                "keep_unchanged": KeepUnchangedEvidence.model_validate(document),
            }
        )
        with pytest.raises(ValueError, match="restoration evidence differs"):
            other.validate_restoration_binding()


@pytest.mark.parametrize("scope", ["whole_picture", "local"])
def test_a_missing_opencv_refuses_on_only_where_the_step_would_run(monkeypatch, scope) -> None:
    real_import = builtins.__import__

    def without_cv2(name, *args, **kwargs):
        if name == "cv2":
            raise ImportError("test cannot load cv2")
        return real_import(name, *args, **kwargs)

    strategy = _strategy()
    profile = replace(
        _profile(strategy),
        keep_unchanged=KeepUnchangedLimits(settings(enabled=False), 4096, 65536),
    )
    binding, editor, _ = _compose(
        strategy,
        kind="global" if scope == "whole_picture" else "visible",
        profile=profile,
        keep_unchanged_requested=True,
    )
    monkeypatch.setattr(builtins, "__import__", without_cv2)
    if scope == "whole_picture":
        with pytest.raises(ValueError, match="opencv-python-headless"):
            binding.runner(binding.work)
        assert editor.calls == 0
    else:
        assert binding.runner(binding.work).composite is not None


def test_final_canvas_mismatch_skips_with_reason() -> None:
    from image_correction.keep_unchanged import restore_candidate

    binding, _, _ = _compose(NATIVE_ONLY_PRESERVATION, profile=_native_profile())
    request = binding.work.edit_request
    raw = Editor(_png(Image.new("RGB", (6, 5))))(request).candidate
    final, pixels, reason = restore_candidate(
        request.source,
        raw,
        settings(),
        max_image_pixels=4096,
        max_candidate_bytes=65536,
        user_mask_png=None,
    )
    assert final == raw.data and pixels is None and reason == "canvas_mismatch"


@pytest.mark.parametrize(
    ("pixels", "size", "reason"),
    [
        (1, 65536, "composite_source_pixel_bound_exceeded"),
        (4096, 1, "final_byte_limit"),
    ],
)
def test_existing_route_resource_bounds_apply(pixels: int, size: int, reason: str) -> None:
    from image_correction.keep_unchanged import restore_candidate

    binding, _, _ = _compose(NATIVE_ONLY_PRESERVATION, profile=_native_profile())
    request = binding.work.edit_request
    raw = Editor(_raw_for(binding))(request).candidate
    data, details, skipped = restore_candidate(
        request.source,
        raw,
        settings(),
        max_image_pixels=pixels,
        max_candidate_bytes=size,
        user_mask_png=None,
    )
    assert data == raw.data and details is None and skipped == reason


@pytest.mark.asyncio
async def test_planless_route_delivers_restored_bytes_and_keeps_strong_exterior_change(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from path_b_rig import Rig

    from image_correction.correction_jobs import CorrectionJobState

    rig = Rig(project_tmp, monkeypatch)
    rig.editor.background_drift = 3
    rig.editor.box = (4, 4, 53, 40)
    rig.planning("restore-path-b")
    try:
        result = await rig.run(rig.settle("restore-path-b"))
        assert result.state is CorrectionJobState.COMPLETED_UNVERIFIED
        deliverable, served = rig.store.read_deliverable(result.job_id)
        (record,) = rig.store.candidates_for_job(result.job_id)
        summary = json.loads(rig.store.read_artifact(record.result_artifact_id))
        raw = rig.store.read_artifact(record.raw_candidate_artifact_id)
        evidence = summary["keep_unchanged"]
        assert deliverable.kind == "restored_candidate"
        assert evidence["strong_outside_mask"] is True
        assert evidence["final_sha256"] == deliverable.sha256
        assert _decoded(served).getpixel((50, 20)) == _decoded(raw).getpixel((50, 20))
        assert not deliverable.label.is_pass
    finally:
        await rig.runtime.close()


def test_raw_preservation_failure_remains_blocking_after_restoration() -> None:
    binding, editor, _ = _compose(NATIVE_ONLY_PRESERVATION, profile=_native_profile(gate=True))
    editor.data = _raw_for(binding)
    result = binding.runner(binding.work)
    assert result.keep_unchanged.raw_technical_report.outcome.value == "not_completed"
    assert result.technical_report.outcome.value == "passed"
    assert "keep_unchanged_raw_check_unresolved" in result.reason_codes
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS


def _store_delivery(
    store,
    *,
    enabled: bool = True,
    swap: str | None = None,
    scenario: str,
    composite_route: bool = False,
):
    """Store one judged candidate of a job that ends unverified, as the coordinator does.

    On a composite route the edit covers the whole picture, except for ``composited``."""
    import json
    from datetime import UTC, datetime

    from test_automatic_mode import automatic_running_job
    from test_correction_runtime import request as correction_request

    from image_correction.candidate_coordinator import _result_summary
    from image_correction.correction_jobs import CandidateAttemptRecord
    from image_correction.correction_jobs import CorrectionArtifactKind as Kind
    from image_correction.correction_jobs import CorrectionJobState as State

    policy = "skip_restore" if scenario == "global_skip" else "restore_with_limit"
    profile = _native_profile(enabled=enabled, transition_width=0.0, global_edit_policy=policy)
    if scenario == "final_byte_limit":
        profile = replace(profile, keep_unchanged=KeepUnchangedLimits(settings(), 4096, 1))
    whole = {"global_loss", "global_skip", "limited"}
    kind = "global" if scenario in whole or composite_route else "visible"
    if scenario == "composited":
        kind = "visible"
    strategy = _strategy() if composite_route else NATIVE_ONLY_PRESERVATION
    profile = replace(profile, preservation=strategy)
    binding, editor, _ = _compose(
        strategy,
        kind=kind,
        profile=profile,
        keep_unchanged_requested=False if scenario == "requested_off" else None,
    )
    editor.data = _raw_for(binding)
    if scenario == "invalid_icc":
        editor.data = _tagged_payload(
            _decoded(editor.data).convert("RGB"), "PNG", ImageRole.CANDIDATE, icc_profile=b"broken"
        ).data
    result = binding.runner(binding.work)
    job = automatic_running_job(store, result.job_id)
    source = binding.work.edit_request.source.data
    if scenario == "requested_off":
        request = correction_request(source)
        request = request.model_copy(
            update={
                "request_id": job.job_id,
                "policy": request.policy.model_copy(update={"keep_unchanged": False}),
            }
        )
        store.add_artifact(
            job.job_id, Kind.REQUEST, "application/json", request.model_dump_json().encode()
        )
    store.add_artifact(job.job_id, Kind.SOURCE_IMAGE, "image/png", source)
    raw, _ = store.add_artifact(job.job_id, Kind.RAW_CANDIDATE, "image/png", editor.data)
    if result.restored_candidate is not None:
        store.add_artifact(
            job.job_id, Kind.RESTORED_CANDIDATE, "image/png", result.restored_candidate.data
        )
    stored = {"composite_artifact_id": None}
    if result.composite is not None:
        final, _ = store.add_artifact(
            job.job_id, Kind.COMPOSITE_CANDIDATE, "image/png", result.composite.final.data
        )
        mask, _ = store.add_artifact(
            job.job_id, Kind.SUPPORT_MASK, "image/png", result.composite.support_mask_png
        )
        stored = {
            "composite_artifact_id": final.artifact_id,
            "support_mask_artifact_id": mask.artifact_id,
        }
    summary = _result_summary(result, **stored)
    if swap == "settings":
        summary["keep_unchanged"]["settings"]["enabled"] = False
    elif swap == "names_composite":
        summary["keep_unchanged"] |= {"skip_reason": "deterministic_composite", "effective": True}
    elif swap == "asked_for_off":
        summary["replay_key"]["keep_unchanged_requested"] = False
    elif swap == "global_edit":
        summary["keep_unchanged"]["global_edit"] = True
    elif swap is not None:
        summary["keep_unchanged"][swap] = "0" * 64
    if scenario in {"legacy", "limited", "global_policy_legacy"}:
        # The settings shapes of 0f27e6a5 and e934d7a3.
        stored = (summary["keep_unchanged"]["settings"], summary["replay_key"]["keep_unchanged"])
        for item in stored:
            item.pop("request_override")
            if scenario != "global_policy_legacy":
                item.pop("global_edit_policy")
            if scenario == "legacy":
                item.pop("max_global_restored_fraction")
        summary["keep_unchanged"].pop("effective")
        if scenario == "legacy":
            summary["keep_unchanged"].pop("global_edit")
            summary["replay_key"].pop("keep_unchanged_global_edit")
    report, _ = store.add_artifact(
        job.job_id, Kind.FINAL_REPORT, "application/json", json.dumps(summary).encode()
    )
    store.record_candidate(
        CandidateAttemptRecord(
            job_id=job.job_id,
            ordinal=0,
            service_id="sdxl",
            pipeline_status=result.status.value,
            result_sha256=report.sha256,
            result_artifact_id=report.artifact_id,
            raw_candidate_artifact_id=raw.artifact_id,
            reason_codes=result.reason_codes,
            production_eligible=True,
            evaluation_only=False,
            reviewable=True,
            created_at=datetime.now(UTC),
        )
    )
    store.transition(job.job_id, State.COMPLETED_UNVERIFIED, expected_etag=job.etag)
    return result, raw


_SKIPPED_DELIVERIES = {
    "final_byte_limit": "final_byte_limit",
    "invalid_icc": "composite_candidate_color_ambiguous",
    "global_skip": "global_edit",
    "requested_off": "requested_off",
}


@pytest.mark.parametrize(
    ("enabled", "swap", "scenario"),
    [
        (True, None, "ordinary"),
        (False, None, "ordinary"),
        (True, "source_sha256", "ordinary"),
        (True, "raw_sha256", "ordinary"),
        (True, "final_sha256", "ordinary"),
        (True, "user_mask_sha256", "ordinary"),
        (True, "settings", "ordinary"),
        (True, "global_edit", "ordinary"),
        (True, None, "global_policy_legacy"),
        (True, None, "final_byte_limit"),
        (True, None, "invalid_icc"),
        (True, None, "global_loss"),
        (True, None, "legacy"),
        (True, None, "limited"),
        (True, None, "global_skip"),
    ],
)
def test_durable_delivery_selects_only_bound_final(
    project_tmp, enabled: bool, swap: str | None, scenario: str
) -> None:
    from test_candidate_coordinator import job_store

    from image_correction.deliverable_label import REASON_CANDIDATE_REPORT_UNREADABLE

    store = job_store(project_tmp)
    result, raw = _store_delivery(store, enabled=enabled, swap=swap, scenario=scenario)
    expected_restoration = enabled and scenario not in _SKIPPED_DELIVERIES
    assert (result.restored_candidate is not None) is expected_restoration
    if swap is not None:
        assert store.read_deliverable(result.job_id) is None
        return
    selected, data = store.read_deliverable(result.job_id)
    assert selected.kind == ("restored_candidate" if expected_restoration else "raw_candidate")
    assert selected.sha256 == result.final_candidate.descriptor.sha256
    assert data == result.final_candidate.data
    assert store.read_artifact(raw.artifact_id) == result.editor_result.candidate.data
    skip_reason = _SKIPPED_DELIVERIES.get(scenario)
    assert selected.label.restoration_skip_reason == skip_reason
    headers = selected.label.headers(selected.sha256)
    assert headers.get("X-Image-Restoration-Skip-Reason") == skip_reason
    if scenario == "global_skip":
        assert not any(code.startswith("keep_unchanged") for code in selected.label.reason_codes)
    if scenario in {"global_loss", "limited"}:
        assert "keep_unchanged_global_edit_partially_lost" in selected.label.reason_codes
        assert REASON_CANDIDATE_REPORT_UNREADABLE not in selected.label.reason_codes
        assert not selected.label.is_pass


@pytest.mark.parametrize(
    ("scenario", "swap", "kind"),
    [
        ("ordinary", None, "restored_candidate"),
        ("global_skip", None, "raw_candidate"),
        ("requested_off", None, "raw_candidate"),
        ("composited", None, "composite_candidate"),
        ("final_byte_limit", None, "raw_candidate"),
        # The record of finding F1: the raw picture, "on", and a composite that never ran.
        ("final_byte_limit", "names_composite", None),
        # A record may name a composite only beside one, and Off never delivers a composite.
        ("ordinary", "names_composite", None),
        ("global_skip", "names_composite", None),
        ("composited", "asked_for_off", None),
        ("global_skip", "final_sha256", None),
    ],
)
def test_a_composite_route_delivers_what_its_record_states(
    project_tmp, scenario: str, swap: str | None, kind: str | None
) -> None:
    from test_candidate_coordinator import composite_route, job_store
    from test_candidate_coordinator import settings as coordinator_settings

    from image_correction.candidate_coordinator import CandidateCoordinator

    store = job_store(project_tmp)
    result, _ = _store_delivery(store, scenario=scenario, swap=swap, composite_route=True)
    if kind is None:
        assert store.read_deliverable(result.job_id) is None
    else:
        delivered, data = store.read_deliverable(result.job_id)
        assert delivered.kind == kind
        assert data == result.final_candidate.data
        assert (result.composite is not None) is (scenario == "composited")
        assert delivered.label.restoration_skip_reason == _SKIPPED_DELIVERIES.get(scenario)
    if scenario != "composited":
        # The coordinator reads the same record before it settles an automatic exit.
        coordinator = CandidateCoordinator(
            store=store,
            routes=(composite_route(lambda _context: result),),
            settings=coordinator_settings("sdxl"),
        )
        (record,) = store.candidates_for_job(result.job_id)
        assert coordinator._candidate_integrity(record) is (kind is not None)


@pytest.mark.asyncio
@pytest.mark.parametrize("forged", [False, True])
@pytest.mark.parametrize("policy", ["skip_restore", "restore_with_limit"])
async def test_a_reviewer_accepts_a_whole_picture_edit_of_a_composite_route_only_when_bound(
    project_tmp, monkeypatch: pytest.MonkeyPatch, policy: str, forged: bool
) -> None:
    import json

    from test_candidate_coordinator import composite_route, job_store, queue_candidate
    from test_candidate_coordinator import settings as coordinator_settings

    from image_correction.candidate_coordinator import (
        CandidateCoordinator,
        CandidateCoordinatorError,
        CandidateReviewDecision,
    )
    from image_correction.correction_jobs import CorrectionArtifactKind as Kind
    from image_correction.correction_jobs import CorrectionJobState as State

    result, _, _, work = _route_run(
        composite=True, scope="whole_picture", choice=None, policy=policy
    )
    store = job_store(project_tmp)
    capability = result.replay_key.capability_id
    selected = replace(composite_route(lambda _context: result), capability_id=capability)
    job = queue_candidate(store, result.job_id, capability_id=capability)
    store.add_artifact(job.job_id, Kind.SOURCE_IMAGE, "image/png", work.edit_request.source.data)
    coordinator = CandidateCoordinator(
        store=store, routes=(selected,), settings=coordinator_settings("sdxl")
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is State.AWAITING_CANDIDATE_REVIEW, paused.reason_code
    if forged:
        (record,) = store.candidates_for_job(job.job_id)
        summary = json.loads(store.read_artifact(record.result_artifact_id))
        summary["keep_unchanged"] |= {"skip_reason": "deterministic_composite", "effective": True}
        report, _ = store.add_artifact(
            job.job_id, Kind.FINAL_REPORT, "application/json", json.dumps(summary).encode()
        )
        record = replace(record, result_artifact_id=report.artifact_id, result_sha256=report.sha256)
        monkeypatch.setattr(store, "candidates_for_job", lambda _job_id: (record,))
        with pytest.raises(CandidateCoordinatorError, match=r"^composite_evidence_unbound$"):
            coordinator.review_candidate(
                job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
            )
        return
    accepted = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert accepted.state is State.COMPLETED


def test_only_a_composite_route_hands_a_refused_off_to_its_next_route() -> None:
    from test_candidate_coordinator import composite_route, route

    from image_correction.candidate_coordinator import _may_advance

    result, editor, *_ = _route_run(composite=True, scope="local", choice=False)
    assert result.reason_codes == ("keep_unchanged_off_refused_by_composite",)
    assert editor.calls == 0
    assert _may_advance(result, composite_route(lambda _context: result))
    # A pass chain reports the same refusal from the support stage.
    chained = result.model_copy(update={"terminal_stage": PipelineStage.SUPPORT})
    assert _may_advance(chained, composite_route(lambda _context: result))
    assert not _may_advance(chained, route("flux", lambda _context: result, lambda: None))
    override, *_ = _route_run(composite=True, scope="local", choice=False, override="refuse")
    assert not _may_advance(override, composite_route(lambda _context: override))


@pytest.mark.parametrize("composite", [False, True], ids=["native", "composite"])
def test_a_masked_whole_picture_edit_has_no_composite_and_is_restored_outside_the_mask(
    composite: bool,
) -> None:
    result, editor, *_ = _route_run(composite=composite, scope="masked_whole", choice=None)
    evidence = result.keep_unchanged
    assert result.composite is None
    assert (evidence.global_edit, evidence.effective, evidence.skip_reason) == (True, True, None)
    final, raw = _decoded(result.final_candidate.data), _decoded(editor.data)
    assert final.getpixel((2, 2)) == raw.getpixel((2, 2))
    assert final.getpixel((7, 7)) != raw.getpixel((7, 7))


@pytest.mark.parametrize("scenario", [*_SKIPPED_DELIVERIES, "ordinary"])
def test_receipt_and_edit_client_return_the_picture_when_the_restore_was_skipped(
    project_tmp, scenario: str
) -> None:
    import httpx
    from test_correction_http_client import _ActorTransport, started
    from test_correction_jobs_api import api_limits, authorize, reviewable_runtime

    from image_correction.correction_jobs_api import create_correction_jobs_app

    async def run() -> None:
        runtime = reviewable_runtime(project_tmp, [])
        result, _ = _store_delivery(runtime.store, scenario=scenario)
        app = create_correction_jobs_app(
            runtime=runtime,
            limits=api_limits(),
            planning_factory=lambda *_args: pytest.fail("no job is submitted"),
            review_resolver=lambda *_args: pytest.fail("no plan is reviewed"),
            review_importer=lambda *_args: pytest.fail("no plan is reviewed"),
            authorize_request=authorize,
        )
        transport = httpx.ASGITransport(app=app)
        path = f"/v1/correction/jobs/{result.job_id}"
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://test") as client,
            started(_ActorTransport(transport)) as service,
        ):
            receipt = (await client.get(path, headers={"x-actor": "actor-1"})).json()
            image = await client.get(f"{path}/deliverable", headers={"x-actor": "actor-1"})
            outputs = await service.outputs("ignored", result.job_id)
            legacy_details = await service.details(result.job_id)
            details = await service.details(result.job_id, restoration=True)
        final = result.final_candidate
        assert set(receipt["deliverable"]) == {
            "kind",
            "sha256",
            "label",
            "reason_codes",
            "unmet_requirement_ids",
        }
        assert receipt["deliverable"]["sha256"] == final.descriptor.sha256
        assert receipt["deliverable"]["label"] == "unverified"
        assert image.content == final.data
        reason = _SKIPPED_DELIVERIES.get(scenario)
        assert image.headers.get("x-image-restoration-skip-reason") == reason
        assert legacy_details is not None and "keep_unchanged" not in legacy_details
        assert details is not None and details["keep_unchanged"]["requested"] is (
            False if scenario == "requested_off" else None
        )
        if scenario == "requested_off":
            assert details["keep_unchanged"] == {
                "requested": False,
                "effective": False,
                "restored_fraction": 0.0,
                "skip_reason": "requested_off",
            }
        (delivered,) = outputs.images
        assert delivered.data == final.data and outputs.error is None
        assert delivered.kind == ("raw_candidate" if reason else "restored_candidate")

    asyncio.run(run())


def _deliverable(label):
    from image_correction.correction_jobs import CorrectionJobState, DurableDeliverable

    return DurableDeliverable(
        job_id="job-1",
        kind="raw_candidate",
        artifact_id="artifact-1",
        sha256="a" * 64,
        label=label,
        state=CorrectionJobState.COMPLETED,
        candidate_index=0,
        transition_version=1,
        record_artifact_id="artifact-2",
    )


@pytest.mark.parametrize("reason", [None, "global_edit"])
def test_every_label_field_outside_the_closed_receipt_stays_in_the_stored_record(reason) -> None:
    from image_correction.correction_jobs_api import CorrectionDeliverableDocument
    from image_correction.deliverable_label import DeliverableLabel

    for label in (
        DeliverableLabel("passed", restoration_skip_reason=reason),
        DeliverableLabel("not_met", ("pass_gate_not_met",), ("R-1",), reason),
    ):
        document = _deliverable(label).document()
        assert set(document) == set(CorrectionDeliverableDocument.model_fields)
        received = CorrectionDeliverableDocument.model_validate(document)
        assert received.label == label.label and received.reason_codes == label.reason_codes
        assert received.unmet_requirement_ids == label.unmet_requirement_ids
        assert label.record().get("restoration_skip_reason") == reason


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        ("schema", "correction_receipt_deliverable_schema_mismatch"),
        ("integrity", "correction_receipt_deliverable_unreadable"),
        ("absent", None),
    ],
)
def test_a_receipt_that_omits_a_stored_picture_is_named_in_the_log(caplog, failure, message):
    from types import SimpleNamespace

    from image_correction.correction_jobs import CorrectionJobIntegrityError
    from image_correction.correction_jobs_api import _deliverable_document

    def current(_job_id):
        if failure == "integrity":
            raise CorrectionJobIntegrityError("private detail")
        if failure == "absent":
            return None
        return SimpleNamespace(document=lambda: {"kind": "raw_candidate", "secret": "private"})

    store, job = SimpleNamespace(current_deliverable=current), SimpleNamespace(job_id="job-1")
    assert _deliverable_document(store, job) is None
    assert [record.getMessage() for record in caplog.records] == ([message] if message else [])
    assert "private" not in caplog.text
