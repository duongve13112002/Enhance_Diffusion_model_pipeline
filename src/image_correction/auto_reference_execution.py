"""Route-attempt seam for automatic references (R3-A3, decision D2 revised).

The planning-time evidence and the frozen bundle are stored with the job; nothing is
allocated at review time. Each route attempt:

1. loads the evidence (from the hash-bound review bundle), the stored bundle bytes and
   the stored member blobs, rechecking every digest (``ReviewedExecutionRegistry``);
2. allocates the bundle to this route (``allocate_references``) and adds the sent
   references to the reviewed support evidence, so support assembly binds them exactly
   like reviewed references, and the A1 compiler indexes them from the final sent list;
3. after the pipeline returns, judges reference identity on a PASSED candidate and caps
   any recorded gap at NEEDS_REVIEW (``finalize_result``).

With references off (no registry read at all), or a review bundle without automatic
evidence, both functions are the identity, so the route's request, prompt, evidence
and result bytes are unchanged.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from image_correction.auto_reference_audit import JudgeCallable
from image_correction.auto_references import (
    AutoReferenceIntegrityError,
    PreparedAutoReferences,
    allocate_references,
    finalize_result,
)
from image_correction.config import ResolvedRuntimeSettings
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.editor_contracts import EditorCapabilities
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import SupportAssemblyRequest


def prepare_auto_reference_support(
    *,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    support: SupportAssemblyRequest,
    resolved: ResolvedRuntimeSettings,
    service_id: str,
    capabilities: EditorCapabilities,
    deadline_monotonic: float,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[SupportAssemblyRequest, PreparedAutoReferences | None]:
    """Return the route's support request with its allocated automatic references."""

    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None or references.mode != "auto":
        # Off: no registry read and no change. The configuration digest binds the mode,
        # so an authorization made under ``auto`` is already stale here.
        return support, None
    material = registry.auto_reference_material(authorization)
    if material is None:
        return support, None
    # A reference whose rights end before this attempt's deadline is never sent (D4).
    horizon = now() + timedelta(seconds=max(0.0, deadline_monotonic - monotonic()))
    prepared = allocate_references(
        material,
        support.reviewed_plan.plan,
        service_id=service_id,
        capabilities=capabilities,
        policy=support.policy,
        total_reference_limit=references.total_reference_limit,
        per_keyword_max_references=references.per_keyword_max_references,
        cloud_route=resolved.settings.editor.route_uses_cloud_boundary(service_id),
        horizon=horizon,
    )
    evidence = support.evidence
    if prepared.bindings:
        if evidence is None:
            raise AutoReferenceIntegrityError("automatic references need reviewed support")
        if set(prepared.images) & set(evidence.reference_images) or {
            item.reference_asset_id for item in prepared.bindings
        } & {item.reference_asset_id for item in evidence.reference_bindings}:
            raise AutoReferenceIntegrityError("an automatic reference repeats a reviewed one")
        evidence = replace(
            evidence,
            reference_bindings=(*evidence.reference_bindings, *prepared.bindings),
            reference_images={**evidence.reference_images, **prepared.images},
        )
    return replace(support, evidence=evidence, auto_references=prepared.overlay), prepared


def finalize_auto_reference_result(
    result: CorrectionPipelineResult,
    prepared: PreparedAutoReferences | None,
    *,
    resolved: ResolvedRuntimeSettings,
    support: SupportAssemblyRequest,
    judge: JudgeCallable | None,
    owner_run_id: str,
    deadline_monotonic: float,
    monotonic: Callable[[], float] = time.monotonic,
) -> CorrectionPipelineResult:
    """Attach the route record, judge identity and cap gaps; identity when off."""

    if prepared is None:
        return result
    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None or references.mode != "auto":
        raise AutoReferenceIntegrityError("automatic evidence needs references mode auto")
    return finalize_result(
        result,
        prepared,
        judge=judge,
        max_identity_reference_images=references.max_identity_reference_images,
        max_extra_calls=support.policy.max_extra_vlm_calls,
        owner_run_id=owner_run_id,
        remaining_seconds=lambda: deadline_monotonic - monotonic(),
    )


__all__ = ["finalize_auto_reference_result", "prepare_auto_reference_support"]
