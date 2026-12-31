"""Route-owned multi-pass execution through the existing support and dispatch gates."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from image_correction.audit_plan import AuditPlan, RegionKind, RequirementKind
from image_correction.auto_reference_execution import (
    finalize_auto_reference_result,
    prepare_auto_reference_support,
)
from image_correction.auto_references import PreparedAutoReferences, planned_editor_entries
from image_correction.call_limits import fits_within
from image_correction.candidate_text import Box, ReviewedTextScope
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import EXTRA_VLM_CALLS_UNRESOLVED, ExtraVlmCallsUnresolvedError
from image_correction.correction_composition import ReviewedCorrectionComposer
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_pipeline import (
    CorrectionPipelineResult,
    PipelineStatus,
    StageTiming,
)
from image_correction.edit_batching import (
    EditGroup,
    coupling_groups,
    narrow_pass,
    partition_digest,
    partition_passes,
)
from image_correction.edit_round_reasons import (
    EDIT_ROUNDS_EXHAUSTED,
    ROUND_KEEP_UNCHANGED_OFF,
    ROUND_SCOPE_UNSUPPORTED,
)
from image_correction.editor_contracts import EditorReferenceBinding, ReferenceSupport
from image_correction.keep_unchanged import edit_delivery, off_refused
from image_correction.reference_multipass import (
    ReferencePass,
    ReferencePassExecution,
    ReferencePassRefusalError,
    objects_from_plan,
    plan_reference_passes,
)
from image_correction.references import BindingStrength
from image_correction.region_scope import narrowed_plan
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import SupportAssemblyRequest, _source_payload
from image_correction.user_supplied_references import USER_REFERENCES_OVER_REFERENCE_LIMIT
from image_correction.visual_composition import PipelineVisualVerifier

if TYPE_CHECKING:
    from image_correction.correction_api import ReviewedCorrectionBinding

# Wire constants: a batched chain refused for its deadline, and the evidence document.
EDIT_BATCH_DEADLINE_EXCEEDED = "edit_batch_deadline_exceeded"
EDIT_BATCH_DEADLINE_SCHEMA = "edit-batch-deadline-v1"

# Wire constants of the separately persisted pass report (``_persist_pass``). Its readers use
# these sets: a dispatching phase report must prove its editor sends, a verification-only one
# may have none, and any other phase is unknown and gives no media proof.
MULTIPASS_PASS_SCHEMA = "multipass-pass-v1"
PASS_PHASE = "pass"
WHOLE_PHASE = "whole"
IDENTITY_PHASE = "identity"
EDIT_ROUND_PHASE = "edit_round"
EDIT_ROUND_WHOLE_PHASE = "edit_round_whole"
DISPATCHING_PASS_PHASES = frozenset({PASS_PHASE, EDIT_ROUND_PHASE})
VERIFICATION_PASS_PHASES = frozenset({WHOLE_PHASE, IDENTITY_PHASE, EDIT_ROUND_WHOLE_PHASE})


def run_reference_passes(
    *,
    composer: ReviewedCorrectionComposer,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    resolved: ResolvedRuntimeSettings,
    support: SupportAssemblyRequest,
    service_id: str,
    visual: PipelineVisualVerifier,
    deadline_monotonic: float,
    cancelled: Callable[[], bool],
    select_transport_source: Callable[[bytes, float], None],
    single_pass_refusal: str | None = None,
) -> CorrectionPipelineResult | None:
    """Return None for the exact single-pass path; never send a partial refused plan.

    The region-drop probe (B4a) is an extra SAM run outside every pipeline attempt, so it is
    timed here and its stage joins the returned chain's timings (decision 386).

    ``single_pass_refusal`` (decision 1048, one editor call per planning dispatch): plan the
    passes and apply every refusal exactly as above, but where the plan would need more than
    one pass, refuse with this code before any editor call instead of executing the chain.
    """

    if single_pass_refusal is not None and (
        type(single_pass_refusal) is not str or not single_pass_refusal
    ):
        raise TypeError("single-pass refusal code is invalid")
    probe_timings: list[StageTiming] = []
    result = _run_reference_passes(
        composer=composer,
        registry=registry,
        authorization=authorization,
        resolved=resolved,
        support=support,
        service_id=service_id,
        visual=visual,
        deadline_monotonic=deadline_monotonic,
        cancelled=cancelled,
        select_transport_source=select_transport_source,
        probe_timings=probe_timings,
        single_pass_refusal=single_pass_refusal,
    )
    if result is None or not probe_timings:
        return result
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    fields["stage_timings"] = (*probe_timings, *result.stage_timings)
    # Construction re-runs every result validator (the timing count limit included).
    return CorrectionPipelineResult(**fields)


def _run_reference_passes(
    *,
    composer: ReviewedCorrectionComposer,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    resolved: ResolvedRuntimeSettings,
    support: SupportAssemblyRequest,
    service_id: str,
    visual: PipelineVisualVerifier,
    deadline_monotonic: float,
    cancelled: Callable[[], bool],
    select_transport_source: Callable[[bytes, float], None],
    probe_timings: list[StageTiming],
    single_pass_refusal: str | None = None,
) -> CorrectionPipelineResult | None:

    correction = resolved.settings.correction
    settings = None if correction is None else correction.references
    batching = None if correction is None else correction.edit_batching
    multipass_enabled = settings is not None and settings.multipass.enabled
    if not multipass_enabled and batching is None:
        return None
    capabilities = support.capabilities
    if capabilities is None:
        return None
    plan = support.reviewed_plan.plan
    if support.user_mask is not None and len(plan.edits) > 1 and support.dropped_edit_ids is None:
        # B4a: a masked job plans its passes from the edits the mask leaves, so a dropped edit
        # is never grouped, batched or sent. A refusal here is the single-pass path's to answer.
        probe_started = time.monotonic()
        dropped = composer.region_drop(
            support,
            external_cancel_requested=cancelled,
            placement_authority=registry.resolve_placement(
                authorization.job_id, actor_id=authorization.actor_id
            ),
        )
        probe_timings.append(
            StageTiming(
                stage="region_drop",
                seconds=max(0.0, time.monotonic() - probe_started),
                outcome="completed",
            )
        )
        if dropped is None:
            return None
        if dropped:
            support = replace(support, dropped_edit_ids=dropped)
            plan = narrowed_plan(plan, dropped)
    by_edit = {item.id: item.reference_ids for item in plan.edits}
    strengths: dict[str, set[BindingStrength]] = {}
    if support.evidence is not None:
        for reference_binding in support.evidence.reference_bindings:
            strengths.setdefault(reference_binding.reference_asset_id, set()).add(
                reference_binding.binding_strength
            )
    auto_mode = settings is not None and settings.mode == "auto"
    material = registry.auto_reference_material(authorization) if auto_mode else None
    if material is not None and material.bundle is not None:
        for outcome in material.evidence.keywords:
            if outcome.decision != "reference_edit":
                continue
            entries = planned_editor_entries(
                material.bundle,
                outcome.requirement_id,
                kept=material.evidence.catalogue_kept(outcome.requirement_id),
                edit_plan=support.edit_reference_plan,
            )
            assets = tuple(entry.binding.reference_asset_id for entry, _ in entries)
            for edit_id in outcome.edit_ids:
                by_edit[edit_id] = tuple(dict.fromkeys((*by_edit[edit_id], *assets)))
            for entry, _ in entries:
                strengths.setdefault(entry.binding.reference_asset_id, set()).add(
                    entry.binding.binding_strength
                )
    all_refs = frozenset(value for values in by_edit.values() for value in values)
    route_cap = (
        0
        if capabilities.reference_support is ReferenceSupport.NONE
        else capabilities.max_reference_images
    )
    budget = support.policy.reference_budget(route_cap)
    cap = budget
    if settings is not None and settings.mode == "auto":
        cap = min(cap, settings.total_reference_limit)
    user_ids = tuple(item.reference_id for item in support.user_references or ())
    # Decision 301d: a configured batching block owns the sequential mode (one pass per
    # coupled group); the legacy per-kind split runs only without it.
    sequential = batching is None and _sequential_add(resolved, plan)
    # Local import: ``edit_rounds`` imports this module's persistence helper.
    from image_correction.edit_rounds import (
        effective_edit_rounds,
        retry_shaped,
        round_skip_reason,
    )

    mandatory = frozenset(
        value
        for value in all_refs
        if not strengths.get(value)
        or not strengths[value].issubset(
            {BindingStrength.SHOULD_GUIDE, BindingStrength.CONTEXT_ONLY}
        )
    )

    def refusal(code: str) -> CorrectionPipelineResult:
        # Capability absence guarantees no editor call, even before support is assembled.
        binding = composer.compose(
            authorization.authorization_id,
            replace(support, capabilities=None),
            external_cancel_requested=cancelled,
        )
        result = binding.runner(binding.work)
        return result.model_copy(
            update={"status": PipelineStatus.UNSUPPORTED, "reason_codes": (code,)}
        )

    if user_ids:
        # Decision 506: every pass sends the job's user references first, so each pass plans
        # its plan references into what is left of the budget. A set the editor cannot take, or
        # that does not fit beside a pass, refuses the chain under a label before any editor
        # call; the references are never dropped from one pass silently.
        if route_cap == 0:
            return refusal("references_unsupported")
        if len(user_ids) > budget:
            return refusal(USER_REFERENCES_OVER_REFERENCE_LIMIT)
        cap = max(0, cap - len(user_ids))
    editor_placed = any(region.kind is RegionKind.EDITOR_PLACED for region in plan.regions)
    groups: tuple[EditGroup, ...] = ()
    partition: str | None = None
    if batching is not None:
        # Decision 301d (R-252): at most the route's maximum of plan edits per request.
        try:
            max_edits = batching.max_edits_for(service_id)
        except ValueError:
            return refusal("edit_batch_route_unconfigured")
        if batching.mode == "one_pass":
            if len(plan.edits) > max_edits:
                return refusal("edit_batch_size_exceeded")
        elif len(plan.edits) > max_edits or batching.mode == "sequential":
            try:
                groups = coupling_groups(
                    plan,
                    references_by_edit=by_edit,
                    mandatory_reference_ids=mandatory,
                    reference_cap=cap,
                    overflow_policy="refuse"
                    if settings is None
                    else settings.multipass.object_overflow_policy,
                )
                if len(plan.edits) > max_edits or len(groups) > 1:
                    if editor_placed:
                        # An editor-placed ADD has no support mask: it stays isolated.
                        return refusal("editor_placed_batching_unsupported")
                    passes = partition_passes(
                        groups, mode=batching.mode, max_edits=max_edits, reference_cap=cap
                    )
                    partition = partition_digest(
                        passes, mode=batching.mode, max_edits=max_edits, reference_cap=cap
                    )
            except ReferencePassRefusalError as error:
                return refusal(error.code)
    if partition is None:
        if settings is None or not settings.multipass.enabled:
            return None
        if len(all_refs) <= cap and not sequential:
            return None
        if sequential and not all_refs:
            # A reference-free object pass sends no reference, so the route's reference
            # capacity is not a constraint on it.
            cap = max(cap, 1)
        if editor_placed:
            # Decision 289a: a partial pass defers requirements to later passes, and an
            # unverifiable partial result must not end the job; the plan is refused whole.
            return refusal("editor_placed_multipass_unsupported")
        try:
            objects = objects_from_plan(
                plan, references_by_edit=by_edit, mandatory_reference_ids=mandatory
            )
            passes = plan_reference_passes(objects, reference_cap=cap, settings=settings.multipass)
        except ReferencePassRefusalError as error:
            return refusal(error.code)
        if single_pass_refusal is not None:
            # Decision 1048: a plan that needs a pass chain is never sent as one request.
            return refusal(single_pass_refusal)
        pass_timeout = settings.multipass.pass_timeout_seconds
    else:
        assert batching is not None
        if single_pass_refusal is not None:
            # Decision 1048: more edits than one request may carry (or several coupled
            # groups) is never sent as one request, and never split into several.
            return refusal(single_pass_refusal)
        pass_timeout = batching.pass_timeout_seconds
        # R-248: the pass count has no product cap; a chain whose deadline cannot hold one
        # pass and one verification window per pass is refused before any editor call.
        needed = 2 * len(passes) * pass_timeout
        available = deadline_monotonic - time.monotonic()
        if needed > available:
            _persist_deadline_refusal(
                registry,
                support.job_id,
                partition=partition,
                passes=len(passes),
                pass_timeout=pass_timeout,
                needed=needed,
                available=available,
            )
            return refusal(EDIT_BATCH_DEADLINE_EXCEEDED)
    if correction is not None:
        composite_route = correction.preservation[service_id].strategy == "deterministic_composite"
        for item in passes:
            choice_refusal = edit_delivery(
                composite_route=composite_route,
                has_user_mask=support.user_mask is not None,
                whole_picture=not _is_local_pass(plan, item.edit_ids),
                requested=support.policy.keep_unchanged,
            ).refusal
            if choice_refusal is not None:
                # One refused pass refuses the whole chain before its first editor call.
                return refusal(choice_refusal)
    if user_ids:
        passes = tuple(_with_user_references(item, user_ids) for item in passes)
    # Bind the job store once, preserving spent extras across candidates and processes.
    # None is an unlimited allowance (decision 457); it is still bound and counted per call.
    try:
        extra_budget = support.policy.extra_vlm_calls_limit()
    except ExtraVlmCallsUnresolvedError:
        return refusal(EXTRA_VLM_CALLS_UNRESOLVED)
    if auto_mode:
        if material is None:
            return refusal("multipass_vlm_budget_unbound")
        planned = material.evidence
        remaining = planned.execution_extra_vlm_calls_remaining
        if remaining is None and not planned.execution_extra_vlm_calls_unlimited:
            return refusal("multipass_vlm_budget_unbound")
        if not fits_within(remaining, extra_budget):
            return refusal("multipass_vlm_budget_unbound")
        extra_budget = remaining
    registry.store.bind_multipass_vlm_budget(support.job_id, extra_calls=extra_budget)
    identity_call_id = ""

    def claim_call(call_id: str) -> None:
        if cancelled() or time.monotonic() >= active_deadline:
            raise TimeoutError("multipass VLM deadline or cancellation")
        registry.store.claim_multipass_vlm_call(support.job_id, call_id)

    def identity_judge(**kwargs: Any) -> tuple[str, str]:
        if cancelled() or time.monotonic() >= deadline_monotonic:
            raise TimeoutError("multipass shared identity budget or deadline exhausted")
        claim_call(identity_call_id)
        return visual.complete_inline(**kwargs, deadline_monotonic=active_deadline)

    previous = _source_payload(support)
    active_deadline = deadline_monotonic
    masks: list[bytes] = []
    results: list[CorrectionPipelineResult] = []
    bindings: list[ReviewedCorrectionBinding] = []
    prepared_sets: list[PreparedAutoReferences | None] = []
    supports: list[SupportAssemblyRequest] = []

    def deadline_refusal() -> CorrectionPipelineResult:
        code = "multipass_deadline_budget_unavailable"
        if not results:
            return refusal(code)
        timed_out = results[-1].model_copy(
            update={"status": PipelineStatus.TIMED_OUT, "reason_codes": (code,)}
        )
        return _chain(timed_out, results, ())

    placement_authority = registry.resolve_placement(
        authorization.job_id, actor_id=authorization.actor_id
    )
    # Decision 282c/F4: a pass (sequential object pass or reference-overflow pass) whose
    # only defect is its own edits' requirements is re-edited by the same editor from that
    # pass's candidate, keeping everything already present, up to the configured round
    # maximum per pass.
    rounds = effective_edit_rounds(support, resolved)
    tags: list[str] = []
    # Decision 301d: a batched chain edits each pass's source inside the pass's own support;
    # the whole check needs every carried-forward support, so a missing one fails closed.
    own_support = partition is not None
    whole_support_complete = True
    for index, scope in enumerate(passes, start=1):
        pass_round = 1
        # A batched round re-edits only the coupled groups of its pass's failed edits.
        run_scope = scope
        while True:
            # Every evidence entry, re-edit rounds included, has its own ordinal.
            ordinal = len(results) + 1
            object_tag = (
                scope.object_id if pass_round == 1 else f"{scope.object_id}-round-{pass_round}"
            )
            if cancelled():
                stopped = (results[-1] if results else refusal("multipass_cancelled")).model_copy(
                    update={
                        "status": PipelineStatus.CANCELLED,
                        "reason_codes": ("multipass_cancelled",),
                        "final_decision": None,
                    }
                )
                return _chain(stopped, results, ()) if results else stopped
            # Every still-unexecuted pass and one verification window per evidence entry
            # receives a bounded window.
            remaining_windows = 2 * (len(passes) - index + 1) + len(results)
            if time.monotonic() + remaining_windows * pass_timeout > deadline_monotonic:
                return deadline_refusal()
            pass_deadline = min(deadline_monotonic, time.monotonic() + pass_timeout)
            select_transport_source(previous.data, pass_deadline)
            active_deadline = pass_deadline
            pending = frozenset(
                value
                for later in passes[index:]
                for edit in plan.edits
                if edit.id in later.edit_ids
                for value in edit.requirement_ids
            )
            pending |= frozenset(
                item.id
                for item in plan.requirements
                if index < len(passes)
                and item.kind
                in {
                    RequirementKind.COUNT,
                    RequirementKind.NEGATIVE,
                    RequirementKind.RELATION,
                    RequirementKind.GLOBAL,
                    RequirementKind.EVENT,
                }
                and item.id
                not in {
                    value
                    for edit in plan.edits
                    if edit.id in scope.edit_ids
                    for value in edit.requirement_ids
                }
            )
            # Global/dependent checks involving a later object belong to whole-request
            # verification.
            while True:
                expanded = pending | frozenset(
                    item.id for item in plan.requirements if set(item.depends_on) & pending
                )
                if expanded == pending:
                    break
                pending = expanded
            support_remaining = pass_deadline - time.monotonic()
            if support_remaining <= 0:
                return deadline_refusal()
            scoped_support, prepared = prepare_auto_reference_support(
                registry=registry,
                authorization=authorization,
                support=replace(
                    support,
                    deadline_monotonic=pass_deadline,
                    sam_timeout_seconds=min(support.sam_timeout_seconds, support_remaining),
                ),
                resolved=resolved,
                service_id=service_id,
                capabilities=capabilities,
                # Rights must cover the whole candidate horizon, not only this pass.
                deadline_monotonic=deadline_monotonic,
                reference_pass=run_scope,
            )

            def scoped_claim(category: str, object_id: str = object_tag) -> None:
                claim_call(category if category == "visual-whole" else f"{category}-{object_id}")

            binding = composer.compose(
                authorization.authorization_id,
                scoped_support,
                external_cancel_requested=cancelled,
                placement_authority=placement_authority,
                auto_reference_store=registry.store
                if prepared is not None and prepared.use is not None
                else None,
                reference_pass=ReferencePassExecution(
                    run_scope,
                    ordinal,
                    previous,
                    pending,
                    () if own_support else tuple(masks),
                    scoped_claim,
                    own_support=own_support,
                ),
            )
            work = binding.work.model_copy(update={"deadline_monotonic": pass_deadline})
            raw_result = binding.runner(work)
            if pass_round > 1 and keep_unchanged_off_refused(raw_result):
                # The re-edit was narrowed to a local edit and nothing was sent.
                return _chain(_with_reason(results[-1], ROUND_KEEP_UNCHANGED_OFF), results, ())
            _persist_pass(
                registry, raw_result, ordinal, partition=partition, user_reference_ids=user_ids
            )
            identity_call_id = f"identity-pass-{object_tag}"
            result = finalize_auto_reference_result(
                raw_result,
                prepared,
                registry=registry,
                authorization=authorization,
                resolved=resolved,
                support=scoped_support,
                judge=identity_judge if prepared is not None else None,
                owner_run_id=f"{support.job_id}.multipass-{ordinal}",
                deadline_monotonic=pass_deadline,
            )
            results.append(result)
            _persist_pass(
                registry, result, ordinal, partition=partition, user_reference_ids=user_ids
            )
            bindings.append(binding)
            prepared_sets.append(prepared)
            supports.append(scoped_support)
            tags.append(object_tag)
            mask = (
                result.composite.support_mask_png
                if result.composite
                else binding.work.diagnostic_support_mask_png
            )
            # Every result that continues the chain is carried forward with its support.
            if mask is not None:
                masks.append(mask)
            else:
                whole_support_complete = False
            if (
                result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                and result.final_candidate is not None
            ):
                break
            owners = _retry_owners(result, binding, scoped_support, scope)
            if owners is None or pass_round >= rounds:
                if owners is not None and rounds > 1:
                    result = _with_reason(result, EDIT_ROUNDS_EXHAUSTED)
                elif rounds > 1 and (
                    skipped := round_skip_reason(
                        result, binding, scoped_support, within=scope.edit_ids
                    )
                ):
                    result = _with_reason(result, skipped)
                return _chain(result, results, ())
            if prepared is not None or result.auto_references is not None:
                # Automatic reference identity is bound to one candidate (as in the
                # single-pass rounds); a re-edit would need a new identity judgement.
                return _chain(_with_reason(result, ROUND_SCOPE_UNSUPPORTED), results, ())
            assert result.final_candidate is not None
            previous = result.final_candidate
            if own_support:
                try:
                    run_scope = _with_user_references(narrow_pass(scope, groups, owners), user_ids)
                except ReferencePassRefusalError as error:
                    return _chain(_with_reason(result, error.code), results, ())
            pass_round += 1
        previous = result.final_candidate
    final = results[-1]
    if own_support and not whole_support_complete:
        return _chain(
            final.model_copy(
                update={
                    "status": PipelineStatus.NEEDS_REVIEW,
                    "reason_codes": ("multipass_whole_support_unavailable",),
                }
            ),
            results,
            (),
        )
    final_verifications: list[CorrectionPipelineResult] = []
    terminal_binding = bindings[-1]
    # The user references travel in every pass; the whole check sees each reference once, bound
    # to the requirements, edits and regions of every pass that sent it.
    whole_references = _merged_references(
        reference
        for binding in bindings
        if binding.work.edit_request is not None
        for reference in binding.work.edit_request.references
    )
    terminal_prepared = prepared_sets[-1]
    if terminal_prepared is not None:
        expected_edits = frozenset(
            edit_id
            for item in terminal_prepared.evidence.keywords
            if item.decision == "reference_edit"
            for edit_id in item.edit_ids
        )
        verified_edits = frozenset(
            edit_id
            for prepared in prepared_sets
            if prepared is not None
            for edit_id in (prepared.selected_edit_ids or ())
        )
        if not expected_edits.issubset(verified_edits):
            return _chain(
                final.model_copy(
                    update={
                        "status": PipelineStatus.NEEDS_REVIEW,
                        "reason_codes": ("multipass_identity_scope_incomplete",),
                    }
                ),
                results,
                (),
            )
        if terminal_prepared.evidence.bundle_sha256 is not None:
            if terminal_prepared.use is None:
                raise ValueError("whole verification needs current reference authority")
            registry.bind_auto_reference_whole_verification(
                terminal_prepared.use,
                tuple(prepared for prepared in prepared_sets if prepared is not None),
            )
    whole_deadline = min(deadline_monotonic, time.monotonic() + pass_timeout)
    select_transport_source(previous.data, whole_deadline)
    active_deadline = whole_deadline
    whole_work = terminal_binding.work.model_copy(update={"deadline_monotonic": whole_deadline})
    execution = terminal_binding.work._reference_pass
    assert execution is not None
    whole_work._reference_pass = replace(
        execution,
        whole_regions=tuple(
            {
                region.region_id: region
                for binding in bindings
                if binding.work.edit_request is not None
                for region in binding.work.edit_request.regions
            }.values()
        ),
        whole_support_masks=tuple(masks) if own_support else (),
    )
    if terminal_binding.whole_verifier is None:
        raise ValueError("multipass route has no whole-request verifier")
    whole = terminal_binding.whole_verifier(whole_work, final, whole_references)
    _persist_pass(
        registry,
        whole,
        len(passes),
        phase=WHOLE_PHASE,
        partition=partition,
        user_reference_ids=user_ids,
    )
    if whole.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS:
        terminal = whole
        if rounds > 1 and retry_shaped(whole):
            # A whole-request failure has no pass scope the rounds own: named stop (RR2).
            terminal = _with_reason(whole, ROUND_SCOPE_UNSUPPORTED)
        return _chain(terminal, results, [whole])
    # One whole-request visual call, then every automatic identity against that final.
    for ordinal, (prepared, scoped_support) in enumerate(
        zip(prepared_sets, supports, strict=True), start=1
    ):
        verify_deadline = (
            whole_deadline
            if ordinal == 1
            else min(deadline_monotonic, time.monotonic() + pass_timeout)
        )
        select_transport_source(previous.data, verify_deadline)
        active_deadline = verify_deadline
        identity_call_id = f"identity-final-{tags[ordinal - 1]}"
        checked = finalize_auto_reference_result(
            whole,
            prepared,
            registry=registry,
            authorization=authorization,
            resolved=resolved,
            support=scoped_support,
            judge=identity_judge if prepared is not None else None,
            owner_run_id=f"{support.job_id}.multipass-final-{ordinal}",
            deadline_monotonic=verify_deadline,
            verification_only=True,
        )
        final_verifications.append(checked)
        _persist_pass(registry, checked, ordinal, phase=IDENTITY_PHASE, partition=partition)
        if checked.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS:
            return _chain(checked, results, final_verifications)
        final = checked
    return _chain(final, results, final_verifications)


def _retry_owners(
    result: CorrectionPipelineResult,
    binding: ReviewedCorrectionBinding,
    support: SupportAssemblyRequest,
    scope: ReferencePass,
) -> tuple[str, ...] | None:
    """The pass's own edits owning every violated requirement of a clean pass, else None.

    A violated requirement owned by an earlier kind (a present kind lost) or by no edit
    stops the passes instead (the fail-closed rounds allowlist of ``round_scope``).
    """

    from image_correction.edit_rounds import round_scope

    owners = round_scope(result, binding, support, 2)
    if owners is None or not set(owners.edit_ids).issubset(scope.edit_ids):
        return None
    return owners.edit_ids


def _merged_references(
    references: Iterable[EditorReferenceBinding],
) -> tuple[EditorReferenceBinding, ...]:
    """One binding per reference id, in first-seen order, with the union (stable order) of the
    requirement, edit and region ids of every binding that sent it."""

    merged: dict[str, EditorReferenceBinding] = {}
    for reference in references:
        first = merged.get(reference.reference_id)
        if first is None:
            merged[reference.reference_id] = reference
            continue
        merged[reference.reference_id] = first.model_copy(
            update={
                name: tuple(dict.fromkeys((*getattr(first, name), *getattr(reference, name))))
                for name in ("requirement_ids", "edit_ids", "region_ids")
            }
        )
    return tuple(merged.values())


def _with_user_references(scope: ReferencePass, user_ids: tuple[str, ...]) -> ReferencePass:
    """The pass scope with the job's user references first (decision 506), each once."""

    plan_ids = (value for value in scope.reference_ids if value not in user_ids)
    return replace(scope, reference_ids=(*user_ids, *plan_ids))


def _is_local_pass(plan: AuditPlan, edit_ids: Collection[str]) -> bool:
    """Whether no edit of the pass changes the whole picture."""

    whole = {region.id for region in plan.regions if region.kind is RegionKind.GLOBAL}
    return not any(
        whole.intersection(edit.region_ids) for edit in plan.edits if edit.id in edit_ids
    )


def keep_unchanged_off_refused(result: CorrectionPipelineResult) -> bool:
    """Whether the pipeline refused this edit before the editor: Off on a composited edit."""

    return result.editor_result is None and off_refused(result.reason_codes)


def _with_reason(result: CorrectionPipelineResult, code: str) -> CorrectionPipelineResult:
    return result.model_copy(
        update={"reason_codes": tuple(dict.fromkeys((*result.reason_codes, code)))}
    )


def _sequential_add(resolved: ResolvedRuntimeSettings, plan: Any) -> bool:
    """Whether ``automatic_add.multi_kind_mode: sequential`` splits this plan (282b).

    Only a plan of two or more ADD edits, as the automatic count-reading planner builds,
    runs one pass per object kind; every other plan keeps its own path.
    """

    from image_correction.audit_plan import EditOperationKind

    correction = resolved.settings.correction
    automatic = None if correction is None else correction.review.automatic_add
    return (
        automatic is not None
        and automatic.enabled
        and automatic.multi_kind_mode == "sequential"
        and len(plan.edits) > 1
        and all(edit.operation is EditOperationKind.ADD for edit in plan.edits)
    )


def _persist_pass(
    registry: ReviewedExecutionRegistry,
    result: CorrectionPipelineResult,
    ordinal: int,
    *,
    phase: str = PASS_PHASE,
    partition: str | None = None,
    user_reference_ids: tuple[str, ...] = (),
) -> None:
    """Retain before the next dispatch; the store's revocation/purge gate still applies.

    A batched chain (decision 301d) binds its partition digest into every report, and a report
    names the user references its pass sent (decision 506).
    """
    from image_correction.candidate_coordinator import _result_summary

    if phase not in DISPATCHING_PASS_PHASES | VERIFICATION_PASS_PHASES:
        # A phase its readers do not know would be written but never proven.
        raise ValueError(f"unknown pass report phase {phase!r}")
    editor = result.editor_result
    if editor is not None and editor.candidate is not None:
        registry.store.add_artifact(
            result.job_id,
            CorrectionArtifactKind.RAW_CANDIDATE,
            editor.candidate.descriptor.media_type.value,
            editor.candidate.data,
        )
    if result.restored_candidate is not None:
        restored = result.restored_candidate
        registry.store.add_artifact(
            result.job_id,
            CorrectionArtifactKind.RESTORED_CANDIDATE,
            restored.descriptor.media_type.value,
            restored.data,
        )
    composite_id = None
    mask_id = None
    if result.composite is not None:
        artifact, _ = registry.store.add_artifact(
            result.job_id,
            CorrectionArtifactKind.COMPOSITE_CANDIDATE,
            "image/png",
            result.composite.final.data,
        )
        composite_id = artifact.artifact_id
        artifact, _ = registry.store.add_artifact(
            result.job_id,
            CorrectionArtifactKind.SUPPORT_MASK,
            "image/png",
            result.composite.support_mask_png,
        )
        mask_id = artifact.artifact_id
    summary = _result_summary(
        result, composite_artifact_id=composite_id, support_mask_artifact_id=mask_id
    )
    document: dict[str, object] = {
        "schema_version": MULTIPASS_PASS_SCHEMA,
        "ordinal": ordinal,
        "phase": phase,
        "result": summary,
    }
    if partition is not None:
        document["edit_batch_partition_sha256"] = partition
    if user_reference_ids:
        document["user_reference_ids"] = list(user_reference_ids)
    report = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    registry.store.add_artifact(
        result.job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", report
    )


def _persist_deadline_refusal(
    registry: ReviewedExecutionRegistry,
    job_id: str,
    *,
    partition: str,
    passes: int,
    pass_timeout: float,
    needed: float,
    available: float,
) -> None:
    """The needed and available seconds of a refused chain, bound to its partition."""

    document = {
        "schema_version": EDIT_BATCH_DEADLINE_SCHEMA,
        "reason_code": EDIT_BATCH_DEADLINE_EXCEEDED,
        "edit_batch_partition_sha256": partition,
        "passes": passes,
        "pass_timeout_seconds": pass_timeout,
        "needed_seconds": needed,
        # Millisecond resolution; a spent deadline reads as a negative value.
        "available_seconds": round(available, 3),
    }
    report = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    registry.store.add_artifact(
        job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", report.encode()
    )


def _chain(
    result: CorrectionPipelineResult,
    passes: list[CorrectionPipelineResult],
    final_verifications: list[CorrectionPipelineResult] | tuple[()],
) -> CorrectionPipelineResult:
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    fields.update(
        multipass=tuple(passes),
        multipass_final_verifications=tuple(final_verifications),
        multipass_whole_verified=len(final_verifications) == len(passes)
        and all(
            item.status is PipelineStatus.PASSED_AUTOMATED_CHECKS for item in final_verifications
        ),
    )
    if not fields["multipass_whole_verified"]:
        fields["reason_codes"] = tuple(
            dict.fromkeys((*result.reason_codes, "multipass_partial_candidate"))
        )
    fields["text_scope"] = (
        _whole_text_scope(result, passes) if fields["multipass_whole_verified"] else None
    )
    return CorrectionPipelineResult(**fields)


def _whole_text_scope(
    result: CorrectionPipelineResult, passes: list[CorrectionPipelineResult]
) -> ReviewedTextScope | None:
    technical = result.technical_report
    final = result.final_candidate
    first = passes[0].text_scope if passes else None
    if first is None or technical is None or final is None:
        return None
    source = technical.source_sha256
    if final.descriptor.size != first.size or final.descriptor.sha256 != technical.candidate_sha256:
        return None
    regions: dict[str, Box] = {}
    ambiguous: set[str] = set()
    previous = source
    for item in passes:
        scope = item.text_scope
        candidate = item.final_candidate
        if (
            scope is None
            or candidate is None
            or scope.source_sha256 not in {source, previous}
            or scope.candidate_sha256 != candidate.descriptor.sha256
            or scope.size != first.size
            or scope.plan_sha256 != first.plan_sha256
        ):
            return None
        for key, box in scope.regions.items():
            if regions.setdefault(key, box) != box:
                ambiguous.add(key)
        previous = scope.candidate_sha256
    if previous != technical.candidate_sha256:
        return None
    return ReviewedTextScope(
        plan_sha256=first.plan_sha256,
        source_sha256=source,
        candidate_sha256=previous,
        size=first.size,
        regions={key: box for key, box in regions.items() if key not in ambiguous},
    )
