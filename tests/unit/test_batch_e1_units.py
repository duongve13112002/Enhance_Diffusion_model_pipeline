"""R3 batch E1 units: reference long side (349), edit-source long side (346), canvas (352),
place label (351), variant tags (357). Pure functions and validated settings; no pipeline."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import (
    GenerationPipelineSettings,
    GenerationPlaceIdentitySettings,
    GenerationReferenceSendSettings,
    GenerationRequestImagesSettings,
    GenerationVariantSelectionSettings,
)
from image_correction.generation_pipeline import RequestImage
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.generation_request_images import (
    EDIT_SOURCE_SCHEMA,
    LABEL_PLACE_IDENTITY_UNVERIFIED,
    NEUTRAL_SUBJECT,
    USER_REFERENCE_ROLE,
    RequestImageError,
    is_user_reference,
    landmark_named,
    place_label_document,
    prepare_edit_source,
    select_canvas,
    user_reference_document,
    user_reference_records,
    user_reference_subject,
)
from image_correction.knowledge_infor_import import InforParseError, parse_variants
from image_correction.reference_downscale import (
    ReferenceDownscaleError,
    ReferenceTooLargeError,
    planned_reference_size,
)
from image_correction.references import ReferenceAsset, ReferenceRole
from image_correction.variant_selection import select_variant, tag_key
from image_correction.word_boundaries import contains_whole, fold_text, word_tokens
from tests.unit.generation_pipeline_doubles import pipeline_settings

ROOT = Path(__file__).resolve().parents[2]
MAX_PIXELS = 1_000_000
MULTIPLE = 16
ERROR = 0.05
DECODE = 50_000_000
# Built with chr() so the invisible and look-alike characters stay visible in review.
ACUTE = chr(0x0301)  # combining acute accent
ZWSP = chr(0x200B)  # zero width space
FULLWIDTH_AB = chr(0xFF21) + chr(0xFF22)


def size(width: int, height: int, **kwargs: Any) -> tuple[int, int]:
    return planned_reference_size(width, height, MAX_PIXELS, MULTIPLE, ERROR, **kwargs)


def png(width: int, height: int, mode: str = "RGB", color: Any = (10, 20, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def declared(data: bytes, media_type: str = "image/png", label: str | None = None) -> RequestImage:
    return RequestImage(hashlib.sha256(data).hexdigest(), media_type, label)


# --- 349: the reference long side ---------------------------------------------------------------


def test_a_long_side_shrinks_the_reference_and_keeps_the_ratio() -> None:
    assert size(1600, 800, long_side=800) == (800, 400)


def test_a_long_side_larger_than_the_reference_never_enlarges_it() -> None:
    assert size(640, 480, long_side=4096) == (640, 480)


def test_a_long_side_then_the_hardware_bound_still_applies() -> None:
    width, height = size(4000, 3000, long_side=2000)
    assert width * height <= MAX_PIXELS and width / height == pytest.approx(4 / 3, abs=0.05)


def test_no_long_side_and_a_reference_over_the_bound_is_refused_not_shrunk() -> None:
    with pytest.raises(ReferenceTooLargeError) as caught:
        size(4000, 2250, shrink=False)
    assert caught.value.code == "reference_too_large_for_hardware"
    assert caught.value.original == (4000, 2250) and caught.value.max_pixels == MAX_PIXELS


def test_no_long_side_keeps_a_fitting_reference_at_its_own_size_multiple() -> None:
    assert size(1008, 784, shrink=False) == (1008, 784)


def test_the_too_large_error_is_a_downscale_error() -> None:
    assert issubclass(ReferenceTooLargeError, ReferenceDownscaleError)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "800"])
def test_a_bad_long_side_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="long side"):
        size(1600, 800, long_side=bad)


def test_a_long_side_needs_shrinking_to_be_allowed() -> None:
    with pytest.raises(ValueError, match="needs shrinking"):
        size(1600, 800, long_side=800, shrink=False)


@pytest.mark.parametrize("bad", [0, 1, "yes", None])
def test_a_non_boolean_shrink_flag_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="boolean"):
        size(1600, 800, shrink=bad)


@given(
    width=st.integers(min_value=64, max_value=6000),
    height=st.integers(min_value=64, max_value=6000),
    long_side=st.integers(min_value=64, max_value=6000),
)
def test_property_a_planned_size_never_exceeds_the_original_the_bound_or_the_long_side(
    width: int, height: int, long_side: int
) -> None:
    try:
        sent = size(width, height, long_side=long_side)
    except ReferenceDownscaleError:
        return  # a refused rounding is a recorded failure, never a size
    assert sent[0] <= width and sent[1] <= height
    assert sent[0] * sent[1] <= MAX_PIXELS
    assert max(sent) <= max(long_side, MULTIPLE)
    assert abs(sent[0] * height / (sent[1] * width) - 1.0) <= ERROR


def test_the_profile_long_side_accepts_another_value() -> None:
    base = pipeline_settings().reference_send
    assert base.reference_long_side is not None
    other = GenerationReferenceSendSettings.model_validate(
        {**base.model_dump(), "reference_long_side": 640}
    )
    assert other.reference_long_side == 640


def test_an_omitted_long_side_means_none_and_leaves_the_dump_key_out() -> None:
    values = pipeline_settings().reference_send.model_dump()
    values.pop("reference_long_side")
    parsed = GenerationReferenceSendSettings.model_validate(values)
    assert parsed.reference_long_side is None
    assert "reference_long_side" not in parsed.model_dump()


@pytest.mark.parametrize("bad", [0, -4, True, 1.5, "1536", 8])
def test_a_bad_long_side_value_is_refused_in_the_profile(bad: Any) -> None:
    values = pipeline_settings().reference_send.model_dump()
    values["reference_long_side"] = bad
    with pytest.raises(ValidationError):
        GenerationReferenceSendSettings.model_validate(values)


# --- 384 / user references: records ------------------------------------------------------------


def test_a_user_reference_becomes_a_synthetic_record_that_judges_nothing() -> None:
    data = png(64, 48)
    records = user_reference_records(
        [declared(data, label="red cat")], [data], first_source_index=4, max_decode_pixels=DECODE
    )
    (record,) = records
    assert is_user_reference(record) and record.reference_role == USER_REFERENCE_ROLE
    assert (record.width, record.height, record.roster_index) == (64, 48, 4)
    assert record.requirement_ids == ("user-reference",) and record.subject == "red cat"
    assert record.blob_id == hashlib.sha256(data).hexdigest()
    assert record.allowed_transfers == () and record.attribution_duties == ()


def test_a_label_that_names_an_image_index_or_is_unsafe_falls_back_to_the_neutral_noun() -> None:
    for label in (None, "", "   ", "Image 1", "picture 2 of a dog", "a" * 300):
        assert user_reference_subject(label) == (NEUTRAL_SUBJECT, False)


def test_a_usable_label_is_nfc_and_single_spaced() -> None:
    assert user_reference_subject("red   cat") == ("red cat", True)
    assert user_reference_subject("cafe" + ACUTE) == ("caf\xe9", True)


def test_the_record_document_never_keeps_the_label_text() -> None:
    data = png(32, 32)
    item = declared(data, label="secret name")
    records = user_reference_records([item], [data], first_source_index=1, max_decode_pixels=DECODE)
    (row,) = user_reference_document([item], records)
    assert row["label_used"] is True and "secret name" not in repr(row)


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda item, data: (item, b"not an image"), "user_references_invalid"),
        (lambda item, data: (RequestImage("0" * 64, "image/png"), data), "user_references_invalid"),
        (
            lambda item, data: (RequestImage(item.sha256, "image/jpeg"), data),
            "user_reference_media_type_mismatch",
        ),
    ],
)
def test_an_undecodable_swapped_or_mistyped_user_reference_refuses_never_skips(
    mutate: Any, code: str
) -> None:
    data = png(32, 32)
    item, payload = mutate(declared(data), data)
    with pytest.raises(RequestImageError) as caught:
        user_reference_records([item], [payload], first_source_index=1, max_decode_pixels=DECODE)
    assert caught.value.code == code


def test_a_user_reference_above_the_decode_bound_refuses() -> None:
    data = png(64, 64)
    with pytest.raises(RequestImageError):
        user_reference_records(
            [declared(data)], [data], first_source_index=1, max_decode_pixels=100
        )


def test_a_declared_and_a_supplied_count_must_match() -> None:
    data = png(16, 16)
    with pytest.raises(RequestImageError):
        user_reference_records([declared(data)], [], first_source_index=1, max_decode_pixels=DECODE)


# --- 346: the edit source -----------------------------------------------------------------------


def images_block(**updates: Any) -> GenerationRequestImagesSettings:
    values: dict[str, Any] = {
        "edit_source_long_side": None,
        "reference_as_canvas": "off",
        "canvas_roles": [],
    }
    values.update(updates)
    return GenerationRequestImagesSettings.model_validate(values)


def test_no_long_side_keeps_the_source_bytes_and_hash() -> None:
    data = png(120, 80)
    source = prepare_edit_source(
        data, declared(data), images_block(), max_decode_pixels=DECODE, max_pixels=MAX_PIXELS
    )
    assert source.data == data and source.sha256 == declared(data).sha256
    assert source.document["transform"] == "none"
    assert source.document["schema"] == EDIT_SOURCE_SCHEMA


def test_an_absent_block_behaves_like_no_long_side() -> None:
    data = png(120, 80)
    source = prepare_edit_source(
        data, declared(data), None, max_decode_pixels=DECODE, max_pixels=MAX_PIXELS
    )
    assert source.data == data and source.document["long_side"] is None


def test_a_long_side_equal_to_the_source_keeps_the_bytes() -> None:
    data = png(120, 80)
    source = prepare_edit_source(
        data,
        declared(data),
        images_block(edit_source_long_side=120),
        max_decode_pixels=DECODE,
        max_pixels=MAX_PIXELS,
    )
    assert source.data == data and source.document["transform"] == "none"


@pytest.mark.parametrize(("long_side", "expected"), [(60, (60, 40)), (240, (240, 160))])
def test_a_long_side_resizes_down_or_up_and_records_both_hashes(
    long_side: int, expected: tuple[int, int]
) -> None:
    data = png(120, 80)
    source = prepare_edit_source(
        data,
        declared(data),
        images_block(edit_source_long_side=long_side),
        max_decode_pixels=DECODE,
        max_pixels=MAX_PIXELS,
    )
    with Image.open(io.BytesIO(source.data)) as opened:
        assert opened.size == expected and opened.format == "PNG"
    document = source.document
    assert document["transform"] == "resize_lanczos_png"
    assert document["original_sha256"] == declared(data).sha256
    assert document["sent_sha256"] == source.sha256 == hashlib.sha256(source.data).hexdigest()
    assert (document["sent_width"], document["sent_height"]) == expected


def test_the_resize_is_reproducible() -> None:
    data = png(120, 80)
    block = images_block(edit_source_long_side=60)
    args = {"max_decode_pixels": DECODE, "max_pixels": MAX_PIXELS}
    first = prepare_edit_source(data, declared(data), block, **args)
    second = prepare_edit_source(data, declared(data), block, **args)
    assert first.sha256 == second.sha256


def test_an_exif_rotated_source_is_resized_by_its_oriented_size() -> None:
    image = Image.new("RGB", (120, 80), (1, 2, 3))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees: the oriented source is 80 x 120
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    data = buffer.getvalue()
    source = prepare_edit_source(
        data,
        declared(data, "image/jpeg"),
        images_block(edit_source_long_side=60),
        max_decode_pixels=DECODE,
        max_pixels=MAX_PIXELS,
    )
    with Image.open(io.BytesIO(source.data)) as opened:
        assert opened.size[0] <= opened.size[1] and max(opened.size) == 60


def test_a_source_over_the_candidate_bound_is_refused_without_a_long_side() -> None:
    data = png(200, 100)
    with pytest.raises(RequestImageError) as caught:
        prepare_edit_source(
            data, declared(data), images_block(), max_decode_pixels=DECODE, max_pixels=10_000
        )
    assert caught.value.code == "edit_source_too_large"


def test_a_long_side_that_still_exceeds_the_bound_is_refused() -> None:
    data = png(200, 100)
    with pytest.raises(RequestImageError) as caught:
        prepare_edit_source(
            data,
            declared(data),
            images_block(edit_source_long_side=400),
            max_decode_pixels=DECODE,
            max_pixels=10_000,
        )
    assert caught.value.code == "edit_source_too_large"


def test_a_source_with_transparency_is_refused_when_it_would_be_resized() -> None:
    data = png(120, 80, "RGBA", (1, 2, 3, 0))
    with pytest.raises(RequestImageError) as caught:
        prepare_edit_source(
            data,
            declared(data),
            images_block(edit_source_long_side=60),
            max_decode_pixels=DECODE,
            max_pixels=MAX_PIXELS,
        )
    assert caught.value.code == "edit_source_alpha_unsupported"


def refused_source(data: bytes, item: RequestImage) -> str:
    with pytest.raises(RequestImageError) as caught:
        prepare_edit_source(
            data, item, images_block(), max_decode_pixels=DECODE, max_pixels=MAX_PIXELS
        )
    return caught.value.code


def test_a_swapped_source_is_refused() -> None:
    assert refused_source(png(40, 40), RequestImage("0" * 64, "image/png")) == "input_image_invalid"


def test_an_undecodable_source_is_refused() -> None:
    garbage = b"garbage"
    assert refused_source(garbage, declared(garbage)) == "input_image_invalid"


def test_a_mistyped_source_is_refused() -> None:
    data = png(40, 40)
    item = RequestImage(hashlib.sha256(data).hexdigest(), "image/jpeg")
    assert refused_source(data, item) == "input_image_media_type_mismatch"


# --- request_images / place_identity / variant_selection settings -------------------------------


def test_a_non_default_request_images_block_is_accepted() -> None:
    block = images_block(
        edit_source_long_side=1024,
        reference_as_canvas="on",
        canvas_roles=["placement_guide", "context_reference"],
    )
    assert block.edit_source_long_side == 1024
    assert block.canvas_roles == (ReferenceRole.PLACEMENT_GUIDE, ReferenceRole.CONTEXT_REFERENCE)


@pytest.mark.parametrize(
    "updates",
    [
        {"edit_source_long_side": 0},
        {"edit_source_long_side": True},
        {"edit_source_long_side": 1.5},
        {"edit_source_long_side": "1024"},
        {"reference_as_canvas": "auto"},
        {"reference_as_canvas": True},
        {"canvas_roles": ["not_a_role"]},
        {"canvas_roles": ["illustration", "illustration"]},
        {"reference_as_canvas": "on", "canvas_roles": []},
    ],
)
def test_a_bad_request_images_value_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        images_block(**updates)


@pytest.mark.parametrize("name", ["edit_source_long_side", "reference_as_canvas", "canvas_roles"])
def test_request_images_must_declare_every_setting(name: str) -> None:
    values: dict[str, Any] = {
        "edit_source_long_side": None,
        "reference_as_canvas": "off",
        "canvas_roles": [],
    }
    del values[name]
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationRequestImagesSettings.model_validate(values)


def place_block(**updates: Any) -> GenerationPlaceIdentitySettings:
    values: dict[str, Any] = {
        "mode": "label",
        "reference_roles": ["placement_guide"],
        "landmark_names": ["Landmark 81"],
    }
    values.update(updates)
    return GenerationPlaceIdentitySettings.model_validate(values)


@pytest.mark.parametrize(
    "updates",
    [
        {"mode": "on"},
        {"mode": "label", "reference_roles": []},
        {"reference_roles": ["placement_guide", "placement_guide"]},
        {"landmark_names": ["a", "A"]},
        {"landmark_names": ["e" + ACUTE]},
        {"landmark_names": [""]},
        {"landmark_names": ["x" * 257]},
        {"reference_roles": ["nope"]},
    ],
)
def test_a_bad_place_identity_value_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        place_block(**updates)


def test_place_identity_off_needs_no_roles_and_must_declare_everything() -> None:
    assert place_block(mode="off", reference_roles=[]).mode == "off"
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationPlaceIdentitySettings.model_validate({"mode": "off"})


def test_variant_selection_overrides_and_refusals() -> None:
    parsed = GenerationVariantSelectionSettings.model_validate(
        {"mode": "on", "tie_rule": "drop_keyword"}
    )
    assert parsed.tie_rule == "drop_keyword"
    for bad in (
        {"mode": "maybe", "tie_rule": "highest_ranked"},
        {"mode": "on", "tie_rule": "random"},
        {"mode": "on"},
        {"tie_rule": "highest_ranked"},
    ):
        with pytest.raises(ValidationError):
            GenerationVariantSelectionSettings.model_validate(bad)


def test_the_new_blocks_are_optional_and_leave_the_settings_dump_unchanged_when_absent() -> None:
    names = ("request_images", "place_identity", "variant_selection")
    declared = pipeline_settings().model_dump(mode="json")
    assert all(name in declared for name in names)  # the committed dev profile declares them
    bare = GenerationPipelineSettings.model_validate(
        {key: value for key, value in declared.items() if key not in names}
    )
    dumped = bare.model_dump(mode="json")
    for name in names:
        assert name not in dumped
    with_block = bare.model_copy(update={"request_images": images_block()})
    assert "request_images" in with_block.model_dump(mode="json")


def test_the_canvas_needs_a_correction_stage() -> None:
    values = pipeline_settings().model_dump(mode="python")
    values["request_images"] = {
        "edit_source_long_side": None,
        "reference_as_canvas": "on",
        "canvas_roles": ["placement_guide"],
    }
    assert values["correction"]["mode"] != "after_generation"
    with pytest.raises(ValidationError, match="correction"):
        GenerationPipelineSettings.model_validate(values)


# --- 352: the canvas ----------------------------------------------------------------------------


def kb_record(role: str, index: int, asset: str) -> GenerationReferenceRecord:
    data = png(32, 32, color=(index, 0, 0))
    (base,) = user_reference_records(
        [declared(data)], [data], first_source_index=index, max_decode_pixels=DECODE
    )
    return base.model_copy(
        update={"reference_role": role, "reference_asset_id": asset, "requirement_ids": ("R1",)}
    )


def test_the_canvas_is_the_first_sent_reference_of_an_allowed_role() -> None:
    records = [kb_record("illustration", 1, "a-1"), kb_record("placement_guide", 2, "a-2")]
    block = images_block(reference_as_canvas="on", canvas_roles=["placement_guide"])
    assert select_canvas(records, block) is records[1]


def test_no_canvas_when_off_when_absent_or_when_no_role_matches() -> None:
    records = [kb_record("illustration", 1, "a-1")]
    on = images_block(reference_as_canvas="on", canvas_roles=["placement_guide"])
    assert select_canvas(records, on) is None
    assert select_canvas(records, images_block()) is None
    assert select_canvas(records, None) is None


def test_a_user_reference_is_never_the_canvas() -> None:
    data = png(32, 32)
    (user,) = user_reference_records(
        [declared(data)], [data], first_source_index=1, max_decode_pixels=DECODE
    )
    on = images_block(reference_as_canvas="on", canvas_roles=["placement_guide"])
    assert select_canvas([user, kb_record("placement_guide", 2, "a-2")], on) is not user


# --- 351: the place label -----------------------------------------------------------------------


def test_a_place_reference_without_a_named_landmark_is_consistent_with_and_labelled() -> None:
    records = [kb_record("placement_guide", 1, "a-1")]
    document = place_label_document("a man on a boat in Ha Long Bay", records, place_block())
    assert document is not None
    assert document["status"] == "consistent_with"
    assert document["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED
    assert document["reference_asset_ids"] == ["a-1"]


def test_a_named_landmark_keeps_the_normal_verification() -> None:
    records = [kb_record("placement_guide", 1, "a-1")]
    spaced = place_label_document("a man in front of LANDMARK  81", records, place_block())
    assert spaced is not None and spaced["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED
    exact = place_label_document("a man in front of LANDMARK 81", records, place_block())
    assert exact is not None and exact["label"] is None and exact["landmarks_named"] == 1


def test_no_annotation_when_off_absent_or_no_place_reference() -> None:
    records = [kb_record("illustration", 1, "a-1")]
    assert place_label_document("x", records, place_block()) is None
    off = place_block(mode="off", reference_roles=[])
    assert place_label_document("x", [kb_record("placement_guide", 1, "a-1")], off) is None
    assert place_label_document("x", records, None) is None


@pytest.mark.parametrize(
    ("prompt", "names", "hits"),
    [
        ("the Tower of l\xe1t", ["l\xe1"], 0),
        ("c\xe2y l\xe1 xanh", ["l\xe1"], 1),
        ("東京タワーの前", ["東京タワー"], 1),
        ("東京タワーの前", ["京タ"], 1),
        ("e" + ACUTE + "cole", ["\xe9cole"], 1),
        ("ECOLE", ["\xe9cole"], 0),
        ("a landmarks 81", ["landmark"], 0),
        ("landmark-81", ["landmark"], 1),
    ],
)
def test_landmarks_match_whole_nfc_casefolded_words(
    prompt: str, names: list[str], hits: int
) -> None:
    assert len(landmark_named(prompt, names)) == hits


@given(st.text(max_size=40), st.text(min_size=1, max_size=8))
def test_property_a_name_between_spaces_in_the_prompt_text_is_found(prefix: str, name: str) -> None:
    folded = fold_text(name)
    if not folded or not all(character.isalnum() for character in folded):
        return
    assert contains_whole(f"{fold_text(prefix)} {folded} ", folded)


def test_word_tokens_split_unspaced_scripts_per_character() -> None:
    assert word_tokens("B\xe1nh bột-lọc 東京") == (
        "b\xe1nh",
        "bột",
        "lọc",
        "東",
        "京",
    )


# --- 357: variant selection ---------------------------------------------------------------------

LEAF = "b\xe1nh bột lọc l\xe1"
BARE = "b\xe1nh bột lọc trần"
LEAF_WORD = "l\xe1"
BARE_WORD = "trần"
BASE_PROMPT = "b\xe1nh bột lọc"


def refs(*tags: str | None) -> list[tuple[str, str | None]]:
    return [(f"r{i}", tag) for i, tag in enumerate(tags, start=1)]


def test_a_named_variant_wins_even_with_fewer_references() -> None:
    decision = select_variant(
        refs(LEAF, LEAF, LEAF, BARE, BARE),
        prompt=f"{BASE_PROMPT} {BARE_WORD}",
        denied=(),
        tie_rule="highest_ranked",
    )
    assert (decision.reason, decision.chosen) == ("named", BARE)
    assert decision.keep == {"r4", "r5"}


def test_the_variant_with_the_most_references_wins_when_none_is_named() -> None:
    decision = select_variant(
        refs(BARE, LEAF, LEAF, LEAF, BARE),
        prompt=BASE_PROMPT,
        denied=(),
        tie_rule="drop_keyword",
    )
    assert (decision.reason, decision.chosen) == ("most_references", LEAF)
    assert decision.keep == {"r2", "r3", "r4"}


def test_a_denied_variant_is_excluded_and_the_other_one_is_sent() -> None:
    decision = select_variant(
        refs(LEAF, LEAF, LEAF, BARE, BARE),
        prompt=f"{BASE_PROMPT}, kh\xf4ng {LEAF_WORD}",
        denied=(LEAF_WORD,),
        tie_rule="highest_ranked",
    )
    assert (decision.reason, decision.chosen) == ("only_remaining", BARE)
    assert decision.keep == {"r4", "r5"}


def test_a_tie_follows_the_profile_rule() -> None:
    candidates = refs(BARE, LEAF, BARE, LEAF)
    top = select_variant(candidates, prompt=BASE_PROMPT, denied=(), tie_rule="highest_ranked")
    assert (top.reason, top.chosen) == ("tie_highest_ranked", BARE)
    dropped = select_variant(candidates, prompt=BASE_PROMPT, denied=(), tie_rule="drop_keyword")
    assert dropped.reason == "tie_dropped" and dropped.keep == frozenset() and dropped.ambiguous


def test_an_unproven_negation_that_the_prompt_touches_sends_nothing() -> None:
    decision = select_variant(
        refs(LEAF, BARE),
        prompt=f"{BASE_PROMPT} {LEAF_WORD}",
        denied=None,
        tie_rule="highest_ranked",
    )
    assert decision.reason == "negation_unproven" and decision.keep == frozenset()


def test_an_unproven_negation_the_prompt_does_not_touch_is_harmless() -> None:
    decision = select_variant(
        refs(LEAF, LEAF, BARE), prompt=BASE_PROMPT, denied=None, tie_rule="highest_ranked"
    )
    assert decision.chosen == LEAF


def test_every_variant_denied_sends_nothing() -> None:
    decision = select_variant(
        refs(LEAF, BARE),
        prompt="no leaf, no bare",
        denied=(LEAF_WORD, BARE_WORD),
        tie_rule="highest_ranked",
    )
    assert decision.reason == "all_negated" and decision.keep == frozenset()


def test_one_variant_or_untagged_references_are_left_alone() -> None:
    for tags in ((LEAF, LEAF), (None, None), (None, LEAF), ()):
        decision = select_variant(refs(*tags), prompt="x", denied=(), tie_rule="drop_keyword")
        assert decision.reason == "no_variants" and len(decision.keep) == len(tags)


def test_a_negated_variant_is_excluded_even_when_it_is_the_only_tag() -> None:
    only = refs(LEAF, LEAF)
    gone = select_variant(only, prompt="x", denied=(LEAF_WORD,), tie_rule="highest_ranked")
    assert gone.reason == "all_negated" and gone.keep == frozenset() and gone.ambiguous
    # Untagged references make no claim, so they stay when the one tag goes.
    mixed = select_variant(
        refs(LEAF, None, LEAF), prompt="x", denied=(LEAF_WORD,), tie_rule="highest_ranked"
    )
    assert (mixed.reason, mixed.chosen, mixed.keep) == ("only_remaining", None, {"r2"})
    # A denial that does not touch the tag, no denial, or an unproven scope leaves it alone.
    for denied in ((BARE_WORD,), ()):
        kept = select_variant(only, prompt="x", denied=denied, tie_rule="highest_ranked")
        assert kept.reason == "no_variants" and kept.keep == {"r1", "r2"}
    unproven = select_variant(only, prompt=LEAF, denied=None, tie_rule="highest_ranked")
    assert unproven.reason == "no_variants" and unproven.keep == {"r1", "r2"}


def test_untagged_references_make_no_variant_claim_and_stay() -> None:
    decision = select_variant(
        refs(None, LEAF, BARE, BARE), prompt="x", denied=(), tie_rule="highest_ranked"
    )
    assert decision.chosen == BARE and decision.keep == {"r1", "r3", "r4"}


def test_tags_compare_on_nfc_casefolded_single_spaced_text() -> None:
    assert tag_key("B\xe1nh  Bột") == tag_key("b\xe1nh bột")
    assert tag_key("Ba" + ACUTE + "nh") == tag_key("b\xe1nh")
    decision = select_variant(
        [("r1", "B\xe1nh bột l\xe1"), ("r2", "b\xe1nh  bột l\xe1"), ("r3", BARE)],
        prompt="x",
        denied=(),
        tie_rule="drop_keyword",
    )
    assert decision.keep == {"r1", "r2"}


def test_a_word_inside_another_word_is_not_a_mention() -> None:
    decision = select_variant(
        refs(LEAF, BARE, BARE),
        prompt=f"{BASE_PROMPT} l\xe1t",
        denied=(),
        tie_rule="highest_ranked",
    )
    assert decision.reason == "most_references" and decision.chosen == BARE


TAG_WORDS = st.sampled_from([LEAF_WORD, BARE_WORD, "xanh", "đỏ", "red", "blue", "base"])
TAGS = st.lists(TAG_WORDS, min_size=1, max_size=3, unique=True).map(" ".join)


@given(
    tags=st.lists(st.one_of(st.none(), TAGS), min_size=0, max_size=8),
    prompt=st.lists(TAG_WORDS, max_size=5).map(" ".join),
    denied=st.one_of(st.none(), st.lists(TAG_WORDS, max_size=3).map(tuple)),
    tie=st.sampled_from(["highest_ranked", "drop_keyword"]),
)
def test_property_selection_is_deterministic_single_variant_and_never_returns_a_denied_one(
    tags: list[str | None], prompt: str, denied: tuple[str, ...] | None, tie: Any
) -> None:
    candidates = refs(*tags)
    first = select_variant(candidates, prompt=prompt, denied=denied, tie_rule=tie)
    assert first == select_variant(candidates, prompt=prompt, denied=denied, tie_rule=tie)
    by_id = dict(candidates)
    assert first.keep <= set(by_id)
    kept_tags = {tag_key(by_id[i]) for i in first.keep if by_id[i] is not None}
    assert len(kept_tags) <= 1  # never mixes variants
    if first.ambiguous:
        assert first.keep == frozenset() and first.chosen is None
    if first.reason != "no_variants" and denied is not None:
        denied_words = {word for text in denied for word in word_tokens(text)}
        every = [tag_key(t) for t in by_id.values() if t is not None]
        common = frozenset.intersection(*(frozenset(word_tokens(k)) for k in every))
        for key in kept_tags:
            assert not ((frozenset(word_tokens(key)) - common) & denied_words)
    if denied is not None and len({tag_key(t) for t in by_id.values() if t is not None}) == 1:
        (only,) = {tag_key(t) for t in by_id.values() if t is not None}
        denied_all = {word for text in denied for word in word_tokens(text)}
        if frozenset(word_tokens(only)) & denied_all:  # a lone negated tag is never sent
            assert not kept_tags


# --- 357: the import sidecar and the asset tag --------------------------------------------------

DESCRIPTION = (
    "B\xe1nh bột lọc l\xe1 được g\xf3i bằng l\xe1 chuối. B\xe1nh bột lọc trần kh\xf4ng c\xf3 l\xe1."
)
TAG_LEAF = "B\xe1nh bột lọc l\xe1"
TAG_BARE = "B\xe1nh bột lọc trần"
NAMES = {"a.jpg": "1" * 64, "b.jpg": "2" * 64}


def sidecar(text: str) -> bytes:
    return text.encode("utf-8")


def parsed(data: bytes) -> dict[str, str]:
    return parse_variants(data, max_bytes=4096, description=DESCRIPTION, image_names=NAMES)


def test_a_sidecar_gives_a_verbatim_tag_per_image_by_sha256() -> None:
    data = sidecar(f"a.jpg\t{TAG_LEAF}\r\nb.jpg\t{TAG_BARE}\n\n")
    assert parsed(data) == {"1" * 64: TAG_LEAF, "2" * 64: TAG_BARE}


def test_a_bom_and_a_decomposed_tag_are_normalized() -> None:
    decomposed = "Ba" + ACUTE + "nh bột lọc l\xe1"
    assert parsed(b"\xef\xbb\xbf" + sidecar(f"a.jpg\t{decomposed}\n")) == {"1" * 64: TAG_LEAF}


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (f"a.jpg {TAG_LEAF}", "variants_line_malformed"),
        ("a.jpg\tB\xe1nh\tbột", "variants_line_malformed"),
        (f"c.jpg\t{TAG_LEAF}", "variants_unknown_image"),
        (f"a.jpg\t{TAG_LEAF}\na.jpg\t{TAG_BARE}", "variants_duplicate_image"),
        (f"a.jpg\t{TAG_LEAF.upper()}", "variants_tag_not_in_description"),
        ("a.jpg\tB\xe1nh  bột", "variants_tag_not_in_description"),
        ("a.jpg\t", "variants_tag_not_in_description"),
        (f"a.jpg\tB\xe1nh{ZWSP} bột", "control_character"),
        ("a.jpg\tB\xe1nh bột\x00", "control_character"),
    ],
)
def test_a_bad_sidecar_line_refuses_the_folder(text: str, code: str) -> None:
    with pytest.raises(InforParseError) as caught:
        parsed(sidecar(text))
    assert caught.value.code == code


def test_a_sidecar_over_the_byte_bound_or_not_utf8_refuses() -> None:
    with pytest.raises(InforParseError) as caught:
        parse_variants(b"a" * 10, max_bytes=5, description=DESCRIPTION, image_names=NAMES)
    assert caught.value.code == "variants_too_large"
    with pytest.raises(InforParseError) as caught:
        parse_variants(b"\xff\xfe", max_bytes=50, description=DESCRIPTION, image_names=NAMES)
    assert caught.value.code == "variants_encoding"


def asset(**updates: Any) -> ReferenceAsset:
    values: dict[str, Any] = {
        "asset_id": "asset-1",
        "version_id": "asset-1-v1",
        "sha256": "a" * 64,
        "content_type": "image/png",
        "roles": (ReferenceRole.ILLUSTRATION,),
        "rights_policy_id": "rights-1",
    }
    values.update(updates)
    return ReferenceAsset.model_validate(values)


def test_an_asset_without_a_tag_keeps_its_serialized_form() -> None:
    assert "variant_tag" not in asset().model_dump(mode="json")
    assert asset(variant_tag=LEAF_WORD).model_dump(mode="json")["variant_tag"] == LEAF_WORD


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " " + LEAF_WORD,
        LEAF_WORD + " ",
        LEAF_WORD + "  xanh",
        LEAF_WORD + ZWSP,
        LEAF_WORD + "\n",
        FULLWIDTH_AB,
        "e" + ACUTE,
        "x" * 129,
        5,
    ],
)
def test_a_bad_variant_tag_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        asset(variant_tag=bad)


@pytest.mark.parametrize(
    ("profile", "long_side"),
    [
        ("configs/dev.yaml", 1536),
        ("configs/evaluation/r3-gen-8gb.example.yaml", 1536),
        ("configs/evaluation/r3-gen-8gb-correction.example.yaml", 1536),
        ("configs/linux-h200.yaml", 2048),
    ],
)
def test_committed_profiles_declare_the_decision_349_long_side(
    profile: str, long_side: int
) -> None:
    """Experiment profiles shrink to a named long side (decision 349); the code default is None."""

    raw = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    block = raw["generation_pipeline"]["reference_send"]
    assert block["reference_long_side"] == long_side
    parsed = GenerationReferenceSendSettings.model_validate(block)
    assert parsed.reference_long_side == long_side


FULL_GENERATION_PROFILES = [
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/qwen-image-2-1.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
]


@pytest.mark.parametrize("profile", FULL_GENERATION_PROFILES)
def test_committed_profiles_declare_the_e1_blocks_off(profile: str) -> None:
    """Rule 315: each full generation profile carries today's value of every E1 setting."""

    block = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))["generation_pipeline"]
    images = GenerationRequestImagesSettings.model_validate(block["request_images"])
    place = GenerationPlaceIdentitySettings.model_validate(block["place_identity"])
    variants = GenerationVariantSelectionSettings.model_validate(block["variant_selection"])
    assert (images.edit_source_long_side, images.reference_as_canvas, images.canvas_roles) == (
        None,
        "off",
        (),
    )
    assert (place.mode, place.reference_roles, place.landmark_names) == ("off", (), ())
    assert (variants.mode, variants.tie_rule) == ("off", "highest_ranked")
