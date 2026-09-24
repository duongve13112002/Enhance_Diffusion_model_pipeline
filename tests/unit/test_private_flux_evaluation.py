"""CPU contract tests for the private FLUX evaluation boundary."""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from test_local_editor import completed_result, make_request

from image_correction.concurrency import ServiceDeadlineError
from image_correction.config import (
    EditorServiceSelectionSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.editor_client import _request_metadata
from image_correction.editor_service import EditorServiceConfig, create_editor_app
from image_correction.flux2_editor import FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION
from image_correction.flux2_service_concurrency_smoke import Flux2PrivateServiceReport
from image_correction.flux2_smoke import Flux2PrivateQualificationReport
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem
from image_correction.private_flux_evaluation import (
    PrivateFluxEvaluationError,
    load_private_flux_evaluation_binding,
    private_flux_service_from_settings,
)


def _profile(project_root: Path) -> Any:
    return load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)


def _stubbed_reports(monkeypatch: pytest.MonkeyPatch, resolved: Any) -> dict[str, Any]:
    import image_correction.managed_service_server as server_module
    import image_correction.private_flux_evaluation as private_module

    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    base = Flux2PrivateQualificationReport.model_construct(
        evidence_type="private_gpu_live",
        backend_id="flux2_klein_native_mask",
        provider_id="weellm_diffusers_private_evaluation",
        model_id="flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
        model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
        runtime_revision=FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION,
        mask_convention="white pixels identify editable source pixels",
        source_sha256="1" * 64,
        source_width=64,
        source_height=64,
        cases=(
            SimpleNamespace(name="batch_a", mask_sha256="2" * 64),
            SimpleNamespace(name="batch_b", mask_sha256="3" * 64),
        ),
    )
    concurrent = Flux2PrivateServiceReport.model_construct(
        evidence_type="private_gpu_live",
        backend_id=base.backend_id,
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        base_report_sha256=local.service.capability_evidence_sha256,
        compatible_two_request_batch_observed=True,
        scheduler_max_batch_size=2,
    )
    reports = {"base": base, "concurrent": concurrent}
    monkeypatch.setattr(
        server_module,
        "_verified_evidence",
        lambda _resolved, _service, prefix, *, component_key: (
            Path("base.json") if prefix == "capability_evidence" else Path("concurrent.json"),
            b"{}",
        ),
    )
    monkeypatch.setattr(
        private_module,
        "validate_flux2_private_qualification_report",
        lambda *_args: reports["base"],
    )
    monkeypatch.setattr(
        private_module,
        "validate_flux2_private_service_concurrency_report",
        lambda *_args: reports["concurrent"],
    )
    monkeypatch.setattr(
        Flux2PrivateQualificationReport,
        "model_validate_json",
        classmethod(lambda _cls, _raw: reports["base"]),
    )
    monkeypatch.setattr(
        Flux2PrivateServiceReport,
        "model_validate_json",
        classmethod(lambda _cls, _raw: reports["concurrent"]),
    )
    return reports


def test_private_route_requires_both_explicit_selectors(project_root: Path) -> None:
    route = _profile(project_root).settings.editor.services["flux2-klein"]
    payload = route.model_dump(mode="python")
    for selector in (
        "private_evaluation_enabled",
        "private_license_ambiguity_acknowledged",
    ):
        with pytest.raises(ValueError, match="explicit local evaluation policy"):
            EditorServiceSelectionSettings.model_validate({**payload, selector: False})
    with pytest.raises(ValueError, match="cannot be production eligible"):
        EditorServiceSelectionSettings.model_validate({**payload, "production_eligible": True})
    with pytest.raises(ValueError, match="explicit local evaluation policy"):
        EditorServiceSelectionSettings.model_validate({**payload, "allow_remote_endpoint": True})
    with pytest.raises(ValueError, match="cannot authorize another"):
        EditorServiceSelectionSettings.model_validate({**payload, "backend": "sdxl_inpainting"})


def test_reviewable_two_route_example_is_local_and_evaluation_only(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    settings = resolved.settings
    assert settings.correction is not None
    assert settings.correction.candidate_policy.ordered_service_ids == (
        "sdxl",
        "flux2-klein",
    )
    assert settings.editor.services["flux2-klein"].evaluation_only
    assert not settings.editor.services["flux2-klein"].production_eligible
    assert not settings.model_setup.download_missing
    assert not settings.model_setup.allow_network
    assert settings.policy.preservation_mode == "semantic"


def test_direct_named_route_validates_selected_flux_without_rebinding_evidence_paths(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.managed_service_server as server_module
    import image_correction.private_flux_evaluation as private_module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    assert resolved.settings.editor.local is not None
    assert resolved.settings.editor.local.backend == "sdxl_inpainting"
    reports = _stubbed_reports(monkeypatch, resolved)
    verified_from: list[object] = []
    validated_from: list[object] = []

    def verified_evidence(original, _service, prefix, *, component_key):
        verified_from.append(original)
        assert component_key == f"editor_route:flux2-klein:{prefix}"
        return Path(f"{prefix}.json"), b"{}"

    def validate_base(projected, _path):
        validated_from.append(projected)
        assert projected.settings.editor.local is projected.settings.editor.local_for_route(
            "flux2-klein"
        )
        return reports["base"]

    def validate_service(projected, _base_path, _service_path):
        validated_from.append(projected)
        assert projected.settings.editor.local is projected.settings.editor.local_for_route(
            "flux2-klein"
        )
        return reports["concurrent"]

    monkeypatch.setattr(server_module, "_verified_evidence", verified_evidence)
    monkeypatch.setattr(
        private_module, "validate_flux2_private_qualification_report", validate_base
    )
    monkeypatch.setattr(
        private_module, "validate_flux2_private_service_concurrency_report", validate_service
    )
    binding = load_private_flux_evaluation_binding(resolved, "flux2-klein")
    assert binding.route_id == "flux2-klein"
    assert verified_from == [resolved, resolved]
    assert len(validated_from) == 2 and validated_from[0] is validated_from[1]

    with pytest.raises(PrivateFluxEvaluationError, match="no exact managed binding"):
        load_private_flux_evaluation_binding(resolved, "missing")
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"base_report_sha256": "0" * 64}
    )
    with pytest.raises(PrivateFluxEvaluationError, match="measured capability differs"):
        load_private_flux_evaluation_binding(resolved, "flux2-klein")


def test_private_loader_binds_both_live_reports_and_route_identity(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _profile(project_root)
    reports = _stubbed_reports(monkeypatch, resolved)
    binding = load_private_flux_evaluation_binding(resolved, "flux2-klein")
    capability = binding.capabilities
    assert binding.managed_service_id == "flux2-klein-editor"
    assert capability.provider_id == "weellm_diffusers_private_evaluation"
    assert capability.model_id == "flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m"
    assert capability.max_concurrent_requests == 2
    assert capability.mask_execution_evidence is not None
    assert capability.mask_execution_evidence.binding.report_sha256 == binding.base_report_sha256
    assert capability.concurrency_evidence is not None
    assert capability.concurrency_evidence.binding.report_sha256 == binding.service_report_sha256
    assert not capability.supports_pixel_exact
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"evidence_type": "cpu_contract"}
    )
    with pytest.raises(PrivateFluxEvaluationError, match="both live qualification"):
        load_private_flux_evaluation_binding(resolved, "flux2-klein")
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"evidence_type": "private_gpu_live"}
    )
    reports["base"] = reports["base"].model_copy(update={"evidence_type": "cpu_contract"})
    with pytest.raises(PrivateFluxEvaluationError, match="both live qualification"):
        load_private_flux_evaluation_binding(resolved, "flux2-klein")


def test_private_loader_rejects_stale_or_changed_evidence(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.private_flux_evaluation as private_module

    resolved = _profile(project_root)
    reports = _stubbed_reports(monkeypatch, resolved)
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"base_report_sha256": "0" * 64}
    )
    with pytest.raises(PrivateFluxEvaluationError, match="measured capability differs"):
        load_private_flux_evaluation_binding(resolved, "flux2-klein")
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"base_report_sha256": local.service.capability_evidence_sha256}
    )
    monkeypatch.setattr(
        private_module,
        "validate_flux2_private_service_concurrency_report",
        lambda *_args: (_ for _ in ()).throw(ValueError("stale")),
    )
    with pytest.raises(PrivateFluxEvaluationError, match="evidence is invalid"):
        load_private_flux_evaluation_binding(resolved, "flux2-klein")


def test_private_flux_cannot_be_exposed_as_normal_asgi_service(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _profile(project_root)
    _stubbed_reports(monkeypatch, resolved)
    capabilities = load_private_flux_evaluation_binding(resolved, "flux2-klein").capabilities
    normal = capabilities.model_copy(update={"provider_id": "weellm_diffusers"})
    fake = SimpleNamespace(_concurrency_qualification=False, capabilities=normal)
    with pytest.raises(ValueError, match="explicit evaluation-only exposure"):
        create_editor_app(fake)


class _SyntheticFluxBackend:
    backend_id = "flux2_klein_native_mask"

    def __init__(self, batches: list[tuple[str, ...]]) -> None:
        self.batches = batches
        self.unloaded = False

    def compatibility_key(self, request: Any) -> tuple[str, str]:
        return self.backend_id, request.capabilities.capability_id

    def edit_batch(self, work_items: tuple[EditorWorkItem, ...]) -> tuple[Any, ...]:
        self.batches.append(tuple(item.request.request_id for item in work_items))
        return tuple(completed_result(item.request) for item in work_items)

    def unload(self) -> None:
        self.unloaded = True


def test_private_service_has_two_caller_raw_candidates_and_unloads(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.editor_service as service_module

    resolved = _profile(project_root)
    _stubbed_reports(monkeypatch, resolved)
    binding = load_private_flux_evaluation_binding(resolved, "flux2-klein")
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    route_settings = resolved.settings.model_copy(
        update={"editor": resolved.settings.editor.model_copy(update={"local": local})}
    )
    route_resolved = resolve_runtime_settings(route_settings, project_root)
    assert route_resolved.settings.editor.local is route_resolved.settings.editor.local_for_route(
        "flux2-klein"
    )
    configured = EditorServiceConfig(
        max_image_bytes=1_000_000,
        max_image_pixels=1_000_000,
        max_request_body_bytes=2_000_000,
        max_output_bytes=1_000_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.1,
        request_deadline_seconds=3,
        worker_count=1,
    )
    monkeypatch.setattr(
        service_module, "editor_service_config_from_settings", lambda *_a, **_k: configured
    )
    monkeypatch.setattr(
        service_module, "editor_resource_envelope_from_settings", lambda *_a, **_k: None
    )
    batches: list[tuple[str, ...]] = []
    backends: list[_SyntheticFluxBackend] = []

    def registry_factory(
        _resolved: Any, *, private_evaluation_only: bool, resource_envelope: Any
    ) -> Any:
        assert private_evaluation_only and resource_envelope is None

        def make(_slot: int) -> EditorBackendRegistry:
            backend = _SyntheticFluxBackend(batches)
            backends.append(backend)
            registry = EditorBackendRegistry()
            registry.register(backend)
            return registry

        return make

    monkeypatch.setattr(service_module, "_registry_factory_from_settings", registry_factory)
    service = private_flux_service_from_settings(route_resolved, "flux2-klein")
    try:
        with pytest.raises(ValueError, match="explicit evaluation-only exposure"):
            create_editor_app(service)
        app = create_editor_app(service, private_evaluation_only=True)

        async def info() -> dict[str, Any]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                response = await client.get("/v1/service-info")
                assert response.status_code == 200
                return response.json()

        advertised = asyncio.run(info())
        assert advertised["evaluation_only"] is True
        assert advertised["production_eligible"] is False
        assert advertised["server_pid"] == os.getpid()
        assert advertised["capabilities"]["provider_id"] == ("weellm_diffusers_private_evaluation")
        assert advertised["recent_batches"] == []

        async def http_pair() -> tuple[int, int, int, dict[str, Any], dict[str, Any]]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:

                async def send(request_id: str) -> httpx.Response:
                    request = make_request(request_id, active_capabilities=binding.capabilities)
                    assert request.native_mask is not None
                    return await client.post(
                        "/v1/edit",
                        headers={"X-Editor-Contract-Version": request.schema_version},
                        files=[
                            (
                                "metadata",
                                ("request.json", _request_metadata(request), "application/json"),
                            ),
                            ("source", ("source.bin", request.source.data, "image/png")),
                            ("mask", ("mask.bin", request.native_mask.image.data, "image/png")),
                        ],
                    )

                first, second = await asyncio.gather(send("private-http-a"), send("private-http-b"))
                info_response = await client.get("/v1/service-info")
                wrong = make_request("private-http-wrong", active_capabilities=binding.capabilities)
                wrong = wrong.model_copy(
                    update={
                        "capabilities": wrong.capabilities.model_copy(
                            update={"capability_id": "private-http-wrong-capability"}
                        )
                    }
                )
                assert wrong.native_mask is not None
                rejected = await client.post(
                    "/v1/edit",
                    headers={"X-Editor-Contract-Version": wrong.schema_version},
                    files=[
                        (
                            "metadata",
                            ("request.json", _request_metadata(wrong), "application/json"),
                        ),
                        ("source", ("source.bin", wrong.source.data, "image/png")),
                        ("mask", ("mask.bin", wrong.native_mask.image.data, "image/png")),
                    ],
                )
                after_wrong = await client.get("/v1/service-info")
                return (
                    first.status_code,
                    second.status_code,
                    rejected.status_code,
                    info_response.json(),
                    after_wrong.json(),
                )

        first_status, second_status, wrong_status, http_info, after_wrong = asyncio.run(http_pair())
        assert (first_status, second_status) == (200, 200)
        assert wrong_status == 422
        assert after_wrong["concurrency"] == http_info["concurrency"]
        assert any(
            set(batch["request_ids"]) == {"private-http-a", "private-http-b"}
            for batch in http_info["recent_batches"]
        )
        barrier = Barrier(3)

        def call(request_id: str) -> Any:
            barrier.wait(timeout=3)
            return service.edit(make_request(request_id, active_capabilities=binding.capabilities))

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(call, "private-a-complete")
            second = pool.submit(call, "private-b-complete")
            barrier.wait(timeout=3)
            results = (first.result(timeout=3), second.result(timeout=3))
        assert len(batches) == 2 and all(len(batch) == 2 for batch in batches)
        observed = asyncio.run(info())
        assert len(observed["recent_batches"]) == 2
        assert set(observed["recent_batches"][-1]["request_ids"]) == {
            "private-a-complete",
            "private-b-complete",
        }
        assert observed["concurrency"]["max_batch_size"] == 2
        assert all(result.provenance is not None for result in results)
        assert all(result.provenance.raw_candidate_retained for result in results)
        assert results[0].candidate != results[1].candidate
        with pytest.raises(ServiceDeadlineError):
            service.edit(
                make_request("private-cancelled", active_capabilities=binding.capabilities),
                timeout_seconds=0.001,
            )
    finally:
        service.close()
    assert service.snapshot().worker_count == 0
    assert all(backend.unloaded for backend in backends)
    restarted = private_flux_service_from_settings(route_resolved, "flux2-klein")
    try:
        resumed = restarted.edit(
            make_request("private-restarted-complete", active_capabilities=binding.capabilities)
        )
        assert resumed.provenance is not None and resumed.provenance.raw_candidate_retained
    finally:
        restarted.close()
    assert restarted.snapshot().worker_count == 0


def test_private_service_rejects_capacity_or_route_mismatch(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _profile(project_root)
    _stubbed_reports(monkeypatch, resolved)
    with pytest.raises(PrivateFluxEvaluationError, match="no exact managed binding"):
        private_flux_service_from_settings(resolved, "another-editor")
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    changed = local.model_copy(update={"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 2})
    route_settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={"local": changed, "local_services": {"flux2-klein": changed}}
            )
        }
    )
    changed_resolved = resolve_runtime_settings(route_settings, project_root)
    with pytest.raises(PrivateFluxEvaluationError, match="qualified topology differs"):
        load_private_flux_evaluation_binding(changed_resolved, "flux2-klein")


def test_private_route_stays_out_of_automatic_acceptance(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.correction_production as production_module
    import image_correction.flux2_private_http as http_module
    from image_correction.candidate_coordinator import (
        CandidateRouteCallbacks,
        candidate_routes_from_runtime,
    )
    from image_correction.correction_production import _load_route_capabilities

    dev = load_runtime_settings("configs/dev.yaml", project_root)
    private = _profile(project_root)
    dev_payload = dev.settings.model_dump(mode="python")
    private_local = private.settings.editor.local_for_route("flux2-klein")
    assert private_local is not None
    dev_payload["editor"]["local_services"] = {
        "sdxl": dev_payload["editor"]["local"],
        "flux2-klein": private_local.model_dump(mode="python"),
    }
    dev_payload["editor"]["services"]["flux2-klein"] = private.settings.editor.services[
        "flux2-klein"
    ].model_dump(mode="python")
    dev_payload["correction"]["candidate_policy"]["ordered_service_ids"] = [
        "sdxl",
        "flux2-klein",
    ]
    dev_payload["correction"]["technical_verification"]["flux2-klein"] = dev_payload["correction"][
        "technical_verification"
    ]["sdxl"]
    dev_payload["execution"]["max_edit_rounds"] = 2
    dev_payload["correction"]["review"]["mode"] = "automatic"
    with pytest.raises(ValueError, match="automatic review cannot use non-production"):
        RuntimeSettings.model_validate(dev_payload)
    dev_payload["correction"]["review"]["mode"] = "policy_selectable"
    combined = resolve_runtime_settings(RuntimeSettings.model_validate(dev_payload), project_root)
    _stubbed_reports(monkeypatch, combined)
    binding = load_private_flux_evaluation_binding(combined, "flux2-klein")
    monkeypatch.setattr(
        production_module,
        "load_private_flux_evaluation_binding",
        lambda _resolved, _service_id: binding,
    )
    with pytest.raises(Exception, match="private FLUX HTTP qualification"):
        _load_route_capabilities(combined, "flux2-klein")
    monkeypatch.setattr(http_module, "validate_private_flux_http_report", lambda *_args: object())
    loaded = _load_route_capabilities(combined, "flux2-klein")
    assert loaded == binding.capabilities
    callback = CandidateRouteCallbacks(
        capability_id=loaded.capability_id,
        supports=lambda _authorization: True,
        execute=lambda _context: None,  # type: ignore[arg-type]
        cancel_and_cleanup=lambda _job_id: None,
    )
    routes = candidate_routes_from_runtime(combined, {"sdxl": callback, "flux2-klein": callback})
    assert routes[1].evaluation_only is True
    assert routes[1].production_eligible is False


def test_named_server_uses_only_private_factory_and_closes_on_runner_failure(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.managed_service_server as server_module

    resolved = _profile(project_root)
    events: list[object] = []

    class Service:
        config = type("Config", (), {"max_concurrent_requests": 2, "shutdown_timeout_seconds": 4})()

        def close(self, *, timeout_seconds: float) -> None:
            events.append(("closed", timeout_seconds))

    monkeypatch.setattr(server_module, "managed_runtime_environment", lambda *_args: nullcontext())
    monkeypatch.setattr(
        server_module,
        "_load_editor_capabilities",
        lambda *_args: pytest.fail("normal capability loader must stay closed"),
    )
    monkeypatch.setattr(
        server_module,
        "private_flux_service_from_settings",
        lambda _resolved, route_id: events.append(("route", route_id)) or Service(),
    )
    monkeypatch.setattr(
        server_module,
        "create_editor_app",
        lambda _service, *, private_evaluation_only: (
            events.append(("evaluation", private_evaluation_only)) or FastAPI()
        ),
    )

    def fail_runner(_app: FastAPI, **kwargs: Any) -> None:
        events.append(("port", kwargs["port"]))
        raise OSError("synthetic runner failure")

    with pytest.raises(OSError, match="synthetic runner failure"):
        server_module.serve_editor_service(
            resolved, service_id="flux2-klein-editor", run_server=fail_runner
        )
    assert events[0] == ("route", "flux2-klein")
    assert events[1:] == [("evaluation", True), ("port", 8101), ("closed", 4)]
