"""Compact, deterministic FLUX.2 Klein prompt projection for reference routes (decision 54).

The shared ``EDIT_INSTRUCTION_V06`` text spends most of its tokens on opaque plan
identifiers and fixed prose. With three ordered references it can exceed the currently
qualified project ceiling of 512 tokens, and the FLUX runtime would truncate it. This
projection renders the same validated bindings without identifiers and with shorter fixed
prose. It keeps every required outcome, each change's linked requirements, kept items,
optional markers, and ordered reference roles with their allowed and forbidden cues.

It never truncates and never rewrites the reviewed text. A request that is still too long
is refused by the correction-side character and token checks before review and dispatch,
with a serving-runtime token check as the final boundary. The V06 compiler is not changed;
other routes keep their own projection contracts.
"""

from __future__ import annotations

from typing import Final, Literal

from image_correction.editor_contracts import (
    EditRequest,
    MaskTransport,
    RegionSupportKind,
    RequirementDisposition,
)

# Protocol-bound projection name, bound in configuration and in capability evidence.
FLUX_REFERENCE_PROMPT_PROJECTION: Final[Literal["flux_reference_compact_v1"]] = (
    "flux_reference_compact_v1"
)
# Same UTF-8 bound as the V06 compiler (protocol-bound).
_MAX_PROMPT_UTF8_BYTES: Final = 262_144

_TASK = (
    "Edit image 1, the SOURCE. Modify it rather than replacing the scene, keep its camera "
    "view and composition, and change nothing that is not listed."
)
_NATIVE_MASK = "The native mask marks the only area that may change."
_REFERENCE_USE = (
    "Render each taken feature in the SOURCE's viewpoint, lighting and occlusion. Never copy "
    "a reference's background, faces, pose or camera angle unless a change asks for it."
)
_OUTPUT = (
    "Return only the edited image, with no collage, before/after panel, mask, label or border."
)


def compile_flux_reference_instruction(request: EditRequest) -> str:
    """Return the compact projection of one validated request.

    Raises ``ValueError`` for a request this projection cannot express: a visual region
    guide (FLUX reference routes send a native mask or none) or an oversized result.
    """

    if request.region_guide is not None or (
        request.selected_mask_transport is MaskTransport.VISUAL_HINT
    ):
        raise ValueError("the compact FLUX reference projection has no region-guide form")
    ordinals = {
        reference.reference_id: index + 2 for index, reference in enumerate(request.references)
    }
    regions = {region.region_id: region for region in request.regions}
    requirements = {item.requirement_id: item for item in request.requirements}
    lines = [_TASK]
    if request.selected_mask_transport is MaskTransport.NATIVE_MASK:
        lines.append(_NATIVE_MASK)

    outcomes = [
        f"- {item.text}{_optional(item.mandatory)}"
        for item in request.requirements
        if item.disposition is not RequirementDisposition.PROTECT
    ]
    if outcomes:
        lines.append("Required outcomes:")
        lines.extend(outcomes)

    lines.append("Changes:")
    for number, edit in enumerate(request.edits, start=1):
        parts = [f"{number}. {edit.change_instruction}"]
        for requirement_id in edit.requirement_ids:
            requirement = requirements[requirement_id]
            parts.append(f"For: {requirement.text}{_optional(requirement.mandatory)}")
        for region_id in edit.region_ids:
            region = regions[region_id]
            parts.append(f"{_area_label(region.support_kind)}: {region.description}")
        if edit.reference_ids:
            images = ", ".join(str(ordinals[item]) for item in edit.reference_ids)
            parts.append(f"Use images {images}.")
        lines.append(" ".join(parts))

    kept = [
        f"- {item.text}{_optional(item.mandatory)}"
        for item in request.requirements
        if item.disposition is RequirementDisposition.PROTECT
    ]
    kept.extend(f"- {item.text}{_optional(item.mandatory)}" for item in request.preservation)
    lines.append("Keep:")
    lines.extend(kept)

    if request.references:
        lines.append("Reference images follow the SOURCE in this order:")
        for reference in request.references:
            allowed = ", ".join(reference.allowed_transfers) or "nothing"
            forbidden = ", ".join(reference.do_not_transfer)
            lines.append(
                f"Image {ordinals[reference.reference_id]} ({reference.role.value}): "
                f"{reference.role_description} Take only {allowed}. Never take {forbidden}."
            )
        lines.append(_REFERENCE_USE)
    lines.append(_OUTPUT)

    text = "\n".join(lines)
    if len(text.encode("utf-8")) > _MAX_PROMPT_UTF8_BYTES:
        raise ValueError("compact FLUX reference instruction exceeds its UTF-8 bound")
    return text


def _optional(mandatory: bool) -> str:
    return "" if mandatory else " (optional)"


def _area_label(kind: RegionSupportKind) -> str:
    if kind is RegionSupportKind.VISIBLE:
        return "Area"
    return f"Area ({kind.value.replace('_', ' ')})"
