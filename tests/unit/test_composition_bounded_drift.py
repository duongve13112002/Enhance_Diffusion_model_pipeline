"""Composition wiring for bounded-drift preservation (R3-P, decision 153).

Evidence class: mock_contract. Real support assembly, composer, pipeline, technical
verifier and result gate on tiny synthetic rasters; the editor, SAM and visual verifier
are the labelled doubles of ``test_composite_pipeline``.
"""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import test_support_assembly as assembly_fixtures
from PIL import Image
from test_composite_pipeline import BYTE_BOUND, MASK_BOX, PIXEL_BOUND, Editor, Visual, _strategy
from test_support_assembly import SamExecutor, _approved, _capabilities, _mask, _request

import image_correction.support_assembly as assembly_module
from image_correction.candidate_coordinator import _may_advance
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_composition import (
    BOUNDED_DRIFT_THRESHOLDS_UNAVAILABLE,
    CorrectionEditorRoute,
    PipelineTechnicalVerifier,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    _bounded_drift_precall_refusal,
    adapt_contract_editor,
    technical_profiles_from_runtime,
)
from image_correction.correction_pipeline import PipelineStage, PipelineStatus, SupportStatus
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategy,
)
from image_correction.editor_contracts import MaskTransport
from image_correction.technical_verifier import (
    PreservationEvidenceClass,
    TechnicalCheckId,
    TechnicalCheckStatus,
)
from tests.bounded_drift_fixtures import bounded_drift_payload, bounded_drift_settings

ROOT = Path(__file__).resolve().parents[2]
ROUTE_DIGEST = "ab" * 32
# Test-only thresholds that keep every metric measurable on the 8 x 8 fixture canvas.
SMALL_CANVAS = {
    "common": {
        "downsample_long_side": 64,
        "shift_tolerance_px": 1,
        "tile_size_px": 16,
        "min_tile_outside_pixels": 1,
        "boundary_band_px": 1,
        "local_window_px": 3,
        "component_opening_px": 0,
    },
    "seam": {"seam_band_px": 1},
}


def _profile(
    strategy: PreservationStrategy, *, thresholds: bool = True, **updates: Any
) -> TechnicalVerificationProfile:
    return TechnicalVerificationProfile(
        max_candidate_bytes=BYTE_BOUND,
        max_image_pixels=PIXEL_BOUND,
        preservation=strategy,
        bounded_drift=bounded_drift_settings(**SMALL_CANVAS) if thresholds else None,
        route_profile_sha256=ROUTE_DIGEST if thresholds else None,
        **updates,
    )


def _bounded(request: assembly_module.SupportAssemblyRequest):  # type: ignore[no-untyped-def]
    policy = request.policy.model_copy(update={"preservation_mode": "bounded_drift"})
    assert request.evidence is not None
    evidence = replace(request.evidence, policy_sha256=assembly_module.policy_sha256(policy))
    return replace(request, policy=policy, evidence=evidence)


def _compose(
    strategy: PreservationStrategy,
    *,
    thresholds: bool = True,
    kind: str = "visible",
    capabilities=None,  # type: ignore[no-untyped-def]
):  # type: ignore[no-untyped-def]
    sam = SamExecutor((_mask(MASK_BOX),))
    capability = capabilities or _capabilities()
    request = _request(kind, capabilities=capability)
    if kind != "global":
        request = _approved(request, sam)
    request = _bounded(request)
    editor = Editor()
    visual = Visual()
    route = CorrectionEditorRoute(
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=_profile(strategy, thresholds=thresholds),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=capability.mask_transport is not MaskTransport.NATIVE_MASK,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        sam_executor=sam,
    ).compose("execution-1", request)
    visual.work = binding.work
    return binding, editor


def _status(report: Any) -> dict[TechnicalCheckId, TechnicalCheckStatus]:
    return {item.check_id: item.status for item in report.checks}


@pytest.mark.parametrize("strategy", [NATIVE_ONLY_PRESERVATION, _strategy()])
def test_route_without_thresholds_is_refused_before_the_editor(
    strategy: PreservationStrategy,
) -> None:
    binding, editor = _compose(strategy, thresholds=False)
    assert binding.work.support_status is SupportStatus.UNSUPPORTED
    assert binding.work.support_reason_code == BOUNDED_DRIFT_THRESHOLDS_UNAVAILABLE
    result = binding.runner(binding.work)
    assert editor.calls == 0
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.SUPPORT
    # A missing threshold set is a deployment gap, not a route capability limit, so the
    # ordered policy does not advance past it (PM decision pending review).
    assert not _may_advance(result, None)  # type: ignore[arg-type]


def test_composite_route_measures_the_final_and_binds_the_seam() -> None:
    binding, editor = _compose(_strategy())
    work = binding.work
    assert work.requested_preservation_mode == "bounded_drift"
    result = binding.runner(work)
    assert editor.calls == 1
    composite = result.composite
    assert composite is not None and result.editor_result is not None
    raw = composite.raw_technical_report
    for check_id in (
        TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
        TechnicalCheckId.BOUNDED_DRIFT,
        TechnicalCheckId.COMPOSITE_SEAM,
    ):
        assert _status(raw)[check_id] is TechnicalCheckStatus.NOT_APPLICABLE
    assert raw.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED
    final = result.technical_report
    assert final is not None and final.candidate_sha256 == composite.provenance.final_sha256
    evidence = final.bounded_drift
    assert evidence is not None
    assert evidence.route_profile_sha256 == ROUTE_DIGEST
    raw = result.editor_result.candidate  # type: ignore[union-attr]
    assert evidence.raw_candidate_sha256 == raw.descriptor.sha256
    assert evidence.composite_mask_sha256 == composite.provenance.support_mask_sha256
    assert _status(final)[TechnicalCheckId.BOUNDED_DRIFT] is not TechnicalCheckStatus.NOT_APPLICABLE
    # The editor painted the whole canvas one colour, so the hard cut draws an edge the
    # raw candidate does not have: the seam check sends the composite to review.
    assert _status(final)[TechnicalCheckId.COMPOSITE_SEAM] is TechnicalCheckStatus.FAILED
    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.reason_codes == ("technical_evidence_unresolved",)


def test_native_route_measures_its_raw_candidate() -> None:
    capability = _capabilities(MaskTransport.NONE)
    binding, editor = _compose(NATIVE_ONLY_PRESERVATION, capabilities=capability)
    result = binding.runner(binding.work)
    assert editor.calls == 1
    report = result.technical_report
    assert report is not None and report.bounded_drift is not None
    assert report.bounded_drift.route_profile_sha256 == ROUTE_DIGEST
    assert _status(report)[TechnicalCheckId.CANDIDATE_FORMAT_PARITY] is TechnicalCheckStatus.PASSED
    # The fixture editor repaints the whole canvas, far beyond the support.
    assert _status(report)[TechnicalCheckId.BOUNDED_DRIFT] is TechnicalCheckStatus.FAILED
    assert result.status is PipelineStatus.NOT_COMPLETED


def test_cancellation_reaches_the_measurement_stop_control() -> None:
    binding, _ = _compose(NATIVE_ONLY_PRESERVATION, capabilities=_capabilities(MaskTransport.NONE))
    pipeline = binding.runner.__self__  # type: ignore[attr-defined]
    stop = pipeline._technical_verifier._should_stop
    assert stop() is False
    binding.cancel_and_cleanup()
    assert stop() is True


def _with_exif_orientation(png: bytes) -> bytes:
    with Image.open(io.BytesIO(png)) as opened:
        exif = Image.Exif()
        exif[0x0112] = 6
        with io.BytesIO() as output:
            opened.save(output, format="PNG", exif=exif.tobytes())
            return output.getvalue()


def test_native_precall_refuses_an_ambiguous_source() -> None:
    binding, _ = _compose(NATIVE_ONLY_PRESERVATION, capabilities=_capabilities(MaskTransport.NONE))
    request = binding.work.edit_request
    assert request is not None
    route = CorrectionEditorRoute(
        capabilities=request.capabilities,
        editor=adapt_contract_editor(Editor()),
        technical_profile=_profile(NATIVE_ONLY_PRESERVATION),
        visual_verifier=Visual(),
        cancel_and_cleanup=lambda: None,
    )
    assert _bounded_drift_precall_refusal(route, request) is None
    ambiguous = request.model_copy(
        update={
            "source": request.source.model_copy(
                update={"data": _with_exif_orientation(assembly_fixtures.SOURCE)}
            )
        }
    )
    assert _bounded_drift_precall_refusal(route, ambiguous) == "composite_source_exif_ambiguous"
    # A composite route leaves the source check to its own pre-call refusals.
    composite_route = replace(route, technical_profile=_profile(_strategy()))
    assert _bounded_drift_precall_refusal(composite_route, ambiguous) is None


def test_technical_profile_and_verifier_guard_bounded_inputs() -> None:
    with pytest.raises(ValueError, match="go together"):
        TechnicalVerificationProfile(
            max_candidate_bytes=BYTE_BOUND,
            max_image_pixels=PIXEL_BOUND,
            preservation=NATIVE_ONLY_PRESERVATION,
            bounded_drift=bounded_drift_settings(),
        )
    with pytest.raises(ValueError, match="route digest is invalid"):
        replace(_profile(NATIVE_ONLY_PRESERVATION), route_profile_sha256="AB" * 32)
    with pytest.raises(TypeError, match="thresholds are invalid"):
        replace(_profile(NATIVE_ONLY_PRESERVATION), bounded_drift=bounded_drift_payload())
    without = _profile(NATIVE_ONLY_PRESERVATION, thresholds=False)
    with pytest.raises(ValueError, match="requires route thresholds"):
        PipelineTechnicalVerifier(without, preservation_mode="bounded_drift")
    with pytest.raises(ValueError, match="one mask per protected region"):
        PipelineTechnicalVerifier(
            _profile(NATIVE_ONLY_PRESERVATION, protected_mask_png=_mask((0, 0, 1, 1))),
            preservation_mode="bounded_drift",
        )
    with pytest.raises(ValueError, match="require bounded_drift preservation"):
        PipelineTechnicalVerifier(without, protected_region_masks=(_mask((0, 0, 1, 1)),))
    with pytest.raises(TypeError, match="tuple of bytes"):
        PipelineTechnicalVerifier(
            _profile(NATIVE_ONLY_PRESERVATION),
            preservation_mode="bounded_drift",
            protected_region_masks=[_mask((0, 0, 1, 1))],  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="preservation mode is invalid"):
        invalid_mode: Any = "approximate"
        PipelineTechnicalVerifier(without, preservation_mode=invalid_mode)
    with pytest.raises(TypeError, match="should_stop"):
        PipelineTechnicalVerifier(without, should_stop=True)  # type: ignore[arg-type]


def _runtime_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def _digests(payload: dict[str, Any]) -> dict[str, str | None]:
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )
    return {
        route: profile.route_profile_sha256
        for route, profile in technical_profiles_from_runtime(resolved).items()
    }


def _with_thresholds(payload: dict[str, Any], **overrides: dict[str, Any]) -> dict[str, Any]:
    for settings in payload["correction"]["technical_verification"].values():
        settings["bounded_drift"] = bounded_drift_payload(**overrides)
    return payload


def test_route_profile_digest_binds_route_strategy_limits_and_thresholds() -> None:
    assert set(_digests(_runtime_payload()).values()) == {None}
    base = _digests(_with_thresholds(_runtime_payload()))
    assert None not in base.values()
    # Identical settings on two routes still give two digests: the route is bound.
    assert len(set(base.values())) == len(base)
    route = "sdxl-images-edit"
    changes: list[dict[str, Any]] = []
    threshold = _with_thresholds(_runtime_payload(), local={"max_leak_ratio": 0.03})
    changes.append(threshold)
    limit = _with_thresholds(_runtime_payload())
    limit["correction"]["technical_verification"][route]["pixel_change_threshold"] = 3
    changes.append(limit)
    feather = _with_thresholds(_runtime_payload())
    feather["correction"]["preservation"][route]["inner_feather_px"] = 2
    changes.append(feather)
    for changed in changes:
        assert _digests(changed)[route] != base[route]
