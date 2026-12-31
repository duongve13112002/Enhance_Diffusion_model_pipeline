"""CPU contract tests for the managed FLUX route binding and service boundary."""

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
from image_correction.editor_service import create_editor_app
from image_correction.flux2_editor import FLUX2_RUNTIME_REVISION
from image_correction.flux2_service_concurrency_smoke import Flux2ServiceReport
from image_correction.flux2_smoke import Flux2QualificationReport
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem
from image_correction.private_flux_evaluation import (
    FluxRouteError,
    flux_service_from_settings,
    load_flux_route_binding,
)
from tests.config_factories import (
    gguf_package_identity,
    keep_unchanged_off_payload,
    make_editor_service_config,
    safetensors_package_identity,
)

FLUX_IDENTITY = gguf_package_identity("flux2_klein_native_mask")


def _profile(project_root: Path) -> Any:
    return load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)


def _native_ordered_routes(payload: dict[str, Any]) -> None:
    """Switch the ordered dev routes to native_only so automatic review stays valid.

    Automatic review is refused while an ordered route uses deterministic_composite
    (R2 WP11 QA, PM decision pending user review).
    """

    for route in payload["correction"]["candidate_policy"]["ordered_service_ids"]:
        payload["correction"]["preservation"][route] = {
            "mask_dilation_px": 0,
            "mask_dilation_scope": "all",
            "max_resolution": None,
            "strategy": "native_only",
            "inner_feather_px": None,
            "png_compress_level": None,
            "max_feather_pixel_passes": None,
            "candidate_color_metadata": None,
            "restore_resample": None,
            "source_resample": None,
            "keep_unchanged": keep_unchanged_off_payload(),
        }


def _stubbed_reports(monkeypatch: pytest.MonkeyPatch, resolved: Any) -> dict[str, Any]:
    import image_correction.managed_service_server as server_module
    import image_correction.private_flux_evaluation as private_module

    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    base = Flux2QualificationReport.model_construct(
        evidence_type="gpu_live",
        backend_id="flux2_klein_native_mask",
        provider_id="weellm_diffusers",
        model_id="flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
        model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
        runtime_revision=FLUX2_RUNTIME_REVISION,
        package_identity=FLUX_IDENTITY,
        mask_convention="white pixels identify editable source pixels",
        source_sha256="1" * 64,
        source_width=64,
        source_height=64,
        cases=(
            SimpleNamespace(name="batch_a", mask_sha256="2" * 64),
            SimpleNamespace(name="batch_b", mask_sha256="3" * 64),
        ),
    )
    concurrent = Flux2ServiceReport.model_construct(
        evidence_type="gpu_live",
        backend_id=base.backend_id,
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        package_identity=FLUX_IDENTITY,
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
        "validate_flux2_qualification_report",
        lambda *_args: reports["base"],
    )
    monkeypatch.setattr(
        private_module,
        "validate_flux2_service_concurrency_report",
        lambda *_args: reports["concurrent"],
    )
    monkeypatch.setattr(
        Flux2QualificationReport,
        "model_validate_json",
        classmethod(lambda _cls, _raw: reports["base"]),
    )
    monkeypatch.setattr(
        Flux2ServiceReport,
        "model_validate_json",
        classmethod(lambda _cls, _raw: reports["concurrent"]),
    )
    return reports


def test_flux_route_is_a_normal_loopback_route_with_explicit_controls(
    project_root: Path,
) -> None:
    route = _profile(project_root).settings.editor.services["flux2-klein"]
    # Start from an unbound HTTP pair so the pairing rules are exercised independently
    # of whichever live report the checked-in profile currently binds.
    payload = {
        **route.model_dump(mode="python"),
        "http_evidence_path": None,
        "http_evidence_sha256": None,
    }
    for retired in (
        "private_evaluation_enabled",
        "private_license_ambiguity_acknowledged",
        "private_reference_evaluation_enabled",
        "private_http_evidence_path",
    ):
        with pytest.raises(ValueError, match="Extra inputs are not permitted"):
            EditorServiceSelectionSettings.model_validate({**payload, retired: True})
    production = EditorServiceSelectionSettings.model_validate(
        {**payload, "production_eligible": True, "evaluation_only": False}
    )
    assert production.production_eligible and not production.evaluation_only
    with pytest.raises(ValueError, match="cannot be production eligible"):
        EditorServiceSelectionSettings.model_validate(
            {**payload, "production_eligible": True, "evaluation_only": True}
        )
    for field in ("reference_evaluation_enabled", "http_evidence_path", "http_evidence_sha256"):
        omitted = {key: value for key, value in payload.items() if key != field}
        with pytest.raises(ValueError, match="must declare its reference and HTTP evidence"):
            EditorServiceSelectionSettings.model_validate(omitted)
    with pytest.raises(ValueError, match="loopback managed project editor route"):
        EditorServiceSelectionSettings.model_validate({**payload, "allow_remote_endpoint": True})
    with pytest.raises(ValueError, match="requires HTTP qualification settings"):
        EditorServiceSelectionSettings.model_validate({**payload, "http_qualification": None})
    with pytest.raises(ValueError, match="path and hash must be paired"):
        EditorServiceSelectionSettings.model_validate(
            {**payload, "http_evidence_path": "./runs/x/flux2-http-qualification.json"}
        )
    with pytest.raises(ValueError, match="HTTP evidence hash is invalid"):
        EditorServiceSelectionSettings.model_validate(
            {
                **payload,
                "http_evidence_path": "./runs/x/flux2-http-qualification.json",
                "http_evidence_sha256": "Z" * 64,
            }
        )
    sdxl = {
        **{key: value for key, value in payload.items() if key != "http_qualification"},
        "backend": "sdxl_inpainting",
        "model_id": "sdxl-inpaint-0.1",
        "http_evidence_path": None,
        "http_evidence_sha256": None,
    }
    with pytest.raises(ValueError, match="only valid on a managed WeeLLM route"):
        EditorServiceSelectionSettings.model_validate(
            {**sdxl, "reference_evaluation_enabled": True}
        )
    with pytest.raises(ValueError, match="belongs only to a managed WeeLLM route"):
        EditorServiceSelectionSettings.model_validate(
            {**sdxl, "http_qualification": payload["http_qualification"]}
        )


@pytest.mark.parametrize("provider", ["weellm_diffusers", "weellm_diffusers_private_evaluation"])
def test_external_route_cannot_claim_the_managed_flux_provider(provider: str) -> None:
    with pytest.raises(ValueError, match="managed FLUX provider"):
        EditorServiceSelectionSettings.model_validate(
            {
                "verify_with_diagnostic_support": False,
                "protocol": "project_editor_v1",
                "backend": "external",
                "model_id": "external-editor",
                "base_url": "https://editor.example.test:8443/v1",
                "allow_remote_endpoint": True,
                "service_api_key_file": "./.secrets/editor.token",
                "tls_ca_bundle_file": None,
                "enabled": True,
                "production_eligible": False,
                "evaluation_only": True,
                "resource_domain": "remote-editor",
                "capability_evidence_path": "./runs/x/evidence.json",
                "capability_evidence_sha256": "a" * 64,
                "expected_backend_id": "flux2_klein_native_mask",
                "expected_provider_id": provider,
                "expected_model_revision": "e7b7dc27f91deacad38e78976d1f2b499d76a294",
                "expected_runtime_revision": FLUX2_RUNTIME_REVISION,
            }
        )


@pytest.mark.parametrize(
    ("profile", "order"),
    [
        # R2 WP12-A2: dev reaches both managed editors through their Images Edit routes.
        # Decision 280: the 8 GB dev chain is FLUX.2 Klein only.
        ("configs/dev.yaml", ("flux2-klein-images-edit",)),
        ("configs/r1-c06-three-route-evaluation.example.yaml", ("flux2-klein", "sdxl")),
        # R2 WP12-B2c: the served Images Edit route of the three-reference listener only.
        ("configs/r1-private-flux-evaluation.example.yaml", ("flux2-klein-images-edit",)),
    ],
)
def test_development_and_evaluation_profiles_order_flux_before_sdxl(
    project_root: Path, profile: str, order: tuple[str, ...]
) -> None:
    settings = load_runtime_settings(profile, project_root).settings
    assert settings.correction is not None
    ordered = settings.correction.candidate_policy.ordered_service_ids
    assert ordered[: len(order)] == order
    route = settings.editor.services["flux2-klein"]
    local = settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.model_package_support_status == "implemented"
    assert route.reference_evaluation_enabled is local.reference_evaluation_enabled
    assert {"reference_evaluation_enabled", "http_evidence_path", "http_evidence_sha256"} <= (
        route.model_fields_set
    )


def test_dev_profile_flux_route_is_production_eligible_and_reference_free(
    project_root: Path,
) -> None:
    settings = load_runtime_settings("configs/dev.yaml", project_root).settings
    route = settings.editor.services["flux2-klein"]
    local = settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    assert route.production_eligible and not route.evaluation_only
    assert not route.reference_evaluation_enabled and local.reference_hard_limit == 0
    assert settings.execution.max_edit_rounds >= 2
    assert local.service.service_id == "flux2-klein-editor"
    assert settings.editor.services["sdxl"].production_eligible


def test_flux_route_reference_setting_must_match_its_local_binding(project_root: Path) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    payload["editor"]["services"]["flux2-klein"]["reference_evaluation_enabled"] = True
    with pytest.raises(ValueError, match="reference setting differs from its local binding"):
        RuntimeSettings.model_validate(payload)


def test_reference_example_is_local_and_evaluation_only(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    settings = resolved.settings
    assert settings.correction is not None
    # Correction refuses project_editor_v1 routes, so it orders the served route only.
    assert settings.correction.candidate_policy.ordered_service_ids == ("flux2-klein-images-edit",)
    assert set(settings.correction.technical_verification) == {"flux2-klein-images-edit"}
    assert settings.correction.preservation["flux2-klein-images-edit"].max_resolution is None
    images = settings.editor.openai_images_routes["flux2-klein-images-edit"]
    local = settings.editor.local_services["flux2-klein"]
    # Decisions 59 and 63: the binding downscales to the listener's refusal cap and
    # admits raw references up to its whole input budget; decision 100 also requires
    # a client-side prompt counter on the managed route.
    assert images.reference_max_pixels == local.max_pixels_per_reference == 1_048_576
    assert images.max_raw_reference_pixels == images.max_input_pixels == 16_777_216
    assert images.runtime_id == "editor-serve" and images.prompt_tokenizer_path is not None
    assert settings.editor.services["flux2-klein"].reference_evaluation_enabled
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
    monkeypatch.setattr(private_module, "validate_flux2_qualification_report", validate_base)
    monkeypatch.setattr(
        private_module, "validate_flux2_service_concurrency_report", validate_service
    )
    binding = load_flux_route_binding(resolved, "flux2-klein")
    assert binding.route_id == "flux2-klein"
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    assert binding.capabilities.prompt_contract == local.prompt_contract
    assert binding.capabilities.prompt_projections == local.prompt_projections
    assert verified_from == [resolved, resolved]
    assert len(validated_from) == 2 and validated_from[0] is validated_from[1]

    with pytest.raises(FluxRouteError, match="no exact managed binding"):
        load_flux_route_binding(resolved, "missing")
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"base_report_sha256": "f" * 64}
    )
    with pytest.raises(FluxRouteError, match="measured capability differs"):
        load_flux_route_binding(resolved, "flux2-klein")


def test_flux_loader_binds_both_live_reports_and_route_identity(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _profile(project_root)
    reports = _stubbed_reports(monkeypatch, resolved)
    binding = load_flux_route_binding(resolved, "flux2-klein")
    capability = binding.capabilities
    assert binding.managed_service_id == "flux2-klein-editor"
    assert capability.provider_id == "weellm_diffusers"
    assert capability.capability_id.startswith("flux2-native-mask-")
    assert capability.max_reference_images == 0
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
    with pytest.raises(FluxRouteError, match="both live qualification"):
        load_flux_route_binding(resolved, "flux2-klein")
    reports["concurrent"] = reports["concurrent"].model_copy(update={"evidence_type": "gpu_live"})
    reports["base"] = reports["base"].model_copy(update={"evidence_type": "cpu_contract"})
    with pytest.raises(FluxRouteError, match="both live qualification"):
        load_flux_route_binding(resolved, "flux2-klein")


def test_flux_loader_rejects_stale_or_changed_evidence(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.private_flux_evaluation as private_module

    resolved = _profile(project_root)
    reports = _stubbed_reports(monkeypatch, resolved)
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"base_report_sha256": "f" * 64}
    )
    with pytest.raises(FluxRouteError, match="measured capability differs"):
        load_flux_route_binding(resolved, "flux2-klein")
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    reports["concurrent"] = reports["concurrent"].model_copy(
        update={"base_report_sha256": local.service.capability_evidence_sha256}
    )
    # R2 P4a (D3): either report naming another package than the configured one.
    for name, identity in (
        ("base", safetensors_package_identity("flux2_klein_native_mask")),
        ("concurrent", FLUX_IDENTITY.model_copy(update={"transformer_digest": "f" * 64})),
    ):
        original = reports[name]
        reports[name] = original.model_copy(update={"package_identity": identity})
        with pytest.raises(FluxRouteError, match="measured capability differs"):
            load_flux_route_binding(resolved, "flux2-klein")
        reports[name] = original
    assert load_flux_route_binding(resolved, "flux2-klein").capabilities.model_id == (
        FLUX_IDENTITY.model_id
    )
    monkeypatch.setattr(
        private_module,
        "validate_flux2_service_concurrency_report",
        lambda *_args: (_ for _ in ()).throw(ValueError("stale")),
    )
    with pytest.raises(FluxRouteError, match="evidence is invalid"):
        load_flux_route_binding(resolved, "flux2-klein")


def test_flux_asgi_exposure_requires_the_evidence_bound_provider(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _profile(project_root)
    _stubbed_reports(monkeypatch, resolved)
    capabilities = load_flux_route_binding(resolved, "flux2-klein").capabilities
    retired = capabilities.model_copy(update={"provider_id": "weellm_diffusers_private_evaluation"})
    fake = SimpleNamespace(_concurrency_qualification=False, capabilities=retired)
    with pytest.raises(ValueError, match="evidence-bound managed capability"):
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


def test_flux_service_has_two_caller_raw_candidates_and_unloads(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.editor_service as service_module

    resolved = _profile(project_root)
    _stubbed_reports(monkeypatch, resolved)
    binding = load_flux_route_binding(resolved, "flux2-klein")
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    route_settings = resolved.settings.model_copy(
        update={"editor": resolved.settings.editor.model_copy(update={"local": local})}
    )
    route_resolved = resolve_runtime_settings(route_settings, project_root)
    assert route_resolved.settings.editor.local is route_resolved.settings.editor.local_for_route(
        "flux2-klein"
    )
    configured = make_editor_service_config(
        max_image_bytes=1_000_000,
        max_image_pixels=1_000_000,
        max_request_body_bytes=2_000_000,
        max_output_bytes=1_000_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.1,
        request_deadline_seconds=3,
        worker_startup_timeout_seconds=2.0,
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

    def registry_factory(_resolved: Any, *, resource_envelope: Any) -> Any:
        assert resource_envelope is None

        def make(_slot: int) -> EditorBackendRegistry:
            backend = _SyntheticFluxBackend(batches)
            backends.append(backend)
            registry = EditorBackendRegistry()
            registry.register(backend)
            return registry

        return make

    monkeypatch.setattr(service_module, "_registry_factory_from_settings", registry_factory)
    service = flux_service_from_settings(route_resolved, "flux2-klein")
    try:
        app = create_editor_app(service)

        async def info() -> dict[str, Any]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                response = await client.get("/v1/service-info")
                assert response.status_code == 200
                return response.json()

        advertised = asyncio.run(info())
        assert "evaluation_only" not in advertised
        assert advertised["server_pid"] == os.getpid()
        assert advertised["capabilities"]["provider_id"] == "weellm_diffusers"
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

                first, second = await asyncio.gather(send("flux-http-a"), send("flux-http-b"))
                info_response = await client.get("/v1/service-info")
                wrong = make_request("flux-http-wrong", active_capabilities=binding.capabilities)
                wrong = wrong.model_copy(
                    update={
                        "capabilities": wrong.capabilities.model_copy(
                            update={"capability_id": "flux-http-wrong-capability"}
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
            set(batch["request_ids"]) == {"flux-http-a", "flux-http-b"}
            for batch in http_info["recent_batches"]
        )
        barrier = Barrier(3)

        def call(request_id: str) -> Any:
            barrier.wait(timeout=3)
            return service.edit(make_request(request_id, active_capabilities=binding.capabilities))

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(call, "flux-a-complete")
            second = pool.submit(call, "flux-b-complete")
            barrier.wait(timeout=3)
            results = (first.result(timeout=3), second.result(timeout=3))
        assert len(batches) == 2 and all(len(batch) == 2 for batch in batches)
        observed = asyncio.run(info())
        assert len(observed["recent_batches"]) == 2
        assert set(observed["recent_batches"][-1]["request_ids"]) == {
            "flux-a-complete",
            "flux-b-complete",
        }
        assert observed["concurrency"]["max_batch_size"] == 2
        assert all(result.provenance is not None for result in results)
        assert all(result.provenance.raw_candidate_retained for result in results)
        assert results[0].candidate != results[1].candidate
        with pytest.raises(ServiceDeadlineError):
            service.edit(
                make_request("flux-cancelled", active_capabilities=binding.capabilities),
                timeout_seconds=0.001,
            )
    finally:
        service.close()
    assert service.snapshot().worker_count == 0
    assert all(backend.unloaded for backend in backends)
    restarted = flux_service_from_settings(route_resolved, "flux2-klein")
    try:
        resumed = restarted.edit(
            make_request("flux-restarted-complete", active_capabilities=binding.capabilities)
        )
        assert resumed.provenance is not None and resumed.provenance.raw_candidate_retained
    finally:
        restarted.close()
    assert restarted.snapshot().worker_count == 0


def test_flux_service_rejects_capacity_or_route_mismatch(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _profile(project_root)
    _stubbed_reports(monkeypatch, resolved)
    with pytest.raises(FluxRouteError, match="no exact managed binding"):
        flux_service_from_settings(resolved, "another-editor")
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    assert local.resources is not None and local.vram_budget_bytes is not None
    two_gpus = local.resources.model_copy(
        update={
            "gpu_ids": (0, 1),
            "gpu_vram_budget_bytes": dict.fromkeys((0, 1), local.vram_budget_bytes),
        }
    )
    changed = local.model_copy(update={"resources": two_gpus})
    assert changed.gpu_count == 2 and changed.max_gpu_workers == 2
    route_settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={"local": changed, "local_services": {"flux2-klein": changed}}
            )
        }
    )
    changed_resolved = resolve_runtime_settings(route_settings, project_root)
    with pytest.raises(FluxRouteError, match="qualified topology differs"):
        load_flux_route_binding(changed_resolved, "flux2-klein")


def test_production_composition_selects_flux_first_only_with_current_evidence(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.correction_production as production_module
    import image_correction.flux2_private_http as http_module
    from image_correction.candidate_coordinator import (
        CandidateRouteCallbacks,
        candidate_routes_from_runtime,
    )
    from image_correction.correction_production import (
        CorrectionProductionError,
        _load_route_capabilities,
    )

    dev = load_runtime_settings("configs/dev.yaml", project_root)
    payload = dev.settings.model_dump(mode="python")
    _native_ordered_routes(payload)
    payload["correction"]["review"]["mode"] = "automatic"
    combined = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    _stubbed_reports(monkeypatch, combined)
    binding = load_flux_route_binding(combined, "flux2-klein")
    monkeypatch.setattr(
        production_module,
        "load_flux_route_binding",
        lambda _resolved, _service_id: binding,
    )

    def stale(*_args: Any) -> None:
        raise http_module.FluxHttpError("stale HTTP evidence")

    monkeypatch.setattr(http_module, "validate_flux_http_report", stale)
    with pytest.raises(CorrectionProductionError, match="evidence is unavailable or stale"):
        _load_route_capabilities(combined, "flux2-klein")
    monkeypatch.setattr(http_module, "validate_flux_http_report", lambda *_args: object())
    loaded = _load_route_capabilities(combined, "flux2-klein")
    assert loaded == binding.capabilities
    callback = CandidateRouteCallbacks(
        capability_id=loaded.capability_id,
        supports=lambda _authorization: True,
        execute=lambda _context: None,  # type: ignore[arg-type]
        cancel_and_cleanup=lambda _job_id: None,
    )
    # Decision 280: FLUX.2 Klein is the whole dev production chain.
    routes = candidate_routes_from_runtime(combined, {"flux2-klein-images-edit": callback})
    assert [route.service_id for route in routes] == ["flux2-klein-images-edit"]
    assert routes[0].production_eligible is True
    assert routes[0].evaluation_only is False


def test_evaluation_only_flux_route_stays_out_of_automatic_acceptance(
    project_root: Path,
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    # R2 WP12-A2: the ordered FLUX route is its Images Edit route.
    payload["editor"]["services"]["flux2-klein-images-edit"]["production_eligible"] = False
    payload["editor"]["services"]["flux2-klein-images-edit"]["evaluation_only"] = True
    _native_ordered_routes(payload)
    payload["correction"]["review"]["mode"] = "automatic"
    with pytest.raises(ValueError, match="automatic review cannot use non-production"):
        RuntimeSettings.model_validate(payload)


def test_reference_enabled_flux_route_is_refused_for_correction_routing(
    project_root: Path,
) -> None:
    from image_correction.correction_production import (
        CorrectionProductionError,
        _load_route_capabilities,
    )

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    with pytest.raises(CorrectionProductionError, match="only through a served Images Edit"):
        _load_route_capabilities(resolved, "flux2-klein")


def test_named_server_uses_the_flux_factory_and_closes_on_runner_failure(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.managed_service_server as server_module

    resolved = _profile(project_root)
    events: list[object] = []

    class Service:
        config = type(
            "Config",
            (),
            {"max_concurrent_requests": 2, "shutdown_timeout_seconds": 4, "worker_count": 1},
        )()

        def attach_gpu_leases(self, leases: Any) -> None:
            events.append(("gpu_leases", leases.snapshot()["slot_gpu_ids"]))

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
        "flux_service_from_settings",
        lambda _resolved, route_id: events.append(("route", route_id)) or Service(),
    )
    monkeypatch.setattr(
        server_module,
        "create_editor_app",
        lambda _service, **_kwargs: (
            events.append(("app", _service.__class__.__name__)) or FastAPI()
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
    assert events[1:] == [
        ("gpu_leases", {"0": [0]}),
        ("app", "Service"),
        ("port", 8101),
        ("closed", 4),
    ]


def test_reference_route_serve_requires_current_http_evidence_except_owned_child(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as http_module
    import image_correction.managed_service_server as server_module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    events: list[object] = []

    class Service:
        config = type(
            "Config",
            (),
            {"max_concurrent_requests": 2, "shutdown_timeout_seconds": 4, "worker_count": 1},
        )()

        def attach_gpu_leases(self, _leases: Any) -> None:
            events.append("gpu_leases")

        def close(self, *, timeout_seconds: float) -> None:
            events.append("closed")

    monkeypatch.setattr(server_module, "managed_runtime_environment", lambda *_args: nullcontext())
    monkeypatch.setattr(
        server_module, "load_flux_route_binding", lambda *_args: events.append("binding")
    )
    monkeypatch.setattr(
        server_module,
        "flux_service_from_settings",
        lambda *_args: events.append("service") or Service(),
    )
    monkeypatch.setattr(server_module, "create_editor_app", lambda _service, **_kwargs: FastAPI())

    def stale(*_args: Any) -> None:
        raise http_module.FluxHttpError("stale")

    monkeypatch.setattr(http_module, "validate_flux_http_report", stale)
    with pytest.raises(server_module.ManagedServiceServerError, match="route evidence is invalid"):
        server_module.serve_editor_service(
            resolved, service_id="flux2-klein-editor", run_server=lambda *_a, **_k: None
        )
    assert "service" not in events
    server_module.serve_editor_service(
        resolved,
        service_id="flux2-klein-editor",
        run_server=lambda *_a, **_k: None,
        http_qualification_child=True,
    )
    assert events[-3:] == ["service", "gpu_leases", "closed"]
    with pytest.raises(server_module.ManagedServiceServerError, match="child flag is invalid"):
        server_module.serve_editor_service(
            resolved,
            service_id="flux2-klein-editor",
            run_server=lambda *_a, **_k: None,
            http_qualification_child=1,  # type: ignore[arg-type]
        )
