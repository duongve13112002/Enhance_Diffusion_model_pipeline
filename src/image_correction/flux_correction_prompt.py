"""Versioned compact FLUX correction projection over a reviewed edit plan.

The model receives useful text, not the internal IDs already bound by the review and
transport evidence. Plan and final EditRequest compilation intentionally share one
renderer so the pre-review count predicts the later prompt exactly.
"""

from __future__ import annotations

import re
from typing import Final, Literal

from image_correction.audit_plan import AuditPlan
from image_correction.csv_glossary import CompiledGlossary, render_glossary_text
from image_correction.editor_contracts import (
    EditRequest,
    MaskTransport,
    RequirementDisposition,
    editor_rewrite_lines,
    mask_limits_canvas,
    request_item_parts,
    request_user_sentence,
    requirement_is_absence,
    requirement_is_positive_repair,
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


def flux_correction_template(
    mask_transport: MaskTransport,
    *,
    rewritten: bool = False,
    has_repairs: bool = True,
    has_constraints: bool = False,
) -> str:
    """Select only the two FLUX transport modes this projection can express.

    ``rewritten`` adds the bound-rewrite marker after preservation/constraints; without
    ``rewritten``, ``not has_repairs`` or ``has_constraints``, the template is the committed
    one so earlier template digests stay unchanged.
    """

    if mask_transport is MaskTransport.NATIVE_MASK:
        template = FLUX_CORRECTION_TEMPLATE_V1
    elif mask_transport is MaskTransport.NONE:
        template = FLUX_CORRECTION_UNMASKED_TEMPLATE_V1
    else:
        raise ValueError("the FLUX correction projection cannot describe a visual guide")
    if not has_repairs:
        template = template.replace("Required results:\n{{REPAIRS}}\n", "", 1)
    if has_constraints:
        template = template.replace(
            "{{PRESERVATION}}\n", "{{PRESERVATION}}\nKeep absent:\n{{CONSTRAINTS}}\n", 1
        )
    if rewritten:
        anchor = "{{CONSTRAINTS}}\n" if has_constraints else "{{PRESERVATION}}\n"
        template = template.replace(anchor, f"{anchor}{{{{REWRITE}}}}\n", 1)
    return template


def _positive_repairs(request: EditRequest) -> tuple[str, ...]:
    return tuple(item.text for item in request.requirements if requirement_is_positive_repair(item))


def _negative_constraints(request: EditRequest) -> tuple[str, ...]:
    return tuple(
        item.text
        for item in request.requirements
        if item.disposition is RequirementDisposition.CONSTRAINT
    )


def flux_correction_template_for_request(request: EditRequest) -> str:
    """Return the exact template string used when compiling ``request``."""

    return flux_correction_template(
        _prompt_mask_transport(request),
        rewritten=request.rewritten_intent is not None,
        has_repairs=bool(_positive_repairs(request)),
        has_constraints=bool(_negative_constraints(request)),
    )


def _prompt_mask_transport(request: EditRequest) -> MaskTransport:
    transport = request.selected_mask_transport
    if transport is MaskTransport.NATIVE_MASK and not mask_limits_canvas(request):
        return MaskTransport.NONE
    return transport


def _render(
    *,
    repairs: tuple[str, ...],
    constraints: tuple[str, ...],
    protected: tuple[str, ...],
    changes: tuple[tuple[str, tuple[tuple[str, bool], ...], tuple[str, ...]], ...],
    preservation: tuple[str, ...],
    mask_transport: MaskTransport,
    rewrite_lines: list[str],
) -> str:
    change_lines = []
    for change, requirements, areas in changes:
        change_lines.append(f"- {change}")
        for requirement_text, is_removal in requirements:
            label = "Remove" if is_removal else "For"
            change_lines.append(f"  {label}: {requirement_text}")
        change_lines.extend(f"  Area: {area}" for area in areas)
    # One shared preservation clause, with exact reviewed texts and no repeated IDs.
    values: dict[str, str] = {
        "{{CHANGES}}": "\n".join(change_lines),
        "{{PRESERVATION}}": "\n".join(
            f"- {text}" for text in dict.fromkeys((*protected, *preservation))
        ),
    }
    if repairs:
        values["{{REPAIRS}}"] = "\n".join(f"- {text}" for text in repairs)
    if constraints:
        values["{{CONSTRAINTS}}"] = "\n".join(f"- {text}" for text in constraints)
    if rewrite_lines:
        values["{{REWRITE}}"] = "\n".join(rewrite_lines)
    template = flux_correction_template(
        mask_transport,
        rewritten=bool(rewrite_lines),
        has_repairs=bool(repairs),
        has_constraints=bool(constraints),
    )
    if any(template.count(marker) != 1 for marker in values):
        raise ValueError("compact FLUX instruction lost a reviewed requirement")
    result = re.sub(
        r"\{\{(?:REPAIRS|CONSTRAINTS|CHANGES|PRESERVATION|REWRITE)\}\}",
        lambda match: values[match.group()],
        template,
    )
    required_texts = (
        *repairs,
        *constraints,
        *protected,
        *preservation,
        *(change for change, _, _ in changes),
        *(req_text for _, requirements, _ in changes for req_text, _ in requirements),
        *(area for _, _, areas in changes for area in areas),
        *rewrite_lines,
    )
    if any(text not in result for text in required_texts):
        raise ValueError("compact FLUX instruction lost a reviewed requirement")
    if len(result.encode("utf-8")) > _MAX_PROMPT_UTF8_BYTES:
        raise ValueError("compact FLUX instruction exceeds its UTF-8 bound")
    return result


def compile_flux_correction_plan(
    plan: AuditPlan,
    *,
    mask_transport: MaskTransport = MaskTransport.NATIVE_MASK,
    glossary: CompiledGlossary | None = None,
) -> str:
    """Compile a reference-free plan through the final transport text compiler."""

    from image_correction.flux_prompt_preflight import compile_flux_plan_prompt

    return compile_flux_plan_prompt(
        plan,
        projection=FLUX_CORRECTION_PROJECTION,
        mask_transport=mask_transport,
        glossary=glossary,
    )


def compile_flux_correction_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> str:
    """Compile the final transport prompt from the exact validated request."""

    if request.references or request.region_guide is not None:
        raise ValueError("the FLUX correction projection requires a reference-free native mask")
    if request_user_sentence(request) is not None:
        raise ValueError("the FLUX correction projection has no direct form for a user sentence")
    if request_item_parts(request):
        # A local import: the indexed compiler imports this module through the edit compiler.
        from image_correction.reference_prompt_compiler import ReferencePromptError

        raise ReferencePromptError(
            "prompt_item_parts_unsupported",
            "the FLUX correction projection has no form for a stored item description",
        )
    regions = {
        region.region_id: (
            f"{region.support_kind.value}: {render_glossary_text(region.description, glossary)}"
        )
        for region in request.regions
    }
    requirements = {item.requirement_id: item for item in request.requirements}
    if request.rewritten_intent is not None and glossary is not None:
        rendered_rewrite = render_glossary_text(request.rewritten_intent.text, glossary)
        rewrite_lines = rewritten_intent_lines(
            request.rewritten_intent.model_copy(update={"text": rendered_rewrite}),
            membership_change=any(edit.membership_target_ids for edit in request.edits),
        )
    else:
        rewrite_lines = editor_rewrite_lines(request)
    return _render(
        repairs=tuple(render_glossary_text(text, glossary) for text in _positive_repairs(request)),
        constraints=tuple(
            render_glossary_text(text, glossary) for text in _negative_constraints(request)
        ),
        protected=tuple(
            render_glossary_text(item.text, glossary)
            for item in request.requirements
            if item.disposition is RequirementDisposition.PROTECT
        ),
        changes=tuple(
            (
                render_glossary_text(edit.change_instruction, glossary),
                tuple(
                    (
                        render_glossary_text(requirements[item].text, glossary),
                        requirement_is_absence(requirements[item]),
                    )
                    for item in edit.requirement_ids
                ),
                tuple(regions[item] for item in edit.region_ids),
            )
            for edit in request.edits
        ),
        preservation=tuple(
            render_glossary_text(item.text, glossary) for item in request.preservation
        ),
        mask_transport=_prompt_mask_transport(request),
        rewrite_lines=rewrite_lines,
    )
