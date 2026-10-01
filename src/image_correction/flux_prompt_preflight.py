"""Text-only plan view for the exact FLUX transport compilers before review."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import cast

from image_correction.audit_plan import AuditPlan
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import (
    EditRequest,
    MaskTransport,
    RegionSupportKind,
    RequirementDisposition,
)
from image_correction.flux_correction_prompt import compile_flux_correction_instruction
from image_correction.flux_reference_prompt import compile_flux_reference_instruction
from image_correction.reference_pipeline import BoundReferenceContext
from image_correction.support_assembly import _DEFAULT_DENY_TRANSFER


def compile_flux_plan_prompt(
    plan: AuditPlan,
    *,
    projection: str,
    mask_transport: MaskTransport,
    references: BoundReferenceContext | None = None,
) -> str:
    """Run the final text compiler on support assembly's deterministic plan fields.

    Image bytes and mask pixels are unavailable before review and do not enter either
    FLUX text compiler. Reference transfer scope comes from the frozen destination
    projection, the same binding support assembly later uses.
    """

    repair_ids = {requirement_id for edit in plan.edits for requirement_id in edit.requirement_ids}
    preservation_texts = tuple(
        dict.fromkeys(text for edit in plan.edits for text in edit.preserve_content)
    )
    preservation_ids = {
        text: f"preserve-{hashlib.sha256(text.encode()).hexdigest()[:24]}"
        for text in preservation_texts
    }
    requirements = tuple(
        SimpleNamespace(
            requirement_id=item.id,
            text=item.text,
            disposition=(
                RequirementDisposition.REPAIR
                if item.id in repair_ids
                else RequirementDisposition.PROTECT
            ),
            mandatory=True,
        )
        for item in plan.requirements
    )
    regions = tuple(
        SimpleNamespace(
            region_id=region.id,
            support_kind=_support_kind(region.kind),
            description=region.purpose,
            edit_ids=tuple(edit.id for edit in plan.edits if region.id in edit.region_ids),
            requirement_ids=tuple(
                dict.fromkeys(
                    requirement_id
                    for edit in plan.edits
                    if region.id in edit.region_ids
                    for requirement_id in edit.requirement_ids
                )
            ),
        )
        for region in plan.regions
    )
    edits = tuple(
        SimpleNamespace(
            edit_id=edit.id,
            change_instruction=edit.change_instruction,
            requirement_ids=edit.requirement_ids,
            region_ids=edit.region_ids,
            reference_ids=edit.reference_ids,
            preservation_ids=tuple(preservation_ids[text] for text in edit.preserve_content),
        )
        for edit in plan.edits
    )
    preservation = tuple(
        SimpleNamespace(text=text, preservation_id=preservation_ids[text], mandatory=True)
        for text in preservation_texts
    )
    ordered_ids = tuple(dict.fromkeys(item for edit in plan.edits for item in edit.reference_ids))
    reference_views: list[SimpleNamespace] = []
    if ordered_ids:
        if references is None:
            raise ValueError("reference plan lacks a frozen destination projection")
        for asset_id in ordered_ids:
            bindings = tuple(
                item
                for item in references.destination_bindings
                if item.reference_asset_id == asset_id
            )
            if not bindings or any(item.decision.value != "accepted" for item in bindings):
                raise ValueError("reference plan lacks accepted destination bindings")
            binding = bindings[0]
            identity = (
                binding.reference_version_id,
                binding.reference_sha256,
                binding.reference_role,
                binding.allowed_transfers,
                binding.prohibited_transfers,
            )
            if any(
                (
                    item.reference_version_id,
                    item.reference_sha256,
                    item.reference_role,
                    item.allowed_transfers,
                    item.prohibited_transfers,
                )
                != identity
                for item in bindings
            ):
                raise ValueError("reference destination bindings conflict")
            reference_views.append(
                SimpleNamespace(
                    reference_id=asset_id,
                    role=binding.reference_role,
                    role_description=f"Approved {binding.reference_role.value.replace('_', ' ')}.",
                    allowed_transfers=tuple(sorted(binding.allowed_transfers)),
                    do_not_transfer=tuple(
                        dict.fromkeys(
                            (*sorted(binding.prohibited_transfers), _DEFAULT_DENY_TRANSFER)
                        )
                    ),
                    image=SimpleNamespace(descriptor=SimpleNamespace()),
                    requirement_ids=tuple(
                        item.id
                        for item in plan.requirements
                        if item.id in {entry.requirement_id for entry in bindings}
                    ),
                    edit_ids=tuple(
                        edit.id for edit in plan.edits if asset_id in edit.reference_ids
                    ),
                    region_ids=tuple(
                        dict.fromkeys(
                            region_id
                            for edit in plan.edits
                            if asset_id in edit.reference_ids
                            for region_id in edit.region_ids
                        )
                    ),
                )
            )
    view = cast(
        EditRequest,
        SimpleNamespace(
            requirements=requirements,
            regions=regions,
            edits=edits,
            preservation=preservation,
            references=tuple(reference_views),
            region_guide=None,
            selected_mask_transport=mask_transport,
            source=SimpleNamespace(descriptor=SimpleNamespace()),
            native_mask=(
                SimpleNamespace(image=SimpleNamespace(descriptor=SimpleNamespace()))
                if mask_transport is MaskTransport.NATIVE_MASK
                else None
            ),
            prompt_revision="V06",
        ),
    )
    if projection == "flux_correction_compact_v1":
        return compile_flux_correction_instruction(view)
    if projection == "flux_reference_compact_v1":
        # The reference route still binds V06 as its pipeline compiler before the
        # adapter projects reference text. Run that same compiler at check A.
        compile_edit_instruction(view)
        return compile_flux_reference_instruction(view)
    if projection == "edit_instruction_v06":
        return compile_edit_instruction(view).text
    raise ValueError("unknown FLUX prompt projection")


def _support_kind(kind: object) -> RegionSupportKind:
    value = getattr(kind, "value", kind)
    return RegionSupportKind.VISIBLE if value == "existing" else RegionSupportKind(str(value))
