"""Export the approved references as a knowledge-v1 import package (JSONL plus ZIP assets).

The package uses the real contract (`KnowledgeRecord` payloads) and is validated by the real
`KnowledgeImportValidator` with the limits of the configured knowledge profile before success is
reported. Nothing is imported, indexed or served here; the store import is a separate step.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

from image_correction.config import load_runtime_settings
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    FacetState,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.knowledge_import import (
    KnowledgeImportError,
    KnowledgeImportLimits,
    KnowledgeImportValidator,
    validate_raster_image,
)
from image_correction.references import (
    AssertionStatus,
    ConceptKind,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceConcept,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)

if TYPE_CHECKING or __package__:
    from .collect_references import ReferenceManifest, atomic_json
    from .licence_model import RightsSession
    from .review_references import USER_REVIEWER, ReviewRecord, read_records, validated_approved
    from .tool_config import (
        PRIVATE_AREA,
        EvaluationConfig,
        KnowledgeExportConfig,
        ToolError,
        configured_prompts,
        project_path,
        read_bounded,
    )
else:
    from collect_references import ReferenceManifest, atomic_json
    from licence_model import RightsSession
    from review_references import USER_REVIEWER, ReviewRecord, read_records, validated_approved
    from tool_config import (
        PRIVATE_AREA,
        EvaluationConfig,
        KnowledgeExportConfig,
        ToolError,
        configured_prompts,
        project_path,
        read_bounded,
    )

# Protocol-bound: the package identity written into the report and the file member layout.
PACKAGE_FORMAT = "r3-e2e-knowledge-import-v1"
# Protocol-bound: one whole-image selector; the claims are about the image, not a region.
WHOLE_IMAGE_SELECTOR = "whole-image"
# Protocol-bound: the depiction claim and a placeholder facet that stays explicitly unknown (the
# collector knows neither jurisdiction nor period of a depicted subject). The contract requires
# at least one facet; the name is not a gate facet, so no request can state it, and any stated
# gate facet is missing on these records, which makes the gate UNKNOWN (fail-closed, never a pass).
DEPICTION_PREDICATE = "depicts"
UNKNOWN_FACET = "depiction_context"
# Protocol-bound: record ids carry this many leading hex digits of the image digest so the text
# the index embeds stays mostly concept text; the asset sha256 field keeps the full digest and a
# prefix shared by two images is refused (`export_id_collision`).
ID_DIGEST_CHARS = 12
# Protocol-bound: SPDX Creative Commons ShareAlike family (CC-BY-SA-x.y, CC-BY-NC-SA-x.y).
SHARE_ALIKE = re.compile(r"-SA-\d")
# Safety-bound: only these two actions are ever granted; every other action stays denied.
GRANTED_ACTIONS = (RightsAction.INDEX_TEXT, RightsAction.USE_AS_EDITOR_INPUT)
# Protocol-bound: the stored media type decides the member extension, never a file name.
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def knowledge_limits(root: Path, settings: KnowledgeExportConfig) -> KnowledgeImportLimits:
    """The import limits of the configured knowledge profile, as the store import applies them."""

    profile = project_path(root, settings.knowledge_profile, area=Path("configs"))
    knowledge = load_runtime_settings(profile, root).settings.knowledge
    if knowledge is None:
        raise ToolError("knowledge_profile_not_configured")
    return KnowledgeImportLimits.model_validate(knowledge.import_limits.model_dump(mode="python"))


def attribution_text(manifest: ReferenceManifest) -> str:
    """Attribution from collector metadata only; a missing field refuses the record."""

    parts = (
        manifest.author_or_attribution,
        manifest.license,
        manifest.license_url,
        manifest.source_url,
    )
    if any(not isinstance(part, str) or not part.strip() for part in parts) or "<" in parts[0]:
        raise ToolError("export_metadata_missing")
    return f"{parts[0]}; licence {parts[1]} ({parts[2]}); source {parts[3]}"


def attribution_duties(manifest: ReferenceManifest) -> tuple[str, ...]:
    """Attribution plus the ShareAlike duty of a CC BY-SA licence.

    `RightsPolicy` has no ShareAlike field and its `attribution_duties` list is the only duty
    field (references.py), so the obligation is a second duty entry, not a new grant.
    """

    duties = [attribution_text(manifest)]
    if SHARE_ALIKE.search(manifest.license):
        duties.append(
            f"ShareAlike: adaptations must be shared under {manifest.license} or a compatible"
            " licence"
        )
    return tuple(duties)


def publisher_key(settings: KnowledgeExportConfig, manifest: ReferenceManifest) -> str:
    """The publisher follows the real source host, not the discovery API that listed it."""

    host = (urlsplit(manifest.source_url).hostname or "").lower()
    key = settings.publisher_hosts.get(host)
    if key is None or key not in settings.publishers:
        raise ToolError("export_publisher_unmapped")
    return key


def check_rights(settings: KnowledgeExportConfig, manifest: ReferenceManifest) -> None:
    if manifest.license not in settings.accepted_licenses:
        raise ToolError("export_license_not_accepted")
    publisher_key(settings, manifest)
    attribution_text(manifest)


def provenance_method(record: ReviewRecord) -> str:
    """Short review lineage (labels only); hashes live in the review records and the report."""

    provenance = record.agent_provenance
    if provenance is None:
        return f"{record.review_kind} by {record.reviewer}"
    user = f"; user decision {provenance.user_decision_id}" if provenance.user_decision_id else ""
    return (
        f"{record.review_kind} by {provenance.agent_reviewer}; pm spot check "
        f"{'yes' if provenance.pm_spot_checked else 'no'}{user}"
    )


def provenance_row(digest: str, record: ReviewRecord) -> dict[str, Any]:
    """Hashes and files that bind an image to its review; kept out of the embedded records."""

    row: dict[str, Any] = {
        "sha256": digest,
        "id_key": digest[:ID_DIGEST_CHARS],
        "reviewer": record.reviewer,
        "manifest_sha256": record.manifest_sha256,
        "context_sha256": record.context_sha256,
    }
    if (provenance := record.agent_provenance) is not None:
        row.update(
            verdict_file=provenance.verdict_file,
            verdict_sha256=provenance.verdict_sha256,
            batch_file=provenance.batch_file,
            batch_sha256=provenance.batch_sha256,
            user_decision_id=provenance.user_decision_id,
            user_decisions_sha256=provenance.user_decisions_sha256,
        )
    return row


def reference_description(concepts: Mapping[str, list[str]], labels: Mapping[str, str]) -> str:
    """Short description from the concept label and the approved query (never web or agent text)."""

    parts: list[str] = []
    for concept in sorted(concepts):
        label, approved = labels[concept], concepts[concept][0]
        text = label if approved == label else f"{label} ({approved})"
        if text not in parts:
            parts.append(text)
    return "Reference image of " + "; ".join(parts)


def _record(
    payload: KnowledgePayload,
    settings: KnowledgeExportConfig,
    reviewed_at: datetime,
    reviewer: str | None = None,
) -> KnowledgeRecord:
    record_id = payload_identity(payload)
    return KnowledgeRecord(
        record_id=record_id,
        version_id=f"{record_id}-v1",
        domain=KnowledgeDomain.OTHER,
        revision_number=1,
        revision_of=None,
        created_at=reviewed_at,
        created_by=settings.curator_id,
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=ReviewDecision(
            state=ReviewState.APPROVED,
            reviewed_by=reviewer or settings.reviewer_id,
            reviewed_at=reviewed_at,
        ),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def concept_texts(
    root: Path, config: EvaluationConfig, shown: Mapping[str, list[str]]
) -> dict[str, list[str]]:
    """Configured reference queries per shown concept; the prompt text itself is never used."""

    queries = {
        row["id"]: list(row["reference_queries"])
        for row in configured_prompts(root, config.prompt_set)
        if row["needs_reference"]
    }
    if not shown or any(
        concept not in queries or not set(approved) <= set(queries[concept]) or not approved
        for concept, approved in shown.items()
    ):
        raise ToolError("export_concept_unbound")
    return {concept: queries[concept] for concept in shown}


def build_records(
    settings: KnowledgeExportConfig,
    approved: Mapping[str, ReferenceManifest],
    reviews: Mapping[str, ReviewRecord],
    queries: Mapping[str, list[str]],
    media_types: Mapping[str, str],
) -> list[KnowledgeRecord]:
    """One valid asset graph per approved image, bound only to the concepts it shows."""

    records: list[KnowledgeRecord] = []
    concept_times: dict[str, datetime] = {}
    publisher_times: dict[str, datetime] = {}
    per_image: list[KnowledgeRecord] = []
    keys = {digest: digest[:ID_DIGEST_CHARS] for digest in approved}
    if len(set(keys.values())) != len(keys):
        raise ToolError("export_id_collision")
    for digest in sorted(approved):
        manifest = approved[digest]
        review = reviews[digest]
        check_rights(settings, manifest)
        key = keys[digest]
        publisher = publisher_key(settings, manifest)
        # The user approved this image when the review record names the user (decision 238a).
        reviewer = settings.user_reviewer_id if review.reviewer == USER_REVIEWER else None
        reviewer_id = reviewer or settings.reviewer_id
        stamp = datetime.fromisoformat(review.timestamp)
        for concept in review.concepts:
            concept_times[concept] = min(stamp, concept_times.get(concept, stamp))
        publisher_times[publisher] = min(stamp, publisher_times.get(publisher, stamp))
        activity_id = f"activity-{key}"
        rights_id = f"rights-{key}"
        applicability_id = f"applicability-{key}"
        transfer_id = f"transfer-{key}"
        source_id = f"source-{key}"
        publisher_id = f"publisher-{publisher}"
        assertion_ids = tuple(f"assertion-{key}-{concept}" for concept in sorted(review.concepts))
        permissions = dict.fromkeys(GRANTED_ACTIONS, RightsDecision.GRANTED)
        per_image.extend(
            (
                _record(
                    RightsPolicyPayload(
                        rights_policy=RightsPolicy(
                            policy_id=rights_id,
                            version_id=f"{rights_id}-ref-v1",
                            permissions=permissions,
                            license_id=manifest.license,
                            rights_holder=manifest.author_or_attribution,
                            attribution_duties=attribution_duties(manifest),
                        )
                    ),
                    settings,
                    stamp,
                    reviewer,
                ),
                _record(
                    ApplicabilityPayload(
                        applicability_id=applicability_id,
                        subject_id=f"asset-{key}",
                        facets={UNKNOWN_FACET: FacetValue(state=FacetState.UNKNOWN)},
                    ),
                    settings,
                    stamp,
                    reviewer,
                ),
                _record(
                    TransferPolicyPayload(
                        transfer_policy_id=transfer_id,
                        subject_id=f"asset-{key}",
                        transfer_policy=TransferPolicy(
                            allowed_properties=frozenset(settings.allowed_transfer_properties)
                        ),
                    ),
                    settings,
                    stamp,
                    reviewer,
                ),
                _record(
                    ProvenanceActivityPayload(
                        activity_id=activity_id,
                        activity_type="reference_review",
                        agent_id=settings.reviewer_id,
                        method=provenance_method(review),
                    ),
                    settings,
                    stamp,
                    reviewer,
                ),
                *(
                    _record(
                        AssertionPayload(
                            assertion=ReferenceAssertion(
                                assertion_id=f"assertion-{key}-{concept}",
                                subject_id=f"concept-{concept}",
                                predicate=DEPICTION_PREDICATE,
                                object_or_value=approved_queries[0],
                                source_document_id=source_id,
                                selector=WHOLE_IMAGE_SELECTOR,
                                publisher_id=publisher_id,
                                authority_tier=settings.authority_tier,
                                extraction_activity_id=activity_id,
                                asserted_by=settings.curator_id,
                                reviewed_by=reviewer_id,
                                reviewed_at=stamp,
                                status=AssertionStatus(settings.assertion_status),
                                version_id=f"assertion-{key}-{concept}-ref-v1",
                                sha256=digest,
                            )
                        ),
                        settings,
                        stamp,
                        reviewer,
                    )
                    for concept, approved_queries in sorted(review.concepts.items())
                ),
                _record(
                    AssetPayload(
                        asset=ReferenceAsset(
                            asset_id=f"asset-{key}",
                            version_id=f"asset-{key}-ref-v1",
                            sha256=digest,
                            content_type=media_types[digest],
                            roles=(ReferenceRole(settings.reference_role),),
                            assertion_ids=assertion_ids,
                            rights_policy_id=rights_id,
                        ),
                        bundle_path=f"assets/{digest}.{_EXTENSIONS[media_types[digest]]}",
                        applicability_id=applicability_id,
                        transfer_policy_id=transfer_id,
                    ),
                    settings,
                    stamp,
                    reviewer,
                ),
                _record(
                    SourceDocumentPayload(
                        source_document_id=source_id,
                        title=reference_description(
                            review.concepts, {c: queries[c][0] for c in review.concepts}
                        ),
                        publisher_id=publisher_id,
                        asset_id=f"asset-{key}",
                        source_locator=manifest.source_url,
                        selector=WHOLE_IMAGE_SELECTOR,
                    ),
                    settings,
                    stamp,
                    reviewer,
                ),
            )
        )
    for concept in sorted(concept_times):
        configured = queries[concept]
        records.append(
            _record(
                ConceptPayload(
                    concept=ReferenceConcept(
                        concept_id=f"concept-{concept}",
                        version_id=f"concept-{concept}-ref-v1",
                        kind=ConceptKind.CONCEPT,
                        preferred_label=configured[0],
                        labels={f"query-{i}": text for i, text in enumerate(configured[1:], 2)},
                    )
                ),
                settings,
                concept_times[concept],
            )
        )
    for publisher in sorted(publisher_times):
        records.append(
            _record(
                PublisherPayload(
                    publisher_id=f"publisher-{publisher}",
                    name=settings.publishers[publisher],
                    authority_tier=settings.authority_tier,
                ),
                settings,
                publisher_times[publisher],
            )
        )
    return [*records, *per_image]


def write_package(
    root: Path,
    settings: KnowledgeExportConfig,
    records: list[KnowledgeRecord],
    images: Mapping[str, bytes],
    limits: KnowledgeImportLimits,
) -> dict[str, Any]:
    """Write to staging names, validate with the real validator, then replace each file.

    Each replacement is atomic but the pair is not one transaction: a failure between them
    leaves a new JSONL beside the old ZIP, which the validator refuses (fail-closed).
    """

    jsonl = project_path(root, settings.jsonl_file, area=PRIVATE_AREA)
    archive = project_path(root, settings.assets_file, area=PRIVATE_AREA)
    jsonl.parent.mkdir(parents=True, exist_ok=True)
    archive.parent.mkdir(parents=True, exist_ok=True)
    token = uuid4().hex
    staged_jsonl = project_path(root, jsonl.with_name(f"{jsonl.name}.{token}.part"))
    staged_archive = project_path(root, archive.with_name(f"{archive.name}.{token}.part"))
    try:
        lines = [
            json.dumps(record.model_dump(mode="json"), ensure_ascii=True, sort_keys=True)
            for record in records
        ]
        staged_jsonl.write_bytes(("\n".join(lines) + "\n").encode("ascii"))
        with zipfile.ZipFile(staged_archive, "x", compression=zipfile.ZIP_STORED) as bundle:
            for record in records:
                if isinstance(record.payload, AssetPayload):
                    # A fixed timestamp keeps the archive bytes reproducible for the same input.
                    info = zipfile.ZipInfo(record.payload.bundle_path, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_STORED
                    bundle.writestr(info, images[record.payload.asset.sha256])
        try:
            validated = KnowledgeImportValidator(root, limits).validate(
                staged_jsonl, staged_archive
            )
        except KnowledgeImportError as error:
            raise ToolError("knowledge_import_validation_failed") from error
        staged_jsonl.replace(jsonl)
        staged_archive.replace(archive)
    finally:
        staged_jsonl.unlink(missing_ok=True)
        staged_archive.unlink(missing_ok=True)
    return {
        "jsonl_sha256": validated.jsonl_sha256,
        "archive_sha256": validated.archive_sha256,
        "validated_records": len(validated.records),
        "validated_assets": len(validated.assets),
    }


def export_knowledge(
    root: Path, config: EvaluationConfig, *, rights_model: RightsSession
) -> dict[str, Any]:
    settings = config.knowledge_export
    if settings is None:
        raise ToolError("knowledge_export_not_configured")
    limits = knowledge_limits(root, settings)
    # Fails closed on any binding, hash or approval mismatch between approved/ and the records.
    approved = validated_approved(root, config, rights_model=rights_model)
    if not approved:
        raise ToolError("knowledge_export_nothing_approved")
    reviews = read_records(root, config)
    approved_dir = project_path(root, config.review.approved_directory, area=PRIVATE_AREA)
    images: dict[str, bytes] = {}
    media_types: dict[str, str] = {}
    shown: dict[str, list[str]] = {}
    for digest, manifest in approved.items():
        review = reviews.get(digest)
        if review is None or review.decision != "approved" or review.sha256 != digest:
            raise ToolError("approved_review_mismatch")
        data = read_bounded(
            project_path(root, approved_dir / digest / "image.png"), config.collector.max_bytes
        )
        if hashlib.sha256(data).hexdigest() != digest or manifest.sha256 != digest:
            raise ToolError("export_hash_mismatch")
        try:
            media_types[digest] = validate_raster_image(
                data, max_image_pixels=limits.max_image_pixels
            ).media_type
        except KnowledgeImportError as error:
            raise ToolError("export_image_invalid") from error
        images[digest] = data
        for concept, approved_queries in review.concepts.items():
            shown.setdefault(concept, [])
            shown[concept] = sorted({*shown[concept], *approved_queries})
    queries = concept_texts(root, config, shown)
    for digest in approved:
        concept_texts(root, config, reviews[digest].concepts)
    records = build_records(settings, approved, reviews, queries, media_types)
    result = write_package(root, settings, records, images, limits)
    per_concept = {
        concept: sum(concept in reviews[digest].concepts for digest in approved)
        for concept in sorted(shown)
    }
    report = {
        "format": PACKAGE_FORMAT,
        "jsonl_file": settings.jsonl_file,
        "assets_file": settings.assets_file,
        "asset_records": len(images),
        "records": len(records),
        "images_per_concept": per_concept,
        "licenses": {
            name: sum(approved[d].license == name for d in approved)
            for name in sorted({m.license for m in approved.values()})
        },
        "granted_actions": [action.value for action in GRANTED_ACTIONS],
        "provenance": [provenance_row(digest, reviews[digest]) for digest in sorted(approved)],
        "validator": "KnowledgeImportValidator",
        **result,
    }
    atomic_json(root, project_path(root, settings.report_file, area=PRIVATE_AREA), report)
    return report
