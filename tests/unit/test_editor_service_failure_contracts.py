"""CPU failure-path tests for the concurrent editor service boundary."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from test_editor_service import _capacity_one, service, tracker
from test_local_editor import capabilities, failed_result, make_request

import image_correction.editor_service as service_module
from image_correction.concurrency import ServiceBusyError, ServiceDeadlineError
from image_correction.config import (
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
    LocalEditorSettings,
    load_runtime_settings,
)
from image_correction.editor_client import _request_metadata
from image_correction.editor_service import (
    EditorManagedService,
    _registry_factory_from_settings,
    create_editor_app,
    editor_resource_envelope_from_settings,
    editor_service_config_from_settings,
    editor_service_for_concurrency_qualification_from_settings,
    editor_service_from_settings,
)
from image_correction.flux2_artifacts import Flux2ArtifactBundle
from image_correction.flux2_editor import FLUX2_BACKEND_ID, Flux2BackendConfig
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GPU_LEASE_CONFLICT_STATUS,
    GpuLeaseConflictError,
    GpuLeaseManager,
    GpuLeasePolicy,
    SlotGpuLeases,
)
from image_correction.local_editor import (
    EditorBackendRegistry,
    EditorWorkItem,
    LocalEditorError,
)
from image_correction.paths import ProjectPaths
from image_correction.resource_envelope import (
    DeviceMemory,
    HostMemory,
    ResourceAdmissionError,
    ResourceInventory,
)
from tests.config_factories import make_editor_service_config


@pytest.mark.parametrize(
    ("code", "expected"),
    [("invalid_image", "invalid_image"), (["invalid_image"], "runtime_failed")],
)
def test_editor_worker_error_frame_keeps_only_typed_codes(
    code: object, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import editor_worker
    from image_correction.editor_worker_protocol import read_frame

    class RefusalError(ValueError):
        pass

    def refuse(*args: object, **kwargs: object) -> None:
        error = RefusalError("synthetic worker refusal")
        error.code = code  # type: ignore[attr-defined]
        raise error

    monkeypatch.setattr(editor_worker, "loads_bounded", refuse)
    output = io.BytesIO()
    assert editor_worker._run_generation("{}", 1, io.BytesIO(), output, io.StringIO()) == 1
    output.seek(0)
    frame = read_frame(output, 1024)
    assert frame["kind"] == "error"
    assert frame["code"] == expected


def _ample_resource_probe(_timeout: float, include_gpus: bool) -> ResourceInventory:
    gib = 1 << 30
    return ResourceInventory(
        host=HostMemory(32 * gib, 32 * gib),
        devices=(DeviceMemory(0, 16 * gib, 16 * gib),) if include_gpus else (),
    )


def test_managed_service_validates_every_request_boundary_before_admission() -> None:
    state = tracker()
    managed = service(1, state)
    request = make_request(active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    native_mask = request.native_mask
    variants = (
        (
            request.model_copy(
                update={"capabilities": capabilities(capability_id="different-capability")}
            ),
            "capability_mismatch",
        ),
        (
            request.model_copy(
                update={
                    "source": request.source.model_copy(
                        update={
                            "descriptor": request.source.descriptor.model_copy(
                                update={"byte_count": managed.config.max_image_bytes + 1}
                            )
                        }
                    )
                }
            ),
            "request_too_large",
        ),
        (request.model_copy(update={"native_mask": None}), "unsupported"),
        (
            request.model_copy(
                update={
                    "native_mask": request.native_mask.model_copy(
                        update={
                            "image": request.native_mask.image.model_copy(
                                update={
                                    "descriptor": request.native_mask.image.descriptor.model_copy(
                                        update={"byte_count": managed.config.max_image_bytes + 1}
                                    )
                                }
                            )
                        }
                    )
                }
            ),
            "request_too_large",
        ),
        (
            request.model_copy(
                update={
                    "source": request.source.model_copy(update={"data": b"x" * 1_000_000}),
                    "native_mask": request.native_mask.model_copy(
                        update={
                            "image": request.native_mask.image.model_copy(
                                update={"data": b"y" * 1_000_001}
                            )
                        }
                    ),
                }
            ),
            "request_too_large",
        ),
        (
            request.model_copy(
                update={
                    "native_mask": request.native_mask.model_copy(
                        update={
                            "image": request.native_mask.image.model_copy(
                                update={
                                    "descriptor": request.native_mask.image.descriptor.model_copy(
                                        update={
                                            "size": (
                                                native_mask.image.descriptor.size.model_copy(
                                                    update={"width": 7}
                                                )
                                            )
                                        }
                                    )
                                }
                            )
                        }
                    )
                }
            ),
            "invalid_image",
        ),
    )
    try:
        for changed, code in variants:
            with pytest.raises(LocalEditorError) as error:
                managed._validate_request(changed)
            assert error.value.code == code
        # Admission accepts up to startup (2) plus inference (2) seconds.
        for timeout in (True, 0, 4.5):
            with pytest.raises(ValueError, match="remaining timeout"):
                managed.edit(request, timeout_seconds=timeout)  # type: ignore[arg-type]
        assert not managed.model_resident
        assert managed.lifecycle_snapshot()["cleanup_verified"] is False
    finally:
        managed.close()
    with pytest.raises(ServiceBusyError, match="unavailable"):
        managed.edit(request)
    assert managed.closed


class CleanupFailBackend:
    backend_id = "sdxl_inpaint"
    loaded = False

    def compatibility_key(self, _: object) -> str:
        return "same"

    def edit_batch(self, items: object) -> tuple[object, ...]:
        return tuple(failed_result(item.request) for item in items)  # type: ignore[union-attr]

    def unload(self) -> None:
        raise RuntimeError("private cleanup failure")


def cleanup_fail_service(observer: Callable[[object], None] | None = None) -> EditorManagedService:
    def factory(_: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(CleanupFailBackend())
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=1_000_000,
            max_queue_size=2,
            max_batch_size=1,
            max_concurrent_requests=2,
            batch_window_seconds=0,
            request_deadline_seconds=2,
            worker_startup_timeout_seconds=2.0,
            worker_count=1,
        ),
        capabilities(),
        factory,
        batch_observer=observer,  # type: ignore[arg-type]
    )


def test_cleanup_failure_marks_worker_unhealthy_and_observes_redacted_outcome() -> None:
    observations: list[object] = []
    managed = cleanup_fail_service(observations.append)
    request = make_request(active_capabilities=managed.capabilities)
    with pytest.raises(LocalEditorError, match="cleanup failed"):
        managed._process_batch((EditorWorkItem(request),))
    assert observations and observations[0].outcome == "cleanup_failed"  # type: ignore[union-attr]
    with pytest.raises(ServiceBusyError, match="no available"):
        managed._process_batch((EditorWorkItem(request),))
    with pytest.raises(RuntimeError, match="cleanup failed"):
        managed.close()


def test_service_construction_rejects_unproven_capacity_and_bad_qualification() -> None:
    def factory(_: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(CleanupFailBackend())
        return registry

    config = make_editor_service_config(
        max_image_bytes=1_000,
        max_image_pixels=1_000,
        max_request_body_bytes=2_000,
        max_output_bytes=1_000,
        max_queue_size=2,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0,
        request_deadline_seconds=1,
        worker_startup_timeout_seconds=2.0,
        worker_count=1,
    )
    capacity_one = _capacity_one()
    with pytest.raises(ValueError, match="capacity exceeds"):
        EditorManagedService(config, capacity_one, factory)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="qualification authority"):
        EditorManagedService.for_concurrency_qualification(
            config,
            capabilities(),
            factory,
            batch_observer=lambda _: None,
        )


def multipart(request: object) -> tuple[tuple[str, tuple[str, bytes, str]], ...]:
    item = request
    return (
        (
            "metadata",
            ("request.json", _request_metadata(item), "application/json"),  # type: ignore[arg-type]
        ),
        ("source", ("source.png", item.source.data, "image/png")),  # type: ignore[union-attr]
        (
            "mask",
            ("mask.png", item.native_mask.image.data, "image/png"),  # type: ignore[union-attr]
        ),
    )


@pytest.mark.asyncio
async def test_editor_asgi_maps_bounded_service_errors_without_detail_leakage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = tracker()
    managed = service(1, state)
    request = make_request(active_capabilities=managed.capabilities)
    app = create_editor_app(managed, authorization_value="Bearer test")
    errors: tuple[tuple[BaseException, int, str], ...] = (
        (ServiceBusyError("private"), 429, "overloaded"),
        (GpuLeaseConflictError("private"), 503, "gpu_lease_conflict"),
        (ServiceDeadlineError("private", work_continues=False), 504, "deadline_exceeded"),
        (LocalEditorError("out_of_memory", "private"), 507, "out_of_memory"),
        (LocalEditorError("setup_required", "private"), 503, "setup_required"),
        (
            LocalEditorError("flux_non_finite_decode", "private"),
            500,
            "flux_non_finite_decode",
        ),
        (LocalEditorError("unknown", "private"), 500, "runtime_failed"),
        (TimeoutError("private"), 504, "deadline_exceeded"),
        (RuntimeError("private"), 500, "runtime_failed"),
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/v1/service-info")).status_code == 401
            info = await client.get(
                "/v1/service-info",
                headers={"Authorization": "Bearer test"},
            )
            assert info.status_code == 200
            for error, status, code in errors:

                def fail(*_: object, failure: BaseException = error, **__: object) -> object:
                    raise failure

                monkeypatch.setattr(managed, "edit", fail)
                response = await client.post(
                    "/v1/edit",
                    headers={"Authorization": "Bearer test"},
                    files=multipart(request),
                )
                assert response.status_code == status
                assert response.json()["error"]["code"] == code
                assert "private" not in response.text
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_editor_dedicated_gpu_conflict_is_a_documented_503(project_tmp: Path) -> None:
    """QA P3-5: a real dedicated-lease conflict reaches the wire as 503, not 500."""

    policy = GpuLeasePolicy("dedicated", project_tmp / "gpu-leases", None)
    holder = GpuLeaseManager(policy).acquire((0,))
    state = tracker()
    managed = service(1, state)
    managed.attach_gpu_leases(SlotGpuLeases(GpuLeaseManager(policy), {0: (0,)}))
    app = create_editor_app(managed, authorization_value="Bearer test")
    headers = {"Authorization": "Bearer test"}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            refused = await client.post(
                "/v1/edit",
                headers=headers,
                files=multipart(
                    make_request("request-1", active_capabilities=managed.capabilities)
                ),
            )
            assert refused.status_code == GPU_LEASE_CONFLICT_STATUS == 503
            assert refused.json()["error"]["code"] == GPU_LEASE_CONFLICT_CODE
            assert state["batches"] == []
            holder.release()
            served = await client.post(
                "/v1/edit",
                headers=headers,
                files=multipart(
                    make_request("request-2", active_capabilities=managed.capabilities)
                ),
            )
            assert served.status_code == 200, served.text
    finally:
        holder.release()
        managed.close()


@pytest.mark.asyncio
async def test_editor_asgi_rejects_ambiguous_metadata_media_and_image_evidence() -> None:
    state = tracker()
    managed = service(1, state)
    request = make_request(active_capabilities=managed.capabilities)
    assert request.native_mask is not None
    app = create_editor_app(managed)
    valid_metadata = _request_metadata(request)
    parsed = json.loads(valid_metadata)
    without_native = {**parsed, "native_mask": None}
    changed_source = b"not an encoded image"
    invalid_image_metadata = json.loads(valid_metadata)
    invalid_image_metadata["source"]["descriptor"]["sha256"] = hashlib.sha256(
        changed_source
    ).hexdigest()
    invalid_image_metadata["source"]["descriptor"]["byte_count"] = len(changed_source)
    cases = (
        (("metadata", ("request.json", b"[]", "application/json")),),
        (
            (
                "metadata",
                ("request.json", json.dumps(without_native).encode(), "application/json"),
            ),
            ("source", ("source.png", request.source.data, "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        ),
        (
            ("metadata", ("request.json", b'{"x":1,"x":2}', "application/json")),
            ("source", ("source.png", request.source.data, "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        ),
        (
            ("metadata", ("request.json", valid_metadata, "text/plain")),
            ("source", ("source.png", request.source.data, "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        ),
        (
            ("metadata", ("request.json", valid_metadata, "application/json")),
            ("source", ("source.png", b"changed", "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        ),
        (
            (
                "metadata",
                (
                    "request.json",
                    json.dumps(invalid_image_metadata).encode(),
                    "application/json",
                ),
            ),
            ("source", ("source.png", changed_source, "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
        ),
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            for files in cases:
                response = await client.post("/v1/edit", files=files)
                assert response.status_code == 422
                assert response.json()["error"]["code"] == "invalid_request"
            for headers, body in (
                ({}, b"not multipart"),
                ({"content-type": "application/json"}, b"{}"),
                (
                    {"content-type": "multipart/form-data; boundary=bad boundary"},
                    b"",
                ),
                ({"content-type": "multipart/form-data; boundary=abc"}, b"--abc--"),
            ):
                response = await client.post(
                    "/v1/edit",
                    headers=headers,
                    content=body,
                )
                assert response.status_code == 422
    finally:
        managed.close()


@pytest.mark.parametrize("authorization", ["", "x\nInjected: yes", "x" * 8_193])
def test_editor_app_rejects_invalid_authorization_configuration(authorization: str) -> None:
    managed = service(1, tracker())
    try:
        with pytest.raises(ValueError, match="authorization"):
            create_editor_app(managed, authorization_value=authorization)
    finally:
        managed.close()


def test_settings_build_every_selected_gpu_worker_without_loading_models(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp
    snapshot = root / "models" / "editors" / "snapshot"
    snapshot.mkdir(parents=True)
    repository_root = Path(__file__).resolve().parents[2]
    configured = load_runtime_settings("configs/dev.yaml", repository_root).settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    payload.update(
        backend="sdxl_inpainting",
        artifact_repository=SDXL_INPAINT_REPOSITORY,
        artifact_revision=SDXL_INPAINT_REVISION,
        artifact_manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
        model_snapshot_path=SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
        transformer_artifact_repository=None,
        transformer_artifact_revision=None,
        transformer_artifact_manifest_path=None,
        transformer_gguf_path=None,
        text_encoder_artifact_repository=None,
        text_encoder_artifact_revision=None,
        text_encoder_artifact_manifest_path=None,
        text_encoder_gguf_path=None,
        weellm_revision=None,
        weellm_prefetch=None,
        weellm_cache_to_ram=None,
    )
    settings = LocalEditorSettings.model_validate(payload)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(root),
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )
    monkeypatch.setattr(
        service_module,
        "verify_sdxl_inpaint_snapshot",
        lambda _, **_precision: snapshot,
    )

    config = editor_service_config_from_settings(resolved)
    assert config.worker_count == len(settings.gpu_ids or ()) == 1
    capacity_one = _capacity_one()
    limited = editor_service_config_from_settings(resolved, capabilities=capacity_one)
    assert limited.max_batch_size == limited.max_concurrent_requests == limited.worker_count == 1

    envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=_ample_resource_probe,
    )
    factory = _registry_factory_from_settings(resolved, resource_envelope=envelope)
    registry = factory(0)
    backend = registry.resolve("sdxl_inpaint")
    assert backend.config.backend.gpu_id == 0  # type: ignore[union-attr]
    registry.unload()

    probe_calls: list[tuple[float, bool]] = []

    def counted_probe(timeout: float, include_gpus: bool) -> ResourceInventory:
        probe_calls.append((timeout, include_gpus))
        return _ample_resource_probe(timeout, include_gpus)

    managed = editor_service_from_settings(
        resolved,
        capabilities=capabilities(),
        resource_inventory_probe=counted_probe,
    )
    assert managed.lifecycle_snapshot()["resource_envelope"] is not None
    assert managed.lifecycle_snapshot()["resource_envelope"] is not None
    assert probe_calls == [(5.0, True)]
    managed.close()
    qualified = editor_service_for_concurrency_qualification_from_settings(
        resolved,
        base_capabilities=capacity_one,
        batch_observer=lambda _: None,
        resource_inventory_probe=_ample_resource_probe,
    )
    qualified.close()

    external = SimpleNamespace(
        project_paths=ProjectPaths(root),
        settings=SimpleNamespace(
            editor=SimpleNamespace(local=SimpleNamespace(deployment_mode="external"))
        ),
    )
    with pytest.raises(ValueError, match="external editor"):
        editor_service_config_from_settings(external)
    with pytest.raises(ValueError, match="external editor"):
        _registry_factory_from_settings(external)


def test_non_default_flux_resource_budgets_reach_the_transient_process(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp
    component_snapshot = root / "models" / "components"
    transformer = root / "models" / "transformer.gguf"
    text_encoder = root / "models" / "text-encoder.gguf"
    component_snapshot.mkdir(parents=True)
    transformer.write_bytes(b"fixture")
    text_encoder.write_bytes(b"fixture")
    repository_root = Path(__file__).resolve().parents[2]
    resolved_profile = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml",
        repository_root,
    )
    configured = resolved_profile.settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    gib = 1 << 30
    payload.update(weellm_prefetch=True, max_prompt_characters=4_096)
    # Non-default B3 budgets: 5.5 GiB streamed beside a 1.5 GiB reserve, 12 GiB RAM.
    payload["resources"].update(
        gpu_vram_budget_bytes={0: 11 << 29}, gpu_reserve_bytes=3 << 29, ram_budget_bytes=12 * gib
    )
    settings = LocalEditorSettings.model_validate(payload)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(root),
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )
    monkeypatch.setattr(
        service_module,
        "verify_flux2_artifact_bundle",
        lambda *_args, **_kwargs: Flux2ArtifactBundle(
            component_snapshot=component_snapshot,
            transformer_gguf=transformer,
            text_encoder_gguf=text_encoder,
        ),
    )

    envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=lambda _timeout, include_gpus: ResourceInventory(
            host=HostMemory(12 * gib, 12 * gib),
            devices=(DeviceMemory(0, 8 * gib, 8 * gib),) if include_gpus else (),
        ),
    )
    registry = _registry_factory_from_settings(resolved, resource_envelope=envelope)(0)
    adapter = registry.resolve(FLUX2_BACKEND_ID)
    backend = adapter.config.backend  # type: ignore[union-attr]

    assert isinstance(backend, Flux2BackendConfig)
    assert backend.prefetch is True
    # B3: exactly the configured bytes; the former 85 % clamp (6.8 / 10.2 GiB) is gone.
    assert backend.vram_budget_bytes == 11 << 29
    assert backend.vram_reserve_bytes == 3 << 29
    assert backend.ram_budget_bytes == 12 * gib
    assert backend.max_prompt_characters == 4_096
    assert adapter.config.max_process_rss_bytes == 12 * gib  # type: ignore[union-attr]

    # One byte less free GPU memory than budget plus reserve is refused, not clamped.
    with pytest.raises(ResourceAdmissionError, match="available GPU VRAM"):
        editor_resource_envelope_from_settings(
            resolved,
            resource_inventory_probe=lambda _timeout, include_gpus: ResourceInventory(
                host=HostMemory(12 * gib, 12 * gib),
                devices=(DeviceMemory(0, 8 * gib, 7 * gib - 1),) if include_gpus else (),
            ),
        )
