"""Versioned compact FLUX correction projection over a reviewed edit plan.

The model receives useful text, not the internal IDs already bound by the review and
transport evidence. Plan and final EditRequest compilation intentionally share one
renderer so the pre-review count predicts the later prompt exactly.
"""

from __future__ import annotations

import re
from typing import Final, Literal

from image_correction.audit_plan import AuditPlan
from image_correction.editor_contracts import (
    EditRequest,
    MaskTransport,
    RequirementDisposition,
    RewrittenIntent,
    rewritten_intent_lines,
)

FLUX_CORRECTION_PROJECTION: Final[Literal["flux_correction_compact_v1"]] = (
    "flux_correction_compact_v1"
)
_MAX_PROMPT_UTF8_BYTES: Final = 262_144  # Protocol-bound compiler allocation bound.
FLUX_CORRECTION_TEMPLATE_V1: Final = (
    "Edit the SOURCE image in place. Keep its scene and viewpoint.\n"
    "Change only inside the supplied native mask; keep all content outside it.\n"
    "Required results:\n{{REPAIRS}}\nChanges and permitted areas:\n{{CHANGES}}\n"
    "Preserve:\n{{PRESERVATION}}\n"
    "Match the SOURCE surface curvature, occlusion and lighting. If geometry changes, "
    "keep protected properties in the new shape. Honor the requested size and aspect "
    "without needless composition changes.\n"
    "Return only the edited image. Do not draw the mask or change unrelated content."
)
FLUX_CORRECTION_UNMASKED_TEMPLATE_V1: Final = FLUX_CORRECTION_TEMPLATE_V1.replace(
    "Change only inside the supplied native mask; keep all content outside it.",
    "Change only the requested content and preserve unrelated content.",
)


def flux_correction_template(mask_transport: MaskTransport, *, rewritten: bool = False) -> str:
    """Select only the two FLUX transport modes this projection can express.

    ``rewritten`` adds the bound-rewrite marker after the preservation list; without it the
    template is exactly the committed one, so every earlier template digest is unchanged.
    """

    if mask_transport is MaskTransport.NATIVE_MASK:
        template = FLUX_CORRECTION_TEMPLATE_V1
    elif mask_transport is MaskTransport.NONE:
        template = FLUX_CORRECTION_UNMASKED_TEMPLATE_V1
    else:
        raise ValueError("the FLUX correction projection cannot describe a visual guide")
    if rewritten:
        template = template.replace("{{PRESERVATION}}\n", "{{PRESERVATION}}\n{{REWRITE}}\n", 1)
    return template


def _render(
    *,
    repairs: tuple[str, ...],
    protected: tuple[str, ...],
    changes: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...],
    preservation: tuple[str, ...],
    mask_transport: MaskTransport,
    rewritten_intent: RewrittenIntent | None = None,
) -> str:
    change_lines = []
    for change, requirements, areas in changes:
        change_lines.append(f"- {change}")
        change_lines.extend(f"  For: {requirement}" for requirement in requirements)
        change_lines.extend(f"  Area: {area}" for area in areas)
    # One shared preservation clause, with exact reviewed texts and no repeated IDs.
    values = {
        "{{REPAIRS}}": "\n".join(f"- {text}" for text in repairs),
        "{{CHANGES}}": "\n".join(change_lines),
        "{{PRESERVATION}}": "\n".join(
            f"- {text}" for text in dict.fromkeys((*protected, *preservation))
        ),
    }
    if rewritten_intent is not None:
        values["{{REWRITE}}"] = "\n".join(rewritten_intent_lines(rewritten_intent))
    template = flux_correction_template(mask_transport, rewritten=rewritten_intent is not None)
    if any(template.count(marker) != 1 for marker in values):
        raise ValueError("compact FLUX instruction lost a reviewed requirement")
    result = re.sub(
        r"\{\{(?:REPAIRS|CHANGES|PRESERVATION|REWRITE)\}\}",
        lambda match: values[match.group()],
        template,
    )
    required_texts = (
        *repairs,
        *protected,
        *preservation,
        *(change for change, _, _ in changes),
        *(area for _, _, areas in changes for area in areas),
        *(() if rewritten_intent is None else (rewritten_intent.text,)),
    )
    if any(text not in result for text in required_texts):
        raise ValueError("compact FLUX instruction lost a reviewed requirement")
    if len(result.encode("utf-8")) > _MAX_PROMPT_UTF8_BYTES:
        raise ValueError("compact FLUX instruction exceeds its UTF-8 bound")
    return result


def compile_flux_correction_plan(
    plan: AuditPlan, *, mask_transport: MaskTransport = MaskTransport.NATIVE_MASK
) -> str:
    """Compile a reference-free plan through the final transport text compiler."""

    from image_correction.flux_prompt_preflight import compile_flux_plan_prompt

    return compile_flux_plan_prompt(
        plan,
        projection=FLUX_CORRECTION_PROJECTION,
        mask_transport=mask_transport,
    )


def compile_flux_correction_instruction(request: EditRequest) -> str:
    """Compile the final transport prompt from the exact validated request."""

    if request.references or request.region_guide is not None:
        raise ValueError("the FLUX correction projection requires a reference-free native mask")
    regions = {
        region.region_id: f"{region.support_kind.value}: {region.description}"
        for region in request.regions
    }
    requirements = {item.requirement_id: item.text for item in request.requirements}
    return _render(
        repairs=tuple(
            item.text
            for item in request.requirements
            if item.disposition is not RequirementDisposition.PROTECT
        ),
        protected=tuple(
            item.text
            for item in request.requirements
            if item.disposition is RequirementDisposition.PROTECT
        ),
        changes=tuple(
            (
                edit.change_instruction,
                tuple(requirements[item] for item in edit.requirement_ids),
                tuple(regions[item] for item in edit.region_ids),
            )
            for edit in request.edits
        ),
        preservation=tuple(item.text for item in request.preservation),
        mask_transport=request.selected_mask_transport,
        rewritten_intent=request.rewritten_intent,
    )
