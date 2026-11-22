"""Text-only plan view for the exact Images Edit transport compilers before review."""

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
    RewrittenIntent,
)
from image_correction.flux_correction_prompt import compile_flux_correction_instruction
from image_correction.reference_pipeline import BoundReferenceContext
from image_correction.reference_prompt_compiler import (
    FLUX_REFERENCE_COMPACT_V2,
    QWEN_IMAGE_INDEXED_V1,
    ReferencePromptError,
    compile_flux_reference_text,
    compile_qwen_indexed_instruction,
    reference_subject,
)
from image_correction.support_assembly import _DEFAULT_DENY_TRANSFER


def compile_flux_plan_prompt(
    plan: AuditPlan,
    *,
    projection: str,
    mask_transport: MaskTransport,
    references: BoundReferenceContext | None = None,
    reference_tag_style: str | None = None,
    rewritten_intent: RewrittenIntent | None = None,
) -> str:
    """Run the final text compiler on support assembly's deterministic plan fields.

    Image bytes and mask pixels are unavailable before review and do not enter any text
    compiler. Reference transfer scope and subject nouns come from the frozen destination
    projection and the plan, the same inputs support assembly later uses.
    ``reference_tag_style`` is the Qwen route's configured tag style and must be None for
    every other projection. ``rewritten_intent`` counts a bound edit rewrite in the same text
    (R3-MERGED-VLM M3b); ``None`` leaves the text exactly as before.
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
            from image_correction.model_text_contract import certified_store_binding

            if references.transfer_reader_policy is None:
                raise ValueError("store_transfer_reader_policy_stale: explicit re-stamp required")
            projected = tuple(
                certified_store_binding(item, references.transfer_reader_policy)
                for item in bindings
            )
            if any(item is None for item in projected):
                raise ValueError("reference_transfer_unsafe")
            bindings = tuple(item for item in projected if item is not None)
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
            requirement_ids = tuple(
                item.id
                for item in plan.requirements
                if item.id in {entry.requirement_id for entry in bindings}
            )
            reference_views.append(
                SimpleNamespace(
                    reference_id=asset_id,
                    role=binding.reference_role,
                    role_description=f"Approved {binding.reference_role.value.replace('_', ' ')}.",
                    allowed_transfers=tuple(sorted(binding.allowed_transfers)),
                    store_transfer_proof=binding.store_transfer_proof,
                    do_not_transfer=tuple(
                        dict.fromkeys(
                            (*sorted(binding.prohibited_transfers), _DEFAULT_DENY_TRANSFER)
                        )
                    ),
                    image=SimpleNamespace(descriptor=SimpleNamespace()),
                    subject=reference_subject(plan.requirements, requirement_ids),
                    requirement_ids=requirement_ids,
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
            rewritten_intent=rewritten_intent,
        ),
    )
    # The same dispatch as the route compiler (``compile_images_edit_instruction``).
    if projection == QWEN_IMAGE_INDEXED_V1:
        return compile_qwen_indexed_instruction(view, reference_tag_style=reference_tag_style).text
    if reference_tag_style is not None:
        raise ReferencePromptError(
            "reference_tag_style_invalid", "only a Qwen projection takes a reference tag style"
        )
    if projection == "flux_correction_compact_v1":
        return compile_flux_correction_instruction(view)
    if projection == FLUX_REFERENCE_COMPACT_V2:
        return compile_flux_reference_text(view)
    if projection == "edit_instruction_v06":
        if reference_views:
            raise ReferencePromptError(
                "prompt_reference_form_unavailable", "the V06 instruction has no indexed form"
            )
        return compile_edit_instruction(view).text
    raise ValueError("unknown Images Edit prompt projection")


def _support_kind(kind: object) -> RegionSupportKind:
    value = getattr(kind, "value", kind)
    return RegionSupportKind.VISIBLE if value == "existing" else RegionSupportKind(str(value))
