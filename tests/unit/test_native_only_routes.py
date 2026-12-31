"""R-024, R-025 and R-172 (decisions 156 and 203a): per-route native_only and mixed chains.

Fail-closed invariant (an allowlist, decided per route and never per chain):

* A route's preservation entry is admitted only when ``strategy`` is exactly
  ``native_only`` or ``deterministic_composite`` and its other keys match that strategy
  (``native_only`` carries no composite value, a transform key or a non-default
  dilation; ``deterministic_composite`` carries every composite value). The ordered
  chain may mix the two strategies in any order, because each entry is judged alone.
* The route's ``outside_support_mode`` is ``off`` or ``report`` for either strategy;
  ``gate`` stays refused without a calibrated profile (decision 203a).
* At run time each candidate is bound to its own route's strategy: a native candidate is
  never verified or reported as a composite, and a composite candidate is completed
  automatically only with its own durable composite evidence.

Evidence class: mock_contract. Real configuration, support assembly, pipeline, technical
verifier and candidate coordinator run on tiny synthetic rasters; the editor, SAM and
visual verifier are explicit test doubles. Nothing here is live inference.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import hashlib
import itertools
import json
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from test_candidate_coordinator import (
    _authorization_payload,
    composite_result,
    composite_route,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
    technical_failure,
)
from test_composite_pipeline import (
    BYTE_BOUND,
    PIXEL_BOUND,
    Editor,
    Visual,
    _compose,
    _pixel_exact,
    _strategy,
)
from test_support_assembly import (
    SOURCE,
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _request,
)
from test_technical_verifier import mask, request

import image_correction.correction_pipeline as pipeline_module
import image_correction.correction_review_operator as operator_module
from image_correction.candidate_coordinator import (
    CANDIDATE_REVIEW_ROUTE_MISMATCH,
    COMPOSITE_EVIDENCE_UNBOUND,
    CandidateCoordinator,
    CandidateCoordinatorError,
    CandidateReviewDecision,
    CandidateReviewMode,
    CandidateRouteCallbacks,
    StoredCompositeError,
    _may_advance,
    _result_summary,
    candidate_routes_from_runtime,
    verify_stored_composite,
)
from image_correction.config import (
    CorrectionPreservationSettings,
    CorrectionTechnicalVerificationSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    PipelineTechnicalVerifier,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_contract_editor,
    technical_profiles_from_runtime,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    PipelineStage,
    PipelineStatus,
    SupportStatus,
)
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PIXEL_EXACT_UNSUPPORTED,
    ROUTE_ELIGIBILITY_REFUSALS,
    PreservationStrategyName,
    route_ineligibility,
)
from image_correction.editor_contracts import MaskTransport
from image_correction.masking import encode_binary_mask
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationRequest,
    verify_raw_candidate,
)
from tests.config_factories import keep_unchanged_off_payload

ROOT = Path(__file__).resolve().parents[2]
NATIVE = "native_only"
COMPOSITE = "deterministic_composite"
QWEN = "qwen-image-images-edit"
FLUX = "flux2-klein-images-edit"
SDXL = "sdxl-images-edit"
# Decision 299c: dev binds the mask-free FLUX.2 global route as its own native_only entry.
FLUX_GLOBAL = "flux2-klein-global-images-edit"
ROUTES = (QWEN, FLUX, SDXL)

NATIVE_ENTRY: dict[str, object] = {
    "strategy": NATIVE,
    "inner_feather_px": None,
    "png_compress_level": None,
    "max_feather_pixel_passes": None,
    "candidate_color_metadata": None,
    "restore_resample": None,
    "mask_dilation_px": 0,
    "mask_dilation_scope": "all",
    "max_resolution": None,
    "source_resample": None,
    "keep_unchanged": keep_unchanged_off_payload(),
}
COMPOSITE_ENTRY: dict[str, object] = {
    "strategy": COMPOSITE,
    "inner_feather_px": 0,
    "png_compress_level": 6,
    "max_feather_pixel_passes": 1_073_741_824,
    "candidate_color_metadata": "untagged",
    "restore_resample": "bicubic",
    "mask_dilation_px": 0,
    "mask_dilation_scope": "all",
    "max_resolution": None,
    "source_resample": "bicubic",
    "keep_unchanged": keep_unchanged_off_payload(),
}
ENTRIES = {NATIVE: NATIVE_ENTRY, COMPOSITE: COMPOSITE_ENTRY}

# Tracked profile -> route -> (strategy, outside_support_mode) after R-024/R-172.
PROFILE_TABLE: dict[str, dict[str, tuple[str, str]]] = {
    "configs/dev.yaml": {
        QWEN: (NATIVE, "report"),
        FLUX: (NATIVE, "report"),
        FLUX_GLOBAL: (NATIVE, "report"),
        SDXL: (COMPOSITE, "off"),
    },
    "configs/external-vllm-omni-flux2-klein.example.yaml": {
        "vllm-omni-flux2-klein": (NATIVE, "report"),
    },
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": {
        "vllm-omni-flux2-klein-9b": (NATIVE, "report"),
    },
    # R1 evaluation examples: FLUX records drift in report mode (R-172); the other
    # routes of the three-route example keep their own entries.
    "configs/r1-private-flux-evaluation.example.yaml": {
        FLUX: (NATIVE, "report"),
    },
    "configs/r1-c06-three-route-evaluation.example.yaml": {
        "sdxl": (NATIVE, "off"),
        "flux2-klein": (NATIVE, "report"),
        "gemini-c06": (NATIVE, "off"),
    },
}


@functools.cache
def _base_resolved() -> ResolvedRuntimeSettings:
    return load_runtime_settings("configs/dev.yaml", ROOT)


@functools.cache
def _base_dump() -> dict[str, Any]:
    return _base_resolved().settings.model_dump(mode="python")


def _payload() -> dict[str, Any]:
    payload = copy.deepcopy(_base_dump())
    # These tests vary the route chain, not edit rounds; one round keeps Qwen's 1080 s
    # editor deadline inside the dev candidate stage (decision 282c budget).
    payload["execution"]["max_edit_rounds"] = 1
    # Three routes need one placement kind: dev's 720 s three-kind planning stage plus
    # three 1400 s candidate stages exceeds the 4500 s job budget (decision 282b).
    payload["placement_planning"]["max_placements_per_audit"] = 1
    payload["correction"]["service"]["planning_timeout_seconds"] = 240.0
    # These tests exercise the box-mode chain; dev's per-route editor_placed default
    # (decision 299c) would refuse a Qwen-first chain that still holds composite routes.
    automatic = payload["correction"]["review"]["automatic_add"]
    automatic["placement_mode_by_route"] = {}
    automatic["editor_placed"] = None
    return payload


def _validated(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(payload)


def _resolved(settings_value: RuntimeSettings) -> ResolvedRuntimeSettings:
    return replace(_base_resolved(), settings=settings_value)


@functools.cache
def _qwen_first_resolved() -> ResolvedRuntimeSettings:
    """Dev profile pinned to the Qwen-first order these tests assume (dev is FLUX-first, R-164)."""
    payload = _payload()
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = (QWEN, FLUX, SDXL)
    return _resolved(_validated(payload))


def _callbacks(order: tuple[str, ...]) -> dict[str, CandidateRouteCallbacks]:
    return {
        service_id: CandidateRouteCallbacks(
            capability_id=f"capability-{service_id}",
            supports=lambda _job: True,
            execute=lambda _context: None,  # type: ignore[arg-type,return-value]
            cancel_and_cleanup=lambda _job: None,
        )
        for service_id in order
    }


def _route_strategies(resolved: ResolvedRuntimeSettings) -> dict[str, str]:
    correction = resolved.settings.correction
    assert correction is not None
    return {service_id: item.strategy for service_id, item in correction.preservation.items()}


# ---------------------------------------------------------------------------
# Configuration: tracked profiles, mixed chains, per-route admission.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(PROFILE_TABLE))
def test_tracked_profiles_use_the_r172_strategy_and_drift_mode(path: str) -> None:
    resolved = load_runtime_settings(path, ROOT)
    correction = resolved.settings.correction
    assert correction is not None
    expected = PROFILE_TABLE[path]
    assert set(correction.preservation) == set(expected)
    profiles = technical_profiles_from_runtime(resolved)
    for service_id, (strategy, mode) in expected.items():
        assert correction.preservation[service_id].strategy == strategy
        assert correction.technical_verification[service_id].outside_support_mode == mode
        carried = profiles[service_id]
        assert carried.outside_support_mode == mode
        assert carried.preservation.is_composite is (strategy == COMPOSITE)
        if strategy == NATIVE:
            # Native routes carry no composite data and no mask or resolution transform.
            assert carried.preservation.name is PreservationStrategyName.NATIVE_ONLY
            assert carried.preservation.candidate_color_metadata is None
            assert (carried.preservation.mask_dilation_px, carried.preservation.max_resolution) == (
                0,
                None,
            )


def test_sglang_example_route_blocks_validate_and_refuse_defects() -> None:
    # The full example refuses to load for an unrelated Images Edit prompt-contract error
    # that predates this change, so its route blocks are validated on their own schemas.
    data = yaml.safe_load(
        (ROOT / "configs/external-sglang-qwen-image-2-1.example.yaml").read_bytes()
    )
    correction = data["correction"]
    (route_id,) = correction["candidate_policy"]["ordered_service_ids"]
    preservation = CorrectionPreservationSettings.model_validate(
        correction["preservation"][route_id]
    )
    verification = CorrectionTechnicalVerificationSettings.model_validate(
        correction["technical_verification"][route_id]
    )
    assert preservation.strategy == NATIVE
    assert (preservation.mask_dilation_px, preservation.max_resolution) == (0, None)
    assert verification.outside_support_mode == "report"
    entry = correction["preservation"][route_id]
    for update in ({"mask_dilation_px": 1}, {"max_resolution": 1024}, {"inner_feather_px": 0}):
        with pytest.raises(ValueError, match=r"deterministic_composite|composite settings"):
            CorrectionPreservationSettings.model_validate({**entry, **update})
    with pytest.raises(ValueError, match=r"outside_support_mode|calibration"):
        CorrectionTechnicalVerificationSettings.model_validate(
            {**correction["technical_verification"][route_id], "outside_support_mode": "gate"}
        )


def test_dev_chain_is_flux_only_and_a_mixed_override_keeps_its_order() -> None:
    resolved = _base_resolved()
    correction = resolved.settings.correction
    assert correction is not None
    # Decision 280: the dev GPU chain is FLUX.2 Klein only, with no fallback.
    assert correction.candidate_policy.route_chain == (FLUX,)
    routes = candidate_routes_from_runtime(resolved, _callbacks((FLUX,)))
    assert [(item.service_id, item.preservation_strategy) for item in routes] == [
        (FLUX, PreservationStrategyName.NATIVE_ONLY),
    ]
    # A configured mixed chain (order plus fallback) binds each route's own strategy.
    payload = _payload()
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = (QWEN, SDXL)
    mixed = _resolved(_validated(payload))
    routes = candidate_routes_from_runtime(mixed, _callbacks((FLUX, QWEN, SDXL)))
    assert [(item.service_id, item.preservation_strategy) for item in routes] == [
        (FLUX, PreservationStrategyName.NATIVE_ONLY),
        (QWEN, PreservationStrategyName.NATIVE_ONLY),
        (SDXL, PreservationStrategyName.DETERMINISTIC_COMPOSITE),
    ]


@given(
    chain=st.lists(st.sampled_from(ROUTES), min_size=1, max_size=3, unique=True),
    strategies=st.fixed_dictionaries(
        {item: st.sampled_from([NATIVE, COMPOSITE]) for item in ROUTES}
    ),
)
def test_property_chain_admission_is_per_route_and_order_independent(
    chain: list[str], strategies: dict[str, str]
) -> None:
    payload = _payload()
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = tuple(chain)
    for service_id, strategy in strategies.items():
        payload["correction"]["preservation"][service_id] = dict(ENTRIES[strategy])
    resolved = _resolved(_validated(payload))
    # Every ordered route binds exactly its own configured strategy, in chain order.
    routes = candidate_routes_from_runtime(resolved, _callbacks(tuple(chain)))
    assert [item.service_id for item in routes] == chain
    assert [item.preservation_strategy.value for item in routes] == [
        strategies[item] for item in chain
    ]
    profiles = technical_profiles_from_runtime(resolved)
    for service_id, strategy in strategies.items():
        assert profiles[service_id].preservation.is_composite is (strategy == COMPOSITE)


# Each defect names the strategy it starts from and the keys it breaks on that entry.
DEFECTS: dict[str, tuple[str, dict[str, object], str]] = {
    "native_feather": (NATIVE, {"inner_feather_px": 0}, "composite settings to null"),
    "native_compress": (NATIVE, {"png_compress_level": 6}, "composite settings to null"),
    "native_passes": (NATIVE, {"max_feather_pixel_passes": 1}, "composite settings to null"),
    "native_color": (NATIVE, {"candidate_color_metadata": "untagged"}, "composite settings"),
    "native_dilation": (NATIVE, {"mask_dilation_px": 1}, "require deterministic_composite"),
    "native_resolution": (NATIVE, {"max_resolution": 1024}, "require deterministic_composite"),
    "composite_no_feather": (COMPOSITE, {"inner_feather_px": None}, "requires inner_feather_px"),
    "composite_no_compress": (COMPOSITE, {"png_compress_level": None}, "requires inner_feather"),
    "composite_no_passes": (
        COMPOSITE,
        {"max_feather_pixel_passes": None},
        "requires inner_feather",
    ),
    "composite_no_color": (
        COMPOSITE,
        {"candidate_color_metadata": None},
        "candidate_color_metadata",
    ),
    "unknown_key": (NATIVE, {"unknown": 1}, "unknown"),
}


@given(
    chain=st.lists(st.sampled_from(ROUTES), min_size=1, max_size=3, unique=True),
    target=st.sampled_from(ROUTES),
    defect=st.sampled_from(sorted(DEFECTS)),
)
def test_property_a_single_route_defect_is_refused_in_any_chain(
    chain: list[str], target: str, defect: str
) -> None:
    base, updates, message = DEFECTS[defect]
    payload = _payload()
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = tuple(chain)
    payload["correction"]["preservation"][target] = {**ENTRIES[base], **updates}
    with pytest.raises(ValueError, match=message):
        _validated(payload)


@given(
    value=st.one_of(
        st.text(max_size=24), st.integers(), st.booleans(), st.none(), st.floats(allow_nan=False)
    ).filter(lambda item: item not in {NATIVE, COMPOSITE}),
    target=st.sampled_from(ROUTES),
)
def test_property_strategy_outside_the_allowlist_is_refused(value: object, target: str) -> None:
    payload = _payload()
    payload["correction"]["preservation"][target] = {**NATIVE_ENTRY, "strategy": value}
    with pytest.raises(ValueError, match="strategy"):
        _validated(payload)


@pytest.mark.parametrize("strategy", [NATIVE, COMPOSITE])
@pytest.mark.parametrize(
    ("mode", "admitted"), [("off", True), ("report", True), ("gate", False), ("", False)]
)
def test_outside_support_mode_allowlist_is_independent_of_the_strategy(
    strategy: str, mode: str, admitted: bool
) -> None:
    payload = _payload()
    payload["correction"]["preservation"][FLUX] = dict(ENTRIES[strategy])
    payload["correction"]["technical_verification"][FLUX]["outside_support_mode"] = mode
    if admitted:
        settings_value = _validated(payload)
        profile = technical_profiles_from_runtime(_resolved(settings_value))[FLUX]
        assert profile.outside_support_mode == mode
        assert profile.preservation.is_composite is (strategy == COMPOSITE)
    else:
        with pytest.raises(ValueError, match=r"outside_support_mode|calibration"):
            _validated(payload)


def test_every_ordered_route_still_needs_its_own_preservation_entry() -> None:
    payload = _payload()
    del payload["correction"]["preservation"][QWEN]
    with pytest.raises(ValueError, match="exactly the verified routes"):
        _validated(payload)
    payload = _payload()
    payload["correction"]["preservation"]["unverified-route"] = dict(NATIVE_ENTRY)
    with pytest.raises(ValueError, match="exactly the verified routes"):
        _validated(payload)


def test_non_default_route_overrides_reach_only_that_route() -> None:
    payload = _payload()
    # FLUX switches to a non-default composite; QWEN and SDXL keep their own entries.
    payload["correction"]["preservation"][FLUX] = {
        **COMPOSITE_ENTRY,
        "inner_feather_px": 8,
        "png_compress_level": 9,
        "candidate_color_metadata": "undeclared",
    }
    payload["correction"]["technical_verification"][QWEN].update(
        outside_support_mode="off", max_outside_support_change_ratio=0.5
    )
    resolved = _resolved(_validated(payload))
    assert _route_strategies(resolved) == {
        QWEN: NATIVE,
        FLUX: COMPOSITE,
        FLUX_GLOBAL: NATIVE,
        SDXL: COMPOSITE,
    }
    profiles = technical_profiles_from_runtime(resolved)
    flux = profiles[FLUX].preservation
    assert (flux.inner_feather_px, flux.png_compress_level) == (8, 9)
    assert profiles[SDXL].preservation.inner_feather_px == 0
    assert profiles[QWEN].outside_support_mode == "off"
    assert profiles[QWEN].max_outside_support_change_ratio == 0.5
    assert profiles[FLUX].outside_support_mode == "report"


def test_a_composite_route_can_be_switched_to_native_only_alone() -> None:
    payload = _payload()
    payload["correction"]["preservation"][SDXL] = dict(NATIVE_ENTRY)
    resolved = _resolved(_validated(payload))
    assert set(_route_strategies(resolved).values()) == {NATIVE}


# ---------------------------------------------------------------------------
# Technical verifier: report mode records drift without changing the outcome.
# ---------------------------------------------------------------------------


def test_report_mode_without_a_support_mask_is_never_a_clean_pass() -> None:
    # Unmeasurable drift stays fail-closed in report mode: it needs review.
    value = request(support=None).model_copy(update={"outside_support_mode": "report"})
    report = verify_raw_candidate(value)
    states = {item.check_id: item.status for item in report.checks}
    assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.UNVERIFIABLE
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW


def test_report_mode_with_an_invalid_support_mask_fails() -> None:
    value = request(support=b"not a png").model_copy(update={"outside_support_mode": "report"})
    assert verify_raw_candidate(value).outcome is TechnicalOutcome.FAILED


def test_report_mode_records_the_ratio_and_gates_nothing() -> None:
    value = request(support=mask((0, 0, 1, 1))).model_copy(
        update={"outside_support_mode": "report", "max_outside_support_change_ratio": 0.0}
    )
    report = verify_raw_candidate(value)
    states = {item.check_id: item.status for item in report.checks}
    assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.NOT_APPLICABLE
    assert report.outcome is TechnicalOutcome.PASSED
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.outside_support_changed_pixels == 1


# ---------------------------------------------------------------------------
# Pipeline: a native route never enters the composite path.
# ---------------------------------------------------------------------------

MASK_BOX = (1, 1, 5, 6)


def _compose_native(
    mode: str,
    *,
    pixel_exact: bool = False,
    editor: Editor | None = None,
):  # type: ignore[no-untyped-def]
    """Compose a native_only route with an explicit outside-support mode."""

    sam = SamExecutor((_mask(MASK_BOX),))
    capability = _capabilities()
    support = _approved(_request("visible", capabilities=capability), sam)
    if pixel_exact:
        support = _pixel_exact(support)
    active_editor = editor or Editor()
    visual = Visual()
    editor_route = CorrectionEditorRoute(
        capabilities=capability,
        editor=adapt_contract_editor(active_editor),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode=mode,  # type: ignore[arg-type]
            max_candidate_bytes=BYTE_BOUND,
            max_image_pixels=PIXEL_BOUND,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=capability.mask_transport is not MaskTransport.NATIVE_MASK,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: editor_route if requested == capability else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    ).compose("execution-1", support)
    visual.work = binding.work
    return binding, active_editor, visual


@pytest.mark.parametrize(
    ("mode", "status"),
    [
        ("off", PipelineStatus.PASSED_AUTOMATED_CHECKS),
        ("report", PipelineStatus.PASSED_AUTOMATED_CHECKS),
        ("gate", PipelineStatus.NOT_COMPLETED),
    ],
)
def test_native_route_drift_mode_controls_only_the_leakage_outcome(
    mode: str, status: PipelineStatus, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a native_only route entered the composite path")

    monkeypatch.setattr(pipeline_module, "deterministic_composite", forbidden)
    monkeypatch.setattr(CorrectionPipeline, "_verify_composite_final", forbidden)
    monkeypatch.setattr(PipelineTechnicalVerifier, "_verify_composite_final", forbidden)
    binding, editor, visual = _compose_native(mode)
    result = binding.runner(binding.work)
    assert editor.calls == 1
    assert result.status is status, result.reason_codes
    # Never reported as a composite, whatever the drift mode says.
    assert result.composite is None
    assert result.preservation_strategy is PreservationStrategyName.NATIVE_ONLY
    summary = _result_summary(result, composite_artifact_id=None)
    assert summary["preservation_strategy"] == NATIVE
    assert summary["composite"] is None
    technical = result.technical_report
    assert technical is not None and technical.pixel_metrics is not None
    states = {item.check_id: item.status for item in technical.checks}
    drift = technical.pixel_metrics.outside_support_changed_pixels
    if mode == "off":
        assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is (
            TechnicalCheckStatus.NOT_APPLICABLE
        )
        assert drift is None
    elif mode == "report":
        # Measured and recorded, not gated: the raw candidate leaks outside the mask.
        assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is (
            TechnicalCheckStatus.NOT_APPLICABLE
        )
        assert drift is not None and drift > 0
        assert technical.pixel_metrics.outside_support_change_ratio is not None
    else:
        assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.FAILED
    assert result.editor_result is not None and result.editor_result.candidate is not None
    raw = result.editor_result.candidate
    # The delivered image is the editor's own bytes, bound to the source it was judged on.
    assert raw.data == editor.data
    assert technical.source_sha256 == hashlib.sha256(SOURCE).hexdigest()
    if status is PipelineStatus.PASSED_AUTOMATED_CHECKS:
        assert technical.candidate_sha256 == raw.descriptor.sha256
        assert visual.judged == [raw.descriptor.sha256]
        assert result.final_decision is not None
        assert result.final_decision.candidate_retained_sha256 == raw.descriptor.sha256
    else:
        assert visual.judged == []


def test_native_pixel_exact_request_is_refused_before_the_editor_at_the_support_stage() -> None:
    binding, editor, _ = _compose_native("report", pixel_exact=True)
    result = binding.runner(binding.work)
    assert binding.work.support_reason_code == "pixel_exact_unsupported"
    assert editor.calls == 0
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.SUPPORT
    assert result.editor_result is None
    assert set(result.reason_codes) <= ROUTE_ELIGIBILITY_REFUSALS


@pytest.mark.parametrize(
    ("mode", "certified", "reasons", "advances"),
    [
        # Only a zero-call refusal of the durable pixel_exact mode on an uncertified
        # route is a route-fact refusal the chain may move past.
        ("pixel_exact", False, None, True),
        ("pixel_exact", True, None, False),
        ("semantic", False, None, False),
        (None, False, None, False),
        ("pixel_exact", False, ("global_edit_not_permitted",), False),
        ("pixel_exact", False, ("pixel_exact_unsupported", "global_edit_not_permitted"), False),
        ("pixel_exact", False, (), False),
    ],
)
def test_may_advance_admits_only_the_route_fact_support_refusal(
    mode: str | None,
    certified: bool,
    reasons: tuple[str, ...] | None,
    advances: bool,
) -> None:
    binding, _editor, _ = _compose_native("report", pixel_exact=True)
    result = binding.runner(binding.work).model_copy(update={"effective_preservation_mode": mode})
    if reasons is not None:
        result = result.model_copy(update={"reason_codes": reasons})
    candidate_route = replace(
        route("flux", lambda _c: None, lambda: None), supports_pixel_exact=certified
    )
    assert _may_advance(result, candidate_route) is advances


# ---------------------------------------------------------------------------
# Coordinator: mixed ordered chains bind each candidate to its own route.
# ---------------------------------------------------------------------------


def _stored_summary(store, record) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return json.loads(store.read_artifact(record.result_artifact_id))


@pytest.mark.asyncio
async def test_native_rejection_advances_to_a_composite_route_with_its_own_bindings(
    project_tmp,
) -> None:
    result = composite_result("mixed-native-first")
    cap = result.replay_key.capability_id
    native = replace(
        route("flux", lambda ctx: technical_failure(ctx.job_id, cap), lambda: None),
        capability_id=cap,
    )
    composite = replace(composite_route(lambda _ctx: result), capability_id=cap)
    store = job_store(project_tmp)
    job = queue_candidate(store, result.job_id, "flux", "sdxl", capability_id=cap)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store, routes=(native, composite), settings=settings("flux", "sdxl")
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert paused.candidate_index == 1
    first, second = sorted(store.candidates_for_job(job.job_id), key=lambda item: item.ordinal)
    assert (first.service_id, second.service_id) == ("flux", "sdxl")
    native_summary, composite_summary = (
        _stored_summary(store, first),
        _stored_summary(store, second),
    )
    assert native_summary["preservation_strategy"] == NATIVE
    assert native_summary["composite"] is None
    assert composite_summary["preservation_strategy"] == COMPOSITE
    provenance = composite_summary["composite"]["provenance"]
    # Each candidate keeps its own hashes: the native raw bytes are not the composite's.
    assert first.raw_candidate_artifact_id is not None and second.raw_candidate_artifact_id
    native_raw = hashlib.sha256(store.read_artifact(first.raw_candidate_artifact_id)).hexdigest()
    assert provenance["raw_candidate_sha256"] != native_raw
    assert provenance["source_sha256"] == hashlib.sha256(SOURCE).hexdigest()
    assert composite_summary["technical_report"]["candidate_sha256"] == provenance["final_sha256"]
    assert verify_stored_composite(store, second, max_image_pixels=64).outside_mismatch_pixels == 0
    with pytest.raises(StoredCompositeError, match="no stored composite"):
        verify_stored_composite(store, first, max_image_pixels=64)
    accepted = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert accepted.state is CorrectionJobState.COMPLETED
    assert accepted.reason_code == "candidate_accepted_by_review"


@pytest.mark.asyncio
async def test_review_binds_the_stored_strategy_of_each_chain_position(project_tmp) -> None:
    result = composite_result("mixed-review-binding")
    cap = result.replay_key.capability_id
    native = replace(
        route("flux", lambda ctx: technical_failure(ctx.job_id, cap), lambda: None),
        capability_id=cap,
    )
    composite = replace(composite_route(lambda _ctx: result), capability_id=cap)
    store = job_store(project_tmp)
    job = queue_candidate(store, result.job_id, "flux", "sdxl", capability_id=cap)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store, routes=(native, composite), settings=settings("flux", "sdxl")
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.candidate_index == 1
    # A restart whose route at this position is native cannot accept a stored composite.
    mislabelled = CandidateCoordinator(
        store=store,
        routes=(
            native,
            replace(composite, preservation_strategy=PreservationStrategyName.NATIVE_ONLY),
        ),
        settings=settings("flux", "sdxl"),
    )
    with pytest.raises(CandidateCoordinatorError, match=CANDIDATE_REVIEW_ROUTE_MISMATCH):
        mislabelled.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
    assert store.get_job(job.job_id) == paused


@pytest.mark.asyncio
async def test_a_stored_native_candidate_cannot_be_accepted_under_a_composite_route(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "native-then-composite-label", "flux")
    native = route("flux", lambda ctx: passed_result(ctx.job_id), lambda: None)
    coordinator = CandidateCoordinator(store=store, routes=(native,), settings=settings("flux"))
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    relabelled = CandidateCoordinator(
        store=store,
        routes=(
            replace(native, preservation_strategy=PreservationStrategyName.DETERMINISTIC_COMPOSITE),
        ),
        settings=settings("flux"),
    )
    with pytest.raises(CandidateCoordinatorError, match=CANDIDATE_REVIEW_ROUTE_MISMATCH):
        relabelled.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
    accepted = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert accepted.state is CorrectionJobState.COMPLETED


@pytest.mark.asyncio
async def test_composite_precall_refusal_advances_to_a_native_route_without_composite_proof(
    project_tmp,
) -> None:
    refusal, refused_editor, _ = _compose(_strategy(), mask_box=(0, 0, 8, 8))
    refused = refusal.runner(refusal.work)
    assert refused_editor.calls == 0 and refused.status is PipelineStatus.UNSUPPORTED
    calls: list[str] = []

    def first(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        return refused.model_copy(
            update={
                "job_id": ctx.job_id,
                "replay_key": refused.replay_key.model_copy(update={"job_id": ctx.job_id}),
            }
        )

    def second(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        return passed_result(ctx.job_id)

    store = job_store(project_tmp)
    job = queue_candidate(store, "composite-then-native", "sdxl", "flux")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(composite_route(first), capability_id="sdxl-capability"),
            route("flux", second, lambda: None),
        ),
        settings=settings("sdxl", "flux", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    # The native candidate completes on its own evidence; no composite proof is demanded.
    assert calls == ["sdxl", "flux"]
    assert outcome.state is CorrectionJobState.COMPLETED
    assert outcome.reason_code == "candidate_accepted_automatically"
    records = sorted(store.candidates_for_job(job.job_id), key=lambda item: item.ordinal)
    assert _stored_summary(store, records[1])["preservation_strategy"] == NATIVE
    assert _stored_summary(store, records[1])["composite"] is None


@pytest.mark.asyncio
async def test_a_native_route_cannot_be_completed_with_composite_evidence(project_tmp) -> None:
    result = composite_result("native-route-composite-evidence")
    cap = result.replay_key.capability_id
    calls: list[str] = []

    def native_execute(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        return result

    native = replace(route("flux", native_execute, lambda: None), capability_id=cap)
    composite = replace(
        composite_route(lambda ctx: calls.append(ctx.service_id) or result), capability_id=cap
    )
    store = job_store(project_tmp)
    job = queue_candidate(store, result.job_id, "flux", "sdxl", capability_id=cap)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(native, composite),
        settings=settings("flux", "sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND
    assert outcome.state is not CorrectionJobState.COMPLETED
    assert calls == ["flux"]


# ---------------------------------------------------------------------------
# Per-route eligibility (a2 F1): a route is eligible for a job only if its own
# strategy and advertised capability can satisfy the job's effective preservation
# mode and edit scope. Ineligible routes are skipped with zero editor calls; the first
# eligible route is the one the operator authorizes and the coordinator runs; no
# eligible route ends the job unsupported, never parked.
# ---------------------------------------------------------------------------

NATIVE_ONLY = PreservationStrategyName.NATIVE_ONLY
COMPOSITE_ONLY = PreservationStrategyName.DETERMINISTIC_COMPOSITE


def _oracle_eligible(strategy: str, certified: bool, mode: str, global_edit: bool) -> bool:
    """Independent statement of the allowlist, written without the production function."""

    if mode == "semantic":
        return True
    return certified or (strategy == COMPOSITE and not global_edit)


@pytest.mark.parametrize("strategy", [NATIVE_ONLY, COMPOSITE_ONLY])
@pytest.mark.parametrize("certified", [False, True])
@pytest.mark.parametrize("mode", ["semantic", "pixel_exact"])
@pytest.mark.parametrize("global_edit", [False, True])
def test_route_ineligibility_matches_the_allowlist(
    strategy: PreservationStrategyName, certified: bool, mode: str, global_edit: bool
) -> None:
    refusal = route_ineligibility(
        strategy=strategy,
        supports_pixel_exact=certified,
        preservation_mode=mode,
        global_edit=global_edit,
        editor_placed=False,
        mask_free=False,
        editor_placed_only=False,
    )
    assert (refusal is None) is _oracle_eligible(strategy.value, certified, mode, global_edit)
    if refusal is not None:
        # The refusal the chain skips on is the exact code the support stage emits.
        assert refusal == PIXEL_EXACT_UNSUPPORTED
        assert refusal in ROUTE_ELIGIBILITY_REFUSALS


def test_route_ineligibility_leaves_an_unknown_mode_to_the_backstop_and_rejects_garbage() -> None:
    assert (
        route_ineligibility(
            strategy=NATIVE_ONLY,
            supports_pixel_exact=False,
            preservation_mode=None,
            global_edit=True,
            editor_placed=False,
            mask_free=False,
            editor_placed_only=False,
        )
        is None
    )
    with pytest.raises(ValueError, match="preservation mode is invalid"):
        route_ineligibility(
            strategy=COMPOSITE_ONLY,
            supports_pixel_exact=True,
            preservation_mode="exact",
            global_edit=False,
            editor_placed=False,
            mask_free=False,
            editor_placed_only=False,
        )


@pytest.mark.parametrize("kind", ["visible", "global"])
@pytest.mark.parametrize("strategy_name", [NATIVE_ONLY, COMPOSITE_ONLY])
def test_support_stage_refusal_follows_the_shared_eligibility_rule(
    kind: str, strategy_name: PreservationStrategyName
) -> None:
    """The SUPPORT preflight refuses exactly the combinations the chain skips."""

    sam = SamExecutor((_mask((2, 2, 6, 6)),))
    pixel_exact_request = _request(kind, capabilities=_capabilities())
    if kind != "global":
        pixel_exact_request = _approved(pixel_exact_request, sam)
    pixel_exact_request = _pixel_exact(pixel_exact_request)
    strategy = NATIVE_ONLY_PRESERVATION if strategy_name == NATIVE_ONLY else _strategy()

    work = assemble_correction_pipeline_input(
        pixel_exact_request,
        sam_executor=sam,
        preservation_strategy=strategy,
        host_contact_base_fraction=1.0,
    )

    expected_refused = route_ineligibility(
        strategy=strategy_name,
        supports_pixel_exact=False,
        preservation_mode="pixel_exact",
        global_edit=kind == "global",
        editor_placed=False,
        mask_free=False,
        editor_placed_only=False,
    )
    if expected_refused is None:
        assert work.support_status is SupportStatus.READY and work.edit_request is not None
    else:
        assert work.support_status is SupportStatus.UNSUPPORTED
        assert work.support_reason_code == expected_refused == PIXEL_EXACT_UNSUPPORTED
        assert work.edit_request is None


def test_route_capability_carries_the_advertised_pixel_exact_fact() -> None:
    order = (QWEN, FLUX, SDXL)
    callbacks = {
        service_id: replace(item, supports_pixel_exact=service_id == FLUX)
        for service_id, item in _callbacks(order).items()
    }
    routes = candidate_routes_from_runtime(_qwen_first_resolved(), callbacks)
    assert [item.supports_pixel_exact for item in routes] == [False, True, False]
    with pytest.raises(TypeError, match="pixel-exact capability"):
        replace(routes[0], supports_pixel_exact=1)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="pixel-exact capability"):
        replace(callbacks[QWEN], supports_pixel_exact="yes")  # type: ignore[arg-type]


def _unused_route(
    service_id: str,
    calls: list[str],
    *,
    strategy: PreservationStrategyName,
    certified: bool = False,
    result: Any = None,
    capability_id: str | None = None,
):  # type: ignore[no-untyped-def]
    """A route whose editor call is recorded; an unscripted call is a test failure."""

    def execute(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        if result is None:
            raise AssertionError(f"route {service_id} was called")
        return result

    return replace(
        route(service_id, execute, lambda: None),
        preservation_strategy=strategy,
        supports_pixel_exact=certified,
        capability_id=capability_id or f"{service_id}-capability",
    )


def _skip_summaries(  # type: ignore[no-untyped-def]
    store,
    job_id: str,
) -> list[tuple[int, str, dict[str, Any]]]:
    return [
        (item.ordinal, item.service_id, _stored_summary(store, item))
        for item in sorted(store.candidates_for_job(job_id), key=lambda value: value.ordinal)
        if item.reason_codes == ("candidate_route_unsupported",)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("review_mode", "state", "reason"),
    [
        (
            CandidateReviewMode.ALWAYS_REVIEW,
            CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
            "candidate_review_required",
        ),
        (
            CandidateReviewMode.AUTOMATIC,
            CorrectionJobState.COMPLETED,
            "candidate_accepted_automatically",
        ),
    ],
)
async def test_pixel_exact_on_the_dev_chain_skips_native_routes_and_reaches_the_composite(
    project_tmp, review_mode: CandidateReviewMode, state: CorrectionJobState, reason: str
) -> None:
    from test_support_assembly import SOURCE as SUPPORT_SOURCE

    result = composite_result("pixel-exact-dev-chain")
    cap = result.replay_key.capability_id
    calls: list[str] = []
    qwen = _unused_route("qwen", calls, strategy=NATIVE_ONLY)
    flux = _unused_route("flux", calls, strategy=NATIVE_ONLY)
    sdxl = _unused_route("sdxl", calls, strategy=COMPOSITE_ONLY, result=result, capability_id=cap)
    store = job_store(project_tmp)
    # Only the first eligible route holds an authorization, as the operator registers it.
    job = queue_candidate(
        store,
        result.job_id,
        "sdxl",
        capability_id=cap,
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SUPPORT_SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(qwen, flux, sdxl),
        settings=settings("qwen", "flux", "sdxl", review_mode=review_mode),
    )
    assert coordinator.first_eligible_route_index(job.job_id, start=0) == 2
    coordinator.require_current_route_authorization(
        job.job_id,
        candidate_index=0,
        service_id="sdxl",
        capability_id=cap,
        authorization_id=f"auth-{job.job_id}-sdxl",
    )
    with pytest.raises(CandidateCoordinatorError, match="current candidate route"):
        coordinator.require_current_route_authorization(
            job.job_id,
            candidate_index=0,
            service_id="qwen",
            capability_id="qwen-capability",
            authorization_id=f"auth-{job.job_id}-qwen",
        )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["sdxl"]
    assert (outcome.state, outcome.reason_code) == (state, reason)
    skips = _skip_summaries(store, job.job_id)
    assert [(ordinal, service) for ordinal, service, _ in skips] == [(0, "qwen"), (1, "flux")]
    for _, _, summary in skips:
        assert summary["editor_logical_calls"] == 0 and summary["editor_transport_attempts"] == 0
        assert summary["status"] == "unsupported"
        assert summary["route_ineligibility"] == {
            "refusal": "pixel_exact_unsupported",
            "preservation_mode": "pixel_exact",
            "global_edit": False,
            "preservation_strategy": NATIVE,
            "supports_pixel_exact": False,
        }
    delivered = [item for item in store.candidates_for_job(job.job_id) if item.ordinal == 2]
    assert [item.service_id for item in delivered] == ["sdxl"]


@pytest.mark.asyncio
async def test_a_job_without_a_durable_mode_takes_the_mode_from_its_stored_plan(
    project_tmp,
) -> None:
    def payload(service_id: str) -> bytes:
        value = json.loads(_authorization_payload(service_id))
        value["support_request"]["policy"] = {"preservation_mode": "pixel_exact"}
        return json.dumps(value).encode()

    calls: list[str] = []
    qwen = _unused_route("qwen", calls, strategy=NATIVE_ONLY)
    sdxl = _unused_route("sdxl", calls, strategy=COMPOSITE_ONLY)
    store = job_store(project_tmp)
    job = queue_candidate(store, "legacy-job-mode", "sdxl", authorization_payload=payload)
    assert job.effective_preservation_mode is None
    coordinator = CandidateCoordinator(
        store=store, routes=(qwen, sdxl), settings=settings("qwen", "sdxl")
    )
    assert coordinator.first_eligible_route_index(job.job_id, start=0) == 1
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    # The native route is skipped on the stored mode; only the composite route is called.
    assert calls == ["sdxl"]
    ((ordinal, service, summary),) = _skip_summaries(store, job.job_id)
    assert (ordinal, service) == (0, "qwen")
    assert summary["route_ineligibility"]["preservation_mode"] == "pixel_exact"


@pytest.mark.asyncio
async def test_a_semantic_request_never_skips_an_eligible_native_route(project_tmp) -> None:
    calls: list[str] = []
    qwen = _unused_route("qwen", calls, strategy=NATIVE_ONLY, result=passed_result("semantic-job"))
    flux = _unused_route("flux", calls, strategy=NATIVE_ONLY)
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "semantic-job",
        "qwen",
        effective_preservation_mode="semantic",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(qwen, flux), settings=settings("qwen", "flux")
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["qwen"]
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert _skip_summaries(store, job.job_id) == []


@pytest.mark.asyncio
async def test_global_pixel_exact_edit_skips_a_composite_route_for_a_certified_native_one(
    project_tmp,
) -> None:
    calls: list[str] = []
    sdxl = _unused_route("sdxl", calls, strategy=COMPOSITE_ONLY)
    flux = _unused_route(
        "flux",
        calls,
        strategy=NATIVE_ONLY,
        certified=True,
        result=passed_result("global-pixel-exact"),
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "global-pixel-exact",
        "flux",
        authorization_payload=_authorization_payload("flux", region_kind="global"),
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(sdxl, flux), settings=settings("sdxl", "flux")
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["flux"]
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    skips = _skip_summaries(store, job.job_id)
    assert [(ordinal, service) for ordinal, service, _ in skips] == [(0, "sdxl")]
    detail = skips[0][2]["route_ineligibility"]
    assert detail["global_edit"] is True and detail["preservation_strategy"] == COMPOSITE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "review_mode", [CandidateReviewMode.ALWAYS_REVIEW, CandidateReviewMode.AUTOMATIC]
)
@pytest.mark.parametrize("authorized", [False, True])
@pytest.mark.parametrize("global_edit", [False, True])
async def test_a_chain_with_no_eligible_route_ends_unsupported_and_never_parks(
    project_tmp, review_mode: CandidateReviewMode, authorized: bool, global_edit: bool
) -> None:
    calls: list[str] = []
    # Native routes fail pixel_exact; the composite route fails it only for a global edit,
    # so the local-edit chain uses native routes alone and the global chain adds the composite.
    routes = [
        _unused_route("qwen", calls, strategy=NATIVE_ONLY),
        _unused_route("flux", calls, strategy=NATIVE_ONLY),
    ]
    if global_edit:
        routes.append(_unused_route("sdxl", calls, strategy=COMPOSITE_ONLY))
    ids = tuple(item.service_id for item in routes)
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "no-eligible-route",
        *(ids if authorized else ()),
        authorization_payload=lambda service_id: _authorization_payload(
            service_id, region_kind="global" if global_edit else "existing"
        ),
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=tuple(routes), settings=settings(*ids, review_mode=review_mode)
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == []
    assert outcome.state is CorrectionJobState.FAILED
    assert outcome.reason_code == "candidate_route_unsupported"
    assert not outcome.state.is_review_pause
    skips = _skip_summaries(store, job.job_id)
    assert [service for _, service, _ in skips] == list(ids)
    assert all(
        summary["route_ineligibility"]["global_edit"] is global_edit for _, _, summary in skips
    )


@pytest.mark.asyncio
async def test_ineligible_routes_after_a_rejected_candidate_still_exhaust_to_review(
    project_tmp,
) -> None:
    # A real candidate was judged and rejected, so exhaustion is a quality outcome and keeps
    # the established review rest; it is not reported as an unsupported job.
    calls: list[str] = []
    qwen = _unused_route(
        "qwen",
        calls,
        strategy=NATIVE_ONLY,
        certified=True,
        result=technical_failure("rejected-then-ineligible", "qwen-capability"),
    )
    flux = _unused_route("flux", calls, strategy=NATIVE_ONLY)
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "rejected-then-ineligible",
        "qwen",
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(qwen, flux), settings=settings("qwen", "flux")
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["qwen"]
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_routes_exhausted"


@pytest.mark.asyncio
async def test_unreadable_plan_facts_never_skip_and_the_backstop_advances_on_the_refusal(
    project_tmp,
) -> None:
    native_binding, native_editor, _ = _compose_native("report", pixel_exact=True)
    refusal = native_binding.runner(native_binding.work)
    assert refusal.status is PipelineStatus.UNSUPPORTED and native_editor.calls == 0
    calls: list[str] = []

    def composite_execute(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        return refusal.model_copy(
            update={
                "job_id": ctx.job_id,
                "replay_key": refusal.replay_key.model_copy(update={"job_id": ctx.job_id}),
            }
        )

    sdxl = replace(composite_route(composite_execute), capability_id="sdxl-capability")
    flux = _unused_route(
        "flux", calls, strategy=NATIVE_ONLY, certified=True, result=passed_result("unreadable-plan")
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "unreadable-plan",
        "sdxl",
        "flux",
        authorization_payload=lambda service_id: b"not json " + service_id.encode(),
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(sdxl, flux), settings=settings("sdxl", "flux")
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    # The unknown global fact cannot skip the composite route; its editor-free refusal does
    # not stop the chain either.
    assert calls == ["sdxl", "flux"]
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    first = sorted(store.candidates_for_job(job.job_id), key=lambda item: item.ordinal)[0]
    assert (first.service_id, first.pipeline_status) == ("sdxl", "unsupported")
    assert first.reason_codes == ("pixel_exact_unsupported",)


@pytest.mark.asyncio
async def test_a_backstop_refusal_on_the_last_route_ends_unsupported(project_tmp) -> None:
    native_binding, _editor, _ = _compose_native("report", pixel_exact=True)
    refusal = native_binding.runner(native_binding.work)

    def composite_execute(ctx):  # type: ignore[no-untyped-def]
        return refusal.model_copy(
            update={
                "job_id": ctx.job_id,
                "replay_key": refusal.replay_key.model_copy(update={"job_id": ctx.job_id}),
            }
        )

    sdxl = replace(composite_route(composite_execute), capability_id="sdxl-capability")
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "backstop-last-route",
        "sdxl",
        authorization_payload=b"not json",
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(store=store, routes=(sdxl,), settings=settings("sdxl"))
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.FAILED
    assert outcome.reason_code == "candidate_route_unsupported"


@pytest.mark.asyncio
async def test_a_semantic_job_does_not_advance_on_a_pixel_exact_refusal(project_tmp) -> None:
    # The refusal code alone is not enough: the durable job mode must be pixel_exact.
    native_binding, _editor, _ = _compose_native("report", pixel_exact=True)
    refusal = native_binding.runner(native_binding.work)
    calls: list[str] = []

    def first(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        return refusal.model_copy(
            update={
                "job_id": ctx.job_id,
                "replay_key": refusal.replay_key.model_copy(update={"job_id": ctx.job_id}),
            }
        )

    flux = _unused_route("flux", calls, strategy=NATIVE_ONLY)
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "semantic-refusal",
        "qwen",
        "flux",
        effective_preservation_mode="semantic",
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("qwen", first, lambda: None), flux),
        settings=settings("qwen", "flux"),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["qwen"]
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_outcome_not_retry_safe"


@pytest.mark.asyncio
async def test_automatic_mode_never_completes_a_composite_route_on_a_native_labelled_result(
    project_tmp,
) -> None:
    # N1: the route's own strategy, not only the result label, demands composite evidence.
    result = passed_result("automatic-composite-route-native-result")
    assert result.preservation_strategy is PreservationStrategyName.NATIVE_ONLY
    assert result.composite is None
    selected = composite_route(lambda ctx: passed_result(ctx.job_id))
    store = job_store(project_tmp)
    job = queue_candidate(store, result.job_id, "sdxl", capability_id=selected.capability_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is not CorrectionJobState.COMPLETED
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND


# ---------------------------------------------------------------------------
# Operator side: the authorized route is the coordinator's first eligible route.
# ---------------------------------------------------------------------------


class _Capability:
    def __init__(self, certified: bool) -> None:
        self.supports_pixel_exact = certified


def _awaiting_plan_review(store, job_id: str):  # type: ignore[no-untyped-def]
    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=hashlib.sha256(job_id.encode()).hexdigest(),
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
        deadline_at=datetime.now(UTC) + timedelta(minutes=2),
    )[0]
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
    ):
        job = store.transition(job_id, state, expected_etag=job.etag)
    return job


def test_operator_authorizes_only_the_first_eligible_route(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads: list[str] = []

    def capability(_resolved: object, service_id: str) -> _Capability:
        reads.append(service_id)
        return _Capability(False)

    monkeypatch.setattr(operator_module, "_load_route_capabilities", capability)
    resolved = _qwen_first_resolved()
    composition = SimpleNamespace(runtime=SimpleNamespace(store=job_store(project_tmp)))

    def check(service: str, *, mode: str, global_edit: bool = False, start: int = 0) -> None:
        operator_module._require_first_eligible_route(
            composition,  # type: ignore[arg-type]
            resolved,
            job=None,
            service_id=service,
            candidate_index=start,
            placement=False,
            preservation_mode=mode,
            global_edit=global_edit,
        )

    # pixel_exact on the dev chain: both native routes are ineligible, SDXL is first.
    check(SDXL, mode="pixel_exact")
    for earlier in (QWEN, FLUX):
        with pytest.raises(OperatorReviewError, match="not the first eligible route"):
            check(earlier, mode="pixel_exact")
    check(SDXL, mode="pixel_exact", start=1)
    # The cursor decides where the search starts: a route before it is never first.
    check(FLUX, mode="semantic", start=1)
    with pytest.raises(OperatorReviewError, match="not the first eligible route"):
        check(QWEN, mode="semantic", start=1)
    # A semantic request authorizes the first route and reads no capability at all.
    reads.clear()
    check(QWEN, mode="semantic")
    with pytest.raises(OperatorReviewError, match="not the first eligible route"):
        check(SDXL, mode="semantic")
    assert reads == []
    # A global edit makes the composite route ineligible too: nothing can serve it.
    with pytest.raises(OperatorReviewError, match="no configured route can serve"):
        check(SDXL, mode="pixel_exact", global_edit=True)


def test_operator_with_no_eligible_route_ends_the_job_unsupported(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        operator_module, "_load_route_capabilities", lambda _resolved, _sid: _Capability(False)
    )
    store = job_store(project_tmp)
    job = _awaiting_plan_review(store, "operator-no-route")
    composition = SimpleNamespace(runtime=SimpleNamespace(store=store))
    with pytest.raises(OperatorReviewError, match="no configured route can serve"):
        operator_module._require_first_eligible_route(
            composition,  # type: ignore[arg-type]
            _base_resolved(),
            job=job,
            service_id=SDXL,
            candidate_index=0,
            placement=False,
            preservation_mode="pixel_exact",
            global_edit=True,
        )
    ended = store.get_job(job.job_id)
    assert ended is not None
    assert (ended.state, ended.reason_code) == (
        CorrectionJobState.FAILED,
        "candidate_route_unsupported",
    )


def test_operator_route_window_for_a_placement_child_is_the_first_route_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        operator_module, "_load_route_capabilities", lambda _resolved, _sid: _Capability(False)
    )
    assert operator_module._route_window(_qwen_first_resolved(), placement=False) == (
        QWEN,
        FLUX,
        SDXL,
    )
    assert operator_module._route_window(_qwen_first_resolved(), placement=True) == (QWEN,)
    # A route beyond the placement window is never authorized, whatever its eligibility.
    with pytest.raises(OperatorReviewError, match="no configured route can serve"):
        operator_module._require_first_eligible_route(
            SimpleNamespace(runtime=SimpleNamespace(store=None)),  # type: ignore[arg-type]
            _qwen_first_resolved(),
            job=None,
            service_id=SDXL,
            candidate_index=0,
            placement=True,
            preservation_mode="pixel_exact",
            global_edit=False,
        )


@given(
    chain=st.lists(st.sampled_from(ROUTES), min_size=1, max_size=3, unique=True),
    strategies=st.fixed_dictionaries(
        {item: st.sampled_from([NATIVE, COMPOSITE]) for item in ROUTES}
    ),
    certified=st.fixed_dictionaries({item: st.booleans() for item in ROUTES}),
    mode=st.sampled_from(["semantic", "pixel_exact"]),
    global_edit=st.booleans(),
)
@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_property_operator_route_equals_the_coordinator_first_eligible_route(
    project_tmp,
    chain: list[str],
    strategies: dict[str, str],
    certified: dict[str, bool],
    mode: str,
    global_edit: bool,
) -> None:
    payload = _payload()
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = tuple(chain)
    for service_id, strategy in strategies.items():
        payload["correction"]["preservation"][service_id] = dict(ENTRIES[strategy])
    resolved = _resolved(_validated(payload))
    expected = next(
        (
            index
            for index, service_id in enumerate(chain)
            if _oracle_eligible(strategies[service_id], certified[service_id], mode, global_edit)
        ),
        None,
    )
    # Operator: capabilities are read through the same helper the authorization path uses.
    operator_choice = operator_module._first_eligible_service_id(
        resolved,
        candidate_index=0,
        placement=False,
        preservation_mode=mode,
        global_edit=global_edit,
        supports_pixel_exact=lambda service_id: certified[service_id],
    )
    assert operator_choice == (None if expected is None else chain[expected])
    # Coordinator: real routes from the production binder, a real store and run.
    calls: list[str] = []
    callbacks = {
        service_id: CandidateRouteCallbacks(
            capability_id=f"{service_id}-capability",
            supports=lambda _job: True,
            execute=functools.partial(_recording_execute, calls),  # type: ignore[arg-type]
            cancel_and_cleanup=lambda _job: None,
            supports_pixel_exact=certified[service_id],
        )
        for service_id in chain
    }
    routes = candidate_routes_from_runtime(resolved, callbacks)
    store = _property_store(project_tmp)
    job_id = f"operator-agrees-{next(_COUNTER)}"
    job = queue_candidate(
        store,
        job_id,
        *chain,
        authorization_payload=lambda service_id: _authorization_payload(
            service_id, region_kind="global" if global_edit else "existing"
        ),
        effective_preservation_mode=mode,
        preservation_mode_source="request",
    )
    coordinator = CandidateCoordinator(store=store, routes=routes, settings=settings(*chain))
    assert coordinator.first_eligible_route_index(job_id, start=0) == expected
    outcome = asyncio.run(coordinator.run_until_pause(job_id, expected_etag=job.etag))
    # No ineligible route is ever called; only the first eligible one runs (it raises, so
    # the job rests in review and the chain stops there).
    assert calls == ([] if expected is None else [chain[expected]])
    if expected is None:
        assert outcome.state is CorrectionJobState.FAILED
        assert outcome.reason_code == "candidate_route_unsupported"
    else:
        assert outcome.state is not CorrectionJobState.FAILED


_COUNTER = itertools.count()
_STORES: dict[str, Any] = {}


def _property_store(project_tmp):  # type: ignore[no-untyped-def]
    key = str(project_tmp)
    if key not in _STORES:
        _STORES[key] = job_store(project_tmp)
    return _STORES[key]


def _recording_execute(calls: list[str], context):  # type: ignore[no-untyped-def]
    calls.append(context.service_id)
    raise RuntimeError("scripted editor outcome is unavailable")


# ---------------------------------------------------------------------------
# Drift failure paths in report mode (Gemini P3): never a clean pass, never a crash.
# ---------------------------------------------------------------------------


def _report_request(**changes: object):  # type: ignore[no-untyped-def]
    return request(**changes).model_copy(
        update={"outside_support_mode": "report"},  # type: ignore[arg-type]
    )


def test_report_mode_rejects_a_nan_threshold_before_any_measurement() -> None:
    payload = request(support=mask((0, 0, 1, 1))).model_dump()
    payload.update(outside_support_mode="report", max_outside_support_change_ratio=math.nan)
    with pytest.raises(ValidationError):
        TechnicalVerificationRequest.model_validate(payload)


def test_report_mode_with_a_zero_area_support_mask_fails_without_a_drift_record() -> None:
    report = verify_raw_candidate(_report_request(support=mask()))
    states = {item.check_id: item.status for item in report.checks}
    assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.FAILED
    assert report.outcome is TechnicalOutcome.FAILED
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.outside_support_changed_pixels is None
    assert report.pixel_metrics.outside_support_change_ratio is None


def test_report_mode_with_a_mismatched_mask_canvas_fails_without_a_drift_record() -> None:
    wrong = Image.new("L", (2, 2), 255)
    report = verify_raw_candidate(_report_request(support=encode_binary_mask(wrong)))
    states = {item.check_id: item.status for item in report.checks}
    assert states[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.FAILED
    assert report.outcome is TechnicalOutcome.FAILED
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.outside_support_changed_pixels is None


def test_report_mode_with_a_full_canvas_support_records_zero_drift() -> None:
    # No pixel lies outside the support, so zero drift is measured (not an unverifiable gap).
    report = verify_raw_candidate(_report_request(support=mask((0, 0, 4, 3))))
    assert report.outcome is TechnicalOutcome.PASSED
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.outside_support_changed_pixels == 0
    assert report.pixel_metrics.outside_support_change_ratio == 0.0
