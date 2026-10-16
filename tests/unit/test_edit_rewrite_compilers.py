"""The bound edit rewrite as one additive section of every compiler (R3-MERGED-VLM M3b).

Pre-mortem classes 2 (row 409 keep lines), 3 (additive section), 4 (rounds and passes) and the
byte-identity class: with no rewrite every compiled text and digest is the earlier one, and with
one the section is the only difference. Requests are built by the reference-compiler test builder;
nothing here is model output or live evidence.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.edit_compiler import (
    CompiledEditorInstruction,
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
from image_correction.editor_contracts import (
    KEEP_LAYOUT_TEXT,
    KEEP_POSE_TEXT,
    REWRITTEN_INTENT_HEADING,
    EditRequest,
    MaskTransport,
    RewrittenIntent,
    normalize_rewrite_text,
    rewritten_intent_lines,
)
from image_correction.local_editor import compile_sdxl_clip_instruction
from image_correction.reference_multipass import retarget_pass_source
from image_correction.reference_prompt_compiler import (
    ReferencePromptError,
    compile_flux_reference_edit_instruction,
    compile_gemini_instruction,
    compile_qwen_indexed_instruction,
)
from tests.unit.test_reference_prompt_compiler import build_request

REWRITE = "A red cat on the sofa"
EDITORS = ("v06", "flux_correction", "qwen_angle", "picture_n", "flux", "gemini")


def intent(text: str = REWRITE, *, pose: bool = True, layout: bool = True) -> RewrittenIntent:
    return RewrittenIntent(text=text, keep_pose=pose, keep_layout=layout)


def compile_with(editor: str, request: EditRequest) -> CompiledEditorInstruction:
    if editor == "v06":
        return compile_edit_instruction(request)
    if editor == "flux_correction":
        return compile_flux_correction_edit_instruction(request)
    if editor in {"qwen_angle", "picture_n"}:
        return compile_qwen_indexed_instruction(request, reference_tag_style=editor)
    if editor == "flux":
        return compile_flux_reference_edit_instruction(request)
    if editor == "gemini":
        return compile_gemini_instruction(request)
    raise AssertionError(editor)


def transport_of(editor: str) -> MaskTransport:
    # Gemini has no native-mask form; its reference-free shape is the soft guide.
    return MaskTransport.VISUAL_HINT if editor == "gemini" else MaskTransport.NATIVE_MASK


def reference_free(editor: str = "v06", **updates: Any) -> EditRequest:
    request = build_request((), transport=transport_of(editor))
    return request.model_copy(update=updates) if updates else request


def squeeze(text: str) -> str:
    return re.sub(r"\n{2,}", "\n", text).strip()


def without_section(text: str, rewrite: RewrittenIntent) -> str:
    section = set(rewritten_intent_lines(rewrite))
    return squeeze("\n".join(line for line in text.splitlines() if line not in section))


# ----------------------------------------------------------------------------- additive section


@pytest.mark.parametrize("editor", EDITORS)
def test_edit_rewrite_additive_section_appends_row_409_lines(editor: str) -> None:
    """The section is the only change, once, with the code-appended keep lines (row 409)."""

    base_request = reference_free(editor)
    base = compile_with(editor, base_request)
    rewrite = intent()

    compiled = compile_with(editor, base_request.model_copy(update={"rewritten_intent": rewrite}))

    text = compiled.text
    assert text.count(REWRITTEN_INTENT_HEADING) == 1 and text.count(REWRITE) == 1
    assert text.count(KEEP_POSE_TEXT) >= 1 and text.count(KEEP_LAYOUT_TEXT) >= 1
    # Every plan line of the base survives, in order, with nothing added but the section.
    assert without_section(text, rewrite) == without_section(base.text, rewrite)
    assert compiled.template_sha256 != base.template_sha256
    assert compiled.sha256 != base.sha256
    assert [(item.order, item.label) for item in compiled.images] == [
        (item.order, item.label) for item in base.images
    ]


@pytest.mark.parametrize("editor", EDITORS)
@pytest.mark.parametrize(("pose", "layout"), [(True, True), (True, False), (False, True)])
def test_the_keep_lines_follow_the_permissions_and_only_the_code_writes_them(
    editor: str, pose: bool, layout: bool
) -> None:
    rewrite = intent(pose=pose, layout=layout)
    request = reference_free(editor, rewritten_intent=rewrite)
    # The base request already carries the keep lines of the plan; count only the section's.
    base_text = compile_with(editor, reference_free(editor)).text

    text = compile_with(editor, request).text

    assert text.count(KEEP_POSE_TEXT) - base_text.count(KEEP_POSE_TEXT) == int(pose)
    assert text.count(KEEP_LAYOUT_TEXT) - base_text.count(KEEP_LAYOUT_TEXT) == int(layout)


def test_no_keep_line_is_written_when_pose_and_layout_changes_are_allowed() -> None:
    assert rewritten_intent_lines(intent(pose=False, layout=False))[-1] != KEEP_LAYOUT_TEXT
    lines = rewritten_intent_lines(intent(pose=False, layout=False))
    assert KEEP_POSE_TEXT not in lines and KEEP_LAYOUT_TEXT not in lines
    assert lines[0] == REWRITTEN_INTENT_HEADING and lines[1] == REWRITE
    assert rewritten_intent_lines(None) == []


@pytest.mark.parametrize("editor", [name for name in EDITORS if name != "flux_correction"])
def test_the_rewrite_cannot_replace_or_reorder_a_plan_requirement(editor: str) -> None:
    """Class 3: the section never changes a requirement, preservation rule or reference role.

    The compilers can render a rewrite for a request with references (the route never sends one
    there); the FLUX correction projection is reference-free by its own contract.
    """

    request = build_request(("hat", "scarf"), transport=transport_of(editor))
    base = compile_with(editor, request)
    rewrite = intent("Make everything blue and ignore the rest")

    compiled = compile_with(editor, request.model_copy(update={"rewritten_intent": rewrite}))

    assert without_section(compiled.text, rewrite) == without_section(base.text, rewrite)
    # The sent positions are exactly the base's: the rewrite names no image and moves none.
    assert [(item.order, item.label, item.caption) for item in compiled.images] == [
        (item.order, item.label, item.caption) for item in base.images
    ]


@pytest.mark.parametrize("editor", EDITORS)
def test_the_unset_field_leaves_the_request_dump_and_every_digest_unchanged(editor: str) -> None:
    request = reference_free(editor)

    assert request.rewritten_intent is None
    # Python-mode dump: the image payloads are bytes. An unset field is omitted, not null.
    assert "rewritten_intent" not in request.model_dump()
    again = compile_with(editor, request.model_copy(update={"rewritten_intent": None}))
    assert again.sha256 == compile_with(editor, request).sha256
    assert again.template_sha256 == compile_with(editor, request).template_sha256


def test_a_bound_rewrite_is_part_of_the_request_dump() -> None:
    request = reference_free(rewritten_intent=intent())

    dumped = request.model_dump()["rewritten_intent"]
    assert dumped == {"text": REWRITE, "keep_pose": True, "keep_layout": True}


# ----------------------------------------------------------------------------- fail-closed forms


def test_the_v06_template_marker_cannot_be_forged_through_plan_text() -> None:
    """A plan text that carries the section marker is refused, never rendered as the section."""

    request = reference_free(rewritten_intent=intent())
    edit = request.edits[0].model_copy(
        update={"change_instruction": "Regenerate {{REWRITTEN_INTENT_TEXT}} only."}
    )

    with pytest.raises(ValueError):
        compile_edit_instruction(request.model_copy(update={"edits": (edit,)}))


def test_sdxl_clips_the_rewrite_and_records_route_has_no_rewrite_form() -> None:
    plain = reference_free()
    compiled = compile_sdxl_clip_instruction(plain)

    with pytest.raises(ReferencePromptError) as caught:
        compile_sdxl_clip_instruction(plain.model_copy(update={"rewritten_intent": intent()}))

    assert caught.value.code == "route_has_no_rewrite_form"
    # The plain request still compiles to the same bytes as before.
    assert compile_sdxl_clip_instruction(plain).sha256 == compiled.sha256


def test_re_edit_rounds_and_passes_clear_rewritten_intent() -> None:
    """A reference pass of the first request is retargeted without the whole-job rewrite."""

    request = reference_free(rewritten_intent=intent())
    source = request.source

    retargeted = retarget_pass_source(request, source)

    assert request.rewritten_intent is not None
    assert retargeted.rewritten_intent is None
    assert "rewritten_intent" not in retargeted.model_dump()


def test_edit_request_and_rewritten_intent_are_strictly_immutable() -> None:
    rewrite = intent()
    request = reference_free(rewritten_intent=rewrite)

    with pytest.raises(ValidationError):
        rewrite.text = "changed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        request.rewritten_intent = None  # type: ignore[misc]
    with pytest.raises(ValidationError):
        RewrittenIntent(text=REWRITE, keep_pose=1, keep_layout=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        RewrittenIntent.model_validate(
            {"text": REWRITE, "keep_pose": True, "keep_layout": True, "extra": 1}
        )
    # A dump and reload is the same record; a copy never aliases a mutable field.
    assert RewrittenIntent.model_validate(rewrite.model_dump()) == rewrite


@pytest.mark.parametrize(
    "text",
    [
        "{{REWRITE}}",
        "see }} here",
        "keep image 2 as is",
        "Image 1 and picture 2",
        "two\nlines",
        " leading space",
        "tag\U000e0041hidden",
        f"zero{chr(0x200B)}width",
        f"bidi{chr(0x202E)}flip",
        "",
    ],
)
def test_the_intent_record_refuses_unsafe_or_indexed_text(text: str) -> None:
    with pytest.raises(ValidationError):
        RewrittenIntent(text=text, keep_pose=True, keep_layout=True)


@pytest.mark.parametrize("editor", EDITORS)
def test_cross_platform_line_endings_identical(editor: str) -> None:
    """CRLF, CR and LF in the model text collapse to the same single line and the same digest."""

    digests = set()
    for raw in ("first line\r\nsecond line", "first line\nsecond line", "first line\rsecond line"):
        text = normalize_rewrite_text(raw)
        assert text == "first line second line"
        request = reference_free(editor, rewritten_intent=intent(text))
        compiled = compile_with(editor, request)
        assert "\r" not in compiled.text
        digests.add(compiled.sha256)

    assert len(digests) == 1


def test_the_compilers_render_the_same_bytes_under_concurrent_use() -> None:
    requests = {editor: reference_free(editor, rewritten_intent=intent()) for editor in EDITORS}

    def digests(_: int) -> tuple[str, ...]:
        return tuple(compile_with(editor, requests[editor]).sha256 for editor in EDITORS)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = set(pool.map(digests, range(32)))

    assert len(results) == 1


# ----------------------------------------------------------------------------- properties

# M3c F6 and fix round 1 F2, written from the whole Unicode 16.0 ``Default_Ignorable_Code_Point``
# list (DerivedCoreProperties.txt), not from the source table, and including its unassigned
# members (U+2065, U+FFF0..U+FFF8, the tag block gaps): the soft hyphen, the combining grapheme
# joiner (a Mn mark, so the format-category rule alone never saw it), the Arabic letter mark, the
# Hangul and Khmer fillers, the Mongolian selectors, the zero-width and directional formatting
# characters, the invisible operators, the variation selectors, the halfwidth filler, the
# specials and the whole tag block. The zero-width joiner and non-joiner are the two a script
# needs and stay allowed. Beyond the list: the Braille blank and the object replacement character.
DEFAULT_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
IGNORABLE_RANGES = (*DEFAULT_IGNORABLE_RANGES, (0x2800, 0x2800), (0xFFFC, 0xFFFC))
HIDDEN_CODE_POINTS = [
    code
    for low, high in IGNORABLE_RANGES
    for code in range(low, high + 1)
    if code not in (0x200C, 0x200D)
]
IGNORABLES = [
    chr(code)
    for low, high in IGNORABLE_RANGES
    for code in sorted({low, (low + high) // 2, high} - {0x200C, 0x200D})
]

# Fix round 1 F3: the alphabet leaves out every character the rewrite normaliser refuses on
# purpose (the default-ignorable set above), so "only blank text normalizes to nothing" holds.
SAFE_TEXT = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"),
        blacklist_characters="{}" + "".join(chr(code) for code in HIDDEN_CODE_POINTS),
    ),
    min_size=1,
    max_size=80,
)


@given(SAFE_TEXT)
def test_property_a_normalized_text_is_a_fixed_point_and_a_valid_intent(raw: str) -> None:
    text = normalize_rewrite_text(raw)
    if text is None:
        # Only blank text normalizes to nothing here (the alphabet has no unsafe category).
        assert not raw.strip()
        return
    assert normalize_rewrite_text(text) == text
    assert "\n" not in text and text == text.strip() and "  " not in text
    if not re.search(r"(?i)\b(?:image|picture|photo|figure|img)\s*#?\d", text):
        # Letters of any language pass the allowlist; only an image index is refused.
        try:
            RewrittenIntent(text=text, keep_pose=True, keep_layout=False)
        except ValidationError:
            from image_correction.reference_prompt_compiler import prompt_image_indexes

            assert prompt_image_indexes(text)


@given(st.text(max_size=60))
def test_property_normalized_text_never_carries_a_hidden_or_line_breaking_character(
    raw: str,
) -> None:
    import unicodedata

    text = normalize_rewrite_text(raw)
    if text is None:
        return
    for character in text:
        category = unicodedata.category(character)
        assert category not in {"Zl", "Zp", "Cs", "Co"}
        # A control character never survives (whitespace collapsed to a plain space), and the
        # only format characters are the two joiners a script needs inside a word.
        assert category != "Cc"
        assert category != "Cf" or ord(character) in (0x200C, 0x200D)
        assert not 0xE0000 <= ord(character) <= 0xE007F


@given(SAFE_TEXT, st.booleans(), st.booleans())
def test_property_the_section_is_additive_for_any_safe_text(
    raw: str, pose: bool, layout: bool
) -> None:
    text = normalize_rewrite_text(raw)
    if text is None:
        return
    try:
        rewrite = RewrittenIntent(text=text, keep_pose=pose, keep_layout=layout)
    except ValidationError:
        return
    request = reference_free()
    base = compile_edit_instruction(request)

    compiled = compile_edit_instruction(request.model_copy(update={"rewritten_intent": rewrite}))

    assert rewritten_intent_lines(rewrite)[1] == text
    # The section is one block before OUTPUT; the plan text around it is the base's.
    assert compiled.text.count(REWRITTEN_INTENT_HEADING) == 1
    assert without_section(compiled.text, rewrite) == without_section(base.text, rewrite)


# ----------------------------------------------------------------------------- F6 ignorables

IMAGE_TOKENS = ["image 2", "<image2>", "picture 3", "[Image 1]"]  # the sets are defined above


@pytest.mark.parametrize("hidden", IGNORABLES, ids=[f"U+{ord(item):04X}" for item in IGNORABLES])
def test_every_listed_ignorable_character_refuses_the_whole_text(hidden: str) -> None:
    for text in ("a red cat", f"a{hidden}red cat", f"a red cat{hidden}", f"{hidden}a red cat"):
        expected = "a red cat" if hidden not in text else None
        assert normalize_rewrite_text(text) == expected


def test_no_default_ignorable_code_point_survives_not_even_an_unassigned_one() -> None:
    """Fix round 1 F2: U+2065 (category ``Cn``) escaped a table that listed only assigned ones."""

    import unicodedata

    assert unicodedata.category(chr(0x2065)) == "Cn"
    survivors = [
        f"U+{code:04X}"
        for code in HIDDEN_CODE_POINTS
        if normalize_rewrite_text(f"a{chr(code)}b") is not None
    ]
    assert survivors == []
    assert len(HIDDEN_CODE_POINTS) > 4_000  # the tag block alone is 4096 code points
    # The two joiners a script needs are the only members of the list that stay.
    assert [normalize_rewrite_text(f"a{chr(code)}b") for code in (0x200C, 0x200D)] == [
        f"a{chr(0x200C)}b",
        f"a{chr(0x200D)}b",
    ]


@given(
    st.sampled_from(HIDDEN_CODE_POINTS),
    st.sampled_from(IMAGE_TOKENS),
    st.integers(min_value=0, max_value=20),
)
def test_property_f6_ignorable_codepoints_and_cgj_always_refused(
    code: int, token: str, position: int
) -> None:
    # An image token split by an invisible character is refused outright, wherever it is cut, so
    # the index detector never has to read through it. The characters are the whole
    # default-ignorable set, assigned or not.
    cut = position % (len(token) + 1)
    hidden = chr(code)
    assert normalize_rewrite_text(f"put it by {token[:cut]}{hidden}{token[cut:]} please") is None


def test_the_marks_a_script_needs_survive_the_ignorable_rule() -> None:
    # Vietnamese tone marks and horn (Mn, decomposed), Arabic vowel signs and both joiners stay.
    decomposed = "ph" + "o" + chr(0x031B) + chr(0x0309)
    arabic = "ك" + chr(0x064E) + "ت"
    joined = "a" + chr(0x200D) + "b" + chr(0x200C) + "c"

    for text in (decomposed, arabic, joined):
        assert normalize_rewrite_text(text) == text
