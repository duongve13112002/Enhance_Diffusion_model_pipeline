"""Capacity-one Qwen-Image-2.1 listener binding (R2 WP12-B2b decision 56).

At 2048 x 2048 a Qwen-Image-2.1 batch of two does not fit the 8 GB profile, while one
request does. Such a listener sets ``concurrency_mode: capacity_one`` and serves one
request at a time: no micro-batching, no batch window and no references. It is admitted
from its current base report alone. There is no service-concurrency report because
nothing overlaps, so the minted capability says exactly that: ``CAPACITY_ONE``, one
request and no concurrency evidence. A concurrent second request is refused by the
served endpoint with HTTP 429 ``overloaded`` (``editor_service._EndpointAdmission``).

The listener has no ``project_editor_v1`` route. Correction reaches it only through its
Images Edit binding, which the candidate policy may not order (``config``), and its
served evidence comes from ``images_edit_capacity_one_qualification``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .config import LocalEditorSettings, ResolvedRuntimeSettings
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    ConcurrencyMode,
    EditorCapabilities,
    IdempotencySupport,
    MaskTransport,
    ReferenceSupport,
)
from .flux2_private_http import _json_sha256
from .qwen21_editor import QWEN21_BACKEND_ID
from .qwen21_qualification import (
    Qwen21QualificationError,
    Qwen21QualificationReport,
    _route_resolved,
    validate_qwen21_qualification_report,
)
from .resource_envelope import ResourceInventoryProbe

if TYPE_CHECKING:
    from .editor_service import EditorManagedService

# Protocol-bound capability ID prefix of a capacity-one Qwen listener. It differs from
# ``qwen21-capacity-one-``, which the service-concurrency qualification reserves for its
# own non-servable base capability (``editor_service._QUALIFICATION_BASE_PREFIXES``).
QWEN21_SINGLE_REQUEST_PREFIX: Final = "qwen21-single-request-"


class Qwen21CapacityOneError(RuntimeError):
    """The capacity-one listener lacks a current, matching base qualification."""


@dataclass(frozen=True, slots=True)
class Qwen21CapacityOneBinding:
    """The capability of one capacity-one listener and the base report it rests on."""

    local_route_id: str
    managed_service_id: str
    base_url: str
    base_report_sha256: str
    capabilities: EditorCapabilities
    source_width: int
    source_height: int


def _capacity_one_local(
    resolved: ResolvedRuntimeSettings, local_route_id: str
) -> LocalEditorSettings:
    editor = resolved.settings.editor
    local = editor.local_services.get(local_route_id)
    route = editor.services.get(local_route_id)
    if (
        local is None
        or local.concurrency_mode != "capacity_one"
        or local.deployment_mode != "managed_local"
        or local.backend != "qwen_image_2_1"
        or local.reference_evaluation_enabled
        or local.service is None
        or local.service.capability_evidence_path is None
        or local.service.concurrency_evidence_path is not None
        or (route is not None and route.protocol == "project_editor_v1")
    ):
        raise Qwen21CapacityOneError("route is not a capacity-one Qwen-Image listener")
    return local


def load_qwen21_capacity_one_binding(
    resolved: ResolvedRuntimeSettings, local_route_id: str
) -> Qwen21CapacityOneBinding:
    """Require the listener's current base report, then mint its capacity-one capability."""

    from .managed_service_server import ManagedServiceServerError, _verified_evidence

    local = _capacity_one_local(resolved, local_route_id)
    service = local.service
    assert service is not None and service.capability_evidence_sha256 is not None
    try:
        route_resolved = _route_resolved(resolved, local)
        base_path, base_bytes = _verified_evidence(
            resolved,
            service,
            "capability_evidence",
            component_key=f"editor_route:{local_route_id}:capability_evidence",
        )
        base = validate_qwen21_qualification_report(route_resolved, base_path)
        if (
            validate_json_bounded(
                Qwen21QualificationReport, base_bytes, max_depth=MAX_STORED_JSON_DEPTH
            )
            != base
        ):
            raise ValueError("Qwen report changed during validation")
    except (ManagedServiceServerError, Qwen21QualificationError, OSError, ValueError) as error:
        raise Qwen21CapacityOneError("Qwen capacity-one base evidence is invalid") from error
    # R2 P4a (D3): the base validator already required the report's package identity to
    # be the configured one (GGUF or safetensors); the labels below are that package's.
    if (
        base.evidence_type != "gpu_live"
        or base.runtime_revision != base.package_identity.runtime_revision
        or local.model_package_id != base.package_identity.package_id
        or base.reference_files
    ):
        raise Qwen21CapacityOneError("Qwen capacity-one base evidence differs")
    identity = {
        "local_route_id": local_route_id,
        "managed_service_id": service.service_id,
        "base_url": local.base_url,
        "package_id": local.model_package_id,
        "base_report_sha256": service.capability_evidence_sha256,
        "concurrency_mode": local.concurrency_mode,
    }
    capabilities = EditorCapabilities(
        capability_id=f"{QWEN21_SINGLE_REQUEST_PREFIX}{_json_sha256(identity)[:24]}",
        backend_id=QWEN21_BACKEND_ID,
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        reference_manifest_required=local.reference_manifest_required,
        prompt_contract=local.prompt_contract,
        prompt_projections=local.prompt_projections,
    )
    return Qwen21CapacityOneBinding(
        local_route_id=local_route_id,
        managed_service_id=service.service_id,
        base_url=local.base_url,
        base_report_sha256=service.capability_evidence_sha256,
        capabilities=capabilities,
        source_width=base.source_width,
        source_height=base.source_height,
    )


def qwen21_capacity_one_service_from_settings(
    resolved: ResolvedRuntimeSettings,
    local_route_id: str,
    *,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorManagedService:
    """Create the one-request managed Qwen service from its verified base report.

    ``resolved`` must have ``editor.local`` bound to the selected listener, as
    ``editor-serve`` does for a named route.
    """

    from .editor_service import (
        EditorManagedService,
        _registry_factory_from_settings,
        editor_resource_envelope_from_settings,
        editor_service_config_from_settings,
    )

    binding = load_qwen21_capacity_one_binding(resolved, local_route_id)
    local = resolved.settings.editor.local_for_route(local_route_id)
    if (
        local is None
        or local != resolved.settings.editor.local
        or local.service is None
        or local.service.service_id != binding.managed_service_id
    ):
        raise Qwen21CapacityOneError("Qwen capacity-one service binding differs")
    service_config = editor_service_config_from_settings(
        resolved, capabilities=binding.capabilities
    )
    if (
        service_config.max_concurrent_requests,
        service_config.max_batch_size,
        service_config.max_queue_size,
        service_config.worker_count,
    ) != (1, 1, 1, 1) or service_config.batch_window_seconds != 0:
        raise Qwen21CapacityOneError("Qwen capacity-one service configuration differs")
    envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
        defer_time_shared_vram=True,
    )
    return EditorManagedService(
        service_config,
        binding.capabilities,
        _registry_factory_from_settings(resolved, resource_envelope=envelope),
        resource_envelope=envelope,
    )
