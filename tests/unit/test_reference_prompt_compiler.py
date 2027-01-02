"""CPU tests of the position-indexed editor prompt compiler (R3-A1).

Every editor that receives references names each sent image by its position in that
editor's documented convention; the tables below cover 0, 1, 2 and N references, a
dropped reference, partial reference use, duplicate subject nouns, refusals and the
Hypothesis property that the compiled text names exactly the sent positions.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.contracts import ImageSize
from image_correction.edit_compiler import (
    CompiledEditorInstruction,
    EditorAppendixId,
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    CapabilityEvidenceBinding,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
    SoftMaskBinding,
)
from image_correction.local_editor import compile_sdxl_clip_instruction, sdxl_native_prompt
from image_correction.masking import encode_binary_mask
from image_correction.openai_images_editor import compile_images_edit_instruction
from image_correction.reference_prompt_compiler import (
    FLUX_REFERENCE_PROMPT_ID,
    GEMINI_INDEXED_PROMPT_ID,
    QWEN_INDEXED_PROMPT_ID,
    SDXL_CLIP_PROMPT_ID,
    ReferencePromptError,
    compile_flux_reference_edit_instruction,
    compile_flux_reference_text,
    compile_gemini_instruction,
    compile_openai_image_instruction,
    compile_qwen_indexed_instruction,
    compiled_image_indexes,
    compiled_instruction_for_text,
    editor_prompt_record,
    prompt_image_indexes,
    reference_subject,
)
from image_correction.references import ReferenceRole

EDITORS = ("qwen_angle", "picture_n", "flux", "gemini")
REPAIR_TEXT = "The person wears the approved accessories."
PROTECT_TEXT = "Identity remains recognizable."
PRESERVE_TEXT = "Preserve the face and background."
REGION_TEXT = "Only the visible accessory area."
CHANGE_TEXT = "Regenerate only the accessories."
# A reference's descriptive role text must never reach the editor (no restated appearance).
APPEARANCE = "A shiny red metallic emblem with gold trim."


def _png(index: int, size: tuple[int, int] = (4, 3), mode: str = "RGB") -> bytes:
    color: int | tuple[int, int, int] = (
        index % 256 if mode == "L" else (index % 256, (index * 7) % 256, 200)
    )
    with io.BytesIO() as output:
        Image.new(mode, size, color).save(output, format="PNG")
        return output.getvalue()


def _payload(image_id: str, role: ImageRole, data: bytes) -> ImagePayload:
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def _mask_png(coverage: str, size: tuple[int, int] = (4, 3)) -> bytes:
    mask = Image.new("L", size, color=0 if coverage == "empty" else 255)
    if coverage == "partial":
        # Even a mask with a full-canvas bounding box can protect an interior pixel.
        mask.putpixel((1, 1), 0)
    return encode_binary_mask(mask)


SOURCE = _payload("source-image", ImageRole.SOURCE, _png(1000))
# test-only: the reference count these cases scale to (the source no longer has a ceiling).
REFERENCE_COUNT = 64
REFERENCE_IMAGES = tuple(
    _payload(f"reference-image-{index}", ImageRole.REFERENCE, _png(index))
    for index in range(REFERENCE_COUNT)
)


def _capabilities(transport: MaskTransport, references: int) -> EditorCapabilities:
    binding = CapabilityEvidenceBinding(
        evidence_id="compiler-evidence",
        report_sha256="e" * 64,
        backend_id="compiler-backend",
        model_revision="compiler-model-revision",
        runtime_revision="compiler-runtime-revision",
    )
    support = (
        ReferenceSupport.NONE
        if references == 0
        else ReferenceSupport.SINGLE
        if references == 1
        else ReferenceSupport.MULTIPLE
    )
    return EditorCapabilities(
        capability_id="compiler-capability",
        backend_id="compiler-backend",
        provider_id="compiler-provider",
        model_id="compiler-model",
        model_revision="compiler-model-revision",
        runtime_revision="compiler-runtime-revision",
        mask_transport=transport,
        reference_support=support,
        max_reference_images=references,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        reference_manifest_required=False,
        mask_execution_evidence=(
            MaskExecutionEvidence(
                binding=binding,
                convention="white pixels identify editable source pixels",
                empty_full_partial_tested=True,
                source_canvas_tested=True,
            )
            if transport is MaskTransport.NATIVE_MASK
            else None
        ),
    )


def build_request(
    subjects: Sequence[str | None] = (),
    *,
    transport: MaskTransport = MaskTransport.NONE,
    roles: Sequence[ReferenceRole] | None = None,
    allowed: Sequence[tuple[str, ...]] | None = None,
    change_instruction: str = CHANGE_TEXT,
    text_only_edit: bool = False,
    image_offset: int = 0,
    coverage: str = "partial",
) -> EditRequest:
    """Return a validated request whose references carry ``subjects`` in sent order."""

    count = len(subjects)
    references = tuple(
        EditorReferenceBinding(
            reference_id=f"reference-{index + 1}",
            image=REFERENCE_IMAGES[index + image_offset],
            role=roles[index] if roles is not None else ReferenceRole.COMPONENT_EVIDENCE,
            role_description=APPEARANCE,
            requirement_ids=("requirement-1",),
            edit_ids=("edit-1",),
            region_ids=("region-1",),
            allowed_transfers=allowed[index] if allowed is not None else ("shape",),
            do_not_transfer=("background",),
            subject=subject,
        )
        for index, subject in enumerate(subjects)
    )
    requirements = [
        RequirementBinding(
            requirement_id="requirement-1",
            text=REPAIR_TEXT,
            disposition=RequirementDisposition.REPAIR,
            mandatory=True,
        ),
        RequirementBinding(
            requirement_id="requirement-2",
            text=PROTECT_TEXT,
            disposition=RequirementDisposition.PROTECT,
            mandatory=True,
        ),
    ]
    regions = [
        RegionBinding(
            region_id="region-1",
            support_kind=RegionSupportKind.VISIBLE,
            requirement_ids=("requirement-1",),
            edit_ids=("edit-1",),
            source_sha256=SOURCE.descriptor.sha256,
            description=REGION_TEXT,
        )
    ]
    edits = [
        EditBinding(
            edit_id="edit-1",
            requirement_ids=("requirement-1",),
            region_ids=("region-1",),
            reference_ids=tuple(item.reference_id for item in references),
            preservation_ids=("preserve-1",),
            change_instruction=change_instruction,
        )
    ]
    if text_only_edit:
        # An object without a reference: its edit is text only.
        requirements.append(
            RequirementBinding(
                requirement_id="requirement-3",
                text="A vase stands on the table.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=False,
            )
        )
        regions.append(
            RegionBinding(
                region_id="region-2",
                support_kind=RegionSupportKind.PLACEMENT,
                requirement_ids=("requirement-3",),
                edit_ids=("edit-2",),
                source_sha256=SOURCE.descriptor.sha256,
                description="The empty table top.",
            )
        )
        edits.append(
            EditBinding(
                edit_id="edit-2",
                requirement_ids=("requirement-3",),
                region_ids=("region-2",),
                preservation_ids=("preserve-1",),
                change_instruction="Add a small vase on the table.",
            )
        )
    region_ids = tuple(item.region_id for item in regions)
    edit_ids = tuple(item.edit_id for item in edits)
    return EditRequest(
        request_id="request-1",
        plan_id="plan-1",
        plan_sha256="a" * 64,
        source=SOURCE,
        requirements=tuple(requirements),
        preservation=(
            PreservationBinding(preservation_id="preserve-1", text=PRESERVE_TEXT, mandatory=True),
        ),
        regions=tuple(regions),
        edits=tuple(edits),
        references=references,
        selected_mask_transport=transport,
        region_guide=(
            RegionGuideBinding(
                image=_payload("guide-image", ImageRole.REGION_GUIDE, _mask_png(coverage)),
                region_ids=region_ids,
                edit_ids=edit_ids,
            )
            if transport is MaskTransport.VISUAL_HINT
            else None
        ),
        native_mask=(
            NativeMaskBinding(
                image=_payload("mask-image", ImageRole.NATIVE_MASK, _mask_png(coverage)),
                region_ids=region_ids,
                edit_ids=edit_ids,
            )
            if transport is MaskTransport.NATIVE_MASK
            else None
        ),
        soft_mask=(
            SoftMaskBinding(
                image=_payload("soft-mask", ImageRole.SOFT_MASK, _mask_png(coverage)),
                region_ids=region_ids,
                edit_ids=edit_ids,
            )
            if transport is MaskTransport.SOFT_ALPHA_MASK
            else None
        ),
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=_capabilities(transport, max(count, 0)),
    )


def compile_for(editor: str, request: EditRequest) -> CompiledEditorInstruction:
    if editor in {"qwen_angle", "picture_n"}:
        return compile_qwen_indexed_instruction(request, reference_tag_style=editor)
    if editor == "flux":
        return compile_flux_reference_edit_instruction(request)
    if editor == "gemini":
        return compile_gemini_instruction(request)
    if editor == "openai":
        return compile_openai_image_instruction(request)
    raise AssertionError(editor)


@pytest.mark.parametrize(
    ("editor", "transport", "scope_text"),
    [
        ("flux", MaskTransport.NATIVE_MASK, "The native mask marks"),
        ("qwen_angle", MaskTransport.NATIVE_MASK, "The native mask marks"),
        ("picture_n", MaskTransport.NATIVE_MASK, "The native mask marks"),
        ("gemini", MaskTransport.VISUAL_HINT, "its light areas mark"),
        ("openai", MaskTransport.SOFT_ALPHA_MASK, "The supplied mask marks"),
    ],
)
@pytest.mark.parametrize("direct", [False, True])
@pytest.mark.parametrize("coverage", ["partial", "full", "empty", "absent"])
def test_editor_prompts_describe_only_partial_mask_coverage(
    editor: str, transport: MaskTransport, scope_text: str, direct: bool, coverage: str
) -> None:
    request = build_request(
        transport=MaskTransport.NONE if coverage == "absent" else transport, coverage=coverage
    )
    if direct:
        request = request.model_copy(update={"user_sentence": CHANGE_TEXT})
    compiled = compile_for(editor, request)
    assert (scope_text in compiled.text) is (coverage == "partial")
    if coverage != "absent":
        assert len(compiled.images) == 2
        if transport is MaskTransport.VISUAL_HINT:
            caption = compiled.images[1].caption
            assert caption is not None
            assert ("areas to change" in caption) is (coverage == "partial")
            assert named_indexes(compiled) == {1, 2}


@pytest.mark.parametrize("editor", ["flux", "qwen_angle", "picture_n"])
@pytest.mark.parametrize("coverage", ["partial", "full", "empty"])
def test_direct_mask_picture_keeps_its_role_without_overstating_coverage(
    editor: str, coverage: str
) -> None:
    request = build_request(transport=MaskTransport.VISUAL_HINT, coverage=coverage)
    compiled = compile_for(editor, request.model_copy(update={"user_sentence": CHANGE_TEXT}))
    assert ("its white region marks" in compiled.text) is (coverage == "partial")
    assert named_indexes(compiled) == {1, 2}


@pytest.mark.parametrize("coverage", ["partial", "full", "empty", "absent"])
def test_legacy_prompt_mask_text_uses_the_same_canvas_rule(coverage: str) -> None:
    transport = MaskTransport.NONE if coverage == "absent" else MaskTransport.NATIVE_MASK
    request = build_request(transport=transport, coverage=coverage)
    v06 = compile_edit_instruction(request)
    compact = compile_flux_correction_edit_instruction(request)
    assert (v06.appendix_id is EditorAppendixId.LOCAL_NATIVE_MASK_APPENDIX_V06) is (
        coverage == "partial"
    )
    assert ("Change only inside the supplied native mask" in compact.text) is (
        coverage == "partial"
    )
    guide = build_request(
        transport=MaskTransport.NONE if coverage == "absent" else MaskTransport.VISUAL_HINT,
        coverage=coverage,
    )
    assert (
        compile_edit_instruction(guide).appendix_id is EditorAppendixId.GEMINI_GUIDE_APPENDIX_V06
    ) is (coverage == "partial")


def expected_indexes(editor: str, references: int, *, guide: bool = False) -> set[int]:
    total = 1 + references + int(guide)
    if editor in {"qwen_angle", "picture_n"} and references == 0:
        return set()
    if editor == "gemini" and total == 1:
        return set()
    return set(range(1, total + 1))


def named_indexes(compiled: CompiledEditorInstruction) -> set[int]:
    """Return the positions named by the text and every Gemini caption."""

    found = set(compiled_image_indexes(compiled.text))
    for entry in compiled.images:
        if entry.caption is not None:
            found.update(prompt_image_indexes(entry.caption))
    return found


def identifiers(request: EditRequest) -> list[str]:
    values = [request.request_id, request.plan_id, request.source.descriptor.image_id]
    values.extend(item.requirement_id for item in request.requirements)
    values.extend(item.preservation_id for item in request.preservation)
    values.extend(item.region_id for item in request.regions)
    values.extend(item.edit_id for item in request.edits)
    values.extend(item.reference_id for item in request.references)
    values.extend(item.image.descriptor.image_id for item in request.references)
    return values


def rendered_text(compiled: CompiledEditorInstruction) -> str:
    captions = [entry.caption for entry in compiled.images if entry.caption is not None]
    return "\n".join([*captions, compiled.text])


SUBJECT_SETS = {
    0: (),
    1: ("hat",),
    2: ("hat", "scarf"),
    5: ("hat", "scarf", "belt", "glove", "boot"),
}


@pytest.mark.parametrize("editor", EDITORS)
@pytest.mark.parametrize("count", sorted(SUBJECT_SETS))
def test_each_editor_names_exactly_the_sent_positions(editor: str, count: int) -> None:
    request = build_request(SUBJECT_SETS[count])

    compiled = compile_for(editor, request)

    assert named_indexes(compiled) == expected_indexes(editor, count)
    text = rendered_text(compiled)
    for identifier in identifiers(request):
        assert identifier not in text
    assert "shiny" not in text and APPEARANCE not in text
    assert compiled.text.count("Keep these") == 1
    for required in (REPAIR_TEXT, PROTECT_TEXT, PRESERVE_TEXT, REGION_TEXT, CHANGE_TEXT):
        assert required in compiled.text
    for position, subject in enumerate(SUBJECT_SETS[count], start=2):
        assert f" shows the {subject}." in compiled.text
        assert subject in compiled.text
        assert compiled.images[position - 1].descriptor == REFERENCE_IMAGES[position - 2].descriptor
    # Byte-identical input gives byte-identical output, also after a serialization round trip.
    again = compile_for(editor, EditRequest.model_validate(request.model_dump(mode="python")))
    assert again == compiled
    assert compiled.sha256 == hashlib.sha256(compiled.text.encode("utf-8")).hexdigest()
    assert compiled.utf8_bytes == len(compiled.text.encode("utf-8"))


def test_qwen_tag_styles_name_the_canvas_and_each_reference() -> None:
    request = build_request(("hat", "scarf"), allowed=(("crown shape",), ("stripe pattern",)))

    angle = compile_qwen_indexed_instruction(request, reference_tag_style="qwen_angle")
    picture = compile_qwen_indexed_instruction(request, reference_tag_style="picture_n")

    assert angle.text == "\n".join(
        [
            "Edit <image1>. It is the canvas; change only what is listed.",
            "<image2> shows the hat. Use it for the component it shows; take only its crown shape.",
            "<image3> shows the scarf. Use it for the component it shows; take only its "
            "stripe pattern.",
            "Render each taken feature in <image1>'s viewpoint, lighting and occlusion. All "
            "other content, including the background, faces, pose and camera angle, comes "
            "from <image1>.",
            "Required outcomes:",
            f"- {REPAIR_TEXT}",
            "Changes:",
            f"1. {CHANGE_TEXT} For: {REPAIR_TEXT} Area: {REGION_TEXT} Use the hat from "
            "<image2> and the scarf from <image3>.",
            "Keep these unchanged in <image1>:",
            f"- {PROTECT_TEXT}",
            f"- {PRESERVE_TEXT}",
            "- the camera view, the composition and all other content.",
            "Return one edited image showing the full scene of <image1>.",
        ]
    )
    assert picture.text == (
        angle.text.replace("<image1>'s", "Picture 1's")
        .replace("<image1>", "Picture 1")
        .replace("<image2>", "Picture 2")
        .replace("<image3>", "Picture 3")
    )
    assert "<image" not in picture.text and "Picture" not in angle.text
    assert angle.prompt_id == picture.prompt_id == QWEN_INDEXED_PROMPT_ID
    assert (angle.reference_tag_style, picture.reference_tag_style) == ("qwen_angle", "picture_n")
    # The tag style is part of the template identity.
    assert angle.template_sha256 != picture.template_sha256


@pytest.mark.parametrize("style", ["qwen_angle", "picture_n"])
def test_qwen_without_references_has_no_tag_and_says_the_image(style: str) -> None:
    compiled = compile_qwen_indexed_instruction(build_request(), reference_tag_style=style)

    assert compiled.text == "\n".join(
        [
            "Edit the image and change only what is listed.",
            "Required outcomes:",
            f"- {REPAIR_TEXT}",
            "Changes:",
            f"1. {CHANGE_TEXT} For: {REPAIR_TEXT} Area: {REGION_TEXT}",
            "Keep these unchanged in the image:",
            f"- {PROTECT_TEXT}",
            f"- {PRESERVE_TEXT}",
            "- the camera view, the composition and all other content.",
            "Return one edited image showing the full scene.",
        ]
    )
    assert prompt_image_indexes(compiled.text) == ()


@pytest.mark.parametrize("style", [None, "image_n", "angle", "QWEN_ANGLE"])
def test_qwen_refuses_an_unsupported_tag_style(style: str | None) -> None:
    with pytest.raises(ReferencePromptError) as caught:
        compile_qwen_indexed_instruction(build_request(("hat",)), reference_tag_style=style)
    assert caught.value.code == "reference_tag_style_invalid"


def test_flux_reference_text_is_positive_and_names_the_native_mask() -> None:
    request = build_request(
        ("hat", "scarf"),
        transport=MaskTransport.NATIVE_MASK,
        allowed=(("crown shape",), ("stripe pattern",)),
    )

    compiled = compile_flux_reference_edit_instruction(request)

    assert compiled.text == compile_flux_reference_text(request)
    assert compiled.text.splitlines()[:2] == [
        "Edit image 1. It is the canvas; change only what is listed.",
        "The native mask marks the only area that may change.",
    ]
    assert "Image 2 shows the hat." in compiled.text
    assert "Use the hat from image 2 and the scarf from image 3." in compiled.text
    assert compiled.text.endswith("Return one edited image showing the full scene of image 1.")
    for negative in ("do not", "don't", "never", "avoid", "no "):
        assert negative not in compiled.text.casefold()
    assert compiled.prompt_id == FLUX_REFERENCE_PROMPT_ID
    assert compiled.reference_tag_style is None
    # The mask is sent but never indexed: it is the last manifest entry and unnamed.
    assert [entry.label for entry in compiled.images][-1] == "NATIVE_MASK"
    assert named_indexes(compiled) == {1, 2, 3}


def test_gemini_single_image_uses_the_inpainting_template_shape_without_captions() -> None:
    compiled = compile_gemini_instruction(build_request())

    assert compiled.text == "\n".join(
        [
            "Using the provided image, change only what is listed below.",
            "Required outcomes:",
            f"- {REPAIR_TEXT}",
            "Changes:",
            f"1. {CHANGE_TEXT} For: {REPAIR_TEXT} Area: {REGION_TEXT}",
            "Keep these exactly the same:",
            f"- {PROTECT_TEXT}",
            f"- {PRESERVE_TEXT}",
            "- everything else in the image, preserving the original style, lighting, and "
            "composition.",
            "Return one edited image showing the full scene.",
        ]
    )
    assert [entry.caption for entry in compiled.images] == [None]
    assert prompt_image_indexes(compiled.text) == ()


def test_gemini_captions_and_text_name_references_and_the_guide_by_position() -> None:
    request = build_request(
        ("hat", "scarf"),
        transport=MaskTransport.VISUAL_HINT,
        allowed=(("crown shape",), ("stripe pattern",)),
    )

    compiled = compile_gemini_instruction(request)

    assert [entry.caption for entry in compiled.images] == [
        "IMAGE 1 OF 4: the image to edit.",
        "IMAGE 2 OF 4: reference for the hat.",
        "IMAGE 3 OF 4: reference for the scarf.",
        "IMAGE 4 OF 4: spatial guide for the areas to change.",
    ]
    assert [entry.label for entry in compiled.images] == [
        "SOURCE",
        "REFERENCE:reference-1",
        "REFERENCE:reference-2",
        "REGION_GUIDE",
    ]
    lines = compiled.text.splitlines()
    assert lines[0] == (
        "Using the provided images, edit image 1 and change only what is listed below."
    )
    assert lines[1] == (
        "Image 2 shows the hat. Use it for the component it shows; take only its crown shape."
    )
    assert lines[4].startswith("Image 4 is a spatial guide in image 1's coordinates")
    assert "Use the hat from image 2 and the scarf from image 3." in compiled.text
    assert "Keep these exactly the same in image 1:" in lines
    assert (
        lines[-2] == "- everything else, preserving the original style, lighting, and composition."
    )
    assert lines[-1] == "Return one edited version of image 1 showing the full scene."
    assert compiled.prompt_id == GEMINI_INDEXED_PROMPT_ID
    assert named_indexes(compiled) == {1, 2, 3, 4}


def test_gemini_guide_without_references_indexes_the_source_and_guide() -> None:
    compiled = compile_gemini_instruction(build_request(transport=MaskTransport.VISUAL_HINT))

    assert [entry.caption for entry in compiled.images] == [
        "IMAGE 1 OF 2: the image to edit.",
        "IMAGE 2 OF 2: spatial guide for the areas to change.",
    ]
    assert "shows the" not in compiled.text and "Render each" not in compiled.text
    assert named_indexes(compiled) == {1, 2}


def test_a_dropped_reference_is_never_indexed() -> None:
    # Support assembly sent hat and scarf after dropping the belt between them; the
    # positions follow the sent list, so the scarf is image 3 and image 4 never appears.
    sent = build_request(("hat", "scarf"))

    for editor in EDITORS:
        compiled = compile_for(editor, sent)
        assert "belt" not in compiled.text
        assert named_indexes(compiled) == {1, 2, 3}
        assert 4 not in named_indexes(compiled)
    flux = compile_flux_reference_edit_instruction(sent)
    assert "Image 3 shows the scarf." in flux.text


def test_partial_reference_use_keeps_a_text_only_edit_without_indexes() -> None:
    request = build_request(("hat",), text_only_edit=True)

    for editor in EDITORS:
        compiled = compile_for(editor, request)
        text_only = next(line for line in compiled.text.splitlines() if line.startswith("2. "))
        assert text_only == (
            "2. Add a small vase on the table. For: A vase stands on the table. (optional) "
            "Area (placement): The empty table top."
        )
        assert prompt_image_indexes(text_only) == ()
        assert "- A vase stands on the table. (optional)" in compiled.text
        assert named_indexes(compiled) == {1, 2}


def test_colliding_subject_nouns_get_digit_discriminators_only_on_collision() -> None:
    request = build_request(("hat", "hat", "hat", "scarf"))

    compiled = compile_flux_reference_edit_instruction(request)

    for line in (
        "Image 2 shows the hat (1).",
        "Image 3 shows the hat (2).",
        "Image 4 shows the hat (3).",
        "Image 5 shows the scarf.",
    ):
        assert line in compiled.text
    assert (
        "Use the hat (1) from image 2, the hat (2) from image 3, the hat (3) from "
        "image 4 and the scarf from image 5."
    ) in compiled.text
    unique = compile_flux_reference_edit_instruction(build_request(("hat", "scarf")))
    assert "(1)" not in unique.text and "(2)" not in unique.text


def test_a_colliding_image_word_noun_never_reads_as_an_image_index() -> None:
    request = build_request(("picture", "picture"))

    compiled = compile_flux_reference_edit_instruction(request)

    assert "Image 2 shows the picture (1)." in compiled.text
    assert named_indexes(compiled) == {1, 2, 3}


def test_a_discriminated_name_that_equals_another_subject_is_refused() -> None:
    for editor in EDITORS:
        with pytest.raises(ReferencePromptError) as caught:
            compile_for(editor, build_request(("hat", "hat", "hat (1)")))
        assert caught.value.code == "reference_discriminator_unavailable"


def test_sixty_four_references_with_one_noun_are_all_discriminated() -> None:
    request = build_request(("hat",) * REFERENCE_COUNT)

    compiled = compile_flux_reference_edit_instruction(request)

    assert named_indexes(compiled) == set(range(1, REFERENCE_COUNT + 2))
    assert "Image 2 shows the hat (1)." in compiled.text
    assert "Image 65 shows the hat (64)." in compiled.text
    gemini = compile_gemini_instruction(request)
    assert gemini.images[-1].caption == "IMAGE 65 OF 65: reference for the hat (64)."


@pytest.mark.parametrize("editor", EDITORS)
def test_a_reference_without_a_truthful_subject_is_refused(editor: str) -> None:
    with pytest.raises(ReferencePromptError) as caught:
        compile_for(editor, build_request(("hat", None)))
    assert caught.value.code == "reference_subject_missing"
    request = build_request(("hat",))
    blank = request.references[0].model_copy(update={"subject": "  "})
    with pytest.raises(ReferencePromptError) as caught:
        compile_for(editor, request.model_copy(update={"references": (blank,)}))
    assert caught.value.code == "reference_subject_missing"


@pytest.mark.parametrize("role", ["identity", ReferenceRole.VERIFICATION_ONLY, None])
@pytest.mark.parametrize("editor", EDITORS)
def test_a_reference_role_without_an_editor_phrase_is_refused(editor: str, role: Any) -> None:
    request = build_request(("hat",))
    reference = request.references[0].model_copy(update={"role": role})
    with pytest.raises(ReferencePromptError) as caught:
        compile_for(editor, request.model_copy(update={"references": (reference,)}))
    assert caught.value.code == "reference_role_unsupported"


@pytest.mark.parametrize(
    ("role", "phrase"),
    [
        (ReferenceRole.BINDING_STANDARD, "Use it as the required standard"),
        (ReferenceRole.IDENTITY_REFERENCE, "Use it for identity"),
        (ReferenceRole.COMPONENT_EVIDENCE, "Use it for the component it shows"),
        (ReferenceRole.ILLUSTRATION, "Use it as an illustration"),
        (ReferenceRole.PLACEMENT_GUIDE, "Use it for placement"),
    ],
)
def test_each_sendable_role_has_a_usage_phrase(role: ReferenceRole, phrase: str) -> None:
    compiled = compile_flux_reference_edit_instruction(build_request(("hat",), roles=(role,)))
    assert f"Image 2 shows the hat. {phrase}; take only its shape." in compiled.text


@pytest.mark.parametrize("editor", EDITORS)
def test_an_edit_naming_an_unsent_binding_is_refused(editor: str) -> None:
    request = build_request(("hat",))
    edit = request.edits[0].model_copy(update={"reference_ids": ("reference-1", "dropped")})
    with pytest.raises(ReferencePromptError) as caught:
        compile_for(editor, request.model_copy(update={"edits": (edit,)}))
    assert caught.value.code == "prompt_binding_invalid"


INDEXED_PLAN_TEXTS = (
    "Match image 3.",
    "Use <image2> for the hat.",
    "Copy the colour of Picture 2.",
    "IMAGE 2 OF 3: reference for the hat.",
)


@pytest.mark.parametrize("plan_text", INDEXED_PLAN_TEXTS)
@pytest.mark.parametrize("editor", EDITORS)
def test_plan_text_that_already_names_an_image_index_is_refused(
    editor: str, plan_text: str
) -> None:
    with pytest.raises(ReferencePromptError) as caught:
        compile_for(editor, build_request(("hat",), change_instruction=plan_text))
    assert caught.value.code == "prompt_index_token_in_plan_text"


@pytest.mark.parametrize(
    "field",
    ["requirement", "preservation", "region", "subject", "allowed_transfer"],
)
def test_every_plan_text_field_is_guarded(field: str) -> None:
    request = build_request(("hat",))
    token = "the look of Picture 2"
    if field == "requirement":
        item = request.requirements[0].model_copy(update={"text": token})
        updated = request.model_copy(update={"requirements": (item, *request.requirements[1:])})
    elif field == "preservation":
        item = request.preservation[0].model_copy(update={"text": token})
        updated = request.model_copy(update={"preservation": (item,)})
    elif field == "region":
        item = request.regions[0].model_copy(update={"description": token})
        updated = request.model_copy(update={"regions": (item,)})
    else:
        key, value = ("subject", token) if field == "subject" else ("allowed_transfers", (token,))
        reference = request.references[0].model_copy(update={key: value})
        updated = request.model_copy(update={"references": (reference,)})
    for editor in EDITORS:
        with pytest.raises(ReferencePromptError) as caught:
            compile_for(editor, updated)
        assert caught.value.code == "prompt_index_token_in_plan_text"


@pytest.mark.parametrize(
    "plan_text",
    [
        "Keep the image sharp.",
        "Make 3 pictures on the wall.",
        "A picturesque 2 metre fence.",
        "The imagery 2 pattern.",
        "Referenced 3 times.",
        "See reference 1 for the hat.",
        "Use < IMAGE 2 > for the hat.",
        "Style like img 4.",
        "As shown in images 2.",
        "Use image #2.",
        "Use image2 here.",
        "Copy \uff49\uff4d\uff41\uff47\uff45\u3000\uff12 exactly.",
        "Copy im\u200bage 2 exactly.",
        "Copy image \u0662 exactly.",
        "Copy IMAGE 12345678901 exactly.",
    ],
)
def test_plan_text_without_an_index_token_is_accepted(plan_text: str) -> None:
    for editor in EDITORS:
        compiled = compile_for(editor, build_request(("hat",), change_instruction=plan_text))
        assert plan_text in compiled.text
        assert named_indexes(compiled) == {1, 2}


def test_projection_specific_transports_are_refused() -> None:
    guided = build_request(("hat",), transport=MaskTransport.VISUAL_HINT)
    for editor in ("qwen_angle", "picture_n", "flux"):
        with pytest.raises(ReferencePromptError) as caught:
            compile_for(editor, guided)
        assert caught.value.code == "prompt_mask_transport_unsupported"
    masked = build_request(("hat",), transport=MaskTransport.NATIVE_MASK)
    with pytest.raises(ReferencePromptError) as caught:
        compile_gemini_instruction(masked)
    assert caught.value.code == "prompt_mask_transport_unsupported"
    disagreeing = build_request(("hat",)).model_copy(update={"region_guide": guided.region_guide})
    with pytest.raises(ReferencePromptError) as caught:
        compile_gemini_instruction(disagreeing)
    assert caught.value.code == "prompt_mask_transport_unsupported"


def test_compiled_instruction_for_text_refuses_unknown_ids_and_bad_sizes() -> None:
    request = build_request()
    with pytest.raises(ReferencePromptError) as caught:
        compiled_instruction_for_text(
            request, prompt_id="UNKNOWN_V1", text="Edit.", template_source="t"
        )
    assert caught.value.code == "prompt_projection_unknown"
    for text in ("   ", "x" * 262_145):
        with pytest.raises(ReferencePromptError) as caught:
            compiled_instruction_for_text(
                request, prompt_id=FLUX_REFERENCE_PROMPT_ID, text=text, template_source="t"
            )
        assert caught.value.code == "prompt_too_large"
    largest = compiled_instruction_for_text(
        request, prompt_id=FLUX_REFERENCE_PROMPT_ID, text="x" * 262_144, template_source="t"
    )
    assert largest.utf8_bytes == 262_144


def test_editor_prompt_record_binds_text_style_and_ordered_image_hashes() -> None:
    request = build_request(("hat", "scarf"), transport=MaskTransport.NATIVE_MASK)
    flux = compile_flux_reference_edit_instruction(request)

    record = editor_prompt_record(flux)

    assert record == {
        "prompt_id": FLUX_REFERENCE_PROMPT_ID,
        "text": flux.text,
        "sha256": flux.sha256,
        "reference_tag_style": None,
        "images": [
            {
                "index": 1,
                "role": "source",
                "sha256": SOURCE.descriptor.sha256,
                "caption": None,
            },
            {
                "index": 2,
                "role": "reference",
                "sha256": REFERENCE_IMAGES[0].descriptor.sha256,
                "caption": None,
            },
            {
                "index": 3,
                "role": "reference",
                "sha256": REFERENCE_IMAGES[1].descriptor.sha256,
                "caption": None,
            },
        ],
    }
    qwen = compile_qwen_indexed_instruction(
        build_request(("hat",)), reference_tag_style="picture_n"
    )
    qwen_record = editor_prompt_record(qwen)
    assert qwen_record is not None and qwen_record["reference_tag_style"] == "picture_n"
    gemini = compile_gemini_instruction(
        build_request(("hat",), transport=MaskTransport.VISUAL_HINT)
    )
    gemini_record = editor_prompt_record(gemini)
    assert gemini_record is not None
    assert [item["caption"] for item in gemini_record["images"]] == [
        "IMAGE 1 OF 3: the image to edit.",
        "IMAGE 2 OF 3: reference for the hat.",
        "IMAGE 3 OF 3: spatial guide for the areas to change.",
    ]
    assert [item["role"] for item in gemini_record["images"]] == [
        "source",
        "reference",
        "region_guide",
    ]


def test_earlier_prompts_keep_their_summary_shape() -> None:
    assert editor_prompt_record(compile_edit_instruction(build_request())) is None


def test_sdxl_clip_projection_binds_its_text_and_refuses_references() -> None:
    plain = build_request(transport=MaskTransport.NATIVE_MASK)
    compiled = compile_sdxl_clip_instruction(plain)
    assert compiled.prompt_id == SDXL_CLIP_PROMPT_ID
    assert compiled.text == sdxl_native_prompt(plain)
    record = editor_prompt_record(compiled)
    assert record is not None and [item["index"] for item in record["images"]] == [1]
    with pytest.raises(ReferencePromptError) as caught:
        compile_sdxl_clip_instruction(build_request(("hat",), transport=MaskTransport.NATIVE_MASK))
    assert caught.value.code == "prompt_reference_form_unavailable"


def test_images_edit_route_dispatch_applies_the_configured_tag_style() -> None:
    request = build_request(("hat",))

    picture = compile_images_edit_instruction(
        request, projection="qwen_image_indexed_v1", reference_tag_style="picture_n"
    )
    angle = compile_images_edit_instruction(
        request, projection="qwen_image_indexed_v1", reference_tag_style="qwen_angle"
    )

    assert "Picture 2 shows the hat." in picture.text and picture.reference_tag_style == "picture_n"
    assert "<image2> shows the hat." in angle.text and angle.reference_tag_style == "qwen_angle"
    flux = compile_images_edit_instruction(
        request, projection="flux_reference_compact_v2", reference_tag_style=None
    )
    assert flux == compile_flux_reference_edit_instruction(request)
    refusals: list[tuple[str, str | None, str]] = [
        ("flux_reference_compact_v2", "qwen_angle", "reference_tag_style_invalid"),
        ("qwen_image_indexed_v1", None, "reference_tag_style_invalid"),
        ("edit_instruction_v06", None, "prompt_reference_form_unavailable"),
        ("sdxl_clip_v1", None, "prompt_reference_form_unavailable"),
        ("unknown_projection_v1", None, "prompt_projection_unknown"),
    ]
    for projection, style, code in refusals:
        with pytest.raises(ReferencePromptError) as caught:
            compile_images_edit_instruction(
                request, projection=projection, reference_tag_style=style
            )
        assert caught.value.code == code


def _requirement(identifier: str, kind: str, text: str, depends_on: Sequence[str] = ()) -> Any:
    return SimpleNamespace(
        id=identifier, kind=SimpleNamespace(value=kind), text=text, depends_on=tuple(depends_on)
    )


REQUIREMENTS = (
    _requirement("e1", "entity", "red hat"),
    _requirement("e2", "entity", "Red   hat"),
    _requirement("e3", "entity", "blue scarf"),
    _requirement("a1", "attribute", "the hat is red", depends_on=("e1",)),
    _requirement("a2", "attribute", "the scarf has stripes", depends_on=("e3",)),
    _requirement("a3", "attribute", "it is shiny"),
    _requirement("long", "entity", "x" * 257),
    _requirement("control", "entity", "bad\x07noun"),
)


@pytest.mark.parametrize(
    ("bound", "expected"),
    [
        (("e1",), "red hat"),
        (("e1", "e2"), None),
        (("a1",), "red hat"),
        (("e1", "a1"), "red hat"),
        (("e3", "a1"), "blue scarf"),
        (("e1", "e3"), None),
        (("a1", "a2"), None),
        (("a3",), None),
        (("missing",), None),
        ((), None),
        (("long",), None),
        (("control",), None),
    ],
)
def test_reference_subject_comes_only_from_one_entity_text(
    bound: tuple[str, ...], expected: str | None
) -> None:
    assert reference_subject(REQUIREMENTS, bound) == expected


def test_reference_subject_accepts_a_plain_string_kind() -> None:
    plain = SimpleNamespace(id="e1", kind="entity", text="green boot", depends_on=())
    assert reference_subject((plain,), ("e1",)) == "green boot"


NOUNS = ("hat", "Hat", "the hat", "a scarf", "scarf", "belt", "hat (1)", "glove")


# Region endings that are index words without digits: before a numbered change line
# they must not read as a token (self-review class: line-break adjacency).
REGION_ENDINGS = ("", " of the picture", " of the image", " near reference", " img")


@given(
    editor=st.sampled_from(EDITORS),
    subjects=st.lists(st.sampled_from(NOUNS), max_size=6),
    support=st.sampled_from(("none", "guide", "mask")),
    text_only_edit=st.booleans(),
    region_ending=st.sampled_from(REGION_ENDINGS),
)
def test_property_compiled_text_names_exactly_the_sent_positions(
    editor: str,
    subjects: list[str],
    support: str,
    text_only_edit: bool,
    region_ending: str,
) -> None:
    transport = {
        "none": MaskTransport.NONE,
        "guide": MaskTransport.VISUAL_HINT if editor == "gemini" else MaskTransport.NONE,
        "mask": MaskTransport.NATIVE_MASK if editor == "flux" else MaskTransport.NONE,
    }[support]
    request = build_request(subjects, transport=transport, text_only_edit=text_only_edit)
    region = request.regions[0]
    request = request.model_copy(
        update={
            "regions": (
                region.model_copy(update={"description": REGION_TEXT + region_ending}),
                *request.regions[1:],
            )
        }
    )
    try:
        compiled = compile_for(editor, request)
    except ReferencePromptError as error:
        # The only permitted refusal for valid plan text is an ambiguous discriminated name.
        assert error.code == "reference_discriminator_unavailable"
        assert "hat (1)" in subjects
        return

    guide = transport is MaskTransport.VISUAL_HINT
    assert named_indexes(compiled) == expected_indexes(editor, len(subjects), guide=guide)
    roster = [line for line in compiled.text.splitlines() if " shows the " in line]
    assert len(roster) == len(subjects)
    names = [line.split(" shows the ", 1)[1].split(". ", 1)[0].casefold() for line in roster]
    assert len(set(names)) == len(names)
    for position, line in enumerate(roster, start=2):
        assert prompt_image_indexes(line) == (position,)
    if editor == "gemini" and len(compiled.images) > 1:
        for position, entry in enumerate(compiled.images, start=1):
            assert entry.caption is not None
            assert prompt_image_indexes(entry.caption) == (position,)


_FREE_TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=12)
# Near-miss and real index-token shapes, so both outcomes are exercised.
_TOKEN_TEXT = st.builds(
    lambda before, word, separator, digits, after: f"{before}{word}{separator}{digits}{after}",
    _FREE_TEXT,
    st.sampled_from(
        (
            "image",
            "Image",
            "IMG",
            "picture",
            "Reference",
            "<image",
            "images",
            # Near misses: no word boundary, or a longer word.
            "imagery",
            "picturesque",
            "preference",
            "\uff49\uff4d\uff47",
        )
    ),
    st.sampled_from(("", " ", "#", " # ", "\u3000", "\u200b", "-")),
    st.sampled_from(("2", "12", "\uff12", "\u0662", "x", "")),
    _FREE_TEXT,
)


@pytest.mark.parametrize("editor", EDITORS)
@pytest.mark.parametrize("ending", ["the picture", "the image", "reference", "img #"])
def test_an_index_word_before_a_numbered_change_line_is_not_a_token(
    editor: str, ending: str
) -> None:
    base = build_request((), text_only_edit=True)
    region = base.regions[0].model_copy(update={"description": f"Upper half of {ending}"})
    request = base.model_copy(update={"regions": (region, *base.regions[1:])})
    compiled = compile_for(editor, request)
    # Exact reserved tags never join a prose word to the next numbered line.
    assert f"{ending}\n2. " in compiled.text
    assert 2 not in prompt_image_indexes(compiled.text)
    assert named_indexes(compiled) == expected_indexes(editor, 0, guide=False)
    assert 2 not in named_indexes(compiled)


def test_compiled_image_indexes_still_reads_every_line() -> None:
    text = "Edit <image1>.\nImage 2 shows the hat.\nUse the hat from Picture 3"
    assert compiled_image_indexes(text) == {1, 2, 3}
    assert compiled_image_indexes("of the picture\n2. Add") == frozenset()
    assert compiled_image_indexes("of the picture 2. Add") == frozenset()


@given(
    instruction=st.one_of(_FREE_TEXT, _TOKEN_TEXT).filter(lambda value: bool(value.strip())),
    editor=st.sampled_from(EDITORS),
)
def test_property_plan_text_is_refused_exactly_when_it_names_an_index(
    instruction: str, editor: str
) -> None:
    request = build_request(("hat",), change_instruction=instruction)
    try:
        compiled = compile_for(editor, request)
    except ReferencePromptError as error:
        assert error.code == "prompt_index_token_in_plan_text"
        assert prompt_image_indexes(instruction)
        return
    assert not prompt_image_indexes(instruction)
    assert instruction in compiled.text
    assert named_indexes(compiled) == {1, 2}
