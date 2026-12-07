"""Editor warm-pool configuration, supported routes and declared budgets.

B3: the residency choice is ``resources.lifecycle`` (``unload: warm`` plus its idle timeout);
the pre-B3 ``resource_residency``/``idle_grace_seconds``/``allow_warm_pool`` keys are refused.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from test_editor_safetensors import _local_settings

from image_correction.config import LocalEditorSettings, RuntimeSettings, load_runtime_settings

ROOT = Path(__file__).resolve().parents[2]
PROFILE = "configs/dev.yaml"
_WARM_LIFECYCLE = {"unload": "warm", "idle_timeout_seconds": 600.0, "release_proof": "process_exit"}


def _pool(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "approval_decision": "275",
        "profile_label": "h200-warm",
        "max_resident_workers": 1,
        "ram_budget_bytes": 8_589_934_592,
        "vram_budget_bytes": 6_442_450_944,
        "cpu_threads_budget": 2,
        "shared_gpu_residency": "allow",
        "contention_poll_seconds": 1.0,
    }
    values.update(overrides)
    return values


def _payload() -> dict[str, Any]:
    return copy.deepcopy(load_runtime_settings(PROFILE, ROOT).settings.model_dump(mode="python"))


def _make_warm(local: dict[str, Any]) -> None:
    local["resources"]["lifecycle"] = dict(_WARM_LIFECYCLE)
    local["warm_pool"] = _pool()


def _warm(*, resources: dict[str, Any] | None = None, **local_overrides: Any) -> dict[str, Any]:
    """Make the SDXL listener warm; the legacy ``local`` block mirrors its service entry."""

    data = _payload()
    for local in (data["editor"]["local"], data["editor"]["local_services"]["sdxl"]):
        _make_warm(local)
        local["resources"].update(copy.deepcopy(resources or {}))
        local.update(copy.deepcopy(local_overrides))
    return data


def test_the_committed_choice_is_unload_when_idle_without_a_pool() -> None:
    local = load_runtime_settings(PROFILE, ROOT).settings.editor.local
    assert local is not None and local.resources is not None
    assert local.resources.lifecycle.unload == "on_drain"
    assert (local.resource_residency, local.idle_grace_seconds) == ("unload_when_idle", 0)
    assert local.allow_warm_pool is False and local.warm_pool is None


@pytest.mark.parametrize("key", ["resources", "gpu_lease", "warm_pool"])
def test_a_missing_editor_residency_key_is_refused(key: str) -> None:
    data = _payload()
    del data["editor"]["local"][key]
    with pytest.raises(ValidationError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("key", ["resource_residency", "idle_grace_seconds", "allow_warm_pool"])
def test_a_pre_b3_residency_key_is_refused_by_name(key: str) -> None:
    data = _payload()
    data["editor"]["local"][key] = None
    with pytest.raises(ValidationError, match=f"local editor no longer accepts {key}"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("key", ["warm_pool"])
def test_a_missing_service_entry_key_is_refused(key: str) -> None:
    data = _payload()
    del data["editor"]["local_services"]["flux2-klein"][key]
    with pytest.raises(ValidationError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


def test_a_warm_sdxl_editor_with_an_allowed_shared_gpu_reaches_the_settings() -> None:
    data = _warm()
    settings = RuntimeSettings.model_validate(data).editor.local
    assert settings is not None and settings.warm_pool is not None
    assert settings.resource_residency == "warm_pool"
    assert settings.warm_pool.shared_gpu_residency == "allow"
    assert settings.idle_grace_seconds == 600


def test_a_non_default_pool_value_reaches_the_settings() -> None:
    data = _warm(warm_pool=_pool(ram_budget_bytes=4_294_967_296, contention_poll_seconds=2.5))
    settings = RuntimeSettings.model_validate(data).editor.local
    assert settings is not None and settings.warm_pool is not None
    assert settings.warm_pool.ram_budget_bytes == 4_294_967_296
    assert settings.warm_pool.contention_poll_seconds == 2.5


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_a_single_use_compute_core_refuses_a_warm_pool(backend: str) -> None:
    data = _payload()
    entry = next(
        item for item in data["editor"]["local_services"].values() if item["backend"] == backend
    )
    _make_warm(entry)
    if backend == "flux2_klein_native_mask":
        entry["images_generations"]["mode"] = "qualification"
    with pytest.raises(ValidationError, match=r"unload=warm|warm residency|warm pool is supported"):
        RuntimeSettings.model_validate(data)


def _warm_flux(materialized: bool) -> dict[str, Any]:
    if materialized:
        raw, _ = _local_settings(ROOT, "flux2_klein_native_mask", "complete_diffusers_snapshot")
        raw["resources"]["cap"] = "allocator_fraction"
    else:
        raw = _payload()["editor"]["local_services"]["flux2-klein"]
    _make_warm(raw)
    raw["images_generations"]["mode"] = "disabled"
    raw["flux_global_edit"]["mode"] = "disabled"
    if raw["reference_generation"] is not None:
        raw["reference_generation"]["enabled"] = False
    return raw


@pytest.mark.parametrize("materialized", [False, True], ids=["gguf", "safetensors"])
def test_warm_flux_is_an_explicit_edit_only_override(materialized: bool) -> None:
    data = _warm_flux(materialized)
    data["resources"]["lifecycle"]["idle_timeout_seconds"] = 17.0
    data["warm_pool"] = _pool(ram_budget_bytes=4_294_967_296, contention_poll_seconds=2.5)
    settings = LocalEditorSettings.model_validate(data)
    assert settings.allow_warm_pool and settings.idle_grace_seconds == 17.0
    assert settings.warm_pool is not None
    assert settings.resources is not None
    assert settings.resources.cap == ("allocator_fraction" if materialized else "library_budget")
    assert (settings.safetensors_package is not None) is materialized
    assert settings.warm_pool.ram_budget_bytes == 4_294_967_296
    assert settings.warm_pool.contention_poll_seconds == 2.5
    committed = load_runtime_settings(PROFILE, ROOT).settings.editor.local_services["flux2-klein"]
    assert committed.resource_residency == "unload_when_idle" and committed.warm_pool is None


@pytest.mark.parametrize("materialized", [False, True], ids=["gguf", "safetensors"])
@pytest.mark.parametrize(
    ("section", "key", "value", "error"),
    [
        ("images_generations", "mode", "qualification", "other operation modes disabled"),
        ("flux_global_edit", "mode", "qualification", "other operation modes disabled"),
        ("resources", "workers_per_gpu", 2, "one CUDA"),
        ("resources", "cap", None, "cap="),
        ("warm_pool", "approval_decision", None, "approval_decision"),
        ("warm_pool", "cpu_threads_budget", 1, "cpu_threads_budget"),
        ("warm_pool", "vram_budget_bytes", None, "vram_budget_bytes"),
        ("warm_pool", "contention_poll_seconds", 1_000_000.0, "shorter than"),
    ],
)
def test_warm_flux_refuses_unsupported_settings(
    materialized: bool, section: str, key: str, value: object, error: str
) -> None:
    data = _warm_flux(materialized)
    if key == "cap":
        value = "library_budget" if materialized else "allocator_fraction"
    data[section][key] = value
    with pytest.raises(ValidationError, match=error):
        LocalEditorSettings.model_validate(data)


@pytest.mark.parametrize(
    ("overrides", "resources", "message"),
    [
        ({"warm_pool": None}, {}, "approved warm_pool block"),
        (
            {},
            {"lifecycle": {**_WARM_LIFECYCLE, "unload": "on_drain"}},
            "idle_timeout_seconds is required exactly when unload is warm",
        ),
        (
            {},
            {"lifecycle": {**_WARM_LIFECYCLE, "idle_timeout_seconds": 0.0}},
            "idle_timeout_seconds",
        ),
        ({"warm_pool": _pool(max_resident_workers=2)}, {}, "max_resident_workers"),
        ({"warm_pool": _pool(cpu_threads_budget=1)}, {}, "cpu_threads_budget"),
        ({"warm_pool": _pool(vram_budget_bytes=None)}, {}, "vram"),
        (
            {"warm_pool": _pool(shared_gpu_residency="refuse", contention_poll_seconds=None)},
            {},
            "refus",
        ),
    ],
)
def test_an_inconsistent_editor_pool_is_refused(
    overrides: dict[str, Any], resources: dict[str, Any], message: str
) -> None:
    """``LocalEditorSettings._validate_editor_warm_pool`` refuses an incoherent warm choice."""

    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(_warm(resources=resources, **overrides))


def test_allow_without_a_host_lease_is_refused() -> None:
    dedicated = {
        "lease_directory": ".tmp/gpu-leases",
        "lease_timeout_seconds": None,
        "host_service_set": "configs/hosts/gpu-host.example.yaml",
    }
    with pytest.raises(ValidationError, match="requires gpu_sharing host_lease"):
        RuntimeSettings.model_validate(_warm(resources={"share": "exclusive"}, gpu_lease=dedicated))


def test_a_shared_gpu_needs_the_explicit_allow_choice() -> None:
    pool = _pool(shared_gpu_residency="refuse", contention_poll_seconds=None)
    with pytest.raises(ValidationError, match="warm_pool_shared_gpu_refused"):
        RuntimeSettings.model_validate(_warm(warm_pool=pool))


def test_an_external_listener_cannot_claim_a_pool() -> None:
    from image_correction.config import LocalEditorSettings

    # The committed external listener validates; only its added pool is refused.
    raw = yaml.safe_load((ROOT / "configs/external-editor.example.yaml").read_text("utf-8"))
    local = raw["editor"]["local"]
    LocalEditorSettings.model_validate(local)
    with pytest.raises(ValidationError, match="external editor cannot claim local artifacts"):
        LocalEditorSettings.model_validate(local | {"warm_pool": _pool()})
