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
bound from the plan's ENTITY requirement text, and a reference without one is refused.
Plan identifiers, asset identifiers and a reference's appearance never enter the text.

Fail-closed invariant: the compiler is the only source of image-index tokens. Any plan
text that already names an image index in a recognised convention is refused, and the
set of indexes named by the compiled text must equal the set of sent positions.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol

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
# Every prompt a correction route may compile. The first two predate R3-A1.
ROUTE_PROMPT_IDS: Final = frozenset(
    {
        "EDIT_INSTRUCTION_V06",
        "FLUX_CORRECTION_COMPACT_V1",
        FLUX_REFERENCE_PROMPT_ID,
        QWEN_INDEXED_PROMPT_ID,
        GEMINI_INDEXED_PROMPT_ID,
        SDXL_CLIP_PROMPT_ID,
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
# English ordinal words that discriminate references whose subject nouns collide
# (protocol-bound). They cover every contract-legal reference count (MAX_REFERENCES).
_UNIT_ORDINALS: Final = (
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
)
_TEEN_ORDINALS: Final = (
    "tenth",
    "eleventh",
    "twelfth",
    "thirteenth",
    "fourteenth",
    "fifteenth",
    "sixteenth",
    "seventeenth",
    "eighteenth",
    "nineteenth",
)
_TENS: Final = ("twenty", "thirty", "forty", "fifty", "sixty")
_TENS_ORDINALS: Final = ("twentieth", "thirtieth", "fortieth", "fiftieth", "sixtieth")
_ARTICLES: Final = frozenset({"a", "an", "the"})

# Recognised image-index conventions: <imageN>, "image N", "img N", "picture N" and
# "reference N" (case-insensitive, after NFKC and removal of format characters). The
# digit run is bounded so that a hostile number cannot exceed int() conversion limits;
# a longer run still matches its first digits and is still refused.
_INDEX_TOKEN: Final = re.compile(
    r"<\s*image\s*(\d{1,9})\s*>"
    r"|(?<![a-z0-9])(?:images?|imgs?|pictures?|references?)\s*#?\s*(\d{1,9})",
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
_CHANGES: Final = "Changes:"
_USE_LINE: Final = "Use {ITEMS}."
_USE_ITEM: Final = "the {NAME} from {TAG}"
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

_SHARED_TEMPLATE: Final = (
    _ROSTER_LINE,
    _TRANSFER,
    _RENDER_LINE,
    _OUTCOMES,
    _CHANGES,
    _USE_LINE,
    _USE_ITEM,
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


def reference_subject(
    requirements: Sequence[PlanRequirementView], requirement_ids: Iterable[str]
) -> str | None:
    """Return the truthful subject noun of a reference bound to ``requirement_ids``.

    The subject is the ENTITY text of the bound requirements or, when none is an ENTITY,
    of the ENTITY requirements they directly depend on. It is returned only when exactly
    one distinct text (whitespace-collapsed, case-insensitive) results; otherwise None,
    and the compiler refuses the reference rather than guess a noun.
    """

    by_id: dict[str, PlanRequirementView] = {}
    for item in requirements:
        by_id.setdefault(item.id, item)
    bound: list[PlanRequirementView] = []
    for requirement_id in requirement_ids:
        found = by_id.get(requirement_id)
        if found is None:
            return None
        bound.append(found)
    texts = [item.text for item in bound if _is_entity(item)]
    if not texts:
        texts = [
            by_id[dependency].text
            for item in bound
            for dependency in item.depends_on
            if dependency in by_id and _is_entity(by_id[dependency])
        ]
    distinct: dict[str, str] = {}
    for text in texts:
        collapsed = " ".join(text.split())
        distinct.setdefault(collapsed.casefold(), collapsed)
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
    """Return every image index ``text`` names in a recognised convention, in order."""

    normalized = unicodedata.normalize("NFKC", text)
    visible = "".join(char for char in normalized if unicodedata.category(char) != "Cf")
    indexes = []
    for match in _INDEX_TOKEN.finditer(visible.casefold()):
        digits = match.group(1) if match.group(1) is not None else match.group(2)
        indexes.append(int(digits))
    return tuple(indexes)


def compiled_image_indexes(text: str) -> frozenset[int]:
    """Return the image indexes compiled ``text`` names, scanning each line alone.

    Every index the compiler emits lies within one line, and plan text that names an
    index, even across its own whitespace, was refused before rendering. A plan text
    ending in an index word before a numbered change line ("... of the picture",
    then "2. Add ...") is therefore not a token, where a whole-text scan reads one.
    """

    return frozenset(index for line in text.split("\n") for index in prompt_image_indexes(line))


def compile_qwen_indexed_instruction(
    request: EditRequest, *, reference_tag_style: str | None
) -> CompiledEditorInstruction:
    """Compile the Qwen-Image-2.1 form; ``<image1>``/``Picture 1`` is the canvas."""

    if reference_tag_style not in REFERENCE_TAG_STYLES:
        raise ReferencePromptError(
            "reference_tag_style_invalid", "the Qwen route has no supported reference tag style"
        )
    assert reference_tag_style is not None
    text = _render_indexed(request, style=reference_tag_style, plain_without_references=True)
    return compiled_instruction_for_text(
        request,
        prompt_id=QWEN_INDEXED_PROMPT_ID,
        text=text,
        template_source=_template_source(
            QWEN_INDEXED_PROMPT_ID, reference_tag_style, _INDEXED_TEMPLATE, request
        ),
        reference_tag_style=reference_tag_style,
    )


def compile_flux_reference_text(request: EditRequest) -> str:
    """Return the FLUX.2 Klein reference projection text ("image N", positive wording)."""

    return _render_indexed(request, style="image_n", plain_without_references=False)


def compile_flux_reference_edit_instruction(request: EditRequest) -> CompiledEditorInstruction:
    """Bind the exact FLUX.2 Klein reference text as the route's compiled instruction."""

    return compiled_instruction_for_text(
        request,
        prompt_id=FLUX_REFERENCE_PROMPT_ID,
        text=compile_flux_reference_text(request),
        template_source=_template_source(
            FLUX_REFERENCE_PROMPT_ID, "image_n", _INDEXED_TEMPLATE, request
        ),
    )


def compile_gemini_instruction(request: EditRequest) -> CompiledEditorInstruction:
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
    _require_plan_texts_unindexed(request)
    named = _named_references(request)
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
            lines.append(_GEMINI_GUIDE_LINE.format(GUIDE=guide_index))
            captions.append(_GEMINI_CAPTION_GUIDE.format(INDEX=guide_index, TOTAL=total))
    lines.extend(_outcome_lines(request))
    lines.extend(_change_lines(request, named, "image_n"))
    if total == 1:
        lines.extend(_keep_lines(request, _GEMINI_KEEP_ONE, _GEMINI_KEEP_CLOSING_ONE))
        lines.extend(rewritten_intent_lines(request.rewritten_intent))
        lines.append(_PLAIN_RETURN)
    else:
        lines.extend(_keep_lines(request, _GEMINI_KEEP_MANY, _GEMINI_KEEP_CLOSING_MANY))
        lines.extend(rewritten_intent_lines(request.rewritten_intent))
        lines.append(_GEMINI_RETURN_MANY)
    text = "\n".join(lines)
    _require_reviewed_texts(request, text)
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
            GEMINI_INDEXED_PROMPT_ID, "image_n", _GEMINI_TEMPLATE, request
        ),
        captions=tuple(captions),
    )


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
            if entry.label != "NATIVE_MASK"
        ],
    }


def _render_indexed(request: EditRequest, *, style: str, plain_without_references: bool) -> str:
    """Render the Qwen and FLUX form; the canvas is image 1 in ``style``."""

    if request.region_guide is not None or (
        request.selected_mask_transport is MaskTransport.VISUAL_HINT
    ):
        raise ReferencePromptError(
            "prompt_mask_transport_unsupported", "this projection has no region-guide form"
        )
    _require_plan_texts_unindexed(request)
    named = _named_references(request)
    plain = plain_without_references and not named
    canvas = _tag(style, 1)
    lines = [_PLAIN_OPEN if plain else _INDEXED_OPEN.format(CANVAS=canvas)]
    if request.selected_mask_transport is MaskTransport.NATIVE_MASK:
        lines.append(_MASK_LINE)
    lines.extend(_roster_lines(named, style))
    if named:
        lines.append(_RENDER_LINE.format(CANVAS=canvas))
    lines.extend(_outcome_lines(request))
    lines.extend(_change_lines(request, named, style))
    if plain:
        lines.extend(_keep_lines(request, _PLAIN_KEEP, _INDEXED_KEEP_CLOSING))
        lines.extend(rewritten_intent_lines(request.rewritten_intent))
        lines.append(_PLAIN_RETURN)
    else:
        lines.extend(
            _keep_lines(request, _INDEXED_KEEP.format(CANVAS=canvas), _INDEXED_KEEP_CLOSING)
        )
        lines.extend(rewritten_intent_lines(request.rewritten_intent))
        lines.append(_INDEXED_RETURN.format(CANVAS=canvas))
    text = "\n".join(lines)
    _require_reviewed_texts(request, text)
    expected = frozenset() if plain else frozenset(range(1, 2 + len(named)))
    if compiled_image_indexes(text) != expected:
        raise ReferencePromptError(
            "prompt_index_set_invalid", "compiled text does not name exactly the sent images"
        )
    if len(text.encode("utf-8")) > _MAX_PROMPT_UTF8_BYTES:
        raise ReferencePromptError("prompt_too_large", "compiled prompt exceeds its UTF-8 bound")
    return text


def _tag(style: str, index: int, *, start: bool = False) -> str:
    if style == "qwen_angle":
        return f"<image{index}>"
    if style == "picture_n":
        return f"Picture {index}"
    if style == "image_n":
        return f"{'Image' if start else 'image'} {index}"
    raise ReferencePromptError("reference_tag_style_invalid", "reference tag style is unknown")


def _named_references(request: EditRequest) -> tuple[_NamedReference, ...]:
    """Name each sent reference by its subject; collide-only ordinals discriminate."""

    nouns: list[str] = []
    for reference in request.references:
        subject = getattr(reference, "subject", None)
        if not isinstance(subject, str) or not subject.strip():
            raise ReferencePromptError(
                "reference_subject_missing", "a sent reference has no truthful subject noun"
            )
        nouns.append(_subject_noun(subject))
    keys = [noun.casefold() for noun in nouns]
    totals = Counter(keys)
    seen: Counter[str] = Counter()
    named = []
    for position, (reference, noun, key) in enumerate(
        zip(request.references, nouns, keys, strict=True), start=2
    ):
        name = noun
        if totals[key] > 1:
            seen[key] += 1
            name = f"{_ordinal(seen[key])} {noun}"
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
                allowed=tuple(reference.allowed_transfers),
            )
        )
    # A discriminated name can equal another subject verbatim ("hat", "hat", "first hat");
    # two references with one name would make the text ambiguous, so that is refused.
    final = [item.name.casefold() for item in named]
    if len(set(final)) != len(final):
        raise ReferencePromptError(
            "reference_discriminator_unavailable", "discriminated reference names collide"
        )
    return tuple(named)


def _ordinal(number: int) -> str:
    """Return the English ordinal word of ``number`` (1-69); larger is refused."""

    tens, ones = divmod(number, 10)
    if number >= 1 and tens == 0:
        return _UNIT_ORDINALS[ones - 1]
    if tens == 1:
        return _TEEN_ORDINALS[ones]
    if not 2 <= tens < 2 + len(_TENS):
        raise ReferencePromptError(
            "reference_discriminator_unavailable", "too many references share one subject noun"
        )
    if ones == 0:
        return _TENS_ORDINALS[tens - 2]
    return f"{_TENS[tens - 2]}-{_UNIT_ORDINALS[ones - 1]}"


def _subject_noun(subject: str) -> str:
    collapsed = " ".join(subject.split())
    head, separator, rest = collapsed.partition(" ")
    if separator and rest and head.casefold() in _ARTICLES:
        return rest
    return collapsed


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


def _outcome_lines(request: EditRequest) -> list[str]:
    outcomes = [
        f"- {item.text}{_optional(item.mandatory)}"
        for item in request.requirements
        if item.disposition is not RequirementDisposition.PROTECT
    ]
    return [_OUTCOMES, *outcomes] if outcomes else []


def _change_lines(request: EditRequest, named: Sequence[_NamedReference], style: str) -> list[str]:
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
        parts = [f"{number}. {edit.change_instruction}"]
        for requirement_id in edit.requirement_ids:
            requirement = requirements[requirement_id]
            parts.append(f"For: {requirement.text}{_optional(requirement.mandatory)}")
        for region_id in edit.region_ids:
            region = regions[region_id]
            parts.append(f"{_area_label(region.support_kind)}: {region.description}")
        if edit.reference_ids:
            items = [
                _USE_ITEM.format(NAME=by_id[item].name, TAG=_tag(style, by_id[item].index))
                for item in edit.reference_ids
            ]
            parts.append(_USE_LINE.format(ITEMS=_join(items)))
        lines.append(" ".join(parts))
    return lines


def _keep_lines(request: EditRequest, header: str, closing: str) -> list[str]:
    kept = [
        f"- {item.text}{_optional(item.mandatory)}"
        for item in request.requirements
        if item.disposition is RequirementDisposition.PROTECT
    ]
    kept.extend(f"- {item.text}{_optional(item.mandatory)}" for item in request.preservation)
    return [header, *kept, closing]


def _require_plan_texts_unindexed(request: EditRequest) -> None:
    """Refuse plan text that already names an image index; only the compiler assigns one."""

    texts: list[str] = [item.text for item in request.requirements]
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


def _require_reviewed_texts(request: EditRequest, text: str) -> None:
    required = [item.text for item in request.requirements]
    required.extend(item.text for item in request.preservation)
    required.extend(item.change_instruction for item in request.edits)
    required.extend(item.description for item in request.regions)
    if request.rewritten_intent is not None:
        required.append(request.rewritten_intent.text)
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
    """The hashed template; a bound rewrite adds its fixed section text, otherwise unchanged."""

    section: tuple[str, ...] = ()
    if request is not None and request.rewritten_intent is not None:
        # The fixed lines of the section (heading, closing, keep lines), never the model text.
        section = tuple(
            line
            for line in rewritten_intent_lines(
                request.rewritten_intent.model_copy(
                    update={"text": "{{rewritten_intent}}", "keep_pose": True, "keep_layout": True}
                )
            )
        )
    return "\n".join((prompt_id, style, *template, *section))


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
    "FLUX_REFERENCE_COMPACT_V2",
    "FLUX_REFERENCE_PROMPT_ID",
    "GEMINI_INDEXED_PROMPT_ID",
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
    "compile_qwen_indexed_instruction",
    "compiled_image_indexes",
    "compiled_instruction_for_text",
    "editor_prompt_record",
    "prompt_image_indexes",
    "reference_subject",
]
