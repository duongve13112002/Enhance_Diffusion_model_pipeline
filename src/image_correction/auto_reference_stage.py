"""Planning-time automatic reference stage (R3-A3).

One run per correction job, after the trusted ledger and the reviewed-to-be audit plan
exist and before the review bundle is frozen:

1. extract the affirmative ENTITY keywords from the ledger (invariant I2);
2. retrieve one frozen local bundle over the knowledge-v1 HTTP contract;
3. audit the keywords the trigger selects with Qwen, against the source image;
4. decide every keyword (decision D13) and record the evidence.

Every failure is recorded and fails closed: a retrieval failure makes every requested
keyword text-only with ``retrieval_unavailable`` (capped at NEEDS_REVIEW), an audit
failure makes the keyword ``unsupported``, and an unreadable source image means no
audit call. The stage never edits the plan and never raises for a model or service
failure; only a programming or validation error escapes, and the gate turns it into a
blocked outcome.

Explicit references (decision D17, PM decision pending user review): a request that
already names explicit references keeps its explicit-reference path unchanged; the
stage records ``explicit_references_present`` and retrieves nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from image_correction.audit_plan import AuditPlan
from image_correction.auto_reference_audit import (
    JudgeCallable,
    run_reference_audit,
)
from image_correction.auto_reference_client import (
    AutoReferenceClientError,
    AutoReferenceKnowledgeClient,
    RetrievedBundle,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AuditVerdict,
    AutoReferenceEvidence,
    cap_reasons_for,
)
from image_correction.auto_reference_keywords import (
    KeywordCandidate,
    extract_reference_keywords,
)
from image_correction.auto_references import (
    ALWAYS_REFERENCE_OPERATIONS,
    PlannedKeyword,
    audit_items,
    covering_edit_ids,
    decide_keywords,
)
from image_correction.config import CorrectionReferenceSettings, RequirementPlannerSettings
from image_correction.contracts import CorrectionRequest
from image_correction.image_headers import read_encoded_image_header
from image_correction.knowledge_auto_bundles import AutoBundleKeyword, AutoBundleRequest
from image_correction.paths import ProjectPathError, resolve_project_path
from image_correction.prompts import PromptEnvelope
from image_correction.qwen_client import (
    InlineImageAttachment,
    LocalImageAttachment,
    QwenClientError,
)
from image_correction.requirement_ledger import RequirementLedger

# Protocol-bound retrieval-failure codes recorded in evidence (never exception text).
EXPLICIT_REFERENCES_PRESENT = "explicit_references_present"
NEGATION_SCOPE_UNPROVEN = "negation_scope_unproven"
_CLIENT_SETUP_FAILED = "client_setup_failed"
_RETRIEVAL_FAILED = "retrieval_failed"


@dataclass(frozen=True, slots=True)
class AutoReferenceStageResult:
    """The evidence plus the exact bundle bytes and member blobs to persist."""

    evidence: AutoReferenceEvidence
    bundle_bytes: bytes | None = None
    # blob_id -> (media type, bytes); persisted as content-addressed job artifacts.
    blobs: Mapping[str, tuple[str, bytes]] = field(default_factory=lambda: MappingProxyType({}))


class AutoReferenceStage:
    """Run keyword extraction, retrieval, audit and decision for one job."""

    def __init__(
        self,
        *,
        settings: CorrectionReferenceSettings,
        planner_settings: RequirementPlannerSettings,
        client_factory: Callable[[], AutoReferenceKnowledgeClient],
        judge: JudgeCallable,
        project_root: Path,
        max_source_bytes: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not isinstance(settings, CorrectionReferenceSettings) or settings.mode != "auto":
            raise ValueError("the automatic reference stage needs references mode auto")
        if type(max_source_bytes) is not int or max_source_bytes < 1:
            raise ValueError("the automatic reference source bound must be positive")
        self._settings = settings
        self._planner_settings = planner_settings
        self._client_factory = client_factory
        self._judge = judge
        self._root = project_root
        self._max_source_bytes = max_source_bytes
        self._clock = clock

    def run(
        self,
        *,
        request: CorrectionRequest,
        original: PromptEnvelope,
        source: LocalImageAttachment,
        explicit_references: bool,
        ledger: RequirementLedger,
        plan: AuditPlan,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> AutoReferenceStageResult:
        settings = self._settings
        if explicit_references:
            return AutoReferenceStageResult(
                evidence=_evidence(
                    settings, ledger, keywords=(), excluded=(), failure=EXPLICIT_REFERENCES_PRESENT
                )
            )
        extraction = extract_reference_keywords(
            ledger,
            plan,
            original=original,
            planner_settings=self._planner_settings,
            max_keywords=settings.max_keywords,
        )
        if extraction.failure is not None:
            return AutoReferenceStageResult(
                evidence=_evidence(
                    settings, ledger, keywords=(), excluded=(), failure=NEGATION_SCOPE_UNPROVEN
                )
            )
        requested = extraction.requested
        retrieved: RetrievedBundle | None = None
        failure: str | None = None
        if requested:
            retrieved, failure = self._retrieve(request, ledger, requested, cancelled)
        bundle = None if retrieved is None else retrieved.bundle
        statuses = (
            {} if bundle is None else {item.requirement_id: item.status for item in bundle.keywords}
        )
        resolutions: dict[str, str] = {}
        for candidate in extraction.candidates:
            status = statuses.get(candidate.requirement_id)
            resolutions[candidate.keyword_id] = (
                status
                if candidate.status == "request" and status is not None
                else "retrieval_unavailable"
            )
        verdicts: dict[str, AuditVerdict] = {
            item.keyword_id: "not_audited" for item in extraction.candidates
        }
        audit_template: str | None = None
        audit_digests: tuple[str, ...] = ()
        if retrieved is not None:
            to_audit = [
                candidate
                for candidate in extraction.candidates
                if resolutions[candidate.keyword_id] == "matched"
                and (
                    settings.trigger == "on_vlm_mismatch"
                    or not covering_edit_ids(
                        plan, candidate.requirement_id, ALWAYS_REFERENCE_OPERATIONS
                    )
                )
            ]
            if to_audit:
                for candidate in to_audit:
                    verdicts[candidate.keyword_id] = "unsupported"
                items, _missing = audit_items(
                    retrieved.bundle,
                    retrieved.blobs,
                    [(candidate, candidate.requirement_id) for candidate in to_audit],
                )
                anchor = self._source_attachment(source) if items else None
                if items and anchor is not None and not cancelled():
                    run = run_reference_audit(
                        self._judge,
                        source=anchor,
                        items=items,
                        max_references_per_call=settings.max_audit_reference_images,
                        max_extra_calls=request.policy.max_extra_vlm_calls,
                        owner_run_id=f"{request.request_id}.auto-reference-audit"[:256],
                        remaining_seconds=lambda: 0.0 if cancelled() else 1.0,
                    )
                    for keyword_id, verdict in run.verdicts.items():
                        verdicts[keyword_id] = verdict  # type: ignore[assignment]
                    if run.calls:
                        audit_template = run.template_sha256
                        audit_digests = run.response_sha256s
        planned = tuple(
            PlannedKeyword(
                candidate=candidate,
                resolution=resolutions[candidate.keyword_id],
                audit_verdict=verdicts[candidate.keyword_id],
            )
            for candidate in extraction.candidates
        )
        outcomes = decide_keywords(planned, plan=plan, trigger=settings.trigger, bundle=bundle)
        evidence = AutoReferenceEvidence(
            schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
            trigger=settings.trigger,
            ledger_sha256=ledger.sha256,
            destination="local",
            bundle_id=None if bundle is None else bundle.bundle_id,
            bundle_sha256=None if bundle is None else bundle.bundle_sha256,
            threshold_set_digest=None if bundle is None else bundle.threshold_set_digest,
            request_sha256=None if bundle is None else bundle.request_sha256,
            keywords=outcomes,
            excluded=extraction.excluded,
            retrieval_failure=failure,
            audit_template_sha256=audit_template,
            audit_calls=len(audit_digests),
            audit_response_sha256s=audit_digests,
            cap_reasons=cap_reasons_for(outcomes, retrieval_failure=failure),
        )
        if retrieved is None:
            return AutoReferenceStageResult(evidence=evidence)
        media = {
            entry.blob.blob_id: entry.blob.media_type
            for keyword in retrieved.bundle.keywords
            for entry in keyword.entries
        }
        return AutoReferenceStageResult(
            evidence=evidence,
            bundle_bytes=retrieved.bundle_bytes,
            blobs=MappingProxyType(
                {blob_id: (media[blob_id], data) for blob_id, data in retrieved.blobs.items()}
            ),
        )

    def _retrieve(
        self,
        request: CorrectionRequest,
        ledger: RequirementLedger,
        requested: tuple[KeywordCandidate, ...],
        cancelled: Callable[[], bool],
    ) -> tuple[RetrievedBundle | None, str | None]:
        bundle_request = AutoBundleRequest(
            request_version="auto-bundle-request-v1",
            job_id=request.request_id,
            ledger_sha256=ledger.sha256,
            destination="local",
            keywords=tuple(
                AutoBundleKeyword(
                    requirement_id=item.requirement_id,
                    requirement_kind="entity",
                    polarity="positive",
                    query=item.query,
                    facets=(),
                )
                for item in requested
            ),
        )
        try:
            client = self._client_factory()
        except Exception:
            return None, _CLIENT_SETUP_FAILED
        try:
            return client.retrieve(bundle_request, now=self._clock(), cancelled=cancelled), None
        except AutoReferenceClientError as error:
            return None, error.code
        except Exception:
            return None, _RETRIEVAL_FAILED

    def _source_attachment(self, source: LocalImageAttachment) -> InlineImageAttachment | None:
        """Read the audited source exactly as the Qwen client does; None on any doubt."""

        manifest = source.manifest
        try:
            path = resolve_project_path(
                self._root, source.path, approved_directories={"runs"}, require_exists=True
            )
            size = path.stat().st_size
            if size <= 0 or size > self._max_source_bytes:
                return None
            data = path.read_bytes()
            if len(data) != size or hashlib.sha256(data).hexdigest() != manifest.sha256:
                return None
            header = read_encoded_image_header(
                data, max_image_pixels=manifest.width * manifest.height
            )
            return InlineImageAttachment(
                label="SOURCE",
                image_id=manifest.image_id,
                sha256=manifest.sha256,
                media_type=header.media_type,
                width=manifest.width,
                height=manifest.height,
                data=data,
            )
        except (OSError, ValueError, ProjectPathError, QwenClientError):
            return None


def _evidence(
    settings: CorrectionReferenceSettings,
    ledger: RequirementLedger,
    *,
    keywords: tuple[()],
    excluded: tuple[()],
    failure: str,
) -> AutoReferenceEvidence:
    return AutoReferenceEvidence(
        schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
        trigger=settings.trigger,
        ledger_sha256=ledger.sha256,
        destination="local",
        keywords=keywords,
        excluded=excluded,
        retrieval_failure=failure,
        audit_calls=0,
        cap_reasons=cap_reasons_for((), retrieval_failure=failure),
    )


__all__ = [
    "EXPLICIT_REFERENCES_PRESENT",
    "NEGATION_SCOPE_UNPROVEN",
    "AutoReferenceStage",
    "AutoReferenceStageResult",
]
