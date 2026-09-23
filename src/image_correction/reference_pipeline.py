"""Fail-closed binding of frozen knowledge evidence to correction wire requests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.reference_bundles import (
    BundleStatus,
    FrozenReferenceBundle,
    FrozenReferenceEntry,
)
from image_correction.references import ReferenceBinding


class ReferencePipelineError(ValueError):
    """A request and frozen knowledge bundle do not prove the same evidence."""


@dataclass(frozen=True, slots=True)
class BoundReferenceContext:
    """Least-privilege reference projections ready for pipeline assembly."""

    correction_request: CorrectionRequest
    bundle_id: str | None
    bundle_sha256: str | None
    snapshot_id: str | None
    editor_references: tuple[FrozenReferenceEntry, ...]
    verifier_references: tuple[FrozenReferenceEntry, ...]
    automatic_retrieval_used: bool
    destination_bindings: tuple[ReferenceBinding, ...] = ()
    expires_at: datetime | None = None


def bind_schema_05_request(request: CorrectionRequest) -> BoundReferenceContext:
    """Preserve legacy behavior: schema 0.5 never enables retrieval implicitly."""

    if not isinstance(request, CorrectionRequest):
        raise TypeError("request must be a schema 0.5 CorrectionRequest")
    return BoundReferenceContext(
        correction_request=request,
        bundle_id=None,
        bundle_sha256=None,
        snapshot_id=None,
        editor_references=(),
        verifier_references=(),
        automatic_retrieval_used=False,
        expires_at=None,
    )


def bind_schema_06_request(
    request: CorrectionRequestV06,
    bundle: FrozenReferenceBundle | None,
    *,
    cloud_editor: bool,
    evaluated_at: datetime,
) -> BoundReferenceContext:
    """Validate exact bundle identity and expose only its approved projections."""

    if not isinstance(request, CorrectionRequestV06):
        raise TypeError("request must be a schema 0.6 CorrectionRequestV06")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ReferencePipelineError("reference evaluation time must include a timezone")
    if cloud_editor and not request.policy.allow_cloud:
        raise ReferencePipelineError("cloud editor binding is disallowed by correction policy")
    identity = request.reference_bundle
    if identity is None:
        if bundle is not None:
            raise ReferencePipelineError("an unbound bundle may not be injected")
        if request.explicit_reference_ids:
            raise ReferencePipelineError(
                "schema 0.6 explicit references require a rights-reviewed frozen bundle"
            )
        return BoundReferenceContext(
            correction_request=_to_schema_05(request),
            bundle_id=None,
            bundle_sha256=None,
            snapshot_id=None,
            editor_references=(),
            verifier_references=(),
            automatic_retrieval_used=False,
            expires_at=None,
        )
    if bundle is None:
        raise ReferencePipelineError("the identified reference bundle is unavailable")
    try:
        bundle.assert_integrity()
    except ValueError as error:
        raise ReferencePipelineError("reference bundle integrity validation failed") from error
    if (
        bundle.bundle_id != identity.bundle_id
        or bundle.snapshot_id != identity.snapshot_id
        or bundle.bundle_sha256 != identity.sha256
    ):
        raise ReferencePipelineError("reference bundle identity does not match the request")
    if bundle.status is not BundleStatus.READY or bundle.unresolved_requirement_ids:
        raise ReferencePipelineError("reference bundle still requires review")
    if evaluated_at >= bundle.expires_at:
        raise ReferencePipelineError("reference bundle rights evidence has expired")
    selected_asset_ids = {entry.reference_asset_id for entry in bundle.selected_entries}
    if not set(request.explicit_reference_ids).issubset(selected_asset_ids):
        raise ReferencePipelineError("explicit references did not pass frozen bundle gates")
    editor = bundle.cloud_editor_projection if cloud_editor else bundle.editor_projection
    destination_binding_ids = {item.binding_id for item in editor}
    return BoundReferenceContext(
        correction_request=_to_schema_05(request),
        bundle_id=bundle.bundle_id,
        bundle_sha256=bundle.bundle_sha256,
        snapshot_id=bundle.snapshot_id,
        editor_references=editor,
        verifier_references=(
            bundle.cloud_verifier_projection if cloud_editor else bundle.verifier_projection
        ),
        automatic_retrieval_used=True,
        destination_bindings=tuple(
            item for item in bundle.evaluated_bindings if item.binding_id in destination_binding_ids
        ),
        expires_at=bundle.expires_at,
    )


def _to_schema_05(request: CorrectionRequestV06) -> CorrectionRequest:
    data = request.model_dump(mode="python", exclude={"prompt_evidence", "reference_bundle"})
    data["schema_version"] = "0.5"
    return CorrectionRequest.model_validate(data)


__all__ = [
    "BoundReferenceContext",
    "ReferencePipelineError",
    "bind_schema_05_request",
    "bind_schema_06_request",
]
