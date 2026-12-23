"""Deterministic binding of Qwen observations to a trusted requirement ledger."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from enum import StrEnum
from typing import Annotated, Any, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    NormalizedBox,
    ObservationType,
    Recommendation,
    RegionKind,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    CarrierRow,
    CoverageVerdict,
    LedgerStatus,
    RequirementLedger,
    effective_count_edit,
    negative_carrier_rows,
    operation_facts,
)

# Application-owned evidence for an inapplicable carrier row in a frozen edit plan.
NEGATIVE_CARRIER_EVIDENCE = "Row describes the target of a typed negative requirement."
NEGATIVE_EDIT_CARRIER_PREFIX = "Source observation of a typed negative edit target: "
# Protocol-bound reason code of a row read as satisfied although a row it depends on is not.
OBSERVATION_DEPENDENCY_CONFLICT: Final = "observation_dependency_conflict"


class ReconciliationModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class ObservationBinding(ReconciliationModel):
    """Image evidence for exactly one pre-existing requirement ID."""

    requirement_id: RegistryId
    status: RequirementStatus
    observation_type: ObservationType
    evidence: Annotated[str, Field(min_length=1, max_length=2_048)]
    boxes_xyxy_norm: Annotated[tuple[NormalizedBox, ...], Field(default=(), max_length=64)]

    @field_validator("evidence")
    @classmethod
    def evidence_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("observation evidence must not be blank")
        return value

    @model_validator(mode="after")
    def general_status_semantics_are_valid(self) -> Self:
        if (self.status is RequirementStatus.NOT_APPLICABLE) != (
            self.observation_type is ObservationType.NOT_APPLICABLE
        ):
            raise ValueError("not_applicable status and observation must be paired")
        if (
            self.observation_type
            in {
                ObservationType.OCCLUDED,
                ObservationType.OUT_OF_FRAME,
                ObservationType.TOO_SMALL,
            }
            and self.status is not RequirementStatus.UNVERIFIABLE
        ):
            raise ValueError("unclear image evidence must remain unverifiable")
        return self


class QwenObservationReport(ReconciliationModel):
    """Qwen output that cannot redefine requirement meaning or provenance."""

    contract_version: Literal["1"] = "1"
    stage: Literal["requirement_observation"] = "requirement_observation"
    ledger_sha256: Sha256Digest
    observations: Annotated[tuple[ObservationBinding, ...], Field(max_length=512)]
    recommendation: Recommendation
    edit_requirement_ids: Annotated[tuple[RegistryId, ...], Field(default=(), max_length=512)]
    coverage_notes: Annotated[str, Field(min_length=1, max_length=4_096)]

    @field_validator("coverage_notes")
    @classmethod
    def coverage_notes_are_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("coverage notes must not be blank")
        return value

    @field_validator("edit_requirement_ids")
    @classmethod
    def edit_bindings_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("edit requirement bindings must be unique")
        return value


class ReconciliationOutcome(StrEnum):
    NO_OP = "no_op"
    EDIT = "edit"
    NEEDS_REVIEW = "needs_review"


class ObservationReconciliation(ReconciliationModel):
    outcome: ReconciliationOutcome
    reason_codes: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=128)]
    covered_requirement_ids: Annotated[tuple[RegistryId, ...], Field(max_length=512)]
    edit_authorized: bool
    report: QwenObservationReport | None = None

    @field_validator("reason_codes", "covered_requirement_ids")
    @classmethod
    def collections_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("reconciliation identifiers must be unique")
        return value

    @model_validator(mode="after")
    def authorization_requires_complete_edit_outcome(self) -> Self:
        if self.edit_authorized != (self.outcome is ReconciliationOutcome.EDIT):
            raise ValueError("only a complete edit reconciliation may authorize editing")
        return self


def replaced_entity_ids(
    rows: Iterable[tuple[CarrierRow, RequirementStatus]],
    edit_ids: Collection[str],
    *,
    edit_job: bool,
) -> frozenset[str]:
    """Source entities explicitly targeted by an eligible, violated removal."""
    if not edit_job:
        return frozenset()
    items = tuple(rows)
    edits = frozenset(edit_ids)
    carriers = negative_carrier_rows((row for row, _ in items), include_edit_targets=True)
    taken = {
        row.negative_target
        for row, status in items
        if (
            row.kind is RequirementKind.NEGATIVE
            and row.requested_edit
            and status is RequirementStatus.VIOLATED
            and row.id in edits
            and row.negative_target in carriers
        )
    }
    return frozenset(
        row.id
        for row, status in items
        if row.kind is RequirementKind.ENTITY
        and status is RequirementStatus.SATISFIED
        and row.id in taken
    )


def counted_removal_source_ids(
    rows: Iterable[tuple[str, RequirementKind, Collection[str]]], counted_ids: Collection[str]
) -> frozenset[str]:
    """Entities a counted removal takes some, not all, of the instances from (n7fix).

    ``rows`` are ``(id, kind, depends_on)`` and ``counted_ids`` are the requirements one counted
    removal repairs. The entity is the row itself when it is an entity, or the entity rows it
    depends on, the same structure the ledger's
    ``bound_edit_counts`` binds. Unlike ``replaced_entity_ids`` the entity stays applicable after
    the edit (the kept instances are still there), so only the unqualified "keep this entity"
    goal and editor requirement are dropped, never its verification.
    """

    items = {identifier: (kind, depends_on) for identifier, kind, depends_on in rows}
    taken: set[str] = set()
    for identifier in counted_ids:
        row = items.get(identifier)
        if row is None:
            continue
        kind, depends_on = row
        if kind is RequirementKind.ENTITY:
            taken.add(identifier)
        taken.update(
            target
            for target in depends_on
            if target in items and items[target][0] is RequirementKind.ENTITY
        )
    return frozenset(taken)


def plan_carrier_row(item: Any) -> CarrierRow:
    return CarrierRow(
        item.id,
        item.kind,
        item.source.start,
        item.source.end,
        item.depends_on,
        item.requested_edit,
        item.negative_target,
    )


def plan_replaced_entity_ids(plan: Any) -> frozenset[str]:
    """``replaced_entity_ids`` over a plan: its edits' bound requirements are the edit ids."""

    legacy = replaced_entity_ids(
        ((plan_carrier_row(item), item.status) for item in plan.requirements),
        {identifier for edit in plan.edits for identifier in edit.requirement_ids},
        edit_job=getattr(plan, "edit_job", None) == "edit-v1",
    )
    return legacy | {
        edit.replacement_source_id for edit in plan.edits if edit.replacement_source_id is not None
    }


def plan_counted_removal_source_ids(plan: Any) -> frozenset[str]:
    """``counted_removal_source_ids`` over a plan: the requirements of every count-region edit."""

    counted_regions = {
        region.id
        for region in plan.regions
        if getattr(region, "selection", None) is RegionSelection.COUNT
    }
    return counted_removal_source_ids(
        ((item.id, item.kind, item.depends_on) for item in plan.requirements),
        {
            identifier
            for edit in plan.edits
            if counted_regions.intersection(edit.region_ids)
            for identifier in edit.requirement_ids
        },
    )


def pending_recheck_ids(
    ledger: RequirementLedger,
    statuses: Mapping[str, RequirementStatus],
    edit_ids: Collection[str],
) -> frozenset[str]:
    """Requirements judged SATISFIED only because their violated dependency is not yet edited.

    T-LEDGER-FOLD, decision 559 (Q1=A): a SATISFIED dependent whose every non-SATISFIED
    dependency is VIOLATED and slated for edit (``edit_ids``) is not a dependency conflict: the
    checker saw only the dependent's own words in the source image, and the edit changes its
    dependency. It is never attested from the source image; the post-edit verification still
    judges it (count route, decisions 309 and 316). Any other non-SATISFIED dependency (violated
    but not slated, unverifiable, not applicable) keeps the conflict. The rule is transitive: a
    SATISFIED item resting on a pending item is pending too (its truth rests on the same edit).
    A negative is never pending: "nothing of this kind" judged from the source image stays an
    ordinary conflict. A pure function of ledger, statuses and edit ids, shared by reconciliation
    and plan assembly so every recompute site agrees; a missing status counts as unresolved.
    """

    return pending_ids_from_rows(
        ((item.id, item.kind, item.depends_on) for item in ledger.requirements),
        statuses,
        edit_ids,
    )


def plan_inapplicable_requirement_ids(plan: Any) -> tuple[str, ...]:
    """Plan requirement ids frozen inapplicable for the post-edit check, in plan order.

    The planned ``not_applicable`` rows plus the replaced entities of decision 562. Every site
    that freezes, binds or validates the post-edit applicability (support assembly, the pipeline
    input, the visual context, the reviewed authorization) reads this one function, so none of
    them can disagree about which rows the verifier must answer ``not_applicable``.
    """

    replaced = plan_replaced_entity_ids(plan)
    carriers = plan_negative_carrier_ids(plan)
    return tuple(
        item.id
        for item in plan.requirements
        if item.status is RequirementStatus.NOT_APPLICABLE
        or item.id in replaced
        or item.id in carriers
    )


def _strip_plan_swap_sources(
    rows: Iterable[CarrierRow],
    plan: Any,
) -> tuple[CarrierRow, ...]:
    """Hide covered replace sources on swap connectors using the plan's replacement edits."""

    items = tuple(rows)
    if getattr(plan, "edit_job", None) is None or not plan.edits:
        return items
    entity_ids = {row.id for row in items if row.kind is RequirementKind.ENTITY}
    covered_sources = {
        row.negative_target
        for row in items
        if row.kind is RequirementKind.NEGATIVE
        and row.requested_edit
        and row.negative_target is not None
    }
    swap_pairs = [
        (source_id, other_entities)
        for edit in plan.edits
        if (source_id := edit.replacement_source_id) is not None and source_id in covered_sources
        for other_entities in (
            frozenset(
                identifier
                for identifier in edit.requirement_ids
                if identifier != source_id and identifier in entity_ids
            ),
        )
        if other_entities
    ]
    if not swap_pairs:
        return items
    projected: list[CarrierRow] = []
    for row in items:
        if row.kind in {RequirementKind.RELATION, RequirementKind.EVENT}:
            deps = set(row.depends_on)
            strippable = {
                source_id
                for source_id, other_entities in swap_pairs
                if source_id in deps and (deps & other_entities)
            }
            if strippable:
                row = row._replace(
                    depends_on=tuple(dep for dep in row.depends_on if dep not in strippable)
                )
        projected.append(row)
    return tuple(projected)


def plan_negative_carrier_ids(plan: AuditPlan) -> frozenset[str]:
    """Carrier rows stay closed even when an automatic placer can reassess other rows."""

    typed = negative_carrier_rows(
        _strip_plan_swap_sources(
            (plan_carrier_row(item) for item in plan.requirements),
            plan,
        ),
        include_edit_targets=plan.edit_job is not None,
    )
    return frozenset(
        item.id
        for item in plan.requirements
        if item.id in typed
        and (
            (
                item.status is RequirementStatus.NOT_APPLICABLE
                and item.evidence == NEGATIVE_CARRIER_EVIDENCE
            )
            or item.evidence.startswith(NEGATIVE_EDIT_CARRIER_PREFIX)
        )
    )


def pending_ids_from_rows(
    rows: Iterable[tuple[str, RequirementKind, tuple[str, ...]]],
    statuses: Mapping[str, RequirementStatus],
    edit_ids: Collection[str],
) -> frozenset[str]:
    """``pending_recheck_ids`` over ``(id, kind, depends_on)`` rows of a ledger or a plan."""

    satisfied = RequirementStatus.SATISFIED
    candidates = [
        (identifier, depends_on)
        for identifier, kind, depends_on in rows
        if kind is not RequirementKind.NEGATIVE
        and statuses.get(identifier) is satisfied
        and depends_on
    ]
    pending: set[str] = set()
    changed = True
    while changed:
        changed = False
        for identifier, depends_on in candidates:
            if identifier in pending:
                continue
            seeded = False
            usable = True
            for dependency in depends_on:
                status = statuses.get(dependency)
                if dependency in pending or (
                    status is RequirementStatus.VIOLATED and dependency in edit_ids
                ):
                    seeded = True
                elif status is not satisfied:
                    usable = False
                    break
            if seeded and usable:
                pending.add(identifier)
                changed = True
    return frozenset(pending)


def reconcile_qwen_observations(
    ledger: RequirementLedger,
    payload: object,
    *,
    stage_reasons: tuple[str, ...] = (),
) -> ObservationReconciliation:
    """Fail to review on schema, identity, coverage, conflict, or invention problems.

    ``stage_reasons`` are the application-owned reasons the audit plan already carries
    (``audit_plan_stage_reasons``). They only rename the reason of a recommendation that
    disagrees with the observations; the outcome never depends on them.
    """

    if (
        ledger.status is not LedgerStatus.COMPLETE
        or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
        or ledger.upgraded_from_version is not None
    ):
        return _review(("trusted_ledger_incomplete",))
    try:
        report = QwenObservationReport.model_validate(payload)
    except ValidationError:
        return _review(("observation_schema_invalid",))
    if report.ledger_sha256 != ledger.sha256:
        return _review(("observation_ledger_mismatch",), report=report)

    expected = tuple(item.id for item in ledger.requirements)
    expected_set = set(expected)
    observed = tuple(item.requirement_id for item in report.observations)
    counts = Counter(observed)
    reasons: list[str] = []
    if any(count > 1 for count in counts.values()):
        reasons.append("observation_requirement_duplicate")
    if expected_set - counts.keys():
        reasons.append("observation_requirement_missing")
    if counts.keys() - expected_set:
        reasons.append("observation_requirement_invented")
    if not set(report.edit_requirement_ids).issubset(expected_set):
        reasons.append("edit_requirement_invented")
    if reasons:
        covered = tuple(identifier for identifier in expected if counts[identifier] == 1)
        return _review(tuple(reasons), covered=covered, report=report)

    requirement_by_id = {item.id: item for item in ledger.requirements}
    binding_by_id = {item.requirement_id: item for item in report.observations}
    carriers = ledger.negative_carrier_ids(include_edit_targets=False)
    if carriers & set(report.edit_requirement_ids):
        return _review(("observation_semantic_conflict",), covered=expected, report=report)
    pending = pending_recheck_ids(
        ledger,
        {identifier: binding.status for identifier, binding in binding_by_id.items()},
        report.edit_requirement_ids,
    )
    edit_ids = set(report.edit_requirement_ids)
    consumed = {
        item.negative_target
        for item in ledger.requirements
        if item.id in edit_ids and item.requested_edit
    } | counted_removal_source_ids(
        ((item.id, item.kind, item.depends_on) for item in ledger.requirements),
        {
            item.id
            for item in ledger.requirements
            if item.id in edit_ids and item.change_kind is ChangeKind.OBJECT_REMOVE
        },
    )
    for requirement_id in expected:
        requirement = requirement_by_id[requirement_id]
        binding = binding_by_id[requirement_id]
        if requirement_id in carriers:
            if (
                binding.status is not RequirementStatus.NOT_APPLICABLE
                or binding.evidence != NEGATIVE_CARRIER_EVIDENCE
            ):
                reasons.append("observation_semantic_conflict")
            continue
        if not _kind_status_semantics_are_valid(requirement.kind, binding):
            reasons.append("observation_semantic_conflict")
        if binding.status in {
            RequirementStatus.UNVERIFIABLE,
            RequirementStatus.NOT_APPLICABLE,
        }:
            reasons.append("observation_unresolved")
        if (
            ledger.edit_job is not None
            and requirement.negative_target == "predicate"
            and any(
                dependency in consumed
                or binding_by_id[dependency].status is not RequirementStatus.SATISFIED
                or binding_by_id[dependency].observation_type is not ObservationType.VISIBLE
                for dependency in requirement.depends_on
            )
        ):
            reasons.append("predicate_participant_missing")
        if (
            binding.status is RequirementStatus.SATISFIED
            and requirement_id not in pending
            and any(
                binding_by_id[dependency].status is not RequirementStatus.SATISFIED
                for dependency in requirement.depends_on
                if requirement.kind is not RequirementKind.NEGATIVE or dependency not in carriers
            )
        ):
            reasons.append(OBSERVATION_DEPENDENCY_CONFLICT)
    if reasons:
        return _review(tuple(dict.fromkeys(reasons)), covered=expected, report=report)

    violated = {
        item.requirement_id
        for item in report.observations
        if item.status is RequirementStatus.VIOLATED
    }
    if violated & predicate_only_participants(ledger):
        return _review(("predicate_participant_missing",), covered=expected, report=report)
    if violated:
        if report.recommendation is not Recommendation.EDIT:
            return _review(
                _recommendation_conflict_reasons(report, stage_reasons, violated=True),
                covered=expected,
                report=report,
            )
        if edit_ids != violated:
            return _review(
                ("observation_edit_coverage_incomplete",), covered=expected, report=report
            )
        return ObservationReconciliation(
            outcome=ReconciliationOutcome.EDIT,
            reason_codes=("all_mandatory_observations_bound",),
            covered_requirement_ids=expected,
            edit_authorized=True,
            report=report,
        )
    if report.recommendation is not Recommendation.UNCHANGED or edit_ids:
        return _review(
            _recommendation_conflict_reasons(report, stage_reasons, violated=False),
            covered=expected,
            report=report,
        )
    return ObservationReconciliation(
        outcome=ReconciliationOutcome.NO_OP,
        reason_codes=("all_mandatory_requirements_satisfied",),
        covered_requirement_ids=expected,
        edit_authorized=False,
        report=report,
    )


RECOMMENDATION_CONFLICT_REASON = "observation_recommendation_conflict"
# Protocol-bound diagnostic labels of a recommendation that disagrees with the observations.
PLAN_OPEN_QUESTIONS_REASON = "audit_plan_open_questions"
PLAN_RETRIEVAL_PENDING_REASON = "audit_plan_retrieval_requested"
VIOLATION_WITHOUT_EDIT_REASON = "observation_violation_recommends_no_edit"
EDIT_WITHOUT_VIOLATION_REASON = "observation_edit_without_violation"


def audit_plan_stage_reasons(plan: AuditPlan) -> tuple[str, ...]:
    """The reasons an audit plan itself states for not editing, most specific first (n7fix6).

    Only application-owned codes and the plan's own structure are read: an open question that is
    exactly ``EDIT_COUNT_VERDICT_REQUIRED`` keeps that code, any other open question is reported
    as pending questions without its model-written text, and a retrieval request is reported as
    pending. An empty result means the plan states nothing more specific.
    """

    reasons: list[str] = []
    if EDIT_COUNT_VERDICT_REQUIRED in plan.open_questions:
        reasons.append(EDIT_COUNT_VERDICT_REQUIRED)
    if any(question != EDIT_COUNT_VERDICT_REQUIRED for question in plan.open_questions):
        reasons.append(PLAN_OPEN_QUESTIONS_REASON)
    if plan.retrieval_requests:
        reasons.append(PLAN_RETRIEVAL_PENDING_REASON)
    return tuple(reasons)


def _recommendation_conflict_reasons(
    report: QwenObservationReport, stage_reasons: tuple[str, ...], *, violated: bool
) -> tuple[str, ...]:
    """The most specific reason a recommendation disagrees with the observations.

    Only the label changes; the caller's outcome is fixed. The catch-all stays when the plan states
    nothing more specific and the disagreement has no clearer name.
    """

    if stage_reasons:
        return stage_reasons
    if violated:
        return (VIOLATION_WITHOUT_EDIT_REASON,)
    if report.recommendation is Recommendation.EDIT:
        return (EDIT_WITHOUT_VIOLATION_REASON,)
    return (RECOMMENDATION_CONFLICT_REASON,)


def predicate_only_participants(ledger: RequirementLedger) -> frozenset[str]:
    participants = {
        identifier
        for item in ledger.requirements
        if item.negative_target == "predicate"
        for identifier in item.depends_on
    }
    positive_dependencies = {
        identifier
        for item in ledger.requirements
        if item.kind is not RequirementKind.NEGATIVE
        for identifier in item.depends_on
    }
    return frozenset(participants - positive_dependencies)


def has_prompt_count_authority(ledger: RequirementLedger, plan: AuditPlan) -> bool:
    from image_correction.evaluation_replay import canonical_plan_sha256

    grant = plan._prompt_count_authority
    return (
        grant is not None
        and grant.ledger_sha256 == ledger.sha256
        and grant.plan_sha256 == canonical_plan_sha256(plan)
    )


def reconcile_audit_plan(
    ledger: RequirementLedger,
    plan: AuditPlan,
    *,
    reference_comparison: bool = False,
) -> ObservationReconciliation:
    """Project an AuditPlan into the restricted observation contract and reconcile it."""

    ledger_by_id = {item.id: item for item in ledger.requirements}
    if (
        ledger.planner_payload_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        and not has_prompt_count_authority(ledger, plan)
    ):
        # A stored or full audit plan carries no independent prompt count verdict.
        # An observation that a count is wrong still permits review or a no-op.
        from image_correction.language_fields import ledger_count_readings

        count_readings = ledger_count_readings(ledger)
        count_requirements = {
            item.id for item in ledger.requirements if effective_count_edit(item, count_readings)
        }
        count_requirements.update(item.requirement_id for item in ledger.bound_edit_counts)
        count_requirements.update(
            selector.edit_carrier
            for selector in ledger.source_selectors
            if selector.remove_count is not None
        )
        placement_ids = {
            region.id for region in plan.regions if region.kind is RegionKind.PLACEMENT
        }
        if any(region.selection is RegionSelection.COUNT for region in plan.regions) or any(
            count_requirements.intersection(edit.requirement_ids)
            or (
                edit.operation is EditOperationKind.ADD
                and len(placement_ids.intersection(edit.region_ids)) > 1
            )
            for edit in plan.edits
        ):
            return _review((EDIT_COUNT_VERDICT_REQUIRED,))
    operations = operation_facts(ledger)
    replacement = operations.replacements
    if replacement.unresolved and plan.recommendation is not Recommendation.REVIEW:
        return _review(("audit_replacement_binding_changed",))
    replacements = replacement.sources
    for edit in plan.edits:
        for identifier in edit.requirement_ids:
            source = replacements.get(identifier)
            if (
                edit.replacement_source_id is not None and source != edit.replacement_source_id
            ) or (identifier in replacements and source != edit.replacement_source_id):
                return _review(("audit_replacement_binding_changed",))
    if operations.attribute_targets:
        observed = {item.id: item for item in plan.requirements}
        entities = {item.id: item for item in plan.entities}
        regions = {item.id: item for item in plan.regions}
        for edit in plan.edits:
            for identifier in edit.requirement_ids:
                target = operations.attribute_targets.get(identifier)
                if target is None:
                    continue
                source_observation = observed.get(target)
                source_text = ledger_by_id[target].text
                if (
                    source_observation is None
                    or source_observation.status is not RequirementStatus.SATISFIED
                    or source_observation.observation_type is not ObservationType.VISIBLE
                    or edit.operation is not EditOperationKind.ATTRIBUTE
                    or len(edit.target_entity_ids) != 1
                    or len(edit.region_ids) != 1
                ):
                    return _review(("audit_attribute_binding_changed",))
                (entity_id,) = edit.target_entity_ids
                entity = entities.get(entity_id)
                region = regions.get(edit.region_ids[0])
                # A compared source instance can have a short SAM concept. Its verbatim
                # entity and the independently scoped source ROI remain mandatory.
                localized = (
                    reference_comparison
                    and ledger.edit_job is not None
                    and region is not None
                    and entity is not None
                    and entity.box_xyxy_norm == region.source_selector_box_xyxy_norm
                    and region.selection is RegionSelection.ROI
                    and region.source_selector_box_xyxy_norm is not None
                    and region.source_selector_box_xyxy_norm == region.selector_box_xyxy_norm
                    and region.source_selector_box_xyxy_norm != (0.0, 0.0, 1.0, 1.0)
                    and not any(s.edit_carrier == identifier for s in ledger.source_selectors)
                )
                if (
                    entity is None
                    or entity.description != source_text
                    or region is None
                    or region.kind is not RegionKind.EXISTING
                    or (region.sam_text != source_text and not localized)
                    or region.target_entity_ids != (entity_id,)
                    or region.selection
                    not in {RegionSelection.ONE, RegionSelection.ALL, RegionSelection.ROI}
                    or (
                        region.selection is RegionSelection.ROI
                        and region.selector_box_xyxy_norm is None
                    )
                ):
                    return _review(("audit_attribute_binding_changed",))
    declared_carriers = {
        item.id
        for item in plan.requirements
        if item.evidence == NEGATIVE_CARRIER_EVIDENCE
        or item.evidence.startswith(NEGATIVE_EDIT_CARRIER_PREFIX)
    }
    expected_carriers = ledger.negative_carrier_ids(
        include_edit_targets=ledger.edit_job is not None
    )
    if (
        getattr(plan, "edit_job", None) != ledger.edit_job
        or declared_carriers != expected_carriers
        or (
            not (plan.recommendation is Recommendation.REVIEW and not plan.edits)
            and declared_carriers != plan_negative_carrier_ids(plan)
        )
    ):
        return _review(("audit_requirement_semantics_changed",))
    plan_ids = [item.id for item in plan.requirements]
    if set(plan_ids) == set(ledger_by_id):
        for item in plan.requirements:
            trusted = ledger_by_id[item.id]
            if (
                item.kind is not trusted.kind
                or item.text != trusted.text
                or item.source.kind.value != "user_prompt"
                or item.source.ref != "original_prompt"
                or item.source.span != trusted.source.excerpt
                or item.negative_target != trusted.negative_target
                or (
                    trusted.negative_target is not None
                    and item.requested_edit != trusted.requested_edit
                )
                or (item.source.start is not None and item.source.start != trusted.source.start)
                or (item.source.end is not None and item.source.end != trusted.source.end)
                or (
                    (trusted.negative_target is not None or item.id in operations.attribute_targets)
                    and item.depends_on != trusted.depends_on
                )
            ):
                return _review(("audit_requirement_semantics_changed",))
    edit_requirement_ids = tuple(
        dict.fromkeys(identifier for edit in plan.edits for identifier in edit.requirement_ids)
    )
    payload = {
        "contract_version": "1",
        "stage": "requirement_observation",
        "ledger_sha256": ledger.sha256,
        "observations": [
            {
                "requirement_id": item.id,
                "status": item.status.value,
                "observation_type": item.observation_type.value,
                "evidence": item.evidence,
                "boxes_xyxy_norm": [],
            }
            for item in plan.requirements
        ],
        "recommendation": plan.recommendation.value,
        "edit_requirement_ids": edit_requirement_ids,
        "coverage_notes": plan.coverage_notes,
    }
    return reconcile_qwen_observations(
        ledger, payload, stage_reasons=audit_plan_stage_reasons(plan)
    )


def _kind_status_semantics_are_valid(
    kind: RequirementKind,
    binding: ObservationBinding,
) -> bool:
    if kind is RequirementKind.NEGATIVE:
        if binding.status is RequirementStatus.SATISFIED:
            return binding.observation_type is ObservationType.NOT_OBSERVED
        if binding.status is RequirementStatus.VIOLATED:
            return binding.observation_type in {
                ObservationType.VISIBLE,
                ObservationType.INFERRED_RELATION,
            }
        return True
    return not (
        binding.status is RequirementStatus.SATISFIED
        and binding.observation_type is ObservationType.NOT_OBSERVED
    )


def _review(
    reasons: tuple[str, ...],
    *,
    covered: tuple[str, ...] = (),
    report: QwenObservationReport | None = None,
) -> ObservationReconciliation:
    return ObservationReconciliation(
        outcome=ReconciliationOutcome.NEEDS_REVIEW,
        reason_codes=tuple(dict.fromkeys(reasons)),
        covered_requirement_ids=covered,
        edit_authorized=False,
        report=report,
    )
