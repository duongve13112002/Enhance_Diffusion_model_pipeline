"""Bounded object-level reference planning. No provider or authority is minted here."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.config import CorrectionReferenceMultipassSettings
from image_correction.editor_contracts import EditRequest, ImagePayload, ImageRole, RegionBinding


class ReferencePassRefusalError(ValueError):
    """A reviewed request cannot be partitioned without changing its meaning."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ReferenceObject:
    """One exact added entity and its ordered, reviewed reference closure."""

    object_id: str
    edit_ids: tuple[str, ...]
    reference_ids: tuple[str, ...]
    mandatory_reference_ids: frozenset[str]

    def __post_init__(self) -> None:
        if (
            not self.object_id
            or not self.edit_ids
            or len(set(self.edit_ids)) != len(self.edit_ids)
            or len(set(self.reference_ids)) != len(self.reference_ids)
            or not self.mandatory_reference_ids.issubset(self.reference_ids)
        ):
            raise ReferencePassRefusalError("multipass_object_binding_invalid")


@dataclass(frozen=True, slots=True)
class ReferencePass:
    object_id: str
    edit_ids: tuple[str, ...]
    reference_ids: tuple[str, ...]
    omitted_reference_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReferencePassExecution:
    """In-process derivation context, never a persisted authorization."""

    scope: ReferencePass
    ordinal: int
    previous_source: ImagePayload
    pending_requirement_ids: frozenset[str]
    prior_support_masks: tuple[bytes, ...]
    claim_vlm_call: Callable[[str], None] | None = None
    whole_regions: tuple[RegionBinding, ...] = ()
    # Decision 301d (batched chains only): the pass edits ``previous_source`` inside its
    # own support and is verified against it; ``prior_support_masks`` stays empty. The
    # whole check compares the final with the original source over ``whole_support_masks``
    # (every pass and round support of the chain).
    own_support: bool = False
    whole_support_masks: tuple[bytes, ...] = ()


def retarget_pass_source(
    request: EditRequest, source: ImagePayload, execution: ReferencePassExecution | None = None
) -> EditRequest:
    """Derive the pass source, scoped prompt and stable call identity from reviewed input."""

    if source.descriptor.size != request.source.descriptor.size:
        raise ReferencePassRefusalError("multipass_source_geometry_changed")
    source = ImagePayload(
        descriptor=source.descriptor.model_copy(update={"role": ImageRole.SOURCE}),
        data=source.data,
    )
    fields = {name: getattr(request, name) for name in EditRequest.model_fields}
    fields.update(
        source=source,
        regions=tuple(
            region.model_copy(update={"source_sha256": source.descriptor.sha256})
            for region in request.regions
        ),
        # A pass is not the first full-plan pass: the whole-job rewrite never reaches it.
        rewritten_intent=None,
    )
    if execution is not None:
        identity = json.dumps(
            [
                request.request_id,
                execution.ordinal,
                execution.scope.object_id,
                execution.scope.edit_ids,
                execution.scope.reference_ids,
                source.descriptor.sha256,
            ],
            separators=(",", ":"),
        )
        fields["request_id"] = "edit-pass-" + hashlib.sha256(identity.encode()).hexdigest()
        # Pending content is an obligation for verification, never present content to protect.
        fields["requirements"] = tuple(
            item
            for item in request.requirements
            if item.requirement_id not in execution.pending_requirement_ids
        )
        from image_correction.editor_projection import UnboundPreservationError, scope_preservation

        try:
            fields["preservation"] = scope_preservation(
                request.preservation, execution.pending_requirement_ids
            )
        except UnboundPreservationError as error:
            raise ReferencePassRefusalError("editor_preservation_provenance_unbound") from error
        kept_preservation = {item.preservation_id for item in fields["preservation"]}
        fields["edits"] = tuple(
            item.model_copy(
                update={
                    "preservation_ids": tuple(
                        value for value in item.preservation_ids if value in kept_preservation
                    )
                }
            )
            for item in request.edits
        )
    return EditRequest(**fields)


def plan_reference_passes(
    objects: tuple[ReferenceObject, ...],
    *,
    reference_cap: int,
    settings: CorrectionReferenceMultipassSettings,
) -> tuple[ReferencePass, ...]:
    """Keep each object whole; optional selection preserves reviewed reference order."""

    # Revalidate even model_copy/model_construct inputs; neither is validation.
    settings = CorrectionReferenceMultipassSettings.model_validate(settings.model_dump())
    if not settings.enabled:
        raise ReferencePassRefusalError("multipass_disabled")
    if type(reference_cap) is not int or reference_cap < 1:
        raise ReferencePassRefusalError("multipass_route_has_no_reference_capacity")
    if not objects or len(objects) > settings.max_passes:
        raise ReferencePassRefusalError("multipass_pass_limit_exceeded")
    if len({item.object_id for item in objects}) != len(objects):
        raise ReferencePassRefusalError("multipass_object_binding_ambiguous")
    edit_ids = [value for item in objects for value in item.edit_ids]
    reference_ids = [value for item in objects for value in item.reference_ids]
    if len(edit_ids) != len(set(edit_ids)) or len(reference_ids) != len(set(reference_ids)):
        # Shared reference ownership must be resolved by the reviewed plan, never guessed.
        raise ReferencePassRefusalError("multipass_shared_binding_ambiguous")
    passes: list[ReferencePass] = []
    for item in objects:
        kept = item.reference_ids
        if len(kept) > reference_cap:
            if settings.object_overflow_policy == "refuse":
                raise ReferencePassRefusalError("multipass_object_reference_limit_exceeded")
            if len(item.mandatory_reference_ids) > reference_cap:
                raise ReferencePassRefusalError("multipass_mandatory_reference_limit_exceeded")
            optional_capacity = reference_cap - len(item.mandatory_reference_ids)
            optional = tuple(value for value in kept if value not in item.mandatory_reference_ids)[
                :optional_capacity
            ]
            selected = item.mandatory_reference_ids | frozenset(optional)
            kept = tuple(value for value in kept if value in selected)
        passes.append(
            ReferencePass(
                item.object_id,
                item.edit_ids,
                kept,
                tuple(value for value in item.reference_ids if value not in kept),
            )
        )
    return tuple(passes)


def objects_from_plan(
    plan: AuditPlan,
    *,
    references_by_edit: Mapping[str, tuple[str, ...]],
    mandatory_reference_ids: frozenset[str],
) -> tuple[ReferenceObject, ...]:
    """Resolve object ownership through ENTITY requirements and dependency edges."""

    requirements = {item.id: item for item in plan.requirements}

    def entities(requirement_id: str, visited: frozenset[str] = frozenset()) -> frozenset[str]:
        if requirement_id in visited or requirement_id not in requirements:
            raise ReferencePassRefusalError("multipass_object_binding_ambiguous")
        requirement = requirements[requirement_id]
        if requirement.kind is RequirementKind.ENTITY:
            return frozenset({requirement_id})
        return frozenset(
            value
            for dependency in requirement.depends_on
            for value in entities(dependency, visited | {requirement_id})
        )

    by_entity: dict[str, list[str]] = {}
    by_reference: dict[str, list[str]] = {}
    if set(references_by_edit) != {edit.id for edit in plan.edits}:
        raise ReferencePassRefusalError("multipass_reference_binding_incomplete")
    for edit in plan.edits:
        if edit.operation is not EditOperationKind.ADD:
            raise ReferencePassRefusalError("multipass_requires_object_additions")
        owners = frozenset(value for key in edit.requirement_ids for value in entities(key))
        if len(owners) != 1:
            raise ReferencePassRefusalError("multipass_object_binding_ambiguous")
        owner = next(iter(owners))
        by_entity.setdefault(owner, []).append(edit.id)
        refs = by_reference.setdefault(owner, [])
        for reference_id in references_by_edit[edit.id]:
            if reference_id not in refs:
                refs.append(reference_id)
    return tuple(
        ReferenceObject(
            owner,
            tuple(edits),
            tuple(by_reference[owner]),
            mandatory_reference_ids.intersection(by_reference[owner]),
        )
        for owner, edits in by_entity.items()
    )
