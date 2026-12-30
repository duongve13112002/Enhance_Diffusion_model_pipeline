"""Synthetic restoration checks. The editor and visual judge are test doubles."""

from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from test_composite_pipeline import Editor, _compose, _decoded, _png, _profile, _strategy

from image_correction.correction_pipeline import PipelineReplayRecord, PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.keep_unchanged import (
    KeepUnchangedLimits,
    KeepUnchangedSettings,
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


@pytest.mark.parametrize(
    ("enabled", "swap"),
    [
        (True, None),
        (False, None),
        (True, "source_sha256"),
        (True, "raw_sha256"),
        (True, "final_sha256"),
        (True, "user_mask_sha256"),
        (True, "settings"),
    ],
)
def test_durable_delivery_selects_only_bound_final(
    project_tmp, enabled: bool, swap: str | None
) -> None:
    from datetime import UTC, datetime

    from test_automatic_mode import automatic_running_job
    from test_candidate_coordinator import job_store

    from image_correction.candidate_coordinator import _result_summary
    from image_correction.correction_jobs import CandidateAttemptRecord
    from image_correction.correction_jobs import (
        CorrectionArtifactKind as Kind,
    )
    from image_correction.correction_jobs import (
        CorrectionJobState as State,
    )

    binding, editor, _ = _compose(
        NATIVE_ONLY_PRESERVATION, profile=_native_profile(enabled=enabled)
    )
    editor.data = _raw_for(binding)
    result = binding.runner(binding.work)
    assert (result.restored_candidate is not None) is enabled
    store = job_store(project_tmp)
    job = automatic_running_job(store, result.job_id)
    store.add_artifact(
        job.job_id, Kind.SOURCE_IMAGE, "image/png", binding.work.edit_request.source.data
    )
    raw, _ = store.add_artifact(job.job_id, Kind.RAW_CANDIDATE, "image/png", editor.data)
    final = raw
    if result.restored_candidate is not None:
        final, _ = store.add_artifact(
            job.job_id, Kind.RESTORED_CANDIDATE, "image/png", result.restored_candidate.data
        )
    summary = _result_summary(result, composite_artifact_id=None)
    if swap == "settings":
        summary["keep_unchanged"]["settings"]["enabled"] = False
    elif swap is not None:
        summary["keep_unchanged"][swap] = "0" * 64
    import json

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
    if swap is not None:
        assert store.read_deliverable(job.job_id) is None
        return
    selected, data = store.read_deliverable(job.job_id)
    assert selected.kind == ("restored_candidate" if enabled else "raw_candidate")
    assert selected.sha256 == final.sha256
    assert data == result.final_candidate.data
    assert store.read_artifact(raw.artifact_id) == editor.data
