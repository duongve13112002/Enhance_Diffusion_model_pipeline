"""Position-indexed editor prompts compiled from the final ordered sent images (R3-A1).

Every editor call that carries references names each input image by its sent position,
in the convention that editor documents (``docs/note/N058``):

* Qwen-Image-2.1 over Images Edit: ``<image1>`` is the canvas and ``<imageN>`` names each
  ordered reference (tag style ``qwen_angle``), or ``Picture N`` (``picture_n``). Without
  references the text carries no tag and says "the image".
* FLUX.2 Klein reference routes: "image 1" is the canvas and "image N" each reference,
  in positive wording only.
* Gemini: a caption "IMAGE n OF T: ..." before each image and "image n" in the final text.
  A single image uses the shape of Google's inpainting template, with no caption.

One deterministic renderer builds each form from the request's ordered sent list: the
source is image 1, then each reference in request order, then a Gemini region guide. The
compiler never invents a noun. Each reference names the subject that support assembly
bound from the plan's ENTITY and its direct affirmative IDENTITY names.
An unresolved subject is refused.
Plan identifiers, asset identifiers and a reference's appearance never enter the text.

Fail-closed invariant: the compiler owns its exact reserved image tags. Plan text containing
one of those tags is refused; other prose index statements require structured model readings.
The reserved indexes in compiled text must equal the set of sent positions.

A request that carries the user's own sentence (``EditRequest.user_sentence``) is compiled in the
direct form: the sentence first, byte for byte, then only lines this module owns. The index rule
covers those lines alone; the sentence may name "image 2" and is never interpreted or changed.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol

from image_correction.csv_glossary import CompiledGlossary, render_glossary_text
from image_correction.edit_compiler import (
    CompiledEditorInstruction,
    CompiledImageManifestEntry,
    EditorAppendixId,
)
from image_correction.editor_contracts import (
    MAX_REFERENCE_SUBJECT,
    EditRequest,
    MaskTransport,
    RegionSupportKind,
    RequirementDisposition,
    editor_rewrite_lines,
    mask_limits_canvas,
    request_item_parts,
    request_user_sentence,
    requirement_is_absence,
    requirement_is_positive_repair,
    rewritten_intent_lines,
)
from image_correction.references import ReferenceRole

# Configurable per Qwen route (``reference_tag_style``); every value is a documented
# Qwen-Image convention (N058). The A5 live A/B decides the default; until then each
# profile names one explicitly.
ReferenceTagStyle = Literal["qwen_angle", "picture_n"]
REFERENCE_TAG_STYLES: Final = frozenset({"qwen_angle", "picture_n"})

# Protocol-bound projection names, bound in configuration and capability evidence.
FLUX_REFERENCE_COMPACT_V2: Final[Literal["flux_reference_compact_v2"]] = "flux_reference_compact_v2"
QWEN_IMAGE_INDEXED_V1: Final[Literal["qwen_image_indexed_v1"]] = "qwen_image_indexed_v1"

# Protocol-bound prompt identifiers recorded with each compiled instruction.
FLUX_REFERENCE_PROMPT_ID: Final = "FLUX_REFERENCE_COMPACT_V2"
QWEN_INDEXED_PROMPT_ID: Final = "QWEN_IMAGE_INDEXED_V1"
GEMINI_INDEXED_PROMPT_ID: Final = "GEMINI_INDEXED_V1"
SDXL_CLIP_PROMPT_ID: Final = "SDXL_CLIP_V1"
# The direct forms (decision 1064): the user's sentence first. Artifact-bound revision names.
FLUX_DIRECT_PROMPT_ID: Final = "FLUX_REFERENCE_DIRECT_V1"
QWEN_DIRECT_PROMPT_ID: Final = "QWEN_IMAGE_DIRECT_V1"
GEMINI_DIRECT_PROMPT_ID: Final = "GEMINI_DIRECT_V1"
OPENAI_IMAGE_PROMPT_ID: Final = "OPENAI_IMAGE_INDEXED_V1"
OPENAI_IMAGE_DIRECT_PROMPT_ID: Final = "OPENAI_IMAGE_DIRECT_V1"
# Every prompt a correction route may compile. The first two predate R3-A1.
ROUTE_PROMPT_IDS: Final = frozenset(
    {
        "EDIT_INSTRUCTION_V06",
        "FLUX_CORRECTION_COMPACT_V1",
        FLUX_REFERENCE_PROMPT_ID,
        QWEN_INDEXED_PROMPT_ID,
        GEMINI_INDEXED_PROMPT_ID,
        SDXL_CLIP_PROMPT_ID,
        FLUX_DIRECT_PROMPT_ID,
        QWEN_DIRECT_PROMPT_ID,
        GEMINI_DIRECT_PROMPT_ID,
        OPENAI_IMAGE_PROMPT_ID,
        OPENAI_IMAGE_DIRECT_PROMPT_ID,
    }
)
# Prompts whose exact sent text is recorded in the correction evidence summary. The two
# earlier prompts are left out so that their summaries keep their shape.
RECORDED_PROMPT_IDS: Final = ROUTE_PROMPT_IDS - {
    "EDIT_INSTRUCTION_V06",
    "FLUX_CORRECTION_COMPACT_V1",
}

# Protocol-bound limit: the same UTF-8 allocation bound as the V06 compiler.
_MAX_PROMPT_UTF8_BYTES: Final = 262_144

# Protocol-bound: only the exact ASCII control tags emitted by _tag. Natural-language
# references are the model's reading, never inferred from prose or compatibility folding.
_COMPILED_TAG: Final = re.compile(
    r"<image([1-9][0-9]{0,8})>"
    r"|(?<!\w)(?:Picture|Image|image) ([1-9][0-9]{0,8})(?![0-9])"
    r"|(?<!\w)IMAGE ([1-9][0-9]{0,8}) OF [1-9][0-9]{0,8}:",
)

# Role phrases. Each says how the editor uses the reference, never what it looks like.
_ROLE_PHRASES: Final[Mapping[ReferenceRole, str]] = MappingProxyType(
    {
        ReferenceRole.BINDING_STANDARD: "Use it as the required standard",
        ReferenceRole.IDENTITY_REFERENCE: "Use it for identity",
        ReferenceRole.COMPONENT_EVIDENCE: "Use it for the component it shows",
        ReferenceRole.ILLUSTRATION: "Use it as an illustration",
        ReferenceRole.PLACEMENT_GUIDE: "Use it for placement",
    }
)

# Fixed template text (protocol-bound). Rendering fills the braces with ``str.format``,
# which never re-reads a filled value, and the template hash covers exactly these strings.
_INDEXED_OPEN: Final = "Edit {CANVAS}. It is the canvas; change only what is listed."
_PLAIN_OPEN: Final = "Edit the image and change only what is listed."
_MASK_LINE: Final = "The native mask marks the only area that may change."
_ROSTER_LINE: Final = "{TAG} shows the {NAME}. {ROLE}{TRANSFER}."
_TRANSFER: Final = "; take only its {ALLOWED}"
_RENDER_LINE: Final = (
    "Render each taken feature in {CANVAS}'s viewpoint, lighting and occlusion. All other "
    "content, including the background, faces, pose and camera angle, comes from {CANVAS}."
)
_OUTCOMES: Final = "Required outcomes:"
_KEEP_ABSENT: Final = "Keep absent:"
_CHANGES: Final = "Changes:"
_USE_LINE: Final = "Use {ITEMS}."
_USE_ITEM: Final = "the {NAME} from {TAG}"
# Protocol-bound ordinal for otherwise identical reference subjects. Parentheses keep this
# compiler-owned discriminator distinct from its reserved image-tag format.
_DISCRIMINATOR: Final = "{NOUN} ({ORDER})"
_OPTIONAL: Final = " (optional)"
_INDEXED_KEEP: Final = "Keep these unchanged in {CANVAS}:"
_PLAIN_KEEP: Final = "Keep these unchanged in the image:"
_INDEXED_KEEP_CLOSING: Final = "- the camera view, the composition and all other content."
_INDEXED_RETURN: Final = "Return one edited image showing the full scene of {CANVAS}."
_PLAIN_RETURN: Final = "Return one edited image showing the full scene."
_GEMINI_OPEN_ONE: Final = "Using the provided image, change only what is listed below."
_GEMINI_OPEN_MANY: Final = (
    "Using the provided images, edit image 1 and change only what is listed below."
)
_GEMINI_GUIDE_LINE: Final = (
    "Image {GUIDE} is a spatial guide in image 1's coordinates: its light areas mark where "
    "the changes go and its dark areas mark content to keep. Use it only to locate the "
    "changes; the result keeps image 1's own colors and shows no guide markings."
)
_GEMINI_KEEP_ONE: Final = "Keep these exactly the same:"
_GEMINI_KEEP_MANY: Final = "Keep these exactly the same in image 1:"
_GEMINI_KEEP_CLOSING_ONE: Final = (
    "- everything else in the image, preserving the original style, lighting, and composition."
)
_GEMINI_KEEP_CLOSING_MANY: Final = (
    "- everything else, preserving the original style, lighting, and composition."
)
_GEMINI_RETURN_MANY: Final = "Return one edited version of image 1 showing the full scene."
_GEMINI_CAPTION_SOURCE: Final = "IMAGE 1 OF {TOTAL}: the image to edit."
_GEMINI_CAPTION_REFERENCE: Final = "IMAGE {INDEX} OF {TOTAL}: reference for the {NAME}."
_GEMINI_CAPTION_GUIDE: Final = "IMAGE {INDEX} OF {TOTAL}: spatial guide for the areas to change."
_GEMINI_CAPTION_GUIDE_ROLE: Final = "IMAGE {INDEX} OF {TOTAL}: guide image."

_SHARED_TEMPLATE: Final = (
    _ROSTER_LINE,
    _TRANSFER,
    _RENDER_LINE,
    _OUTCOMES,
    _CHANGES,
    _USE_LINE,
    _USE_ITEM,
    _DISCRIMINATOR,
    _OPTIONAL,
    *_ROLE_PHRASES.values(),
)
_INDEXED_TEMPLATE: Final = (
    _INDEXED_OPEN,
    _PLAIN_OPEN,
    _MASK_LINE,
    _INDEXED_KEEP,
    _PLAIN_KEEP,
    _INDEXED_KEEP_CLOSING,
    _INDEXED_RETURN,
    _PLAIN_RETURN,
    *_SHARED_TEMPLATE,
)
_GEMINI_TEMPLATE: Final = (
    _GEMINI_OPEN_ONE,
    _GEMINI_OPEN_MANY,
    _GEMINI_GUIDE_LINE,
    _GEMINI_KEEP_ONE,
    _GEMINI_KEEP_MANY,
    _GEMINI_KEEP_CLOSING_ONE,
    _GEMINI_KEEP_CLOSING_MANY,
    _PLAIN_RETURN,
    _GEMINI_RETURN_MANY,
    _GEMINI_CAPTION_SOURCE,
    _GEMINI_CAPTION_REFERENCE,
    _GEMINI_CAPTION_GUIDE,
    *_SHARED_TEMPLATE,
)

# Fixed template text of the direct forms (artifact-bound: the text of these prompt revisions,
# hashed into the record). The first entry stands for the sentence in the template hash; the
# sentence itself is joined in, never formatted.
_DIRECT_SENTENCE: Final = "{{user_sentence}}"
_DIRECT_CANVAS: Final = "{CANVAS} is the image to edit."
# The role line of a mask picture on the FLUX and Qwen forms; Gemini has ``_GEMINI_GUIDE_LINE``.
# White is the editable region of every project mask, so the line names the picture as drawn.
_DIRECT_MASK_PICTURE: Final = (
    "{TAG} is a mask picture, not content to copy: its white region marks the area of {CANVAS} "
    "to change and its black region marks the area to keep."
)
_GUIDE_ROLE_LINE: Final = "{TAG} is a guide image. Do not copy it into the result."
_DIRECT_KEEP: Final = "Keep everything else in {CANVAS} unchanged."
_DIRECT_PLAIN_KEEP: Final = "Keep everything else in the image unchanged."
_DIRECT_TEMPLATE: Final = (
    _DIRECT_SENTENCE,
    _DIRECT_CANVAS,
    _ROSTER_LINE,
    _TRANSFER,
    _DISCRIMINATOR,
    *_ROLE_PHRASES.values(),
    _GEMINI_GUIDE_LINE,
    _MASK_LINE,
    _KEEP_ABSENT,
    _DIRECT_KEEP,
    _DIRECT_PLAIN_KEEP,
    _INDEXED_RETURN,
    _PLAIN_RETURN,
    _GEMINI_CAPTION_SOURCE,
    _GEMINI_CAPTION_REFERENCE,
    _GEMINI_CAPTION_GUIDE,
)
# Hashed only for a request that sends a mask picture, so every other direct text keeps its hash.
_DIRECT_MASK_PICTURE_TEMPLATE: Final = (*_DIRECT_TEMPLATE, _DIRECT_MASK_PICTURE)
# The hosted OpenAI edit reads its mask as part of the prompt, so the line asks and does not
# promise. Only the OpenAI forms hash it.
_SOFT_MASK_LINE: Final = (
    "The supplied mask marks the area to change. Keep everything outside it unchanged."
)


class ReferencePromptError(ValueError):
    """A request this compiler cannot express truthfully; ``code`` is a fixed reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PlanRequirementView(Protocol):
    """The plan requirement fields the subject lookup reads (``audit_plan.Requirement``)."""

    @property
    def id(self) -> str: ...

    @property
    def kind(self) -> object: ...

    @property
    def text(self) -> str: ...

    @property
    def depends_on(self) -> Sequence[str]: ...


@dataclass(frozen=True, slots=True)
class _NamedReference:
    reference_id: str
    index: int
    name: str
    role_phrase: str
    allowed: tuple[str, ...]


def _named_entity(
    entity: PlanRequirementView,
    requirements: Sequence[PlanRequirementView],
    excluded: frozenset[str],
) -> str:
    """Use only directly bound names. Offsets prevent repeating a contained noun."""
    names = [
        row
        for row in requirements
        if getattr(row.kind, "value", row.kind) == "identity"
        and entity.id in row.depends_on
        and row.id not in excluded
    ]
    if not names:
        return entity.text
    spans: list[tuple[int, int, str]] = []
    for row in (entity, *names):
        source = getattr(row, "source", None)
        start, end = getattr(source, "start", None), getattr(source, "end", None)
        if start is None or end is None:
            return entity.text
        spans.append((start, end, row.text))
    parts: list[str] = []
    cursor = -1
    for start, end, text in sorted(spans):
        if end <= cursor:
            continue
        if start > cursor:
            parts.append(text)
        else:
            parts[-1] += text[cursor - start :]
        cursor = end
    return " ".join(parts)


def reference_subject(
    requirements: Sequence[PlanRequirementView],
    requirement_ids: Iterable[str],
    *,
    excluded: frozenset[str] = frozenset(),
) -> str | None:
    """Resolve a reference subject from the checked ledger before projection.

    Use each bound ENTITY and its affirmative IDENTITY names, or, when none is an ENTITY,
    the entities they directly depend on. The result is returned only when exactly
    one distinct text after NFC only results; otherwise None,
    and the compiler refuses the reference rather than guess a noun.
    """

    denied = set(excluded)
    for row in requirements:
        target = getattr(row, "negative_target", None)
        if target is not None:
            denied.add(target)
    denied_ids = frozenset(denied)
    return _resolve_subject(
        requirements,
        requirement_ids,
        lambda entity: _named_entity(entity, requirements, denied_ids),
    )


def plan_reference_subject(
    requirements: Sequence[PlanRequirementView], requirement_ids: Iterable[str]
) -> str | None:
    """Use the ledger-bound label on a stored entity, never infer polarity from audit offsets."""
    return _resolve_subject(
        requirements,
        requirement_ids,
        lambda entity: getattr(entity, "reference_subject", None) or entity.text,
    )


def _resolve_subject(
    requirements: Sequence[PlanRequirementView],
    requirement_ids: Iterable[str],
    name: Callable[[PlanRequirementView], str],
) -> str | None:
    by_id: dict[str, PlanRequirementView] = {}
    for item in requirements:
        by_id.setdefault(item.id, item)
    bound: list[PlanRequirementView] = []
    for requirement_id in requirement_ids:
        found = by_id.get(requirement_id)
        if found is None:
            return None
        bound.append(found)
    entities = [item for item in bound if _is_entity(item)]
    if not entities:
        entities = [
            by_id[dependency]
            for item in bound
            for dependency in item.depends_on
            if dependency in by_id and _is_entity(by_id[dependency])
        ]
    distinct: dict[str, str] = {}
    for entity in entities:
        normalized = unicodedata.normalize("NFC", name(entity))
        distinct.setdefault(normalized, normalized)
    if len(distinct) != 1:
        return None
    subject = next(iter(distinct.values()))
    if (
        not subject
        or len(subject) > MAX_REFERENCE_SUBJECT
        or any(unicodedata.category(char) == "Cc" for char in subject)
    ):
        return None
    return subject


def prompt_image_indexes(text: str) -> tuple[int, ...]:
    """Return only exact reserved compiler tags; prose indexes require model fields."""

    indexes = []
    for match in _COMPILED_TAG.finditer(text):
        digits = next(group for group in match.groups() if group is not None)
        indexes.append(int(digits))
    return tuple(indexes)


def compiled_image_indexes(text: str) -> frozenset[int]:
    """Return the image indexes compiled ``text`` names, scanning each line alone.

    Every reserved tag the compiler emits lies within one line. Other prose is not interpreted
    here; a line boundary cannot combine plan text with a compiler-owned ordinal into a tag.
    """

    return frozenset(index for line in text.split("\n") for index in prompt_image_indexes(line))


def compile_qwen_indexed_instruction(
    request: EditRequest,
    *,
    reference_tag_style: str | None,
    glossary: CompiledGlossary | None = None,
) -> CompiledEditorInstruction:
    """Compile the Qwen-Image-2.1 form; ``<image1>``/``Picture 1`` is the canvas."""

    if reference_tag_style not in REFERENCE_TAG_STYLES:
        raise ReferencePromptError(
            "reference_tag_style_invalid", "the Qwen route has no supported reference tag style"
        )
    assert reference_tag_style is not None
    if request_user_sentence(request) is not None:
        return compiled_instruction_for_text(
            request,
            prompt_id=QWEN_DIRECT_PROMPT_ID,
            text=_render_direct(request, style=reference_tag_style, glossary=glossary),
            template_source=_template_source(
                QWEN_DIRECT_PROMPT_ID,
                reference_tag_style,
                (*_direct_template(request), *item_template(request)),
            ),
            reference_tag_style=reference_tag_style,
        )
    text = _render_indexed(
        request,
        style=reference_tag_style,
        plain_without_references=True,
        glossary=glossary,
    )
    return compiled_instruction_for_text(
        request,
        prompt_id=QWEN_INDEXED_PROMPT_ID,
        text=text,
        template_source=_template_source(
            QWEN_INDEXED_PROMPT_ID, reference_tag_style, _INDEXED_TEMPLATE, request
        ),
        reference_tag_style=reference_tag_style,
    )


def compile_flux_reference_text(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> str:
    """Return the FLUX.2 Klein reference projection text ("image N", positive wording)."""

    if request_user_sentence(request) is not None:
        return _render_direct(request, style="image_n", glossary=glossary)
    return _render_indexed(
        request, style="image_n", plain_without_references=False, glossary=glossary
    )


def compile_flux_reference_edit_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> CompiledEditorInstruction:
    """Bind the exact FLUX.2 Klein reference text as the route's compiled instruction."""

    if request_user_sentence(request) is not None:
        return compiled_instruction_for_text(
            request,
            prompt_id=FLUX_DIRECT_PROMPT_ID,
            text=compile_flux_reference_text(request, glossary=glossary),
            template_source=_template_source(
                FLUX_DIRECT_PROMPT_ID,
                "image_n",
                (*_direct_template(request), *item_template(request)),
            ),
        )
    return compiled_instruction_for_text(
        request,
        prompt_id=FLUX_REFERENCE_PROMPT_ID,
        text=compile_flux_reference_text(request, glossary=glossary),
        template_source=_template_source(
            FLUX_REFERENCE_PROMPT_ID, "image_n", _INDEXED_TEMPLATE, request
        ),
    )


def compile_gemini_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> CompiledEditorInstruction:
    """Compile Gemini's final text and the caption sent before each image.

    One image (no references, no guide) uses the shape of Google's inpainting template
    and sends no caption. Otherwise image n is captioned "IMAGE n OF T" and the final
    text names the same positions.
    """

    if request.selected_mask_transport is MaskTransport.NATIVE_MASK:
        raise ReferencePromptError(
            "prompt_mask_transport_unsupported", "Gemini has no native-mask prompt form"
        )
    if (request.region_guide is None) != (request.selected_mask_transport is MaskTransport.NONE):
        raise ReferencePromptError(
            "prompt_mask_transport_unsupported", "Gemini guide and mask transport disagree"
        )
    guide_without_local_scope = request.region_guide is not None and not mask_limits_canvas(request)
    guide_line = _GUIDE_ROLE_LINE if guide_without_local_scope else _GEMINI_GUIDE_LINE
    guide_caption = (
        _GEMINI_CAPTION_GUIDE_ROLE if guide_without_local_scope else _GEMINI_CAPTION_GUIDE
    )
    guide_template = (guide_line, guide_caption) if guide_without_local_scope else ()
    if request_user_sentence(request) is not None:
        return compiled_instruction_for_text(
            request,
            prompt_id=GEMINI_DIRECT_PROMPT_ID,
            text=_render_direct(
                request, style="image_n", glossary=glossary, mask_picture_line=guide_line
            ),
            template_source=_template_source(
                GEMINI_DIRECT_PROMPT_ID,
                "image_n",
                (*_DIRECT_TEMPLATE, *guide_template, *item_template(request)),
            ),
            captions=_direct_captions(request, guide_caption=guide_caption, glossary=glossary),
        )
    _require_plan_texts_unindexed(request)
    named = _named_references(request, glossary=glossary)
    guide_index = 2 + len(named) if request.region_guide is not None else None
    total = 1 + len(named) + (guide_index is not None)
    lines: list[str] = []
    captions: list[str | None] = []
    if total == 1:
        lines.append(_GEMINI_OPEN_ONE)
        captions.append(None)
    else:
        lines.append(_GEMINI_OPEN_MANY)
        captions.append(_GEMINI_CAPTION_SOURCE.format(TOTAL=total))
        lines.extend(_roster_lines(named, "image_n"))
        if named:
            lines.append(_RENDER_LINE.format(CANVAS=_tag("image_n", 1)))
        captions.extend(
            _GEMINI_CAPTION_REFERENCE.format(INDEX=item.index, TOTAL=total, NAME=item.name)
            for item in named
        )
        if guide_index is not None:
            lines.append(
                guide_line.format(GUIDE=guide_index, TAG=_tag("image_n", guide_index, start=True))
            )
            captions.append(guide_caption.format(INDEX=guide_index, TOTAL=total))
    lines.extend(_item_lines(request, named, "image_n", glossary=glossary))
    lines.extend(_outcome_lines(request, glossary=glossary))
    lines.extend(_change_lines(request, named, "image_n", glossary=glossary))
    rewrite_lines = _rendered_rewrite_lines(request, glossary)
    if total == 1:
        lines.extend(
            _keep_lines(request, _GEMINI_KEEP_ONE, _GEMINI_KEEP_CLOSING_ONE, glossary=glossary)
        )
        lines.extend(_constraint_lines(request, glossary=glossary))
        lines.extend(rewrite_lines)
        lines.append(_PLAIN_RETURN)
    else:
        lines.extend(
            _keep_lines(request, _GEMINI_KEEP_MANY, _GEMINI_KEEP_CLOSING_MANY, glossary=glossary)
        )
        lines.extend(_constraint_lines(request, glossary=glossary))
        lines.extend(rewrite_lines)
        lines.append(_GEMINI_RETURN_MANY)
    text = "\n".join(lines)
    _require_reviewed_texts(request, text, glossary=glossary)
    expected = frozenset(range(1, total + 1)) if total > 1 else frozenset()
    found = set(compiled_image_indexes(text))
    for position, caption in enumerate(captions, start=1):
        if caption is None:
            continue
        if set(prompt_image_indexes(caption)) != {position}:
            raise ReferencePromptError(
                "prompt_index_set_invalid", "a Gemini caption names another position"
            )
        found.add(position)
    if found != expected:
        raise ReferencePromptError(
            "prompt_index_set_invalid", "compiled text does not name exactly the sent images"
        )
    return compiled_instruction_for_text(
        request,
        prompt_id=GEMINI_INDEXED_PROMPT_ID,
        text=text,
        template_source=_template_source(
            GEMINI_INDEXED_PROMPT_ID, "image_n", (*_GEMINI_TEMPLATE, *guide_template), request
        ),
        captions=tuple(captions),
    )


def compile_openai_image_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> CompiledEditorInstruction:
    """Compile the hosted OpenAI edit prompt: "image N" names the ordered input images.

    The mask is a separate request field, never a numbered image.
    """

    if request.selected_mask_transport not in {MaskTransport.NONE, MaskTransport.SOFT_ALPHA_MASK}:
        raise ReferencePromptError(
            "prompt_mask_transport_unsupported", "the OpenAI edit has only a soft-mask form"
        )
    if request_user_sentence(request) is not None:
        prompt_id = OPENAI_IMAGE_DIRECT_PROMPT_ID
        text = _render_direct(request, style="image_n", glossary=glossary)
        template = _template_source(
            prompt_id, "image_n", (*_DIRECT_TEMPLATE, _SOFT_MASK_LINE, *item_template(request))
        )
    else:
        prompt_id = OPENAI_IMAGE_PROMPT_ID
        text = _render_indexed(
            request, style="image_n", plain_without_references=True, glossary=glossary
        )
        template = _template_source(
            prompt_id, "image_n", (*_INDEXED_TEMPLATE, _SOFT_MASK_LINE), request
        )
    return compiled_instruction_for_text(
        request, prompt_id=prompt_id, text=text, template_source=template
    )


def _mask_lines(request: EditRequest) -> list[str]:
    transport = request.selected_mask_transport
    if transport not in {MaskTransport.NATIVE_MASK, MaskTransport.SOFT_ALPHA_MASK}:
        return []
    if not mask_limits_canvas(request):
        return []
    if transport is MaskTransport.NATIVE_MASK:
        return [_MASK_LINE]
    return [_SOFT_MASK_LINE]


def compiled_instruction_for_text(
    request: EditRequest,
    *,
    prompt_id: str,
    text: str,
    template_source: str,
    captions: tuple[str | None, ...] | None = None,
    reference_tag_style: str | None = None,
) -> CompiledEditorInstruction:
    """Bind one exact sent text to its prompt identity and ordered image manifest."""

    if prompt_id not in ROUTE_PROMPT_IDS:
        raise ReferencePromptError("prompt_projection_unknown", "prompt identity is not known")
    encoded = text.encode("utf-8")
    if not text.strip() or len(encoded) > _MAX_PROMPT_UTF8_BYTES:
        raise ReferencePromptError("prompt_too_large", "compiled prompt is empty or too large")
    return CompiledEditorInstruction(
        prompt_id=prompt_id,
        revision=request.prompt_revision,
        appendix_id=EditorAppendixId.NONE,
        text=text,
        template_sha256=hashlib.sha256(template_source.encode("utf-8")).hexdigest(),
        sha256=hashlib.sha256(encoded).hexdigest(),
        utf8_bytes=len(encoded),
        images=_manifest(request, captions),
        reference_tag_style=reference_tag_style,
    )


def editor_prompt_record(compiled: CompiledEditorInstruction) -> dict[str, Any] | None:
    """Record indexed and SDXL CLIP prompts; return None for V06 and FLUX compact.

    The record holds the exact sent text, its tag style and the ordered image hashes with
    the 1-based positions the text names (the manifest's internal labels stay out).
    """

    if compiled.prompt_id not in RECORDED_PROMPT_IDS:
        return None
    return {
        "prompt_id": compiled.prompt_id,
        "text": compiled.text,
        "sha256": compiled.sha256,
        "reference_tag_style": compiled.reference_tag_style,
        "images": [
            {
                "index": entry.order + 1,
                "role": entry.descriptor.role.value,
                "sha256": entry.descriptor.sha256,
                "caption": entry.caption,
            }
            for entry in compiled.images
            if entry.label not in {"NATIVE_MASK", "SOFT_MASK"}
        ],
    }


def _rendered_rewrite_lines(request: EditRequest, glossary: CompiledGlossary | None) -> list[str]:
    if request.rewritten_intent is None:
        return []
    if glossary is None:
        return editor_rewrite_lines(request)
    rendered_rewrite = render_glossary_text(request.rewritten_intent.text, glossary)
    return rewritten_intent_lines(
        request.rewritten_intent.model_copy(update={"text": rendered_rewrite}),
        membership_change=any(edit.membership_target_ids for edit in request.edits),
    )


def _render_indexed(
    request: EditRequest,
    *,
    style: str,
    plain_without_references: bool,
    glossary: CompiledGlossary | None = None,
) -> str:
    """Render the Qwen and FLUX form; the canvas is image 1 in ``style``."""

    if request.region_guide is not None or (
        request.selected_mask_transport is MaskTransport.VISUAL_HINT
    ):
        raise ReferencePromptError(
            "prompt_mask_transport_unsupported", "this projection has no region-guide form"
        )
    _require_plan_texts_unindexed(request)
    named = _named_references(request, glossary=glossary)
    plain = plain_without_references and not named
    canvas = _tag(style, 1)
    lines = [_PLAIN_OPEN if plain else _INDEXED_OPEN.format(CANVAS=canvas)]
    lines.extend(_mask_lines(request))
    lines.extend(_roster_lines(named, style))
    if named:
        lines.append(_RENDER_LINE.format(CANVAS=canvas))
    lines.extend(_item_lines(request, named, style, glossary=glossary))
    lines.extend(_outcome_lines(request, glossary=glossary))
    lines.extend(_change_lines(request, named, style, glossary=glossary))
    rewrite_lines = _rendered_rewrite_lines(request, glossary)
    if plain:
        lines.extend(_keep_lines(request, _PLAIN_KEEP, _INDEXED_KEEP_CLOSING, glossary=glossary))
        lines.extend(_constraint_lines(request, glossary=glossary))
        lines.extend(rewrite_lines)
        lines.append(_PLAIN_RETURN)
    else:
        lines.extend(
            _keep_lines(
                request,
                _INDEXED_KEEP.format(CANVAS=canvas),
                _INDEXED_KEEP_CLOSING,
                glossary=glossary,
            )
        )
        lines.extend(_constraint_lines(request, glossary=glossary))
        lines.extend(rewrite_lines)
        lines.append(_INDEXED_RETURN.format(CANVAS=canvas))
    text = "\n".join(lines)
    _require_reviewed_texts(request, text, glossary=glossary)
    expected = frozenset() if plain else frozenset(range(1, 2 + len(named)))
    if compiled_image_indexes(text) != expected:
        raise ReferencePromptError(
            "prompt_index_set_invalid", "compiled text does not name exactly the sent images"
        )
    if len(text.encode("utf-8")) > _MAX_PROMPT_UTF8_BYTES:
        raise ReferencePromptError("prompt_too_large", "compiled prompt exceeds its UTF-8 bound")
    return text


def _render_direct(
    request: EditRequest,
    *,
    style: str,
    glossary: CompiledGlossary | None = None,
    mask_picture_line: str | None = None,
) -> str:
    """Render the direct form: the user's sentence, then the lines this module owns.

    The change, outcome and keep rows are left out because the sentence already states the edit.
    The keep-absent rows stay: they protect a removal the sentence may state once.
    The glossary never touches the sentence, which is sent as written in any language.
    A mask picture is the last image and gets ``mask_picture_line`` as its one role line.
    """

    if (request.region_guide is not None) != (
        request.selected_mask_transport is MaskTransport.VISUAL_HINT
    ):
        raise ReferencePromptError(
            "prompt_mask_transport_unsupported", "the mask picture and mask transport disagree"
        )
    _require_plan_texts_unindexed(request)
    named = _named_references(request, glossary=glossary)
    guide_index = 2 + len(named) if request.region_guide is not None else None
    total = 1 + len(named) + (guide_index is not None)
    canvas = _tag(style, 1)
    lines: list[str] = []
    if total > 1:
        lines.append(_DIRECT_CANVAS.format(CANVAS=_tag(style, 1, start=True)))
        lines.extend(_roster_lines(named, style))
    if guide_index is not None:
        if mask_picture_line is None:
            mask_picture_line = (
                _DIRECT_MASK_PICTURE if mask_limits_canvas(request) else _GUIDE_ROLE_LINE
            )
        lines.append(
            mask_picture_line.format(
                GUIDE=guide_index, TAG=_tag(style, guide_index, start=True), CANVAS=canvas
            )
        )
    lines.extend(_item_lines(request, named, style, glossary=glossary))
    lines.extend(_mask_lines(request))
    lines.extend(_constraint_lines(request, glossary=glossary))
    lines.append(_DIRECT_KEEP.format(CANVAS=canvas) if total > 1 else _DIRECT_PLAIN_KEEP)
    lines.append(_INDEXED_RETURN.format(CANVAS=canvas) if total > 1 else _PLAIN_RETURN)
    owned = "\n".join(lines)
    expected = frozenset(range(1, total + 1)) if total > 1 else frozenset()
    if compiled_image_indexes(owned) != expected:
        raise ReferencePromptError(
            "prompt_index_set_invalid", "compiled text does not name exactly the sent images"
        )
    return f"{request_user_sentence(request)}\n{owned}"


def _direct_template(request: EditRequest) -> tuple[str, ...]:
    if request.region_guide is None:
        return _DIRECT_TEMPLATE
    if mask_limits_canvas(request):
        return _DIRECT_MASK_PICTURE_TEMPLATE
    return (*_DIRECT_TEMPLATE, _GUIDE_ROLE_LINE)


def _direct_captions(
    request: EditRequest, *, guide_caption: str, glossary: CompiledGlossary | None = None
) -> tuple[str | None, ...]:
    """The caption before each image of a Gemini direct call; a lone image has none."""

    named = _named_references(request, glossary=glossary)
    total = 1 + len(named) + (request.region_guide is not None)
    if total == 1:
        return (None,)
    captions = [_GEMINI_CAPTION_SOURCE.format(TOTAL=total)]
    captions.extend(
        _GEMINI_CAPTION_REFERENCE.format(INDEX=item.index, TOTAL=total, NAME=item.name)
        for item in named
    )
    if request.region_guide is not None:
        captions.append(guide_caption.format(INDEX=total, TOTAL=total))
    return tuple(captions)


def _tag(style: str, index: int, *, start: bool = False) -> str:
    if style == "qwen_angle":
        return f"<image{index}>"
    if style == "picture_n":
        return f"Picture {index}"
    if style == "image_n":
        return f"{'Image' if start else 'image'} {index}"
    raise ReferencePromptError("reference_tag_style_invalid", "reference tag style is unknown")


def _named_references(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> tuple[_NamedReference, ...]:
    """Name each sent reference by its subject; collide-only digit markers discriminate."""

    nouns: list[str] = []
    for reference in request.references:
        from image_correction.model_text_contract import require_certified_editor_transfers

        require_certified_editor_transfers(reference)
        subject = getattr(reference, "subject", None)
        if not isinstance(subject, str) or not subject.strip():
            raise ReferencePromptError(
                "reference_subject_missing", "a sent reference has no truthful subject noun"
            )
        nouns.append(_subject_noun(render_glossary_text(subject, glossary)))
    keys = nouns  # Exact NFC identity, without merging distinct model subjects.
    totals = Counter(keys)
    seen: Counter[str] = Counter()
    named = []
    for position, (reference, noun, key) in enumerate(
        zip(request.references, nouns, keys, strict=True), start=2
    ):
        name = noun
        if totals[key] > 1:
            seen[key] += 1
            name = _DISCRIMINATOR.format(NOUN=noun, ORDER=seen[key])
        role = getattr(reference, "role", None)
        role_phrase = _ROLE_PHRASES.get(role) if isinstance(role, ReferenceRole) else None
        if role_phrase is None:
            raise ReferencePromptError(
                "reference_role_unsupported", "the reference role has no editor phrase"
            )
        named.append(
            _NamedReference(
                reference_id=reference.reference_id,
                index=position,
                name=name,
                role_phrase=role_phrase,
                allowed=tuple(
                    render_glossary_text(item, glossary) for item in reference.allowed_transfers
                ),
            )
        )
    # A discriminated name can equal another subject verbatim ("hat", "hat", "hat (1)");
    # two references with one name would make the text ambiguous, so that is refused.
    final = [unicodedata.normalize("NFC", item.name) for item in named]
    if len(set(final)) != len(final):
        raise ReferencePromptError(
            "reference_discriminator_unavailable", "discriminated reference names collide"
        )
    return tuple(named)


def _subject_noun(subject: str) -> str:
    """The model supplies the subject; no language-specific article is removed."""

    return unicodedata.normalize("NFC", subject)


def _roster_lines(named: Sequence[_NamedReference], style: str) -> list[str]:
    return [
        _ROSTER_LINE.format(
            TAG=_tag(style, item.index, start=True),
            NAME=item.name,
            ROLE=item.role_phrase,
            TRANSFER=_TRANSFER.format(ALLOWED=_join(item.allowed)) if item.allowed else "",
        )
        for item in named
    ]


def _item_lines(
    request: EditRequest,
    named: Sequence[_NamedReference],
    style: str,
    *,
    glossary: CompiledGlossary | None = None,
) -> list[str]:
    labels = [(item.reference_id, _tag(style, item.index, start=True)) for item in named]
    return item_part_lines(request, labels, glossary=glossary)


def item_part_lines(
    request: EditRequest,
    labels: Sequence[tuple[str, str]],
    *,
    glossary: CompiledGlossary | None = None,
) -> list[str]:
    """Which part of a sent picture belongs to which item, then the items sent as text only.

    ``labels`` pairs each sent reference with its name in the prompt. The two texts are the ones
    the generation prompt uses for the same stored pictures.
    """

    parts = request_item_parts(request)
    if not parts:
        return []
    # ``generation_references`` imports this module.
    from image_correction.generation_references import item_description_text, picture_part_text

    rows: dict[str | None, list[tuple[str, str, str | None]]] = {}
    for part in parts:
        rows.setdefault(part.reference_id, []).append(
            (render_glossary_text(part.subject, glossary), part.concept, part.description)
        )
    lines = [
        picture_part_text(label, rows[reference_id])
        for reference_id, label in labels
        if reference_id in rows
    ]
    if None in rows:
        lines.append(item_description_text(rows[None]))
    return lines


def item_template(request: EditRequest) -> tuple[str, ...]:
    """The hashed item texts of a request that uses them; every other template is unchanged."""

    if not request_item_parts(request):
        return ()
    from image_correction.generation_references import PART_TEMPLATE_ID, PART_TEMPLATE_SHA256

    return (PART_TEMPLATE_ID, PART_TEMPLATE_SHA256)


def _outcome_lines(request: EditRequest, *, glossary: CompiledGlossary | None = None) -> list[str]:
    outcomes = [
        f"- {render_glossary_text(item.text, glossary)}{_optional(item.mandatory)}"
        for item in request.requirements
        if requirement_is_positive_repair(item)
    ]
    return [_OUTCOMES, *outcomes] if outcomes else []


def _constraint_lines(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> list[str]:
    constraints = [
        f"- {render_glossary_text(item.text, glossary)}{_optional(item.mandatory)}"
        for item in request.requirements
        if item.disposition is RequirementDisposition.CONSTRAINT
    ]
    return [_KEEP_ABSENT, *constraints] if constraints else []


def _change_lines(
    request: EditRequest,
    named: Sequence[_NamedReference],
    style: str,
    *,
    glossary: CompiledGlossary | None = None,
) -> list[str]:
    by_id = {item.reference_id: item for item in named}
    requirements = {item.requirement_id: item for item in request.requirements}
    regions = {region.region_id: region for region in request.regions}
    lines = [_CHANGES]
    for number, edit in enumerate(request.edits, start=1):
        if not (
            set(edit.requirement_ids) <= requirements.keys()
            and set(edit.region_ids) <= regions.keys()
            and set(edit.reference_ids) <= by_id.keys()
        ):
            # A validated EditRequest never reaches this; an unvalidated copy may.
            raise ReferencePromptError(
                "prompt_binding_invalid", "an edit names a binding the request does not send"
            )
        parts = [f"{number}. {render_glossary_text(edit.change_instruction, glossary)}"]
        for requirement_id in edit.requirement_ids:
            requirement = requirements[requirement_id]
            label = "Remove" if requirement_is_absence(requirement) else "For"
            req_text = render_glossary_text(requirement.text, glossary)
            parts.append(f"{label}: {req_text}{_optional(requirement.mandatory)}")
        for region_id in edit.region_ids:
            region = regions[region_id]
            region_desc = render_glossary_text(region.description, glossary)
            parts.append(f"{_area_label(region.support_kind)}: {region_desc}")
        if edit.reference_ids:
            items = [
                _USE_ITEM.format(NAME=by_id[item].name, TAG=_tag(style, by_id[item].index))
                for item in edit.reference_ids
            ]
            parts.append(_USE_LINE.format(ITEMS=_join(items)))
        lines.append(" ".join(parts))
    return lines


def _keep_lines(
    request: EditRequest,
    header: str,
    closing: str,
    *,
    glossary: CompiledGlossary | None = None,
) -> list[str]:
    kept = [
        f"- {render_glossary_text(item.text, glossary)}{_optional(item.mandatory)}"
        for item in request.requirements
        if item.disposition is RequirementDisposition.PROTECT
    ]
    kept.extend(
        f"- {render_glossary_text(item.text, glossary)}{_optional(item.mandatory)}"
        for item in request.preservation
    )
    return [header, *kept, closing]


def _require_plan_texts_unindexed(request: EditRequest) -> None:
    """Refuse plan text that already names an image index; only the compiler assigns one."""

    if request_user_sentence(request) is not None:
        # The direct form prints only the keep-absent rows of the plan.
        texts = [
            item.text
            for item in request.requirements
            if item.disposition is RequirementDisposition.CONSTRAINT
        ]
    else:
        texts = [item.text for item in request.requirements]
        texts.extend(item.text for item in request.preservation)
        texts.extend(item.change_instruction for item in request.edits)
        texts.extend(item.description for item in request.regions)
    if request.rewritten_intent is not None:
        texts.append(request.rewritten_intent.text)
    for reference in request.references:
        texts.extend(reference.allowed_transfers)
        subject = getattr(reference, "subject", None)
        if isinstance(subject, str):
            texts.append(subject)
    if any(prompt_image_indexes(text) for text in texts):
        raise ReferencePromptError(
            "prompt_index_token_in_plan_text",
            "plan text names an image index; only the compiler assigns image indexes",
        )


def _require_reviewed_texts(
    request: EditRequest, text: str, *, glossary: CompiledGlossary | None = None
) -> None:
    required = [render_glossary_text(item.text, glossary) for item in request.requirements]
    required.extend(render_glossary_text(item.text, glossary) for item in request.preservation)
    required.extend(
        render_glossary_text(item.change_instruction, glossary) for item in request.edits
    )
    required.extend(render_glossary_text(item.description, glossary) for item in request.regions)
    if request.rewritten_intent is not None:
        required.append(render_glossary_text(request.rewritten_intent.text, glossary))
    if any(item not in text for item in required):
        raise ReferencePromptError(
            "prompt_reviewed_text_lost", "compiled prompt lost a reviewed requirement"
        )


def _manifest(
    request: EditRequest, captions: tuple[str | None, ...] | None
) -> tuple[CompiledImageManifestEntry, ...]:
    entries: list[tuple[str, Any]] = [("SOURCE", request.source.descriptor)]
    entries.extend(
        (f"REFERENCE:{reference.reference_id}", reference.image.descriptor)
        for reference in request.references
    )
    if request.region_guide is not None:
        entries.append(("REGION_GUIDE", request.region_guide.image.descriptor))
    if captions is not None and len(captions) != len(entries):
        raise ReferencePromptError(
            "prompt_index_set_invalid", "caption count differs from the sent images"
        )
    if request.native_mask is not None:
        entries.append(("NATIVE_MASK", request.native_mask.image.descriptor))
    if request.soft_mask is not None:
        entries.append(("SOFT_MASK", request.soft_mask.image.descriptor))
    return tuple(
        CompiledImageManifestEntry(
            order=order,
            label=label,
            descriptor=descriptor,
            caption=None if captions is None or order >= len(captions) else captions[order],
        )
        for order, (label, descriptor) in enumerate(entries)
    )


def _template_source(
    prompt_id: str, style: str, template: Sequence[str], request: EditRequest | None = None
) -> str:
    """The hashed template; bound rewrite/constraints add their fixed lines, else unchanged."""

    section: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    if request is not None:
        if any(
            item.disposition is RequirementDisposition.CONSTRAINT for item in request.requirements
        ):
            extra = (_KEEP_ABSENT,)
        extra = (*extra, *item_template(request))
        if request.rewritten_intent is not None:
            # The fixed lines of the section (heading, closing, keep lines), never the model text.
            section = tuple(
                line
                for line in rewritten_intent_lines(
                    request.rewritten_intent.model_copy(
                        update={
                            "text": "{{rewritten_intent}}",
                            "keep_pose": True,
                            "keep_layout": True,
                        }
                    ),
                    membership_change=any(edit.membership_target_ids for edit in request.edits),
                )
            )
    return "\n".join((prompt_id, style, *template, *extra, *section))


def _is_entity(item: PlanRequirementView) -> bool:
    return getattr(item.kind, "value", item.kind) == "entity"


def _optional(mandatory: bool) -> str:
    return "" if mandatory else _OPTIONAL


def _area_label(kind: RegionSupportKind) -> str:
    if kind is RegionSupportKind.VISIBLE:
        return "Area"
    return f"Area ({kind.value.replace('_', ' ')})"


def _join(items: Sequence[str]) -> str:
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


__all__ = [
    "FLUX_DIRECT_PROMPT_ID",
    "FLUX_REFERENCE_COMPACT_V2",
    "FLUX_REFERENCE_PROMPT_ID",
    "GEMINI_DIRECT_PROMPT_ID",
    "GEMINI_INDEXED_PROMPT_ID",
    "OPENAI_IMAGE_DIRECT_PROMPT_ID",
    "OPENAI_IMAGE_PROMPT_ID",
    "QWEN_DIRECT_PROMPT_ID",
    "QWEN_IMAGE_INDEXED_V1",
    "QWEN_INDEXED_PROMPT_ID",
    "RECORDED_PROMPT_IDS",
    "REFERENCE_TAG_STYLES",
    "ROUTE_PROMPT_IDS",
    "SDXL_CLIP_PROMPT_ID",
    "PlanRequirementView",
    "ReferencePromptError",
    "ReferenceTagStyle",
    "compile_flux_reference_edit_instruction",
    "compile_flux_reference_text",
    "compile_gemini_instruction",
    "compile_openai_image_instruction",
    "compile_qwen_indexed_instruction",
    "compiled_image_indexes",
    "compiled_instruction_for_text",
    "editor_prompt_record",
    "prompt_image_indexes",
    "reference_subject",
]
