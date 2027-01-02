"""Deterministic EDIT_INSTRUCTION_V06 compilation from validated editor records."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum

from image_correction.csv_glossary import CompiledGlossary, render_glossary_text
from image_correction.editor_contracts import (
    EditRequest,
    ImageDescriptor,
    MaskTransport,
    RequirementDisposition,
    editor_rewrite_lines,
    mask_limits_canvas,
    request_item_parts,
    request_user_sentence,
    requirement_is_absence,
    rewritten_intent_lines,
)
from image_correction.flux_correction_prompt import (
    compile_flux_correction_instruction,
    flux_correction_template_for_request,
)

EDIT_INSTRUCTION_V06 = """TASK
Edit the supplied SOURCE image to satisfy the requirements below. Modify
the current image rather than replacing it with an unrelated scene.

REQUIRED OUTCOMES
{{REQUIRED_OUTCOMES_TEXT}}

SPECIFIC CHANGES
{{VALIDATED_EDITS_TEXT}}

CONTENT TO PRESERVE
{{PRESERVE_CONTENT_TEXT}}

IMAGE ROLES
SOURCE defines the current scene, camera view and content to preserve.
{{REFERENCE_ROLES_TEXT}}
{{REGION_GUIDE_ROLES_TEXT}}

REFERENCE USE
Use only the designated features of each reference. Regenerate the relevant
content according to SOURCE's viewpoint, surface curvature, occlusion and
lighting. Do not transfer reference faces, background, pose or camera angle
unless explicitly requested. Never render guide borders, labels or mask
colors into the result.

PERMITTED CHANGE SUPPORT
{{ALLOWED_CHANGE_SUPPORT_TEXT}}
Do not change unrelated content. Where geometry must change, preserve the
specified content properties rather than forcing the new shape into the
old pose.

OUTPUT
Return the edited image through the backend's image-output mechanism.
Do not produce a contact sheet, before/after panel or mask instead of the
result. Honor the requested size/aspect settings that the backend supports;
do not change composition unnecessarily."""

# Protocol-bound template variable of the optional rewrite section (present only with a rewrite).
_REWRITE_VARIABLE = "REWRITTEN_INTENT_TEXT"
_V06_MARKER = re.compile(r"\{\{([A-Z_]+)\}\}")

GEMINI_GUIDE_APPENDIX_V06 = (
    "REGION_GUIDE is a spatial guide, not target image content. It uses the same\n"
    "coordinate space as SOURCE. Light areas indicate proposed change support;\n"
    "dark areas identify content intended to remain unchanged. The instructions\n"
    "bind each change to its relevant region IDs.\n\n"
    "Use this guide to understand location. Do not draw its black/white colors,\n"
    "borders, labels or mask shapes into the final image. Generate new content\n"
    "in SOURCE's scene rather than reproducing the guide."
)

LOCAL_NATIVE_MASK_APPENDIX_V06 = (
    "The source image is the image to edit. A binary mask is supplied through the\n"
    "backend's native-mask field after conversion by the adapter to its verified\n"
    "convention. The instructions above bind content changes to those regions.\n"
    "Regenerate the requested content in source context and preserve protected\n"
    "content as required."
)


class EditorAppendixId(StrEnum):
    NONE = "none"
    GEMINI_GUIDE_APPENDIX_V06 = "GEMINI_GUIDE_APPENDIX_V06"
    LOCAL_NATIVE_MASK_APPENDIX_V06 = "LOCAL_NATIVE_MASK_APPENDIX_V06"


@dataclass(frozen=True, slots=True)
class CompiledImageManifestEntry:
    """Ordered image identity used by an adapter after instruction compilation."""

    order: int
    label: str
    descriptor: ImageDescriptor
    # The exact text an interleaving adapter (Gemini) sends before this image, compiled
    # with the final text (R3-A1); None when the image is sent without a caption.
    caption: str | None = None


@dataclass(frozen=True, slots=True)
class CompiledEditorInstruction:
    """Bounded deterministic text and its ordered transport manifest."""

    prompt_id: str
    revision: str
    appendix_id: EditorAppendixId
    text: str
    template_sha256: str
    sha256: str
    utf8_bytes: int
    images: tuple[CompiledImageManifestEntry, ...]
    # The Qwen route's configured image tag convention (R3-A1); None for other prompts.
    reference_tag_style: str | None = None


def compile_edit_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> CompiledEditorInstruction:
    """Compile one validated plan without inference, normalization or new edits."""

    if request_user_sentence(request) is not None:
        raise ValueError("EDIT_INSTRUCTION_V06 has no direct form for a user sentence")
    values = {
        "REQUIRED_OUTCOMES_TEXT": _render_requirements(request, glossary),
        "VALIDATED_EDITS_TEXT": _render_edits(request, glossary),
        "PRESERVE_CONTENT_TEXT": _render_preservation(request, glossary),
        "REFERENCE_ROLES_TEXT": _render_references(request, glossary),
        "REGION_GUIDE_ROLES_TEXT": _render_region_guide_role(request),
        "ALLOWED_CHANGE_SUPPORT_TEXT": _render_regions(request, glossary),
    }
    # The bound rewrite is one additive section before OUTPUT. Without one the template is exactly
    # EDIT_INSTRUCTION_V06, so every earlier text and digest is unchanged.
    template_text = EDIT_INSTRUCTION_V06
    registered = {*values, _REWRITE_VARIABLE}
    if request.rewritten_intent is not None and glossary is not None:
        rendered_rewrite = render_glossary_text(request.rewritten_intent.text, glossary)
        rewrite_lines = rewritten_intent_lines(
            request.rewritten_intent.model_copy(update={"text": rendered_rewrite}),
            membership_change=any(edit.membership_target_ids for edit in request.edits),
        )
    else:
        rewrite_lines = editor_rewrite_lines(request)
    section = "\n".join(rewrite_lines)
    if section:
        template_text = EDIT_INSTRUCTION_V06.replace(
            "\n\nOUTPUT\n", f"\n\n{{{{{_REWRITE_VARIABLE}}}}}\n\nOUTPUT\n", 1
        )
        values[_REWRITE_VARIABLE] = section
    text = _render_v06(template_text, values, registered)

    appendix_id, appendix_text = _select_appendix(request)
    if appendix_text:
        text = f"{text}\n\n{appendix_text}"
    encoded = text.encode("utf-8")
    template_source = f"{template_text}\n\n{appendix_text}" if appendix_text else template_text
    if request_item_parts(request):
        from image_correction.reference_prompt_compiler import item_template

        template_source = "\n".join((template_source, *item_template(request)))
    template_bytes = template_source.encode("utf-8")
    if len(encoded) > 262_144:
        raise ValueError("compiled editor instruction exceeds its UTF-8 bound")
    return CompiledEditorInstruction(
        prompt_id="EDIT_INSTRUCTION_V06",
        revision=request.prompt_revision,
        appendix_id=appendix_id,
        text=text,
        template_sha256=hashlib.sha256(template_bytes).hexdigest(),
        sha256=hashlib.sha256(encoded).hexdigest(),
        utf8_bytes=len(encoded),
        images=_ordered_images(request),
    )


def _render_v06(template: str, values: dict[str, str], registered: set[str]) -> str:
    # Only the trusted template is tokenized. Inserted data is opaque to the renderer.
    parts = _V06_MARKER.split(template)
    markers = parts[1::2]
    if (
        len(markers) != len(values)
        or set(markers) != values.keys()
        or any("{{" in part or "}}" in part for part in parts[::2])
    ):
        raise ValueError("editor template variable set is invalid")
    if any(registered.intersection(_V06_MARKER.findall(value)) for value in values.values()):
        raise ValueError("editor data contains a reserved V06 template marker")
    return "".join(part if index % 2 == 0 else values[part] for index, part in enumerate(parts))


def compile_flux_correction_edit_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> CompiledEditorInstruction:
    """Bind the exact compact FLUX transport text in normal compiler evidence."""

    text = compile_flux_correction_instruction(request, glossary=glossary)
    encoded = text.encode("utf-8")
    return CompiledEditorInstruction(
        prompt_id="FLUX_CORRECTION_COMPACT_V1",
        revision=request.prompt_revision,
        appendix_id=EditorAppendixId.NONE,
        text=text,
        template_sha256=hashlib.sha256(
            flux_correction_template_for_request(request).encode("utf-8")
        ).hexdigest(),
        sha256=hashlib.sha256(encoded).hexdigest(),
        utf8_bytes=len(encoded),
        images=_ordered_images(request),
    )


def _render_requirements(request: EditRequest, glossary: CompiledGlossary | None = None) -> str:
    lines = []
    for item in request.requirements:
        authority = "mandatory" if item.mandatory else "optional"
        item_text = render_glossary_text(item.text, glossary)
        if item.disposition is RequirementDisposition.CONSTRAINT:
            lines.append(
                f"- [{item.requirement_id}] ({item.disposition.value}, {authority}) "
                f"Keep absent: {item_text}"
            )
        elif requirement_is_absence(item):
            lines.append(f"- [{item.requirement_id}] (remove, {authority}) Remove: {item_text}")
        else:
            lines.append(
                f"- [{item.requirement_id}] ({item.disposition.value}, {authority}) {item_text}"
            )
    return "\n".join(lines)


def _render_edits(request: EditRequest, glossary: CompiledGlossary | None = None) -> str:
    blocks = []
    for edit in request.edits:
        references = ", ".join(edit.reference_ids) if edit.reference_ids else "none"
        change_text = render_glossary_text(edit.change_instruction, glossary)
        blocks.append(
            "\n".join(
                (
                    f"EDIT:{edit.edit_id}",
                    f"Requirements: {', '.join(edit.requirement_ids)}.",
                    f"Regions: {', '.join(edit.region_ids)}.",
                    f"References: {references}.",
                    f"Preserve: {', '.join(edit.preservation_ids)}.",
                    f"Change: {change_text}",
                )
            )
        )
    return "\n\n".join(blocks)


def _render_preservation(request: EditRequest, glossary: CompiledGlossary | None = None) -> str:
    lines = []
    for requirement in request.requirements:
        if requirement.disposition is RequirementDisposition.PROTECT:
            req_text = render_glossary_text(requirement.text, glossary)
            lines.append(f"- Requirement [{requirement.requirement_id}]: {req_text}")
    for item in request.preservation:
        authority = "mandatory" if item.mandatory else "optional"
        item_text = render_glossary_text(item.text, glossary)
        lines.append(f"- [{item.preservation_id}] ({authority}) {item_text}")
    return "\n".join(lines)


def _render_references(request: EditRequest, glossary: CompiledGlossary | None = None) -> str:
    text = _render_reference_roles(request, glossary)
    if not request_item_parts(request):
        return text
    # The indexed compiler imports this module.
    from image_correction.reference_prompt_compiler import item_part_lines

    labels = [(item.reference_id, f"REFERENCE:{item.reference_id}") for item in request.references]
    return "\n\n".join((text, *item_part_lines(request, labels, glossary=glossary)))


def _render_reference_roles(request: EditRequest, glossary: CompiledGlossary | None) -> str:
    if not request.references:
        return "No REFERENCE images are supplied."
    blocks = []
    for reference in request.references:
        from image_correction.model_text_contract import require_certified_editor_transfers

        require_certified_editor_transfers(reference)
        role_description = render_glossary_text(reference.role_description, glossary)
        allowed = (
            ", ".join(render_glossary_text(item, glossary) for item in reference.allowed_transfers)
            or "none"
        )
        do_not_transfer = ", ".join(
            render_glossary_text(item, glossary) for item in reference.do_not_transfer
        )
        regions = ", ".join(reference.region_ids) or "none"
        blocks.append(
            "\n".join(
                (
                    f"REFERENCE:{reference.reference_id}",
                    f"Role: {reference.role.value}. {role_description}",
                    "Applies to: "
                    f"edits {', '.join(reference.edit_ids)}; "
                    f"requirements {', '.join(reference.requirement_ids)}; regions {regions}.",
                    f"Transfer: only {allowed}.",
                    f"Do not transfer: {do_not_transfer}.",
                )
            )
        )
    return "\n\n".join(blocks)


def _render_region_guide_role(request: EditRequest) -> str:
    if request.region_guide is None:
        return "No REGION_GUIDE image is supplied."
    guide = request.region_guide
    return "\n".join(
        (
            f"REGION_GUIDE:{guide.image.descriptor.image_id}",
            f"Applies to: edits {', '.join(guide.edit_ids)}; "
            f"regions {', '.join(guide.region_ids)}.",
            "Role: spatial support only; it is not target image content.",
        )
    )


def _render_regions(request: EditRequest, glossary: CompiledGlossary | None = None) -> str:
    blocks = []
    for region in request.regions:
        description = render_glossary_text(region.description, glossary)
        blocks.append(
            "\n".join(
                (
                    f"REGION:{region.region_id}",
                    f"Support: {region.support_kind.value}.",
                    f"Applies to: edits {', '.join(region.edit_ids)}; "
                    f"requirements {', '.join(region.requirement_ids)}.",
                    f"Scope: {description}",
                )
            )
        )
    return "\n\n".join(blocks)


def _select_appendix(request: EditRequest) -> tuple[EditorAppendixId, str]:
    transport = request.selected_mask_transport
    if transport not in {MaskTransport.NATIVE_MASK, MaskTransport.VISUAL_HINT}:
        return EditorAppendixId.NONE, ""
    if not mask_limits_canvas(request):
        return EditorAppendixId.NONE, ""
    if transport is MaskTransport.VISUAL_HINT:
        return EditorAppendixId.GEMINI_GUIDE_APPENDIX_V06, GEMINI_GUIDE_APPENDIX_V06
    return EditorAppendixId.LOCAL_NATIVE_MASK_APPENDIX_V06, LOCAL_NATIVE_MASK_APPENDIX_V06


def _ordered_images(request: EditRequest) -> tuple[CompiledImageManifestEntry, ...]:
    entries = [
        CompiledImageManifestEntry(
            order=0,
            label="SOURCE",
            descriptor=request.source.descriptor,
        )
    ]
    for reference in request.references:
        entries.append(
            CompiledImageManifestEntry(
                order=len(entries),
                label=f"REFERENCE:{reference.reference_id}",
                descriptor=reference.image.descriptor,
            )
        )
    if request.region_guide is not None:
        entries.append(
            CompiledImageManifestEntry(
                order=len(entries),
                label="REGION_GUIDE",
                descriptor=request.region_guide.image.descriptor,
            )
        )
    if request.native_mask is not None:
        entries.append(
            CompiledImageManifestEntry(
                order=len(entries),
                label="NATIVE_MASK",
                descriptor=request.native_mask.image.descriptor,
            )
        )
    return tuple(entries)
