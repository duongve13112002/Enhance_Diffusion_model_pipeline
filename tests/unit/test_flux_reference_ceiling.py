"""R3-ADD-OPTIONS option 3: the FLUX.2 Klein reference ceiling is validated configuration."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError
from test_flux2_editor import backend_config
from test_flux2_multireference import WireBackend, _experimental_capabilities, _wire_service
from test_private_flux_evaluation import _stubbed_reports

from image_correction.config import (
    FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
    LocalEditorSettings,
    load_runtime_settings,
)
from image_correction.editor_service import EditorManagedService
from image_correction.local_editor import EditorBackendRegistry
from image_correction.private_flux_evaluation import load_flux_route_binding
from image_correction.reviewed_authorizations import runtime_config_sha256

_PRIVATE = "configs/r1-private-flux-evaluation.example.yaml"


def _with_local(resolved, local: LocalEditorSettings):  # type: ignore[no-untyped-def]
    editor = resolved.settings.editor
    settings = resolved.settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={"local_services": {**editor.local_services, "flux2-klein": local}}
            )
        }
    )
    return replace(resolved, settings=settings)


def test_ceiling_is_declared_in_dumps_and_evidence_and_round_trips(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.backend == "flux2_klein_native_mask"
    assert local.flux_reference_ceiling == 3
    # R-255: declared in the profile, so the dump and the edit evidence carry it.
    assert local.model_dump(mode="json")["flux_reference_ceiling"] == 3
    assert local.edit_evidence_projection()["flux_reference_ceiling"] == 3
    payload = local.model_dump(mode="python")
    assert LocalEditorSettings.model_validate(payload) == local
    sdxl = resolved.settings.editor.local_for_route("sdxl")
    assert sdxl is not None and sdxl.flux_reference_ceiling is None


def test_missing_ceiling_is_refused_on_every_backend(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    for route in ("flux2-klein", "sdxl"):
        local = resolved.settings.editor.local_for_route(route)
        assert local is not None
        payload = local.model_dump(mode="python")
        del payload["flux_reference_ceiling"]
        with pytest.raises(ValidationError, match="declare every setting explicitly"):
            LocalEditorSettings.model_validate(payload)


def test_ceiling_four_admits_and_advertises_four_references(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_runtime_settings(_PRIVATE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.reference_hard_limit == 3
    payload = local.model_dump(mode="python")
    with pytest.raises(ValidationError, match="configured FLUX ceiling"):
        LocalEditorSettings.model_validate({**payload, "reference_hard_limit": 4})
    raised = LocalEditorSettings.model_validate(
        {
            **payload,
            "flux_reference_ceiling": FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
            "reference_hard_limit": 4,
            "max_total_reference_pixels": 4 * local.max_pixels_per_reference,
        }
    )
    assert raised.model_dump(mode="json")["flux_reference_ceiling"] == 4
    changed = _with_local(resolved, raised)
    assert runtime_config_sha256(changed) != runtime_config_sha256(resolved)
    _stubbed_reports(monkeypatch, changed)
    capabilities = load_flux_route_binding(changed, "flux2-klein").capabilities
    # The bound flows to the route capability the orchestrator sees.
    assert capabilities.max_reference_images == 4


def test_lower_ceiling_refuses_the_profile_hard_limit(project_root: Path) -> None:
    local = load_runtime_settings(_PRIVATE, project_root).settings.editor.local_for_route(
        "flux2-klein"
    )
    assert local is not None
    payload = local.model_dump(mode="python")
    with pytest.raises(ValidationError, match="configured FLUX ceiling"):
        LocalEditorSettings.model_validate({**payload, "flux_reference_ceiling": 2})
    lowered = LocalEditorSettings.model_validate(
        {
            **payload,
            "flux_reference_ceiling": 1,
            "reference_hard_limit": 1,
            "reference_soft_limit": 1,
        }
    )
    assert lowered.reference_hard_limit == 1


def _registry(_slot: int) -> EditorBackendRegistry:
    registry = EditorBackendRegistry()
    registry.register(WireBackend())
    return registry


@pytest.mark.parametrize("value", [0, 5, True, 3.0, "3"])
def test_ceiling_outside_the_artifact_range_or_type_is_refused(
    project_root: Path, value: object
) -> None:
    local = load_runtime_settings("configs/dev.yaml", project_root).settings.editor.local_for_route(
        "flux2-klein"
    )
    assert local is not None
    with pytest.raises(ValidationError, match="flux_reference_ceiling"):
        LocalEditorSettings.model_validate(
            {**local.model_dump(mode="python"), "flux_reference_ceiling": value}
        )


def test_ceiling_must_be_null_off_flux_and_set_on_flux(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    sdxl = resolved.settings.editor.local_for_route("sdxl")
    assert sdxl is not None and sdxl.backend == "sdxl_inpainting"
    with pytest.raises(ValidationError, match=r"null on every other backend"):
        LocalEditorSettings.model_validate(
            {**sdxl.model_dump(mode="python"), "flux_reference_ceiling": 3}
        )
    flux = resolved.settings.editor.local_for_route("flux2-klein")
    assert flux is not None
    with pytest.raises(ValidationError, match=r"required for a FLUX\.2 Klein listener"):
        LocalEditorSettings.model_validate(
            {**flux.model_dump(mode="python"), "flux_reference_ceiling": None}
        )


def test_worker_and_service_accept_four_and_refuse_five(project_tmp: Path) -> None:
    base = replace(
        backend_config(project_tmp),
        reference_evaluation_enabled=True,
        reference_hard_limit=1,
        reference_soft_limit=1,
        max_total_reference_pixels=1_048_576,
    )
    assert replace(base, reference_hard_limit=4).reference_hard_limit == 4
    with pytest.raises(ValueError, match="reference evaluation policy"):
        replace(base, reference_hard_limit=5)
    template = _wire_service()
    try:
        four = replace(template.config, reference_hard_limit=4, max_total_reference_pixels=1024)
        service = EditorManagedService(four, _experimental_capabilities(4), _registry)
        service.close()
        with pytest.raises(ValueError, match="exact evidence-bound capability"):
            EditorManagedService(
                replace(four, reference_hard_limit=5),
                _experimental_capabilities(5),
                _registry,
            )
    finally:
        template.close()
