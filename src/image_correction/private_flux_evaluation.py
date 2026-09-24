"""Exact private FLUX evaluation evidence and service boundary."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .config import FLUX2_KLEIN_REVISION, ResolvedRuntimeSettings, resolve_runtime_settings
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    IdempotencySupport,
    MaskExecutionEvidence,
    MaskTransport,
    ReferenceSupport,
)
from .flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_MODEL_ID,
    FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION,
)
from .flux2_service_concurrency_smoke import (
    Flux2PrivateServiceReport,
    Flux2ServiceConcurrencyError,
    validate_flux2_private_service_concurrency_report,
)
from .flux2_smoke import (
    Flux2PrivateEvaluationError,
    Flux2PrivateQualificationReport,
    validate_flux2_private_qualification_report,
)

if TYPE_CHECKING:
    from .editor_service import EditorManagedService
    from .resource_envelope import ResourceInventoryProbe


class PrivateFluxEvaluationError(RuntimeError):
    """Private evaluation setup failed without exposing local artifact paths."""


@dataclass(frozen=True, slots=True)
class PrivateFluxEvaluationBinding:
    """A route-scoped evaluation capability, never a release capability."""

    route_id: str
    managed_service_id: str
    base_url: str
    base_report_sha256: str
    service_report_sha256: str
    capabilities: EditorCapabilities
    source_sha256: str
    source_width: int
    source_height: int
    batch_a_mask_sha256: str
    batch_b_mask_sha256: str


def load_private_flux_evaluation_binding(
    resolved: ResolvedRuntimeSettings, route_id: str
) -> PrivateFluxEvaluationBinding:
    """Require two exact live reports before constructing an evaluation capability."""

    from .managed_service_server import ManagedServiceServerError, _verified_evidence

    editor = resolved.settings.editor
    route = editor.services.get(route_id)
    local = editor.local_for_route(route_id)
    if route is None or local is None or local.service is None:
        raise PrivateFluxEvaluationError("private FLUX route has no exact managed binding")
    service = local.service
    if (
        route.protocol != "project_editor_v1"
        or route.backend != "flux2_klein_native_mask"
        or route.model_id != local.model_package_id
        or route.model_id != "flux2-klein-4b-distilled-native-mask-gguf-v1"
        or not route.enabled
        or not route.evaluation_only
        or route.production_eligible
        or not route.private_evaluation_enabled
        or route.private_reference_evaluation_enabled != local.reference_evaluation_enabled
        or not route.private_license_ambiguity_acknowledged
        or route.allow_remote_endpoint
        or route.service_api_key_file is not None
        or route.base_url != local.base_url
        or local.deployment_mode != "managed_local"
        or local.backend != "flux2_klein_native_mask"
        or local.device != "cuda"
        or local.gpu_count != 1
        or local.max_gpu_workers != 1
        or local.max_batch_size != 2
        or local.max_concurrent_requests != 2
        or service.capability_evidence_path is None
        or service.concurrency_evidence_path is None
        or service.capability_evidence_path == service.concurrency_evidence_path
    ):
        raise PrivateFluxEvaluationError("private FLUX route policy or qualified topology differs")
    try:
        route_settings = resolved.settings.model_copy(
            update={"editor": editor.model_copy(update={"local": local})}
        )
        validator_resolved = resolve_runtime_settings(route_settings, resolved.project_paths.root)
        base_path, base_bytes = _verified_evidence(
            resolved,
            service,
            "capability_evidence",
            component_key=f"editor_route:{route_id}:capability_evidence",
        )
        concurrency_path, concurrency_bytes = _verified_evidence(
            resolved,
            service,
            "concurrency_evidence",
            component_key=f"editor_route:{route_id}:concurrency_evidence",
        )
        base = validate_flux2_private_qualification_report(validator_resolved, base_path)
        concurrent = validate_flux2_private_service_concurrency_report(
            validator_resolved, base_path, concurrency_path
        )
        if (
            Flux2PrivateQualificationReport.model_validate_json(base_bytes) != base
            or Flux2PrivateServiceReport.model_validate_json(concurrency_bytes) != concurrent
        ):
            raise ValueError("private FLUX report changed during validation")
    except (
        ManagedServiceServerError,
        Flux2PrivateEvaluationError,
        Flux2ServiceConcurrencyError,
        OSError,
        ValueError,
    ) as error:
        raise PrivateFluxEvaluationError(
            "private FLUX qualification evidence is invalid"
        ) from error
    if base.evidence_type != "private_gpu_live" or concurrent.evidence_type != "private_gpu_live":
        raise PrivateFluxEvaluationError("private FLUX requires both live qualification reports")
    if (
        base.backend_id != FLUX2_BACKEND_ID
        or concurrent.backend_id != FLUX2_BACKEND_ID
        or base.model_id != FLUX2_MODEL_ID
        or concurrent.model_id != FLUX2_MODEL_ID
        or base.model_revision != FLUX2_KLEIN_REVISION
        or concurrent.model_revision != FLUX2_KLEIN_REVISION
        or base.runtime_revision != FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION
        or concurrent.runtime_revision != FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION
        or base.provider_id != "weellm_diffusers_private_evaluation"
        or concurrent.provider_id != base.provider_id
        or concurrent.base_report_sha256 != service.capability_evidence_sha256
        or base.mask_convention != "white pixels identify editable source pixels"
        or not concurrent.compatible_two_request_batch_observed
        or concurrent.scheduler_max_batch_size != 2
    ):
        raise PrivateFluxEvaluationError("private FLUX model or measured capability differs")
    assert service.capability_evidence_sha256 is not None
    assert service.concurrency_evidence_sha256 is not None
    identity: dict[str, object] = {
        "route_id": route_id,
        "managed_service_id": service.service_id,
        "base_url": route.base_url,
        "resource_domain": route.resource_domain,
        "package_id": route.model_id,
        "base_report_sha256": service.capability_evidence_sha256,
        "service_report_sha256": service.concurrency_evidence_sha256,
    }
    if local.reference_evaluation_enabled:
        identity["reference_experiment"] = {
            "hard_limit": local.reference_hard_limit,
            "soft_limit": local.reference_soft_limit,
            "overflow_mode": local.reference_overflow_mode,
            "max_total_pixels": local.max_total_reference_pixels,
        }
    identity_sha256 = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    mask_binding = CapabilityEvidenceBinding(
        evidence_id=f"flux2-private-mask-{service.capability_evidence_sha256[:24]}",
        report_sha256=service.capability_evidence_sha256,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
    )
    concurrency_binding = CapabilityEvidenceBinding(
        evidence_id=f"flux2-private-service-{service.concurrency_evidence_sha256[:24]}",
        report_sha256=service.concurrency_evidence_sha256,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
    )
    capabilities = EditorCapabilities(
        capability_id=(
            f"flux2-private-reference-experiment-{identity_sha256[:24]}"
            if local.reference_evaluation_enabled
            else f"flux2-private-evaluation-{identity_sha256[:24]}"
        ),
        backend_id=FLUX2_BACKEND_ID,
        provider_id=base.provider_id,
        model_id=FLUX2_MODEL_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=(
            ReferenceSupport.MULTIPLE
            if local.reference_hard_limit > 1
            else ReferenceSupport.SINGLE
            if local.reference_hard_limit == 1
            else ReferenceSupport.NONE
        ),
        max_reference_images=local.reference_hard_limit,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.MICRO_BATCH,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=mask_binding,
            convention=base.mask_convention,
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        concurrency_evidence=ConcurrencyEvidence(
            binding=concurrency_binding,
            mode=ConcurrencyMode.MICRO_BATCH,
            observed_concurrent_requests=2,
        ),
    )
    return PrivateFluxEvaluationBinding(
        route_id=route_id,
        managed_service_id=service.service_id,
        base_url=route.base_url,
        base_report_sha256=service.capability_evidence_sha256,
        service_report_sha256=service.concurrency_evidence_sha256,
        capabilities=capabilities,
        source_sha256=base.source_sha256,
        source_width=base.source_width,
        source_height=base.source_height,
        batch_a_mask_sha256=next(case.mask_sha256 for case in base.cases if case.name == "batch_a"),
        batch_b_mask_sha256=next(case.mask_sha256 for case in base.cases if case.name == "batch_b"),
    )


def private_flux_service_from_settings(
    resolved: ResolvedRuntimeSettings,
    route_id: str,
    *,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorManagedService:
    """Create a transient managed service from verified private live evidence."""

    from .editor_service import (
        EditorManagedService,
        _registry_factory_from_settings,
        editor_resource_envelope_from_settings,
        editor_service_config_from_settings,
    )

    binding = load_private_flux_evaluation_binding(resolved, route_id)
    local = resolved.settings.editor.local_for_route(binding.route_id)
    if (
        local is None
        or local is not resolved.settings.editor.local
        or local.service is None
        or local.service.service_id != binding.managed_service_id
        or local.base_url != binding.base_url
        or local.service.capability_evidence_sha256 != binding.base_report_sha256
        or local.service.concurrency_evidence_sha256 != binding.service_report_sha256
        or binding.capabilities.provider_id != "weellm_diffusers_private_evaluation"
        or binding.capabilities.backend_id != FLUX2_BACKEND_ID
        or binding.capabilities.model_id != FLUX2_MODEL_ID
        or binding.capabilities.supports_pixel_exact
        or binding.capabilities.max_concurrent_requests != 2
    ):
        raise PrivateFluxEvaluationError("private FLUX service binding differs")
    service_config = editor_service_config_from_settings(
        resolved, capabilities=binding.capabilities
    )
    resource_envelope = editor_resource_envelope_from_settings(
        resolved, resource_inventory_probe=resource_inventory_probe
    )
    return EditorManagedService(
        service_config,
        binding.capabilities,
        _registry_factory_from_settings(
            resolved,
            private_evaluation_only=True,
            resource_envelope=resource_envelope,
        ),
        resource_envelope=resource_envelope,
    )
