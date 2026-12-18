"""Named project-editor route binding and fail-closed evidence tests."""

from __future__ import annotations

import copy
import hashlib
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_support_assembly import _capabilities

import image_correction.managed_service_server as managed_server_module
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_production import (
    CorrectionProductionError,
    _load_external_route_capabilities,
    _load_route_capabilities,
)
from image_correction.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[2]


def _two_local_routes() -> dict[str, object]:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    editor = payload["editor"]
    correction = payload["correction"]
    execution = payload["execution"]
    assert isinstance(editor, dict) and isinstance(correction, dict) and isinstance(execution, dict)
    local = editor["local"]
    services = editor["services"]
    assert isinstance(local, dict) and isinstance(services, dict)
    # R2 WP12-A2: correction reaches dev's managed editors through Images Edit routes.
    # This contract exercises the project-route bindings that editor-serve still uses,
    # so it keeps only the SDXL project route and drops the Images Edit bindings.
    editor["openai_images_routes"] = {}
    for route_id in [item for item in services if item != "sdxl"]:
        del services[route_id]
    first = copy.deepcopy(local)
    second = copy.deepcopy(local)
    second["base_url"] = "http://127.0.0.1:8102/v1"
    second_service = second["service"]
    assert isinstance(second_service, dict)
    second_service.update(service_id="sdxl-editor-second", port=8102)
    editor["local_services"] = {"sdxl": first, "sdxl-second": second}
    route = copy.deepcopy(services["sdxl"])
    assert isinstance(route, dict)
    route.update(base_url=second["base_url"], resource_domain="gpu-1-editors")
    services["sdxl-second"] = route
    candidate = correction["candidate_policy"]
    technical = correction["technical_verification"]
    assert isinstance(candidate, dict) and isinstance(technical, dict)
    candidate["ordered_service_ids"] = ["sdxl", "sdxl-second"]
    technical_entry = technical["sdxl-images-edit"]
    correction["technical_verification"] = {
        "sdxl": copy.deepcopy(technical_entry),
        "sdxl-second": copy.deepcopy(technical_entry),
    }
    preservation = correction["preservation"]
    assert isinstance(preservation, dict)
    preservation_entry = preservation["sdxl-images-edit"]
    correction["preservation"] = {
        "sdxl": copy.deepcopy(preservation_entry),
        "sdxl-second": copy.deepcopy(preservation_entry),
    }
    # Decisions 299c, 300: dev's per-route ADD placement names the dropped mask-free routes;
    # keep the entries of the remaining routes, and the editor_placed block only while a mode
    # still names it.
    automatic_add = correction["review"]["automatic_add"]
    by_route = {
        route_id: mode
        for route_id, mode in automatic_add["placement_mode_by_route"].items()
        if route_id in services
    }
    automatic_add["placement_mode_by_route"] = by_route
    # R-255: an unused editor_placed block is declared ``null``, not omitted.
    if "editor_placed" not in {automatic_add.get("placement_mode"), *by_route.values()}:
        automatic_add["editor_placed"] = None
    # Decision 301d: every verified route has its own edit-batching maximum.
    correction["edit_batching"]["max_edits_per_request_by_route"] = {"sdxl": 5, "sdxl-second": 5}
    execution["max_edit_rounds"] = 2
    return payload


def test_named_local_route_rejects_endpoint_backend_and_credential_mismatch() -> None:
    payload = _two_local_routes()
    route = payload["editor"]["services"]["sdxl-second"]
    route["base_url"] = "http://127.0.0.1:8103/v1"
    with pytest.raises(ValueError, match="endpoint or credential differs"):
        RuntimeSettings.model_validate(payload)

    route["base_url"] = "http://127.0.0.1:8102/v1"
    route["backend"] = "flux2_klein_native_mask"
    with pytest.raises(ValueError, match="WeeLLM route requires HTTP qualification settings"):
        RuntimeSettings.model_validate(payload)

    route["backend"] = "sdxl_inpainting"
    route["service_api_key_file"] = "./.secrets/route.api-key"
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_named_local_route_refuses_a_ca_bundle_the_client_would_ignore() -> None:
    # The editor client trusts the binding's CA bundle, so a differing route copy is refused
    # (EditorSettings.validate_project_route_ca_bundle).
    settings = load_runtime_settings("configs/services/editor-sdxl.example.yaml", ROOT).settings
    payload = settings.model_dump(mode="python")
    (route,) = (
        route
        for route in payload["editor"]["services"].values()
        if route["protocol"] == "project_editor_v1"
    )
    assert route["tls_ca_bundle_file"] == "./tls/sdxl-editor-service-ca.pem"
    RuntimeSettings.model_validate(payload)
    route["tls_ca_bundle_file"] = "./tls/other-ca.pem"
    with pytest.raises(ValueError, match="CA bundle differs from its local binding"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("correction_enabled", [True, False])
def test_named_local_routes_reject_duplicate_managed_service_ids(
    correction_enabled: bool,
) -> None:
    payload = _two_local_routes()
    local_services = payload["editor"]["local_services"]
    first_service = local_services["sdxl"]["service"]
    second_service = local_services["sdxl-second"]["service"]
    second_service["service_id"] = first_service["service_id"]
    if not correction_enabled:
        payload["correction"] = None
    with pytest.raises(ValueError, match="named managed editor service IDs must be unique"):
        RuntimeSettings.model_validate(payload)


def test_named_local_routes_reject_normalized_endpoint_alias() -> None:
    payload = _two_local_routes()
    second = payload["editor"]["local_services"]["sdxl-second"]
    route = payload["editor"]["services"]["sdxl-second"]
    second["base_url"] = "http://127.0.0.1:8100/v1/"
    second["service"]["port"] = 8100
    route["base_url"] = second["base_url"]
    # QA P3-3: two different managed blocks on one listener are now refused first.
    with pytest.raises(ValueError, match="two different managed editors share one listener"):
        RuntimeSettings.model_validate(payload)


def test_editor_serve_selects_named_managed_service(monkeypatch) -> None:
    payload = _two_local_routes()
    payload["editor"]["local_services"]["sdxl-second"]["inference_steps"] = 21
    settings = RuntimeSettings.model_validate(payload)
    resolved = SimpleNamespace(settings=settings, project_paths=ProjectPaths(ROOT))
    selected: list[str] = []
    leases: list[object] = []
    service = SimpleNamespace(
        config=SimpleNamespace(shutdown_timeout_seconds=1, worker_count=1),
        close=lambda **_: None,
        attach_gpu_leases=leases.append,
    )
    monkeypatch.setattr(
        managed_server_module,
        "managed_runtime_environment",
        lambda *_args: nullcontext(),
    )
    monkeypatch.setattr(
        managed_server_module,
        "_load_editor_capabilities",
        lambda route_resolved, *_args: (
            selected.append(
                f"{route_resolved.settings.editor.local.base_url}:"
                f"{route_resolved.settings.editor.local.inference_steps}"
            )
            or _capabilities()
        ),
    )
    monkeypatch.setattr(
        managed_server_module,
        "editor_service_from_settings",
        lambda route_resolved, **_kwargs: (
            selected.append(
                f"{route_resolved.settings.editor.local.base_url}:"
                f"{route_resolved.settings.editor.local.inference_steps}"
            )
            or service
        ),
    )
    monkeypatch.setattr(
        managed_server_module, "create_editor_app", lambda _service, **_kwargs: object()
    )
    monkeypatch.setattr(managed_server_module, "_run_composition", lambda *_args: None)

    managed_server_module.serve_editor_service(resolved, service_id="sdxl-editor-second")

    assert selected == ["http://127.0.0.1:8102/v1:21"] * 2
    assert len(leases) == int(settings.editor.local_services["sdxl-second"].gpu_sharing is not None)
    with pytest.raises(managed_server_module.ManagedServiceServerError, match="no named binding"):
        managed_server_module.serve_editor_service(resolved, service_id="unknown-editor")


def test_flux_route_requires_resolved_settings_before_evidence_or_compute() -> None:
    # ``protocol`` is a required route field; the route under test names the project protocol.
    selected = SimpleNamespace(backend="flux2_klein_native_mask", protocol="project_editor_v1")
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                local=SimpleNamespace(service=object()),
                services={"flux": selected},
            )
        )
    )
    with pytest.raises(CorrectionProductionError, match="exact resolved route settings"):
        _load_route_capabilities(resolved, "flux")  # type: ignore[arg-type]


def test_external_profile_requires_explicit_runtime_identity() -> None:
    payload = load_runtime_settings(
        "configs/external-editor.example.yaml", ROOT
    ).settings.model_dump(mode="python")
    route = payload["editor"]["services"]["external-editor"]
    route["expected_runtime_revision"] = None
    with pytest.raises(ValueError, match="exact runtime identity"):
        RuntimeSettings.model_validate(payload)
    route["expected_runtime_revision"] = "operator-qualified-runtime-revision"
    for managed_only in ("weellm_diffusers", "weellm_diffusers_private_evaluation"):
        route["expected_provider_id"] = managed_only
        with pytest.raises(ValueError, match="managed FLUX provider is not an external route"):
            RuntimeSettings.model_validate(payload)


def test_external_evidence_binds_endpoint_service_model_and_hash(tmp_path: Path) -> None:
    evidence_path = tmp_path / "runs" / "capability.json"
    evidence_path.parent.mkdir()
    capabilities = _capabilities()
    endpoint = "https://editor.internal.example:8443/v1"
    body = (
        '{"schema_version":"project_editor_capability_evidence_v1",'
        '"service_id":"external-editor",'
        '"base_url":"https://editor.internal.example:8443/v1",'
        f'"capabilities":{capabilities.model_dump_json()}}}'
    ).encode()
    evidence_path.write_bytes(body)
    selected = SimpleNamespace(
        capability_evidence_path="runs/capability.json",
        capability_evidence_sha256=hashlib.sha256(body).hexdigest(),
        base_url=endpoint,
        model_id=capabilities.model_id,
        expected_backend_id=capabilities.backend_id,
        expected_provider_id=capabilities.provider_id,
        expected_model_revision=capabilities.model_revision,
        expected_runtime_revision=capabilities.runtime_revision,
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(editor=SimpleNamespace(services={"external-editor": selected})),
        project_paths=SimpleNamespace(
            root=tmp_path,
            resolve=lambda value, **_kwargs: tmp_path / value,
        ),
        component_paths={"editor_route:external-editor:external_evidence": evidence_path},
    )
    assert _load_external_route_capabilities(resolved, "external-editor") == capabilities
    selected.model_id = "other-model"
    with pytest.raises(CorrectionProductionError, match="identity differs"):
        _load_external_route_capabilities(resolved, "external-editor")
    selected.model_id = capabilities.model_id
    selected.expected_runtime_revision = "different-runtime"
    with pytest.raises(CorrectionProductionError, match="identity differs"):
        _load_external_route_capabilities(resolved, "external-editor")
    selected.expected_runtime_revision = capabilities.runtime_revision
    selected.expected_provider_id = "different-provider"
    with pytest.raises(CorrectionProductionError, match="identity differs"):
        _load_external_route_capabilities(resolved, "external-editor")
    selected.expected_provider_id = capabilities.provider_id
    selected.capability_evidence_sha256 = "0" * 64
    with pytest.raises(CorrectionProductionError, match="evidence is invalid"):
        _load_external_route_capabilities(resolved, "external-editor")
    selected.capability_evidence_sha256 = hashlib.sha256(body).hexdigest()
    other_path = evidence_path.parent / "other.json"
    other_path.write_bytes(body)
    resolved.component_paths["editor_route:external-editor:external_evidence"] = other_path
    with pytest.raises(CorrectionProductionError, match="evidence is invalid"):
        _load_external_route_capabilities(resolved, "external-editor")
    resolved.component_paths["editor_route:external-editor:external_evidence"] = evidence_path
    private = capabilities.model_copy(update={"provider_id": "weellm_diffusers_private_evaluation"})
    private_body = body.replace(
        capabilities.model_dump_json().encode(), private.model_dump_json().encode()
    )
    evidence_path.write_bytes(private_body)
    selected.capability_evidence_sha256 = hashlib.sha256(private_body).hexdigest()
    selected.expected_provider_id = "weellm_diffusers_private_evaluation"
    with pytest.raises(CorrectionProductionError, match="exceeds client contract"):
        _load_external_route_capabilities(resolved, "external-editor")
