"""OCR profile validation: every deployment value is required, validated and effective."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction import config as config_module
from image_correction.config import ConfigurationError
from image_correction.ocr_environment import child_environment
from image_correction.ocr_identity import identity_sha256, reader_identity
from image_correction.ocr_settings import (
    OCR_CAPABILITIES,
    OcrSettings,
    load_ocr_service_settings,
    require_ocr_service_settings,
)
from image_correction.ocr_supervisor import worker_init_config
from image_correction.resource_admission import claim_from_resources
from image_correction.wait_limits import INT32_MAX

ROOT = Path(__file__).resolve().parents[2]
GIB = 1 << 30
PROFILES = (
    "ocr",
    "ocr-surya-dev-8gb",
    "ocr-surya-h200",
    "ocr-paddle-dev-8gb",
    "ocr-paddle-h200",
    "ocr-paddle-cpu",
    "ocr-vlm-8gb",
)


def raw_profile(name: str = "ocr") -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / f"configs/services/{name}.example.yaml").read_text("utf-8"))
    return copy.deepcopy(loaded["ocr"])


def build(name: str = "ocr", **changes: Any) -> OcrSettings:
    raw = raw_profile(name)
    for dotted, value in changes.items():
        target = raw
        *parents, leaf = dotted.split("__")
        for key in parents:
            target = target[key]
        target[leaf] = value
    return OcrSettings.model_validate(raw)


def refused(name: str = "ocr", **changes: Any) -> None:
    with pytest.raises((ValidationError, ValueError)):
        build(name, **changes)


@pytest.mark.parametrize("name", PROFILES)
def test_every_committed_profile_loads_through_the_owned_loader(name: str) -> None:
    resolved = load_ocr_service_settings(ROOT / f"configs/services/{name}.example.yaml", ROOT)
    settings = require_ocr_service_settings(resolved)
    if settings.vlm is None:
        assert settings.worker_frame_max_bytes is not None
        assert settings.required_frame_bytes() <= settings.worker_frame_max_bytes
    assert settings.admission_ram_bytes() <= settings.resources.ram_budget_bytes


@pytest.mark.parametrize("name", PROFILES)
@pytest.mark.parametrize("value", [1, 2])
def test_a_profile_that_still_carries_server_workers_is_refused_by_name(
    name: str, value: int
) -> None:
    # One front process owns the queue and the leases (safety-bound, LISTENER_SERVER_WORKERS);
    # capacity comes from replicas, so the old key is refused whatever its value.
    assert "server_workers" not in config_module.OcrApiSettings.model_fields
    raw = raw_profile(name)
    raw["api"]["server_workers"] = value
    with pytest.raises(ValidationError, match="Extra inputs") as refusal:
        OcrSettings.model_validate(raw)
    assert "server_workers" in str(refusal.value)


def test_structural_view_is_not_accepted_at_composition() -> None:
    resolved = load_ocr_service_settings(ROOT / "configs/services/ocr.example.yaml", ROOT)
    structural = resolved.settings.ocr.model_dump(mode="python")  # type: ignore[union-attr]
    stripped = resolved.settings.model_copy(
        update={"ocr": config_module.OcrSettings.model_validate(structural)}
    )
    with pytest.raises(ConfigurationError):
        require_ocr_service_settings(replace(resolved, settings=stripped))


def test_other_service_kinds_cannot_use_the_ocr_loader() -> None:
    with pytest.raises(ConfigurationError):
        load_ocr_service_settings(ROOT / "configs/services/ocr.example.yaml", ROOT, "dino")


@pytest.mark.parametrize("value", [0, -1, INT32_MAX + 1, True, 2.5, "2", None])
def test_native_cpu_thread_count_is_required_and_refused_at_load(
    tmp_path: Path, value: Any
) -> None:
    raw = yaml.safe_load((ROOT / "configs/services/ocr.example.yaml").read_text("utf-8"))
    resources = raw["ocr"]["resources"]
    resources["workers_per_gpu"] = 2
    if value is None:
        del resources["cpu_threads"]
    else:
        resources["cpu_threads"] = value
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    path = config_dir / "ocr.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ConfigurationError) as caught:
        load_ocr_service_settings(path, tmp_path)
    if value is None:
        assert "cpu_threads" in str(caught.value.__cause__)
    else:
        range_error = f"ocr.resources.cpu_threads must be an integer in [1, {INT32_MAX}]"
        assert str(caught.value) == range_error


@pytest.mark.parametrize("value", [1, INT32_MAX])
def test_native_cpu_thread_count_admits_exact_endpoints(tmp_path: Path, value: int) -> None:
    raw = yaml.safe_load((ROOT / "configs/services/ocr.example.yaml").read_text("utf-8"))
    raw["ocr"]["resources"]["cpu_threads"] = value
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    path = config_dir / "ocr.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    settings = require_ocr_service_settings(load_ocr_service_settings(path, tmp_path))
    assert settings.worker_cpu_threads() == value


def test_ocr_refuses_fewer_native_threads_than_workers() -> None:
    with pytest.raises(ValidationError, match="at least one CPU thread per worker"):
        build(resources__cpu_threads=2, resources__workers_per_gpu=4)


def test_worker_thread_override_matches_environment_and_init(tmp_path: Path) -> None:
    settings = build(resources__cpu_threads=10, resources__workers_per_gpu=3)
    assert settings.resources.worker_count == 3
    config = worker_init_config(settings, (), None)
    env = child_environment(
        venv=tmp_path,
        cache=tmp_path,
        temp=tmp_path,
        cuda=False,
        cpu_threads=settings.worker_cpu_threads(),
        base={},
    )
    assert config["cpu_threads"] == 3
    assert env["OMP_NUM_THREADS"] == env["MKL_NUM_THREADS"] == "3"


@pytest.mark.parametrize("key", sorted(raw_profile()))
def test_every_top_level_value_is_required(key: str) -> None:
    raw = raw_profile()
    del raw[key]
    with pytest.raises(ValidationError):
        OcrSettings.model_validate(raw)


@pytest.mark.parametrize("key", sorted(raw_profile()["api"]))
def test_every_api_value_is_required(key: str) -> None:
    raw = raw_profile()
    del raw["api"][key]
    with pytest.raises(ValidationError):
        OcrSettings.model_validate(raw)


def test_unknown_keys_are_refused() -> None:
    raw = raw_profile()
    raw["extra"] = 1
    with pytest.raises(ValidationError):
        OcrSettings.model_validate(raw)


def test_identity_is_artifact_bound_and_not_inferred_from_the_path() -> None:
    refused(model="surya-ocr-other")
    refused(revision="surya-9.9.9")
    refused("ocr-paddle-cpu", model="surya-ocr")
    settings = build(weights_path="./models/ocr/renamed")
    assert settings.identity == reader_identity("surya")
    assert len(identity_sha256(settings.identity)) == 64


def test_reader_blocks_must_match_the_reader() -> None:
    refused(paddle=raw_profile("ocr-paddle-cpu")["paddle"])
    refused("ocr-paddle-cpu", surya=raw_profile()["surya"])
    refused(surya=None)


def test_dtype_rules() -> None:
    refused(dtype="bfloat16")  # CPU is qualified with float32 only
    refused("ocr-surya-dev-8gb", dtype="float16")
    assert build("ocr-surya-dev-8gb", dtype="float32").dtype == "float32"


def test_paddle_values_are_effective_and_bounded_by_validators() -> None:
    changed = build("ocr-paddle-cpu", paddle__max_new_tokens=33, paddle__task="spotting")
    assert changed.paddle is not None
    assert (changed.paddle.max_new_tokens, changed.paddle.task) == (33, "spotting")
    refused("ocr-paddle-cpu", paddle__do_sample=True)
    refused("ocr-paddle-cpu", paddle__min_pixels=10**9)
    refused("ocr-paddle-cpu", paddle__task="translate")
    refused("ocr-paddle-cpu", paddle__max_time_seconds=float("inf"))
    refused("ocr-paddle-cpu", paddle__max_new_tokens=0)


def test_surya_values_are_effective() -> None:
    changed = build(surya__recognition_batch_size=3, surya__math_mode=True)
    assert changed.surya is not None
    assert (changed.surya.recognition_batch_size, changed.surya.math_mode) == (3, True)
    refused(surya__detector_batch_size=0)


def test_image_geometry_drives_the_required_frame() -> None:
    base = build()
    larger = build(max_long_side=base.max_long_side * 2, worker_frame_max_bytes=10**9 // 2)
    assert larger.required_frame_bytes() > base.required_frame_bytes()
    refused(max_long_side=base.max_long_side * 8)  # the frame limit no longer carries a batch
    refused(max_batch_images=base.max_batch_images * 100)
    refused(max_long_side=0)


def test_worker_frame_limit_is_bounded_by_the_protocol_only() -> None:
    refused(worker_frame_max_bytes=2**32)
    refused(worker_frame_max_bytes=0)


@pytest.mark.parametrize(
    "changes",
    [
        {"request_timeout_seconds": float("nan")},
        {"request_timeout_seconds": float("inf")},
        {"request_timeout_seconds": 0.0},
        {"worker_start_timeout_seconds": 600.0},
        {"batch_window_seconds": 600.0},
        {"batch_window_seconds": -1.0},
        {"worker_close_timeout_seconds": 600.0},
        {"api__cleanup_timeout_seconds": 600.0},
        {"api__server_graceful_shutdown_seconds": 1},
        {"api__max_concurrent_requests": 1},
    ],
)
def test_deadlines_must_nest(changes: dict[str, Any]) -> None:
    refused(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"weights_path": "./models/other/surya"},
        {"weights_path": "./models/ocr"},
        {"weights_path": "../models/ocr/surya"},
        {"weights_path": "C:/models/ocr/surya"},
        {"cache_path": "./models/ocr/cache"},
        {"temp_path": "./.cache/ocr"},
        {"venv_path": "../.venv-ocr-surya"},
        {"venv_path": "C:/venv"},
        {"venv_path": "/abs/venv"},
        {"venv_path": ".venv"},
        {"venv_path": "./models/venv"},
        {"venv_path": ".VENV"},
        {"venv_path": ".Venv/ocr"},
        {"venv_path": "MODELS/ocr-venv"},
        {"venv_path": "Runs/x"},
        {"venv_path": ".Secrets/x"},
    ],
)
def test_paths_stay_project_local_and_in_their_directory(changes: dict[str, Any]) -> None:
    refused(**changes)


def test_non_default_paths_are_accepted_inside_their_directories() -> None:
    changed = build(
        weights_path="./models/ocr/elsewhere",
        cache_path="./.cache/ocr-two",
        temp_path="./.tmp/ocr-two",
        venv_path="./.venv-ocr-alt",
    )
    assert str(changed.weights_path).endswith("elsewhere")
    assert str(changed.venv_path).endswith("alt")


def test_resource_topology_is_effective() -> None:
    gpu = build("ocr-surya-h200")
    assert gpu.resources.worker_count == len(gpu.resources.gpu_ids) * gpu.resources.workers_per_gpu
    first = gpu.resources.gpu_ids[0]
    # F-S1 (decision 373): the budget is per worker, so more workers do not shrink it.
    assert gpu.worker_vram_cap_bytes(first) == gpu.resources.gpu_vram_budget_bytes[first]
    four = build("ocr-surya-h200", resources__workers_per_gpu=4)
    assert four.worker_vram_cap_bytes(first) == gpu.worker_vram_cap_bytes(first)
    other = build("ocr-surya-h200", resources__gpu_vram_budget_bytes={first: 10 * GIB})
    assert other.worker_vram_cap_bytes(first) == 10 * GIB
    assert build(resources__cpu_threads=4).worker_cpu_threads() == 4
    doubled = build("ocr-surya-h200", resources__cpu_threads=gpu.resources.cpu_threads * 2)
    assert doubled.worker_cpu_threads() == gpu.worker_cpu_threads() * 2


@pytest.mark.parametrize("name", ["ocr-surya-h200", "ocr-paddle-h200"])
def test_h200_per_worker_budget_keeps_the_pre_b2_effective_use(name: str) -> None:
    # F-S1 migration: before B2 each of the two workers got 40 GiB // 2 plus the 4 GiB
    # reserve (48 GiB); the per-worker budget of 20 GiB charges exactly that.
    settings = build(name)
    claim = claim_from_resources(name, settings.resources)
    assert claim is not None
    assert settings.resources.workers_per_gpu == 2
    assert settings.worker_vram_cap_bytes(0) == 20 * GIB == 42_949_672_960 // 2
    assert claim.need_bytes(0) == 2 * (20 * GIB + 4 * GIB) == 48 * GIB


@pytest.mark.parametrize(
    "changes",
    [
        {"resources__cpu_threads": 0},
        {"resources__share": "time_shared"},
        {"resources__share": "budgeted"},
        {"resources__lifecycle__unload": "warm"},
        {"resources__lifecycle__release_proof": "allocator_zero"},
        {"resources__ram_budget_bytes": 1024},
        {"resources__workers_per_gpu": 0},
    ],
)
def test_cpu_resource_refusals(changes: dict[str, Any]) -> None:
    refused(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"resources__cap": "none"},
        {"resources__cap": "watcher"},
        {"resources__gpu_vram_budget_bytes": {}},
        {"resources__gpu_ids": []},
        {"gpu_lease": None},
        {"gpu_lease__lease_timeout_seconds": 0.0},
        {"gpu_lease__lease_timeout_seconds": -1.0},
        {"gpu_lease__lease_timeout_seconds": float("inf")},
        {"gpu_lease__lease_timeout_seconds": None},
        # Budgeted needs its host profile (PM answer Q2).
        {"resources__share": "budgeted", "gpu_lease__host_service_set": None},
    ],
)
def test_gpu_resource_refusals(changes: dict[str, Any]) -> None:
    refused("ocr-surya-dev-8gb", **changes)


@pytest.mark.parametrize("name", PROFILES)
def test_the_pre_b2_gpu_sharing_key_is_refused_by_name(name: str) -> None:
    # F-S2: OCR moved to the shared resources + gpu_lease shape; the old key is named.
    raw = raw_profile(name)
    raw["gpu_sharing"] = raw.pop("gpu_lease")
    with pytest.raises(ValidationError, match=r"gpu_sharing.*resources\.share and the gpu_lease"):
        OcrSettings.model_validate(raw)


def test_lease_timeout_has_no_source_ceiling() -> None:
    # Decision 315: 7200 s (above the removed 3600 s bound) is accepted where the request
    # deadline is longer; the deadline rule still applies.
    settings = build(
        "ocr-surya-dev-8gb",
        gpu_lease__lease_timeout_seconds=7_200.0,
        request_timeout_seconds=7_300.0,
    )
    assert settings.gpu_sharing is not None
    assert settings.gpu_sharing.lease_timeout_seconds == 7_200.0


def test_an_exclusive_gpu_share_is_refused_by_name_because_the_lease_is_per_load() -> None:
    with pytest.raises(ValidationError, match="time_shared or budgeted"):
        build("ocr-surya-dev-8gb", resources__share="exclusive")
    assert build("ocr-surya-dev-8gb").resources.share == "time_shared"
    assert build("ocr-surya-h200").resources.share == "time_shared"
    assert build("ocr").resources.share == "exclusive"  # the CPU reader holds no GPU
    budgeted = build("ocr-surya-dev-8gb", resources__share="budgeted")
    assert budgeted.gpu_sharing is not None and budgeted.gpu_sharing.mode == "budgeted"


def test_capabilities_name_exactly_what_the_front_can_honour() -> None:
    assert OCR_CAPABILITIES.caps == frozenset({"allocator_fraction", "none"})
    assert OCR_CAPABILITIES.unloads == frozenset({"on_drain"})
    assert OCR_CAPABILITIES.release_proofs == frozenset({"process_exit"})
    assert OCR_CAPABILITIES.shares == frozenset({"exclusive", "time_shared", "budgeted"})


def test_media_types_must_be_unique_and_nonempty() -> None:
    refused(allowed_image_media_types=[])
    refused(allowed_image_media_types=["image/png", "image/png"])
    assert build(allowed_image_media_types=["image/png"]).allowed_image_media_types == (
        "image/png",
    )


def test_admission_ram_must_fit_the_budget() -> None:
    base = build()
    assert base.admission_ram_bytes() > base.weights_bytes()
    refused(max_queue_depth=10**6)
    refused(api__max_concurrent_requests=10_000)


VLM = "ocr-vlm-8gb"


@pytest.mark.parametrize("key", sorted(raw_profile(VLM)["vlm"]))
def test_every_vlm_value_is_required(key: str) -> None:
    raw = raw_profile(VLM)
    del raw["vlm"][key]
    with pytest.raises(ValidationError):
        OcrSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key",
    [
        "weights_path",
        "venv_path",
        "dtype",
        "attention_implementation",
        "worker_frame_max_bytes",
        "cache_path",
        "temp_path",
    ],
)
def test_the_vlm_reader_has_no_local_fields_and_a_local_reader_needs_them(key: str) -> None:
    donor = raw_profile()
    refused(VLM, **{key: donor[key]})
    local = raw_profile()
    local[key] = None
    with pytest.raises((ValidationError, ValueError)):
        OcrSettings.model_validate(local)


def test_the_vlm_block_must_match_the_reader() -> None:
    refused(VLM, vlm=None)
    refused(VLM, surya=raw_profile()["surya"])
    refused(vlm=raw_profile(VLM)["vlm"])
    refused("ocr-paddle-cpu", vlm=raw_profile(VLM)["vlm"])


@pytest.mark.parametrize(
    "changes",
    [
        {"vlm__thinking": True},
        {"vlm__temperature": -0.1},
        {"vlm__temperature": float("nan")},
        {"vlm__coordinate_scale": 0.0},
        {"vlm__coordinate_scale": float("inf")},
        {"vlm__max_output_tokens": 0},
        {"vlm__max_response_bytes": 0},
        {"vlm__call_timeout_seconds": 0.0},
        {"vlm__call_timeout_seconds": 600.0},
        {"vlm__connect_timeout_seconds": 121.0},
        {"vlm__connect_timeout_seconds": float("nan")},
        {"vlm__base_url": "http://vlm.example.test:8080"},
        {"vlm__base_url": "http://127.0.0.1:8080/extra"},
        {"vlm__base_url": "https://127.0.0.1:8080"},
        {"vlm__runtime": "unknown"},
        {"vlm__api_key_file": "../outside.key"},
        {"gpu_lease": raw_profile("ocr-surya-dev-8gb")["gpu_lease"]},
        {"resources": raw_profile("ocr-surya-dev-8gb")["resources"]},
    ],
)
def test_vlm_refusals(changes: dict[str, Any]) -> None:
    refused(VLM, **changes)


def test_a_remote_vlm_endpoint_needs_https_a_key_and_the_explicit_switch() -> None:
    remote = {
        "vlm__base_url": "https://vlm.example.test:8443",
        "vlm__allow_remote_endpoint": True,
        "vlm__api_key_file": ".secrets/vlm.key",
    }
    assert build(VLM, **remote).vlm is not None
    refused(VLM, **{**remote, "vlm__api_key_file": None})
    refused(VLM, **{**remote, "vlm__allow_remote_endpoint": False})
    refused(VLM, **{**remote, "vlm__base_url": "http://vlm.example.test:8443"})


def test_vlm_values_are_effective() -> None:
    changed = build(
        VLM,
        vlm__prompt="Read the text.",
        vlm__max_output_tokens=512,
        vlm__coordinate_scale=1.0,
        vlm__temperature=0.25,
        vlm__model_alias="alias-b",
        vlm__runtime="vllm",
    )
    assert changed.vlm is not None
    assert (changed.vlm.prompt, changed.vlm.max_output_tokens) == ("Read the text.", 512)
    assert (changed.vlm.coordinate_scale, changed.vlm.temperature) == (1.0, 0.25)
    assert (changed.vlm.model_alias, changed.vlm.runtime) == ("alias-b", "vllm")


@pytest.mark.parametrize(
    "changes",
    [
        {"vlm__prompt": "Read the text."},
        {"vlm__coordinate_scale": 1.0},
        {"vlm__model_alias": "alias-b"},
        {"vlm__expected_upstream_model": "observed-b"},
        {"vlm__temperature": 0.25},
        {"vlm__max_output_tokens": 512},
        {"vlm__runtime": "vllm"},
        {"revision": "0" * 40},
    ],
)
def test_the_vlm_identity_digest_follows_every_output_shaping_value(
    changes: dict[str, Any],
) -> None:
    assert build(VLM, **changes).identity_digest() != build(VLM).identity_digest()


def test_the_vlm_identity_digest_ignores_the_endpoint_and_the_transport_budget() -> None:
    same = build(
        VLM,
        vlm__base_url="http://127.0.0.1:9090",
        vlm__call_timeout_seconds=90.0,
        vlm__max_response_bytes=2_000_000,
    )
    assert same.identity_digest() == build(VLM).identity_digest()


def test_vlm_admission_ram_grows_with_the_reply_bound_and_the_slots() -> None:
    base = build(VLM)
    bigger = build(VLM, vlm__max_response_bytes=2 * 1024 * 1024)
    assert bigger.admission_ram_bytes() > base.admission_ram_bytes()
    more_slots = build(VLM, resources__workers_per_gpu=3)
    assert more_slots.admission_ram_bytes() > base.admission_ram_bytes()
    assert base.weights_bytes() == 0 and base.required_frame_bytes() == 0
    refused(VLM, vlm__max_response_bytes=10**10)


def test_the_vlm_reader_has_no_local_view() -> None:
    with pytest.raises(ValueError):
        build(VLM).local()
    assert build().local().block is not None
