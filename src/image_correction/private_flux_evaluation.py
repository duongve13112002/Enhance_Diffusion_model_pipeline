"""Exact FLUX route evidence binding and managed service boundary.

The module name predates R2 WP3, when this route was a private evaluation; it is kept
to limit churn (naming debt recorded in the WP3 handoff).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .config import (
    FLUX_REFERENCE_MAX_PIXELS,
    ReferenceSizePolicy,
    ResolvedRuntimeSettings,
    resolve_runtime_settings,
)
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    EditRequest,
    IdempotencySupport,
    MaskExecutionEvidence,
    MaskTransport,
    ReferenceSupport,
)
from .editor_package_identity import PackageIdentityError, configured_package_identity
from .editor_service import EditorManagedService
from .flux2_editor import FLUX2_BACKEND_ID
from .flux2_service_concurrency_smoke import (
    Flux2ServiceConcurrencyError,
    Flux2ServiceReport,
    validate_flux2_service_concurrency_report,
)
from .flux2_smoke import (
    Flux2QualificationError,
    Flux2QualificationReport,
    validate_flux2_qualification_report,
)
from .local_editor import LocalEditorError
from .reference_downscale import REFERENCE_GEOMETRY_MISMATCH, REFERENCE_SIZE_NOT_MULTIPLE

if TYPE_CHECKING:
    from .resource_envelope import ResourceInventoryProbe

# Protocol-bound listener refusal code (decision 59): the endpoint maps it to HTTP 422 on
# both ``/v1/edit`` and ``/v1/images/edits``, like any other non-retryable input refusal.
REFERENCE_TOO_LARGE_CODE = "reference_too_large"


class FluxRouteError(RuntimeError):
    """FLUX route setup failed without exposing local artifact paths."""


class FluxReferenceListenerService(EditorManagedService):
    """The managed FLUX.2 Klein reference listener with a per-reference pixel cap.

    Decision 59: a reference larger than ``max_pixels_per_reference`` is refused before
    admission with ``reference_too_large``; the provider never resizes it. The check runs
    first for a request of this capability, so the precise code is returned even when the
    same reference also breaks the aggregate reference budget.

    R2 WP12-B2d (PM decision, fail closed): the pinned pipeline center-crops every later
    reference to the first one's size, so a set whose references do not all have exactly
    the first reference's size is refused with ``reference_geometry_mismatch``, also
    before admission. The listener never transforms a reference onto a common canvas.

    R2 WP12-B2e (Codex medium): the pipeline also rounds the first reference down to the
    size multiple and crops the set to it, so a reference whose width or height is not a
    multiple of ``reference_size_multiple`` is refused with ``reference_size_not_multiple``
    after the cap check and before the geometry check. Correction sends every reference
    already resized to the multiple (``reference_downscale``); nothing is cropped here.

    Decision 447: the geometry check is the listener's ``reference_size_policy``
    ``one_size``. Under ``per_reference`` the managed adapter encodes every reference at its
    own size (pinned-file-bound hook), so a differing size is admitted; the cap and the
    size-multiple refusals stay.
    """

    def __init__(
        self,
        *args: Any,
        max_pixels_per_reference: int,
        reference_size_multiple: int,
        reference_size_policy: ReferenceSizePolicy,
        **kwargs: Any,
    ) -> None:
        if reference_size_policy not in ("one_size", "per_reference"):
            raise ValueError("FLUX listener reference size policy is invalid")
        if (
            type(max_pixels_per_reference) is not int
            or not 1 <= max_pixels_per_reference <= FLUX_REFERENCE_MAX_PIXELS
        ):
            raise ValueError("FLUX listener per-reference pixel cap is invalid")
        if (
            type(reference_size_multiple) is not int
            or reference_size_multiple < 1
            or reference_size_multiple**2 > max_pixels_per_reference
        ):
            raise ValueError("FLUX listener reference size multiple is invalid")
        super().__init__(*args, **kwargs)
        if not self.config.reference_evaluation_enabled:
            raise ValueError("FLUX listener per-reference cap needs a reference route")
        self.max_pixels_per_reference = max_pixels_per_reference
        self.reference_size_multiple = reference_size_multiple
        self.reference_size_policy = reference_size_policy

    def _validate_request(self, request: EditRequest) -> None:
        if request.capabilities == self.capabilities:
            sizes = [reference.image.descriptor.size for reference in request.references]
            if any(size.width * size.height > self.max_pixels_per_reference for size in sizes):
                raise LocalEditorError(
                    REFERENCE_TOO_LARGE_CODE,
                    "Editor reference exceeds its per-reference pixel cap.",
                )
            multiple = self.reference_size_multiple
            if any(size.width % multiple or size.height % multiple for size in sizes):
                raise LocalEditorError(
                    REFERENCE_SIZE_NOT_MULTIPLE,
                    "Editor reference sides must be multiples of the size multiple.",
                )
            if self.reference_size_policy == "one_size" and any(
                size != sizes[0] for size in sizes[1:]
            ):
                raise LocalEditorError(
                    REFERENCE_GEOMETRY_MISMATCH,
                    "Editor references must all have the first reference's size.",
                )
        super()._validate_request(request)


@dataclass(frozen=True, slots=True)
class FluxRouteBinding:
    """A route-scoped capability minted only from current base and service evidence."""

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


def load_flux_route_binding(resolved: ResolvedRuntimeSettings, route_id: str) -> FluxRouteBinding:
    """Require two exact live reports before constructing the route capability."""

    from .managed_service_server import ManagedServiceServerError, _verified_evidence

    editor = resolved.settings.editor
    route = editor.services.get(route_id)
    local = editor.local_for_route(route_id)
    if route is None or local is None or local.service is None:
        raise FluxRouteError("FLUX route has no exact managed binding")
    service = local.service
    if (
        route.protocol != "project_editor_v1"
        or route.backend != "flux2_klein_native_mask"
        or route.model_id != local.model_package_id
        or not route.enabled
        or route.reference_evaluation_enabled != local.reference_evaluation_enabled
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
        raise FluxRouteError("FLUX route policy or qualified topology differs")
    try:
        route_settings = resolved.settings.model_copy(
            update={"editor": editor.model_copy(update={"local": local})}
        )
        validator_resolved = resolve_runtime_settings(route_settings, resolved.project_paths.root)
        # R2 P4a (D3): the configured package, GGUF or safetensors, is the identity both
        # reports must name; the base validator refuses evidence of another package.
        package = configured_package_identity(resolved.project_paths, local)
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
        base = validate_flux2_qualification_report(validator_resolved, base_path)
        concurrent = validate_flux2_service_concurrency_report(
            validator_resolved, base_path, concurrency_path
        )
        if (
            validate_json_bounded(
                Flux2QualificationReport, base_bytes, max_depth=MAX_STORED_JSON_DEPTH
            )
            != base
            or validate_json_bounded(
                Flux2ServiceReport, concurrency_bytes, max_depth=MAX_STORED_JSON_DEPTH
            )
            != concurrent
        ):
            raise ValueError("FLUX report changed during validation")
    except (
        ManagedServiceServerError,
        Flux2QualificationError,
        Flux2ServiceConcurrencyError,
        OSError,
        ValueError,
    ) as error:
        raise FluxRouteError("FLUX qualification evidence is invalid") from error
    if base.evidence_type != "gpu_live" or concurrent.evidence_type != "gpu_live":
        raise FluxRouteError("FLUX requires both live qualification reports")
    if (
        route.model_id != package.package_id
        or base.package_identity != package
        or concurrent.package_identity != package
        or base.backend_id != FLUX2_BACKEND_ID
        or concurrent.backend_id != FLUX2_BACKEND_ID
        or base.model_id != package.model_id
        or concurrent.model_id != package.model_id
        or base.model_revision != package.model_revision
        or concurrent.model_revision != package.model_revision
        or base.runtime_revision != package.runtime_revision
        or concurrent.runtime_revision != package.runtime_revision
        or base.provider_id != package.provider_id
        or concurrent.provider_id != base.provider_id
        or concurrent.base_report_sha256 != service.capability_evidence_sha256
        or base.mask_convention != "white pixels identify editable source pixels"
        or not concurrent.compatible_two_request_batch_observed
        or concurrent.scheduler_max_batch_size != 2
    ):
        raise FluxRouteError("FLUX model or measured capability differs")
    assert service.capability_evidence_sha256 is not None
    assert service.concurrency_evidence_sha256 is not None
    identity: dict[str, object] = {
        "route_id": route_id,
        "production_eligible": route.production_eligible,
        "evaluation_only": route.evaluation_only,
        "managed_service_id": service.service_id,
        "base_url": route.base_url,
        "resource_domain": route.resource_domain,
        "package_id": route.model_id,
        "base_report_sha256": service.capability_evidence_sha256,
        "service_report_sha256": service.concurrency_evidence_sha256,
        "flux_prompt_contract": (
            None if local.flux_prompt_contract is None else local.flux_prompt_contract.model_dump()
        ),
        "flux_prompt_projections": local.flux_prompt_projections,
    }
    if local.reference_evaluation_enabled:
        if local.max_pixels_per_reference is None:
            raise FluxRouteError("FLUX reference route lacks its per-reference pixel cap")
        identity["references"] = {
            "hard_limit": local.reference_hard_limit,
            "soft_limit": local.reference_soft_limit,
            "overflow_mode": local.reference_overflow_mode,
            "max_total_pixels": local.max_total_reference_pixels,
            # Decision 59: the listener's refusal bound is part of the route capability.
            "max_pixels_per_reference": local.max_pixels_per_reference,
            # Decision 447: whether mixed reference sizes are admitted is route identity too.
            "reference_size_policy": local.reference_size_policy,
        }
    identity_sha256 = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    mask_binding = CapabilityEvidenceBinding(
        evidence_id=f"flux2-mask-{service.capability_evidence_sha256[:24]}",
        report_sha256=service.capability_evidence_sha256,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
    )
    concurrency_binding = CapabilityEvidenceBinding(
        evidence_id=f"flux2-service-{service.concurrency_evidence_sha256[:24]}",
        report_sha256=service.concurrency_evidence_sha256,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
    )
    capabilities = EditorCapabilities(
        capability_id=(
            f"flux2-references-{identity_sha256[:24]}"
            if local.reference_evaluation_enabled
            else f"flux2-native-mask-{identity_sha256[:24]}"
        ),
        backend_id=FLUX2_BACKEND_ID,
        provider_id=base.provider_id,
        model_id=base.model_id,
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
        reference_manifest_required=local.reference_manifest_required,
        flux_prompt_contract=local.flux_prompt_contract,
        flux_prompt_projections=local.flux_prompt_projections,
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
    return FluxRouteBinding(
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


def flux_service_from_settings(
    resolved: ResolvedRuntimeSettings,
    route_id: str,
    *,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorManagedService:
    """Create a managed FLUX service from verified live evidence.

    A reference route gets the capped listener (``FluxReferenceListenerService``); a
    route without references keeps the plain service, which refuses every reference.
    """

    from .editor_service import (
        _registry_factory_from_settings,
        editor_resource_envelope_from_settings,
        editor_service_config_from_settings,
    )

    binding = load_flux_route_binding(resolved, route_id)
    local = resolved.settings.editor.local_for_route(binding.route_id)
    if local is None:
        raise FluxRouteError("FLUX service binding differs")
    try:
        package = configured_package_identity(resolved.project_paths, local)
    except PackageIdentityError as error:
        raise FluxRouteError("FLUX package identity is unavailable") from error
    if (
        local is not resolved.settings.editor.local
        or local.service is None
        or local.service.service_id != binding.managed_service_id
        or local.base_url != binding.base_url
        or local.service.capability_evidence_sha256 != binding.base_report_sha256
        or local.service.concurrency_evidence_sha256 != binding.service_report_sha256
        or binding.capabilities.provider_id != package.provider_id
        or binding.capabilities.backend_id != FLUX2_BACKEND_ID
        or binding.capabilities.model_id != package.model_id
        or binding.capabilities.runtime_revision != package.runtime_revision
        or binding.capabilities.supports_pixel_exact
        or binding.capabilities.max_concurrent_requests != 2
    ):
        raise FluxRouteError("FLUX service binding differs")
    service_config = editor_service_config_from_settings(
        resolved, capabilities=binding.capabilities
    )
    resource_envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
        defer_time_shared_vram=True,
    )
    registry_factory = _registry_factory_from_settings(
        resolved, resource_envelope=resource_envelope
    )
    if not local.reference_evaluation_enabled:
        return EditorManagedService(
            service_config,
            binding.capabilities,
            registry_factory,
            resource_envelope=resource_envelope,
        )
    if local.max_pixels_per_reference is None:
        raise FluxRouteError("FLUX reference route lacks its per-reference pixel cap")
    if local.source_size_multiple is None:
        raise FluxRouteError("FLUX reference route lacks its size multiple")
    if local.reference_size_policy is None:
        raise FluxRouteError("FLUX reference route lacks its reference size policy")
    return FluxReferenceListenerService(
        service_config,
        binding.capabilities,
        registry_factory,
        resource_envelope=resource_envelope,
        max_pixels_per_reference=local.max_pixels_per_reference,
        reference_size_multiple=local.source_size_multiple,
        reference_size_policy=local.reference_size_policy,
    )
