"""Frozen reference bundles with least-privilege editor and verifier projections."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Set
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.reference_retrieval import RequirementRetrievalResult, RetrievedReference
from image_correction.references import (
    EDITOR_INPUT_ROLES,
    BindingDecision,
    BindingStrength,
    ReferenceBinding,
    ReferenceRole,
    RightsAction,
    RightsDecision,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.rights_classes import (
    RightsClassUse,
    RightsClassUses,
    license_class_permits,
)
from image_correction.wait_limits import bounded_offset

_EDITOR_ROLES = EDITOR_INPUT_ROLES


class ReferenceBundleError(RuntimeError):
    """A frozen bundle could not be assembled without changing its meaning."""


class BundleStatus(StrEnum):
    READY = "ready"
    NEEDS_REVIEW = "needs_review"


class ReferenceBundleSettings(BaseModel):
    """Injected projection and bounded-selection settings."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["reference_bundle_v1"]
    max_entries: StrictInt = Field(ge=1, le=10_000)
    max_entries_per_requirement: StrictInt = Field(ge=1, le=1_000)
    cloud_projection_enabled: StrictBool
    require_cloud_retention_permission: StrictBool
    max_age_seconds: StrictInt = Field(ge=1, le=31_536_000)

    @model_validator(mode="after")
    def validate_limits(self) -> ReferenceBundleSettings:
        if self.max_entries_per_requirement > self.max_entries:
            raise ValueError("per-requirement bundle limit cannot exceed the total limit")
        return self


class FrozenReferenceEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    requirement_id: str
    binding_id: str
    reference_asset_id: str
    reference_version_id: str
    reference_sha256: str
    reference_role: ReferenceRole
    binding_strength: BindingStrength
    allowed_transfers: frozenset[str]
    source_assertion_id: str | None
    selector: str | None
    rights_policy_id: str
    rights_policy_version_id: str
    rights_expires_at: datetime | None
    granted_rights_actions: frozenset[RightsAction]
    cloud_retention_allowed: bool | None


class FrozenReferenceBundle(BaseModel):
    """Exact evaluated versions plus immutable destination-specific projections."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["reference_bundle_v1"]
    bundle_id: str
    bundle_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    snapshot_id: str
    ledger_id: str
    ledger_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    frozen_at: datetime
    expires_at: datetime
    cloud_retention_required: StrictBool
    status: BundleStatus
    evaluated_bindings: tuple[ReferenceBinding, ...]
    selected_entries: tuple[FrozenReferenceEntry, ...]
    editor_projection: tuple[FrozenReferenceEntry, ...]
    cloud_editor_projection: tuple[FrozenReferenceEntry, ...]
    verifier_projection: tuple[FrozenReferenceEntry, ...]
    cloud_verifier_projection: tuple[FrozenReferenceEntry, ...]
    unresolved_requirement_ids: tuple[str, ...]

    @model_validator(mode="after")
    def validate_frozen_integrity(self) -> FrozenReferenceBundle:
        """Reject altered identity or projections after transport deserialization."""

        self.assert_integrity()
        return self

    def assert_integrity(self) -> None:
        """Validate canonical identity and least-privilege projection containment."""

        _validate_projection_subset(
            "selected_entries",
            self.selected_entries,
            self.selected_entries,
        )
        _validate_projection_subset(
            "editor_projection",
            self.editor_projection,
            self.selected_entries,
        )
        _validate_projection_subset(
            "cloud_editor_projection",
            self.cloud_editor_projection,
            self.editor_projection,
        )
        _validate_projection_subset(
            "verifier_projection",
            self.verifier_projection,
            self.selected_entries,
        )
        _validate_projection_subset(
            "cloud_verifier_projection",
            self.cloud_verifier_projection,
            self.verifier_projection,
        )
        if self.frozen_at.tzinfo is None or self.frozen_at.utcoffset() is None:
            raise ValueError("bundle freeze time must include a timezone")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("bundle expiry time must include a timezone")
        if self.expires_at <= self.frozen_at:
            raise ValueError("bundle expiry must be later than its freeze time")
        for entry in self.selected_entries:
            if entry.rights_expires_at is not None:
                if (
                    entry.rights_expires_at.tzinfo is None
                    or entry.rights_expires_at.utcoffset() is None
                ):
                    raise ValueError("rights expiry time must include a timezone")
                if entry.rights_expires_at <= self.frozen_at:
                    raise ValueError("selected entry rights were expired when frozen")
                if self.expires_at > entry.rights_expires_at:
                    raise ValueError("bundle validity may not exceed selected entry rights")
        _validate_cloud_projection(
            "cloud_editor_projection",
            self.cloud_editor_projection,
            self.cloud_retention_required,
        )
        _validate_cloud_projection(
            "cloud_verifier_projection",
            self.cloud_verifier_projection,
            self.cloud_retention_required,
        )
        accepted_bindings = {
            _binding_entry_key(binding)
            for binding in self.evaluated_bindings
            if binding.decision is BindingDecision.ACCEPTED
        }
        if any(
            _frozen_entry_binding_key(entry) not in accepted_bindings
            for entry in self.selected_entries
        ):
            raise ValueError("selected entries must map to accepted evaluated bindings")
        unresolved = set(self.unresolved_requirement_ids)
        if len(unresolved) != len(self.unresolved_requirement_ids):
            raise ValueError("unresolved requirement identities must be unique")
        if unresolved.intersection(entry.requirement_id for entry in self.selected_entries):
            raise ValueError("an unresolved requirement cannot retain a selected entry")
        if self.status is BundleStatus.READY and self.unresolved_requirement_ids:
            raise ValueError("a ready frozen bundle cannot retain unresolved requirements")
        if self.status is BundleStatus.NEEDS_REVIEW and not self.unresolved_requirement_ids:
            raise ValueError("a review bundle must identify unresolved requirements")
        expected_sha256 = self.canonical_sha256
        expected_id = self.canonical_bundle_id
        if self.bundle_sha256 != expected_sha256:
            raise ValueError("frozen bundle digest does not match its canonical payload")
        if self.bundle_id != expected_id:
            raise ValueError("frozen bundle identifier does not match its canonical digest")

    @property
    def canonical_sha256(self) -> str:
        """Return the SHA-256 of all immutable fields except the derived identity."""

        return _digest(_frozen_bundle_payload(self))

    @property
    def canonical_bundle_id(self) -> str:
        """Return the derived reference-bundle-v1 identifier for the canonical digest."""

        return _bundle_id(self.canonical_sha256)


def build_frozen_reference_bundle(
    settings: ReferenceBundleSettings,
    ledger: RequirementLedger,
    retrieval_results: tuple[RequirementRetrievalResult, ...],
    *,
    evaluated_at: datetime,
    rights_class_uses: RightsClassUses,
) -> FrozenReferenceBundle:
    """Freeze accepted bindings while preserving every deterministic gate decision.

    ``rights_class_uses`` is the profile map (R3-KB-IMPORT). Every selected entry reaches
    the verifier projection, so a candidate whose class does not permit ``local_vlm`` is
    never selected (as in the automatic route); the editor projection also needs
    ``editor_reference``, the cloud editor ``cloud_editor_reference`` and the cloud
    verifier ``cloud_vlm``. An unclassed policy is unaffected.
    """

    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ReferenceBundleError("bundle evaluation time must include a timezone")
    if not retrieval_results:
        raise ReferenceBundleError("a reference bundle requires retrieval results")
    snapshot_ids = {result.snapshot_id for result in retrieval_results}
    if len(snapshot_ids) != 1:
        raise ReferenceBundleError("a bundle cannot mix retrieval snapshots")
    known_requirements = {requirement.id for requirement in ledger.requirements}
    result_requirement_ids = [result.requirement_id for result in retrieval_results]
    if len(result_requirement_ids) != len(set(result_requirement_ids)):
        raise ReferenceBundleError("retrieval results must be unique by requirement")
    if not set(result_requirement_ids).issubset(known_requirements):
        raise ReferenceBundleError("retrieval result references an unknown requirement")
    for result in retrieval_results:
        for item in result.candidates:
            _validate_retrieved_identity(result.requirement_id, item)

    accepted_groups = [
        tuple(
            candidate
            for candidate in result.candidates
            if candidate.binding.decision is BindingDecision.ACCEPTED
            and _rights_current(candidate, evaluated_at)
            and _class_permits(candidate, RightsClassUse.LOCAL_VLM, rights_class_uses)
        )[: settings.max_entries_per_requirement]
        for result in retrieval_results
    ]
    selected: list[RetrievedReference] = []
    returned_requirements = set(result_requirement_ids)
    unresolved: list[str] = [
        requirement.id
        for requirement in ledger.requirements
        if requirement.id not in returned_requirements
    ]
    for result, group in zip(retrieval_results, accepted_groups, strict=True):
        if not group or len(selected) >= settings.max_entries:
            unresolved.append(result.requirement_id)
            continue
        selected.append(group[0])
    round_index = 1
    while len(selected) < settings.max_entries:
        added = False
        for group in accepted_groups:
            if round_index < len(group) and len(selected) < settings.max_entries:
                selected.append(group[round_index])
                added = True
        if not added:
            break
        round_index += 1

    entries = tuple(_entry(item) for item in selected)
    uses = rights_class_uses
    editor = tuple(
        entry
        for item, entry in zip(selected, entries, strict=True)
        if _may_enter_editor(item) and _class_permits(item, RightsClassUse.EDITOR_REFERENCE, uses)
    )
    cloud_editor = (
        tuple(
            entry
            for item, entry in zip(selected, entries, strict=True)
            if _may_enter_editor(item)
            and _class_permits(item, RightsClassUse.EDITOR_REFERENCE, uses)
            and _class_permits(item, RightsClassUse.CLOUD_EDITOR_REFERENCE, uses)
            and _may_enter_cloud(item, settings.require_cloud_retention_permission)
        )
        if settings.cloud_projection_enabled
        else ()
    )
    cloud_verifier = (
        tuple(
            entry
            for item, entry in zip(selected, entries, strict=True)
            if _may_enter_cloud(item, settings.require_cloud_retention_permission)
            and _class_permits(item, RightsClassUse.CLOUD_VLM, uses)
        )
        if settings.cloud_projection_enabled
        else ()
    )
    bundle_expires_at = evaluated_at + timedelta(seconds=bounded_offset(settings.max_age_seconds))
    policy_expiries = [
        item.rights_policy.expires_at
        for item in selected
        if item.rights_policy.expires_at is not None
    ]
    if policy_expiries:
        bundle_expires_at = min(bundle_expires_at, *policy_expiries)
    evaluated = tuple(
        candidate.binding for result in retrieval_results for candidate in result.candidates
    )
    ledger_sha256 = _digest(ledger.model_dump(mode="python"))
    payload = _frozen_bundle_payload_from_values(
        contract_version=settings.contract_version,
        snapshot_id=next(iter(snapshot_ids)),
        ledger_id=ledger.ledger_id,
        ledger_sha256=ledger_sha256,
        frozen_at=evaluated_at,
        expires_at=bundle_expires_at,
        cloud_retention_required=settings.require_cloud_retention_permission,
        status=(BundleStatus.NEEDS_REVIEW if unresolved else BundleStatus.READY),
        evaluated_bindings=evaluated,
        selected_entries=entries,
        editor_projection=editor,
        cloud_editor_projection=cloud_editor,
        verifier_projection=entries,
        cloud_verifier_projection=cloud_verifier,
        unresolved_requirement_ids=tuple(unresolved),
    )
    bundle_sha256 = _digest(payload)
    return FrozenReferenceBundle(
        contract_version=settings.contract_version,
        bundle_id=_bundle_id(bundle_sha256),
        bundle_sha256=bundle_sha256,
        snapshot_id=next(iter(snapshot_ids)),
        ledger_id=ledger.ledger_id,
        ledger_sha256=ledger_sha256,
        frozen_at=evaluated_at,
        expires_at=bundle_expires_at,
        cloud_retention_required=settings.require_cloud_retention_permission,
        status=(BundleStatus.NEEDS_REVIEW if unresolved else BundleStatus.READY),
        evaluated_bindings=evaluated,
        selected_entries=entries,
        editor_projection=editor,
        cloud_editor_projection=cloud_editor,
        verifier_projection=entries,
        cloud_verifier_projection=cloud_verifier,
        unresolved_requirement_ids=tuple(unresolved),
    )


def _entry(item: RetrievedReference) -> FrozenReferenceEntry:
    return FrozenReferenceEntry(
        requirement_id=item.binding.requirement_id,
        binding_id=item.binding.binding_id,
        reference_asset_id=item.binding.reference_asset_id,
        reference_version_id=item.binding.reference_version_id,
        reference_sha256=item.binding.reference_sha256,
        reference_role=item.binding.reference_role,
        binding_strength=item.binding.binding_strength,
        allowed_transfers=item.binding.allowed_transfers,
        source_assertion_id=item.candidate.source_assertion_id,
        selector=item.candidate.selector,
        rights_policy_id=item.rights_policy.policy_id,
        rights_policy_version_id=item.rights_policy.version_id,
        rights_expires_at=item.rights_policy.expires_at,
        granted_rights_actions=frozenset(
            action
            for action, decision in item.rights_policy.permissions.items()
            if decision is RightsDecision.GRANTED
        ),
        cloud_retention_allowed=item.rights_policy.cloud_retention_allowed,
    )


def _validate_retrieved_identity(requirement_id: str, item: RetrievedReference) -> None:
    candidate = item.candidate
    binding = item.binding
    candidate_identity = (
        candidate.requirement_id,
        candidate.binding_id,
        candidate.reference_asset_id,
        candidate.reference_version_id,
        candidate.reference_sha256,
        candidate.reference_role,
        candidate.binding_strength,
    )
    binding_identity = (
        binding.requirement_id,
        binding.binding_id,
        binding.reference_asset_id,
        binding.reference_version_id,
        binding.reference_sha256,
        binding.reference_role,
        binding.binding_strength,
    )
    if candidate.requirement_id != requirement_id or binding.requirement_id != requirement_id:
        raise ReferenceBundleError("retrieved candidate belongs to another requirement")
    if candidate_identity != binding_identity:
        raise ReferenceBundleError("retrieved candidate and evaluated binding identities differ")


def _binding_entry_key(binding: ReferenceBinding) -> tuple[object, ...]:
    return (
        binding.requirement_id,
        binding.binding_id,
        binding.reference_asset_id,
        binding.reference_version_id,
        binding.reference_sha256,
        binding.reference_role,
        binding.binding_strength,
        binding.allowed_transfers,
    )


def _frozen_entry_binding_key(entry: FrozenReferenceEntry) -> tuple[object, ...]:
    return (
        entry.requirement_id,
        entry.binding_id,
        entry.reference_asset_id,
        entry.reference_version_id,
        entry.reference_sha256,
        entry.reference_role,
        entry.binding_strength,
        entry.allowed_transfers,
    )


def _may_enter_editor(item: RetrievedReference) -> bool:
    return (
        item.binding.reference_role in _EDITOR_ROLES
        and item.rights_policy.decision_for(RightsAction.USE_AS_EDITOR_INPUT)
        is RightsDecision.GRANTED
    )


def _may_enter_cloud(item: RetrievedReference, require_retention: bool) -> bool:
    if item.rights_policy.decision_for(RightsAction.SEND_TO_CLOUD) is not RightsDecision.GRANTED:
        return False
    return not require_retention or item.rights_policy.cloud_retention_allowed is True


def _class_permits(item: RetrievedReference, use: RightsClassUse, uses: RightsClassUses) -> bool:
    return license_class_permits(item.rights_policy.license_id, use, uses)


def _rights_current(item: RetrievedReference, evaluated_at: datetime) -> bool:
    expires_at = item.rights_policy.expires_at
    return expires_at is None or evaluated_at < expires_at


def _frozen_bundle_payload(bundle: FrozenReferenceBundle) -> dict[str, object]:
    return _frozen_bundle_payload_from_values(
        contract_version=bundle.contract_version,
        snapshot_id=bundle.snapshot_id,
        ledger_id=bundle.ledger_id,
        ledger_sha256=bundle.ledger_sha256,
        frozen_at=bundle.frozen_at,
        expires_at=bundle.expires_at,
        cloud_retention_required=bundle.cloud_retention_required,
        status=bundle.status,
        evaluated_bindings=bundle.evaluated_bindings,
        selected_entries=bundle.selected_entries,
        editor_projection=bundle.editor_projection,
        cloud_editor_projection=bundle.cloud_editor_projection,
        verifier_projection=bundle.verifier_projection,
        cloud_verifier_projection=bundle.cloud_verifier_projection,
        unresolved_requirement_ids=bundle.unresolved_requirement_ids,
    )


def _frozen_bundle_payload_from_values(
    *,
    contract_version: str,
    snapshot_id: str,
    ledger_id: str,
    ledger_sha256: str,
    frozen_at: datetime,
    expires_at: datetime,
    cloud_retention_required: bool,
    status: BundleStatus,
    evaluated_bindings: tuple[ReferenceBinding, ...],
    selected_entries: tuple[FrozenReferenceEntry, ...],
    editor_projection: tuple[FrozenReferenceEntry, ...],
    cloud_editor_projection: tuple[FrozenReferenceEntry, ...],
    verifier_projection: tuple[FrozenReferenceEntry, ...],
    cloud_verifier_projection: tuple[FrozenReferenceEntry, ...],
    unresolved_requirement_ids: tuple[str, ...],
) -> dict[str, object]:
    return {
        "contract_version": contract_version,
        "snapshot_id": snapshot_id,
        "ledger_id": ledger_id,
        "ledger_sha256": ledger_sha256,
        "frozen_at": frozen_at,
        "expires_at": expires_at,
        "cloud_retention_required": cloud_retention_required,
        "status": status.value,
        "evaluated_bindings": [item.model_dump(mode="python") for item in evaluated_bindings],
        "selected_entries": [item.model_dump(mode="python") for item in selected_entries],
        "editor_projection": [item.model_dump(mode="python") for item in editor_projection],
        "cloud_editor_projection": [
            item.model_dump(mode="python") for item in cloud_editor_projection
        ],
        "verifier_projection": [item.model_dump(mode="python") for item in verifier_projection],
        "cloud_verifier_projection": [
            item.model_dump(mode="python") for item in cloud_verifier_projection
        ],
        "unresolved_requirement_ids": list(unresolved_requirement_ids),
    }


def _bundle_id(bundle_sha256: str) -> str:
    """The prefix and truncation are fixed reference-bundle-v1 wire identity rules."""

    return f"bundle-{bundle_sha256[:24]}"


def _validate_projection_subset(
    projection_name: str,
    projection: tuple[FrozenReferenceEntry, ...],
    allowed_entries: tuple[FrozenReferenceEntry, ...],
) -> None:
    projection_keys = tuple(_digest(item.model_dump(mode="python")) for item in projection)
    allowed_keys = {_digest(item.model_dump(mode="python")) for item in allowed_entries}
    if len(projection_keys) != len(set(projection_keys)):
        raise ValueError(f"{projection_name} contains duplicate frozen entries")
    if not set(projection_keys).issubset(allowed_keys):
        raise ValueError(f"{projection_name} is not a subset of its permitted projection")


def _validate_cloud_projection(
    projection_name: str,
    projection: tuple[FrozenReferenceEntry, ...],
    require_retention: bool,
) -> None:
    for entry in projection:
        if RightsAction.SEND_TO_CLOUD not in entry.granted_rights_actions:
            raise ValueError(f"{projection_name} contains an entry without cloud rights")
        if require_retention and entry.cloud_retention_allowed is not True:
            raise ValueError(f"{projection_name} contains an entry without retention permission")


def _digest(value: object) -> str:
    encoded = json.dumps(
        _canonical_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _canonical_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, Set) and not isinstance(value, (str, bytes, bytearray)):
        normalized = [_canonical_value(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")),
        )
    if isinstance(value, (tuple, list)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, datetime):
        return value.isoformat()
    return value
