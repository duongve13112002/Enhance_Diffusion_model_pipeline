"""R3-ADD-EDITOR-PLACED (decision 289a): route eligibility of an editor-placed ADD plan.

Requirements: R-193, R-218 (route-bound evidence). Pre-mortem rows 3.1 and 3.3: only a route
whose qualified capability sends no mask may run an editor-placed plan; the operator mint
and the coordinator call the same ``route_ineligibility`` (property test below). Capability
readers and editor callbacks are labelled doubles except where the committed dev profile's
qualified capability is read.
"""

from __future__ import annotations

import asyncio
import functools
import itertools
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from test_automatic_coordinator import automatic_settings
from test_candidate_coordinator import _authorization_payload, job_store, queue_candidate
from test_candidate_coordinator import settings as coordinator_settings

import image_correction.correction_review_operator as operator_module
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateRouteCallbacks,
    candidate_routes_from_runtime,
)
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_production import CorrectionProductionError
from image_correction.deterministic_composite import EDITOR_PLACED_ROUTE_MASK_BOUND
from tests.unit.test_editor_placed_plan import editor_placed

ROOT = Path(__file__).resolve().parents[2]
FLUX = "flux2-klein-images-edit"
QWEN = "qwen-image-images-edit"
SDXL = "sdxl-images-edit"


def resolved(chain: list[str], *, native: tuple[str, ...] = ()) -> ResolvedRuntimeSettings:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    payload: dict[str, Any] = editor_placed(base.settings.model_dump(mode="python"))
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = chain
    for service_id in native:
        # editor_placed refuses a composite route at config time; a third native route lets
        # the property test draw three-route chains.
        for section in ("preservation", "technical_verification"):
            payload["correction"][section][service_id] = dict(payload["correction"][section][FLUX])
    # Two routes fit the dev job budget with one round and one placement kind
    # (decisions 282b/282c; same adjustment as test_native_only_routes._payload).
    payload["execution"]["max_edit_rounds"] = 1
    payload["placement_planning"]["max_placements_per_audit"] = 1
    payload["correction"]["service"]["planning_timeout_seconds"] = 240.0
    return replace(base, settings=RuntimeSettings.model_validate(payload))


def first(
    settings: ResolvedRuntimeSettings, *, editor_placed: bool, mask_free: Any, index: int = 0
) -> str | None:
    # An editor-placed job holds no AUTOMATIC_PLACEMENT artifact, so the automatic mint
    # reads it as a non-placement job over the whole route chain.
    return operator_module._first_eligible_service_id(
        settings,
        candidate_index=index,
        placement=False,
        preservation_mode="semantic",
        global_edit=False,
        editor_placed=editor_placed,
        mask_free=mask_free,
    )


@pytest.mark.parametrize(
    ("free", "expected"),
    [
        ({FLUX: True, QWEN: True}, FLUX),
        ({FLUX: False, QWEN: True}, QWEN),
        ({FLUX: False, QWEN: False}, None),
    ],
)
def test_only_a_mask_free_route_serves_an_editor_placed_plan(
    free: dict[str, bool], expected: str | None
) -> None:
    settings = resolved([FLUX, QWEN])
    read: list[str] = []

    def mask_free(service_id: str) -> bool:
        read.append(service_id)
        return free[service_id]

    assert first(settings, editor_placed=True, mask_free=mask_free) == expected
    # A box plan never reads the mask transport: an unrelated route cannot block it.
    read.clear()
    assert first(settings, editor_placed=False, mask_free=mask_free) == FLUX
    assert read == []


def test_routes_before_the_cursor_are_never_read() -> None:
    settings = resolved([FLUX, QWEN])
    read: list[str] = []

    def mask_free(service_id: str) -> bool:
        read.append(service_id)
        return True

    assert first(settings, editor_placed=True, mask_free=mask_free, index=1) == QWEN
    assert read == [QWEN]


def test_the_dev_flux2_route_does_not_qualify() -> None:
    # Reported limitation: the dev FLUX.2 route declares `openai_alpha`, and its capability
    # sends a mask exactly when the encoding is not `none` (openai_images_editor binding),
    # so an editor-placed plan has no route there and ends G34.
    settings = resolved([FLUX])
    binding = settings.settings.editor.openai_images_for_route(FLUX)
    assert binding is not None and binding.mask_encoding == "openai_alpha"
    assert first(settings, editor_placed=True, mask_free=lambda sid: False) is None
    assert EDITOR_PLACED_ROUTE_MASK_BOUND == "editor_placed_route_mask_bound"


def test_the_default_reader_fails_closed_without_route_evidence() -> None:
    # The worktree holds no qualified capability evidence: the default reader raises
    # instead of treating the route as mask-free.
    settings = resolved([FLUX])
    with pytest.raises(CorrectionProductionError):
        first(settings, editor_placed=True, mask_free=None)


CHAIN_ROUTES = (QWEN, FLUX, SDXL)
_COUNTER = itertools.count()
_STORES: dict[str, Any] = {}


@functools.cache
def _cached_resolved(chain: tuple[str, ...]) -> ResolvedRuntimeSettings:
    return resolved(list(chain), native=(SDXL,))


def _recording_execute(calls: list[str], context: Any) -> Any:
    calls.append(context.service_id)
    raise RuntimeError("scripted editor outcome is unavailable")


@given(
    chain=st.lists(st.sampled_from(CHAIN_ROUTES), min_size=1, max_size=3, unique=True),
    free=st.fixed_dictionaries({item: st.booleans() for item in CHAIN_ROUTES}),
    start=st.integers(min_value=0, max_value=2),
    automatic=st.booleans(),
)
@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_property_operator_and_coordinator_pick_the_same_editor_placed_route(
    project_tmp: Path,
    chain: list[str],
    free: dict[str, bool],
    start: int,
    automatic: bool,
) -> None:
    """F1 (attempt 2): for any chain both sides pick the same route, or both refuse."""

    start = min(start, len(chain) - 1)
    settings_value = _cached_resolved(tuple(chain))
    # Independent oracle: the first mask-free route at or after the cursor.
    expected = next((i for i in range(start, len(chain)) if free[chain[i]]), None)
    operator_choice = first(
        settings_value, editor_placed=True, mask_free=lambda sid: free[sid], index=start
    )
    assert operator_choice == (None if expected is None else chain[expected])
    # Coordinator: routes from the production binder, a real store and run.
    calls: list[str] = []
    callbacks = {
        service_id: CandidateRouteCallbacks(
            capability_id=f"{service_id}-capability",
            supports=lambda _job: True,
            execute=functools.partial(_recording_execute, calls),
            cancel_and_cleanup=lambda _job: None,
            mask_free=free[service_id],
        )
        for service_id in chain
    }
    routes = candidate_routes_from_runtime(settings_value, callbacks)
    key = str(project_tmp)
    store = _STORES.setdefault(key, job_store(project_tmp))
    job_id = f"editor-placed-agrees-{next(_COUNTER)}"
    job = queue_candidate(
        store,
        job_id,
        *chain,
        authorization_payload=lambda service_id: _authorization_payload(
            service_id, "add", visibility="not_observed", region_kind="editor_placed"
        ),
        candidate_review_mode="automatic" if automatic else None,
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=routes,
        settings=automatic_settings(*chain) if automatic else coordinator_settings(*chain),
    )
    assert coordinator.first_eligible_route_index(job_id, start=start) == expected
    run_first = next((i for i in range(len(chain)) if free[chain[i]]), None)
    outcome = asyncio.run(coordinator.run_until_pause(job_id, expected_etag=job.etag))
    # No mask-bound route is ever called; the first mask-free one runs (it raises, so the
    # chain stops there).
    assert calls == ([] if run_first is None else [chain[run_first]])
    if run_first is None:
        assert outcome.state is CorrectionJobState.FAILED
        assert outcome.reason_code == (
            EDITOR_PLACED_ROUTE_MASK_BOUND if automatic else "candidate_route_unsupported"
        )
    else:
        assert outcome.reason_code not in {
            EDITOR_PLACED_ROUTE_MASK_BOUND,
            "candidate_route_unsupported",
        }
