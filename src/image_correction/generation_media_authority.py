"""Job-local authority for the generation pipeline's optional external media reads.

Reference digests are only admitted from a verified frozen knowledge bundle. Known user
references have no rewrite or OCR grant; the separate edit-comparison permission is not a
permission for these purposes. The original and a verified derivative share every origin's
restriction. An ordinary new candidate is covered by the job's permission, but a candidate
that is an exact known input or derivative must also satisfy that input's restriction.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

from image_correction.auto_reference_client import AutoReferenceClientError, parse_stored_bundle
from image_correction.gemini_generator import cloud_rights_withhold_reason
from image_correction.generation_references import (
    GenerationReferenceBundle,
    GenerationReferenceRecord,
    reference_record_ids,
)
from image_correction.knowledge_auto_bundles import (
    GENERATION_PRINCIPAL_ID,
    AutoBundleEntry,
    AutoReferenceBundle,
)
from image_correction.rights_classes import RightsClassUse, license_class_permits

# Protocol-bound refusal: an actual media image lacks the authority for its external use.
CLOUD_MEDIA_NOT_AUTHORIZED: Final = "cloud_media_not_authorized"


@dataclass(frozen=True, slots=True)
class CorrectionMediaInputs:
    """Complete, correction-store-bound identities of the actual dispatched images."""

    correction_job_id: str
    source_sha256: str
    result_sha256s: frozenset[str]
    references: tuple[tuple[str, str], ...]
    sources: tuple[tuple[str, str], ...]
    user_reference_digests: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class GenerationMediaAuthority:
    """In-process proof for one active request; never accepted from a serialized flag."""

    job_id: str
    prompt_sha256: str
    deadline_monotonic: float
    cancelled: Callable[[], bool] = field(repr=False, compare=False)
    reference_digests: frozenset[str] = frozenset()
    input_digests: frozenset[str] = frozenset()
    candidate_input_digests: frozenset[str] = frozenset()
    derivative_links: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not (self.reference_digests | self.candidate_input_digests) <= self.input_digests:
            raise ValueError("media authority grants an unknown input")

    def bound_to(self, job_id: str, prompt_sha256: str) -> bool:
        return (
            self.job_id == job_id
            and self.prompt_sha256 == prompt_sha256
            and time.monotonic() < self.deadline_monotonic
            and not self.cancelled()
        )

    def with_reference_derivatives(
        self, original_and_sent: Iterable[tuple[str, str]]
    ) -> GenerationMediaAuthority:
        """Bind derivatives from the verified send plan, keeping all coinciding restrictions."""

        known = set(self.input_digests)
        allowed = set(self.reference_digests)
        candidates = set(self.candidate_input_digests)
        links = tuple(original_and_sent)
        for original, sent in links:
            if original not in self.reference_digests or (sent in known and sent not in allowed):
                allowed.discard(sent)
                candidates.discard(sent)
            else:
                allowed.add(sent)
            known.update((original, sent))
        return self._bind_derivatives(known, allowed, candidates, links)

    def with_candidate_input(
        self, original: str, sent: str, *, user_source: bool
    ) -> GenerationMediaAuthority:
        """Bind the admitted source's exact original and prepared candidate bytes."""

        known = self.input_digests
        allowed = self.reference_digests
        # A source grant does not override the refusal of another origin of the same bytes.
        candidates = self.candidate_input_digests
        original_allowed = (user_source or original in allowed) and (
            original not in known or original in allowed or original in candidates
        )
        sent_allowed = original_allowed and (
            sent not in known or sent in allowed or sent in candidates
        )
        if original_allowed:
            candidates |= {original}
        else:
            allowed -= {original}
            candidates -= {original}
        if sent_allowed:
            candidates |= {sent}
        else:
            allowed -= {sent}
            candidates -= {sent}
        if user_source:
            # Source permission is purpose-specific even if its bytes also have a KB identity.
            allowed -= {original, sent}
        return self._bind_derivatives(
            set(known | {original, sent}), set(allowed), set(candidates), ((original, sent),)
        )

    def with_correction_inputs(self, inputs: CorrectionMediaInputs) -> GenerationMediaAuthority:
        """Protect every editor input, also when it was introduced in a later pass."""
        restricted = inputs.user_reference_digests | {
            original for original, _ in inputs.references if original not in self.reference_digests
        }
        proof = self._bind_derivatives(
            set(self.input_digests | restricted),
            set(self.reference_digests - restricted),
            set(self.candidate_input_digests - restricted),
            (),
        ).with_reference_derivatives(inputs.references)
        for original, sent in inputs.sources:
            known = proof.input_digests
            allowed = proof.reference_digests
            candidates = proof.candidate_input_digests
            eligible = allowed | candidates
            if original not in known or original in eligible:
                candidates |= {original}
                if sent not in known or sent in eligible:
                    candidates |= {sent}
                else:
                    allowed -= {sent}
                    candidates -= {sent}
            else:
                allowed -= {sent}
                candidates -= {sent}
            proof = proof._bind_derivatives(
                set(known | {original, sent}), set(allowed), set(candidates), ((original, sent),)
            )
        return proof

    def _bind_derivatives(
        self,
        known: set[str],
        allowed: set[str],
        candidates: set[str],
        links: tuple[tuple[str, str], ...],
    ) -> GenerationMediaAuthority:
        links = self.derivative_links + links

        def restricted(digests: set[str]) -> set[str]:
            blocked = known - digests
            while additions := {sent for original, sent in links if original in blocked} - blocked:
                blocked.update(additions)
            return blocked

        # A collision discovered after an earlier transformation also restricts every later
        # derivative of those bytes. Candidate-only source grants remain separate from samples.
        candidate_grants = (allowed | candidates) - restricted(allowed | candidates)
        reference_grants = allowed - restricted(allowed) - (known - candidate_grants)
        return GenerationMediaAuthority(
            self.job_id,
            self.prompt_sha256,
            self.deadline_monotonic,
            self.cancelled,
            frozenset(reference_grants),
            frozenset(known),
            frozenset(candidate_grants - reference_grants),
            links,
        )


def external_media_permitted(
    authority: GenerationMediaAuthority | None,
    *,
    job_id: str,
    prompt_sha256: str,
    references: Iterable[str],
    candidate: str | None = None,
) -> bool:
    """Every actual external image needs a bound proof appropriate to its role."""

    return (
        isinstance(authority, GenerationMediaAuthority)
        and authority.bound_to(job_id, prompt_sha256)
        and all(item in authority.reference_digests for item in references)
        and (
            candidate is None
            or candidate not in authority.input_digests
            or candidate in authority.reference_digests
            or candidate in authority.candidate_input_digests
        )
    )


def _same_reference(record: GenerationReferenceRecord, entry: AutoBundleEntry) -> bool:
    return (
        entry.binding.reference_asset_id,
        entry.binding.reference_version_id,
        entry.blob.blob_id,
        entry.blob.media_type,
        entry.blob.width,
        entry.blob.height,
        entry.blob.byte_size,
        entry.binding.reference_role.value,
        entry.binding.binding_strength.value,
    ) == (
        record.reference_asset_id,
        record.reference_version_id,
        record.blob_id,
        record.media_type,
        record.width,
        record.height,
        record.byte_size,
        record.reference_role,
        record.binding_strength,
    )


def _record_bound(
    record: GenerationReferenceRecord,
    bundle: GenerationReferenceBundle,
    service: AutoReferenceBundle,
) -> bool:
    governing = reference_record_ids(bundle.allocations, record)
    allocations = tuple(
        item
        for item in bundle.allocations
        if item.record_id in governing
        and item.reference_asset_id == record.reference_asset_id
        and item.blob_id == record.blob_id
    )
    if {item.record_id for item in allocations} != governing:
        return False
    own_bound = False
    for allocation in allocations:
        entries = tuple(
            entry
            for keyword in service.keywords
            if keyword.requirement_id == allocation.requirement_id
            for entry in keyword.entries
            if entry.record_id == allocation.record_id
        )
        if len(entries) != 1:
            return False
        entry = entries[0]
        rights = entry.rights
        if not _same_reference(record, entry):
            return False
        if allocation.record_id == record.record_id:
            if (rights.policy_id, rights.version_id, rights.payload_sha256) != (
                record.rights_policy_id,
                record.rights_version_id,
                record.rights_payload_sha256,
            ):
                return False
            own_bound = own_bound or allocation.requirement_id in record.requirement_ids
    return own_bound


def frozen_media_authority(
    *,
    job_id: str,
    prompt_sha256: str,
    deadline_monotonic: float,
    cancelled: Callable[[], bool],
    horizon: datetime,
    bundle: GenerationReferenceBundle | None,
    service_bundle_bytes: bytes | None,
    records: Sequence[GenerationReferenceRecord],
    user_reference_digests: Iterable[str],
) -> GenerationMediaAuthority:
    """Resolve the exact selected and reserve records from a live or stored frozen bundle."""

    known = {item.blob_id for item in records}
    if bundle is not None:
        # A dropped allocation cannot make its original bytes anonymous when a different
        # record or candidate carries the same digest later in the job.
        known.update(item.blob_id for item in bundle.allocations)
    user_digests = set(user_reference_digests)
    known.update(user_digests)
    allowed: set[str] = set()
    if bundle is not None and service_bundle_bytes is not None:
        try:
            service = parse_stored_bundle(service_bundle_bytes)
        except AutoReferenceClientError:
            service = None
        if (
            service is not None
            and bundle.job_id == job_id == service.job_id
            and bundle.original_prompt_sha256 == prompt_sha256
            and service.owner_principal == GENERATION_PRINCIPAL_ID
            and service.destination == bundle.destination
            and bundle.service_bundle_id == service.bundle_id
            and bundle.service_bundle_sha256 == service.bundle_sha256
            and bundle.ledger_sha256 == service.ledger_sha256
            and bundle.request_sha256 == service.request_sha256
            and bundle.threshold_set_digest == service.threshold_set_digest
            and bundle.expires_at == service.expires_at
            and service.expires_at > horizon
        ):
            denied = set(user_digests)
            class_uses = service.threshold_set.class_uses()
            for keyword in service.keywords:
                for entry in keyword.entries:
                    rights = entry.rights
                    if cloud_rights_withhold_reason(
                        rights, require_retention=True, horizon=horizon
                    ) is not None or not license_class_permits(
                        rights.license_id, RightsClassUse.CLOUD_VLM, class_uses
                    ):
                        denied.add(entry.blob.blob_id)
            for record in records:
                if _record_bound(record, bundle, service):
                    allowed.add(record.blob_id)
                else:
                    denied.add(record.blob_id)
            allowed.difference_update(denied)
    return GenerationMediaAuthority(
        job_id,
        prompt_sha256,
        deadline_monotonic,
        cancelled,
        frozenset(allowed),
        frozenset(known),
    )
