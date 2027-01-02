"""Route-attempt seam for automatic references (R3-A3, decision D2 revised).

The planning-time evidence and the frozen bundle are stored with the job; nothing is
allocated at review time. Each route attempt:

1. resolves registered execution authority, reviewed evidence, bundle metadata, member
   locators and stored audit/placement replies; image bytes are read and hash-checked
   only inside the consumer's fully bound dispatch lease;
2. allocates the bundle to this route (``allocate_references``) and adds the sent
   references to the reviewed support evidence, so support assembly binds them exactly
   like reviewed references, and the A1 compiler indexes them from the final sent list;
   reviewed explicit references never share an attempt with them (D17, T6);
3. after the pipeline returns, judges reference identity on a PASSED candidate, stores
   every received identity reply (T9) and caps any recorded gap at NEEDS_REVIEW
   (``finalize_result``).

With references off (no registry read at all), or a review bundle without automatic
evidence, both functions are the identity, so the route's request, prompt, evidence
and result bytes are unchanged.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any, Literal

from image_correction.auto_reference_audit import JudgeCallable, JudgeReply
from image_correction.auto_references import (
    AutoReferenceIntegrityError,
    PreparedAutoReferences,
    allocate_references,
    finalize_result,
)
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import EXTRA_VLM_CALLS_UNRESOLVED, ExtraVlmCallsUnresolvedError
from image_correction.correction_jobs import (
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobStoreError,
    dispatch_auto_reference_use,
    validate_auto_reference_subject,
)
from image_correction.correction_pipeline import (
    CorrectionPipelineResult,
    StageTiming,
    _stage_seconds,
)
from image_correction.editor_contracts import EditorCapabilities
from image_correction.qwen_client import InlineImageAttachment
from image_correction.reference_multipass import ReferencePass
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import SupportAssemblyRequest
from image_correction.user_supplied_references import (
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserReferenceError,
    UserSuppliedReference,
)
from image_correction.wait_limits import bounded_offset


def attach_user_references(
    support: SupportAssemblyRequest,
    user_references: Sequence[UserSuppliedReference],
    *,
    cloud_route: bool,
) -> SupportAssemblyRequest:
    """Add the job's user-supplied references to this route attempt's support request (E1c).

    They are sent first and to every editor whose capability takes references (support assembly
    refuses one whose capability takes none). A cloud editor gets them only under the job's
    ``allow_cloud`` policy, the rule every cloud destination already follows. The identity when
    the job has none, so a job without them is unchanged."""

    if not user_references:
        return support
    if cloud_route and not support.policy.allow_cloud:
        raise UserReferenceError(USER_REFERENCES_CLOUD_NOT_ALLOWED)
    return replace(support, user_references=tuple(user_references))


def prepare_auto_reference_support(
    *,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    support: SupportAssemblyRequest,
    resolved: ResolvedRuntimeSettings,
    service_id: str,
    capabilities: EditorCapabilities,
    deadline_monotonic: float,
    monotonic: Callable[[], float] = time.monotonic,
    reference_pass: ReferencePass | None = None,
) -> tuple[SupportAssemblyRequest, PreparedAutoReferences | None]:
    """Return the route's support request with its allocated automatic references."""

    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None or references.mode != "auto":
        # Off: no registry read and no change. The configuration digest binds the mode,
        # so an authorization made under ``auto`` is already stale here.
        return support, None
    try:
        material = registry.auto_reference_material(authorization)
    except AutoReferenceRevokedError:
        raise
    except (ReviewedAuthorizationError, CorrectionJobStoreError, ValueError) as error:
        raise AutoReferenceRevokedError(
            "automatic reference material is no longer current"
        ) from error
    if material is None:
        return support, None
    if (
        references.catalogue is not None
        and material.bundle is not None
        and material.evidence.catalogue_references is None
    ):
        raise AutoReferenceRevokedError("automatic references lack a catalogue audit")
    if support.job_id != authorization.job_id:
        raise AutoReferenceRevokedError("automatic reference support job differs")
    if (
        service_id != authorization.service_id
        or capabilities.capability_id != authorization.capability_id
        or support.reviewed_plan != authorization.support_request.reviewed_plan
        or support.policy != authorization.support_request.policy
    ):
        raise AutoReferenceRevokedError("automatic reference route or reviewed support differs")
    # A reference whose rights end before this attempt's deadline is never sent (D4).
    horizon = registry.auto_reference_now() + timedelta(
        seconds=bounded_offset(max(0.0, deadline_monotonic - monotonic()))
    )
    from image_correction.requirement_runtime import configured_store_transfer_policy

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
        selected_edit_ids=None if reference_pass is None else frozenset(reference_pass.edit_ids),
        selected_reference_ids=None
        if reference_pass is None
        else frozenset(reference_pass.reference_ids),
        edit_plan=support.edit_reference_plan,
        reserved_slots=len(support.user_references or ()),
        transfer_reader_policy=configured_store_transfer_policy(resolved, index=False),
    )
    described = {
        (item.keyword_id, item.concept_id)
        for item in prepared.overlay.item_parts
        if item.reference_asset_id is None
    }
    if (
        material.bundle is not None
        and material.storage_job_id != authorization.job_id
        and any(
            item.outcome != "sent"
            and not (
                item.outcome == "description_only"
                and item.part is not None
                and (item.keyword_id, item.part.concept_id) in described
            )
            for item in prepared.overlay.allocations
        )
    ):
        # Decision 190c: inherited references cannot silently become a text-only ADD. An item the
        # profile delivers as text continues only with its stored description in this request; a
        # prompt form that cannot state it refuses before the editor call.
        raise AutoReferenceRevokedError("parent automatic reference allocation refused")
    prepared = replace(prepared, use=registry.auto_reference_use(authorization, material))
    if prepared.use is not None:
        registry.bind_auto_reference_allocation(prepared.use, prepared)
    evidence = support.evidence
    if prepared.bindings:
        if evidence is None:
            raise AutoReferenceIntegrityError("automatic references need reviewed support")
        # D17 at execution (T6): planning keeps automatic retrieval off when a request
        # names explicit references; if reviewed references still reach this attempt,
        # the overlay never joins them.
        if evidence.reference_bindings or evidence.reference_images:
            raise AutoReferenceIntegrityError(
                "automatic references cannot join reviewed explicit references"
            )
        evidence = replace(
            evidence,
            reference_bindings=(*evidence.reference_bindings, *prepared.bindings),
            reference_images={**evidence.reference_images, **prepared.images},
        )
    return replace(
        support,
        evidence=evidence,
        auto_references=prepared.overlay,
        auto_reference_use=prepared.use,
    ), prepared


def finalize_auto_reference_result(
    result: CorrectionPipelineResult,
    prepared: PreparedAutoReferences | None,
    *,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    resolved: ResolvedRuntimeSettings,
    support: SupportAssemblyRequest,
    judge: JudgeCallable | None,
    owner_run_id: str,
    deadline_monotonic: float,
    monotonic: Callable[[], float] = time.monotonic,
    timing_clock: Callable[[], float] = time.monotonic,
    verification_only: bool = False,
) -> CorrectionPipelineResult:
    """Attach the route record, judge identity and cap gaps; identity when off.

    Every received identity reply is stored with the job before the record names its
    digest (T9). Decision 305.1: the identity judge calls are one ``identity_verify`` stage
    of the returned result (their summed durations), timed by ``timing_clock``, separate
    from the deadline clock ``monotonic``.
    """

    if prepared is None:
        return result
    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None or references.mode != "auto":
        raise AutoReferenceIntegrityError("automatic evidence needs references mode auto")

    def record_replies(replies: tuple[JudgeReply, ...]) -> None:
        registry.store_auto_reference_replies(authorization, replies)

    use = prepared.use
    carries_references = (
        prepared.evidence.bundle_sha256 is not None
        or bool(prepared.bindings)
        or bool(prepared.images)
        or bool(prepared.identity_items)
    )
    if carries_references and use is None:
        raise AutoReferenceRevokedError("automatic references require current use authority")
    if carries_references or use is not None:
        validate_auto_reference_subject(use, result.job_id, registry.store)
        assert use is not None
        registry.validate_auto_reference_prepared(use, prepared)
        if support.job_id != result.job_id or authorization.job_id != result.job_id:
            raise AutoReferenceRevokedError("automatic reference finalization job differs")

    def guarded_judge(
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
    ) -> tuple[str, str]:
        # The dispatch below already holds the lease; this check only stops later split
        # calls once a revocation has committed, without taking a nested lease.
        if use is not None:
            use.require_current()
        assert judge is not None
        started = timing_clock()
        outcome: Literal["completed", "failed", "timed_out"] = "failed"
        try:
            reply = judge(
                system_text=system_text,
                user_text=user_text,
                images=images,
                owner_run_id=owner_run_id,
                response_schema=response_schema,
            )
            outcome = "completed"
            return reply
        except TimeoutError:
            outcome = "timed_out"
            raise
        finally:
            calls.append((_stage_seconds(started, timing_clock()), outcome))

    calls: list[tuple[float | None, Literal["completed", "failed", "timed_out"]]] = []
    # The identity judgement reads the reference bytes, so it is one dispatched consumer:
    # one lease covers every split call and the reply storage, revocation marks at once,
    # purge completion waits for it, and a revocation during it invalidates the result.
    try:
        extra_call_limit = support.policy.extra_vlm_calls_limit()
    except ExtraVlmCallsUnresolvedError:
        raise AutoReferenceIntegrityError(EXTRA_VLM_CALLS_UNRESOLVED) from None
    # Use job uploads, including optional images omitted from this editor attempt.
    user_reference_digests: frozenset[str] = frozenset()
    if judge is not None and prepared.identity_items:
        user_reference_digests = frozenset(
            record.sha256
            for record in registry.store.artifacts_for_job(authorization.job_id)
            if record.kind is CorrectionArtifactKind.USER_REFERENCE_IMAGE
        )
    finalized = dispatch_auto_reference_use(
        use,
        carries_references,
        finalize_result,
        result,
        prepared,
        judge=None if judge is None else guarded_judge,
        max_identity_reference_images=references.max_identity_reference_images,
        max_extra_calls=extra_call_limit,
        owner_run_id=owner_run_id,
        remaining_seconds=lambda: deadline_monotonic - monotonic(),
        record_replies=record_replies,
        verification_only=verification_only,
        user_reference_digests=user_reference_digests,
    )
    durations = [seconds for seconds, _ in calls if seconds is not None]
    if not calls or len(durations) != len(calls):
        # No call, or a clock reading without a finite duration: a partial sum would
        # understate the stage, so nothing is recorded (as for a pipeline stage).
        return finalized
    # ``completed`` only when every call returned; otherwise the first other outcome.
    stage_outcome: Literal["completed", "failed", "timed_out"] = next(
        (item for _, item in calls if item != "completed"), "completed"
    )
    fields = {name: getattr(finalized, name) for name in CorrectionPipelineResult.model_fields}
    fields["stage_timings"] = (
        *finalized.stage_timings,
        StageTiming(stage="identity_verify", seconds=math.fsum(durations), outcome=stage_outcome),
    )
    # Construction re-runs every result validator (the timing count limit included).
    return CorrectionPipelineResult(**fields)


__all__ = [
    "attach_user_references",
    "finalize_auto_reference_result",
    "prepare_auto_reference_support",
]
