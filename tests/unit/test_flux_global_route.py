"""R3-MASKFREE-ROUTES attempt 2 (decision 299c): the dev FLUX.2 mask-free (global-edit) route.

Requirements: R-193, R-194, R-195, R-235. The route is bound to the managed FLUX listener's
global projection (no mask, capacity one). It is orderable only as the primary of a
primary-only editor-placed chain once the listener serves the projection as ``qualified``,
serves only editor-placed ADD jobs (decision 300; per job kind in
test_capacity_one_per_job), and the route executor serializes its own calls through a
bounded client-side admission. Every other capacity-one ordering stays refused (decision
56). Committed profiles are read as written; overrides change a validated dump.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import (
    RuntimeSettings,
    binds_flux_global_projection,
    capacity_one_route_orderable,
    load_runtime_settings,
)
from image_correction.correction_production import (
    CorrectionProductionError,
    _openai_images_route_config,
)
from image_correction.openai_images_correction_route import (
    ImagesEditAdmissionTimeoutError,
    OpenAIImagesCorrectionRouteError,
    _TransportGate,
)

ROOT = Path(__file__).resolve().parents[2]
FLUX_NATIVE = "flux2-klein-images-edit"
FLUX_GLOBAL = "flux2-klein-global-images-edit"
QWEN_CAPACITY_ONE = "qwen-image-2048-images-edit"
LISTENER = "flux2-klein"


def dumped() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def listener_policy(payload: dict[str, Any]) -> dict[str, Any]:
    policy: dict[str, Any] = payload["editor"]["local_services"][LISTENER]["flux_global_edit"]
    return policy


def qualified_payload(mode: str = "qualified") -> dict[str, Any]:
    """The state after the GPU round: listener qualified, route production, ordered first."""

    payload = dumped()
    listener_policy(payload).update(
        mode=mode, evidence_path="runs/global.json", evidence_sha256="1" * 64
    )
    payload["editor"]["services"][FLUX_GLOBAL].update(
        evaluation_only=False, production_eligible=True
    )
    payload["editor"]["openai_images_routes"][FLUX_GLOBAL].update(
        production_qualification="live_endpoint",
        capability_evidence_path="./runs/global/images-edit-capability.json",
        capability_evidence_sha256="2" * 64,
    )
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = (FLUX_GLOBAL,)
    return payload


def route_binding(payload: dict[str, Any]) -> dict[str, Any]:
    binding: dict[str, Any] = payload["editor"]["openai_images_routes"][FLUX_GLOBAL]
    return binding


def test_the_dev_profile_binds_the_global_route_and_leaves_it_inert() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    images = settings.editor.openai_images_for_route(FLUX_GLOBAL)
    native = settings.editor.openai_images_for_route(FLUX_NATIVE)
    assert images is not None and native is not None
    listener = settings.editor.managed_listener_for(images)
    assert (images.mask_encoding, images.max_concurrent_requests) == ("none", 1)
    assert binds_flux_global_projection(images, listener)
    # The native-mask route is unchanged: it carries a mask and overlaps two requests.
    assert native.mask_encoding != "none" and native.max_concurrent_requests == 2
    assert not binds_flux_global_projection(native, settings.editor.managed_listener_for(native))
    # Unqualified: not ordered, not production, listener projection disabled.
    assert settings.correction is not None
    assert settings.correction.candidate_policy.route_chain == (FLUX_NATIVE,)
    assert not settings.editor.services[FLUX_GLOBAL].production_eligible
    assert images.production_qualification == "none"
    assert listener is not None and listener.flux_global_edit is not None
    assert listener.flux_global_edit.mode == "disabled"
    assert not settings.capacity_one_ordering_allowed(FLUX_GLOBAL)


@pytest.mark.parametrize(
    "change",
    [
        {"max_concurrent_requests": 2},
        {"extension_fields": ["seed", "strength"]},
        {"max_reference_images": 1},
    ],
)
def test_a_global_binding_claiming_more_than_the_projection_serves_fails(
    change: dict[str, Any],
) -> None:
    RuntimeSettings.model_validate(dumped())
    payload = dumped()
    route_binding(payload).update(change)
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_a_mask_free_binding_without_a_global_policy_fails() -> None:
    payload = dumped()
    payload["editor"]["local_services"][LISTENER]["flux_global_edit"] = None
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_a_binding_that_claims_a_mask_is_no_global_route() -> None:
    payload = dumped()
    native = payload["editor"]["openai_images_routes"][FLUX_NATIVE]
    route_binding(payload).update(mask_encoding=native["mask_encoding"], max_concurrent_requests=1)
    # A masked binding at capacity one is the native route claiming the wrong capacity.
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_the_qualified_global_primary_is_orderable_and_editor_placed() -> None:
    settings = RuntimeSettings.model_validate(qualified_payload())
    assert settings.capacity_one_ordering_allowed(FLUX_GLOBAL)
    assert settings.correction is not None and settings.correction.editor_placed_mode
    # Decision 56 still refuses every other capacity-one route, whichever the mode.
    assert not settings.capacity_one_ordering_allowed(QWEN_CAPACITY_ONE)
    assert not settings.capacity_one_ordering_allowed("not-a-route")


@pytest.mark.parametrize("mode", ["disabled", "qualification"])
def test_an_unqualified_listener_projection_keeps_the_route_unorderable(mode: str) -> None:
    payload = qualified_payload(mode)
    if mode == "disabled":
        listener_policy(payload).update(evidence_path=None, evidence_sha256=None)
    with pytest.raises(ValidationError, match="capacity-one"):
        RuntimeSettings.model_validate(payload)


def test_the_route_is_orderable_only_as_the_primary_of_a_primary_only_chain() -> None:
    # Decision 300 per job: mask routes after the primary serve every other job kind.
    for key in ("ordered_service_ids", "fallback_service_ids"):
        trailing = qualified_payload()
        trailing["correction"]["candidate_policy"][key] = (
            (FLUX_GLOBAL, FLUX_NATIVE) if key == "ordered_service_ids" else (FLUX_NATIVE,)
        )
        chain = RuntimeSettings.model_validate(trailing).correction
        assert chain is not None
        assert chain.candidate_policy.route_chain == (FLUX_GLOBAL, FLUX_NATIVE)
    boxes = qualified_payload()
    boxes["correction"]["review"]["automatic_add"].update(
        placement_mode_by_route={}, editor_placed=None
    )
    with pytest.raises(ValidationError, match="capacity-one"):
        RuntimeSettings.model_validate(boxes)
    behind = qualified_payload()
    behind["correction"]["candidate_policy"]["ordered_service_ids"] = (FLUX_NATIVE, FLUX_GLOBAL)
    with pytest.raises(ValidationError, match="capacity-one"):
        RuntimeSettings.model_validate(behind)
    replan = qualified_payload()
    replan["correction"]["candidate_policy"]["ordered_service_ids"] = (FLUX_GLOBAL, FLUX_NATIVE)
    replan["correction"]["review"]["automatic_add"]["placement_fallback"] = "replan"
    # The editor-placed rule refuses ``replan`` first; the capacity-one rule would too.
    with pytest.raises(ValidationError, match=r"replan requires boxes|capacity-one"):
        RuntimeSettings.model_validate(replan)


@pytest.mark.parametrize(
    ("chain", "fallback", "editor_placed", "projection", "orderable"),
    [
        (("a",), "primary_only", True, True, True),
        (("a", "b"), "primary_only", True, True, True),
        (("b", "a"), "primary_only", True, True, False),
        ((), "primary_only", True, True, False),
        (("a", "b"), "replan", True, True, False),
        (("a",), "primary_only", False, True, False),
        (("a",), "primary_only", True, False, False),
    ],
)
def test_the_ordering_predicate_admits_only_the_primary_of_a_primary_only_chain(
    chain: tuple[str, ...], fallback: str, editor_placed: bool, projection: bool, orderable: bool
) -> None:
    assert (
        capacity_one_route_orderable(
            route_id="a",
            route_chain=chain,
            placement_fallback=fallback,
            editor_placed=editor_placed,
            global_projection=projection,
        )
        is orderable
    )


def test_the_unqualified_route_refuses_by_name_and_never_falls_back_to_the_mask_route() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    with pytest.raises(CorrectionProductionError, match=FLUX_GLOBAL):
        _openai_images_route_config(resolved, FLUX_GLOBAL)


def test_the_client_admission_runs_one_call_at_a_time_and_bounds_the_wait() -> None:
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="capacity-one"):
        _TransportGate(1)
    gate = _TransportGate(1, allow_capacity_one=True)
    in_flight = 0
    peak = 0
    guard = threading.Lock()
    order: list[str] = []

    def job(name: str, hold: float) -> None:
        nonlocal in_flight, peak
        assert gate.acquire(deadline=time.monotonic() + 5, cancelled=lambda: False)
        with guard:
            in_flight += 1
            peak = max(peak, in_flight)
            order.append(name)
        time.sleep(hold)
        with guard:
            in_flight -= 1
        gate.release()

    first = threading.Thread(target=job, args=("first", 0.2))
    second = threading.Thread(target=job, args=("second", 0.0))
    first.start()
    time.sleep(0.05)
    second.start()
    first.join()
    second.join()
    assert peak == 1 and order == ["first", "second"]
    # A second job whose deadline expires while the first holds the route is refused.
    assert gate.acquire(deadline=time.monotonic() + 1, cancelled=lambda: False)
    started = time.monotonic()
    assert not gate.acquire(deadline=time.monotonic() + 0.1, cancelled=lambda: False)
    assert time.monotonic() - started < 1
    assert not gate.acquire(deadline=time.monotonic() + 5, cancelled=lambda: True)
    gate.release()


def test_the_admission_timeout_is_typed_and_names_the_route_and_capacity() -> None:
    error = ImagesEditAdmissionTimeoutError(route_id=FLUX_GLOBAL, capacity=1)
    assert isinstance(error, TimeoutError)
    assert error.reason == "images_edit_route_admission_timeout"
    assert (error.route_id, error.capacity) == (FLUX_GLOBAL, 1)
    assert FLUX_GLOBAL in str(error) and "capacity 1" in str(error)
