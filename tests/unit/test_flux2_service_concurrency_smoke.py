"""CPU contracts for FLUX service-request concurrency evidence."""

from __future__ import annotations

import io
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image

import image_correction.editor_service as service_module
import image_correction.flux2_service_concurrency_smoke as smoke_module
from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.contracts import ImageSize
from image_correction.editor_concurrency_smoke import _request
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    ImageDescriptor,
    ImagePayload,
    ImageRole,
    RawCandidateProvenance,
)
from image_correction.editor_service import EditorManagedService
from image_correction.flux2_artifacts import Flux2ArtifactBundle
from image_correction.flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_RUNTIME_REVISION,
    Flux2BackendConfig,
)
from image_correction.flux2_service_concurrency_smoke import (
    Flux2ServiceConcurrencyError,
    Flux2ServiceReport,
    _qualification_capabilities,
    _qualification_timeouts,
    _run_callers,
)
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem
from image_correction.paths import ProjectPaths
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from image_correction.resource_settings import ResourceSettings
from tests.config_factories import (
    gguf_package_identity,
    make_editor_service_config,
    safetensors_package_identity,
)
from tests.support.resource_profiles import resource_block

FLUX_IDENTITY = gguf_package_identity("flux2_klein_native_mask")


def _base(**changes: object) -> object:
    return SimpleNamespace(
        provider_id=FLUX_IDENTITY.provider_id,
        model_id=FLUX_IDENTITY.model_id,
        package_identity=changes.get("package_identity", FLUX_IDENTITY),
        model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
        runtime_revision=FLUX2_RUNTIME_REVISION,
        mask_convention="white pixels identify editable source pixels",
        implementation_sha256="b" * 64,
        config_sha256="c" * 64,
        source_file="source.png",
        source_width=64,
        source_height=64,
    )


def _png(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_default_service_factory_forwards_the_probe_and_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    observed: dict[str, object] = {}

    def probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
        raise AssertionError("the forwarding test must not execute the probe")

    def factory(*args: object, **kwargs: object) -> object:
        observed["args"] = args
        observed["kwargs"] = kwargs
        return sentinel

    monkeypatch.setattr(
        smoke_module,
        "editor_service_for_concurrency_qualification_from_settings",
        factory,
    )
    result = smoke_module._default_service_factory(
        object(),
        object(),  # type: ignore[arg-type]
        lambda _observation: None,
        package_identity=FLUX_IDENTITY,
        resource_inventory_probe=probe,
    )

    assert result is sentinel
    assert observed["kwargs"]["resource_inventory_probe"] is probe  # type: ignore[index]
    # R2 P4a R1: the gate compares the base report's full package identity.
    assert observed["kwargs"]["package_identity"] is FLUX_IDENTITY  # type: ignore[index]


class _Backend:
    backend_id = "flux2_klein_native_mask"

    def __init__(self) -> None:
        self.called = threading.Event()
        self.unloaded = 0

    def compatibility_key(self, _request: object) -> str:
        return "compatible"

    def edit_batch(self, work_items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
        assert len(work_items) == 2
        self.called.set()
        time.sleep(0.03)
        return tuple(_candidate(item.request) for item in work_items)

    def unload(self) -> None:
        self.unloaded += 1


def _candidate(request: object) -> EditorResult:
    source = request.source
    descriptor = ImageDescriptor(
        image_id=f"candidate-{request.request_id}",
        role=ImageRole.CANDIDATE,
        sha256=source.descriptor.sha256,
        media_type=source.descriptor.media_type,
        size=source.descriptor.size,
        byte_count=source.descriptor.byte_count,
    )
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=ImagePayload(descriptor=descriptor, data=source.data),
        provenance=RawCandidateProvenance(
            provenance_id=f"provenance-{request.request_id}",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            raw_candidate_image_id=descriptor.image_id,
            raw_candidate_sha256=descriptor.sha256,
            raw_candidate_byte_count=descriptor.byte_count,
            raw_candidate_retained=True,
            client_postprocessing="none",
        ),
    )


def test_two_independent_callers_enter_actual_managed_service_batch() -> None:
    base = _base()
    capabilities = _qualification_capabilities(
        base,  # type: ignore[arg-type]
        "a" * 64,
        reference_manifest_required=True,
    )
    backend = _Backend()
    observations: list[object] = []
    config = make_editor_service_config(
        max_image_bytes=10_000,
        max_image_pixels=4_096,
        max_request_body_bytes=20_000,
        max_output_bytes=10_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.02,
        request_deadline_seconds=1.0,
        worker_startup_timeout_seconds=2.0,
        worker_count=1,
        shutdown_timeout_seconds=1.0,
    )

    def registry_factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(backend)
        return registry

    service = EditorManagedService.for_concurrency_qualification(
        config, capabilities, registry_factory, batch_observer=observations.append
    )
    source = _png((1, 2, 3))
    mask = _png((255, 255, 255))
    requests = (
        _request(
            "flux-service-concurrency-a", source, mask, ImageSize(width=64, height=64), capabilities
        ),
        _request(
            "flux-service-concurrency-b", source, mask, ImageSize(width=64, height=64), capabilities
        ),
    )
    try:
        callers, results = _run_callers(service, requests, join_timeout_seconds=1.0)
        snapshot = service.snapshot()
    finally:
        service.close()

    assert backend.called.is_set()
    assert {item.request_id for item in callers} == {
        "flux-service-concurrency-a",
        "flux-service-concurrency-b",
    }
    assert set(results) == {item.request_id for item in requests}
    assert snapshot.admitted == 2 and snapshot.completed == 2
    assert snapshot.max_batch_size == 2 and snapshot.max_active_batches == 1
    assert len(observations) == 1
    assert set(observations[0].request_ids) == set(results)
    assert backend.unloaded == 2


def test_reference_enabled_profile_qualifies_only_no_reference_base_authority() -> None:
    capabilities = _qualification_capabilities(
        _base(),  # type: ignore[arg-type]
        "a" * 64,
        reference_manifest_required=True,
    )
    backend = _Backend()
    observations: list[object] = []
    config = make_editor_service_config(
        max_image_bytes=10_000,
        max_image_pixels=4_096,
        max_request_body_bytes=20_000,
        max_output_bytes=10_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.02,
        request_deadline_seconds=1.0,
        worker_startup_timeout_seconds=2.0,
        worker_count=1,
        shutdown_timeout_seconds=1.0,
        reference_evaluation_enabled=True,
        reference_hard_limit=2,
        reference_soft_limit=1,
        reference_overflow_mode="warning",
        max_total_reference_pixels=8_192,
    )

    def registry_factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(backend)
        return registry

    with pytest.raises(ValueError, match="exact evidence-bound capability"):
        EditorManagedService(config, capabilities, registry_factory)
    with pytest.raises(ValueError, match="exact evidence-bound capability"):
        EditorManagedService.for_concurrency_qualification(
            # Above the documented Klein limit 4 (R3-ADD-OPTIONS artifact bound).
            replace(config, reference_hard_limit=5),
            capabilities,
            registry_factory,
            batch_observer=observations.append,
        )

    service = EditorManagedService.for_concurrency_qualification(
        config, capabilities, registry_factory, batch_observer=observations.append
    )
    source = _png((1, 2, 3))
    mask = _png((255, 255, 255))
    requests = tuple(
        _request(request_id, source, mask, ImageSize(width=64, height=64), capabilities)
        for request_id in ("flux-reference-profile-a", "flux-reference-profile-b")
    )
    try:
        callers, results = _run_callers(service, requests, join_timeout_seconds=1.0)
        assert len(callers) == 2 and len(results) == 2
        assert len(observations) == 1
        assert set(observations[0].request_ids) == set(results)
        with pytest.raises(ValueError, match="qualification-only"):
            service_module.create_editor_app(service)
    finally:
        service.close()
    assert not service.model_resident


def test_caller_failure_is_propagated_without_an_unhandled_thread() -> None:
    class FailingService:
        def edit(self, _request: object) -> EditorResult:
            raise RuntimeError("fixture failure")

    base = _base()
    capabilities = _qualification_capabilities(
        base,  # type: ignore[arg-type]
        "a" * 64,
        reference_manifest_required=True,
    )
    source = _png((1, 2, 3))
    mask = _png((255, 255, 255))
    requests = tuple(
        _request(
            f"flux-service-concurrency-{suffix}",
            source,
            mask,
            ImageSize(width=64, height=64),
            capabilities,
        )
        for suffix in ("a", "b")
    )

    with pytest.raises(Flux2ServiceConcurrencyError, match="caller failed") as caught:
        _run_callers(FailingService(), requests, join_timeout_seconds=1.0)  # type: ignore[arg-type]

    assert isinstance(caught.value.__cause__, RuntimeError)


def test_flux_report_rejects_sequential_callers() -> None:
    caller = {
        "request_id": "flux-service-concurrency-a",
        "submitted_monotonic": 1.0,
        "completed_monotonic": 2.0,
        "outcome": "completed",
    }
    payload = {
        "schema_version": "0.1",
        "evidence_type": "cpu_contract",
        "test": "flux2_service_concurrency",
        "passed": True,
        "production_capability_minted": False,
        "backend_id": "flux2_klein_native_mask",
        "provider_id": "weellm_diffusers",
        "model_id": "flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
        "model_revision": "e7b7dc27f91deacad38e78976d1f2b499d76a294",
        "runtime_revision": FLUX2_RUNTIME_REVISION,
        "package_identity": FLUX_IDENTITY.model_dump(mode="python"),
        "base_report_sha256": "a" * 64,
        "base_implementation_sha256": "b" * 64,
        "base_config_sha256": "c" * 64,
        "service_implementation_sha256": "d" * 64,
        "service_config_sha256": "e" * 64,
        "callers": [
            caller,
            {
                **caller,
                "request_id": "flux-service-concurrency-b",
                "submitted_monotonic": 3.0,
                "completed_monotonic": 4.0,
            },
        ],
        "batches": [
            {
                "slot": 0,
                "request_ids": ["flux-service-concurrency-a", "flux-service-concurrency-b"],
                "started_monotonic": 1.0,
                "ended_monotonic": 2.0,
                "outcome": "completed",
            }
        ],
        "candidates": [
            {
                "request_id": "flux-service-concurrency-a",
                "candidate_image_id": "a",
                "candidate_sha256": "a" * 64,
                "candidate_byte_count": 1,
                "media_type": "image/png",
                "width": 1,
                "height": 1,
                "output_file": "candidate-service-a.png",
                "raw_candidate_retained": True,
            },
            {
                "request_id": "flux-service-concurrency-b",
                "candidate_image_id": "b",
                "candidate_sha256": "b" * 64,
                "candidate_byte_count": 1,
                "media_type": "image/png",
                "width": 1,
                "height": 1,
                "output_file": "candidate-service-b.png",
                "raw_candidate_retained": True,
            },
        ],
        "independent_admission_observed": True,
        "compatible_two_request_batch_observed": True,
        "scheduler_admitted": 2,
        "scheduler_completed": 2,
        "scheduler_rejected": 0,
        "scheduler_max_active_batches": 1,
        "scheduler_max_batch_size": 2,
        "resources": {
            "scheduler_worker_count_after": 0,
            "model_resident_after": False,
            "service_closed": True,
            "cleanup_verified": True,
            "resource_returned": True,
            "workers": [
                {
                    "slot": 0,
                    "generation": 1,
                    "generations_reaped": 1,
                    "compute_child_alive": False,
                    "compute_child_reaped": True,
                    "cleanup_verified": True,
                    "healthy": True,
                    "io_worker_alive": False,
                    "last_startup_seconds": 0.25,
                    "last_inference_seconds": 0.5,
                }
            ],
        },
        "cloud_called": False,
        "credential_loaded": False,
    }

    with pytest.raises(ValueError, match="did not overlap"):
        Flux2ServiceReport.model_validate(payload)
    # R2 P4a (D3): the labels belong to the recorded package identity.
    other = safetensors_package_identity("flux2_klein_native_mask")
    with pytest.raises(ValueError, match="served labels differ"):
        Flux2ServiceReport.model_validate(
            {**payload, "package_identity": other.model_dump(mode="python")}
        )

    payload["callers"][1]["submitted_monotonic"] = 1.1
    payload["callers"][1]["completed_monotonic"] = 2.1
    payload["resources"]["cleanup_verified"] = False
    with pytest.raises(ValueError):
        Flux2ServiceReport.model_validate(payload)


def test_flux_service_timeouts_are_derived_from_profile_values() -> None:
    local = SimpleNamespace(
        # Startup (7) plus inference (10): callers may wait for a cold worker start.
        end_to_end_deadline_seconds=17.0,
        worker_shutdown_seconds=2.0,
        worker_kill_seconds=3.0,
        batch_window_milliseconds=25,
    )

    assert _qualification_timeouts(local) == (22.025, 5.0)
    local.worker_kill_seconds = 0
    with pytest.raises(Flux2ServiceConcurrencyError, match="timeout settings"):
        _qualification_timeouts(local)


def test_flux_qualification_registry_uses_the_normal_backend_identity(
    project_tmp, project_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = project_tmp / "models" / "components"
    transformer = project_tmp / "models" / "transformer.gguf"
    text_encoder = project_tmp / "models" / "text.gguf"
    snapshot.mkdir(parents=True)
    transformer.write_bytes(b"fixture")
    text_encoder.write_bytes(b"fixture")
    profile = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    configured = profile.settings.editor.local
    assert configured is not None
    settings = LocalEditorSettings.model_validate(configured.model_dump(mode="python"))
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(project_tmp),
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )
    monkeypatch.setattr(
        service_module,
        "verify_flux2_artifact_bundle",
        lambda *_args, **_kwargs: Flux2ArtifactBundle(snapshot, transformer, text_encoder),
    )

    gib = 1 << 30
    envelope = service_module.editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=lambda _timeout, include_gpus: ResourceInventory(
            host=HostMemory(32 * gib, 32 * gib),
            devices=(DeviceMemory(0, 16 * gib, 16 * gib),) if include_gpus else (),
        ),
    )
    normal = service_module._registry_factory_from_settings(
        resolved,
        resource_envelope=envelope,
    )(0)
    qualification = service_module._registry_factory_from_settings(
        resolved,
        qualification_only=True,
        resource_envelope=envelope,
    )(0)
    normal_backend = normal.resolve(FLUX2_BACKEND_ID).config.backend
    qualification_backend = qualification.resolve(FLUX2_BACKEND_ID).config.backend

    assert isinstance(normal_backend, Flux2BackendConfig)
    assert normal_backend == qualification_backend
    assert not hasattr(normal_backend, "private_evaluation_only")
    with pytest.raises(ValueError, match="qualification mode"):
        service_module._registry_factory_from_settings(
            resolved,
            qualification_only=1,  # type: ignore[arg-type]
            resource_envelope=envelope,
        )
    normal.unload()
    qualification.unload()


def test_two_flux_workers_each_receive_the_per_worker_host_budget(
    project_tmp, project_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = project_tmp / "models" / "components"
    transformer = project_tmp / "models" / "transformer.gguf"
    text_encoder = project_tmp / "models" / "text.gguf"
    snapshot.mkdir(parents=True)
    transformer.write_bytes(b"fixture")
    text_encoder.write_bytes(b"fixture")
    profile = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    configured = profile.settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    gib = 1 << 30
    # B3: ram_budget_bytes is per worker, so two workers need twice the host RAM.
    budget = payload["resources"]["gpu_vram_budget_bytes"][0]
    payload["resources"].update(
        gpu_ids=[0, 1], gpu_vram_budget_bytes={0: budget, 1: budget}, ram_budget_bytes=8 * gib
    )
    settings = LocalEditorSettings.model_validate(payload)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(project_tmp),
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )
    monkeypatch.setattr(
        service_module,
        "verify_flux2_artifact_bundle",
        lambda *_args, **_kwargs: Flux2ArtifactBundle(snapshot, transformer, text_encoder),
    )

    envelope = service_module.editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=lambda _timeout, include_gpus: ResourceInventory(
            host=HostMemory(20 * gib, 20 * gib),
            devices=(
                DeviceMemory(0, 8 * gib, 8 * gib),
                DeviceMemory(1, 8 * gib, 8 * gib),
            )
            if include_gpus
            else (),
        ),
    )
    factory = service_module._registry_factory_from_settings(
        resolved,
        resource_envelope=envelope,
    )
    registries = (factory(0), factory(1))
    try:
        for slot, registry in enumerate(registries):
            adapter = registry.resolve(FLUX2_BACKEND_ID)
            backend = adapter.config.backend
            assert isinstance(backend, Flux2BackendConfig)
            assert backend.gpu_id == slot
            assert backend.ram_budget_bytes == 8 * gib
            assert adapter.config.max_process_rss_bytes == 8 * gib
    finally:
        for registry in registries:
            registry.unload()


@pytest.mark.parametrize("rejected", [0, 1])
def test_flux_service_orchestration_and_report_validation_are_cpu_bound(
    project_tmp, monkeypatch: pytest.MonkeyPatch, rejected: int
) -> None:
    from image_correction.flux2_service_concurrency_smoke import (
        run_flux2_service_concurrency_qualification,
    )
    from image_correction.flux2_service_concurrency_smoke import (
        validate_flux2_service_concurrency_report as validate_report,
    )

    root = project_tmp / "root"
    runs = root / "runs"
    runs.mkdir(parents=True)
    base_path = runs / "base.json"
    base_path.write_bytes(b"private-base")
    (runs / "source.png").write_bytes(_png((1, 2, 3)))
    (runs / "mask-batch_a.png").write_bytes(_png((255, 255, 255)))
    (runs / "mask-batch_b.png").write_bytes(_png((255, 255, 255)))
    output = runs / "service-output"
    local = SimpleNamespace(
        deployment_mode="managed_local",
        reference_manifest_required=True,
        backend="flux2_klein_native_mask",
        max_concurrent_requests=2,
        max_batch_size=2,
        allow_tf32=False,
        request_deadline_seconds=1.0,
        worker_startup_timeout_seconds=2.0,
        end_to_end_deadline_seconds=3.0,
        worker_shutdown_seconds=0.5,
        worker_kill_seconds=0.5,
        batch_window_milliseconds=20,
        resource_probe_timeout_seconds=1.0,
        resources=ResourceSettings.model_validate(
            resource_block(
                (0,),
                vram=5 << 30,
                reserve=1 << 30,
                ram=16 << 30,
                cpu_threads=1,
                cap="library_budget",
                release_proof="process_exit",
            )
        ),
        gpu_ids=(0,),
        max_gpu_workers=1,
        max_cpu_workers=1,
        vram_budget_bytes=5 << 30,
    )
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(root),
        settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
    )
    base = _base()
    monkeypatch.setattr(smoke_module, "validate_flux2_qualification_report", lambda *_: base)
    monkeypatch.setattr(smoke_module, "_service_implementation_sha256", lambda: "d" * 64)
    monkeypatch.setattr(
        "image_correction.flux2_service_concurrency_smoke._service_config_sha256",
        lambda _resolved: "e" * 64,
    )

    class Service:
        def __init__(self, capabilities: object, observer: object) -> None:
            self.capabilities = capabilities
            self.observer = observer
            self.arrivals: list[object] = []
            self.lock = threading.Lock()
            self.barrier = threading.Barrier(2)
            self._closed = False

        @property
        def closed(self) -> bool:
            return self._closed

        @property
        def model_resident(self) -> bool:
            return False

        def snapshot(self):
            from image_correction.concurrency import ConcurrencySnapshot

            if not self.arrivals:
                return ConcurrencySnapshot(0, 0, 0, 0, 0, 0, 0, 0)
            return ConcurrencySnapshot(2, 2, 0, 0, 0, 0, 1, 2)

        def edit(self, request: object, *, timeout_seconds: float | None = None) -> EditorResult:
            del timeout_seconds
            with self.lock:
                self.arrivals.append(request)
            self.barrier.wait(timeout=1.0)
            with self.lock:
                if len(self.arrivals) == 2:
                    self.observer(
                        service_module.EditorBatchObservation(
                            slot=0,
                            request_ids=tuple(item.request_id for item in self.arrivals),
                            started_monotonic=1.0,
                            ended_monotonic=2.0,
                            outcome="completed",
                        )
                    )
                    self.arrivals.append(None)
            time.sleep(0.02)
            return _candidate(request)

        def close(self, *, timeout_seconds: float | None = None) -> None:
            del timeout_seconds
            self._closed = True

        def lifecycle_snapshot(self) -> dict[str, object]:
            return {
                "healthy": True,
                "cleanup_verified": True,
                "workers": [
                    {
                        "slot": 0,
                        "generation": 1,
                        "generations_reaped": 1,
                        "compute_child_alive": False,
                        "compute_child_reaped": True,
                        "cleanup_verified": True,
                        "healthy": True,
                        "io_worker_alive": False,
                        "last_startup_seconds": 0.25,
                        "last_inference_seconds": 0.5,
                    }
                ],
            }

    def factory(_resolved: object, capabilities: object, observer: object) -> Service:
        return Service(capabilities, observer)

    monkeypatch.setattr(
        smoke_module,
        "validate_flux2_service_concurrency_report",
        lambda _resolved, _base_path, report_path: smoke_module._read_report(
            report_path.read_bytes()
        ),
    )

    def run():
        return run_flux2_service_concurrency_qualification(
            resolved,
            base_path,
            output,
            service_factory=factory,
            evidence_type="cpu_contract",
            resource_inventory_probe=lambda _timeout, include_gpus: ResourceInventory(
                host=HostMemory(32 * (1 << 30), 24 * (1 << 30)),
                devices=(DeviceMemory(0, 8 * (1 << 30), 8 * (1 << 30)),) if include_gpus else (),
            ),
        )

    if rejected:
        import json

        original = smoke_module._build_report

        def corrupt(**kwargs):
            kwargs["scheduler"] = replace(kwargs["scheduler"], rejected=rejected)
            return original(**kwargs)

        monkeypatch.setattr(smoke_module, "_build_report", corrupt)
        with pytest.raises(Flux2ServiceConcurrencyError):
            run()
        failure = json.loads((output / smoke_module._FAILURE).read_bytes())
        assert failure["failed_check"] == "rejected"
        assert not (output / smoke_module._REPORT).exists()
        return
    report = run()

    assert report.production_capability_minted is False
    assert report.provider_id == "weellm_diffusers"
    assert len(report.batches) == 1
    monkeypatch.undo()
    monkeypatch.setattr(smoke_module, "validate_flux2_qualification_report", lambda *_: base)
    monkeypatch.setattr(smoke_module, "_service_implementation_sha256", lambda: "d" * 64)
    monkeypatch.setattr(
        "image_correction.flux2_service_concurrency_smoke._service_config_sha256",
        lambda _resolved: "e" * 64,
    )
    validated = validate_report(resolved, base_path, output / "flux2-service-concurrency.json")
    assert validated == report
    assert report.package_identity == FLUX_IDENTITY
    # R2 P4a (D3): a current base of another package makes the service report foreign.
    other_base = _base(
        package_identity=FLUX_IDENTITY.model_copy(update={"transformer_digest": "f" * 64})
    )
    monkeypatch.setattr(smoke_module, "validate_flux2_qualification_report", lambda *_: other_base)
    with pytest.raises(Flux2ServiceConcurrencyError, match="names another package"):
        validate_report(resolved, base_path, output / "flux2-service-concurrency.json")
    monkeypatch.setattr(smoke_module, "validate_flux2_qualification_report", lambda *_: base)
    (output / report.candidates[0].output_file).write_bytes(b"changed")
    assert (output / report.candidates[0].output_file).read_bytes() == b"changed"
    with pytest.raises(Flux2ServiceConcurrencyError, match="raw candidate changed"):
        validate_report(resolved, base_path, output / "flux2-service-concurrency.json")


def test_flux_service_helpers_reject_stale_or_non_fresh_evidence() -> None:
    from image_correction.concurrency import ConcurrencySnapshot
    from image_correction.flux2_service_concurrency_smoke import (
        _read_report,
        _require_fresh_service,
    )

    with pytest.raises(Flux2ServiceConcurrencyError, match="fresh service"):
        _require_fresh_service(
            ConcurrencySnapshot(
                admitted=1,
                completed=0,
                rejected=0,
                active_batches=0,
                queue_depth=0,
                worker_count=0,
                max_active_batches=0,
                max_batch_size=0,
            )
        )
    with pytest.raises(Flux2ServiceConcurrencyError, match="report is invalid"):
        _read_report(b'{"value": NaN}')


def test_flux_service_hash_and_failure_record_stay_redacted(project_tmp) -> None:
    from image_correction.flux2_service_concurrency_smoke import (
        _service_implementation_sha256,
        _write_failure,
    )

    output = project_tmp / "runs"
    output.mkdir()
    _write_failure(output, RuntimeError("synthetic"), None, None)

    assert len(_service_implementation_sha256()) == 64
    payload = (output / "flux2-service-concurrency-failure.json").read_text(encoding="utf-8")
    assert '"production_capability_minted": false' in payload
    assert '"credential_loaded": false' in payload
