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

import copy
import functools
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from test_candidate_coordinator import (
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
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStage, PipelineStatus
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.editor_contracts import MaskTransport
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    verify_raw_candidate,
)

ROOT = Path(__file__).resolve().parents[2]
NATIVE = "native_only"
COMPOSITE = "deterministic_composite"
QWEN = "qwen-image-images-edit"
FLUX = "flux2-klein-images-edit"
SDXL = "sdxl-images-edit"
ROUTES = (QWEN, FLUX, SDXL)

NATIVE_ENTRY: dict[str, object] = {
    "strategy": NATIVE,
    "inner_feather_px": None,
    "png_compress_level": None,
    "max_feather_pixel_passes": None,
    "candidate_color_metadata": None,
    "mask_dilation_px": 0,
    "max_resolution": None,
}
COMPOSITE_ENTRY: dict[str, object] = {
    "strategy": COMPOSITE,
    "inner_feather_px": 0,
    "png_compress_level": 6,
    "max_feather_pixel_passes": 1_073_741_824,
    "candidate_color_metadata": "untagged",
    "mask_dilation_px": 0,
    "max_resolution": None,
}
ENTRIES = {NATIVE: NATIVE_ENTRY, COMPOSITE: COMPOSITE_ENTRY}

# Tracked profile -> route -> (strategy, outside_support_mode) after R-024/R-172.
PROFILE_TABLE: dict[str, dict[str, tuple[str, str]]] = {
    "configs/dev.yaml": {
        QWEN: (NATIVE, "report"),
        FLUX: (NATIVE, "report"),
        SDXL: (COMPOSITE, "off"),
    },
    "configs/external-vllm-omni-flux2-klein.example.yaml": {
        "vllm-omni-flux2-klein": (NATIVE, "report"),
    },
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": {
        "vllm-omni-flux2-klein-9b": (NATIVE, "report"),
    },
}


@functools.cache
def _base_resolved() -> ResolvedRuntimeSettings:
    return load_runtime_settings("configs/dev.yaml", ROOT)


@functools.cache
def _base_dump() -> dict[str, Any]:
    return _base_resolved().settings.model_dump(mode="python")


def _payload() -> dict[str, Any]:
    return copy.deepcopy(_base_dump())


def _validated(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(payload)


def _resolved(settings_value: RuntimeSettings) -> ResolvedRuntimeSettings:
    return replace(_base_resolved(), settings=settings_value)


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


def test_dev_chain_mixes_strategies_in_the_configured_order() -> None:
    resolved = _base_resolved()
    correction = resolved.settings.correction
    assert correction is not None
    order = correction.candidate_policy.ordered_service_ids
    assert order == (QWEN, FLUX, SDXL)
    routes = candidate_routes_from_runtime(resolved, _callbacks(order))
    assert [(item.service_id, item.preservation_strategy) for item in routes] == [
        (QWEN, PreservationStrategyName.NATIVE_ONLY),
        (FLUX, PreservationStrategyName.NATIVE_ONLY),
        (SDXL, PreservationStrategyName.DETERMINISTIC_COMPOSITE),
    ]


@given(
    chain=st.lists(st.sampled_from(ROUTES), min_size=1, max_size=3, unique=True),
    strategies=st.fixed_dictionaries(
        {item: st.sampled_from([NATIVE, COMPOSITE]) for item in ROUTES}
    ),
)
@hypothesis_settings(max_examples=40)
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
@hypothesis_settings(max_examples=40)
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
@hypothesis_settings(max_examples=40)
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
    assert _route_strategies(resolved) == {QWEN: NATIVE, FLUX: COMPOSITE, SDXL: COMPOSITE}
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
    # A support-stage refusal is not a PREFLIGHT refusal, so the coordinator pauses on it
    # instead of advancing (fail-closed residual recorded in tasks/R3_NATIVE_ONLY_TASK.md).
    assert result.terminal_stage is PipelineStage.SUPPORT
    assert not _may_advance(result, route("flux", lambda _c: None, lambda: None))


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


@pytest.mark.asyncio
async def test_pixel_exact_request_pauses_at_a_native_route_instead_of_reaching_the_composite(
    project_tmp,
) -> None:
    native_binding, native_editor, _ = _compose_native("report", pixel_exact=True)
    native_result = native_binding.runner(native_binding.work)
    assert native_result.status is PipelineStatus.UNSUPPORTED and native_editor.calls == 0
    calls: list[str] = []

    def native_execute(ctx):  # type: ignore[no-untyped-def]
        calls.append(ctx.service_id)
        return native_result.model_copy(
            update={
                "job_id": ctx.job_id,
                "replay_key": native_result.replay_key.model_copy(update={"job_id": ctx.job_id}),
            }
        )

    native = route("flux", native_execute, lambda: None)
    composite = replace(
        composite_route(lambda ctx: calls.append(ctx.service_id)),
        capability_id="sdxl-capability",
    )
    store = job_store(project_tmp)
    job = queue_candidate(store, "mixed-pixel-exact", "flux", "sdxl")
    coordinator = CandidateCoordinator(
        store=store, routes=(native, composite), settings=settings("flux", "sdxl")
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    # Fail-closed: the composite route is not tried and nothing is completed or accepted.
    assert paused.state is CorrectionJobState.NEEDS_REVIEW
    assert paused.reason_code == "candidate_outcome_not_retry_safe"
    assert calls == ["flux"]
