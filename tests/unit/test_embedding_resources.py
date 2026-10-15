"""The standalone ``embedding`` section and its shared ``resources`` block (R-254, R-255).

Each key of the moved block has an override test (a non-default value reaches the runtime
settings) and a refusal test (a missing or invalid value is refused). The embedding service
runs one worker per device slot, caps nothing through an allocator fraction and proves release
with an allocator-zero check; the capability table decides what a profile may choose.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import (
    ConfigurationError,
    EmbeddingServiceSettings,
    RuntimeSettings,
    load_runtime_settings,
    load_service_settings,
)
from image_correction.embedding_resources import (
    EMBEDDING_CPU_CAPABILITIES,
    EMBEDDING_CUDA_CAPABILITIES,
    allocator_is_zero,
    embedding_device_ids,
    embedding_vram_budget_bytes,
)
from image_correction.knowledge_runtime import assemble_embedding_service_settings
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.resource_settings import ResourceSettings
from tests.support.embedding_service_profile import (
    embedding_service_payload,
    embedding_service_resolved,
)
from tests.support.resource_profiles import embedding_resource_block, lease_block

GIB = 1 << 30


def _engine(**overrides: Any) -> dict[str, Any]:
    """Engine keys for a CUDA time-shared worker; ``overrides`` replace whole keys."""
    engine: dict[str, Any] = {
        "resources": embedding_resource_block([0], share="time_shared"),
        "gpu_lease": lease_block(),
    }
    engine.update(overrides)
    return engine


def _resources(**changes: Any) -> dict[str, Any]:
    block = embedding_resource_block([0], share="time_shared")
    for key, value in changes.items():
        if key == "lifecycle":
            block["lifecycle"] = {**block["lifecycle"], **value}
        else:
            block[key] = value
    return block


def _validate(project_root: Path, **engine: Any) -> RuntimeSettings:
    return RuntimeSettings.model_validate(
        embedding_service_payload(project_root, engine=_engine(**engine))
    )


def _managed(project_root: Path, project_tmp: Path, **engine: Any) -> ManagedEmbeddingSettings:
    resolved = embedding_service_resolved(project_root, project_tmp, engine=_engine(**engine))
    managed, _api = assemble_embedding_service_settings(resolved)
    return managed


# -- override tests: a non-default value reaches the runtime settings ----------------------


def test_devices_budgets_and_ram_reach_the_runtime_settings(
    project_root: Path, project_tmp: Path
) -> None:
    block = embedding_resource_block([2, 5], vram=3 * GIB, ram=5 * GIB, share="time_shared")
    block["gpu_vram_budget_bytes"] = {2: 3 * GIB, 5: 7 * GIB}
    block["gpu_reserve_bytes"] = GIB
    managed = _managed(project_root, project_tmp, resources=block)
    assert managed.device_ids == ("CUDA2", "CUDA5")
    assert managed.worker_count == 2
    assert managed.max_ram_bytes == 5 * GIB
    assert managed.vram_budget_bytes("CUDA2") == 3 * GIB
    assert managed.vram_budget_bytes("CUDA5") == 7 * GIB
    assert managed.resources.gpu_reserve_bytes == GIB


def test_a_cpu_block_has_one_cpu_slot_and_no_lease(project_root: Path, project_tmp: Path) -> None:
    managed = _managed(
        project_root,
        project_tmp,
        resources=embedding_resource_block([], ram=3 * GIB, cpu_threads=3),
        gpu_lease=None,
    )
    assert managed.device_ids == ("cpu",)
    assert managed.vram_budget_bytes("cpu") == 0
    assert managed.resources.cpu_threads == 3


def test_cpu_threads_has_no_source_ceiling(project_root: Path, project_tmp: Path) -> None:
    # The old key was capped at 128 in source (decision 315); the value is a profile choice.
    managed = _managed(project_root, project_tmp, resources=_resources(cpu_threads=4096))
    assert managed.resources.cpu_threads == 4096


@pytest.mark.parametrize("idle", [5.0, 7200.0])
@pytest.mark.parametrize("share", ["exclusive", "time_shared"])
def test_a_warm_lifecycle_is_refused_until_a_warm_pool_block_exists(
    project_root: Path, project_tmp: Path, idle: float, share: str
) -> None:
    # A model resident past queue drain needs an explicit, approved warm-pool block (CLAUDE.md
    # section 8); the embedding profile has none, so no idle timeout can make it warm.
    block = embedding_resource_block([0], share=share, idle_timeout_seconds=idle)
    assert block["lifecycle"]["unload"] == "warm"
    with pytest.raises(ValueError, match="does not support unload=warm"):
        _managed(project_root, project_tmp, resources=block)
    with pytest.raises(ValueError, match="does not support unload=warm"):
        _validate(project_root, resources=block)


def test_the_runtime_settings_refuse_a_warm_lifecycle_on_their_own(
    project_root: Path, project_tmp: Path
) -> None:
    # The runtime DTO re-checks the capability table, so a caller that skips the profile
    # loader cannot build a warm embedding worker either.
    managed = _managed(project_root, project_tmp, resources=_resources())
    fields = {name: getattr(managed, name) for name in ManagedEmbeddingSettings.model_fields}
    warm = ResourceSettings.model_validate(embedding_resource_block([0], idle_timeout_seconds=5.0))
    with pytest.raises(ValueError, match="does not support unload=warm"):
        ManagedEmbeddingSettings(**{**fields, "resources": warm})


def test_a_cpu_warm_lifecycle_is_refused_too(project_root: Path, project_tmp: Path) -> None:
    block = embedding_resource_block([], idle_timeout_seconds=5.0)
    with pytest.raises(ValueError, match="does not support unload=warm"):
        _managed(project_root, project_tmp, resources=block, gpu_lease=None)


def test_a_validated_embedding_never_waits_idle(project_root: Path, project_tmp: Path) -> None:
    assert _managed(project_root, project_tmp, resources=_resources()).idle_timeout_seconds == 0.0


def test_on_drain_unloads_as_soon_as_the_queue_drains(
    project_root: Path, project_tmp: Path
) -> None:
    managed = _managed(project_root, project_tmp)
    assert managed.resources.lifecycle.unload == "on_drain"
    assert managed.idle_timeout_seconds == 0.0


def test_the_lease_placement_reaches_the_gpu_sharing_view(project_root: Path) -> None:
    settings = _validate(project_root, gpu_lease=lease_block(timeout_seconds=2.5)).embedding
    assert settings is not None
    sharing = settings.engine.gpu_sharing
    assert sharing is not None
    assert (sharing.mode, sharing.lease_timeout_seconds) == ("host_lease", 2.5)


def test_exclusive_share_maps_to_a_dedicated_lease(project_root: Path) -> None:
    settings = _validate(
        project_root,
        resources=embedding_resource_block([0], share="exclusive"),
        gpu_lease=lease_block(timeout_seconds=None, host_service_set="configs/hosts/h.yaml"),
    ).embedding
    assert settings is not None
    sharing = settings.engine.gpu_sharing
    assert sharing is not None and sharing.mode == "dedicated"


# -- refusal tests: an invalid or missing value is refused --------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"workers_per_gpu": 2}, "exactly one worker per device slot"),
        ({"workers_per_gpu": 0}, "workers_per_gpu"),
        ({"gpu_ids": [0, 0]}, "gpu_ids"),
        ({"gpu_vram_budget_bytes": {}}, "gpu_vram_budget_bytes"),
        ({"gpu_vram_budget_bytes": {0: 0}}, "VRAM budget must be positive"),
        ({"gpu_vram_budget_bytes": {1: 6 * GIB}}, "gpu_vram_budget_bytes"),
        ({"gpu_reserve_bytes": -1}, "gpu_reserve_bytes"),
        ({"ram_budget_bytes": 0}, "ram_budget_bytes"),
        ({"cpu_threads": 0}, "cpu_threads"),
        ({"share": "budgeted"}, "budgeted"),
        ({"share": "dedicated"}, "share"),
        ({"cap": "allocator_fraction"}, "cap"),
        ({"lifecycle": {"release_proof": "process_exit"}}, "release_proof"),
        ({"lifecycle": {"unload": "warm", "idle_timeout_seconds": None}}, "idle_timeout"),
        ({"lifecycle": {"unload": "on_drain", "idle_timeout_seconds": 5.0}}, "idle_timeout"),
        ({"device": "tpu"}, "device"),
    ],
)
def test_an_invalid_resource_value_is_refused(
    project_root: Path, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _validate(project_root, resources=_resources(**changes))


@pytest.mark.parametrize(
    "missing",
    sorted(embedding_resource_block([0]).keys()),
)
def test_each_missing_resource_key_is_refused(project_root: Path, missing: str) -> None:
    block = _resources()
    del block[missing]
    with pytest.raises(ValueError, match=missing):
        _validate(project_root, resources=block)


@pytest.mark.parametrize("missing", ["unload", "idle_timeout_seconds", "release_proof"])
def test_each_missing_lifecycle_key_is_refused(project_root: Path, missing: str) -> None:
    block = _resources()
    del block["lifecycle"][missing]
    with pytest.raises(ValueError, match=missing):
        _validate(project_root, resources=block)


def test_a_cpu_block_cannot_take_a_gpu_share_or_an_allocator_proof(project_root: Path) -> None:
    cpu = embedding_resource_block([])
    for key, value in (("share", "time_shared"), ("cap", "allocator_fraction")):
        with pytest.raises(ValueError, match=key):
            _validate(project_root, resources={**cpu, key: value}, gpu_lease=None)
    with pytest.raises(ValueError, match="release_proof"):
        _validate(
            project_root,
            resources={**cpu, "lifecycle": {**cpu["lifecycle"], "release_proof": "allocator_zero"}},
            gpu_lease=None,
        )


@pytest.mark.parametrize(
    ("lease", "message"),
    [
        (None, "requires an explicit gpu_lease block"),
        (lease_block(timeout_seconds=None), "finite lease timeout"),
        (lease_block(timeout_seconds=61.0), "shorter than its deadline"),
        (lease_block(directory="/tmp/leases"), "project-local .tmp"),
        (lease_block(directory=".cache/leases"), "project-local .tmp"),
    ],
)
def test_an_invalid_lease_is_refused(
    project_root: Path, lease: dict[str, Any] | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _validate(project_root, gpu_lease=lease)


@pytest.mark.parametrize(
    "missing", ["lease_directory", "lease_timeout_seconds", "host_service_set"]
)
def test_each_missing_lease_key_is_refused(project_root: Path, missing: str) -> None:
    lease = lease_block()
    del lease[missing]
    with pytest.raises(ValueError, match=missing):
        _validate(project_root, gpu_lease=lease)


def test_a_cpu_block_cannot_configure_a_lease(project_root: Path) -> None:
    with pytest.raises(ValueError, match="cpu resource block cannot configure a gpu_lease"):
        _validate(project_root, resources=embedding_resource_block([]), gpu_lease=lease_block())


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("device_ids", ["CUDA0"]),
        ("worker_count", 1),
        ("max_ram_bytes", 1 << 33),
        ("max_vram_bytes_per_worker", 1 << 32),
        ("unload_when_idle", True),
        ("idle_timeout_seconds", 5.0),
        ("gpu_sharing", {"mode": "host_lease"}),
    ],
)
def test_a_removed_key_is_refused_by_name_without_fallback(
    project_root: Path, key: str, value: Any
) -> None:
    with pytest.raises(ValueError, match=rf"no longer accepts {key}\b"):
        _validate(project_root, **{key: value})


def test_a_profile_without_resources_is_refused_not_defaulted(project_root: Path) -> None:
    payload = embedding_service_payload(project_root, engine=_engine())
    del payload["embedding"]["engine"]["resources"]
    with pytest.raises(ValueError, match=r"resources|every setting explicitly"):
        RuntimeSettings.model_validate(payload)


# -- the standalone section ---------------------------------------------------------------


def test_the_example_profiles_load_as_the_embedding_service_kind(project_root: Path) -> None:
    for name in (
        "embedding.example.yaml",
        "embedding-b3.example.yaml",
        "embedding-b3-single-gpu.example.yaml",
    ):
        settings = load_runtime_settings(f"configs/services/{name}", project_root).settings
        assert isinstance(settings.embedding, EmbeddingServiceSettings)
        assert settings.embedding.engine.resources is not None


def test_the_service_kind_loader_accepts_the_example(project_root: Path, project_tmp: Path) -> None:
    resolved = load_service_settings(
        "configs/services/embedding.example.yaml", project_root, "embedding"
    )
    managed, api = assemble_embedding_service_settings(resolved)
    assert managed.resources.workers_per_gpu == 1
    assert api.enabled is True


def test_a_service_profile_with_a_foreign_section_is_refused(project_root: Path) -> None:
    payload = embedding_service_payload(project_root, engine=_engine())
    payload["dino"] = load_runtime_settings(
        "configs/services/dino.example.yaml", project_root
    ).settings.model_dump(mode="python")["dino"]
    with pytest.raises(ValueError, match="unrelated sections"):
        RuntimeSettings.model_validate(payload)


def test_an_embedding_service_owns_a_managed_binding(project_root: Path) -> None:
    external = load_runtime_settings(
        "configs/external-knowledge.example.yaml", project_root
    ).settings.model_dump(mode="python")["knowledge"]["embedding"]
    payload = embedding_service_payload(project_root)
    payload["embedding"]["engine"] = external
    with pytest.raises(ValueError, match="owns a managed_local binding"):
        RuntimeSettings.model_validate(payload)


def test_an_embedding_service_requires_its_listener(project_root: Path) -> None:
    payload = embedding_service_payload(project_root, engine=_engine(), api={"enabled": False})
    with pytest.raises(ValueError, match=r"enabled HTTP listener|enabled"):
        RuntimeSettings.model_validate(payload)


def test_the_listener_cannot_admit_more_than_the_scheduler(project_root: Path) -> None:
    engine = embedding_service_payload(project_root)["embedding"]["engine"]
    api = {"max_concurrent_requests": engine["max_concurrent_requests"] + 1}
    payload = embedding_service_payload(project_root, engine=_engine(), api=api)
    with pytest.raises(ValueError, match="admission exceeds scheduler concurrency"):
        RuntimeSettings.model_validate(payload)


def test_the_listener_deadline_cannot_undercut_inference(project_root: Path) -> None:
    engine = embedding_service_payload(project_root)["embedding"]["engine"]
    api = {"request_timeout_seconds": engine["request_timeout_seconds"] - 1.0}
    payload = embedding_service_payload(project_root, engine=_engine(), api=api)
    with pytest.raises(ValueError, match="cannot undercut inference deadline"):
        RuntimeSettings.model_validate(payload)


def test_a_profile_missing_its_section_is_unavailable(
    project_root: Path, project_tmp: Path
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    from image_correction.config import resolve_runtime_settings
    from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError

    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="unavailable"):
        assemble_embedding_service_settings(resolved)


def test_the_embedding_kind_refuses_another_kinds_profile(project_root: Path) -> None:
    with pytest.raises(ConfigurationError):
        load_service_settings("configs/services/dino.example.yaml", project_root, "embedding")


# -- the capability tables and the pure helpers ---------------------------------------------


def test_the_capability_tables_name_what_the_service_implements() -> None:
    assert EMBEDDING_CUDA_CAPABILITIES.caps == {"none"}
    assert EMBEDDING_CUDA_CAPABILITIES.shares == {"exclusive", "time_shared"}
    assert EMBEDDING_CUDA_CAPABILITIES.unloads == {"on_drain"}
    assert EMBEDDING_CUDA_CAPABILITIES.release_proofs == {"allocator_zero"}
    assert EMBEDDING_CPU_CAPABILITIES.shares == {"exclusive"}
    assert EMBEDDING_CPU_CAPABILITIES.unloads == {"on_drain"}
    assert EMBEDDING_CPU_CAPABILITIES.release_proofs == {"process_exit"}


def test_device_slots_follow_the_gpu_ids(project_root: Path) -> None:
    settings = _validate(
        project_root,
        resources={
            **_resources(gpu_ids=[1, 4]),
            "gpu_vram_budget_bytes": {1: 6 * GIB, 4: 6 * GIB},
        },
    ).embedding
    assert settings is not None and settings.engine.resources is not None
    resources = settings.engine.resources
    assert embedding_device_ids(resources) == ("CUDA1", "CUDA4")
    assert embedding_vram_budget_bytes(resources, "CUDA1") == 6 * GIB
    with pytest.raises(ValueError, match="no configured VRAM budget"):
        embedding_vram_budget_bytes(resources, "CUDA2")
    with pytest.raises(ValueError, match="no configured VRAM budget"):
        embedding_vram_budget_bytes(resources, "cuda:x")


class _Cuda:
    def __init__(self, allocated: Callable[[int], object]) -> None:
        self.memory_allocated = allocated


@pytest.mark.parametrize(
    ("allocated", "proven"),
    [(0, True), (1, False), (0.0, False), (True, False), (None, False), ("0", False)],
)
def test_the_allocator_zero_proof_fails_closed(allocated: object, proven: bool) -> None:
    assert allocator_is_zero(_Cuda(lambda _index: allocated), 0) is proven


def test_a_runtime_without_an_allocator_probe_proves_nothing() -> None:
    assert allocator_is_zero(object(), 0) is False
    assert allocator_is_zero(None, 0) is False
