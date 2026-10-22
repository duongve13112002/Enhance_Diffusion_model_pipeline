"""The FLUX.2 Klein reference bound is ``reference_hard_limit``, capped by the model card.

R3-CONFIG-EFFECT-FOLLOWUP removed ``flux_reference_ceiling``: it only restated a bound on
``reference_hard_limit``, which is the value the listener, worker and route honour.
"""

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


@pytest.mark.parametrize("route", ["flux2-klein", "sdxl"])
def test_the_removed_ceiling_key_is_refused(project_root: Path, route: str) -> None:
    local = load_runtime_settings("configs/dev.yaml", project_root).settings.editor.local_for_route(
        route
    )
    assert local is not None
    assert "flux_reference_ceiling" not in local.edit_evidence_projection()
    with pytest.raises(ValidationError, match="Extra inputs"):
        LocalEditorSettings.model_validate(
            {**local.model_dump(mode="python"), "flux_reference_ceiling": 3}
        )


def test_hard_limit_four_admits_and_advertises_four_references(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_runtime_settings(_PRIVATE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.reference_hard_limit == 3
    raised = LocalEditorSettings.model_validate(
        {
            **local.model_dump(mode="python"),
            "reference_hard_limit": FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
            "max_total_reference_pixels": 4 * local.max_pixels_per_reference,
        }
    )
    changed = _with_local(resolved, raised)
    assert runtime_config_sha256(changed) != runtime_config_sha256(resolved)
    _stubbed_reports(monkeypatch, changed)
    capabilities = load_flux_route_binding(changed, "flux2-klein").capabilities
    # The bound flows to the route capability the orchestrator sees.
    assert capabilities.max_reference_images == 4


def test_hard_limit_above_the_model_card_is_refused(project_root: Path) -> None:
    local = load_runtime_settings(_PRIVATE, project_root).settings.editor.local_for_route(
        "flux2-klein"
    )
    assert local is not None
    payload = local.model_dump(mode="python")
    with pytest.raises(ValidationError, match=r"FLUX\.2 Klein input ceiling"):
        LocalEditorSettings.model_validate(
            {
                **payload,
                "reference_hard_limit": FLUX2_KLEIN_MAX_REFERENCE_IMAGES + 1,
                "max_total_reference_pixels": 5 * local.max_pixels_per_reference,
            }
        )
    lowered = LocalEditorSettings.model_validate(
        {**payload, "reference_hard_limit": 1, "reference_soft_limit": 1}
    )
    assert lowered.reference_hard_limit == 1


def _registry(_slot: int) -> EditorBackendRegistry:
    registry = EditorBackendRegistry()
    registry.register(WireBackend())
    return registry


def test_worker_and_service_accept_four_and_refuse_five(project_tmp: Path) -> None:
    base = replace(
        backend_config(project_tmp),
        reference_evaluation_enabled=True,
        reference_size_policy="one_size",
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
