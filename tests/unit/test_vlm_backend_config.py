"""R3-SERVICE-RESOURCES S5: the attached-backend configuration (decision 315 audit rows).

Every new key has a non-default override test and a refusal test; every committed profile
declares the ``backend`` key; the resident/``none`` lifecycle pairing and its capability
refusals are covered here too.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ATTACHED_VLM_CAPABILITIES,
    VLM_CUDA_CAPABILITIES,
    RuntimeSettings,
    VisionParallelism,
    load_runtime_settings,
    load_service_settings,
)
from image_correction.host_service_set import validate_host_service_set
from image_correction.resource_admission import AdmissionError, admit_static, claim_from_resources
from image_correction.resource_settings import (
    ResourceLifecycle,
    ResourceSettings,
    check_capabilities,
)
from tests.support.tracked_configs import tracked_configs

EXAMPLES = {
    "vllm": "configs/services/vlm-attached-vllm.example.yaml",
    "sglang": "configs/services/vlm-attached-sglang.example.yaml",
}
KINDS = tuple(EXAMPLES)


def _payload(project_root: Path, kind: str = "vllm") -> dict[str, Any]:
    return copy.deepcopy(
        load_runtime_settings(EXAMPLES[kind], project_root).settings.model_dump(mode="python")
    )


def _refused(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        RuntimeSettings.model_validate(payload)


def _two_gpu(payload: dict[str, Any]) -> None:
    resources = payload["vision"]["resources"]
    resources["gpu_ids"] = [0, 1]
    resources["gpu_vram_budget_bytes"] = {0: 41_000_000_000, 1: 41_000_000_000}


@pytest.mark.parametrize("kind", KINDS)
def test_the_attached_examples_load_with_the_declared_identity(
    project_root: Path, kind: str
) -> None:
    vision = load_service_settings(EXAMPLES[kind], project_root, "vlm").settings.require_vision()
    assert vision.deployment_mode == "attached"
    assert vision.runtime == kind
    assert vision.backend is not None
    assert vision.replica_device_groups() == ((0,),)
    assert vision.gpu_sharing is not None and vision.gpu_sharing.mode == "dedicated"
    assert vision.service is not None and vision.service.max_concurrent_requests == 8


@pytest.mark.parametrize("kind", KINDS)
def test_the_attached_examples_are_admitted_as_resident_members_of_their_host(
    project_root: Path, kind: str
) -> None:
    resolved = load_service_settings(EXAMPLES[kind], project_root, "vlm")
    (claim,) = validate_host_service_set(resolved, "vlm")
    assert claim.gpu_ids == frozenset({0})
    assert claim.resources is not None
    assert claim.resources.lifecycle.unload == "resident"
    assert claim.resources.lifecycle.release_proof == "none"


def test_a_host_too_small_for_the_resident_claim_refuses_the_member(project_root: Path) -> None:
    resources = ResourceSettings.model_validate(_payload(project_root)["vision"]["resources"])
    claim = claim_from_resources("vlm", resources)
    assert claim is not None and claim.idle_residency == "model"
    with pytest.raises(AdmissionError):
        admit_static({0: 40_000_000_000}, [claim])
    assert 0 in admit_static({0: 45_000_000_000}, [claim])


def test_a_resident_member_keeps_its_gpu_to_itself(project_root: Path) -> None:
    resources = ResourceSettings.model_validate(_payload(project_root)["vision"]["resources"])
    claim = claim_from_resources("vlm", resources)
    assert claim is not None
    peer = claim_from_resources(
        "peer", resources.model_copy(update={"share": "time_shared", "cap": "allocator_fraction"})
    )
    assert peer is not None
    with pytest.raises(AdmissionError):
        admit_static({0: 80_000_000_000}, [claim, peer])


# ---- backend.parallelism ----


def test_parallelism_override_multiplies_to_the_declared_gpus(project_root: Path) -> None:
    payload = _payload(project_root)
    _two_gpu(payload)
    payload["vision"]["backend"]["parallelism"] = {"tensor": 2, "pipeline": 1, "data": 1}
    vision = RuntimeSettings.model_validate(payload).require_vision()
    assert vision.replica_device_groups() == ((0, 1),)
    payload["vision"]["backend"]["parallelism"] = {"tensor": 1, "pipeline": 1, "data": 2}
    assert RuntimeSettings.model_validate(payload).require_vision().backend is not None


def test_parallelism_data_raises_the_admitted_sequences(project_root: Path) -> None:
    payload = _payload(project_root)
    _two_gpu(payload)
    payload["vision"]["backend"]["parallelism"] = {"tensor": 1, "pipeline": 1, "data": 2}
    payload["vision"]["service"]["max_concurrent_requests"] = 16
    RuntimeSettings.model_validate(payload)
    payload["vision"]["service"]["max_concurrent_requests"] = 17
    _refused(payload, "admission exceeds the attached sequences")


@pytest.mark.parametrize(
    "parallelism",
    [
        {"tensor": 2, "pipeline": 1, "data": 1},
        {"tensor": 1, "pipeline": 2, "data": 1},
        {"tensor": 1, "pipeline": 1, "data": 2},
        {"tensor": 2, "pipeline": 2, "data": 1},
    ],
)
def test_parallelism_that_does_not_match_gpu_ids_is_refused_by_vision_parallelism(
    project_root: Path, parallelism: dict[str, int]
) -> None:
    """``tensor``, ``pipeline`` and ``data`` must multiply to the gpu_ids (VisionParallelism)."""

    payload = _payload(project_root)
    payload["vision"]["backend"]["parallelism"] = parallelism
    _refused(payload, "multiply to the number of gpu_ids")


@pytest.mark.parametrize("field", ["tensor", "pipeline", "data"])
@pytest.mark.parametrize("value", [0, -1, 1.5, "1", True, None])
def test_each_parallelism_degree_must_be_a_positive_integer(
    project_root: Path, field: str, value: object
) -> None:
    payload = _payload(project_root)
    payload["vision"]["backend"]["parallelism"][field] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_parallelism_is_required_and_has_no_hidden_default(project_root: Path) -> None:
    payload = _payload(project_root)
    del payload["vision"]["backend"]["parallelism"]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)
    assert VisionParallelism(tensor=2, pipeline=3, data=4).gpu_count == 24


# ---- backend.max_queue_requests ----


@pytest.mark.parametrize("limit", [None, 1, 4, 1024])
def test_queue_limit_override_is_accepted(project_root: Path, limit: int | None) -> None:
    payload = _payload(project_root)
    payload["vision"]["backend"]["max_queue_requests"] = limit
    backend = RuntimeSettings.model_validate(payload).require_vision().backend
    assert backend is not None and backend.max_queue_requests == limit


@pytest.mark.parametrize("limit", [0, -1, 1.5, "4", True])
def test_queue_limit_refuses_a_non_positive_or_non_integer_value(
    project_root: Path, limit: object
) -> None:
    payload = _payload(project_root)
    payload["vision"]["backend"]["max_queue_requests"] = limit
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_queue_limit_must_be_stated(project_root: Path) -> None:
    payload = _payload(project_root)
    del payload["vision"]["backend"]["max_queue_requests"]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


# ---- backend.image_limit_per_prompt ----


def test_image_limit_override_must_cover_the_gateway_image_count(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["vision"]["backend"]["image_limit_per_prompt"] = 80
    RuntimeSettings.model_validate(payload)
    payload["vision"]["service"]["max_images_per_request"] = 10
    payload["vision"]["backend"]["image_limit_per_prompt"] = 10
    RuntimeSettings.model_validate(payload)


def test_image_limit_below_the_gateway_image_count_is_refused_by_the_gateway_check(
    project_root: Path,
) -> None:
    """``image_limit_per_prompt`` is checked by ``VisionSettings._validate_attached_gateway``."""

    payload = _payload(project_root)
    payload["vision"]["backend"]["image_limit_per_prompt"] = 65
    _refused(payload, "image count exceeds the backend per-prompt image limit")


@pytest.mark.parametrize("limit", [0, -1, 1.5, "66", None, True])
def test_image_limit_refuses_a_non_positive_or_non_integer_value(
    project_root: Path, limit: object
) -> None:
    payload = _payload(project_root)
    payload["vision"]["backend"]["image_limit_per_prompt"] = limit
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


# ---- the backend block by deployment mode ----


def test_an_attached_profile_without_the_backend_block_is_refused(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["vision"]["backend"] = None
    _refused(payload, "requires the vision.backend block")
    del payload["vision"]["backend"]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "profile",
    ["configs/services/vlm.example.yaml", "configs/external-qwen.example.yaml"],
)
def test_a_managed_or_external_profile_may_not_declare_a_backend_block(
    project_root: Path, profile: str
) -> None:
    payload = copy.deepcopy(
        load_runtime_settings(profile, project_root).settings.model_dump(mode="python")
    )
    payload["vision"]["backend"] = {
        "parallelism": {"tensor": 1, "pipeline": 1, "data": 1},
        "max_queue_requests": None,
        "image_limit_per_prompt": 66,
    }
    _refused(payload, "declared only by an attached vision deployment")


def test_every_committed_profile_states_the_backend_key() -> None:
    root = Path(__file__).resolve().parents[2]
    checked = 0
    for path in tracked_configs(root, "*.yaml"):
        document = yaml.safe_load(path.read_text(encoding="utf8"))
        if not isinstance(document, dict) or not isinstance(document.get("vision"), dict):
            continue
        checked += 1
        vision = document["vision"]
        assert "backend" in vision, f"{path.name} does not state vision.backend"
        assert (vision["backend"] is not None) == (vision["deployment_mode"] == "attached"), (
            path.name
        )
    assert checked >= 20


# ---- the attached mode matrix ----


def _set(path: str, value: object) -> tuple[str, object]:
    return path, value


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ((_set("gguf_filename", "model.gguf"),), "cannot claim local artifacts"),
        ((_set("gguf_model_path", "./models/x.gguf"),), "cannot claim local artifacts"),
        ((_set("artifact_manifest_path", "./models/m.json"),), "cannot claim local artifacts"),
        (
            (_set("runtime_executable_path", "./models/llama-server"),),
            "cannot claim local artifacts",
        ),
        ((_set("allow_remote_endpoint", True),), "cannot use remote credentials"),
        ((_set("service_api_key_file", "./.secrets/x.key"),), "cannot use remote credentials"),
        (
            (_set("endpoints", [{"url": "http://10.0.0.5:8000/v1"}]),),
            "non-loopback base_url requires explicit authorization",
        ),
        (
            (_set("endpoints", [{"url": "https://127.0.0.1:8000/v1"}]),),
            "loopback HTTPS endpoint requires tls_ca_bundle_file",
        ),
        # S5 integration: a gateway (managed or attached) is one process, so one endpoint.
        (
            (
                _set(
                    "endpoints",
                    [{"url": "http://127.0.0.1:8000/v1"}, {"url": "http://127.0.0.1:8001/v1"}],
                ),
            ),
            "accepts 1 endpoint",
        ),
        ((_set("runtime", "llama_cpp"),), "llama.cpp serves only the approved"),
        ((_set("image_min_tokens", 256),), "launch settings"),
        ((_set("image_max_tokens", 256),), "launch settings"),
        ((_set("startup_timeout_seconds", 10.0),), "launch settings"),
        ((_set("shutdown_timeout_seconds", 10.0),), "launch settings"),
        ((_set("server_gpu_layers", 5),), "launch settings"),
        ((_set("mmproj_offload", True),), "launch settings"),
        ((_set("resource_probe_timeout_seconds", 5.0),), "probes no sizing"),
        ((_set("context_size", None),), "requires server settings"),
        ((_set("server_parallel_slots", None),), "requires server settings"),
        ((_set("readiness_poll_interval_seconds", None),), "requires server settings"),
        ((_set("readiness_probe_timeout_seconds", None),), "requires server settings"),
        ((_set("max_output_tokens", 28672),), "output budget"),
        ((_set("server_reasoning", False),), "cannot set server launch defaults"),
        ((_set("server_strategy", "replicated"),), "cannot claim local topology"),
        ((_set("server_tensor_split", [1.0]),), "cannot claim local topology"),
        ((_set("server_failure_cooldown_seconds", 1.0),), "cannot claim local topology"),
        ((_set("resources", None),), "requires backend, resources"),
        ((_set("gpu_lease", None),), "requires backend, resources"),
        ((_set("service", None),), "requires backend, resources"),
        ((_set("runtime_release", "v0.29.0"),), "not a researched pin"),
        ((_set("runtime_revision", "0" * 40),), "not a researched pin"),
    ],
)
def test_the_attached_mode_matrix_refuses_what_the_gateway_cannot_own(
    project_root: Path, changes: tuple[tuple[str, object], ...], match: str
) -> None:
    payload = _payload(project_root)
    for key, value in changes:
        payload["vision"][key] = value
    _refused(payload, match)


# ---- readiness timeouts: no source ceiling (decision 315, S5 fix round 1 F3) ----


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("key", "above_the_old_ceiling"),
    [("readiness_poll_interval_seconds", 11.0), ("readiness_probe_timeout_seconds", 120.0)],
)
def test_a_readiness_timeout_above_the_old_ceiling_is_a_profile_choice(
    project_root: Path, kind: str, key: str, above_the_old_ceiling: float
) -> None:
    payload = _payload(project_root, kind)
    payload["vision"][key] = above_the_old_ceiling
    vision = RuntimeSettings.model_validate(payload).require_vision()
    assert getattr(vision, key) == above_the_old_ceiling


@pytest.mark.parametrize(
    "key", ["readiness_poll_interval_seconds", "readiness_probe_timeout_seconds"]
)
@pytest.mark.parametrize(
    ("value", "match"),
    [
        (0.0, "greater than 0"),
        (-1.0, "greater than 0"),
        (float("inf"), "finite"),
        (float("nan"), "finite|greater than 0"),
        ("5.0", "valid number|float"),
        (True, "valid number|float"),
    ],
)
def test_a_readiness_timeout_must_stay_a_finite_positive_float(
    project_root: Path, key: str, value: object, match: str
) -> None:
    payload = _payload(project_root)
    payload["vision"][key] = value
    _refused(payload, match)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("poll", "probe"),
    [
        (2.0, 1.0e308),  # 8 x probe overflows although each value is finite (review P3-1)
        (2.0, 1.7e308),
        (1.0e308, 1.0e308),
        (1.7976931348623157e308, 1.0e307),
    ],
)
def test_a_readiness_pair_whose_freshness_window_is_not_finite_is_refused(
    project_root: Path, kind: str, poll: float, probe: float
) -> None:
    payload = _payload(project_root, kind)
    payload["vision"]["readiness_poll_interval_seconds"] = poll
    payload["vision"]["readiness_probe_timeout_seconds"] = probe
    _refused(payload, "readiness window .* must be finite")


@pytest.mark.parametrize("kind", KINDS)
def test_a_huge_but_finite_freshness_window_is_a_profile_choice(
    project_root: Path, kind: str
) -> None:
    payload = _payload(project_root, kind)
    payload["vision"]["readiness_probe_timeout_seconds"] = 1.0e300
    vision = RuntimeSettings.model_validate(payload).require_vision()
    assert vision.readiness_probe_timeout_seconds == 1.0e300


@pytest.mark.parametrize(
    ("key", "above_the_old_ceiling"),
    [
        ("request_timeout_seconds", 4_000.0),
        ("startup_timeout_seconds", 700.0),
        ("shutdown_timeout_seconds", 700.0),
    ],
)
def test_the_vision_request_startup_and_shutdown_timeouts_have_no_source_ceiling(
    project_root: Path, key: str, above_the_old_ceiling: float
) -> None:
    """Old ceilings 3600 / 600 / 600 (S5 fix round 1, decision 315, same class as F3)."""

    if key == "request_timeout_seconds":
        # The field accepts it; the only remaining refusal is the gateway cross-field rule,
        # because ``VisionServiceSettings.request_timeout_seconds`` still has ``le=3_600``
        # (residual of the S5 fix round 1 report, not changed here).
        payload = _payload(project_root)
        payload["vision"][key] = above_the_old_ceiling
        _refused(payload, "vision gateway deadline must cover one inference")
        return
    resolved = load_service_settings("configs/services/vlm.example.yaml", project_root, "vlm")
    payload = resolved.settings.model_dump(mode="python")
    payload["vision"][key] = above_the_old_ceiling
    service = payload["vision"]["service"]
    service["request_timeout_seconds"] = 3_000.0
    service["graceful_shutdown_seconds"] = 1_500
    payload["scaling"]["drain_deadline_seconds"] = 3_000
    vision = RuntimeSettings.model_validate(payload).require_vision()
    assert getattr(vision, key) == above_the_old_ceiling


@pytest.mark.parametrize(
    "key", ["request_timeout_seconds", "startup_timeout_seconds", "shutdown_timeout_seconds"]
)
@pytest.mark.parametrize(
    ("value", "match"),
    [
        (0.0, "greater than 0"),
        (-1.0, "greater than 0"),
        (float("inf"), "finite"),
        (float("nan"), "finite|greater than 0"),
        ("5.0", "valid number|float"),
        (True, "valid number|float"),
    ],
)
def test_the_vision_timeouts_stay_finite_positive_floats(
    project_root: Path, key: str, value: object, match: str
) -> None:
    resolved = load_service_settings("configs/services/vlm.example.yaml", project_root, "vlm")
    payload = resolved.settings.model_dump(mode="python")
    payload["vision"][key] = value
    _refused(payload, match)


@pytest.mark.parametrize(
    "key", ["readiness_poll_interval_seconds", "readiness_probe_timeout_seconds"]
)
def test_the_managed_llama_cpp_profile_takes_the_same_unclamped_timeouts(
    project_root: Path, key: str
) -> None:
    resolved = load_service_settings("configs/services/vlm.example.yaml", project_root, "vlm")
    payload = resolved.settings.model_dump(mode="python")
    payload["vision"][key] = 300.0
    assert getattr(RuntimeSettings.model_validate(payload).require_vision(), key) == 300.0


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        (("device",), "cpu", "cuda"),
        (("share",), "time_shared", "share=time_shared"),
        (("share",), "budgeted", "share=budgeted"),
        (("cap",), "allocator_fraction", "cap=allocator_fraction"),
        (("cap",), "watcher", "cap=watcher"),
        (("workers_per_gpu",), 2, "one server process"),
    ],
)
def test_the_attached_resources_block_refuses_what_it_cannot_honour(
    project_root: Path, path: tuple[str, ...], value: object, match: str
) -> None:
    payload = _payload(project_root)
    resources = payload["vision"]["resources"]
    resources[path[0]] = value
    if path == ("device",):
        resources.update(gpu_ids=[], gpu_vram_budget_bytes={}, gpu_reserve_bytes=0)
    _refused(payload, match)


@pytest.mark.parametrize(
    "lifecycle",
    [
        {"unload": "on_drain", "idle_timeout_seconds": None, "release_proof": "process_exit"},
        {"unload": "warm", "idle_timeout_seconds": 30.0, "release_proof": "allocator_zero"},
        {"unload": "resident", "idle_timeout_seconds": None, "release_proof": "process_exit"},
    ],
)
def test_an_attached_backend_declares_the_resident_lifecycle_without_a_release_proof(
    project_root: Path, lifecycle: dict[str, object]
) -> None:
    payload = _payload(project_root)
    payload["vision"]["resources"]["lifecycle"] = lifecycle
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_an_attached_gateway_cannot_share_the_backend_port(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["vision"]["service"]["port"] = 8000
    _refused(payload, "collides with the attached backend port")


def test_an_attached_gateway_cannot_admit_more_than_the_declared_sequences(
    project_root: Path,
) -> None:
    payload = _payload(project_root)
    payload["vision"]["service"]["max_concurrent_requests"] = 9
    _refused(payload, "exceeds the attached sequences")
    payload["vision"]["server_parallel_slots"] = 9
    RuntimeSettings.model_validate(payload)


def test_an_attached_gateway_deadline_must_cover_one_inference(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["vision"]["service"]["request_timeout_seconds"] = 119.0
    _refused(payload, "deadline must cover one inference")


def test_a_non_cuda_attached_gpu_ids_and_lease_wait_are_refused(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["vision"]["gpu_lease"]["lease_timeout_seconds"] = 30.0
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_a_full_profile_cannot_own_an_attached_vision_backend(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["service_profile"] = None
    _refused(payload, "belongs to a VLM service profile")


@pytest.mark.parametrize("service_profile", ["correction", "sam3", "knowledge", "editor"])
def test_no_other_service_profile_may_own_an_attached_vision_backend(
    project_root: Path, service_profile: str
) -> None:
    payload = _payload(project_root)
    payload["service_profile"] = service_profile
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


# ---- the lifecycle pairing and the capability tables ----


@pytest.mark.parametrize(
    ("unload", "idle", "proof", "ok"),
    [
        ("resident", None, "none", True),
        ("resident", None, "process_exit", False),
        ("resident", None, "allocator_zero", False),
        ("resident", 30.0, "none", False),
        ("on_drain", None, "none", False),
        ("warm", 30.0, "none", False),
        ("on_drain", None, "process_exit", True),
        ("warm", 30.0, "allocator_zero", True),
    ],
)
def test_release_proof_none_is_valid_exactly_when_unload_is_resident(
    unload: str, idle: float | None, proof: str, ok: bool
) -> None:
    values = {"unload": unload, "idle_timeout_seconds": idle, "release_proof": proof}
    if ok:
        assert ResourceLifecycle.model_validate(values).release_proof == proof
    else:
        with pytest.raises(ValueError):
            ResourceLifecycle.model_validate(values)


def test_no_other_service_capability_table_accepts_resident_or_no_proof(
    project_root: Path,
) -> None:
    resources = ResourceSettings.model_validate(_payload(project_root)["vision"]["resources"])
    check_capabilities(resources, ATTACHED_VLM_CAPABILITIES)
    with pytest.raises(ValueError, match="unload=resident"):
        check_capabilities(resources, VLM_CUDA_CAPABILITIES)


def test_the_attached_capability_table_offers_only_the_resident_shape() -> None:
    assert ATTACHED_VLM_CAPABILITIES.unloads == frozenset({"resident"})
    assert ATTACHED_VLM_CAPABILITIES.release_proofs == frozenset({"none"})
    assert ATTACHED_VLM_CAPABILITIES.shares == frozenset({"exclusive"})
    assert ATTACHED_VLM_CAPABILITIES.caps == frozenset({"none"})


def test_a_managed_profile_cannot_declare_the_resident_shape(project_root: Path) -> None:
    payload = copy.deepcopy(
        load_runtime_settings(
            "configs/services/vlm.example.yaml", project_root
        ).settings.model_dump(mode="python")
    )
    payload["vision"]["resources"]["lifecycle"] = {
        "unload": "resident",
        "idle_timeout_seconds": None,
        "release_proof": "none",
    }
    _refused(payload, "unload=resident")
