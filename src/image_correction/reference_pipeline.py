"""Fail-closed binding of frozen knowledge evidence to correction wire requests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.reference_bundles import (
    BundleStatus,
    FrozenReferenceBundle,
    FrozenReferenceEntry,
)
from image_correction.references import ReferenceBinding, StoreReaderPolicy


class InputRefusalCode(StrEnum):
    """Protocol-bound input refusal labels; never exception text or request data."""

    CORRECTION_RUNTIME_REFUSED = "correction_runtime_refused"
    RECOVERY_AMBIGUOUS = "correction_recovery_artifacts_ambiguous"
    RECOVERY_INVALID = "correction_recovery_artifacts_invalid"
    LEGACY_REFERENCE_BUNDLE = "legacy_reference_bundle_disallowed"
    CLOUD_DISALLOWED = "cloud_editor_disallowed"
    BINDING_DEADLINE = "reference_binding_deadline_exceeded"
    REFERENCE_BINDING_REFUSED = "reference_binding_refused"
    REFERENCE_TIME_INVALID = "reference_evaluation_time_invalid"
    UNBOUND_BUNDLE = "reference_bundle_unbound"
    EXPLICIT_BUNDLE_REQUIRED = "explicit_reference_bundle_required"
    BUNDLE_UNAVAILABLE = "reference_bundle_unavailable"
    BUNDLE_INTEGRITY = "reference_bundle_integrity_invalid"
    BUNDLE_IDENTITY = "reference_bundle_identity_mismatch"
    BUNDLE_REVIEW = "reference_bundle_requires_review"
    BUNDLE_EXPIRED = "reference_bundle_rights_expired"
    EXPLICIT_REFERENCE_REFUSED = "explicit_reference_not_approved"


class ReferencePipelineError(ValueError):
    """A request and frozen knowledge bundle do not prove the same evidence."""

    def __init__(
        self,
        message: str,
        *,
        reason_code: InputRefusalCode = InputRefusalCode.REFERENCE_BINDING_REFUSED,
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code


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
    transfer_reader_policy: StoreReaderPolicy | None = None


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
    transfer_reader_policy: StoreReaderPolicy | None = None,
) -> BoundReferenceContext:
    """Validate exact bundle identity and expose only its approved projections."""

    if not isinstance(request, CorrectionRequestV06):
        raise TypeError("request must be a schema 0.6 CorrectionRequestV06")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ReferencePipelineError(
            "reference evaluation time must include a timezone",
            reason_code=InputRefusalCode.REFERENCE_TIME_INVALID,
        )
    if cloud_editor and not request.policy.allow_cloud:
        raise ReferencePipelineError(
            "cloud editor binding is disallowed by correction policy",
            reason_code=InputRefusalCode.CLOUD_DISALLOWED,
        )
    identity = request.reference_bundle
    if identity is None:
        if bundle is not None:
            raise ReferencePipelineError(
                "an unbound bundle may not be injected", reason_code=InputRefusalCode.UNBOUND_BUNDLE
            )
        if request.explicit_reference_ids:
            raise ReferencePipelineError(
                "schema 0.6 explicit references require a rights-reviewed frozen bundle",
                reason_code=InputRefusalCode.EXPLICIT_BUNDLE_REQUIRED,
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
        raise ReferencePipelineError(
            "the identified reference bundle is unavailable",
            reason_code=InputRefusalCode.BUNDLE_UNAVAILABLE,
        )
    try:
        bundle.assert_integrity()
    except ValueError as error:
        raise ReferencePipelineError(
            "reference bundle integrity validation failed",
            reason_code=InputRefusalCode.BUNDLE_INTEGRITY,
        ) from error
    if (
        bundle.bundle_id != identity.bundle_id
        or bundle.snapshot_id != identity.snapshot_id
        or bundle.bundle_sha256 != identity.sha256
    ):
        raise ReferencePipelineError(
            "reference bundle identity does not match the request",
            reason_code=InputRefusalCode.BUNDLE_IDENTITY,
        )
    if bundle.status is not BundleStatus.READY or bundle.unresolved_requirement_ids:
        raise ReferencePipelineError(
            "reference bundle still requires review", reason_code=InputRefusalCode.BUNDLE_REVIEW
        )
    if evaluated_at >= bundle.expires_at:
        raise ReferencePipelineError(
            "reference bundle rights evidence has expired",
            reason_code=InputRefusalCode.BUNDLE_EXPIRED,
        )
    selected_asset_ids = {entry.reference_asset_id for entry in bundle.selected_entries}
    if not set(request.explicit_reference_ids).issubset(selected_asset_ids):
        raise ReferencePipelineError(
            "explicit references did not pass frozen bundle gates",
            reason_code=InputRefusalCode.EXPLICIT_REFERENCE_REFUSED,
        )
    editor = bundle.cloud_editor_projection if cloud_editor else bundle.editor_projection
    from image_correction.model_text_contract import require_store_reader_policy

    policies = {
        batch.policy
        for binding in bundle.evaluated_bindings
        if binding.store_transfer_proof is not None
        for batch in binding.store_transfer_proof.batches
    }
    actual_policy = next(iter(policies)) if len(policies) == 1 else None
    require_store_reader_policy(
        actual_policy,
        transfer_reader_policy,
        has_phrases=any(
            binding.allowed_transfers or binding.prohibited_transfers
            for binding in bundle.evaluated_bindings
        ),
    )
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
        transfer_reader_policy=transfer_reader_policy,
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
    "InputRefusalCode",
    "ReferencePipelineError",
    "bind_schema_05_request",
    "bind_schema_06_request",
]
