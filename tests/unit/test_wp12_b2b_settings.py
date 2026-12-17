"""Profile override and failure tests of R2 WP12-B2b decisions 54, 55 and 56.

Evidence class: ``unit``. Each test edits a copy of a tracked profile's raw YAML and
validates it with the production schema; no evidence file, model or service is used.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import FLUX_REFERENCE_MAX_PIXELS, RuntimeSettings

ROOT = Path(__file__).resolve().parents[2]
R1_PRIVATE = "configs/r1-private-flux-evaluation.example.yaml"
DEV = "configs/dev.yaml"
VLLM_OMNI = (
    "configs/external-vllm-omni-flux2-klein.example.yaml",
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml",
)
FLUX_ROUTE = "flux2-klein-images-edit"
CAPACITY_LISTENER = "qwen-image-2048"
CAPACITY_ROUTE = "qwen-image-2048-images-edit"


def _raw(profile: str) -> dict[str, Any]:
    with (ROOT / profile).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    assert isinstance(payload, dict)
    return payload


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(payload))


def _refused(payload: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _validate(payload)


def _r1_route(payload: dict[str, Any]) -> dict[str, Any]:
    route = payload["editor"]["openai_images_routes"][FLUX_ROUTE]
    assert isinstance(route, dict)
    return route


def test_r1_private_reference_route_declares_the_projection_cap_and_window() -> None:
    settings = _validate(_raw(R1_PRIVATE))
    route = settings.editor.openai_images_routes[FLUX_ROUTE]
    assert route.prompt_projection == "flux_reference_compact_v2"
    assert route.reference_max_pixels == FLUX_REFERENCE_MAX_PIXELS == 1_048_576
    assert route.max_reference_images == 3
    assert settings.editor.local_services["flux2-klein"].batch_window_milliseconds == 100


@pytest.mark.parametrize("cap", [256, 262_144, 1_048_576])
def test_r1_private_reference_cap_accepts_a_non_default_value(cap: int) -> None:
    payload = _raw(R1_PRIVATE)
    _r1_route(payload)["reference_max_pixels"] = cap
    route = _validate(payload).editor.openai_images_routes[FLUX_ROUTE]
    assert route.reference_max_pixels == cap


@pytest.mark.parametrize(
    ("value", "message"),
    [
        # The route's source size multiple is 16, so one multiple squared is 256.
        (255, "outside its supported range"),
        (1_048_577, "outside its supported range"),
        ("262144", "valid integer"),
        (262_144.0, "valid integer"),
        (True, "valid integer"),
    ],
)
def test_r1_private_reference_cap_refuses_an_invalid_value(value: Any, message: str) -> None:
    payload = _raw(R1_PRIVATE)
    _r1_route(payload)["reference_max_pixels"] = value
    _refused(payload, message)


@pytest.mark.parametrize(
    "key", ["reference_max_pixels", "prompt_projection", "reference_size_policy"]
)
def test_a_flux_reference_route_must_declare_projection_and_cap(key: str) -> None:
    payload = _raw(R1_PRIVATE)
    del _r1_route(payload)[key]
    _refused(
        payload,
        "must declare prompt_projection, reference_max_pixels and reference_size_policy explicitly",
    )


def test_a_flux_reference_route_refuses_the_v06_projection() -> None:
    payload = _raw(R1_PRIVATE)
    _r1_route(payload)["prompt_projection"] = "edit_instruction_v06"
    _refused(payload, "prompt projection does not fit the model family")
    # R3-A1: the retired v1 projection is no longer a selectable route projection (the registry
    # row marks it listener-only).
    _r1_route(payload)["prompt_projection"] = "flux_reference_compact_v1"
    _refused(payload, "this prompt projection is valid only on a listener")
    # WP12-B2c QA P3-3: a FLUX.2 Klein reference route is never uncapped, so an explicit
    # null cap (with its null raw ceiling) is refused too.
    _r1_route(payload)["prompt_projection"] = "flux_reference_compact_v2"
    _r1_route(payload)["reference_max_pixels"] = None
    _r1_route(payload)["max_raw_reference_pixels"] = None
    _refused(payload, "requires a reference_max_pixels cap")


@pytest.mark.parametrize("profile", VLLM_OMNI)
def test_vllm_omni_examples_declare_the_compact_projection_and_cap(profile: str) -> None:
    payload = _raw(profile)
    images = _validate(payload).editor.openai_images
    assert images is not None
    assert images.prompt_projection == "flux_reference_compact_v2"
    assert images.reference_max_pixels == 1_048_576 == images.max_input_pixels
    payload["editor"]["openai_images"]["prompt_projection"] = "edit_instruction_v06"
    _refused(payload, "prompt projection does not fit the model family")
    payload["editor"]["openai_images"]["prompt_projection"] = "flux_reference_compact_v2"
    # The source size multiple is 32 here, so 1024 is one multiple squared.
    payload["editor"]["openai_images"]["reference_max_pixels"] = 1_023
    _refused(payload, "outside its supported range")
    payload["editor"]["openai_images"]["reference_max_pixels"] = 1_024
    overridden = _validate(payload).editor.openai_images
    assert overridden is not None and overridden.reference_max_pixels == 1_024


@pytest.mark.parametrize(
    ("route_id", "changes", "message"),
    [
        # The dev FLUX route sends no references.
        (
            FLUX_ROUTE,
            {"prompt_projection": "flux_reference_compact_v2"},
            "valid only on a route that sends references",
        ),
        (FLUX_ROUTE, {"reference_max_pixels": 262_144}, "applies only to a FLUX.2 Klein route"),
        ("sdxl-images-edit", {"reference_max_pixels": 262_144}, "applies only to a FLUX.2"),
        (
            "qwen-image-images-edit",
            {"reference_max_pixels": 262_144},
            "unsupported for qwen-image-2.1",
        ),
        # The generic family rule refuses a projection owned by another model family.
        (
            "qwen-image-images-edit",
            {"prompt_projection": "flux_reference_compact_v2"},
            "prompt projection does not fit the model family",
        ),
    ],
)
def test_projection_and_cap_are_refused_where_they_do_not_apply(
    route_id: str, changes: dict[str, Any], message: str
) -> None:
    payload = _raw(DEV)
    payload["editor"]["openai_images_routes"][route_id].update(changes)
    _refused(payload, message)


def test_dev_capacity_one_listener_and_route_load() -> None:
    settings = _validate(_raw(DEV))
    local = settings.editor.local_services[CAPACITY_LISTENER]
    assert local.concurrency_mode == "capacity_one"
    assert (
        local.max_concurrent_requests,
        local.max_batch_size,
        local.max_queue_depth,
        local.batch_window_milliseconds,
    ) == (1, 1, 1, 0)
    assert (local.source_max_side, local.source_max_pixels) == (2048, 4_194_304)
    assert local.service is not None and local.service.concurrency_evidence_path is None
    route = settings.editor.openai_images_routes[CAPACITY_ROUTE]
    assert route.max_concurrent_requests == 1 and route.reference_max_pixels is None
    assert CAPACITY_LISTENER not in settings.editor.services
    # The micro-batch Qwen listener keeps its 1536x1024 two-request batch (WP8).
    micro = settings.editor.local_services["qwen-image"]
    assert micro.concurrency_mode == "micro_batch"
    assert (micro.max_concurrent_requests, micro.max_batch_size) == (2, 2)
    assert (micro.source_max_side, micro.source_max_pixels) == (1536, 1_572_864)
    assert CAPACITY_ROUTE not in settings.correction.candidate_policy.ordered_service_ids


def _capacity_listener(payload: dict[str, Any]) -> dict[str, Any]:
    local = payload["editor"]["local_services"][CAPACITY_LISTENER]
    assert isinstance(local, dict)
    return local


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"max_queue_depth": 2}, "a capacity-one editor must be"),
        ({"batch_window_milliseconds": 10}, "a capacity-one editor must be"),
        (
            {"reference_evaluation_enabled": True, "reference_hard_limit": 1},
            "a capacity-one editor must be",
        ),
        ({"max_batch_size": 2}, "batch size cannot exceed concurrency"),
        ({"concurrency_mode": "micro_batch"}, "micro-batch editor needs a queue, batch"),
        ({"concurrency_mode": "single"}, "concurrency_mode"),
    ],
)
def test_capacity_one_listener_refuses_other_shapes(changes: dict[str, Any], message: str) -> None:
    payload = _raw(DEV)
    _capacity_listener(payload).update(changes)
    _refused(payload, message)


def test_capacity_one_deadline_geometry_and_port_accept_non_default_values() -> None:
    """The measured 2048x2048 values are profile settings, not source defaults."""

    payload = _raw(DEV)
    listener = _capacity_listener(payload)
    route = payload["editor"]["openai_images_routes"][CAPACITY_ROUTE]
    listener["request_deadline_seconds"] = 600.0
    route["request_timeout_seconds"] = 780.0
    listener["source_max_side"] = 1536
    listener["source_max_pixels"] = 1_572_864
    listener["service"]["port"] = 8104
    listener["base_url"] = route["base_url"] = "http://127.0.0.1:8104/v1"
    settings = _validate(payload)
    local = settings.editor.local_services[CAPACITY_LISTENER]
    binding = settings.editor.openai_images_routes[CAPACITY_ROUTE]
    assert local.request_deadline_seconds == 600.0
    assert local.end_to_end_deadline_seconds == binding.request_timeout_seconds == 780.0
    assert (local.source_max_side, local.source_max_pixels) == (1536, 1_572_864)
    assert local.service is not None and local.service.port == 8104
    # The micro-batch listener keeps its own values.
    micro = settings.editor.local_services["qwen-image"]
    assert (micro.request_deadline_seconds, micro.source_max_side) == (900.0, 1536)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        # The deadline outgrows the route's 1,080 s transport timeout (900 + 180).
        ({"request_deadline_seconds": 1000.0}, "timeout undercuts its managed editor"),
        # Decision 315: no 3,600 s source bound; the transport relation refuses a long deadline.
        ({"request_deadline_seconds": 3500.0}, "timeout undercuts its managed editor"),
        ({"source_max_side": 8}, "source-canvas bounds are contradictory"),
    ],
)
def test_capacity_one_deadline_and_geometry_failures_are_refused(
    changes: dict[str, Any], message: str
) -> None:
    payload = _raw(DEV)
    _capacity_listener(payload).update(changes)
    _refused(payload, message)


def test_a_long_deadline_and_a_large_source_side_load_when_the_route_covers_them() -> None:
    # Decision 315: the deadline and the geometry are profile values without a source ceiling.
    payload = _raw(DEV)
    listener = _capacity_listener(payload)
    listener["request_deadline_seconds"] = 3500.0
    listener["source_max_side"] = 8208
    payload["editor"]["openai_images_routes"][CAPACITY_ROUTE]["request_timeout_seconds"] = 3800.0
    payload["scaling"]["drain_deadline_seconds"] = 3800
    local = _validate(payload).editor.local_services[CAPACITY_LISTENER]
    assert (local.request_deadline_seconds, local.source_max_side) == (3500.0, 8208)


def test_an_omitted_concurrency_mode_is_refused_and_the_profile_declares_micro_batch() -> None:
    # 8302df56 (2026-11-07) removed the source default "micro_batch": the listener declares it.
    payload = _raw(DEV)
    del _capacity_listener(payload)["concurrency_mode"]
    _refused(payload, "local editor profile must declare every setting explicitly")
    settings = _validate(_raw(DEV))
    assert settings.editor.local_services["flux2-klein"].concurrency_mode == "micro_batch"


def test_capacity_one_listener_binds_only_its_base_report() -> None:
    payload = _raw(DEV)
    service = _capacity_listener(payload)["service"]
    service["concurrency_evidence_path"] = "./runs/r2-wp12b2b/qwen-service/report.json"
    service["concurrency_evidence_sha256"] = "1" * 64
    _refused(payload, "binds its base report and no concurrency report")


def test_capacity_one_binding_and_listener_capacity_agree() -> None:
    payload = _raw(DEV)
    payload["editor"]["openai_images_routes"][CAPACITY_ROUTE]["max_concurrent_requests"] = 2
    _refused(payload, "binding capacity differs from its managed editor")
    micro = _raw(DEV)
    micro["editor"]["openai_images_routes"]["qwen-image-images-edit"]["max_concurrent_requests"] = 1
    _refused(micro, "binding capacity differs from its managed editor")


def test_capacity_one_listener_has_no_project_editor_route() -> None:
    payload = _raw(DEV)
    services = payload["editor"]["services"]
    services[CAPACITY_LISTENER] = copy.deepcopy(services["qwen-image"])
    _refused(payload, "has no project_editor_v1 route")


def test_candidate_policy_cannot_order_the_capacity_one_route() -> None:
    payload = _raw(DEV)
    correction = payload["correction"]
    correction["technical_verification"][CAPACITY_ROUTE] = copy.deepcopy(
        correction["technical_verification"]["qwen-image-images-edit"]
    )
    correction["preservation"][CAPACITY_ROUTE] = copy.deepcopy(
        correction["preservation"]["qwen-image-images-edit"]
    )
    correction["edit_batching"]["max_edits_per_request_by_route"][CAPACITY_ROUTE] = 5
    # Unordered, the extra per-route settings load.
    _validate(payload)
    correction["candidate_policy"]["ordered_service_ids"].append(CAPACITY_ROUTE)
    _refused(payload, "cannot order a capacity-one Images Edit route")
