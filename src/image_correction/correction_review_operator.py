"""In-process human-review bridge for a real durable correction plan.

Two trusted operator actions live here:

- ``register_human_reviewed_plan`` turns one reviewed durable plan into one exact
  route authorization. A plan planned by live Qwen keeps its original receipt path.
  A plan imported into a reviewed child job is accepted only with its durable,
  re-verified fork lineage, and only that path may forward rights-reviewed schema
  0.6 references to the editor and verifier (never to the observation audit).
- ``fork_reviewed_child`` creates such a child job: it re-verifies the parent's
  durable evidence, binds the child request, route and reference rights, and imports
  the reviewed plan through the runtime's create-only state transitions.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal, Self, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictInt,
    model_validator,
)

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    KnowledgeApplicability,
    RegionKind,
    RegionSelection,
)
from image_correction.audit_receipt import (
    AUDIT_EVIDENCE_SOURCES,
    STAGE_PLACEMENT,
    AuditExecutionReceiptV2,
    AuditReceiptError,
    AuditReceiptView,
    ConfiguredAuditIdentity,
    audit_receipt_view,
    bind_audit_receipt,
    configured_audit_identity,
    parse_audit_receipt,
    planner_evidence_source,
    stored_reply_locator,
    verify_audit_receipt,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.auto_reference_artifacts import (
    StoredReplyError,
    stored_replies,
    verify_placement_pictures,
    verify_stored_replies,
)
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    run_reviewed_second_reader,
)
from image_correction.automatic_placement import (
    AutomaticPlacementError,
    active_placement_route,
    protected_mask_pngs,
    replan_artifacts,
    replan_bundle_artifact,
)
from image_correction.automatic_review import (
    AUTOMATIC_AUTHORIZATION_REFUSED,
    AUTOMATIC_PLACEMENT_UNAVAILABLE,
    AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE,
    AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED,
    AUTOMATIC_RELATION_UNAVAILABLE,
    AUTOMATIC_REVIEWED_FORK_UNAVAILABLE,
    AUTOMATIC_REVIEWER_ID,
    AUTOMATIC_SAM_NO_CANDIDATES,
    AUTOMATIC_SAM_REVIEW_REQUIRED,
    AUTOMATIC_SAM_SELECTION_AMBIGUOUS,
    AutomaticAuthorizationResult,
    AutomaticRefusal,
    automatic_grant_expiry,
    is_reserved_reviewer_id,
)
from image_correction.config import (
    ResolvedRuntimeSettings,
    SegmentationSettings,
    SupportPreviewSettings,
)
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    CountRemovalTieBreakPolicy,
    ReferenceBundleIdentity,
    RegistryId,
    Sha256Digest,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_gate import (
    CorrectionReviewBundle,
    PreEditorOutcome,
    PreEditorStatus,
    restore_stored_count_authority,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStoreError,
    DurableCorrectionJob,
    stored_request_digest,
)
from image_correction.correction_pipeline import SupportStatus
from image_correction.correction_production import (
    CorrectionProductionComposition,
    _load_route_capabilities,
    job_route_chain,
)
from image_correction.correction_runtime import (
    CorrectionRequestAssets,
    CorrectionRuntimeError,
    DurableCorrectionRuntime,
    correction_request_sha256,
)
from image_correction.count_reading_carrier import carrier_from_ledger
from image_correction.count_removal import (
    CountRemovalError,
    CountRemovalTask,
    CountSelectionOutcome,
    bind_selection,
    check_removals_distinct,
    removal_task,
)
from image_correction.count_source import (
    CROSS_CHECK_COUNTERS,
    SAM_CROSS_CHECK,
    CountSourceRecord,
    plan_relative_targets,
    relative_count_method,
    run_count_sources,
    stored_records,
)
from image_correction.count_source_counter import (
    SourceCounter,
    SourceImage,
    run_counter_sources,
    sam_concept_client,
    source_concept_basis,
)
from image_correction.deterministic_composite import (
    CANDIDATE_ROUTE_UNSUPPORTED,
    EDITOR_PLACED_ROUTE_MASK_BOUND,
    PreservationStrategyName,
    RouteFacts,
    first_eligible_route_index,
)
from image_correction.editor_contracts import EditorCapabilities, MaskTransport
from image_correction.editor_projection import editor_text_plan
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.global_edits import plan_has_global_removal
from image_correction.image_headers import read_encoded_image_header, require_single_frame_image
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.language_fields import CountReading
from image_correction.masking import combine_masks, intersect_masks, validate_mask_png
from image_correction.observation_audit import ObservationAuditError, bound_attested_violations
from image_correction.reader_judges import bound_reader_request_policy
from image_correction.reference_bundles import FrozenReferenceBundle
from image_correction.reference_bundles import _digest as reference_bundle_digest
from image_correction.reference_pipeline import BoundReferenceContext, ReferencePipelineError
from image_correction.region_replan import RegionCheckError, RegionVerdict, hint_box_percent
from image_correction.region_scope import edit_has_support_in_mask
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    LEDGER_CONTRACT_VERSION,
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptEvidence,
    RequirementLedger,
)
from image_correction.requirement_reconciliation import (
    ObservationReconciliation,
    reconcile_audit_plan,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    runtime_config_sha256,
)
from image_correction.reviewed_ledger import (
    ReviewedAuthority,
    ReviewedLedgerError,
    ReviewedLedgerProposal,
    construct_reviewed_ledger,
    relation_reader_authority,
    request_prompt_envelopes,
    require_affirmative_relation_group,
    require_qwen_failure_proof,
    require_reviewed_negative_operations,
    reviewed_child_matches,
)
from image_correction.reviewed_placement import placement_replies_bound
from image_correction.reviewed_plan_lineage import (
    LEDGER_LINEAGE_MEDIA_TYPE,
    LINEAGE_MEDIA_TYPE,
    PLACEMENT_LINEAGE_MEDIA_TYPE,
    LineageChild,
    LineageParent,
    LineageReference,
    ReviewedLedgerLineage,
    ReviewedPlanLineage,
    ReviewedPlanSource,
    decode_lineage,
    encode_lineage,
    lineage_sha256,
    reviewed_authority_from_lineage,
    semantic_content_sha256,
)
from image_correction.safe_artifact_io import read_at_most
from image_correction.sam3_contracts import SamCandidate, SamProvenance
from image_correction.sam_count_route import SamConceptRecord, concepts_for
from image_correction.support_assembly import (
    CandidateApproval,
    ReferenceImageEvidence,
    SamSupportExecutor,
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    _effective_region_ids,
    _preflight,
    _resolve_regions,
    _source_payload,
    assemble_correction_pipeline_input,
    policy_sha256,
    relation_exclusion_masks,
    relation_geometry,
    relation_selection_preflight,
)
from image_correction.support_preview import (
    PREVIEW_MEDIA_TYPE,
    CountSelectionApproval,
    FrozenSupportPreview,
    PluralCandidateApproval,
    PreviewModel,
    RelationEnvelopeApproval,
    RelationEnvelopeSelection,
    SupportPreviewError,
    _validated_candidate_masks,
    canonical_json,
    create_support_preview,
    load_stored_preview,
    relation_review_overlay,
    validate_frozen_preview,
)
from image_correction.visual_composition import ReviewedVisualContext
from image_correction.vlm_provider_ids import same_stored_identity
from image_correction.vlm_selection import configured_planner_identity, is_configured_planner_model

# Safety-bound: the only project-local roots an operator file may name for reviewed
# reference bytes (Sprint 4 fixtures under outputs/, run-owned copies under runs/).
# Trust never comes from the path: the bytes must match the frozen rights hash.
_REFERENCE_IMAGE_DIRECTORIES = frozenset({"outputs", "runs"})
# Safety-bound: operator packets and reviewed reference bundles live in run evidence.
_PACKET_DIRECTORIES = frozenset({"runs"})
# Protocol-bound: the runtime's reason when a parent's own planning stopped for review.
_PARENT_NEEDS_REVIEW_REASON = "planning_requires_review"
_PLACEMENT_OPERATOR_KEY = object()
# Safety-bound: only ``register_automatic_plan`` holds this key, so no caller-supplied
# review can claim the automatic reviewer identity or pick a route outside the cursor.
_AUTOMATIC_OPERATOR_KEY = object()


class SupportPreviewRequestFile(PreviewModel):
    schema_version: Literal["correction-support-preview-request-v1"]
    job_id: RegistryId
    actor_id: RegistryId
    expected_job_etag: Sha256Digest
    expected_bundle_sha256: Sha256Digest


def parse_support_preview_request(payload: bytes, *, max_bytes: int) -> SupportPreviewRequestFile:
    if not payload or len(payload) > max_bytes:
        raise OperatorReviewError("support preview packet exceeds the configured bound")
    return validate_json_bounded(
        SupportPreviewRequestFile,
        canonical_json(_strict_json(payload)),
        strict=True,
        max_depth=MAX_STORED_JSON_DEPTH,
    )


def _preview_sam_provenance(
    segmentation: SegmentationSettings, settings: SupportPreviewSettings
) -> SamProvenance:
    from .reviewed_placement import _configured_sam_provenance

    if segmentation.deployment_mode == "external":
        expected = settings.expected_external_sam_provenance
    else:
        if settings.expected_external_sam_provenance is not None:
            raise SupportPreviewError("support_preview_invalid")
        expected = _configured_sam_provenance(segmentation)
    if expected is None:
        raise SupportPreviewError("sam_provenance_unavailable")
    return expected


def _relative_count_sources(
    composition: CorrectionProductionComposition,
    job: Any,
    *,
    plan: AuditPlan,
    plan_sha256: str,
    source_sha256: str,
    source_image_id: str,
    source_bytes: bytes,
    width: int,
    height: int,
    routes: tuple[str, ...],
    sam_executor: SamSupportExecutor,
    deadline_monotonic: float,
    source_counter: SourceCounter | None = None,
    source_image: SourceImage | None = None,
    allow_cloud: bool = False,
    original_prompt_sha256: str | None = None,
    tags: tuple[str, ...],
    readings: Mapping[str, CountReading],
) -> tuple[CountSourceRecord, ...]:
    """Decisions 304, 317(3) method B: the source count of each relative COUNT.

    ``readings`` are the ledger's carried checked counts: a COUNT is relative when its reading
    states a change, never from the words of its text.

    ``tags`` are the planner's language tags of the claim (the ledger's carried tags, never read
    from text): the SAM counter asks SAM only the English concept of the claim, by the conversion
    the ``sam`` route uses (``concepts_for``; verbatim for exactly English, else one counted model
    call), and a claim with no accepted concept is a ``concept_refused`` record (G2i, G2j).

    The configured counter reads it: SAM (one batched request), or the vlm, claude, gemini or
    openai counter (one single-image call per target, ``count_source_counter``; the gemini and
    openai counters are admitted under the job's original prompt digest). An earlier grant of
    this job holds the records the key reuse may answer from (decision 305.3); an unreadable
    earlier grant offers none, so the counter is asked again. A counter that is not composed
    records nothing (the form stays unverifiable).

    ``deadline_monotonic`` is the job deadline as the mint fixed it at its start: the time the
    support preview and the count selection took is spent, never given back to the counter.
    """

    targets = plan_relative_targets(plan, readings)
    if not targets:
        return ()
    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings) or resolved.settings.correction is None:
        raise OperatorReviewError("automatic authorization configuration is unavailable")
    settings = resolved.settings
    correction = resolved.settings.correction
    count_block = settings.count_verification
    method = relative_count_method(count_block)
    store = composition.runtime.store
    prior = _prior_count_sources(store, job.job_id, routes)
    if method != SAM_CROSS_CHECK:
        if (
            source_counter is None
            or source_image is None
            or CROSS_CHECK_COUNTERS.get(method) != source_counter.identity.kind
        ):
            return ()
        return run_counter_sources(
            source_counter,
            targets=targets,
            job_id=job.job_id,
            source=source_image,
            allow_cloud=allow_cloud,
            deadline_monotonic=deadline_monotonic,
            prior=prior,
            original_prompt_sha256=original_prompt_sha256,
        )
    sam_counter = None if count_block is None else count_block.sam
    if sam_counter is None:
        # Unreachable: method B with the SAM source counter requires the sam block (R-256).
        raise OperatorReviewError("count_verification.sam is not configured")
    basis = source_concept_basis(settings)
    if basis is None or sam_counter.concept_timeout_seconds is None:
        # No identifiable translator: nothing is asked, the form stays unverifiable.
        return ()
    claim = basis.languages(tags)
    concept_owner = (
        "count-source-concept."
        + hashlib.sha256(f"{job.job_id}\0{plan_sha256}".encode()).hexdigest()[:40]
    )
    concept_timeout = float(sam_counter.concept_timeout_seconds)
    translator = str(basis.translator_sha256)

    def translator_client() -> Any:
        # Built on entry, so a translator that cannot start fails its concepts (never the grant).
        return sam_concept_client(resolved)()

    def convert(
        keys: Iterable[tuple[str, frozenset[str]]],
    ) -> Mapping[tuple[str, frozenset[str]], SamConceptRecord]:
        return concepts_for(
            keys,
            job_id=job.job_id,
            concept_client=translator_client,
            vlm_identity_sha256=translator,
            owner_run_id=concept_owner,
            timeout_seconds=concept_timeout,
            verbatim_languages=frozenset(sam_counter.verbatim_languages),
            allow_cloud=allow_cloud,
            original_prompt_sha256=original_prompt_sha256,
            deadline_monotonic=deadline_monotonic,
        )

    try:
        expected: SamProvenance | None = _preview_sam_provenance(
            settings.require_segmentation(), correction.support_preview
        )
    except ValueError:
        # Recorded as ``sam_unavailable``: the form stays unverifiable, the job runs.
        expected = None
    return run_count_sources(
        targets=targets,
        job_id=job.job_id,
        request_digest=hashlib.sha256(f"{job.job_id}\0{plan_sha256}".encode()).hexdigest(),
        source_image_id=source_image_id,
        source_sha256=source_sha256,
        source_bytes=source_bytes,
        width=width,
        height=height,
        expected_provenance=expected,
        executor=sam_executor,
        # R-256: the SAM counter's own cap (cap+1 sentinel, at most 127) and deadline.
        max_plural_candidates=sam_counter.max_count,
        timeout_seconds=sam_counter.timeout_seconds,
        deadline_monotonic=deadline_monotonic,
        languages=claim,
        basis=basis,
        convert=convert,
        prior=prior,
    )


def _prior_count_sources(
    store: Any, job_id: str, routes: tuple[str, ...]
) -> list[CountSourceRecord]:
    """The count records of this job's earlier grants (unreadable grants offer none)."""

    prior: list[CountSourceRecord] = []
    for service_id in routes:
        try:
            granted = store.authorization_for_job_route(job_id, service_id)
            if granted is None:
                continue
            raw = loads_bounded(
                store.read_artifact(granted.payload_artifact_id), max_depth=MAX_STORED_JSON_DEPTH
            )
            records = stored_records(raw["support_request"].get("evidence"))
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError):
            continue
        prior.extend(records or ())
    return prior


def preview_reviewed_support(
    composition: CorrectionProductionComposition,
    packet: SupportPreviewRequestFile,
    *,
    evaluated_at: datetime,
    sam_executor: SamSupportExecutor,
    report_path: bool = True,
) -> dict[str, object]:
    """Preview a durable reviewable plan without changing its ETag or granting authority.

    ``report_path`` adds the project-relative artifact path for the operator file; the
    automatic mint reads the artifact by id and does not need it.
    """
    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings) or resolved.settings.correction is None:
        raise OperatorReviewError("support preview configuration is unavailable")
    correction = resolved.settings.correction
    job = composition.runtime.store.get_job(packet.job_id)
    if evaluated_at.tzinfo is None or (
        job is None
        or job.actor_id != packet.actor_id
        or job.etag != packet.expected_job_etag
        or job.state
        not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }
        or job.cancel_requested
        or job.deadline_at <= evaluated_at
    ):
        raise OperatorReviewError("job is not at the preview state and ETag")
    assets = composition.runtime.load_request_assets(
        packet.job_id, cloud_editor=False, evaluated_at=evaluated_at
    )
    request = assets.references.correction_request
    context = _reference_context(request, assets.references)
    _, bundle = _durable_review_bundle(
        composition, packet.job_id, packet.expected_bundle_sha256, context
    )
    composition.registry.resolve_review_bundle(
        packet.job_id,
        actor_id=packet.actor_id,
        expected_bundle_sha256=packet.expected_bundle_sha256,
        audit_context=context,
    )
    if (
        bundle.source_sha256 != request.source_sha256
        or bundle.policy_sha256 != policy_sha256(request.policy)
        or bundle.source_image_id != request.source_image_id
        or bundle.original_prompt_sha256
        != hashlib.sha256(request.original_prompt.encode()).hexdigest()
    ):
        raise OperatorReviewError("support preview plan differs from durable request")
    lineage_record = _lineage_record(composition, packet.job_id)
    audit_identity = _configured_audit(resolved)
    source = _plan_source(resolved, audit_identity.evidence_source)
    provider: str = audit_identity.provider_id
    model = audit_identity.model_id
    if lineage_record is not None:
        lineage = decode_lineage(
            composition.runtime.store.read_artifact(lineage_record.artifact_id)
        )
        source = lineage.evidence_source
        provider, model = lineage.planner_provider_id, lineage.planner_model_id
    config_digest = runtime_config_sha256(resolved)
    replay = ReviewedPlanReplay(
        plan=bundle.audit_plan,
        provenance=ReviewedPlanProvenance(
            replay_id="preview-" + bundle.audit_plan_sha256[:24],
            plan_id="plan-" + bundle.audit_plan_sha256[:24],
            evidence_source=source,
            planner_provider_id=provider,
            planner_model_id=model,
            prompt_revision="V06",
            prompt_sha256=bundle.original_prompt_sha256,
            source_sha256=bundle.source_sha256,
            config_sha256=config_digest,
            plan_sha256=bundle.audit_plan_sha256,
            reviewed=True,
            frozen=True,
            reviewed_by=packet.actor_id,
        ),
    )
    import time

    support = SupportAssemblyRequest(
        job_id=packet.job_id,
        source_image_id=request.source_image_id,
        source_bytes=assets.source_bytes,
        reviewed_plan=replay,
        capabilities=None,
        policy=request.policy,
        evidence=None,
        expected_sam_provenance=_preview_sam_provenance(
            resolved.settings.require_segmentation(), correction.support_preview
        )
        if any(region.kind is RegionKind.EXISTING for region in replay.plan.regions)
        else None,
        max_image_pixels=correction.service.max_image_pixels,
        sam_timeout_seconds=correction.service.support_timeout_seconds,
        sam_max_candidates=correction.service.sam_max_candidates,
        deadline_monotonic=time.monotonic()
        + min(
            correction.service.support_timeout_seconds,
            (job.deadline_at - evaluated_at).total_seconds(),
        ),
        support_preview_settings=correction.support_preview,
        object_fit_settings=correction.object_fit,
    )
    store = composition.runtime.store
    existing = [
        r
        for r in store.artifacts_for_job(packet.job_id)
        if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
    ]
    if existing:
        if len(existing) != 1:
            raise OperatorReviewError("support preview is ambiguous")
        record = existing[0]
        payload = store.read_artifact(record.artifact_id)
        validate_frozen_preview(payload, support, max_bytes=correction.service.max_metadata_bytes)
        created = False
    else:
        payload = create_support_preview(
            support,
            sam_executor,
            max_bytes=correction.service.max_metadata_bytes,
            cancel_requested=lambda: bool(
                (current := store.get_job(packet.job_id)) is None
                or current.etag != packet.expected_job_etag
                or current.cancel_requested
            ),
        )
        current = store.get_job(packet.job_id)
        if current is None or current.etag != packet.expected_job_etag or current.cancel_requested:
            raise OperatorReviewError("support preview job changed")
        record, created = store.add_artifact(
            packet.job_id, CorrectionArtifactKind.SUPPORT_PREVIEW, PREVIEW_MEDIA_TYPE, payload
        )
    result: dict[str, object] = {
        "status": "previewed",
        "job_id": packet.job_id,
        "created": created,
        "preview_artifact_id": record.artifact_id,
        "preview_sha256": record.sha256,
    }
    if report_path:
        result["preview_path"] = (
            store.artifact_path(record.artifact_id)
            .relative_to(resolved.project_paths.root)
            .as_posix()
        )
    result["editor_invoked"] = False
    return result


def check_plan_region(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    sam_executor: SamSupportExecutor,
    plan: AuditPlan,
    job_id: str,
    deadline_monotonic: float | None,
) -> RegionVerdict | None:
    """B4b: SAM-preview one in-memory plan and ask whether any edit meets the user's mask.

    Planning-gate seam of the region re-plan. Nothing is stored and nothing is granted: the
    result is a verdict for the gate's trigger, while execution (support assembly) stays the
    authority. ``None`` means the job has no user mask. The mask is re-verified against the
    request digest on every call (``load_request_assets``) and its digest is returned so the
    gate can refuse a mask that changed between attempts. Any SAM, binding or geometry failure
    raises ``RegionCheckError``: a plan that cannot be checked is never "in region".
    """

    correction = resolved.settings.correction
    if correction is None:
        raise RegionCheckError("mask_unavailable")
    store = runtime.store
    job = store.get_job(job_id)
    if job is None:
        raise RegionCheckError("mask_unavailable")
    try:
        assets = runtime.load_request_assets(
            job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
    except CorrectionRuntimeError:
        raise RegionCheckError("mask_unavailable") from None
    user_mask = assets.user_mask
    if user_mask is None:
        return None
    request = assets.references.correction_request
    plan_sha256 = canonical_plan_sha256(plan)
    try:
        audit_identity = _configured_audit(resolved)
        replay = ReviewedPlanReplay(
            plan=plan,
            provenance=ReviewedPlanProvenance(
                replay_id="region-" + plan_sha256[:24],
                plan_id="plan-" + plan_sha256[:24],
                evidence_source=_plan_source(resolved, audit_identity.evidence_source),
                planner_provider_id=audit_identity.provider_id,
                planner_model_id=audit_identity.model_id,
                prompt_revision="V06",
                prompt_sha256=hashlib.sha256(request.original_prompt.encode()).hexdigest(),
                source_sha256=request.source_sha256,
                config_sha256=runtime_config_sha256(resolved),
                plan_sha256=plan_sha256,
                reviewed=True,
                frozen=True,
                reviewed_by=job.actor_id,
            ),
        )
        support = SupportAssemblyRequest(
            job_id=job_id,
            source_image_id=request.source_image_id,
            source_bytes=assets.source_bytes,
            reviewed_plan=replay,
            capabilities=None,
            policy=request.policy,
            evidence=None,
            expected_sam_provenance=_preview_sam_provenance(
                resolved.settings.require_segmentation(), correction.support_preview
            ),
            max_image_pixels=correction.service.max_image_pixels,
            sam_timeout_seconds=correction.service.support_timeout_seconds,
            sam_max_candidates=correction.service.sam_max_candidates,
            deadline_monotonic=min(
                float("inf") if deadline_monotonic is None else deadline_monotonic,
                time.monotonic() + correction.service.support_timeout_seconds,
            ),
            support_preview_settings=correction.support_preview,
            object_fit_settings=correction.object_fit,
        )
        payload = create_support_preview(
            support,
            sam_executor,
            max_bytes=correction.service.max_metadata_bytes,
            cancel_requested=lambda: bool(
                (current := store.get_job(job_id)) is None or current.cancel_requested
            ),
        )
        return region_verdict_from_preview(payload, support, plan, user_mask)
    except SupportPreviewError:
        raise RegionCheckError("sam_preview_failed") from None
    except (ValueError, TypeError, KeyError):
        raise RegionCheckError("sam_preview_failed") from None


def region_verdict_from_preview(
    payload: bytes, support: SupportAssemblyRequest, plan: AuditPlan, user_mask: bytes
) -> RegionVerdict:
    """The pixel test of the gate re-plan: does any edit's SAM support meet the user's mask?

    ``payload`` is the SAM preview of ``plan`` under ``support``. An edit counts only when every
    region it uses has SAM candidates and their union shares at least one pixel with the mask.
    """

    preview = validate_json_bounded(
        FrozenSupportPreview, payload, strict=True, max_depth=MAX_STORED_JSON_DEPTH
    )
    size = _source_payload(support).descriptor.size
    width, height = size.width, size.height
    if preview.response is None:
        raise RegionCheckError("sam_preview_failed")
    unions: dict[str, bytes] = {}
    for entry in preview.regions:
        masks = _validated_candidate_masks(preview.response, entry.region_id, support)
        if masks:
            unions[entry.region_id] = combine_masks(masks, width=width, height=height).png
    in_region = False
    for edit in plan.edits:
        region_ids = _effective_region_ids(plan.model_copy(update={"edits": (edit,)}))
        if (
            region_ids
            and all(region_id in unions for region_id in region_ids)
            and edit_has_support_in_mask(
                [unions[region_id] for region_id in region_ids],
                user_mask,
                width=width,
                height=height,
            )
        ):
            in_region = True
            break
    validated_mask = validate_mask_png(user_mask, width=width, height=height)
    return RegionVerdict(
        in_region=in_region,
        user_mask_sha256=hashlib.sha256(user_mask).hexdigest(),
        support_mask_sha256=(
            combine_masks(tuple(unions.values()), width=width, height=height).sha256
            if unions
            else None
        ),
        sam_response_sha256=preview.sam_response_sha256,
        box_percent_xyxy=hint_box_percent(
            (
                validated_mask.box.x0,
                validated_mask.box.y0,
                validated_mask.box.x1,
                validated_mask.box.y1,
            ),
            width=width,
            height=height,
        ),
    )


class OperatorReviewError(RuntimeError):
    """The proposed review does not bind to the current durable evidence."""


class OperatorSupportRefusal(OperatorReviewError):  # noqa: N818 - keeps the review-error family
    """Support assembly refused the reviewed plan; carries the precise status and reason."""

    def __init__(self, status: SupportStatus, reason: str) -> None:
        super().__init__(f"reviewed support is not executable: {reason}")
        self.status = status
        self.reason = reason


class _OperatorFileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class _CandidateDecisionFile(_OperatorFileModel):
    candidate_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    sam_response_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _SupportDecisionFile(_OperatorFileModel):
    evidence_id: str = Field(min_length=1, max_length=128)
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_image_id: str = Field(min_length=1, max_length=128)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_by: str = Field(min_length=1, max_length=128)
    reviewed: StrictBool
    frozen: StrictBool
    accepted_candidates: dict[str, _CandidateDecisionFile]
    approved_placement_region_ids: tuple[str, ...]
    approved_global_region_ids: tuple[str, ...]
    protected_masks: tuple[str, ...]
    protected_evidence_complete: StrictBool
    plural_candidates: dict[str, PluralCandidateApproval] = Field(default_factory=dict)
    preview_artifact_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
    )
    preview_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # v4 only. Protocol-bound parser ceiling; assembly allows one group (decision 148)
    # and refuses more with its own reason code.
    relation_envelopes: tuple[RelationEnvelopeApproval, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def require_plural_region_ownership(self) -> Self:
        if any(key != value.region_id for key, value in self.plural_candidates.items()):
            raise ValueError("plural approval region binding is invalid")
        if any(item.second_reader_ledger_sha256 is not None for item in self.relation_envelopes):
            # The verdict is the application's own record, never a person's claim.
            raise ValueError("a relation approval cannot carry a second reader verdict")
        return self


class _ReferenceImageFile(_OperatorFileModel):
    reference_asset_id: str = Field(min_length=1, max_length=128)
    image_id: str = Field(min_length=1, max_length=128)
    # A project-relative locator: containment is checked by ``ProjectPaths``, never by a width.
    path: str = Field(min_length=1)


@dataclass(frozen=True, slots=True)
class ReviewedReferenceImage:
    """A project-local locator for one reviewed reference; never trusted by itself."""

    reference_asset_id: str
    image_id: str
    path: str


class OperatorReviewDecisionFile(_OperatorFileModel):
    """Strict local review document; it grants no authority without durable rechecks.

    Version 2 adds ``reference_images``: locators for the rights-reviewed reference
    bytes of a reviewed child job. Version 3 adds frozen-preview plural approvals.
    Version 4 adds ``support_evidence.relation_envelopes`` (N055 relation
    certificates) and requires at least one. Earlier files keep their exact meaning
    and refuse the newer field, even when it is empty.
    """

    schema_version: str = Field(pattern=r"^correction-operator-review-v[1234]$")
    reviewed_plan_confirmed: StrictBool
    support_scope_confirmed: StrictBool
    rights_confirmed: StrictBool
    job_id: str = Field(min_length=1, max_length=128)
    actor_id: str = Field(min_length=1, max_length=128)
    reviewer_id: str = Field(min_length=1, max_length=128)
    expected_job_etag: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_bundle_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    service_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    reviewed_at: datetime
    support_evidence: _SupportDecisionFile
    expected_sam_provenance: SamProvenance | None
    editor_seed: StrictInt | None = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)
    reference_images: tuple[_ReferenceImageFile, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def require_versioned_reference_images(self) -> Self:
        if self.schema_version not in {
            "correction-operator-review-v3",
            "correction-operator-review-v4",
        } and (
            {"plural_candidates", "preview_artifact_id", "preview_sha256"}
            & self.support_evidence.model_fields_set
        ):
            raise ValueError("plural candidate approval requires v3 operator review schema")
        if self.schema_version != "correction-operator-review-v4":
            if "relation_envelopes" in self.support_evidence.model_fields_set:
                raise ValueError("relation envelope approval requires the v4 review schema")
        elif not self.support_evidence.relation_envelopes:
            raise ValueError("a v4 review must carry a relation envelope decision")
        if (
            self.schema_version == "correction-operator-review-v1"
            and "reference_images" in self.model_fields_set
        ):
            raise ValueError("reference images require the v2 operator review schema")
        return self

    def to_human_decision(self) -> HumanPlanReview:
        if not (
            self.reviewed_plan_confirmed and self.support_scope_confirmed and self.rights_confirmed
        ):
            raise OperatorReviewError("operator has not confirmed the complete review scope")
        evidence = _support_evidence_from_file(self.support_evidence)
        return HumanPlanReview(
            job_id=self.job_id,
            actor_id=self.actor_id,
            reviewer_id=self.reviewer_id,
            expected_job_etag=self.expected_job_etag,
            expected_bundle_sha256=self.expected_bundle_sha256,
            approved_plan_sha256=self.approved_plan_sha256,
            authorization_id=self.authorization_id,
            idempotency_key=self.idempotency_key,
            service_id=self.service_id,
            capability_id=self.capability_id,
            reviewed_at=self.reviewed_at,
            support_evidence=evidence,
            expected_sam_provenance=self.expected_sam_provenance,
            editor_seed=self.editor_seed,
            reference_images=tuple(
                ReviewedReferenceImage(
                    reference_asset_id=item.reference_asset_id,
                    image_id=item.image_id,
                    path=item.path,
                )
                for item in self.reference_images
            ),
        )


def _stored_reviewed_authority(
    composition: CorrectionProductionComposition, job_id: str
) -> ReviewedAuthority | None:
    """The authority a stored reviewed child recorded; None for a job with no ledger review."""

    record = _lineage_record(composition, job_id)
    if record is None:
        return None
    lineage = decode_lineage(composition.runtime.store.read_artifact(record.artifact_id))
    return reviewed_authority_from_lineage(lineage.ledger_review)


def _live_reader_stamp(
    composition: CorrectionProductionComposition,
    planner: object,
    bundle: CorrectionReviewBundle,
    request: CorrectionRequest | CorrectionRequestV06,
    stored: ReviewedAuthority | None,
    *,
    job_id: str,
    second_reader: NegationJudgeCallable | None,
) -> str | None:
    """The ledger digest the configured second reader affirmed for a planner-made ledger.

    A reviewed child already carries its lineage's authority, so no call is made for it. For a
    planner-made ledger the profile's reader (``reviewed_second_reader``) is asked once; a
    reader that is configured but missing or does not affirm every wanted requirement refuses
    (``require_reviewed_second_reader``), and a profile with no reader returns None (the gate
    then keeps every segment removal-only).
    """

    if stored is not None:
        return None
    try:
        original, _ = request_prompt_envelopes(request)
    except ValueError as error:
        raise OperatorReviewError("relation envelope refused: prompt evidence invalid") from error
    affirmed = require_reviewed_second_reader(
        planner,
        bundle.ledger,
        request_text=original.raw_content,
        parent_job_id=job_id,
        second_reader=second_reader if second_reader is not None else composition.second_reader,
        request_allow_cloud=request.policy.allow_cloud is True,
    )
    return bundle.ledger.sha256 if affirmed else None


def _require_affirmative_relation_groups(
    bundle: CorrectionReviewBundle,
    request: CorrectionRequest | CorrectionRequestV06,
    planner: object,
    selections: tuple[RelationEnvelopeSelection, ...],
    authority: ReviewedAuthority | None,
) -> None:
    """Repeat the mechanical negative gates at this authority boundary (N055 gate 2)."""
    from image_correction.config import RequirementPlannerSettings

    if not selections:
        return
    if not isinstance(planner, RequirementPlannerSettings) or not planner.enabled:
        raise OperatorReviewError("relation negative-scope settings are unavailable")
    try:
        original, _ = request_prompt_envelopes(request)
        for selection in selections:
            require_affirmative_relation_group(
                bundle.ledger,
                bundle.audit_plan,
                selection.group_requirement_ids(),
                original=original,
                settings=planner,
                authority=authority,
            )
    except ReviewedLedgerError as error:
        raise OperatorReviewError(f"relation envelope refused: {error}") from error
    except ValueError as error:
        # Stored prompt evidence that no longer verifies is a refusal, not a crash.
        raise OperatorReviewError("relation envelope refused: prompt evidence invalid") from error


def _support_evidence_from_file(support: _SupportDecisionFile) -> SupportAssemblyEvidence:
    if support.protected_masks:
        raise OperatorReviewError(
            "protected masks require an independently verified operator integration"
        )
    return SupportAssemblyEvidence(
        evidence_id=support.evidence_id,
        plan_sha256=support.plan_sha256,
        source_image_id=support.source_image_id,
        source_sha256=support.source_sha256,
        config_sha256=support.config_sha256,
        policy_sha256=support.policy_sha256,
        reviewed_by=support.reviewed_by,
        reviewed=support.reviewed,
        frozen=support.frozen,
        accepted_candidates={
            key: CandidateApproval(
                candidate_id=value.candidate_id,
                sam_response_sha256=value.sam_response_sha256,
            )
            for key, value in support.accepted_candidates.items()
        },
        plural_candidates=support.plural_candidates,
        preview_artifact_id=support.preview_artifact_id,
        preview_sha256=support.preview_sha256,
        approved_placement_region_ids=frozenset(support.approved_placement_region_ids),
        approved_global_region_ids=frozenset(support.approved_global_region_ids),
        protected_masks=(),
        protected_evidence_complete=support.protected_evidence_complete,
        reference_bindings=(),
        reference_images={},
        relation_envelopes=tuple(support.relation_envelopes),
    )


class RelationProposalRefusedError(OperatorReviewError):
    """A fixed-code refusal of a relation envelope proposal; nothing was written."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"relation envelope proposal refused: {code}")


class RelationEnvelopeProposalRequestFile(PreviewModel):
    """Operator request for one non-authoritative relation hull proposal (N055 gate 6).

    ``support_evidence`` carries the operator's candidate selection in the v3 shape
    (no relation approval yet); ``selection`` names the relation group. The proposal
    only recomputes geometry from the job's frozen preview; it grants no authority.
    """

    schema_version: Literal["correction-relation-envelope-proposal-request-v1"]
    job_id: RegistryId
    actor_id: RegistryId
    expected_job_etag: Sha256Digest
    expected_bundle_sha256: Sha256Digest
    support_evidence: _SupportDecisionFile
    selection: RelationEnvelopeSelection

    @model_validator(mode="after")
    def require_unapproved_selection(self) -> Self:
        if "relation_envelopes" in self.support_evidence.model_fields_set:
            raise ValueError("a proposal request cannot carry relation approvals")
        if self.support_evidence.preview_artifact_id is None:
            raise ValueError("a relation proposal requires the frozen support preview")
        return self


def parse_relation_proposal_request(
    payload: bytes, *, max_bytes: int
) -> RelationEnvelopeProposalRequestFile:
    from .support_preview import canonical_json

    if not payload or len(payload) > max_bytes:
        raise OperatorReviewError("relation proposal packet exceeds the configured bound")
    return validate_json_bounded(
        RelationEnvelopeProposalRequestFile,
        canonical_json(_strict_json(payload)),
        strict=True,
        max_depth=MAX_STORED_JSON_DEPTH,
    )


@dataclass(frozen=True, slots=True)
class RelationEnvelopeProposal:
    """Non-authoritative review material: a JSON report and native-resolution PNGs."""

    report: dict[str, object]
    images: dict[str, bytes]


def propose_relation_envelope(
    composition: CorrectionProductionComposition,
    packet: RelationEnvelopeProposalRequestFile,
    *,
    evaluated_at: datetime,
    second_reader: NegationJudgeCallable | None = None,
) -> RelationEnvelopeProposal:
    """Recompute the hull, exclusions and overlaps from frozen evidence; no SAM call.

    Every mechanical gate that approval later repeats runs here too, so a refused
    proposal never reaches a reviewer as approvable. The job, store and ETag are not
    changed, and the report is review material only. On a planner-made ledger the negative
    gate needs the configured second reader (one call; ``second_reader`` or the
    composition's); nothing is stamped here.
    """
    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings) or resolved.settings.correction is None:
        raise OperatorReviewError("relation proposal configuration is unavailable")
    correction = resolved.settings.correction
    if correction.support_preview.relation_envelope_mode != "reviewed_hull":
        raise RelationProposalRefusedError("relation_envelope_mode_disabled")
    job = composition.runtime.store.get_job(packet.job_id)
    if evaluated_at.tzinfo is None or (
        job is None
        or job.actor_id != packet.actor_id
        or job.etag != packet.expected_job_etag
        or job.state
        not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }
        or job.cancel_requested
        or job.deadline_at <= evaluated_at
    ):
        raise OperatorReviewError("job is not at the reviewable state and ETag")
    assets = composition.runtime.load_request_assets(
        packet.job_id, cloud_editor=False, evaluated_at=evaluated_at
    )
    request = assets.references.correction_request
    context = _reference_context(request, assets.references)
    _, bundle = _durable_review_bundle(
        composition, packet.job_id, packet.expected_bundle_sha256, context
    )
    composition.registry.resolve_review_bundle(
        packet.job_id,
        actor_id=packet.actor_id,
        expected_bundle_sha256=packet.expected_bundle_sha256,
        audit_context=context,
    )
    config_digest = runtime_config_sha256(resolved)
    evidence = _support_evidence_from_file(packet.support_evidence)
    if (
        bundle.source_sha256 != request.source_sha256
        or bundle.policy_sha256 != policy_sha256(request.policy)
        or bundle.source_image_id != request.source_image_id
        or evidence.plan_sha256 != bundle.audit_plan_sha256
        or evidence.source_image_id != request.source_image_id
        or evidence.source_sha256 != bundle.source_sha256
        or evidence.config_sha256 != config_digest
        or evidence.policy_sha256 != bundle.policy_sha256
    ):
        raise OperatorReviewError("relation proposal differs from the durable request")
    settings = resolved.settings
    stored_authority = _stored_reviewed_authority(composition, packet.job_id)
    proposal_stamp = _live_reader_stamp(
        composition,
        settings.requirement_planner,
        bundle,
        request,
        stored_authority,
        job_id=packet.job_id,
        second_reader=second_reader,
    )
    _require_affirmative_relation_groups(
        bundle,
        request,
        settings.requirement_planner,
        (packet.selection,),
        relation_reader_authority(bundle.ledger, stored_authority, (proposal_stamp,)),
    )
    # Same planner identity derivation as the support preview; the replay is local
    # review data and is never stored or registered.
    audit_identity = _configured_audit(resolved)
    evidence_source = _plan_source(resolved, audit_identity.evidence_source)
    provider: str = audit_identity.provider_id
    model = audit_identity.model_id
    lineage_record = _lineage_record(composition, packet.job_id)
    if lineage_record is not None:
        lineage = decode_lineage(
            composition.runtime.store.read_artifact(lineage_record.artifact_id)
        )
        evidence_source = lineage.evidence_source
        provider, model = lineage.planner_provider_id, lineage.planner_model_id
    replay = ReviewedPlanReplay(
        plan=bundle.audit_plan,
        provenance=ReviewedPlanProvenance(
            replay_id="relation-" + bundle.audit_plan_sha256[:24],
            plan_id="plan-" + bundle.audit_plan_sha256[:24],
            evidence_source=evidence_source,
            planner_provider_id=provider,
            planner_model_id=model,
            prompt_revision="V06",
            prompt_sha256=bundle.original_prompt_sha256,
            source_sha256=bundle.source_sha256,
            config_sha256=config_digest,
            plan_sha256=bundle.audit_plan_sha256,
            reviewed=True,
            frozen=True,
            reviewed_by=evidence.reviewed_by,
        ),
    )
    support = SupportAssemblyRequest(
        job_id=packet.job_id,
        source_image_id=request.source_image_id,
        source_bytes=assets.source_bytes,
        reviewed_plan=replay,
        capabilities=None,
        policy=request.policy,
        evidence=evidence,
        expected_sam_provenance=_preview_sam_provenance(
            settings.require_segmentation(), correction.support_preview
        ),
        max_image_pixels=correction.service.max_image_pixels,
        sam_timeout_seconds=correction.service.support_timeout_seconds,
        sam_max_candidates=correction.service.sam_max_candidates,
        deadline_monotonic=None,
        support_preview_settings=correction.support_preview,
        object_fit_settings=correction.object_fit,
    )
    support = replace(
        support, frozen_support_preview=load_stored_preview(composition.runtime.store, support)
    )
    problem = relation_selection_preflight(support, packet.selection, None)
    if problem is not None:
        raise RelationProposalRefusedError(problem.reason)
    source = _source_payload(support)
    resolved_support = _resolve_regions(
        support,
        source,
        None,
        cancel_requested=lambda: False,
        monotonic=lambda: 0.0,
        min_host_contact_fraction=(
            None
            if settings.placement_planning is None
            else settings.placement_planning.min_host_contact_fraction
        ),
        host_contact_base_fraction=(
            1.0
            if settings.placement_planning is None
            else settings.placement_planning.host_contact_base_fraction
        ),
    )
    if not isinstance(resolved_support, tuple):
        raise RelationProposalRefusedError(resolved_support.reason)
    masks, response = resolved_support
    if response is None:
        raise RelationProposalRefusedError("sam_frozen_preview_missing")
    try:
        geometry = relation_geometry(
            bundle.audit_plan, packet.selection, response, masks, correction.support_preview
        )
    except SupportPreviewError as error:
        raise RelationProposalRefusedError(error.code) from None
    size = source.descriptor.size
    exclusion_masks = tuple(
        data
        for _, data in relation_exclusion_masks(
            bundle.audit_plan, packet.selection, response, masks
        )
    )
    envelope = geometry.envelope
    footprint_inside: bool | None = None
    if packet.selection.future_footprint_region_id is not None:
        footprint = masks[packet.selection.future_footprint_region_id]
        inside = intersect_masks(
            (footprint.png, envelope.png), width=size.width, height=size.height
        )
        footprint_inside = inside is not None and inside.area_pixels == footprint.area_pixels
    images: dict[str, bytes] = {
        "union.png": geometry.union.png,
        "envelope.png": envelope.png,
        "review-overlay.png": relation_review_overlay(
            assets.source_bytes, geometry, exclusion_masks
        ),
    }
    if exclusion_masks:
        exclusion_union = combine_masks(exclusion_masks, width=size.width, height=size.height)
        images["exclusions.png"] = exclusion_union.png
        overlap = intersect_masks(
            (envelope.png, exclusion_union.png), width=size.width, height=size.height
        )
        if overlap is not None:
            images["overlap.png"] = overlap.png
    # The configured cap was already enforced by ``interaction_envelope``; overlap and
    # footprint containment are the remaining proposal-time refusals, in gate order.
    reason_code: str | None = None
    if geometry.overlapping:
        reason_code = "relation_envelope_exclusion_overlap"
    elif footprint_inside is False:
        reason_code = "relation_footprint_outside_envelope"
    report: dict[str, object] = {
        "schema_version": "correction-relation-envelope-proposal-v1",
        "status": "proposed" if reason_code is None else "refused",
        "reason_code": reason_code,
        "authority": "none",
        "editor_invoked": False,
        "job_id": packet.job_id,
        "plan_sha256": bundle.audit_plan_sha256,
        "config_sha256": config_digest,
        "policy_sha256": bundle.policy_sha256,
        "source_sha256": bundle.source_sha256,
        "preview_artifact_id": evidence.preview_artifact_id,
        "preview_sha256": evidence.preview_sha256,
        "canvas": {"width": size.width, "height": size.height},
        "selection": packet.selection.model_dump(mode="json"),
        "method_parameters": {
            "envelope_dilation_px": correction.support_preview.envelope_dilation_px,
            "max_envelope_fraction": correction.support_preview.max_envelope_fraction,
        },
        "union_sha256": geometry.union.sha256,
        "union_area_pixels": geometry.union.area_pixels,
        "envelope_sha256": envelope.sha256,
        "envelope_area_pixels": envelope.area_pixels,
        "envelope_area_fraction": envelope.area_pixels / (size.width * size.height),
        "added_area_pixels": geometry.added_area_pixels,
        "envelope_box_xyxy": [envelope.box.x0, envelope.box.y0, envelope.box.x1, envelope.box.y1],
        "exclusion_set_sha256": geometry.exclusion_set_sha256,
        "exclusions": [
            {
                "exclusion_id": item.exclusion_id,
                "mask_sha256": item.mask_sha256,
                "area_pixels": item.area_pixels,
                "overlap_pixels": item.overlap_pixels,
            }
            for item in geometry.exclusions
        ],
        "overlap_count": len(geometry.overlapping),
        "future_footprint_inside_envelope": footprint_inside,
        "images": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(images.items())},
        "review_obligations": [
            "inspect every image at native resolution, including unqueried objects",
            "certify manual_hold meaning and directed roles in a v4 decision",
            "a decline refuses the job; no other envelope is substituted",
        ],
    }
    return RelationEnvelopeProposal(report=report, images=images)


@dataclass(frozen=True, slots=True)
class HumanPlanReview:
    """An operator's explicit decision, never reconstructed from a client request."""

    job_id: str
    actor_id: str
    reviewer_id: str
    expected_job_etag: str
    expected_bundle_sha256: str
    approved_plan_sha256: str
    authorization_id: str
    idempotency_key: str
    service_id: str
    capability_id: str
    reviewed_at: datetime
    support_evidence: SupportAssemblyEvidence
    expected_sam_provenance: SamProvenance | None
    editor_seed: int | None
    reference_images: tuple[ReviewedReferenceImage, ...] = ()


class ReviewedForkPacketFile(_OperatorFileModel):
    """Strict reviewed-fork packet; every claim is re-verified against durable evidence.

    The child keeps the parent's prompt, source, policy and upstream metadata. Only
    the request identity, output directory and reference selection may differ, and
    the reviewed plan is revalidated against the child's own reference rights.
    """

    schema_version: str = Field(pattern=r"^correction-reviewed-fork-v[12]$")
    fork_confirmed: StrictBool
    reviewed_plan_confirmed: StrictBool
    rights_confirmed: StrictBool
    lineage_id: str = Field(min_length=1, max_length=128)
    parent_job_id: str = Field(min_length=1, max_length=128)
    parent_actor_id: str = Field(min_length=1, max_length=128)
    parent_expected_etag: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    child_job_id: str = Field(min_length=1, max_length=128)
    child_output_dir: str = Field(min_length=1)
    child_idempotency_key: str = Field(min_length=1, max_length=128)
    explicit_reference_ids: tuple[str, ...] = Field(max_length=64)
    reference_bundle_path: str | None = Field(min_length=1)
    service_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    plan_source: ReviewedPlanSource
    planner_provider_id: str = Field(min_length=1, max_length=128)
    planner_model_id: str = Field(min_length=1, max_length=128)
    reviewer_id: str = Field(min_length=1, max_length=128)
    reviewed_at: datetime
    reviewed_plan: dict[str, JsonValue]
    reviewed_ledger: ReviewedLedgerProposal | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    ledger_source: Literal["stronger_model_simulation", "reviewer_corrected"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def require_ledger_version(self) -> Self:
        if self.schema_version == "correction-reviewed-fork-v1":
            if {"reviewed_ledger", "ledger_source"} & self.model_fields_set:
                raise ValueError("ledger replacement requires a v2 packet")
        elif (
            self.reviewed_ledger is None
            or self.ledger_source is None
            or self.plan_source.value != self.ledger_source
        ):
            raise ValueError("v2 requires a reviewed ledger and matching replay source")
        return self


@dataclass(frozen=True, slots=True)
class ReviewedForkResult:
    """Identities the operator reports for one imported reviewed child."""

    child_job_id: str
    child_etag: str
    child_state: CorrectionJobState
    review_bundle_sha256: str
    plan_sha256: str
    semantic_content_sha256: str
    lineage_sha256: str
    created: bool


class PlacementAcceptancePacket(_OperatorFileModel):
    """The F4 operator may accept or reject; no editable plan or support is admitted.

    R3 (user decision 148): a v1 packet keeps its meaning as data, but its bare accept
    is refused because it carries no attestation; a v1 reject still records. A v2 accept
    must carry the complete human SOURCE-count and clause attestation, and a v2 reject
    must not carry one.
    """

    schema_version: Literal["correction-placement-decision-v1", "correction-placement-decision-v2"]
    proposal_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    proposal_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["accept", "reject"]
    attestation: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def attestation_matches_version(self) -> PlacementAcceptancePacket:
        if self.schema_version == "correction-placement-decision-v1":
            if self.attestation is not None:
                raise ValueError("a v1 placement decision cannot carry an attestation")
        elif (self.decision == "accept") != (self.attestation is not None):
            raise ValueError("a v2 accept needs an attestation and a reject forbids one")
        return self


@dataclass(frozen=True, slots=True)
class PlacementDecisionResult:
    proposal_id: str
    decision: Literal["accept", "reject"]
    child_job_id: str | None
    authorization_id: str | None


@dataclass(frozen=True, slots=True)
class _ParentEvidence:
    job: DurableCorrectionJob
    assets: CorrectionRequestAssets
    ledger: RequirementLedger | None
    lineage_parent: LineageParent
    planner_attempts: tuple[PlannerAttemptEvidence, ...] = ()


def register_human_reviewed_plan(
    composition: CorrectionProductionComposition,
    decision: HumanPlanReview,
    *,
    evaluated_at: datetime,
    _placement_key: object = None,
    _automatic_key: object = None,
    _route_index: int | None = None,
) -> tuple[str, bool]:
    """Rebuild the frozen plan from the durable job and register one exact route."""

    if not isinstance(composition, CorrectionProductionComposition):
        raise TypeError("correction composition is invalid")
    if not isinstance(decision, HumanPlanReview):
        raise TypeError("human plan decision is invalid")
    automatic = _automatic_key is _AUTOMATIC_OPERATOR_KEY
    if (decision.reviewer_id == AUTOMATIC_REVIEWER_ID) != automatic or (
        _route_index is not None and not automatic
    ):
        raise OperatorReviewError("the automatic reviewer identity is reserved for automatic mode")
    if not automatic and (
        is_reserved_reviewer_id(decision.reviewer_id)
        or is_reserved_reviewer_id(decision.authorization_id)
    ):
        # The whole automatic namespace is reserved, not only the exact id, so a
        # person cannot mimic a minted grant (checked before any lookup or write).
        raise OperatorReviewError("the automatic reviewer namespace is reserved")
    placement = composition.runtime.store.placement_for_child(decision.job_id)
    if placement is not None and _placement_key is not _PLACEMENT_OPERATOR_KEY:
        raise OperatorReviewError("placement decisions accept only the frozen proposal")
    holds_automatic_placement = any(
        item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
        for item in composition.runtime.store.artifacts_for_job(decision.job_id)
    )
    if holds_automatic_placement and not automatic:
        # An automatic ADD selection is never reviewed or re-authorized by a person here.
        raise OperatorReviewError("an automatic placement job accepts only the automatic mint")
    placement_scope = placement is not None or holds_automatic_placement
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise OperatorReviewError("review evaluation time must include a timezone")
    if decision.reviewed_at.tzinfo is None or decision.reviewed_at.utcoffset() is None:
        raise OperatorReviewError("human review time must include a timezone")
    if decision.reviewed_at > evaluated_at or not decision.reviewer_id:
        raise OperatorReviewError("human review identity or time is invalid")
    job = composition.runtime.store.get_job(decision.job_id)
    if (
        job is None
        or job.actor_id != decision.actor_id
        or job.etag != decision.expected_job_etag
        or job.state
        not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }
        or job.deadline_at <= evaluated_at
    ):
        raise OperatorReviewError("job is not at the reviewed state and ETag")
    # An automatic mint names the route position it covers; a person reviews the cursor.
    route_index = job.candidate_index if _route_index is None else _route_index

    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise OperatorReviewError("resolved correction settings are invalid")
    settings = resolved.settings
    correction = settings.correction
    if settings.requirement_planner is None or not settings.requirement_planner.enabled:
        raise OperatorReviewError("current requirement planner is unavailable")
    if correction is None:
        raise OperatorReviewError("human-reviewed editor route is not selected")
    # Decision 287a: an automatic ADD job may run each route on its own re-planned boxes,
    # and those boxes bind only the route at the job cursor.
    replan_scope = placement is None and holds_automatic_placement and _replans_placement(resolved)
    if replan_scope and route_index != job.candidate_index:
        raise OperatorReviewError("re-planned placement binds only the cursor route")
    # Decision 384: a masked job's cursor indexes the coordinator's reordered chain.
    job_chain = _job_route_chain(composition, resolved, decision.job_id)
    capability = _require_selected_route(
        composition,
        resolved,
        service_id=decision.service_id,
        capability_id=decision.capability_id,
        candidate_index=route_index,
        placement=placement_scope,
        replan=replan_scope,
        chain=job_chain,
    )

    assets = composition.runtime.load_request_assets(
        decision.job_id,
        cloud_editor=settings.editor.route_uses_cloud_boundary(decision.service_id),
        evaluated_at=evaluated_at,
    )
    request = assets.references.correction_request
    lineage_record = _lineage_record(composition, decision.job_id)
    if lineage_record is None and (
        assets.references.destination_bindings
        or request.explicit_reference_ids
        or decision.reference_images
    ):
        raise OperatorReviewError("reviewed reference provenance requires a reviewed fork lineage")
    # Only the automatic mint of an editor_placed deployment may read an editor-placed plan.
    context = _reference_context(
        request,
        assets.references,
        editor_placed=automatic and _editor_placed_deployment(resolved),
    )
    record, bundle = _durable_review_bundle(
        composition, decision.job_id, decision.expected_bundle_sha256, context
    )
    if decision.reviewed_at < record.created_at and placement is None:
        raise OperatorReviewError("human review predates the stored plan")
    if (
        bundle.request_id != request.request_id
        or bundle.source_image_id != request.source_image_id
        or bundle.source_sha256 != request.source_sha256
        or bundle.original_prompt_sha256
        != hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
        or bundle.policy_sha256 != policy_sha256(request.policy)
    ):
        raise OperatorReviewError("review bundle differs from the durable request")
    if job.request_sha256 != _request_hash(composition, decision.job_id):
        raise OperatorReviewError("job request hash changed")
    if decision.approved_plan_sha256 != bundle.audit_plan_sha256:
        raise OperatorReviewError("reviewer did not approve the stored plan hash")
    if lineage_record is None:
        if holds_automatic_placement:
            verified_audit = _verify_automatic_placement_receipt(
                composition, resolved, decision.job_id, bundle, request
            )
        else:
            verified_audit = _verify_qwen_live_receipt(resolved, bundle, request.output_dir)
        # Decision 555: the provenance names what the verified receipt proved, never a default.
        evidence_source = _plan_source(resolved, verified_audit.evidence_source)
        planner_provider_id: str = verified_audit.provider_id
        planner_model_id = verified_audit.model_id
        reference_images: dict[str, ReferenceImageEvidence] = {}
    else:
        lineage = _verify_child_lineage(
            composition,
            resolved,
            job=job,
            decision=decision,
            bundle=bundle,
            assets=assets,
            lineage_record=lineage_record,
            evaluated_at=evaluated_at,
        )
        evidence_source = lineage.evidence_source
        planner_provider_id = lineage.planner_provider_id
        planner_model_id = lineage.planner_model_id
        reference_images = _load_reference_images(
            resolved, decision.reference_images, assets.references
        )
    evidence = decision.support_evidence
    if not evidence.reviewed or not evidence.frozen or evidence.reviewed_by != decision.reviewer_id:
        raise OperatorReviewError("support decisions lack this human review")
    if evidence.reference_bindings or evidence.reference_images:
        raise OperatorReviewError("reference evidence is rebuilt only from durable rights")
    # The editor and verifier receive exactly the destination projection; the
    # observation audit stays SOURCE-only and never sees these bytes.
    evidence = replace(
        evidence,
        reference_bindings=assets.references.destination_bindings,
        reference_images=reference_images,
    )
    config_sha256 = runtime_config_sha256(resolved)
    if evidence.config_sha256 != config_sha256:
        raise OperatorReviewError("support evidence is stale for current configuration")
    if not automatic and (
        any(item.selection is RegionSelection.COUNT for item in bundle.audit_plan.regions)
        or any(item.count_selection is not None for item in evidence.plural_candidates.values())
    ):
        # F2 (decision 295): a counted removal is bound only by the automatic VLM selection.
        raise OperatorReviewError("counted removal selection is automatic only")
    stored_authority = _stored_reviewed_authority(composition, decision.job_id)
    if evidence.relation_envelopes:
        # The application asks the configured second reader and records its verdict on every
        # approval, bound to this ledger; a person's file never carries one.
        stamp = _live_reader_stamp(
            composition,
            settings.requirement_planner,
            bundle,
            request,
            stored_authority,
            job_id=decision.job_id,
            second_reader=None,
        )
        evidence = replace(
            evidence,
            relation_envelopes=tuple(
                item.model_copy(update={"second_reader_ledger_sha256": stamp})
                for item in evidence.relation_envelopes
            ),
        )
    _require_affirmative_relation_groups(
        bundle,
        request,
        settings.requirement_planner,
        evidence.relation_envelopes,
        relation_reader_authority(
            bundle.ledger,
            stored_authority,
            tuple(item.second_reader_ledger_sha256 for item in evidence.relation_envelopes),
        ),
    )
    provenance = ReviewedPlanProvenance(
        replay_id=decision.authorization_id,
        plan_id=f"plan-{bundle.audit_plan_sha256[:24]}",
        evidence_source=evidence_source,
        planner_provider_id=planner_provider_id,
        planner_model_id=planner_model_id,
        prompt_revision="V06",
        prompt_sha256=bundle.original_prompt_sha256,
        source_sha256=bundle.source_sha256,
        config_sha256=config_sha256,
        plan_sha256=bundle.audit_plan_sha256,
        reviewed=True,
        frozen=True,
        reviewed_by=decision.reviewer_id,
    )
    replay = ReviewedPlanReplay(plan=bundle.audit_plan, provenance=provenance)
    _require_first_eligible_route(
        composition,
        resolved,
        # The automatic mint pre-filters ineligible routes and settles its own exits,
        # so only a person's review may end the job unsupported here.
        job=job if _route_index is None else None,
        service_id=decision.service_id,
        candidate_index=route_index,
        placement=placement_scope,
        preservation_mode=request.policy.preservation_mode,
        global_edit=any(item.kind is RegionKind.GLOBAL for item in replay.plan.regions),
        replan=replan_scope,
        editor_placed=any(item.kind is RegionKind.EDITOR_PLACED for item in replay.plan.regions),
        chain=job_chain,
        global_removal=request.policy.attested_global_removal
        and plan_has_global_removal(replay.plan),
    )
    support_timeout = correction.service.support_timeout_seconds
    count_removal_settings = correction.review.automatic_count_removal
    support = SupportAssemblyRequest(
        job_id=decision.job_id,
        source_image_id=request.source_image_id,
        source_bytes=assets.source_bytes,
        reviewed_plan=replay,
        capabilities=capability,
        policy=request.policy,
        evidence=evidence,
        expected_sam_provenance=decision.expected_sam_provenance,
        max_image_pixels=correction.service.max_image_pixels,
        editor_seed=decision.editor_seed,
        sam_timeout_seconds=support_timeout,
        sam_max_candidates=correction.service.sam_max_candidates,
        deadline_monotonic=None,
        support_preview_settings=correction.support_preview,
        object_fit_settings=correction.object_fit,
        count_removal_tie_break_policy=(
            count_removal_settings.tie_break_policy
            if automatic and count_removal_settings is not None and count_removal_settings.enabled
            else None
        ),
        editor_text=editor_text_plan(
            settings,
            service_id=decision.service_id,
            plan=replay.plan,
            request=request,
        ),
    )
    if evidence.preview_artifact_id is not None:
        payload = load_stored_preview(composition.runtime.store, support)
        support = replace(support, frozen_support_preview=payload)
    required_candidate_regions = {
        item.id
        for item in replay.plan.regions
        if item.kind is RegionKind.EXISTING
        and item.selection in {RegionSelection.ONE, RegionSelection.ROI}
    }
    if set(evidence.accepted_candidates) != required_candidate_regions:
        raise OperatorReviewError("reviewed SAM candidate selection is incomplete")
    strategy = technical_profiles_from_runtime(resolved)[decision.service_id].preservation
    support_problem = _preflight(
        support,
        strategy,
        placement_authority=composition.registry.resolve_placement(
            decision.job_id, actor_id=decision.actor_id
        ),
    )
    if support_problem is not None:
        raise OperatorSupportRefusal(support_problem.status, support_problem.reason)
    if evidence.preview_artifact_id is not None:
        assembled = assemble_correction_pipeline_input(
            support,
            preservation_strategy=strategy,
            placement_authority=composition.registry.resolve_placement(
                decision.job_id, actor_id=decision.actor_id
            ),
            min_host_contact_fraction=(
                None
                if settings.placement_planning is None
                else settings.placement_planning.min_host_contact_fraction
            ),
            host_contact_base_fraction=(
                1.0
                if settings.placement_planning is None
                else settings.placement_planning.host_contact_base_fraction
            ),
        )
        if assembled.support_status is not SupportStatus.READY:
            raise OperatorSupportRefusal(
                assembled.support_status, assembled.support_reason_code or "support_not_ready"
            )
    applied = {
        item.record_id: {
            "applicability": item.applicability.value,
            "reason": item.reason,
        }
        for item in replay.plan.knowledge_decisions
        if item.applicability is KnowledgeApplicability.APPLIED
    }
    authorization = ReviewedExecutionAuthorization(
        authorization_id=decision.authorization_id,
        actor_id=decision.actor_id,
        job_id=decision.job_id,
        request_sha256=job.request_sha256,
        review_bundle_sha256=record.sha256,
        config_sha256=config_sha256,
        service_id=decision.service_id,
        capability_id=decision.capability_id,
        expires_at=(
            automatic_grant_expiry(assets.references.expires_at, job.deadline_at)
            if automatic
            else assets.references.expires_at
        ),
        support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(
            replay,
            authority=composition.registry.resolve_review_bundle(
                decision.job_id,
                actor_id=decision.actor_id,
                expected_bundle_sha256=record.sha256,
                audit_context=context,
            ),
            original_prompt=request.original_prompt,
            applicable_knowledge=cast(dict[str, JsonValue], applied),
        ),
        audit_context=context,
        created_at=decision.reviewed_at.astimezone(UTC),
    )
    raw_registered, created = composition.register_reviewed_authorization(
        authorization,
        idempotency_key=decision.idempotency_key,
        evaluated_at=evaluated_at,
    )
    registered = cast(CorrectionAuthorizationRecord, raw_registered)
    return registered.authorization_id, created


_SAFE_REASON = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
# Protocol-bound mapping from a support-assembly NEEDS_REVIEW reason to the gate that owns
# its automatic disposition; any other reason is a generic terminal refusal.
_SUPPORT_GATES: dict[str, tuple[str, str]] = {
    "protected_evidence_incomplete": ("G28", AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED),
    "placement_evidence_missing": ("G31", AUTOMATIC_PLACEMENT_UNAVAILABLE),
    "placement_authority_stale": ("G31", AUTOMATIC_PLACEMENT_UNAVAILABLE),
}


# F2 (decision 295): the configured VLM picks exactly k instances of one counted surplus.
# It reads the task, the reviewed ledger and the remaining seconds, and returns the outcome
# and the digest of the raw reply that chose it.
CountSelector = Callable[
    [CountRemovalTask, RequirementLedger, float], tuple[CountSelectionOutcome, str | None]
]


def _count_refusal(code: str) -> AutomaticRefusal:
    reason = f"automatic_{code}"
    return AutomaticRefusal(
        "G29", reason if _SAFE_REASON.fullmatch(reason) else AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE
    )


def _count_selection_approval(
    plan: AuditPlan,
    ledger: RequirementLedger,
    region_id: str,
    preview: FrozenSupportPreview,
    selector: CountSelector,
    *,
    width: int,
    height: int,
    deadline_seconds: float,
    tie_break_policy: CountRemovalTieBreakPolicy,
) -> CountSelectionApproval:
    """Select and bind the k instances of one counted region on the frozen SAM response.

    Every failure (untyped count, unread or mismatched visible count, wrong or ambiguous
    selection) refuses; nothing is approved by default. Decision 307: a selection touching
    a kept instance is bound, and the pass and whole verifications decide.
    """

    from image_correction.requirement_reconciliation import has_prompt_count_authority

    if (
        ledger.planner_payload_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        and not has_prompt_count_authority(ledger, plan)
    ):
        from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED

        raise AutomaticRefusal("G29", EDIT_COUNT_VERDICT_REQUIRED)
    results = (
        ()
        if preview.response is None
        else tuple(item for item in preview.response.results if item.query_id == region_id)
    )
    if len(results) != 1:
        raise AutomaticRefusal("G30", AUTOMATIC_SAM_REVIEW_REQUIRED)
    candidates = results[0].candidates
    try:
        # A ledger that carries the checked fields states the removal count; one that does not
        # has no reading, so the removal count is untyped (nothing is read from the words).
        carried = carrier_from_ledger(ledger)
        task = removal_task(
            plan,
            region_id,
            candidates,
            width=width,
            height=height,
            readings=carried.by_requirement() if carried.present else None,
            tie_break_policy=tie_break_policy,
        )
        outcome, evidence_sha256 = selector(task, ledger, deadline_seconds)
        if outcome.refusal is not None:
            raise _count_refusal(outcome.refusal)
        if outcome.selected_candidate_ids is None or evidence_sha256 is None:
            raise _count_refusal("count_removal_selection_failed")
        binding = bind_selection(
            task,
            outcome.selected_candidate_ids,
            candidates,
            width=width,
            height=height,
            selection_evidence_sha256=evidence_sha256,
        )
    except CountRemovalError as error:
        raise _count_refusal(error.code) from None
    return CountSelectionApproval(
        requirement_id=binding.requirement_id,
        selection_count=binding.selection_count,
        selected_candidate_ids=binding.selected_candidate_ids,
        selected_mask_sha256s=binding.selected_mask_sha256s,
        union_mask_sha256=binding.union_mask_sha256,
        request_sha256=binding.request_sha256,
        selection_evidence_sha256=binding.selection_evidence_sha256,
    )


def _check_selections_distinct(
    preview: FrozenSupportPreview,
    approvals: dict[str, PluralCandidateApproval],
    *,
    width: int,
    height: int,
    min_overlap: float,
) -> None:
    """Refuse at G29 when two counted removals selected one physical instance."""

    found = (
        {}
        if preview.response is None
        else {item.query_id: item.candidates for item in preview.response.results}
    )
    selections: dict[str, tuple[SamCandidate, ...]] = {}
    for region_id, approval in approvals.items():
        if approval.count_selection is None:
            raise _count_refusal("count_removal_selection_failed")
        chosen = set(approval.count_selection.selected_candidate_ids)
        selections[region_id] = tuple(
            item for item in found.get(region_id, ()) if item.candidate_id in chosen
        )
    try:
        check_removals_distinct(selections, width=width, height=height, min_overlap=min_overlap)
    except CountRemovalError as error:
        raise _count_refusal(error.code) from None


def _automatic_refusal(error: OperatorSupportRefusal) -> AutomaticRefusal:
    """Map a support refusal to its allowlist gate: hard refusals keep their own code."""
    if error.status is SupportStatus.UNSUPPORTED:
        return AutomaticRefusal("G34", error.reason)
    mapped = _SUPPORT_GATES.get(error.reason)
    if mapped is not None:
        return AutomaticRefusal(*mapped)
    if error.reason.startswith("relation_"):
        return AutomaticRefusal("G32", AUTOMATIC_RELATION_UNAVAILABLE)
    code = f"automatic_{error.reason}"
    return AutomaticRefusal(
        "G36", code if _SAFE_REASON.fullmatch(code) else AUTOMATIC_AUTHORIZATION_REFUSED
    )


def register_automatic_plan(
    composition: CorrectionProductionComposition,
    job_id: str,
    *,
    evaluated_at: datetime,
    sam_executor: SamSupportExecutor,
    count_selector: CountSelector | None = None,
    source_counter: SourceCounter | None = None,
    started_monotonic: float | None = None,
) -> AutomaticAuthorizationResult:
    """Mint the per-job route authorization of an automatic job (PM rule 2, D-A1).

    ``started_monotonic`` is a monotonic sample the caller took no later than
    ``evaluated_at``; the job deadline is fixed from that pair. Without it the entry of this
    call stands in, which gives back any time spent since ``evaluated_at``.

    It reuses ``register_human_reviewed_plan`` for each configured ordered route, so the
    record, store path and validation are exactly those of a human grant; only the
    recorded reviewer is ``automatic-mode``. It covers the production-eligible routes
    from the job cursor on, each with its own declared capability, and never anything an
    operator could not grant. Relation, plural, placement and final-count attestations
    are never minted: such plans raise ``AutomaticRefusal`` before any candidate exists.
    The one exception is F2 (decision 295): a ``count`` region of a typed exact surplus
    is approved when ``automatic_count_removal`` is enabled and ``count_selector`` binds
    exactly k of its frozen SAM instances.
    """

    started = time.monotonic() if started_monotonic is None else started_monotonic
    if not isinstance(composition, CorrectionProductionComposition):
        raise TypeError("correction composition is invalid")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise OperatorReviewError("automatic evaluation time must include a timezone")
    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings) or resolved.settings.correction is None:
        raise OperatorReviewError("automatic authorization configuration is unavailable")
    settings = resolved.settings
    correction = settings.correction
    assert correction is not None
    review_settings = correction.review
    if review_settings.mode != "automatic":
        raise OperatorReviewError("automatic authorization requires review mode automatic")
    store = composition.runtime.store
    job = store.get_job(job_id)
    if (
        job is None
        or job.candidate_review_mode != "automatic"
        or job.state
        not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }
        or job.cancel_requested
        or job.deadline_at <= evaluated_at
    ):
        raise OperatorReviewError("job is not at the automatic authorization state")
    if store.placement_for_child(job_id) is not None:
        # A placement child carries a person's attestation already.
        raise AutomaticRefusal("G31", AUTOMATIC_PLACEMENT_UNAVAILABLE)
    if _lineage_record(composition, job_id):
        # A reviewed fork carries a person's reviewed plan; import is refused under an
        # automatic profile, so this is the defence for a pre-existing fork.
        raise AutomaticRefusal("G36", AUTOMATIC_REVIEWED_FORK_UNAVAILABLE)
    try:
        facts = composition.registry.automatic_placement_facts(job_id, actor_id=job.actor_id)
    except ReviewedAuthorizationError:
        raise AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED) from None
    placement_job = facts is not None
    # Decision 287a ``replan``: each route of the chain runs on its own re-planned boxes.
    replan = placement_job and _replans_placement(resolved)
    # The whole route chain (ordered, then the editor fallback list, decision 282c).
    job_chain = _job_route_chain(composition, resolved, job_id)
    routes = job_chain
    if placement_job and not replan:
        # A placement job only ever runs route 0 (the same window as an F4 child).
        routes = routes[:1]
    cursor = job.candidate_index
    if cursor >= len(routes):
        raise AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED)
    for service_id in routes[cursor:]:
        selected = settings.editor.services.get(service_id)
        if selected is None or not selected.production_eligible or selected.evaluation_only:
            raise AutomaticRefusal("G34", "automatic_route_not_production_eligible")
    if replan and facts is not None and _placement_route_index(composition, resolved, job) > 0:
        # Route k >= 1 binds only its own re-planned record, evidence and bundle; the
        # registry already re-derived them (``facts``), so a missing one never reaches here.
        try:
            bundle_records = [
                replan_bundle_artifact(store, job_id, plan_sha256=facts.derived.plan_sha256)
            ]
        except AutomaticPlacementError as error:
            raise AutomaticRefusal("G25", error.reason_code) from None
    else:
        bundle_records = [
            item
            for item in store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        ]
    if len(bundle_records) != 1:
        raise OperatorReviewError("automatic authorization needs exactly one stored plan")
    assets = composition.runtime.load_request_assets(
        job_id,
        cloud_editor=settings.editor.route_uses_cloud_boundary(routes[cursor]),
        evaluated_at=evaluated_at,
    )
    request = assets.references.correction_request
    context = _reference_context(
        request, assets.references, editor_placed=_editor_placed_deployment(resolved)
    )
    record, bundle = _durable_review_bundle(composition, job_id, bundle_records[0].sha256, context)
    plan_regions = bundle.audit_plan.regions
    editor_placed = any(item.kind is RegionKind.EDITOR_PLACED for item in plan_regions)
    # Only routes the coordinator would run are minted; an ineligible route is skipped
    # there with zero editor calls and needs no grant (same rule as a person's review).
    eligible = tuple(
        index
        for index in range(cursor, len(routes))
        if _first_eligible_service_id(
            resolved,
            candidate_index=index,
            placement=placement_job,
            preservation_mode=request.policy.preservation_mode,
            global_edit=any(item.kind is RegionKind.GLOBAL for item in plan_regions),
            replan=replan,
            editor_placed=editor_placed,
            chain=job_chain,
            global_removal=request.policy.attested_global_removal
            and plan_has_global_removal(bundle.audit_plan),
        )
        == routes[index]
    )
    if not eligible:
        raise AutomaticRefusal(
            "G34", EDITOR_PLACED_ROUTE_MASK_BOUND if editor_placed else CANDIDATE_ROUTE_UNSUPPORTED
        )
    if replan:
        # The boxes bind exactly the cursor route; a later route gets its own re-plan, never
        # a grant over these boxes. The coordinator rests only at eligible ordinals, so a
        # gap here is a refusal, not a skip.
        if eligible[0] != cursor:
            raise AutomaticRefusal("G34", CANDIDATE_ROUTE_UNSUPPORTED)
        eligible = eligible[:1]
    # Cheap structural refusals first, before any SAM spend (PM rule 3, D-A2).
    if not placement_job and any(item.kind is RegionKind.PLACEMENT for item in plan_regions):
        raise AutomaticRefusal("G31", AUTOMATIC_PLACEMENT_UNAVAILABLE)
    existing = tuple(item for item in plan_regions if item.kind is RegionKind.EXISTING)
    # The only plural regions an automatic ADD may carry are the hosts of its own placements
    # (location constraints; the candidate set is bound, never an envelope), one per kind.
    host_region_ids = (
        frozenset() if facts is None else frozenset(facts.derived.host_region_ids) - {None}
    )
    if review_settings.automatic_plural_approval != "allow_all_within_limits" and any(
        item.selection is RegionSelection.ALL and item.id not in host_region_ids
        for item in existing
    ):
        raise AutomaticRefusal("G29", AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE)
    counted = tuple(item for item in existing if item.selection is RegionSelection.COUNT)
    count_settings = review_settings.automatic_count_removal
    if counted and (
        placement_job
        or count_selector is None
        or count_settings is None
        or not count_settings.enabled
    ):
        raise AutomaticRefusal("G29", AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE)
    if placement_job and any(
        item.kind is not RegionKind.PLACEMENT and item.id not in host_region_ids
        for item in plan_regions
    ):
        raise AutomaticRefusal("G31", AUTOMATIC_PLACEMENT_UNAVAILABLE)
    if (
        not placement_job
        and review_settings.automatic_protected_evidence != "deployment_attests_no_masks"
    ):
        # An ADD derives its protected evidence from the C2 keep boxes, not from this attestation.
        raise AutomaticRefusal("G28", AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED)
    protected_evidence = review_settings.automatic_protected_evidence
    if protected_evidence is None:
        raise AutomaticRefusal("G28", AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED)
    config_sha256 = runtime_config_sha256(resolved)
    mints: list[tuple[int, str, str, str]] = []
    for index in eligible:
        service_id = routes[index]
        capability_id = composition.route_capability_ids[service_id]
        digest = hashlib.sha256(
            f"{job_id}\0{service_id}\0{capability_id}\0{record.sha256}\0{config_sha256}".encode()
        ).hexdigest()
        mints.append((index, service_id, capability_id, digest))
    # Review F4: a resume whose every route grant of this exact plan already exists reuses
    # them with no SAM preview or VLM selection spend; a partial set derives its evidence.
    resumed = all(
        (found := store.authorization_for_job_route(job_id, service_id)) is not None
        and found.authorization_id == f"auto-{digest[:48]}"
        for _, service_id, _, digest in mints
    )
    accepted: dict[str, CandidateApproval] = {}
    plural: dict[str, PluralCandidateApproval] = {}
    preview_artifact_id: str | None = None
    preview_sha256: str | None = None
    expected_sam: SamProvenance | None = None
    if existing and not resumed:
        try:
            expected_sam = _preview_sam_provenance(
                settings.require_segmentation(), correction.support_preview
            )
            previewed = preview_reviewed_support(
                composition,
                SupportPreviewRequestFile(
                    schema_version="correction-support-preview-request-v1",
                    job_id=job_id,
                    actor_id=job.actor_id,
                    expected_job_etag=job.etag,
                    expected_bundle_sha256=record.sha256,
                ),
                evaluated_at=evaluated_at,
                sam_executor=sam_executor,
                report_path=False,
            )
        except SupportPreviewError as error:
            code = f"automatic_{error.code}"
            raise AutomaticRefusal(
                "G30", code if _SAFE_REASON.fullmatch(code) else AUTOMATIC_SAM_REVIEW_REQUIRED
            ) from None
        preview_artifact_id = str(previewed["preview_artifact_id"])
        preview_sha256 = str(previewed["preview_sha256"])
        preview = validate_json_bounded(
            FrozenSupportPreview,
            store.read_artifact(preview_artifact_id),
            strict=True,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        by_region = {item.region_id: item for item in preview.regions}
        for region in existing:
            entry = by_region.get(region.id)
            if entry is None or entry.reason_code not in (None, "sam_no_candidates"):
                raise AutomaticRefusal("G30", AUTOMATIC_SAM_REVIEW_REQUIRED)
            if not entry.candidate_ids:
                raise AutomaticRefusal("G30", AUTOMATIC_SAM_NO_CANDIDATES)
            if region.selection is RegionSelection.COUNT:
                assert count_selector is not None
                assert count_settings is not None
                remaining = (job.deadline_at - evaluated_at).total_seconds()
                plural[region.id] = PluralCandidateApproval(
                    region_id=region.id,
                    candidate_ids=entry.candidate_ids,
                    sam_response_sha256=preview.sam_response_sha256,
                    approve_envelope=False,
                    count_selection=_count_selection_approval(
                        bundle.audit_plan,
                        bundle.ledger,
                        region.id,
                        preview,
                        count_selector,
                        width=request.source_size.width,
                        height=request.source_size.height,
                        deadline_seconds=remaining,
                        tie_break_policy=count_settings.tie_break_policy,
                    ),
                )
                continue
            if region.selection is RegionSelection.ALL:
                if len(entry.candidate_ids) > correction.support_preview.max_plural_candidates:
                    raise AutomaticRefusal("G29", AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE)
                plural[region.id] = PluralCandidateApproval(
                    region_id=region.id,
                    candidate_ids=entry.candidate_ids,
                    sam_response_sha256=preview.sam_response_sha256,
                    approve_envelope=False,
                )
                continue
            if len(entry.candidate_ids) != 1:
                raise AutomaticRefusal("G30", AUTOMATIC_SAM_SELECTION_AMBIGUOUS)
            accepted[region.id] = CandidateApproval(
                candidate_id=entry.candidate_ids[0],
                sam_response_sha256=preview.sam_response_sha256,
            )
        # Decision 306b: a selection that touches another removal's kept instance is not
        # refused; each removal's typed M - k check and every must-keep row decide. Two
        # selections of one physical instance refuse (R3-COUNT-SAME-TARGET).
        if len(counted) > 1:
            _check_selections_distinct(
                preview,
                {item.id: plural[item.id] for item in counted},
                width=request.source_size.width,
                height=request.source_size.height,
                min_overlap=correction.support_preview.same_instance_min_overlap,
            )
    # T-LANG-MODEL-FIRST G2d: the ledger's checked count readings and language tags travel in the
    # evidence (bound by a digest), never in the plan, so a later stage needs no ledger.
    carried = carrier_from_ledger(bundle.ledger)
    count_sources: tuple[CountSourceRecord, ...] = ()
    if (
        not resumed
        and relative_count_method(settings.count_verification) in CROSS_CHECK_COUNTERS
        and settings.count_verification is not None
        and settings.count_verification.use == "attest"
    ):
        # Decisions 304, 317(3) method B: only a route qualified to attest a count spends
        # the source count; every outcome is recorded, none refuses the grant.
        generated_source = None
        if source_counter is not None:
            try:
                generated_source = composition.registry.resolve_review_bundle(
                    job_id,
                    actor_id=job.actor_id,
                    expected_bundle_sha256=record.sha256,
                    audit_context=context,
                ).generated_source
            except ReviewedAuthorizationError:
                # The grant below resolves the same bundle and refuses it. No proof, no send.
                generated_source = None
        count_sources = _relative_count_sources(
            composition,
            job,
            plan=bundle.audit_plan,
            plan_sha256=bundle.audit_plan_sha256,
            source_sha256=bundle.source_sha256,
            source_image_id=request.source_image_id,
            source_bytes=assets.source_bytes,
            width=request.source_size.width,
            height=request.source_size.height,
            routes=routes,
            sam_executor=sam_executor,
            deadline_monotonic=started + (job.deadline_at - evaluated_at).total_seconds(),
            source_counter=source_counter,
            source_image=SourceImage(
                image_id=request.source_image_id,
                sha256=bundle.source_sha256,
                media_type=assets.source_record.media_type,
                width=request.source_size.width,
                height=request.source_size.height,
                path=store.artifact_path(assets.source_record.artifact_id),
                data=assets.source_bytes,
                generated_source=generated_source,
            ),
            allow_cloud=request.policy.allow_cloud is True,
            original_prompt_sha256=bundle.original_prompt_sha256,
            tags=carried.languages,
            readings=carried.by_requirement(),
        )
    approved_global: frozenset[str] = frozenset()
    if not resumed and any(item.kind is RegionKind.GLOBAL for item in plan_regions):
        try:
            approved_global = frozenset(
                composition.registry.automatic_global_region_approval(
                    job_id,
                    actor_id=job.actor_id,
                    expected_bundle_sha256=record.sha256,
                    audit_context=context,
                ).approved_global_region_ids
            )
        except ReviewedAuthorizationError:
            raise AutomaticRefusal("G34", "global_edit_not_permitted") from None
    protected_masks: tuple[bytes, ...] = ()
    if facts is not None:
        try:
            protected_masks = protected_mask_pngs(
                facts.derived.protected_boxes,
                width=request.source_size.width,
                height=request.source_size.height,
            )
        except AutomaticPlacementError as error:
            raise AutomaticRefusal("G02", error.reason_code) from None
    evidence_digest = hashlib.sha256(
        f"{job_id}\0{record.sha256}\0{config_sha256}".encode()
    ).hexdigest()
    evidence = SupportAssemblyEvidence(
        evidence_id=f"auto-evidence-{evidence_digest[:48]}",
        plan_sha256=bundle.audit_plan_sha256,
        source_image_id=request.source_image_id,
        source_sha256=bundle.source_sha256,
        config_sha256=config_sha256,
        policy_sha256=bundle.policy_sha256,
        reviewed_by=AUTOMATIC_REVIEWER_ID,
        reviewed=True,
        frozen=True,
        accepted_candidates=accepted,
        plural_candidates=plural,
        preview_artifact_id=preview_artifact_id,
        preview_sha256=preview_sha256,
        # Editor-placed regions (289a) are approved by the configured mode, like placements.
        approved_placement_region_ids=frozenset(
            item.id
            for item in plan_regions
            if item.kind in {RegionKind.PLACEMENT, RegionKind.EDITOR_PLACED}
        ),
        approved_global_region_ids=approved_global,
        protected_masks=protected_masks,
        protected_evidence_complete=True,
        reference_bindings=(),
        reference_images={},
        relation_envelopes=(),
        count_sources=count_sources,
        count_readings=carried.readings,
        count_languages=carried.languages,
        count_readings_sha256=carried.digest(),
    )
    authorization_ids: list[str] = []
    service_ids: list[str] = []
    capability_ids: list[str] = []
    expiries: list[datetime] = [job.deadline_at]
    for index, service_id, capability_id, digest in mints:
        authorization_id = f"auto-{digest[:48]}"
        existing_record = store.authorization_for_job_route(job_id, service_id)
        if existing_record is not None:
            # An earlier mint of this exact plan is reused; any other grant is not ours.
            if existing_record.authorization_id != authorization_id:
                raise AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED)
            registered_id = existing_record.authorization_id
        elif resumed:
            # A grant seen moments ago is gone: never mint from evidence never derived.
            raise AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED)
        else:
            review = HumanPlanReview(
                job_id=job_id,
                actor_id=job.actor_id,
                reviewer_id=AUTOMATIC_REVIEWER_ID,
                expected_job_etag=job.etag,
                expected_bundle_sha256=record.sha256,
                approved_plan_sha256=bundle.audit_plan_sha256,
                authorization_id=authorization_id,
                idempotency_key=f"auto-idem-{digest[:48]}",
                service_id=service_id,
                capability_id=capability_id,
                reviewed_at=evaluated_at,
                support_evidence=evidence,
                expected_sam_provenance=expected_sam,
                editor_seed=None if facts is None else facts.record.editor_seed,
            )
            try:
                registered_id, _ = register_human_reviewed_plan(
                    composition,
                    review,
                    evaluated_at=evaluated_at,
                    _automatic_key=_AUTOMATIC_OPERATOR_KEY,
                    _route_index=index,
                )
            except OperatorSupportRefusal as refusal:
                if index == eligible[0]:
                    raise _automatic_refusal(refusal) from None
                break
            except (OperatorReviewError, CorrectionRuntimeError):
                if index == eligible[0]:
                    raise AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED) from None
                break
        stored = store.get_authorization(registered_id)
        if stored is None:
            raise AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED)
        if stored.expires_at is not None:
            expiries.append(stored.expires_at)
        authorization_ids.append(registered_id)
        service_ids.append(service_id)
        capability_ids.append(capability_id)
    return AutomaticAuthorizationResult(
        authorization_ids=tuple(authorization_ids),
        service_ids=tuple(service_ids),
        capability_ids=tuple(capability_ids),
        scope_expires_at=min(expiries).astimezone(UTC).isoformat(),
        protected_evidence=protected_evidence,
        config_sha256=config_sha256,
    )


def require_reviewed_second_reader(
    planner: object,
    ledger: RequirementLedger,
    *,
    request_text: str,
    parent_job_id: str,
    second_reader: NegationJudgeCallable | None,
    request_allow_cloud: bool,
    count_reader_model: str | None = None,
) -> bool:
    """Refuse a reviewed child whose wanted requirements no second reader affirmed.

    ``request_allow_cloud`` is the request's own cloud permission: ``False`` withdraws a cloud
    reader for this call (it can never grant what the profile forbids).

    T-LANG-MODEL-FIRST: under ``language_fields.mode: required`` with
    ``reviewed_second_reader.mode: judge`` the operator's reviewed typing is one reader and the
    configured judge is the other. One call inside the operator path, bounded by the profile's
    ``timeout_seconds``; no judge, or anything but a full affirmation, refuses before a write.
    Returns whether the judge ran and affirmed (False when the profile asks for no second reader,
    so the child keeps removal-only authority).
    """

    from image_correction.config import RequirementPlannerSettings

    if not isinstance(planner, RequirementPlannerSettings):
        raise OperatorReviewError("current requirement planner is unavailable")
    fields = planner.language_fields
    if fields.mode != "required" or fields.reviewed_second_reader.mode != "judge":
        return False
    if second_reader is None:
        raise OperatorReviewError("reviewed_second_reader_unavailable")
    if count_reader_model is not None and ledger.bound_edit_counts:
        from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
        from image_correction.auto_reference_negation_judge import (
            reviewed_second_reader_questions,
            run_negation_judgement,
        )
        from image_correction.count_reader import CountReader, count_targets

        if planner.count_verdict.route != "reader":
            raise OperatorReviewError(EDIT_COUNT_VERDICT_REQUIRED)
        reader = CountReader(
            second_reader,
            prompt=request_text,
            job_id=parent_job_id,
            model=count_reader_model,
            targets=count_targets(ledger),
            max_reply_bytes=planner.max_response_bytes,
        )
        questions = reviewed_second_reader_questions(ledger)
        with bound_reader_request_policy(request_allow_cloud):
            run = run_negation_judgement(
                reader,
                questions=questions,
                request_text=request_text,
                ledger=ledger,
                timeout_seconds=fields.reviewed_second_reader.timeout_seconds,
                owner_run_id=f"{parent_job_id}.reviewed-second-reader"[:256],
                count_enabled=True,
            )
        if run.verdicts is None or any(
            run.verdicts.get(item.requirement_id) != "affirmed" for item in questions
        ):
            raise OperatorReviewError("reviewed_second_reader_not_affirmed")
        if any(
            not any(
                claim.agrees_with(ledger.original_prompt_sha256, verdict, request_text)
                for verdict in reader.verdicts
            )
            for claim in ledger.bound_edit_counts
        ):
            raise OperatorReviewError(EDIT_COUNT_VERDICT_REQUIRED)
        return True
    with bound_reader_request_policy(request_allow_cloud):
        affirmed = run_reviewed_second_reader(
            second_reader,
            ledger=ledger,
            request_text=request_text,
            timeout_seconds=fields.reviewed_second_reader.timeout_seconds,
            owner_run_id=f"{parent_job_id}.reviewed-second-reader"[:256],
        )
    if not affirmed:
        raise OperatorReviewError("reviewed_second_reader_not_affirmed")
    return True


def fork_reviewed_child(
    composition: CorrectionProductionComposition,
    packet: ReviewedForkPacketFile | PlacementAcceptancePacket,
    *,
    evaluated_at: datetime,
    reviewer_id: str | None = None,
    second_reader: NegationJudgeCallable | None = None,
) -> ReviewedForkResult | PlacementDecisionResult:
    """Create one reviewed child job from re-verified parent evidence (create-only).

    Nothing here plans, audits or edits. The parent's bytes and states are never
    changed; its Qwen receipt stays with its own plan and is only named in lineage.
    """

    if isinstance(packet, PlacementAcceptancePacket):
        return _fork_accepted_placement(
            composition, packet, evaluated_at=evaluated_at, reviewer_id=reviewer_id
        )
    if not isinstance(composition, CorrectionProductionComposition):
        raise TypeError("correction composition is invalid")
    if not isinstance(packet, ReviewedForkPacketFile):
        raise TypeError("reviewed fork packet is invalid")
    from image_correction.verification_contracts import provider_lineage_identity

    try:
        provider_lineage_identity(packet.planner_provider_id)
    except ValueError as error:
        raise OperatorReviewError("fork planner provider identity is not allowlisted") from error
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise OperatorReviewError("fork evaluation time must include a timezone")
    if packet.reviewed_at.tzinfo is None or packet.reviewed_at.utcoffset() is None:
        raise OperatorReviewError("fork review time must include a timezone")
    if packet.reviewed_at > evaluated_at:
        raise OperatorReviewError("fork review time is in the future")
    if is_reserved_reviewer_id(packet.reviewer_id):
        raise OperatorReviewError("the automatic reviewer namespace is reserved")
    if not (packet.fork_confirmed and packet.reviewed_plan_confirmed and packet.rights_confirmed):
        raise OperatorReviewError("operator has not confirmed the complete fork scope")
    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise OperatorReviewError("resolved correction settings are invalid")
    settings = resolved.settings
    correction = settings.correction
    planner = settings.requirement_planner
    if planner is None or not planner.enabled or correction is None:
        raise OperatorReviewError("current requirement planner is unavailable")
    if correction.review.mode == "automatic":
        # A person-reviewed child would freeze the automatic mode and rest at plan
        # review, a human exit automatic mode never has (R-074); refused before any write.
        raise OperatorReviewError(AUTOMATIC_REVIEWED_FORK_UNAVAILABLE)
    store = composition.runtime.store
    if store.placement_for_parent(packet.parent_job_id) is not None:
        raise OperatorReviewError("placement proposals refuse caller-supplied reviewed plans")
    parent_job = store.get_job(packet.parent_job_id)
    if (
        parent_job is None
        or parent_job.actor_id != packet.parent_actor_id
        or parent_job.etag != packet.parent_expected_etag
    ):
        raise OperatorReviewError("fork parent is not at the reviewed state and ETag")
    has_bundle = any(
        item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        for item in store.artifacts_for_job(packet.parent_job_id)
    )
    reviewable = (parent_job.state is CorrectionJobState.AWAITING_PLAN_REVIEW and has_bundle) or (
        parent_job.state is CorrectionJobState.NEEDS_REVIEW
        and parent_job.reason_code == _PARENT_NEEDS_REVIEW_REASON
        and not has_bundle
    )
    if not reviewable:
        raise OperatorReviewError("fork parent is not at a reviewable planning state")
    parent = _load_parent_evidence(
        composition,
        resolved,
        parent_job_id=packet.parent_job_id,
        actor_id=packet.parent_actor_id,
        evidence_sha256=packet.parent_evidence_sha256,
        evaluated_at=evaluated_at,
        allow_reviewed_ledger=packet.reviewed_ledger is not None,
    )
    ledger = parent.ledger
    ledger_review = None
    authority = None
    if packet.reviewed_ledger is not None:
        try:
            require_qwen_failure_proof(
                reason_codes=parent.lineage_parent.failure_codes,
                ledger=parent.ledger,
                attempts=parent.planner_attempts,
                qwen_provider=configured_planner_identity(resolved)[0],
                qwen_model=configured_planner_identity(resolved)[1],
            )
            original, enhanced = request_prompt_envelopes(parent.assets.request)
            ledger = construct_reviewed_ledger(
                packet.reviewed_ledger,
                original=original,
                enhanced=enhanced,
                settings=planner,
                policy=parent.assets.request.policy,
                provider_id=packet.planner_provider_id,
                edit_instruction=parent.assets.request.edit_instruction,
            )
            ledger_review = ReviewedLedgerLineage(
                source=cast(
                    Literal["stronger_model_simulation", "reviewer_corrected"], packet.ledger_source
                ),
                planner_provider_id=packet.planner_provider_id,
                planner_model_id=packet.planner_model_id,
                reviewer_id=packet.reviewer_id,
                parent_expected_etag=packet.parent_expected_etag,
                parent_attempts=parent.planner_attempts,
                proposal=packet.reviewed_ledger,
                child_ledger_id=ledger.ledger_id,
                child_ledger_sha256=ledger.sha256,
            )
        except ReviewedLedgerError as error:
            raise OperatorReviewError(str(error)) from error
        except (TypeError, ValueError) as error:
            raise OperatorReviewError("ledger_proposal_invalid") from error
    if ledger is None:
        raise OperatorReviewError("ledger_replacement_required")
    if ledger_review is not None:
        claude = resolved.settings.claude
        affirmed = require_reviewed_second_reader(
            planner,
            ledger,
            request_text=original.raw_content,
            parent_job_id=packet.parent_job_id,
            second_reader=second_reader if second_reader is not None else composition.second_reader,
            request_allow_cloud=parent.assets.request.policy.allow_cloud is True,
            count_reader_model=None if claude is None else claude.model_id,
        )
        required = planner.language_fields.mode == "required"
        ledger_review = ledger_review.model_copy(
            update={
                "authority_basis": "fields_v1" if required else None,
                "second_reader_affirmed": affirmed and required,
            }
        )
        authority = reviewed_authority_from_lineage(ledger_review)
    if packet.plan_source is ReviewedPlanSource.QWEN_LIVE_PARENT and (
        not same_stored_identity(packet.planner_provider_id, LOCAL_PLANNER_PROVIDER_ID)
        or packet.planner_model_id != configured_planner_identity(resolved)[1]
    ):
        raise OperatorReviewError("an unchanged Qwen fork must name the configured Qwen identity")
    if (
        packet.plan_source is ReviewedPlanSource.STRONGER_MODEL_SIMULATION
        and is_configured_planner_model(resolved, packet.planner_model_id)
    ):
        raise OperatorReviewError("a simulation must name a model other than the configured Qwen")
    # A child is created only for the first route that can serve it (checked once the
    # reviewed plan is known); registration repeats the check for the actual cursor.
    _require_selected_route(
        composition,
        resolved,
        service_id=packet.service_id,
        capability_id=packet.capability_id,
        candidate_index=0,
        placement=False,
    )
    reference_bundle = _load_reference_bundle(resolved, packet.reference_bundle_path)
    if reference_bundle is not None and (
        reference_bundle.ledger_id != ledger.ledger_id
        or reference_bundle.ledger_sha256
        != reference_bundle_digest(ledger.model_dump(mode="python"))
    ):
        raise OperatorReviewError("reference bundle is bound to another requirement ledger")
    child_request = _child_request(parent, packet, reference_bundle, resolved=resolved)
    try:
        from image_correction.requirement_runtime import configured_store_transfer_policy

        destination = DurableCorrectionRuntime.bind_references(
            child_request,
            reference_bundle,
            cloud_editor=settings.editor.route_uses_cloud_boundary(packet.service_id),
            evaluated_at=evaluated_at,
            transfer_reader_policy=configured_store_transfer_policy(resolved, index=False),
        )
    except (CorrectionRuntimeError, ReferencePipelineError) as error:
        raise OperatorReviewError(
            f"child reference rights refused: {error.reason_code.value}"
        ) from error
    context = _reference_context(destination.correction_request, destination)
    try:
        plan = AuditPlan.validate_payload(packet.reviewed_plan, context=context)
    except (TypeError, ValueError) as error:
        raise OperatorReviewError("reviewed plan is invalid for the child request") from error
    if _plan_reference_scope(plan) != _destination_reference_scope(destination):
        raise OperatorReviewError("reviewed plan references differ from destination rights")
    _require_first_eligible_route(
        composition,
        resolved,
        job=None,
        service_id=packet.service_id,
        candidate_index=0,
        placement=False,
        preservation_mode=child_request.policy.preservation_mode,
        global_edit=any(item.kind is RegionKind.GLOBAL for item in plan.regions),
        global_removal=child_request.policy.attested_global_removal
        and plan_has_global_removal(plan),
    )
    if ledger_review is not None:
        try:
            require_reviewed_negative_operations(
                ledger, plan, original=original, settings=planner, authority=authority
            )
        except ReviewedLedgerError as error:
            raise OperatorReviewError(str(error)) from error
    try:
        bundle = CorrectionReviewBundle(
            request_id=child_request.request_id,
            original_prompt_id=ledger.original_prompt_id,
            original_prompt_sha256=ledger.original_prompt_sha256,
            enhanced_prompt_id=ledger.enhanced_prompt_id,
            enhanced_prompt_sha256=ledger.enhanced_prompt_sha256,
            source_image_id=child_request.source_image_id,
            source_sha256=child_request.source_sha256,
            policy_sha256=policy_sha256(child_request.policy),
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=canonical_plan_sha256(plan),
            audit_plan=plan,
            reconciliation=reconcile_audit_plan(ledger, plan),
            qwen_live_receipt=None,
        )
    except (TypeError, ValueError) as error:
        raise OperatorReviewError(
            "reviewed plan is not an authorized edit for the parent ledger"
        ) from error
    try:
        ledger_fields: dict[str, Any] = (
            {} if ledger_review is None else {"ledger_review": ledger_review}
        )
        lineage = ReviewedPlanLineage(
            schema_version="reviewed-plan-lineage-v1"
            if ledger_review is None
            else "reviewed-plan-lineage-v3",
            lineage_id=packet.lineage_id,
            parent=parent.lineage_parent,
            child=LineageChild(
                job_id=child_request.request_id,
                actor_id=packet.parent_actor_id,
                request_sha256=correction_request_sha256(
                    child_request,
                    source_bytes=parent.assets.source_bytes,
                    reference_bundle=reference_bundle,
                ),
                policy_sha256=bundle.policy_sha256,
                config_sha256=runtime_config_sha256(resolved),
                service_id=packet.service_id,
                capability_id=packet.capability_id,
                reference_bundle_sha256=destination.bundle_sha256,
                expires_at=destination.expires_at,
            ),
            plan_source=packet.plan_source,
            planner_provider_id=packet.planner_provider_id,
            planner_model_id=packet.planner_model_id,
            reviewer_id=packet.reviewer_id,
            reviewed_at=packet.reviewed_at,
            plan_sha256=bundle.audit_plan_sha256,
            semantic_content_sha256=semantic_content_sha256(plan),
            references=_lineage_references(destination),
            **ledger_fields,
        )
        payload = encode_lineage(lineage)
    except (TypeError, ValueError) as error:
        raise OperatorReviewError("reviewed fork lineage is invalid") from error
    try:
        child, created = composition.runtime.submit_reviewed_fork(
            child_request,
            actor_id=packet.parent_actor_id,
            source_bytes=parent.assets.source_bytes,
            source_media_type=parent.assets.source_record.media_type,
            reference_bundle=reference_bundle,
            idempotency_key=packet.child_idempotency_key,
            evaluated_at=evaluated_at,
            lineage_payload=payload,
            review_bundle=bundle,
            parent_expected_etag=packet.parent_expected_etag,
        )
    except (CorrectionRuntimeError, CorrectionJobStoreError) as error:
        raise OperatorReviewError("reviewed child import was refused") from error
    return ReviewedForkResult(
        child_job_id=child.job_id,
        child_etag=child.etag,
        child_state=child.state,
        review_bundle_sha256=hashlib.sha256(bundle.model_dump_json().encode("utf-8")).hexdigest(),
        plan_sha256=bundle.audit_plan_sha256,
        semantic_content_sha256=lineage.semantic_content_sha256,
        lineage_sha256=lineage_sha256(lineage),
        created=created,
    )


def _replans_placement(resolved: ResolvedRuntimeSettings) -> bool:
    """Decision 287a ``replan``: an automatic ADD job may run every route of the chain."""

    correction = resolved.settings.correction
    automatic_add = None if correction is None else correction.review.automatic_add
    return (
        automatic_add is not None
        and automatic_add.enabled
        and automatic_add.placement_fallback == "replan"
    )


def _placement_route_index(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    job: DurableCorrectionJob,
) -> int:
    """The route whose placement artifacts bind the job now (0 unless re-planning)."""

    kinds = frozenset(item.kind for item in composition.runtime.store.artifacts_for_job(job.job_id))
    return active_placement_route(job, kinds, replan=_replans_placement(resolved))


def _route_window(
    resolved: ResolvedRuntimeSettings,
    *,
    placement: bool,
    replan: bool = False,
    chain: tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    """Routes the coordinator may run for this job (mirrors ``_eligible_routes``).

    ``replan`` (decision 287a) marks an automatic ADD job whose fallback routes each get
    their own re-planned selection; an F4 placement child always keeps route 0 only.
    ``chain`` is the job's own ordered chain (``_job_route_chain``: reordered for a masked
    job, decision 384); without it the configured chain applies.
    """

    correction = resolved.settings.correction
    if correction is None:
        raise OperatorReviewError("human-reviewed editor route is not selected")
    window = correction.candidate_policy.route_chain if chain is None else chain
    return window[:1] if placement and not replan else window


def _job_route_chain(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    job_id: str,
) -> tuple[str, ...]:
    """The job's route chain in the order the coordinator runs it (decision 384)."""

    return job_route_chain(
        resolved,
        composition.runtime.store,
        job_id,
        load_capabilities=_load_route_capabilities,
    )


def _first_eligible_service_id(
    resolved: ResolvedRuntimeSettings,
    *,
    candidate_index: int,
    placement: bool,
    preservation_mode: str | None,
    global_edit: bool,
    supports_pixel_exact: Callable[[str], bool] | None = None,
    replan: bool = False,
    editor_placed: bool = False,
    mask_free: Callable[[str], bool] | None = None,
    chain: tuple[str, ...] | None = None,
    global_removal: bool = False,
) -> str | None:
    """The route the coordinator will run first: same predicate, routes from the cursor.

    Capabilities are read lazily and only under ``pixel_exact`` or an editor-placed plan,
    the only cases in which they decide eligibility, so an unrelated later route cannot
    block an earlier one. An editor-placed plan (289a) runs only on a route whose qualified
    capability sends no mask, and a capacity-one route (decision 300) serves only an
    editor-placed plan, a configured fact read for every job; the shared
    ``route_ineligibility`` decides both.
    """

    correction = resolved.settings.correction
    if correction is None:
        raise OperatorReviewError("human-reviewed editor route is not selected")
    window = _route_window(resolved, placement=placement, replan=replan, chain=chain)
    read_capability = supports_pixel_exact or (
        lambda sid: _load_route_capabilities(resolved, sid).supports_pixel_exact
    )
    read_mask_free = mask_free or (
        lambda sid: _load_route_capabilities(resolved, sid).mask_transport is MaskTransport.NONE
    )
    facts: list[RouteFacts] = []
    for index, sid in enumerate(window):
        strategy = PreservationStrategyName(correction.preservation[sid].strategy)
        # Routes before the cursor are never read; their entries only keep indices aligned.
        current = index >= candidate_index
        facts.append(
            RouteFacts(
                strategy,
                read_capability(sid) if current and preservation_mode == "pixel_exact" else False,
                read_mask_free(sid) if current and (editor_placed or global_removal) else False,
                resolved.settings.route_serves_editor_placed_only(sid),
            )
        )
        if (
            current
            and first_eligible_route_index(
                facts,
                start=index,
                preservation_mode=preservation_mode,
                global_edit=global_edit,
                editor_placed=editor_placed,
                global_removal=global_removal,
            )
            == index
        ):
            return sid
    return None


def _require_first_eligible_route(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    *,
    job: DurableCorrectionJob | None,
    service_id: str,
    candidate_index: int,
    placement: bool,
    preservation_mode: str,
    global_edit: bool,
    replan: bool = False,
    editor_placed: bool = False,
    chain: tuple[str, ...] | None = None,
    global_removal: bool = False,
) -> None:
    """Authorize only the first route that can serve the job; none ends it unsupported."""

    first = _first_eligible_service_id(
        resolved,
        candidate_index=candidate_index,
        placement=placement,
        preservation_mode=preservation_mode,
        global_edit=global_edit,
        replan=replan,
        editor_placed=editor_placed,
        chain=chain,
        global_removal=global_removal,
    )
    if first is None:
        if job is not None:
            # No route can ever serve this job: it ends unsupported instead of parking.
            composition.runtime.store.transition(
                job.job_id,
                CorrectionJobState.FAILED,
                expected_etag=job.etag,
                reason_code=CANDIDATE_ROUTE_UNSUPPORTED,
            )
        raise OperatorReviewError("no configured route can serve the requested preservation")
    if first != service_id:
        raise OperatorReviewError("human-reviewed editor route is not the first eligible route")


def _require_selected_route(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    *,
    service_id: str,
    capability_id: str,
    candidate_index: int,
    placement: bool,
    replan: bool = False,
    chain: tuple[str, ...] | None = None,
) -> EditorCapabilities:
    settings = resolved.settings
    window = _route_window(resolved, placement=placement, replan=replan, chain=chain)
    if candidate_index < 0 or service_id not in window[candidate_index:]:
        raise OperatorReviewError("human-reviewed editor route is not selected")
    selected = settings.editor.services.get(service_id)
    if selected is None or not selected.enabled:
        raise OperatorReviewError("human-reviewed editor route is unavailable")
    capability = _load_route_capabilities(resolved, service_id)
    if (
        composition.route_capability_ids.get(service_id) != capability_id
        or capability.capability_id != capability_id
    ):
        raise OperatorReviewError("human-reviewed editor capability changed")
    return capability


def _reference_context(
    request: CorrectionRequest,
    references: BoundReferenceContext,
    *,
    editor_placed: bool = False,
) -> AuditPlanValidationContext:
    """Validation context whose reference scope is exactly the destination rights."""

    scope = _destination_reference_scope(references)
    return AuditPlanValidationContext(
        original_prompt=request.original_prompt,
        policy=request.policy,
        reference_ids=frozenset(scope),
        reference_requirement_allowlist={key: frozenset(value) for key, value in scope.items()},
        editor_placed_permitted=editor_placed,
        attested_requirement_ids=_bound_attested_ids(request),
    )


def _bound_attested_ids(request: CorrectionRequest | CorrectionRequestV06) -> frozenset[str]:
    """The attested requirement ids the request digest binds (decision 943), else none.

    Read only when the request's policy carries ``attested_global_removal``; the ids come from the
    hash-checked metadata text, never from the flag. An edit-flow request has none, so a stored
    whole-image removal plan stays refused there.
    """

    if not request.policy.attested_global_removal:
        return frozenset()
    try:
        facts = bound_attested_violations(request.upstream_metadata)
    except ObservationAuditError as error:
        raise OperatorReviewError("the request's attested violations are not bound") from error
    return frozenset(item.requirement_id for item in facts)


def _editor_placed_deployment(resolved: ResolvedRuntimeSettings) -> bool:
    """Whether the configured automatic ADD mode lets the editor place objects (289a)."""

    correction = resolved.settings.correction
    return correction is not None and correction.editor_placed_mode


def _destination_reference_scope(references: BoundReferenceContext) -> dict[str, set[str]]:
    scope: dict[str, set[str]] = {}
    for binding in references.destination_bindings:
        scope.setdefault(binding.reference_asset_id, set()).add(binding.requirement_id)
    return scope


def _plan_reference_scope(plan: AuditPlan) -> dict[str, set[str]]:
    scope: dict[str, set[str]] = {}
    for edit in plan.edits:
        for reference_id in edit.reference_ids:
            scope.setdefault(reference_id, set()).update(edit.requirement_ids)
    return scope


def _lineage_references(references: BoundReferenceContext) -> tuple[LineageReference, ...]:
    grouped: dict[str, list[Any]] = {}
    for binding in references.destination_bindings:
        grouped.setdefault(binding.reference_asset_id, []).append(binding)
    result: list[LineageReference] = []
    for asset_id in sorted(grouped):
        items = grouped[asset_id]
        identities = {(item.reference_version_id, item.reference_sha256) for item in items}
        if len(identities) != 1:
            raise OperatorReviewError("one reference asset has conflicting frozen versions")
        version_id, digest = identities.pop()
        result.append(
            LineageReference(
                reference_asset_id=asset_id,
                reference_version_id=version_id,
                reference_sha256=digest,
                binding_ids=tuple(sorted({item.binding_id for item in items})),
                requirement_ids=tuple(sorted({item.requirement_id for item in items})),
            )
        )
    return tuple(result)


def _lineage_record(
    composition: CorrectionProductionComposition, job_id: str
) -> CorrectionArtifactRecord | None:
    records = [
        item
        for item in composition.runtime.store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    lineage = [
        item
        for item in records
        if item.media_type
        in {LINEAGE_MEDIA_TYPE, PLACEMENT_LINEAGE_MEDIA_TYPE, LEDGER_LINEAGE_MEDIA_TYPE}
    ]
    if not lineage:
        return None
    if len(records) != 1:
        raise OperatorReviewError("reviewed child planning evidence is ambiguous")
    return lineage[0]


def _verify_child_lineage(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    *,
    job: DurableCorrectionJob,
    decision: HumanPlanReview,
    bundle: CorrectionReviewBundle,
    assets: CorrectionRequestAssets,
    lineage_record: CorrectionArtifactRecord,
    evaluated_at: datetime,
) -> ReviewedPlanLineage:
    """Re-verify a child's lineage, its own bindings and its parent's durable evidence."""

    if bundle.qwen_live_receipt is not None or bundle.audit_receipt is not None:
        raise OperatorReviewError("a reviewed child cannot carry a copied audit receipt")
    payload = composition.runtime.store.read_artifact(lineage_record.artifact_id)
    try:
        lineage = decode_lineage(payload)
        canonical = encode_lineage(lineage)
    except (TypeError, ValueError) as error:
        raise OperatorReviewError("reviewed fork lineage is invalid") from error
    if canonical != payload:
        raise OperatorReviewError("reviewed fork lineage is not canonical")
    child = lineage.child
    if (
        child.job_id != job.job_id
        or child.actor_id != job.actor_id
        or child.request_sha256 != job.request_sha256
        or child.config_sha256 != runtime_config_sha256(resolved)
        or child.service_id != decision.service_id
        or child.capability_id != decision.capability_id
        or child.policy_sha256 != bundle.policy_sha256
        or child.reference_bundle_sha256 != assets.references.bundle_sha256
        or child.expires_at != assets.references.expires_at
    ):
        raise OperatorReviewError("reviewed fork lineage does not bind this child route")
    if (
        lineage.plan_sha256 != bundle.audit_plan_sha256
        or lineage.semantic_content_sha256 != semantic_content_sha256(bundle.audit_plan)
        or lineage.admitted_ledger_sha256 != bundle.ledger_sha256
        or lineage.admitted_ledger_id != bundle.ledger.ledger_id
    ):
        raise OperatorReviewError("reviewed fork lineage does not bind the stored plan")
    if lineage.references != _lineage_references(assets.references):
        raise OperatorReviewError("reviewed fork lineage references changed")
    if lineage.reviewer_id != decision.reviewer_id or decision.reviewed_at < lineage.reviewed_at:
        raise OperatorReviewError("reviewed fork reviewer or review time changed")
    if lineage.placement_proposal_id is not None:
        _verify_placement_lineage(composition, lineage, evaluated_at=evaluated_at)
        return lineage

    if lineage.plan_source is ReviewedPlanSource.STRONGER_MODEL_SIMULATION and (
        is_configured_planner_model(resolved, lineage.planner_model_id)
    ):
        raise OperatorReviewError("a simulation must name a model other than the configured Qwen")
    parent = _load_parent_evidence(
        composition,
        resolved,
        parent_job_id=lineage.parent.job_id,
        actor_id=job.actor_id,
        evidence_sha256=lineage.parent.evidence_sha256,
        evaluated_at=evaluated_at,
        allow_reviewed_ledger=lineage.ledger_review is not None,
    )
    if parent.lineage_parent != lineage.parent:
        raise OperatorReviewError("reviewed fork parent evidence changed")
    if lineage.ledger_review is not None:
        review = lineage.ledger_review
        planner = resolved.settings.requirement_planner
        if (
            planner is None
            or not planner.enabled
            or review.parent_attempts != parent.planner_attempts
            or review.parent_expected_etag != parent.job.etag
            or parent.job.state is not CorrectionJobState.NEEDS_REVIEW
            or parent.job.reason_code != _PARENT_NEEDS_REVIEW_REASON
            or parent.job.cancel_requested
        ):
            raise OperatorReviewError("ledger_parent_proof_changed")
        try:
            require_qwen_failure_proof(
                reason_codes=parent.lineage_parent.failure_codes,
                ledger=parent.ledger,
                attempts=parent.planner_attempts,
                qwen_provider=configured_planner_identity(resolved)[0],
                qwen_model=configured_planner_identity(resolved)[1],
            )
            original, enhanced = request_prompt_envelopes(parent.assets.request)
            computed = construct_reviewed_ledger(
                review.proposal,
                original=original,
                enhanced=enhanced,
                settings=planner,
                policy=parent.assets.request.policy,
                provider_id=review.planner_provider_id,
                edit_instruction=parent.assets.request.edit_instruction,
            )
        except (TypeError, ValueError) as error:
            raise OperatorReviewError("ledger_reverification_failed") from error
        legacy = review.authority_basis is None
        if not reviewed_child_matches(
            computed,
            bundle.ledger,
            legacy=legacy,
            child_sha256=review.child_ledger_sha256,
        ):
            raise OperatorReviewError("ledger_lineage_binding_mismatch")
        try:
            require_reviewed_negative_operations(
                computed,
                bundle.audit_plan,
                original=original,
                settings=planner,
                authority=reviewed_authority_from_lineage(review),
            )
        except ReviewedLedgerError as error:
            raise OperatorReviewError(str(error)) from error
    return lineage


def _load_parent_evidence(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    *,
    parent_job_id: str,
    actor_id: str,
    evidence_sha256: str,
    evaluated_at: datetime,
    allow_reviewed_ledger: bool = False,
) -> _ParentEvidence:
    """Rebuild the parent's lineage record from its immutable durable artifacts."""

    store = composition.runtime.store
    job = store.get_job(parent_job_id)
    if job is None or job.actor_id != actor_id:
        raise OperatorReviewError("fork parent job or actor changed")
    if job.request_sha256 != _request_hash(composition, parent_job_id):
        raise OperatorReviewError("fork parent request hash changed")
    records = store.artifacts_for_job(parent_job_id)
    planning = [item for item in records if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE]
    bundles = [item for item in records if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE]
    if any(
        item.media_type
        in {LINEAGE_MEDIA_TYPE, PLACEMENT_LINEAGE_MEDIA_TYPE, LEDGER_LINEAGE_MEDIA_TYPE}
        for item in planning
    ):
        raise OperatorReviewError("a reviewed child cannot be the parent of another fork")
    try:
        assets = composition.runtime.load_request_assets(
            parent_job_id, cloud_editor=False, evaluated_at=evaluated_at
        )
    except CorrectionRuntimeError as error:
        raise OperatorReviewError("fork parent request evidence is invalid") from error
    request = assets.request
    if (
        assets.references.destination_bindings
        or request.explicit_reference_ids
        or (isinstance(request, CorrectionRequestV06) and request.reference_bundle is not None)
    ):
        raise OperatorReviewError("a fork parent must be planned without references")
    context = AuditPlanValidationContext(
        original_prompt=request.original_prompt, policy=request.policy
    )

    if bundles:
        if len(bundles) != 1 or bundles[0].sha256 != evidence_sha256:
            raise OperatorReviewError("fork parent review bundle is missing or changed")
        _, bundle = _durable_review_bundle(composition, parent_job_id, evidence_sha256, context)
        try:
            composition.registry.resolve_review_bundle(
                parent_job_id,
                actor_id=actor_id,
                expected_bundle_sha256=evidence_sha256,
                audit_context=context,
            )
        except (RuntimeError, ValueError) as error:
            raise OperatorReviewError("fork parent review evidence is untrusted") from error
        if bundle.audit_receipt is not None:
            # Decision 555 reported gap: the lineage record keeps the v1 Qwen receipt only, so a
            # reviewed fork of a Claude- or Gemini-audited plan is refused with a fixed reason.
            raise OperatorReviewError("fork_parent_audit_provider_unsupported")
        _verify_qwen_live_receipt(resolved, bundle, request.output_dir)
        receipt = bundle.qwen_live_receipt
        assert receipt is not None  # _verify_qwen_live_receipt refuses a missing receipt
        lineage_parent = LineageParent(
            job_id=parent_job_id,
            actor_id=actor_id,
            request_sha256=job.request_sha256,
            state="awaiting_plan_review",
            evidence_kind="plan_review_bundle",
            evidence_sha256=evidence_sha256,
            output_dir=request.output_dir,
            ledger_id=bundle.ledger.ledger_id,
            ledger_sha256=bundle.ledger_sha256,
            plan_sha256=bundle.audit_plan_sha256,
            semantic_content_sha256=semantic_content_sha256(bundle.audit_plan),
            qwen_model_id=receipt.model_id,
            qwen_receipt=receipt,
            failure_codes=(),
        )
        return _ParentEvidence(job, assets, bundle.ledger, lineage_parent)
    if len(planning) != 1 or planning[0].sha256 != evidence_sha256:
        raise OperatorReviewError("fork parent planning evidence is missing or changed")
    if planning[0].media_type != "application/json":
        raise OperatorReviewError("fork parent planning evidence has an unknown media type")
    outcome = _parent_failure_outcome(
        store.read_artifact(planning[0].artifact_id),
        parent_job_id,
        allow_reviewed_ledger=allow_reviewed_ledger,
    )
    ledger = outcome.ledger
    attempts = outcome.planner_attempts if ledger is None else ledger.planner_attempts
    if any(attempt.model_id != configured_planner_identity(resolved)[1] for attempt in attempts):
        raise OperatorReviewError("fork parent was planned by another Qwen model")
    lineage_parent = LineageParent(
        job_id=parent_job_id,
        actor_id=actor_id,
        request_sha256=job.request_sha256,
        state="needs_review",
        evidence_kind="planning_evidence",
        evidence_sha256=evidence_sha256,
        output_dir=request.output_dir,
        ledger_id=None if ledger is None else ledger.ledger_id,
        ledger_sha256=None if ledger is None else ledger.sha256,
        plan_sha256=outcome.audit_plan_sha256,
        semantic_content_sha256=None,
        qwen_model_id=configured_planner_identity(resolved)[1],
        qwen_receipt=None,
        failure_codes=outcome.reason_codes,
    )
    return _ParentEvidence(job, assets, ledger, lineage_parent, attempts)


def _parent_failure_outcome(
    payload: bytes, job_id: str, *, allow_reviewed_ledger: bool = False
) -> PreEditorOutcome:
    """Decode a parent's stopped planning outcome; only a trusted ledger may be reused."""

    raw = _strict_json(payload)
    if not isinstance(raw, dict) or (raw.get("ledger") is None and not allow_reviewed_ledger):
        raise OperatorReviewError("a failed parent without a trusted ledger cannot be forked")
    try:
        ledger = (
            None if raw.get("ledger") is None else RequirementLedger.model_validate(raw["ledger"])
        )
        outcome = PreEditorOutcome.model_validate({**raw, "ledger": ledger})
    except (TypeError, ValueError) as error:
        raise OperatorReviewError("fork parent planning evidence is invalid") from error
    if (
        outcome.status is not PreEditorStatus.NEEDS_REVIEW
        or outcome.request_id != job_id
        or outcome.review_bundle is not None
        or outcome.placement_proposal is not None
        or (
            ledger is not None
            and (
                ledger.contract_version != LEDGER_CONTRACT_VERSION
                or ledger.upgraded_from_version is not None
            )
        )
        or (
            not allow_reviewed_ledger
            and (
                ledger is None
                or ledger.status is not LedgerStatus.COMPLETE
                or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            )
        )
    ):
        raise OperatorReviewError("a failed parent without a trusted ledger cannot be forked")
    return outcome


def _child_request(
    parent: _ParentEvidence,
    packet: ReviewedForkPacketFile,
    reference_bundle: FrozenReferenceBundle | None,
    *,
    resolved: ResolvedRuntimeSettings,
) -> CorrectionRequest | CorrectionRequestV06:
    """Derive the child request; only identity, output and reference choice change."""

    request = parent.assets.request
    if packet.child_job_id == request.request_id or packet.child_output_dir == request.output_dir:
        raise OperatorReviewError("a reviewed child needs its own job and output directory")
    payload = request.model_dump(mode="python")
    payload["request_id"] = packet.child_job_id
    payload["output_dir"] = packet.child_output_dir
    payload["explicit_reference_ids"] = packet.explicit_reference_ids
    child: CorrectionRequest | CorrectionRequestV06
    try:
        if isinstance(request, CorrectionRequestV06):
            payload["reference_bundle"] = (
                None
                if reference_bundle is None
                else ReferenceBundleIdentity(
                    bundle_id=reference_bundle.bundle_id,
                    snapshot_id=reference_bundle.snapshot_id,
                    sha256=reference_bundle.bundle_sha256,
                )
            )
            upgraded = CorrectionRequestV06.model_validate(payload)
            if upgraded.prompt_evidence.original != request.prompt_evidence.original:
                raise OperatorReviewError("child prompt identity differs from the parent ledger")
            child = upgraded
        else:
            if reference_bundle is not None or packet.explicit_reference_ids:
                raise OperatorReviewError("reviewed references require a schema 0.6 parent")
            child = CorrectionRequest.model_validate(payload)
    except ValueError as error:
        raise OperatorReviewError("reviewed child request is invalid") from error
    # Compare normalized, link-resolved destinations, not the packet's spelling.
    # Validation resolves only; it creates no run directory on a refused fork.
    try:
        parent_path = resolved.project_paths.resolve(
            request.output_dir, approved_directories=_PACKET_DIRECTORIES
        )
        child_path = resolved.project_paths.resolve(
            child.output_dir, approved_directories=_PACKET_DIRECTORIES
        )
    except (OSError, ValueError) as error:
        raise OperatorReviewError("reviewed child output path is invalid") from error
    if child_path == parent_path:
        raise OperatorReviewError("a reviewed child needs its own job and output directory")
    return child


def _load_reference_bundle(
    resolved: ResolvedRuntimeSettings, path: str | None
) -> FrozenReferenceBundle | None:
    if path is None:
        return None
    correction = resolved.settings.correction
    if correction is None:
        raise OperatorReviewError("correction service is not configured")
    maximum = correction.service.max_metadata_bytes
    try:
        resolved_path = resolved.project_paths.resolve(
            path, approved_directories=_PACKET_DIRECTORIES, require_exists=True
        )
        with resolved_path.open("rb") as stream:
            payload = read_at_most(stream, maximum + 1)
    except (OSError, ValueError) as error:
        raise OperatorReviewError("reviewed reference bundle is unavailable") from error
    if not payload or len(payload) > maximum:
        raise OperatorReviewError("reviewed reference bundle exceeds the configured bound")
    _strict_json(payload)
    try:
        return validate_json_bounded(
            FrozenReferenceBundle, payload, strict=True, max_depth=MAX_STORED_JSON_DEPTH
        )
    except ValueError as error:
        raise OperatorReviewError("reviewed reference bundle is invalid") from error


def _load_reference_images(
    resolved: ResolvedRuntimeSettings,
    requested: tuple[ReviewedReferenceImage, ...],
    references: BoundReferenceContext,
) -> dict[str, ReferenceImageEvidence]:
    """Load exactly the destination projection's bytes and prove their frozen hashes."""

    correction = resolved.settings.correction
    if correction is None:
        raise OperatorReviewError("correction service is not configured")
    digests: dict[str, set[str]] = {}
    for entry in references.editor_references:
        digests.setdefault(entry.reference_asset_id, set()).add(entry.reference_sha256)
    asset_ids = [item.reference_asset_id for item in requested]
    if len(asset_ids) != len(set(asset_ids)) or set(asset_ids) != set(digests):
        raise OperatorReviewError("reviewed reference images differ from the destination rights")
    service = correction.service
    images: dict[str, ReferenceImageEvidence] = {}
    for item in requested:
        expected = digests[item.reference_asset_id]
        if len(expected) != 1:
            raise OperatorReviewError("one reference asset has conflicting frozen hashes")
        try:
            path = resolved.project_paths.resolve(
                item.path,
                approved_directories=_REFERENCE_IMAGE_DIRECTORIES,
                require_exists=True,
            )
            with path.open("rb") as stream:
                data = read_at_most(stream, service.max_image_bytes + 1)
        except (OSError, ValueError) as error:
            raise OperatorReviewError("reviewed reference image is unavailable") from error
        if not data or len(data) > service.max_image_bytes:
            raise OperatorReviewError("reviewed reference image exceeds the configured bound")
        if hashlib.sha256(data).hexdigest() not in expected:
            raise OperatorReviewError("reviewed reference image differs from its frozen hash")
        try:
            read_encoded_image_header(data, max_image_pixels=service.max_image_pixels)
            require_single_frame_image(data)
            images[item.reference_asset_id] = ReferenceImageEvidence(
                reference_asset_id=item.reference_asset_id,
                image_id=item.image_id,
                data=data,
            )
        except ValueError as error:
            raise OperatorReviewError("reviewed reference image is not a bounded image") from error
    return images


def _durable_review_bundle(
    composition: CorrectionProductionComposition,
    job_id: str,
    expected_bundle_sha256: str,
    context: AuditPlanValidationContext,
) -> tuple[CorrectionArtifactRecord, CorrectionReviewBundle]:
    current = composition.runtime.store.get_job(job_id)
    resolved = composition.resolved
    # Decision 287a: an automatic ADD job re-planned for route k binds route k's own bundle.
    replanned = (
        current is not None
        and isinstance(resolved, ResolvedRuntimeSettings)
        and _placement_route_index(composition, resolved, current) > 0
    )
    if replanned:
        assert current is not None
        try:
            facts = composition.registry.automatic_placement_facts(
                job_id, actor_id=current.actor_id
            )
            if facts is None:
                raise OperatorReviewError("re-planned placement evidence is unavailable")
            records: tuple[CorrectionArtifactRecord, ...] = (
                replan_bundle_artifact(
                    composition.runtime.store, job_id, plan_sha256=facts.derived.plan_sha256
                ),
            )
        except (AutomaticPlacementError, ReviewedAuthorizationError):
            raise OperatorReviewError("human-reviewed bundle is missing or changed") from None
    else:
        records = tuple(
            item
            for item in composition.runtime.store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        )
    if len(records) != 1 or records[0].sha256 != expected_bundle_sha256:
        raise OperatorReviewError("human-reviewed bundle is missing or changed")
    raw = _strict_json(composition.runtime.store.read_artifact(records[0].artifact_id))
    if not isinstance(raw, dict):
        raise OperatorReviewError("stored review bundle is invalid")
    try:
        typed = dict(raw)
        typed["ledger"] = RequirementLedger.model_validate(raw["ledger"])
        job = composition.runtime.store.get_job(job_id)
        if job is None:
            raise ValueError("reviewed job is unavailable")
        typed["audit_plan"] = AuditPlan.validate_payload(
            raw["audit_plan"],
            context=context,
            placement_authority=composition.registry.resolve_placement(
                job_id, actor_id=job.actor_id
            ),
        )
        typed["reconciliation"] = ObservationReconciliation.model_validate(raw["reconciliation"])
        restore_stored_count_authority(
            raw.get("prompt_count_authority"),
            plan=typed["audit_plan"],
            ledger=typed["ledger"],
            job_id=job_id,
            resolved=resolved,
            allow_cloud=context.policy.allow_cloud is True,
        )
        bundle = CorrectionReviewBundle.model_validate(typed)
    except (KeyError, TypeError, ValueError) as error:
        raise OperatorReviewError("stored review bundle cannot be revalidated") from error
    return records[0], bundle


def _configured_audit(resolved: ResolvedRuntimeSettings) -> ConfiguredAuditIdentity:
    """The verifying profile's audit identity (its own provider, never a receipt's claim)."""

    try:
        return configured_audit_identity(resolved)
    except AuditReceiptError as error:
        raise OperatorReviewError(str(error)) from error


def _plan_source(resolved: ResolvedRuntimeSettings, audit_source: str) -> PlannerEvidenceSource:
    """The provenance source of a plan of this audit, if the profile gives it plan authority."""

    return planner_evidence_source(
        audit_source, attesting_providers=resolved.settings.verification.attesting_providers
    )


def _verify_qwen_live_receipt(
    resolved: ResolvedRuntimeSettings,
    bundle: CorrectionReviewBundle,
    output_dir: str,
) -> AuditReceiptView:
    # B4b: a bundle whose evidence ends in an accepted re-plan carries that re-plan's receipt,
    # which lives in its own ``vlm/replan-region-<index>`` directory; any other bundle carries
    # the first audit's receipt. Decision 555: the receipt is the bundle's one slot, local (v1)
    # or Claude/Gemini (v2), verified against the profile's configured audit provider.
    evidence = bundle.region_replan
    if bundle.qwen_live_receipt is not None and bundle.audit_receipt is not None:
        raise OperatorReviewError("a validated live audit receipt is unavailable")
    return _verify_planner_receipt(
        resolved,
        bundle.qwen_live_receipt if bundle.audit_receipt is None else bundle.audit_receipt,
        output_dir,
        region_attempt=None if evidence is None else evidence.accepted_attempt(),
    )


def _verify_automatic_placement_receipt(
    composition: CorrectionProductionComposition,
    resolved: ResolvedRuntimeSettings,
    job_id: str,
    bundle: CorrectionReviewBundle,
    request: CorrectionRequest | CorrectionRequestV06,
) -> AuditReceiptView:
    """R-193: the automatic bundle keeps its receipt slot empty, so verify the stored one.

    The placement receipt of the stopped plan lives in PLANNING_EVIDENCE (as the human child
    keeps it in lineage). It must bind this request, source and prompt and name the configured
    planner, and its response artifact is re-read exactly as for any live plan.
    """

    store = composition.runtime.store
    job = store.get_job(job_id)
    route_index = 0 if job is None else _placement_route_index(composition, resolved, job)
    if route_index > 0:
        # Decision 287a: route k's receipt lives in its own re-planned evidence.
        correction = resolved.settings.correction
        if correction is None:
            raise OperatorReviewError("automatic placement planning evidence is unavailable")
        try:
            planning_bytes, _ = replan_artifacts(
                store,
                job_id,
                route_index=route_index,
                service_id=_job_route_chain(composition, resolved, job_id)[route_index],
            )
        except (AutomaticPlacementError, IndexError):
            raise OperatorReviewError(
                "automatic placement planning evidence is unavailable"
            ) from None
    else:
        evidence = [
            item
            for item in store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        if len(evidence) != 1:
            raise OperatorReviewError("automatic placement planning evidence is unavailable")
        planning_bytes = store.read_artifact(evidence[0].artifact_id)
    try:
        raw = _strict_json(planning_bytes)
        receipt = parse_audit_receipt(raw["placement_receipt"])
        stopped_plan_sha256 = raw["audit_plan_sha256"]
        view = audit_receipt_view(receipt)
    except (KeyError, TypeError, ValueError) as error:
        raise OperatorReviewError("automatic placement receipt is unavailable") from error
    try:
        bind_audit_receipt(
            view,
            request_id=request.request_id,
            source_sha256=bundle.source_sha256,
            original_prompt_sha256=bundle.original_prompt_sha256,
            plan_sha256=stopped_plan_sha256,
        )
    except AuditReceiptError as error:
        raise OperatorReviewError(
            "automatic placement receipt does not bind this request"
        ) from error
    store_prefix = "auto-reference-reply/"
    uses_store = bool(view.artifacts) and all(
        relative.startswith(store_prefix) for relative, _ in view.artifacts
    )
    mixed_store = bool(view.artifacts) and any(
        relative.startswith(store_prefix) for relative, _ in view.artifacts
    )
    if mixed_store and not uses_store:
        raise OperatorReviewError("automatic placement receipt artifacts are mixed")
    if uses_store:
        if route_index > 0 or raw.get("auto_references") is None or bundle.auto_references is None:
            raise OperatorReviewError(
                "automatic placement store receipt requires route 0 automatic references"
            )
        try:
            expected = configured_audit_identity(resolved)
        except AuditReceiptError as error:
            raise OperatorReviewError("configured audit identity is unavailable") from error
        if (
            view.provider_id != expected.provider_id
            or view.evidence_source != expected.evidence_source
            or AUDIT_EVIDENCE_SOURCES.get(view.provider_id) != view.evidence_source
            or view.model_id != expected.model_id
        ):
            raise OperatorReviewError("automatic placement receipt identity mismatch")
        raw_digests = raw.get("placement_response_sha256s")
        if (
            not isinstance(raw_digests, list)
            or not raw_digests
            or any(not isinstance(item, str) for item in raw_digests)
        ):
            raise OperatorReviewError("automatic placement response digests are unavailable")
        response_sha256s = tuple(raw_digests)
        if bundle.auto_references.placement_response_sha256s != response_sha256s:
            raise OperatorReviewError(
                "automatic placement response digests disagree with automatic references"
            )
        if view.protocol is None:
            if (
                len(view.artifacts) != 1
                or view.artifacts[0][0] != store_prefix + view.artifacts[0][1]
                or not placement_replies_bound(view, response_sha256s)
            ):
                raise OperatorReviewError("automatic placement store receipt does not bind replies")
        else:
            if (
                view.protocol != "observation_first_v1"
                or len(view.artifacts)
                != len(view.stages)
                != len(view.answering_models)
                != len(response_sha256s)
                or any(stage != STAGE_PLACEMENT for stage in view.stages)
                or any(model != expected.model_id for model in view.answering_models)
                or any(
                    relative != stored_reply_locator(index, digest, proof)
                    or digest != expected_digest
                    for index, ((relative, digest), proof, expected_digest) in enumerate(
                        zip(view.artifacts, view.picture_proofs, response_sha256s, strict=True),
                        start=1,
                    )
                )
            ):
                raise OperatorReviewError("automatic placement cloud store receipt invalid")
        try:
            verify_stored_replies(store, job_id, {"placement": response_sha256s})
            verify_placement_pictures(store, job_id, view)
            stored_placement = [
                item for item in stored_replies(store, job_id) if item.stage == "placement"
            ]
        except (StoredReplyError, CorrectionJobStoreError) as error:
            raise OperatorReviewError("automatic placement stored replies changed") from error
        if any(
            not item.content or len(item.content.encode("utf-8")) > expected.max_response_bytes
            for item in stored_placement
        ):
            raise OperatorReviewError("automatic placement stored reply exceeds configured bound")
        return view
    if route_index > 0:
        return _verify_planner_receipt(
            resolved, receipt, request.output_dir, replan_route=route_index
        )
    return _verify_planner_receipt(resolved, receipt, request.output_dir)


def _verify_planner_receipt(
    resolved: ResolvedRuntimeSettings,
    receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None,
    output_dir: str,
    *,
    replan_route: int = 0,
    region_attempt: int | None = None,
) -> AuditReceiptView:
    """The one shared receipt check (decision 555): see ``verify_audit_receipt``."""

    try:
        return verify_audit_receipt(
            resolved.project_paths,
            receipt,
            output_dir,
            expected=configured_audit_identity(resolved),
            replan_route=replan_route,
            region_attempt=region_attempt,
        )
    except AuditReceiptError as error:
        raise OperatorReviewError(str(error)) from error


def _strict_json(payload: bytes) -> Any:
    from .prompts import require_stored_json_depth

    try:
        require_stored_json_depth(payload)
    except ValueError as error:
        raise OperatorReviewError("stored review bundle is invalid JSON") from error

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise OperatorReviewError("stored review bundle has duplicate keys")
            result[key] = value
        return result

    try:
        return loads_bounded(
            payload,
            object_pairs_hook=unique,
            parse_constant=lambda _: (_ for _ in ()).throw(
                OperatorReviewError("stored review bundle has non-finite data")
            ),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        # Excessive nesting is refused as invalid input instead of crashing the caller.
        raise OperatorReviewError("stored review bundle is invalid JSON") from error


def parse_operator_review_decision(payload: bytes, *, max_bytes: int) -> HumanPlanReview:
    """Decode a bounded project-local human decision without trusting its claims."""

    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("operator decision byte limit is invalid")
    if type(payload) is not bytes or not payload or len(payload) > max_bytes:
        raise OperatorReviewError("operator decision is empty or exceeds the configured bound")
    try:
        # JSON mode accepts strict tuples; None preserves each model/field's strictness.
        decision = validate_json_bounded(
            OperatorReviewDecisionFile,
            canonical_json(_strict_json(payload)),
            strict=None,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        return decision.to_human_decision()
    except (TypeError, ValueError, RecursionError) as error:
        raise OperatorReviewError("operator decision is invalid") from error


def parse_reviewed_fork_packet(
    payload: bytes, *, max_bytes: int
) -> ReviewedForkPacketFile | PlacementAcceptancePacket:
    """Decode a bounded project-local reviewed-fork packet without trusting its claims."""

    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("reviewed fork packet byte limit is invalid")
    if type(payload) is not bytes or not payload or len(payload) > max_bytes:
        raise OperatorReviewError("reviewed fork packet is empty or exceeds the configured bound")
    try:
        raw = _strict_json(payload)
        if isinstance(raw, dict) and raw.get("schema_version") in {
            "correction-placement-decision-v1",
            "correction-placement-decision-v2",
        }:
            return PlacementAcceptancePacket.model_validate(raw, strict=True)
        return ReviewedForkPacketFile.model_validate(raw)
    except (TypeError, ValueError) as error:
        raise OperatorReviewError("reviewed fork packet is invalid") from error


def _request_hash(composition: CorrectionProductionComposition, job_id: str) -> str:
    try:
        return stored_request_digest(composition.runtime.store, job_id)
    except CorrectionJobConflictError as error:
        raise OperatorReviewError("durable request evidence is ambiguous") from error


def _verify_placement_lineage(
    composition: CorrectionProductionComposition,
    lineage: ReviewedPlanLineage,
    *,
    evaluated_at: datetime,
) -> None:
    from image_correction.reviewed_placement import (
        resolve_attested_decision,
        validate_stored_proposal,
    )

    store = composition.runtime.store
    if lineage.placement_proposal_id is None:
        raise OperatorReviewError("placement lineage has no proposal")
    proposal = validate_stored_proposal(
        store,
        lineage.placement_proposal_id,
        config_sha256=runtime_config_sha256(composition.resolved),
        evaluated_at=evaluated_at,
        max_metadata_bytes=_proposal_metadata_limit(composition.resolved),
    )
    publication = store.get_placement_publication(proposal.proposal_id)
    decision = store.placement_decision(proposal.proposal_id)
    claim = store.placement_claim(proposal.proposal_id)
    if (
        publication is None
        or decision is None
        or claim is None
        or (
            decision.decision != "accept"
            or lineage.placement_decision_id != decision.decision_id
            or lineage.placement_parent_etag != publication.parent_etag
            or lineage.placement_proposal_sha256 != publication.proposal_sha256
            or lineage.placement_deadline_at != proposal.deadline_at
            or lineage.child.job_id != proposal.child_request.request_id
            or claim.child_job_id != lineage.child.job_id
            or lineage.plan_sha256 != proposal.plan_sha256
            or lineage.reviewer_id != decision.reviewer_id
            or lineage.reviewed_at != decision.decided_at
            or lineage.parent.evidence_sha256 != publication.proposal_sha256
            or lineage.parent.request_sha256 != proposal.parent_request_sha256
            or lineage.parent.plan_sha256 != proposal.stopped_plan_sha256
            or lineage.parent.ledger_sha256 != proposal.ledger.sha256
            or lineage.planner_provider_id != proposal.planner_provider_id
            or lineage.planner_model_id != proposal.planner_model_id
        )
    ):
        raise OperatorReviewError("placement lineage differs from immutable acceptance")
    # Decision 555: the lineage's parent receipt is the stored placement receipt, and a cloud (v2)
    # receipt is re-read in full: every call, its stored reply and the configured provider.
    stopped_records = [
        item
        for item in store.artifacts_for_job(proposal.parent_job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    if len(stopped_records) != 1:
        raise OperatorReviewError("placement receipt is unavailable")
    try:
        stored_receipt = parse_audit_receipt(
            _strict_json(store.read_artifact(stopped_records[0].artifact_id))["placement_receipt"]
        )
    except (KeyError, TypeError, ValueError) as error:
        raise OperatorReviewError("placement receipt is unavailable") from error
    if lineage.parent.qwen_receipt != stored_receipt:
        raise OperatorReviewError("placement lineage differs from immutable acceptance")
    if isinstance(stored_receipt, AuditExecutionReceiptV2):
        resolved = composition.resolved
        if not isinstance(resolved, ResolvedRuntimeSettings):
            raise OperatorReviewError("placement receipt is unavailable")
        _verify_planner_receipt(resolved, stored_receipt, proposal.parent_request.output_dir)
    # R3: the acceptance must still bind one complete, valid human attestation.
    resolve_attested_decision(store, proposal, decision)


def _fork_accepted_placement(
    composition: CorrectionProductionComposition,
    packet: PlacementAcceptancePacket,
    *,
    evaluated_at: datetime,
    reviewer_id: str | None,
) -> PlacementDecisionResult:
    from image_correction.correction_jobs import PlacementDecisionRecord
    from image_correction.reviewed_placement import (
        ATTESTATION_RECORD_SCHEMA,
        PLACEMENT_ATTESTATION_MEDIA_TYPE,
        PlacementAttestationRecord,
        attested_decision_id,
        encode_attestation_record,
        parse_source_attestation,
        placement_support_masks,
        proposal_sha256,
        validate_proposal_configuration,
        validate_source_attestation,
        validate_stored_proposal,
    )

    if not isinstance(composition, CorrectionProductionComposition) or not reviewer_id:
        raise OperatorReviewError("placement requires an authenticated operator identity")
    if is_reserved_reviewer_id(reviewer_id):
        raise OperatorReviewError("the automatic reviewer namespace is reserved")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise OperatorReviewError("placement evaluation time must include a timezone")
    store = composition.runtime.store
    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise OperatorReviewError("resolved correction settings are invalid")
    claimed_child_id: str | None = None
    try:
        proposal = validate_stored_proposal(
            store,
            packet.proposal_id,
            config_sha256=runtime_config_sha256(resolved),
            evaluated_at=evaluated_at,
            max_metadata_bytes=_proposal_metadata_limit(resolved),
        )
        validate_proposal_configuration(
            proposal,
            resolved,
            route_chain=_job_route_chain(composition, resolved, proposal.parent_job_id),
        )
        parent_job = store.get_job(proposal.parent_job_id)
        if parent_job is not None and parent_job.candidate_review_mode == "automatic":
            # The child inherits the parent's frozen mode; a person-attested child of an
            # automatic job would rest at a human exit.
            raise ValueError(AUTOMATIC_REVIEWED_FORK_UNAVAILABLE)
        if proposal_sha256(proposal) != packet.proposal_sha256:
            raise ValueError("placement operator hash differs from stored proposal")
        publication = store.get_placement_publication(packet.proposal_id)
        if publication is None:
            raise ValueError("placement publication is missing")
        if store.placement_decision(packet.proposal_id) is not None:
            # Checked before storing an attestation, so a repeated packet adds no orphan.
            raise ValueError("placement proposal is already decided")
        if packet.decision == "accept":
            # R3 (decision 148): no bare accept. The complete attestation is validated
            # first, stored immutably on the parent, and bound by the decision identity;
            # the registry revalidates it at every resolution.
            if (
                packet.schema_version != "correction-placement-decision-v2"
                or packet.attestation is None
            ):
                raise ValueError("a placement accept requires a v2 attested decision")
            attestation = parse_source_attestation(packet.attestation)
            validate_source_attestation(proposal, attestation)
            stored, _ = store.add_artifact(
                proposal.parent_job_id,
                CorrectionArtifactKind.PLACEMENT_ATTESTATION,
                PLACEMENT_ATTESTATION_MEDIA_TYPE,
                encode_attestation_record(
                    PlacementAttestationRecord(
                        schema_version=ATTESTATION_RECORD_SCHEMA,
                        reviewer_id=reviewer_id,
                        attested_at=evaluated_at,
                        attestation=attestation,
                    )
                ),
            )
            decision_id = attested_decision_id(packet.proposal_sha256, stored.sha256)
        else:
            decision_id = "decision-" + packet.proposal_sha256[:32]
        store.record_placement_decision(
            PlacementDecisionRecord(
                packet.proposal_id,
                packet.proposal_sha256,
                decision_id,
                reviewer_id,
                packet.decision,
                evaluated_at,
            ),
            expected_parent_etag=publication.parent_etag,
            evaluated_at=evaluated_at,
        )
        if packet.decision == "reject":
            return PlacementDecisionResult(packet.proposal_id, "reject", None, None)
        child, _ = store.claim_reviewed_placement_fork(
            packet.proposal_id,
            proposal_sha256=packet.proposal_sha256,
            config_sha256=proposal.config_sha256,
            child_idempotency_key=proposal.proposal_id,
            evaluated_at=evaluated_at,
        )
        claimed_child_id = child.job_id
        authority = composition.registry.resolve_placement(child.job_id, actor_id=child.actor_id)
        context = AuditPlanValidationContext(
            original_prompt=proposal.child_request.original_prompt,
            policy=proposal.child_request.policy,
        )
        plan = AuditPlan.validate_payload(
            proposal.plan_payload, context=context, placement_authority=authority
        )
        ledger = proposal.ledger
        request = proposal.child_request
        if proposal.evidence.prompt_counts is not None:
            plan._prompt_count_authority = proposal.evidence.prompt_counts.audit_authority(
                request.request_id, proposal.plan_sha256
            )
        bundle = CorrectionReviewBundle(
            request_id=request.request_id,
            original_prompt_id=ledger.original_prompt_id,
            original_prompt_sha256=ledger.original_prompt_sha256,
            enhanced_prompt_id=ledger.enhanced_prompt_id,
            enhanced_prompt_sha256=ledger.enhanced_prompt_sha256,
            source_image_id=request.source_image_id,
            source_sha256=request.source_sha256,
            policy_sha256=policy_sha256(request.policy),
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=proposal.plan_sha256,
            audit_plan=plan,
            reconciliation=reconcile_audit_plan(ledger, plan),
            prompt_count_authority=plan._prompt_count_authority,
            qwen_live_receipt=None,
            auto_references=proposal.auto_references,
        )
        parent_records = store.artifacts_for_job(proposal.parent_job_id)
        stopped_record = next(
            i for i in parent_records if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        stopped = _strict_json(store.read_artifact(stopped_record.artifact_id))
        try:
            receipt = parse_audit_receipt(stopped["placement_receipt"])
        except AuditReceiptError as error:
            raise OperatorReviewError("placement receipt is unavailable") from error
        lineage = ReviewedPlanLineage(
            schema_version="reviewed-plan-lineage-v2",
            lineage_id="lineage-" + packet.proposal_sha256[:32],
            parent=LineageParent(
                job_id=proposal.parent_job_id,
                actor_id=proposal.parent_actor_id,
                request_sha256=proposal.parent_request_sha256,
                state="needs_review",
                evidence_kind="placement_proposal",
                evidence_sha256=packet.proposal_sha256,
                output_dir=proposal.parent_request.output_dir,
                ledger_id=ledger.ledger_id,
                ledger_sha256=ledger.sha256,
                plan_sha256=proposal.stopped_plan_sha256,
                semantic_content_sha256=None,
                qwen_model_id=proposal.planner_model_id,
                qwen_receipt=receipt,
                failure_codes=tuple(stopped["reason_codes"]),
            ),
            child=LineageChild(
                job_id=child.job_id,
                actor_id=child.actor_id,
                request_sha256=proposal.child_request_sha256,
                policy_sha256=bundle.policy_sha256,
                config_sha256=proposal.config_sha256,
                service_id=proposal.service_id,
                capability_id=proposal.capability_id,
                reference_bundle_sha256=None,
                expires_at=None,
            ),
            plan_source=ReviewedPlanSource.ACCEPTED_PLACEMENT_PROPOSAL,
            planner_provider_id=proposal.planner_provider_id,
            planner_model_id=proposal.planner_model_id,
            reviewer_id=reviewer_id,
            reviewed_at=evaluated_at,
            plan_sha256=proposal.plan_sha256,
            semantic_content_sha256=semantic_content_sha256(plan),
            references=(),
            placement_proposal_id=proposal.proposal_id,
            placement_proposal_sha256=packet.proposal_sha256,
            placement_decision_id=decision_id,
            placement_parent_etag=publication.parent_etag,
            placement_deadline_at=proposal.deadline_at,
        )
        source_record = next(
            i for i in parent_records if i.kind is CorrectionArtifactKind.SOURCE_IMAGE
        )
        source = store.read_artifact(source_record.artifact_id)
        child, _ = composition.runtime.submit_reviewed_fork(
            request,
            actor_id=child.actor_id,
            source_bytes=source,
            source_media_type=proposal.source_media_type,
            reference_bundle=None,
            idempotency_key=proposal.proposal_id,
            evaluated_at=evaluated_at,
            lineage_payload=encode_lineage(lineage),
            review_bundle=bundle,
        )
        authority = composition.registry.resolve_placement(child.job_id, actor_id=child.actor_id)
        evidence = SupportAssemblyEvidence(
            evidence_id="support-" + packet.proposal_sha256[:32],
            plan_sha256=proposal.plan_sha256,
            source_image_id=request.source_image_id,
            source_sha256=request.source_sha256,
            config_sha256=proposal.config_sha256,
            policy_sha256=bundle.policy_sha256,
            reviewed_by=reviewer_id,
            reviewed=True,
            frozen=True,
            approved_placement_region_ids=frozenset(
                i.id for i in plan.regions if i.kind is RegionKind.PLACEMENT
            ),
            protected_masks=placement_support_masks(proposal),
            protected_evidence_complete=True,
        )
        authorization_id = "authorization-" + packet.proposal_sha256[:32]
        # This is the existing W2 registration; the one immutable accept supplies it.
        # The private call key blocks generic operator support/plan files for this child.
        registered, _ = register_human_reviewed_plan(
            composition,
            HumanPlanReview(
                job_id=child.job_id,
                actor_id=child.actor_id,
                reviewer_id=reviewer_id,
                expected_job_etag=child.etag,
                expected_bundle_sha256=hashlib.sha256(
                    bundle.model_dump_json().encode()
                ).hexdigest(),
                approved_plan_sha256=proposal.plan_sha256,
                authorization_id=authorization_id,
                idempotency_key=authorization_id,
                service_id=proposal.service_id,
                capability_id=proposal.capability_id,
                reviewed_at=evaluated_at,
                support_evidence=evidence,
                expected_sam_provenance=proposal.expected_sam_provenance,
                editor_seed=proposal.editor_seed,
            ),
            evaluated_at=evaluated_at,
            _placement_key=_PLACEMENT_OPERATOR_KEY,
        )
        composition.runtime.authorize_registered_candidates(
            child.job_id, expected_etag=child.etag, authorization_id=registered
        )
        return PlacementDecisionResult(packet.proposal_id, "accept", child.job_id, registered)
    except Exception as error:
        if claimed_child_id is not None:
            current = store.get_job(claimed_child_id)
            if current is not None and not current.state.is_terminal:
                try:
                    store.transition(
                        current.job_id,
                        CorrectionJobState.FAILED,
                        expected_etag=current.etag,
                        reason_code="placement_fork_failed",
                    )
                except CorrectionJobStoreError as settlement_error:
                    error.add_note(
                        "Placement child settlement requires store recovery: "
                        + type(settlement_error).__name__
                    )
        raise OperatorReviewError("placement acceptance refused") from error


@dataclass(frozen=True, slots=True)
class PlacementFinalCountResult:
    child_job_id: str
    candidate_ordinal: int
    attestation_artifact_id: str


def record_placement_final_count(
    composition: CorrectionProductionComposition,
    payload: bytes,
    *,
    evaluated_at: datetime,
    reviewer_id: str | None,
) -> PlacementFinalCountResult:
    """Store one human count of a placement child's displayed candidate (decision 148).

    It certifies count truth for that exact displayed image only and grants no edit or
    execution authority. Candidate review requires it before accepting the candidate.
    A second count for the same child is refused rather than replacing the first.
    """

    from image_correction.reviewed_placement import (
        FINAL_RECORD_SCHEMA,
        PLACEMENT_FINAL_ATTESTATION_MEDIA_TYPE,
        PlacementFinalAttestationRecord,
        encode_attestation_record,
        parse_final_count_attestation,
        validate_final_count_attestation,
    )

    if not isinstance(composition, CorrectionProductionComposition) or not reviewer_id:
        raise OperatorReviewError("placement final count requires an operator identity")
    if is_reserved_reviewer_id(reviewer_id):
        raise OperatorReviewError("the automatic reviewer namespace is reserved")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise OperatorReviewError("placement final count time must include a timezone")
    store = composition.runtime.store
    try:
        attestation = parse_final_count_attestation(
            payload, max_bytes=_proposal_metadata_limit(composition.resolved)
        )
        child = store.get_job(attestation.child_job_id)
        if (
            child is None
            or child.state is not CorrectionJobState.AWAITING_CANDIDATE_REVIEW
            or child.cancel_requested
            or evaluated_at >= child.deadline_at
        ):
            raise ValueError("placement child is not awaiting candidate review")
        if any(
            item.kind is CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION
            for item in store.artifacts_for_job(child.job_id)
        ):
            raise ValueError("placement child already has a final count attestation")
        matching = [
            item
            for item in store.candidates_for_job(child.job_id)
            if item.ordinal == child.candidate_index
        ]
        if len(matching) != 1 or not matching[0].reviewable:
            raise ValueError("placement child has no reviewable current candidate")
        validate_final_count_attestation(store, matching[0], attestation)
        stored, _ = store.add_artifact(
            child.job_id,
            CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION,
            PLACEMENT_FINAL_ATTESTATION_MEDIA_TYPE,
            encode_attestation_record(
                PlacementFinalAttestationRecord(
                    schema_version=FINAL_RECORD_SCHEMA,
                    reviewer_id=reviewer_id,
                    attested_at=evaluated_at,
                    attestation=attestation,
                )
            ),
        )
    except (CorrectionJobStoreError, TypeError, ValueError, RecursionError) as error:
        raise OperatorReviewError("placement final count refused") from error
    return PlacementFinalCountResult(child.job_id, matching[0].ordinal, stored.artifact_id)


def _proposal_metadata_limit(resolved: object) -> int:
    if not isinstance(resolved, ResolvedRuntimeSettings) or resolved.settings.correction is None:
        raise OperatorReviewError("placement requires current correction settings")
    return resolved.settings.correction.service.max_metadata_bytes


__all__ = [
    "HumanPlanReview",
    "OperatorReviewDecisionFile",
    "OperatorReviewError",
    "ReviewedForkPacketFile",
    "ReviewedForkResult",
    "ReviewedReferenceImage",
    "fork_reviewed_child",
    "parse_operator_review_decision",
    "parse_reviewed_fork_packet",
    "record_placement_final_count",
    "register_human_reviewed_plan",
]
