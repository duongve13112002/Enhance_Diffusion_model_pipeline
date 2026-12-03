"""R3-MASKFREE-ROUTES attempt 3 (decision 300, review F1, F3, F4): capacity one is per job.

Requirements: R-193, R-195, R-050. The capacity-one FLUX.2 global route serves only the
editor-placed ADD job it was approved for. Every other job kind skips it with zero calls
(``capacity_one_route_editor_placed_only``) and keeps the next eligible mask route; the
route executor refuses such a plan or request again. Evidence class: ``mock_contract``.
The coordinator route stand-ins and stored authorization payloads, the executor's
registry, runtime, SAM and visual doubles and the loopback Images Edit mock are labelled
test doubles; no live editor, GPU, network or credential is used.
"""

from __future__ import annotations

import functools
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from prompt_token_fakes import counter_for
from pydantic import ValidationError
from test_automatic_coordinator import automatic_settings
from test_candidate_coordinator import (
    _authorization_payload,
    _with_job,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
)
from test_editor_placed_coordinator import add_authorization, editor_placed_result, skip_summaries
from test_flux_global_route import FLUX_GLOBAL, FLUX_NATIVE, qualified_payload
from test_openai_images_correction_route import (
    DUMMY_KEY,
    MODEL,
    ROUTE,
    Registry,
    build_executor,
    executor_with_listener_envelope,
    resolved_for,
)

import image_correction.openai_images_correction_route as route_module
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateCoordinatorError,
    CandidateExecutionContext,
    CandidateRouteCallbacks,
    candidate_routes_from_runtime,
)
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.correction_production import (
    _load_route_capabilities,
    _openai_images_route_config,
)
from image_correction.correction_review_operator import _first_eligible_service_id
from image_correction.deterministic_composite import (
    CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY,
    ROUTE_ELIGIBILITY_REFUSALS,
)
from image_correction.openai_images_correction_route import (
    CapacityOneRouteRefusalError,
    ImagesEditAdmissionTimeoutError,
    OpenAIImagesCorrectionRouteExecutor,
)
from tests.support.images_edit_mocks import VLLM_OMNI_FLUX2_KLEIN, running_mock

ROOT = Path(__file__).resolve().parents[2]
SDXL = "sdxl-images-edit"
GLOBAL_FIRST = (FLUX_GLOBAL, FLUX_NATIVE)


@functools.cache
def _base() -> Any:
    return load_runtime_settings("configs/dev.yaml", ROOT)


@functools.cache
def _validated(chain: tuple[str, ...], fallback: str) -> RuntimeSettings | None:
    payload = qualified_payload()
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = chain
    payload["correction"]["review"]["automatic_add"]["placement_fallback"] = fallback
    try:
        return RuntimeSettings.model_validate(payload)
    except ValidationError:
        return None


def resolved(chain: tuple[str, ...] = GLOBAL_FIRST, fallback: str = "primary_only") -> Any:
    validated = _validated(chain, fallback)
    assert validated is not None, chain
    return replace(_base(), settings=validated)


def test_the_capacity_one_route_is_an_editor_placed_only_fact_of_the_binding() -> None:
    settings_value = resolved().settings
    assert settings_value.correction is not None
    assert settings_value.correction.candidate_policy.route_chain == GLOBAL_FIRST
    assert settings_value.correction.editor_placed_mode
    assert settings_value.capacity_one_ordering_allowed(FLUX_GLOBAL)
    assert settings_value.route_serves_editor_placed_only(FLUX_GLOBAL)
    # The overlapping mask route and an unknown or unbound route serve every job kind.
    assert not settings_value.route_serves_editor_placed_only(FLUX_NATIVE)
    assert not settings_value.route_serves_editor_placed_only("not-a-route")
    assert CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY in ROUTE_ELIGIBILITY_REFUSALS


def test_the_production_route_binder_carries_the_fact_to_the_coordinator() -> None:
    callbacks = {
        service_id: CandidateRouteCallbacks(
            capability_id=f"capability-{service_id}",
            supports=lambda _job: True,
            execute=lambda _context: None,  # type: ignore[arg-type,return-value]
            cancel_and_cleanup=lambda _job: None,
            mask_free=service_id == FLUX_GLOBAL,
        )
        for service_id in GLOBAL_FIRST
    }
    routes = candidate_routes_from_runtime(resolved(), callbacks)
    assert [(item.service_id, item.editor_placed_only) for item in routes] == [
        (FLUX_GLOBAL, True),
        (FLUX_NATIVE, False),
    ]


# Operator view (automatic mint, reviewed authorization, resume and re-plan all call
# ``_first_eligible_service_id``): job facts per kind, read with the dev profile's real
# preservation entries and the configured capacity fact. Mask transport is a labelled
# double, because the real read needs captured capability evidence.
OPERATOR_KINDS = {
    "editor_placed_add": ({"editor_placed": True}, FLUX_GLOBAL),
    "automatic_local_edit": ({}, FLUX_NATIVE),
    "reviewed_local_edit": ({}, FLUX_NATIVE),
    "reviewed_global_edit": ({"global_edit": True}, FLUX_NATIVE),
    # An F4 child binds route 0 only: no mask route is open to it, so it is refused.
    "f4_placement_child": ({"placement": True}, None),
    # A re-planned box ADD (decision 287a) may run the whole chain: the mask route.
    "replanned_box_add": ({"placement": True, "replan": True}, FLUX_NATIVE),
}


@pytest.mark.parametrize("kind", sorted(OPERATOR_KINDS))
def test_the_operator_authorizes_only_an_editor_placed_add_on_the_capacity_one_route(
    kind: str,
) -> None:
    facts, expected = OPERATOR_KINDS[kind]
    arguments: dict[str, Any] = {
        "candidate_index": 0,
        "placement": False,
        "preservation_mode": "semantic",
        "global_edit": False,
        "mask_free": lambda sid: sid == FLUX_GLOBAL,
        **facts,
    }
    assert _first_eligible_service_id(resolved(), **arguments) == expected
    # Resume from the cursor past the global route: a non-ADD job keeps its mask route,
    # an editor-placed ADD never falls onto it.
    later = _first_eligible_service_id(resolved(), **{**arguments, "candidate_index": 1})
    assert later == (None if expected in (None, FLUX_GLOBAL) else FLUX_NATIVE)


# Coordinator view: a real ``CandidateCoordinator`` reading stored plans of each kind.
# (operation, region kind, visibility, review mode). Count removal is a REMOVE plan;
# the route predicate reads region kinds only, so it shares the remove row.
COORDINATOR_KINDS = {
    "automatic_remove_or_count_removal": ("remove", "existing", "visible", "automatic"),
    "automatic_replace": ("replace", "existing", "visible", "automatic"),
    "automatic_attribute": ("attribute", "existing", "visible", "automatic"),
    "automatic_global": ("global", "global", "visible", "automatic"),
    "automatic_box_add": ("add", "placement", "not_observed", "automatic"),
    "reviewed_replace": ("replace", "existing", "visible", None),
    "reviewed_global": ("global", "global", "visible", None),
}


def _coordinator(
    store: Any, chain: tuple[str, ...], calls: list[str], result: Any, *, automatic: bool
) -> CandidateCoordinator:
    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(ctx.service_id)
        return _with_job(result, ctx.job_id) if result is not None else passed_result(ctx.job_id)

    routes = []
    for name in chain:
        item = route(name, execute, lambda: None, mask_free=name == "global")
        routes.append(replace(item, editor_placed_only=name == "global"))
    return CandidateCoordinator(
        store=store,
        routes=tuple(routes),
        settings=automatic_settings(*chain) if automatic else settings(*chain),
    )


def _authorize(job_id: str, name: str) -> dict[str, Any]:
    return {
        "candidate_index": 0,
        "service_id": name,
        "capability_id": f"{name}-capability",
        "authorization_id": f"auth-{job_id}-{name}",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(COORDINATOR_KINDS))
async def test_every_other_job_kind_skips_the_capacity_one_route_for_its_mask_route(
    project_tmp: Path, kind: str
) -> None:
    operation, region_kind, visibility, review = COORDINATOR_KINDS[kind]
    store = job_store(project_tmp)
    job_id = f"c1-{kind.replace('_', '-')}"
    job = queue_candidate(
        store,
        job_id,
        "native",
        authorization_payload=lambda sid: _authorization_payload(
            sid, operation, visibility=visibility, region_kind=region_kind
        ),
        candidate_review_mode=review,
    )
    calls: list[str] = []
    coordinator = _coordinator(
        store, ("global", "native"), calls, None, automatic=review is not None
    )
    assert coordinator.first_eligible_route_index(job_id, start=0) == 1
    coordinator.require_current_route_authorization(job_id, **_authorize(job_id, "native"))
    with pytest.raises(CandidateCoordinatorError, match="current candidate route"):
        coordinator.require_current_route_authorization(job_id, **_authorize(job_id, "global"))

    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    # Never dispatched to, never serialized on the capacity-one route; the mask route runs.
    assert calls == ["native"]
    summaries = skip_summaries(store, job_id)
    assert sorted(summaries) == [0]
    summary = summaries[0]
    assert summary["editor_logical_calls"] == 0 == summary["editor_transport_attempts"]
    ineligibility = summary["route_ineligibility"]
    assert ineligibility["refusal"] == CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY
    assert (ineligibility["editor_placed"], ineligibility["editor_placed_only"]) == (False, True)
    assert ineligibility["global_edit"] is (region_kind == "global")


@pytest.mark.asyncio
async def test_the_editor_placed_add_runs_on_the_capacity_one_primary(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "c1-editor-placed",
        "global",
        authorization_payload=add_authorization,
        candidate_review_mode="automatic",
    )
    calls: list[str] = []
    coordinator = _coordinator(
        store, ("global", "native"), calls, editor_placed_result("visual"), automatic=True
    )
    assert coordinator.first_eligible_route_index(job.job_id, start=0) == 0
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["global"]
    assert skip_summaries(store, job.job_id) == {}
    # R-256 (pre-mortem flaw 2): the coordinator's default enforcement is qualified_route
    # and no route is bound, so the editor-placed count is not attested (G17).
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "placement_final_count_required"


@pytest.mark.asyncio
async def test_a_non_add_job_with_no_mask_route_is_refused_by_name(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "c1-alone", "global", candidate_review_mode="automatic")
    calls: list[str] = []
    coordinator = _coordinator(store, ("global",), calls, None, automatic=True)
    assert coordinator.first_eligible_route_index(job.job_id, start=0) is None
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == []
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_route_unsupported"
    refusal = skip_summaries(store, job.job_id)[0]["route_ineligibility"]["refusal"]
    assert refusal == CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY


# Review F3: a property over real configuration. Any ordering of the three dev routes,
# either placement fallback, and every job kind the operator distinguishes; the profile
# either fails validation or dispatches every kind to a route that may serve it.
JOB_KINDS = st.sampled_from(
    [
        {"editor_placed": True},
        {},
        {"global_edit": True},
        {"placement": True},
        {"preservation_mode": "pixel_exact"},
    ]
)
CHAINS = st.permutations([FLUX_GLOBAL, FLUX_NATIVE, SDXL]).flatmap(
    lambda routes: st.integers(1, 3).map(lambda size: tuple(routes[:size]))
)


@given(chain=CHAINS, fallback=st.sampled_from(["primary_only", "replan"]), job=JOB_KINDS)
def test_no_ordering_sends_a_job_to_a_route_that_may_not_serve_it(
    chain: tuple[str, ...], fallback: str, job: dict[str, Any]
) -> None:
    validated = _validated(chain, fallback)
    if FLUX_GLOBAL in chain and validated is not None:
        # Decision 300: orderable only as the primary of a primary-only chain.
        assert chain[0] == FLUX_GLOBAL and fallback == "primary_only"
    if chain[0] == FLUX_GLOBAL and fallback == "primary_only" and SDXL not in chain:
        # Liveness: the per-job rule makes a global-first chain with mask routes valid.
        assert validated is not None
    if validated is None:
        return
    arguments: dict[str, Any] = {
        "candidate_index": 0,
        "placement": False,
        "preservation_mode": "semantic",
        "global_edit": False,
        "editor_placed": False,
        "mask_free": lambda sid: sid == FLUX_GLOBAL,
        "supports_pixel_exact": lambda _sid: False,
        **job,
    }
    chosen = _first_eligible_service_id(replace(_base(), settings=validated), **arguments)
    if arguments["editor_placed"]:
        # Never a mask route (G34), and the approved route whenever it is the primary.
        assert chosen in (None, FLUX_GLOBAL)
        assert (chosen == FLUX_GLOBAL) is (chain[0] == FLUX_GLOBAL)
        return
    # Never the capacity-one route; the first mask route of the window serves the job.
    assert chosen != FLUX_GLOBAL
    # An F4 child keeps route 0 only (``replan`` is the caller's per-job fact, unset here).
    window = chain[:1] if arguments["placement"] else chain
    masked = [sid for sid in window if sid != FLUX_GLOBAL]
    if arguments["preservation_mode"] == "semantic" and not (
        arguments["global_edit"] and masked[:1] == [SDXL]
    ):
        assert chosen == (masked[0] if masked else None)


# Executor view: the real ``OpenAIImagesCorrectionRouteExecutor`` on the vLLM-Omni example
# route (capacity two). The editor-placed-only fact is the configured one, forced true
# through ``RuntimeSettings.route_serves_editor_placed_only`` for that route.
def _context(job_id: str, resolved_value: Any, capability_id: str, *, seconds: float) -> Any:
    now = time.monotonic()
    return CandidateExecutionContext(
        job_id=job_id,
        ordinal=0,
        service_id=ROUTE,
        capability_id=capability_id,
        authorization_id=f"auth-{job_id}-{ROUTE}",
        support_deadline_monotonic=now + seconds,
        deadline_monotonic=now + seconds,
        max_logical_calls=1,
        max_safe_transport_attempts=1,
        retry_ambiguous_outcomes=False,
        gpu_ids=resolved_value.settings.execution.gpu_ids,
        max_gpu_workers=resolved_value.settings.execution.max_gpu_workers,
        cancel_requested=lambda: False,
    )


def _editor_placed_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        RuntimeSettings, "route_serves_editor_placed_only", lambda _self, sid: sid == ROUTE
    )


def test_the_executor_refuses_a_non_add_plan_before_any_resource(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved_value = resolved_for(project_tmp, "http://127.0.0.1:9/v1")
    capabilities = _load_route_capabilities(resolved_value, ROUTE)
    config = _openai_images_route_config(resolved_value, ROUTE)
    registry = Registry(capabilities)

    def unexpected() -> Any:
        raise AssertionError("refused before the runtime and SAM are opened")

    kwargs: dict[str, Any] = {
        "resolved": resolved_value,
        "service_id": ROUTE,
        "capabilities": capabilities,
        "config": config,
        "registry": registry,
        "runtime_loader": unexpected,
        "technical_profile": technical_profiles_from_runtime(resolved_value)[ROUTE],
        "sam_client_factory": unexpected,
        "credential_provider": lambda: DUMMY_KEY,
        "prompt_token_counter": counter_for(config),
    }
    assert not OpenAIImagesCorrectionRouteExecutor(**kwargs)._editor_placed_only
    _editor_placed_only(monkeypatch)
    executor = executor_with_listener_envelope(monkeypatch, **kwargs)
    assert executor._editor_placed_only
    context = _context("c1-plan", resolved_value, capabilities.capability_id, seconds=10)
    # The registry double's plan is a reviewed relation edit, not an editor-placed ADD.
    with pytest.raises(CapacityOneRouteRefusalError, match=CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY):
        executor.execute(context)
    assert executor._calls == {}


def test_the_executor_refuses_a_request_without_editor_placed_regions(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Defence in depth: even past the plan check, a request whose regions are not
    # editor-placed never reaches transport on the capacity-one route.
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        _editor_placed_only(monkeypatch)
        monkeypatch.setattr(route_module, "_editor_placed_add_plan", lambda _plan: True)
        executor, _, _, capabilities = build_executor(project_tmp, mock, monkeypatch)
        assert executor._editor_placed_only
        context = _context("c1-request", executor._resolved, capabilities.capability_id, seconds=20)
        result = executor.execute(context)
        assert mock.requests == []
    assert result.status is PipelineStatus.FAILED
    assert "editor_error:" + CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY in result.reason_codes
    assert executor._calls == {}


def test_an_admission_timeout_is_typed_releases_nothing_it_did_not_hold_and_leaks_no_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review F4: drive the executor into its client-side admission deadline.
    raised: list[ImagesEditAdmissionTimeoutError] = []

    class RecordedTimeoutError(ImagesEditAdmissionTimeoutError):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            raised.append(self)

    monkeypatch.setattr(route_module, "ImagesEditAdmissionTimeoutError", RecordedTimeoutError)
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _, _, capabilities = build_executor(project_tmp, mock, monkeypatch)
        gate = executor._transport_slots
        capacity = executor._config.max_concurrent_requests
        # Other jobs hold every slot for the whole deadline.
        for _ in range(capacity):
            assert gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: False)
        context = _context(
            "c1-admission", executor._resolved, capabilities.capability_id, seconds=4
        )
        result = executor.execute(context)
        assert mock.requests == []
    assert [(item.route_id, item.capacity, item.reason) for item in raised] == [
        (ROUTE, capacity, "images_edit_route_admission_timeout")
    ]
    assert result.status is PipelineStatus.TIMED_OUT
    assert "editor_timed_out" in result.reason_codes
    assert executor._calls == {}
    # The waiter took no slot: the holders' releases empty the gate exactly.
    for _ in range(capacity):
        gate.release()
    assert gate._active == 0
    assert gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: False)
    gate.release()
