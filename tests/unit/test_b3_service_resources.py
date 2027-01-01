"""R3-SERVICE-RESOURCES B3: SAM 3, the VLM and the editors on the shared ``resources`` block.

Evidence class: ``unit``. CPU only: every resource inventory, process and readiness probe
is a labelled test double; no model, GPU or network is used. Decisions 315, 364, 366, 371,
373; R-254, R-255, R-261.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_qwen_service import FakeProcess, project_paths, service_config

import image_correction.editor_service as editor_service_module
from image_correction.config import (
    EDITOR_REMOVED_RESOURCE_KEYS,
    SEGMENTATION_REMOVED_RESOURCE_KEYS,
    VISION_REMOVED_RESOURCE_KEYS,
    LocalEditorSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.local_editor import SDXL_BACKEND_ID, SdxlBackendConfig
from image_correction.paths import ProjectPaths
from image_correction.qwen_service import (
    QwenReplicaSizing,
    QwenServerSupervisor,
    QwenSizingError,
    qwen_replica_sizing,
)
from image_correction.resource_envelope import (
    DeviceMemory,
    HostMemory,
    ResourceAdmissionError,
    ResourceInventory,
    ResourceProbeError,
    evaluate_resource_envelope,
)
from image_correction.resources import weellm_budget_gb
from image_correction.sam3_adapter import sam3_adapter_config_from_settings
from image_correction.sam_count_dump import DumpRunError, adapter_configs
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
GIB = 1 << 30
MIB = 1 << 20
# Test-only evidence values (tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md): the 8 GB
# board reported 8151 MiB total, and the recorded SDXL runs reached 7,254 MiB from a <= 14 MiB
# baseline, so at least 7,240 MiB was free.
BOARD_8GB_BYTES = 8151 * MIB
RECORDED_FREE_8GB_BYTES = 7240 * MIB
# Test-only: the H200 board total of the committed host profile (unmeasured, 141 GB).
BOARD_H200_BYTES = 141_000_000_000
EIGHT_GB_PROFILES = (
    "configs/dev.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)
WEELLM_BACKENDS = frozenset({"flux2_klein_native_mask", "qwen_image_2_1"})

# Test-only: the pre-B3 GB values of every committed managed WeeLLM listener at 23a8bbd8
# (profile, route or "local", weellm_vram_budget_gb, weellm_vram_reserve_gb,
# weellm_ram_budget_gb). The pre-B3 loaders passed WeeLLM vram_budget_gb = budget - reserve
# and ram_budget_gb = ram (flux2_editor.py and qwen21_editor.py at 23a8bbd8).
PRE_B3_WEELLM = (
    ("configs/dev.yaml", "flux2-klein", 6.0, 1.0, 16.0),
    ("configs/dev.yaml", "qwen-image", 6.0, 1.0, 16.0),
    ("configs/dev.yaml", "qwen-image-2048", 6.0, 1.0, 16.0),
    ("configs/evaluation/r3-gen-8gb-correction.example.yaml", "flux2-klein", 6.0, 1.0, 8.0),
    ("configs/evaluation/r3-gen-8gb-correction.example.yaml", "qwen-image", 6.0, 1.0, 16.0),
    ("configs/evaluation/r3-gen-8gb-correction.example.yaml", "qwen-image-2048", 6.0, 1.0, 16.0),
    ("configs/evaluation/r3-gen-8gb.example.yaml", "flux2-klein", 6.0, 1.0, 8.0),
    ("configs/evaluation/r3-gen-8gb.example.yaml", "qwen-image", 6.0, 1.0, 16.0),
    ("configs/evaluation/r3-gen-8gb.example.yaml", "qwen-image-2048", 6.0, 1.0, 16.0),
    ("configs/flux2-klein-native-mask.example.yaml", "local", 6.0, 1.0, 16.0),
    ("configs/flux2-klein-native-mask.example.yaml", "flux2-klein", 6.0, 1.0, 16.0),
    ("configs/linux-h200.yaml", "flux2-klein", 64.0, 4.0, 64.0),
    ("configs/qwen-image-2-1.example.yaml", "local", 6.0, 1.0, 16.0),
    ("configs/qwen-image-2-1.example.yaml", "qwen-image", 6.0, 1.0, 16.0),
    ("configs/r1-c06-three-route-evaluation.example.yaml", "flux2-klein", 6.0, 1.0, 16.0),
    ("configs/r1-private-flux-evaluation.example.yaml", "flux2-klein", 6.0, 1.0, 16.0),
)


def _listener(profile: str, route: str) -> Any:
    editor = load_runtime_settings(profile, ROOT).settings.editor
    return editor.local if route == "local" else editor.local_services[route]


def _committed_profiles() -> list[str]:
    return sorted(
        path.relative_to(ROOT).as_posix()
        for path in tracked_configs(ROOT, "*.yaml")
        if path.parent.name not in {"artifacts", "hosts"}
    )


def _weellm_listeners(raw: object) -> list[str]:
    """Route names of the managed WeeLLM listeners in one raw profile."""

    editor = raw.get("editor") if isinstance(raw, dict) else None
    if not isinstance(editor, dict):
        return []
    found: list[str] = []
    entries = [("local", editor.get("local"))]
    entries.extend((editor.get("local_services") or {}).items())
    for name, entry in entries:
        if (
            isinstance(entry, dict)
            and entry.get("backend") in WEELLM_BACKENDS
            and entry.get("deployment_mode") == "managed_local"
        ):
            found.append(name)
    return found


@pytest.mark.parametrize(("profile", "route", "budget_gb", "reserve_gb", "ram_gb"), PRE_B3_WEELLM)
def test_weellm_receives_bit_identical_budgets_after_the_byte_migration(
    profile: str, route: str, budget_gb: float, reserve_gb: float, ram_gb: float
) -> None:
    local = _listener(profile, route)
    assert local is not None and local.resources is not None
    assert local.vram_budget_bytes is not None
    assert float.hex(weellm_budget_gb(local.vram_budget_bytes)) == float.hex(budget_gb - reserve_gb)
    assert float.hex(weellm_budget_gb(local.resources.ram_budget_bytes)) == float.hex(ram_gb)
    # Admission still needs the pre-B3 board share: the budget plus the reserve.
    assert local.resources.gpu_reserve_bytes == int(reserve_gb * GIB)
    assert local.vram_budget_bytes + local.resources.gpu_reserve_bytes == int(budget_gb * GIB)


def test_the_equality_table_covers_every_committed_weellm_listener() -> None:
    committed = {
        (profile, route)
        for profile in _committed_profiles()
        for route in _weellm_listeners(yaml.safe_load((ROOT / profile).read_text(encoding="utf-8")))
    }
    assert committed == {(profile, route) for profile, route, *_ in PRE_B3_WEELLM}


@given(st.integers(min_value=1, max_value=(1 << 53) - 1))
def test_the_weellm_gib_float_is_exact_for_every_byte_budget(value: int) -> None:
    """Invariant: dividing by 2**30 loses no byte below 2**53 (the float mantissa)."""

    converted = weellm_budget_gb(value)
    assert converted is not None and int(converted * GIB) == value
    assert weellm_budget_gb(None) is None


def _gpu_sections(settings: RuntimeSettings) -> list[tuple[str, Any]]:
    """Every managed CUDA ``resources`` block of the B3 services in one profile."""

    sections: list[tuple[str, Any]] = []
    for name, section in (("vision", settings.vision), ("segmentation", settings.segmentation)):
        if section is not None and section.resources is not None:
            sections.append((name, section.resources))
    listeners = [("editor.local", settings.editor.local)]
    listeners.extend(settings.editor.local_services.items())
    for name, local in listeners:
        if local is not None and local.resources is not None:
            sections.append((name, local.resources))
    return [(name, block) for name, block in sections if block.device == "cuda"]


@pytest.mark.parametrize("profile", EIGHT_GB_PROFILES)
def test_the_8gb_working_set_stays_admitted_on_the_recorded_free_vram(profile: str) -> None:
    """PM Q2: no configuration that runs today is refused on the measured 8 GB board."""

    settings = load_runtime_settings(profile, ROOT).settings
    sections = _gpu_sections(settings)
    assert {"vision", "segmentation", "editor.local", "flux2-klein"} <= {n for n, _ in sections}
    for name, resources in sections:
        for gpu, budget in resources.gpu_vram_budget_bytes.items():
            need = budget + resources.gpu_reserve_bytes
            assert need <= RECORDED_FREE_8GB_BYTES, name
            # Host RAM is not what this checks: the double gives each worker its budget.
            host = HostMemory(64 * GIB, 64 * GIB)
            admitted = evaluate_resource_envelope(
                ResourceInventory(
                    host, (DeviceMemory(gpu, BOARD_8GB_BYTES, RECORDED_FREE_8GB_BYTES),)
                ),
                selected_device_ids=(gpu,),
                worker_ram_budget_bytes=resources.ram_budget_bytes,
                device_vram_budget_bytes=budget,
                device_vram_reserve_bytes=resources.gpu_reserve_bytes,
                host_worker_count=1,
            )
            assert admitted.effective_device_vram_bytes == need
            with pytest.raises(ResourceAdmissionError, match="available GPU VRAM"):
                evaluate_resource_envelope(
                    ResourceInventory(host, (DeviceMemory(gpu, BOARD_8GB_BYTES, need - 1),)),
                    selected_device_ids=(gpu,),
                    worker_ram_budget_bytes=resources.ram_budget_bytes,
                    device_vram_budget_bytes=budget,
                    device_vram_reserve_bytes=resources.gpu_reserve_bytes,
                    host_worker_count=1,
                )


def test_the_sdxl_8gb_free_check_is_the_measured_seven_gib() -> None:
    """PM Q2: SDXL needs exactly its 7 GiB budget free (reserve 0), under the recorded free."""

    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local
    assert local is not None and local.resources is not None
    assert (local.vram_budget_bytes, local.resources.gpu_reserve_bytes) == (7 * GIB, 0)
    assert local.resources.cap == "allocator_fraction"
    assert 7 * GIB <= RECORDED_FREE_8GB_BYTES < BOARD_8GB_BYTES


def test_the_h200_profile_fits_its_board() -> None:
    settings = load_runtime_settings("configs/linux-h200.yaml", ROOT).settings
    sections = _gpu_sections(settings)
    assert sections
    for name, resources in sections:
        for budget in resources.gpu_vram_budget_bytes.values():
            assert budget + resources.gpu_reserve_bytes <= BOARD_H200_BYTES, name


def _dev_payload() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    return raw


def _sections(payload: dict[str, Any], section: str) -> list[dict[str, Any]]:
    """The raw blocks one change applies to (dev's ``editor.local`` mirrors its sdxl entry)."""

    editor = payload["editor"]
    if section == "sdxl":
        blocks = [editor["local"], editor["local_services"]["sdxl"]]
        # A YAML anchor may make both one object: change it once.
        return blocks[:1] if blocks[0] is blocks[1] else blocks
    if section in editor["local_services"]:
        return [editor["local_services"][section]]
    return [payload[section]]


@pytest.mark.parametrize(
    ("section", "change", "message"),
    [
        # PM Q1: heavy models allow exclusive or time_shared and refuse budgeted.
        ("segmentation", {"share": "budgeted"}, "budgeted"),
        ("vision", {"share": "budgeted"}, "budgeted"),
        ("sdxl", {"share": "budgeted"}, "budgeted"),
        ("flux2-klein", {"share": "budgeted"}, "budgeted"),
        ("qwen-image", {"share": "budgeted"}, "budgeted"),
        # The VLM sizes only (cap none); the watcher cap is batch B5.
        ("vision", {"cap": "watcher"}, "cap=watcher"),
        ("vision", {"cap": "allocator_fraction"}, "cap=allocator_fraction"),
        # SAM 3 and SDXL children set the allocator fraction; WeeLLM takes the library budget.
        ("segmentation", {"cap": "none"}, "cap=none"),
        ("sdxl", {"cap": "library_budget"}, "cap=library_budget"),
        ("flux2-klein", {"cap": "allocator_fraction"}, "cap=allocator_fraction"),
        (
            "segmentation",
            {
                "lifecycle": {
                    "unload": "on_drain",
                    "idle_timeout_seconds": None,
                    "release_proof": "allocator_zero",
                }
            },
            "release_proof",
        ),
    ],
)
def test_a_resource_choice_the_service_cannot_honour_is_refused(
    section: str, change: dict[str, Any], message: str
) -> None:
    payload = _dev_payload()
    for block in _sections(payload, section):
        block["resources"].update(copy.deepcopy(change))
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("section", "label", "key"),
    [
        *(("vision", "vision", key) for key in sorted(VISION_REMOVED_RESOURCE_KEYS)),
        *(
            ("segmentation", "segmentation", key)
            for key in sorted(SEGMENTATION_REMOVED_RESOURCE_KEYS)
        ),
        *(("flux2-klein", "local editor", key) for key in sorted(EDITOR_REMOVED_RESOURCE_KEYS)),
    ],
)
def test_every_removed_resource_key_is_refused_by_name(section: str, label: str, key: str) -> None:
    """PM Q3: a pre-B3 key is never silently ignored, whatever its value."""

    payload = _dev_payload()
    for block in _sections(payload, section):
        block[key] = None
    with pytest.raises(ValidationError, match=f"{label} no longer accepts {key}"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("section", ["vision", "segmentation", "sdxl", "flux2-klein"])
@pytest.mark.parametrize("key", ["resources", "gpu_lease"])
def test_a_missing_resources_or_lease_block_is_refused(section: str, key: str) -> None:
    payload = _dev_payload()
    for block in _sections(payload, section):
        del block[key]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("section", "change", "message"),
    [
        ("segmentation", {"ram_budget_bytes": 0}, "positive"),
        ("segmentation", {"gpu_vram_budget_bytes": {0: 0}}, "positive"),
        ("vision", {"ram_budget_bytes": 1.5}, "ram_budget_bytes"),
        ("vision", {"gpu_vram_budget_bytes": {0: 3.0 * GIB}}, "integer"),
        ("sdxl", {"gpu_vram_budget_bytes": {1: 7 * GIB}}, "keys must equal gpu_ids"),
        # cd343b60 (decisions 628-633) removed the WeeLLM deployment floors.
        ("flux2-klein", {"gpu_reserve_bytes": -1}, "gpu_reserve_bytes"),
        ("flux2-klein", {"gpu_vram_budget_bytes": {0: 0}}, "positive"),
        ("flux2-klein", {"ram_budget_bytes": 0}, "positive"),
    ],
)
def test_an_invalid_byte_budget_is_refused(
    section: str, change: dict[str, Any], message: str
) -> None:
    payload = _dev_payload()
    for block in _sections(payload, section):
        block["resources"].update(copy.deepcopy(change))
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(payload)


def test_budgets_above_the_removed_ceilings_are_accepted() -> None:
    """Decision 315: no source ceiling; a profile may declare any positive byte budget."""

    payload = _dev_payload()
    huge = {"gpu_vram_budget_bytes": {0: 1 << 50}, "ram_budget_bytes": 1 << 50}
    for section in ("vision", "segmentation", "sdxl", "flux2-klein"):
        for block in _sections(payload, section):
            block["resources"].update(copy.deepcopy(huge))
    settings = RuntimeSettings.model_validate(payload)
    assert settings.segmentation is not None and settings.segmentation.resources is not None
    assert settings.segmentation.resources.ram_budget_bytes == 1 << 50
    flux = settings.editor.local_services["flux2-klein"]
    assert flux.vram_budget_bytes == 1 << 50


def test_non_default_sam3_resources_reach_the_adapter_config() -> None:
    payload = _dev_payload()
    payload["segmentation"]["resources"].update(
        gpu_vram_budget_bytes={0: 5 * GIB}, gpu_reserve_bytes=2 * GIB, ram_budget_bytes=6 * GIB
    )
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), ROOT)
    config = sam3_adapter_config_from_settings(resolved)
    assert (config.device, config.vram_budget_bytes, config.vram_reserve_bytes) == (
        "cuda:0",
        5 * GIB,
        2 * GIB,
    )
    assert config.ram_budget_bytes == 6 * GIB


def _dump_profile(device: str, gpu_ids: tuple[int, ...]) -> Any:
    """Test double of a loaded sweep profile: only the fields ``adapter_configs`` reads."""

    dump = SimpleNamespace(device=device, gpu_ids=gpu_ids, dtype="float32", floor_threshold=0.2)
    return SimpleNamespace(profile=SimpleNamespace(dump=dump))


def test_the_count_dump_takes_each_device_budget_from_segmentation_resources() -> None:
    """Regression (B3): a CPU dump of a CUDA profile carried the CUDA budgets and failed."""

    runtime = load_runtime_settings("configs/dev.yaml", ROOT)
    segmentation = runtime.settings.segmentation
    assert segmentation is not None and segmentation.resources is not None
    resources = segmentation.resources
    (cpu,) = adapter_configs(runtime, _dump_profile("cpu", ()))
    assert (cpu.device, cpu.vram_budget_bytes, cpu.vram_reserve_bytes) == ("cpu", None, None)
    assert cpu.ram_budget_bytes == resources.ram_budget_bytes
    (gpu,) = adapter_configs(runtime, _dump_profile("cuda", (0,)))
    assert (gpu.device, gpu.vram_budget_bytes, gpu.vram_reserve_bytes) == (
        "cuda:0",
        resources.gpu_vram_budget_bytes[0],
        resources.gpu_reserve_bytes,
    )
    with pytest.raises(DumpRunError, match=r"no GPU budget for the dump GPUs \[1\]"):
        adapter_configs(runtime, _dump_profile("cuda", (0, 1)))
    # Mutant M7 (B3): each GPU keeps its own budget, never the first GPU's. Test-only:
    # an unvalidated copy stands for a profile with two differently sized GPUs.
    two = resources.model_copy(
        update={"gpu_ids": (0, 1), "gpu_vram_budget_bytes": {0: 3 * GIB, 1: 2 * GIB}}
    )
    settings = runtime.settings.model_copy(
        update={"segmentation": segmentation.model_copy(update={"resources": two})}
    )
    configs = adapter_configs(replace(runtime, settings=settings), _dump_profile("cuda", (1, 0)))
    assert [(item.device, item.vram_budget_bytes) for item in configs] == [
        ("cuda:1", 2 * GIB),
        ("cuda:0", 3 * GIB),
    ]


def test_non_default_vlm_resources_reach_the_replica_sizing() -> None:
    payload = _dev_payload()
    payload["vision"]["resources"].update(
        gpu_vram_budget_bytes={0: 2 * GIB}, gpu_reserve_bytes=3 * MIB, ram_budget_bytes=5 * GIB
    )
    vision = RuntimeSettings.model_validate(payload).vision
    assert vision is not None
    sizing = qwen_replica_sizing(vision, (0,), lambda *_: pytest.fail("not probed here"))
    assert sizing.vram_budget_bytes == {0: 2 * GIB}
    assert (sizing.vram_reserve_bytes, sizing.ram_budget_bytes) == (3 * MIB, 5 * GIB)
    assert sizing.probe_timeout_seconds == vision.resource_probe_timeout_seconds


def _sizing(free: int, host_available: int = 8 * GIB, *, after: int | None = None) -> Any:
    """A sizing check over a test-double inventory; ``after`` is the free VRAM once ready."""

    states = iter((free, free if after is None else after))
    probes: list[tuple[float, bool]] = []

    def probe(timeout: float, include_gpus: bool) -> ResourceInventory:
        probes.append((timeout, include_gpus))
        return ResourceInventory(
            HostMemory(16 * GIB, host_available), (DeviceMemory(0, 8 * GIB, next(states)),)
        )

    sizing = QwenReplicaSizing(
        gpu_ids=(0,),
        vram_budget_bytes={0: 3 * GIB},
        vram_reserve_bytes=GIB,
        ram_budget_bytes=4 * GIB,
        probe_timeout_seconds=2.5,
        inventory_probe=probe,
    )
    return sizing, probes


def test_the_vlm_sizing_check_admits_exactly_budget_plus_reserve() -> None:
    sizing, probes = _sizing(4 * GIB)
    assert sizing.admit() == {0: 4 * GIB}
    assert probes == [(2.5, True)]
    for free, host in ((4 * GIB - 1, 8 * GIB), (8 * GIB, 4 * GIB - 1)):
        refused, _ = _sizing(free, host)
        with pytest.raises(QwenSizingError) as caught:
            refused.admit()
        assert caught.value.reason == "resource_limited"


def test_the_vlm_sizing_check_refuses_a_replica_above_its_budget() -> None:
    within, _ = _sizing(8 * GIB, after=4 * GIB)
    within.verify(within.admit())
    over, _ = _sizing(8 * GIB, after=4 * GIB - 1)
    with pytest.raises(QwenSizingError) as caught:
        over.verify(over.admit())
    assert caught.value.reason == "vlm_budget_exceeded"


@pytest.mark.parametrize(("free", "after", "spawned"), [(4 * GIB - 1, None, 0), (8 * GIB, 1, 1)])
def test_the_supervisor_sizes_before_spawn_and_after_readiness(
    project_tmp: Path, free: int, after: int | None, spawned: int
) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    launches: list[tuple[str, ...]] = []

    def factory(command: tuple[str, ...], **_: object) -> FakeProcess:
        launches.append(command)
        return fake

    sizing, _ = _sizing(free, after=after)
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=factory,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
        sizing=sizing,
    )
    with pytest.raises(QwenSizingError):
        supervisor.start()
    assert len(launches) == spawned
    assert not supervisor.running
    if spawned:
        # A replica refused after readiness is stopped, not left running.
        assert fake.events == ["terminate", "wait:0.5"]


@pytest.mark.parametrize("failing_call", [1, 2])
def test_a_failing_resource_probe_is_a_sizing_error_and_stops_the_child(
    project_tmp: Path, failing_call: int
) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    spawned: list[object] = []
    calls: list[int] = []

    def factory(*_args: object, **_kwargs: object) -> FakeProcess:
        spawned.append(fake)
        return fake

    def probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
        calls.append(1)
        if len(calls) == failing_call:
            raise ResourceProbeError("NVIDIA GPU inventory probe failed.")
        return ResourceInventory(
            HostMemory(16 * GIB, 8 * GIB), (DeviceMemory(0, 8 * GIB, 8 * GIB),)
        )

    sizing = QwenReplicaSizing(
        gpu_ids=(0,),
        vram_budget_bytes={0: 3 * GIB},
        vram_reserve_bytes=GIB,
        ram_budget_bytes=4 * GIB,
        probe_timeout_seconds=2.5,
        inventory_probe=probe,
    )
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=factory,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
        sizing=sizing,
    )
    # Callers map only ``QwenServiceError``; a raw ``ResourceProbeError`` would escape them.
    with pytest.raises(QwenSizingError) as caught:
        supervisor.start()
    assert caught.value.reason == "resource_limited"
    assert len(spawned) == failing_call - 1
    assert not supervisor.running
    if spawned:
        assert fake.events == ["terminate", "wait:0.5"]


def test_non_default_sdxl_resources_reach_the_backend_and_process_config(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = load_runtime_settings("configs/dev.yaml", project_root)
    configured = profile.settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    payload["resources"].update(
        gpu_vram_budget_bytes={0: 6 * GIB},
        gpu_reserve_bytes=GIB,
        ram_budget_bytes=5 * GIB,
        cpu_threads=3,
    )
    local = LocalEditorSettings.model_validate(payload)
    # Labelled double: an owned root whose snapshot directory exists; no weights are read.
    snapshot = project_tmp / "models" / "sdxl"
    snapshot.mkdir(parents=True)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(project_tmp),
        settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
    )
    monkeypatch.setattr(
        editor_service_module, "verify_sdxl_inpaint_snapshot", lambda *_args, **_kwargs: snapshot
    )
    envelope = editor_service_module.editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=lambda _timeout, include_gpus: ResourceInventory(
            HostMemory(16 * GIB, 16 * GIB),
            (DeviceMemory(0, 8 * GIB, 7 * GIB),) if include_gpus else (),
        ),
    )
    registry = editor_service_module._registry_factory_from_settings(
        resolved, resource_envelope=envelope
    )(0)
    try:
        adapter = registry.resolve(SDXL_BACKEND_ID)
        backend = adapter.config.backend
        assert isinstance(backend, SdxlBackendConfig)
        assert (backend.vram_budget_bytes, backend.vram_reserve_bytes) == (6 * GIB, GIB)
        assert adapter.config.cpu_threads == 3
        # PM Q3: SDXL RAM is checked at admission only (the child memory cap is a residual).
        assert adapter.config.max_process_rss_bytes is None
        assert envelope.per_worker_host_ram_bytes == 5 * GIB
    finally:
        registry.unload()
