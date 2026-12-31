"""Read the original verification obligations of an owned Path B attempt."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite
from time import monotonic

from image_correction.audit_plan import RequirementKind
from image_correction.audit_receipt import GeneratedSourceProof
from image_correction.candidate_coordinator import (
    CandidateExecutionContext,
    _reject_duplicate_keys,
    read_unplanned_record,
)
from image_correction.change_kinds import ALLOWED_NEGATIVE_CHANGE_KINDS
from image_correction.contracts import CorrectionPolicy, CorrectionRequestV06
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionJobDriverOperationalError,
    CorrectionJobState,
    CorrectionJobStoreError,
    DurableCorrectionJob,
)
from image_correction.correction_runtime import (
    CorrectionRequestAssets,
    CorrectionRuntimeError,
    DurableCorrectionRuntime,
)
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.generation_acceptance import _ledger_rows, _predicate_ids
from image_correction.generation_jobs import (
    GeneratedPicture,
    GenerationJob,
    GenerationJobState,
    GenerationJobStore,
    GenerationJobStoreError,
    _record_json,
)
from image_correction.generation_planning import is_trusted_generation_ledger, planner_evidence
from image_correction.generation_request_images import EDIT_SOURCE_SCHEMA
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.language_fields import (
    CountReading,
    LedgerRelation,
    ledger_count_readings,
    ledger_relation_readings,
)
from image_correction.planning_dispatch import (
    EDIT_SCOPE_WHOLE_IMAGE,
    GENERATION_JOB_METADATA_KEY,
    SCOPE_GLOBAL_EDIT,
    STAGE_AUDIT,
    TRIGGER_PRIOR_LEDGER_UNTRUSTED,
    UnplannedDispatchRecord,
    UnplannedEditDispatch,
    is_generation_leg,
)
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import (
    BoundEditCount,
    LedgerRequirement,
    PlannerAttemptEvidence,
    PlannerAttemptOutcome,
    PlannerDetailItem,
    RequirementLedger,
)
from image_correction.text_carriers import negative_display_span
from image_correction.user_supplied_references import (
    UserSuppliedReference,
    user_reference_cloud_allowed,
)
from image_correction.verification_contracts import provider_lineage_identity
from image_correction.verifier_attestation import configured_verifier_rule


class UnplannedVerificationError(ValueError):
    """A fixed reason why the existing inputs cannot support a verification check."""


# These existing first-stop codes explicitly deny a trusted planner result.
_UNTRUSTED_PLANNER_STOPS = frozenset(
    {"planner_execution_failed", "planner_incomplete", TRIGGER_PRIOR_LEDGER_UNTRUSTED}
)


@dataclass(frozen=True, slots=True)
class UnplannedVerificationRow:
    """One independently judged ledger row with its original typed bindings."""

    requirement: LedgerRequirement = field(repr=False)
    text: str = field(repr=False)
    predicate_participants: tuple[str, ...]
    count: CountReading | None
    edit_count: BoundEditCount | None
    relation: LedgerRelation | None


@dataclass(frozen=True, slots=True)
class UnplannedVerificationEvidence:
    """An owned snapshot for a subsequent check, carrying no transport or pass authority."""

    job_id: str
    job_etag: str
    actor_id: str
    ordinal: int
    parent_job_id: str | None
    parent_request_sha256: str | None
    planning_sha256: str
    dispatch_sha256: str
    descriptor: UnplannedEditDispatch = field(repr=False)
    ledger: RequirementLedger = field(repr=False)
    planner_attempt: PlannerAttemptEvidence
    rows: tuple[UnplannedVerificationRow, ...] = field(repr=False)
    policy: CorrectionPolicy = field(repr=False)
    source: ImagePayload = field(repr=False)
    user_mask: bytes | None = field(repr=False)
    references: tuple[UserSuppliedReference, ...] = field(repr=False)
    references_cloud_consented: bool
    generated_source: GeneratedSourceProof | None


def _owned_job(
    job: DurableCorrectionJob | None,
    context: CandidateExecutionContext,
) -> DurableCorrectionJob:
    if (
        job is None
        or not context.unplanned_dispatch
        or not context.single_editor_dispatch
        or job.state is not CorrectionJobState.CANDIDATE_RUNNING
        or job.candidate_review_mode != "automatic"
        or job.candidate_index != context.ordinal
        or job.cancel_requested
        or job.deadline_expired
        or context.cancel_requested()
        or not isfinite(context.deadline_monotonic)
        or context.deadline_monotonic <= monotonic()
    ):
        raise UnplannedVerificationError("unplanned_verification_attempt_unowned")
    return job


def _planning_artifacts(
    artifacts: tuple[CorrectionArtifactRecord, ...],
) -> tuple[CorrectionArtifactRecord, CorrectionArtifactRecord]:
    evidence = [item for item in artifacts if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE]
    dispatches = [
        item for item in artifacts if item.kind is CorrectionArtifactKind.UNPLANNED_DISPATCH
    ]
    if (
        len(evidence) != 1
        or len(dispatches) != 1
        or any(item.media_type != "application/json" for item in (*evidence, *dispatches))
        or any(item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE for item in artifacts)
    ):
        raise UnplannedVerificationError("unplanned_verification_planning_unbound")
    return evidence[0], dispatches[0]


def _planning_outcome(
    data: bytes, record: UnplannedDispatchRecord, job_id: str
) -> PreEditorOutcome:
    try:
        document = loads_bounded(
            data.decode("utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_reject_duplicate_keys,
        )
        if not isinstance(document, dict) or not isinstance(document.get("ledger"), dict):
            raise ValueError("missing ledger")
        # PreEditorOutcome trusts its in-process ledger and skips nested validation.
        ledger = RequirementLedger.model_validate(document["ledger"])
        outcome = PreEditorOutcome.model_validate({**document, "ledger": ledger})
    except (TypeError, ValueError):
        raise UnplannedVerificationError("unplanned_verification_ledger_unbound") from None
    if (
        outcome.request_id != job_id
        or outcome.status is not PreEditorStatus.NEEDS_REVIEW
        or outcome.review_bundle is not None
        or record.evidence.first_stop_reasons[: len(outcome.reason_codes)] != outcome.reason_codes
    ):
        raise UnplannedVerificationError("unplanned_verification_planning_unbound")
    if _UNTRUSTED_PLANNER_STOPS.intersection(outcome.reason_codes) or (
        outcome.placement_proposal is None
        and (outcome.first_stop is None or outcome.first_stop.stage != STAGE_AUDIT)
    ):
        raise UnplannedVerificationError("unplanned_verification_planning_unbound")
    return outcome


def _original_ledger(
    outcome: PreEditorOutcome,
    descriptor: UnplannedEditDispatch,
    assets: CorrectionRequestAssets,
) -> tuple[RequirementLedger, PlannerAttemptEvidence]:
    ledger = outcome.ledger
    if (
        ledger is None
        or not is_trusted_generation_ledger(ledger)
        or ledger.model_coverage_complete is not True
        or ledger.upgraded_from_version is not None
        or ledger.planner_payload_version is None
        or not assets.request.edit_instruction
        or ledger.edit_job != assets.request.edit_job
        or ledger.has_untyped_model_negative
        or ledger.original_prompt_sha256 != descriptor.instruction_sha256
        or ledger.enhanced_prompt_id is not None
    ):
        raise UnplannedVerificationError("unplanned_verification_ledger_untrusted")
    request = assets.request
    if not is_generation_leg(request.request_id, request.upstream_metadata):
        try:
            original = build_verified_prompt_envelope(
                request_id=request.request_id,
                role=PromptRole.ORIGINAL,
                raw_content=request.original_prompt,
                evidence=request.prompt_evidence.original
                if isinstance(request, CorrectionRequestV06)
                else None,
            )
        except ValueError:
            raise UnplannedVerificationError("unplanned_verification_ledger_unbound") from None
        if (ledger.original_prompt_id, ledger.original_prompt_sha256) != (
            original.prompt_id,
            original.sha256,
        ):
            raise UnplannedVerificationError("unplanned_verification_ledger_unbound")
    prompt = descriptor.instruction
    for item in ledger.requirements:
        span = item.source
        if (
            span.start is None
            or span.end is None
            or span.end > len(prompt)
            or prompt[span.start : span.end] != span.excerpt
            or item.text != span.excerpt
        ):
            raise UnplannedVerificationError("unplanned_verification_ledger_unbound")
    try:
        authors = {
            provider_lineage_identity(item.source.provider_id)
            for item in ledger.requirements
            if item.source.provider_id is not None
        }
        successful = [
            item
            for item in ledger.planner_attempts
            if item.outcome is PlannerAttemptOutcome.SUCCEEDED
            and provider_lineage_identity(item.provider_id) in authors
            and item.response_sha256 is not None
            and item.detail is not None
            and item.detail.item_count > 0
            and item.detail.blocking_issue_count == 0
        ]
    except ValueError:
        raise UnplannedVerificationError("unplanned_verification_planner_unbound") from None
    if len(authors) != 1 or len(successful) != 1:
        raise UnplannedVerificationError("unplanned_verification_planner_unbound")
    attempt = successful[0]
    rule = configured_verifier_rule(next(iter(authors)))
    if (
        rule is None
        or (rule.cloud and not request.policy.allow_cloud)
        or not _detail_agrees(ledger, attempt, prompt)
    ):
        raise UnplannedVerificationError("unplanned_verification_planner_unbound")
    return ledger, attempt


type _RowSpan = tuple[RequirementKind, int | None, int | None]


def _row_span(row: LedgerRequirement) -> _RowSpan:
    return row.kind, row.source.start, row.source.end


def _row_negative_target(
    row: LedgerRequirement, spans: Mapping[str, _RowSpan]
) -> _RowSpan | str | None:
    target = row.negative_target
    return spans[target] if target is not None and target in spans else target


def _detail_spans(
    rows: tuple[PlannerDetailItem, ...], ledger: RequirementLedger, prompt: str
) -> dict[int, _RowSpan] | None:
    spans: dict[int, _RowSpan] = {}
    respans = {
        (item.kind, item.start, item.end): (item.kind, item.kept_start, item.kept_end)
        for item in ledger.folded_fragments
        if item.kept_start is not None
    }
    for index, row in enumerate(rows):
        start, end = row.start, row.end
        if index != row.index or start is None or end is None or end > len(prompt):
            return None
        # The normal binder retains the delimiters when a text negative quotes only the text.
        if row.negative_target == "text" and negative_display_span(prompt, start, end) == (
            start,
            end,
        ):
            start, end = start - 1, end + 1
        raw_span = (row.kind, start, end)
        spans[index] = respans.get(raw_span, raw_span)
    return spans


def _detail_agrees(ledger: RequirementLedger, attempt: PlannerAttemptEvidence, prompt: str) -> bool:
    detail = attempt.detail
    if detail is None or detail.truncation is not None:
        return False
    spans = _detail_spans(detail.items, ledger, prompt)
    if spans is None:
        return False
    ledger_spans = {row.id: _row_span(row) for row in ledger.requirements}
    dropped = {
        (item.kind, item.start, item.end): item
        for item in ledger.folded_fragments
        if item.kept_start is None
    }
    # Compare each retained declaration after the binder's documented projections. Deduplicated
    # reply indices resolve to the same typed span. A folded command may appear only in detail.
    matched: dict[int, str] = {}
    folded: dict[_RowSpan, PlannerDetailItem] = {}
    for raw in detail.items:
        span = spans[raw.index]
        if span in dropped and span not in ledger_spans.values():
            fragment = dropped[span]
            if raw.change_kind != fragment.change_kind or (
                fragment.reason == "edit_verb_event" and not raw.requested_edit
            ):
                return False
            folded[span] = raw
            continue
        if raw.duplicate_of is not None and spans.get(raw.duplicate_of) != span:
            return False
        deps = raw.depends_on or ()
        if any(index not in spans for index in deps):
            return False
        # The non-negative wire rows may explicitly disclaim a negative target.
        target = None if raw.negative_target == "none" else raw.negative_target
        if type(target) is int and target not in spans:
            return False
        projected_target = spans[target] if type(target) is int else target
        requested = raw.requested_edit and raw.kind is not RequirementKind.EVENT
        change = raw.change_kind
        if raw.kind is RequirementKind.NEGATIVE:
            requested = requested and change in ALLOWED_NEGATIVE_CHANGE_KINDS
            change = change if requested else None
        owners = {
            row.id
            for row in ledger.requirements
            if ledger_spans[row.id] == span
            and row.requested_edit == requested
            and row.change_kind == change
            and _row_negative_target(row, ledger_spans) == projected_target
            and {ledger_spans[item] for item in row.depends_on} == {spans[item] for item in deps}
        }
        if len(owners) != 1:
            return False
        matched[raw.index] = next(iter(owners))
    return (
        set(matched.values()) == set(ledger_spans)
        and folded.keys() == dropped.keys()
        and all(
            fragment.model_carriers is None
            or {matched.get(index) for index in (folded[span].covered_by or ())}
            == set(fragment.model_carriers)
            for span, fragment in dropped.items()
        )
    )


def _verification_rows(ledger: RequirementLedger) -> tuple[UnplannedVerificationRow, ...]:
    requirements = {item.id: item for item in ledger.requirements}
    predicates = _predicate_ids(ledger, enabled=True)
    counts = ledger_count_readings(ledger)
    edit_counts = {item.requirement_id: item for item in ledger.bound_edit_counts}
    relations = ledger_relation_readings(ledger)
    return tuple(
        UnplannedVerificationRow(
            requirement=requirements[key],
            text=text,
            predicate_participants=requirements[key].depends_on if key in predicates else (),
            count=counts.get(key),
            edit_count=edit_counts.get(key),
            relation=relations.get(key),
        )
        for key, _, text in _ledger_rows(ledger, predicate_ids=predicates)
    )


def _stored_parent(
    store: GenerationJobStore,
    job: DurableCorrectionJob,
    assets: CorrectionRequestAssets,
    descriptor: UnplannedEditDispatch,
    ledger: RequirementLedger,
    planner: PlannerAttemptEvidence,
) -> GenerationJob:
    metadata = assets.request.upstream_metadata
    parent_id = metadata.get(GENERATION_JOB_METADATA_KEY)
    parent = store.get_job(parent_id) if type(parent_id) is str else None
    parent = _owned_parent(parent, job)
    request = parent.record.get("request")
    handoff = parent.record.get("correction")
    generation = parent.record.get("generation")
    producer = parent.record.get("planner")
    attempts = parent.record.get("planner_evidence")
    index = metadata.get("candidate_index")
    if (
        not isinstance(request, Mapping)
        or not isinstance(handoff, Mapping)
        or not isinstance(generation, Mapping)
        or not isinstance(producer, Mapping)
        or not isinstance(attempts, Mapping)
        or type(index) is not int
        or index < 0
        or type(handoff.get("candidate_index")) is not int
        or not _parent_records_agree(
            request, handoff, descriptor, assets, parent, job, ledger, index
        )
        or generation.get("source") != "input_image"
        or parent.record.get("original_prompt_sha256") != descriptor.instruction_sha256
        or not _planner_agrees(producer, attempts, ledger, planner)
        or not _parent_media_agree(parent, assets, descriptor)
        or not store.candidate_intact(parent.job_id, index, descriptor.source_sha256)
    ):
        raise UnplannedVerificationError("unplanned_verification_parent_unbound")
    return parent


def _owned_parent(parent: GenerationJob | None, job: DurableCorrectionJob) -> GenerationJob:
    if (
        parent is None
        or parent.state is not GenerationJobState.CORRECTING
        or parent.cancel_requested
        or parent.deadline_at is None
        or parent.deadline_at <= datetime.now(UTC)
        or parent.actor_id != job.actor_id
    ):
        raise UnplannedVerificationError("unplanned_verification_parent_unowned")
    return parent


def _parent_records_agree(
    request: Mapping[str, object],
    handoff: Mapping[str, object],
    descriptor: UnplannedEditDispatch,
    assets: CorrectionRequestAssets,
    parent: GenerationJob,
    job: DurableCorrectionJob,
    ledger: RequirementLedger,
    index: int,
) -> bool:
    metadata = assets.request.upstream_metadata
    scope = {"kind": EDIT_SCOPE_WHOLE_IMAGE} if descriptor.scope == SCOPE_GLOBAL_EDIT else None
    return (
        request.get("request_sha256") == parent.request_sha256
        and request.get("prompt_sha256") == descriptor.instruction_sha256
        and request.get("allow_cloud") is assets.request.policy.allow_cloud
        and request.get("keep_unchanged") is assets.request.policy.keep_unchanged
        and request.get("edit_scope") == scope
        and (scope is not None or "edit_scope" not in request)
        and handoff.get("status") == "running"
        and handoff.get("correction_job_id") == job.job_id
        and handoff.get("candidate_index") == index
        and handoff.get("source_sha256")
        == metadata.get("candidate_sha256")
        == descriptor.source_sha256
        and handoff.get("ledger_sha256")
        == metadata.get("ledger_sha256")
        == parent.record.get("ledger_sha256")
        == ledger.sha256
    )


def _planner_agrees(
    producer: Mapping[str, object],
    evidence: Mapping[str, object],
    ledger: RequirementLedger,
    planner: PlannerAttemptEvidence,
) -> bool:
    provider_id = producer.get("provider_id")
    try:
        expected = planner_evidence(ledger)
        return (
            isinstance(provider_id, str)
            and provider_lineage_identity(provider_id)
            == provider_lineage_identity(planner.provider_id)
            and producer.get("model_id") == planner.model_id
            # Stored JSON distinguishes booleans and numbers that compare equal in Python.
            # A production feature can also record whether it showed the source image.
            and expected.keys() <= evidence.keys()
            and _record_json({key: evidence[key] for key in expected}) == _record_json(expected)
        )
    except ValueError:
        return False


def _parent_media_agree(
    parent: GenerationJob,
    assets: CorrectionRequestAssets,
    descriptor: UnplannedEditDispatch,
) -> bool:
    request = parent.record["request"]
    original = request.get("input_image_sha256")
    if original != descriptor.source_sha256:
        fit = parent.record.get("edit_source")
        if (
            not isinstance(original, str)
            or not isinstance(fit, Mapping)
            or fit.get("schema") != EDIT_SOURCE_SCHEMA
            or fit.get("transform") != "resize_lanczos_png"
            or fit.get("original_sha256") != original
            or fit.get("sent_sha256") != descriptor.source_sha256
            or any(
                type(fit.get(key)) is not int
                for key in ("sent_width", "sent_height", "sent_byte_count")
            )
            or fit.get("sent_width") != assets.request.source_size.width
            or fit.get("sent_height") != assets.request.source_size.height
            or fit.get("sent_byte_count") != len(assets.source_bytes)
            or assets.source_record.media_type != "image/png"
        ):
            return False
    roster = tuple((item.sha256, item.media_type) for item in assets.user_references)
    references = parent.record.get("user_references", [])
    count = request.get("user_reference_count")
    return (
        isinstance(references, list)
        and all(isinstance(item, Mapping) for item in references)
        and ((count is None and not roster) or (type(count) is int and count == len(roster)))
        and tuple((item.get("sha256"), item.get("media_type")) for item in references) == roster
    )


def _generated_source_agrees(
    store: GenerationJobStore | None,
    parent: GenerationJob | None,
    job: DurableCorrectionJob,
    descriptor: UnplannedEditDispatch,
    proof: GeneratedSourceProof | None,
) -> bool:
    return proof is None or (
        store is not None
        and parent is not None
        and proof.binds(job_id=job.job_id, source_sha256=descriptor.source_sha256)
        and store.still_generated(
            GeneratedPicture(
                proof.generation_job_id, proof.generation_prompt_sha256, proof.source_sha256
            ),
            for_job=parent.job_id,
        )
    )


def _source_payload(
    assets: CorrectionRequestAssets, descriptor: UnplannedEditDispatch
) -> ImagePayload:
    try:
        return ImagePayload(
            descriptor=ImageDescriptor(
                image_id=assets.request.source_image_id,
                role=ImageRole.SOURCE,
                sha256=descriptor.source_sha256,
                media_type=ImageMediaType(assets.source_record.media_type),
                size=assets.request.source_size,
                byte_count=len(assets.source_bytes),
            ),
            data=assets.source_bytes,
        )
    except ValueError:
        raise UnplannedVerificationError("unplanned_verification_media_unbound") from None


def build_unplanned_verification_evidence(
    runtime: DurableCorrectionRuntime,
    context: CandidateExecutionContext,
    *,
    generation_store: GenerationJobStore | None = None,
) -> UnplannedVerificationEvidence:
    """Re-read the current attempt and return only its genuine, verification-only inputs.

    The caller already owns the configured attempt. This read-only snapshot neither sends input
    nor creates authorization. A subsequent stage must separately prove the final candidate,
    capability, current authority and the selected verifier's own wire grant.
    """
    store = runtime.store
    database_failures: tuple[type[Exception], ...] = (CorrectionJobDriverOperationalError,)
    if isinstance(generation_store, GenerationJobStore):
        database_failures += (generation_store._sqlite.OperationalError,)
    try:
        job = _owned_job(store.get_job(context.job_id), context)
        record = read_unplanned_record(store, job)
        if record is None:
            raise UnplannedVerificationError("unplanned_verification_dispatch_unbound")
        descriptor = record.descriptor
        if (
            descriptor.plan_id != context.authorization_id
            or descriptor.route_id != context.service_id
            or descriptor.capability_id != context.capability_id
        ):
            raise UnplannedVerificationError("unplanned_verification_dispatch_unbound")
        planning, dispatch = _planning_artifacts(store.artifacts_for_job(job.job_id))
        outcome = _planning_outcome(store.read_artifact(planning.artifact_id), record, job.job_id)
        assets = runtime.load_request_assets(
            job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        ledger, planner = _original_ledger(outcome, descriptor, assets)
        parent = None
        metadata = assets.request.upstream_metadata
        if is_generation_leg(job.job_id, metadata):
            if not isinstance(generation_store, GenerationJobStore):
                raise UnplannedVerificationError("unplanned_verification_parent_unowned")
            parent = _stored_parent(generation_store, job, assets, descriptor, ledger, planner)
        if not _generated_source_agrees(
            generation_store, parent, job, descriptor, outcome.generated_source
        ):
            raise UnplannedVerificationError("unplanned_verification_source_unbound")
        if (
            tuple((item.sha256, item.subject) for item in assets.user_references)
            != tuple((item.sha256, item.subject) for item in descriptor.references)
            or assets.source_record.sha256 != descriptor.source_sha256
        ):
            raise UnplannedVerificationError("unplanned_verification_media_unbound")
        source = _source_payload(assets, descriptor)
        rows = _verification_rows(ledger)
        if not rows:
            raise UnplannedVerificationError("unplanned_verification_ledger_untrusted")
        cloud_consented = assets.request.policy.allow_cloud and user_reference_cloud_allowed(
            metadata,
            tuple(item.sha256 for item in assets.user_references),
        )
        if (
            _owned_job(store.get_job(job.job_id), context).etag != job.etag
            or _planning_artifacts(store.artifacts_for_job(job.job_id)) != (planning, dispatch)
            or (
                parent is not None
                and generation_store is not None
                and _owned_parent(generation_store.get_job(parent.job_id), job) != parent
            )
        ):
            raise UnplannedVerificationError("unplanned_verification_attempt_changed")
    except database_failures:
        raise UnplannedVerificationError("unplanned_verification_evidence_unavailable") from None
    except (CorrectionJobStoreError, CorrectionRuntimeError, GenerationJobStoreError, OSError):
        raise UnplannedVerificationError("unplanned_verification_evidence_unavailable") from None
    return UnplannedVerificationEvidence(
        job_id=job.job_id,
        job_etag=job.etag,
        actor_id=job.actor_id,
        ordinal=context.ordinal,
        parent_job_id=None if parent is None else parent.job_id,
        parent_request_sha256=None if parent is None else parent.request_sha256,
        planning_sha256=planning.sha256,
        dispatch_sha256=dispatch.sha256,
        descriptor=descriptor,
        ledger=ledger,
        planner_attempt=planner,
        rows=rows,
        policy=assets.request.policy,
        source=source,
        user_mask=assets.user_mask,
        references=assets.user_references,
        references_cloud_consented=cloud_consented,
        generated_source=outcome.generated_source,
    )
