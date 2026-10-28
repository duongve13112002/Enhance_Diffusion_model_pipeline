"""R3 batch E1b units: landmark negation, the concept-kind signal, the editor route's reference
long side (decision 349) and the additive digests of every new optional field.

Fail-closed invariants: a landmark inside a text the prompt denies (or under an unproven
negative scope) is never "named"; a new optional field left unset serializes as before, so no
stored digest moves; a route without a chosen long side refuses an over-bound reference instead
of shrinking it on its own.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import GenerationPlaceIdentitySettings, RuntimeSettings
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.generation_request_images import (
    LABEL_PLACE_IDENTITY_UNVERIFIED,
    landmark_mentioned,
    landmark_named,
    place_label_document,
)
from image_correction.reference_downscale import (
    ReferenceCap,
    ReferenceTooLargeError,
    SentReferenceRecord,
    cap_reference,
    cap_request_references,
    planned_reference_size,
)
from image_correction.references import ConceptKind, ReferenceAsset, ReferenceRole
from tests.unit.test_reference_downscale import (
    _png,
    _reference_replay,
    _reference_request,
)
from tests.unit.test_wp12_b2c_settings import R1_PRIVATE, VLLM_OMNI, _binding, _raw

PLACE_ROLE = ReferenceRole.PLACEMENT_GUIDE
NAMES = ("Landmark 81", "Bitexco")


def settings(**changes: Any) -> GenerationPlaceIdentitySettings:
    values: dict[str, Any] = {
        "mode": "label",
        "reference_roles": (PLACE_ROLE,),
        "landmark_names": NAMES,
    }
    values.update(changes)
    return GenerationPlaceIdentitySettings.model_validate(values)


def record(
    asset: str = "place-1", role: str = "placement_guide", kind: str | None = None
) -> GenerationReferenceRecord:
    return GenerationReferenceRecord.model_validate(
        {
            "roster_index": 1,
            "reference_asset_id": asset,
            "reference_version_id": f"{asset}-v1",
            "blob_id": "a" * 64,
            "media_type": "image/png",
            "width": 8,
            "height": 8,
            "byte_size": 10,
            "record_id": f"record-{asset}",
            "keyword_ids": ["k1"],
            "requirement_ids": ["q1"],
            "subject": "a place",
            "reference_role": role,
            "binding_strength": "should_guide",
            "allowed_transfers": ["geometry"],
            "fusion": 0.9,
            "raw_cosine": 0.9,
            "rights_policy_id": "rights-1",
            "rights_version_id": "rights-1-v1",
            "rights_payload_sha256": "b" * 64,
            "license_id": None,
            "rights_holder": None,
            "attribution_duties": [],
            **({} if kind is None else {"concept_kind": kind}),
        }
    )


# --- landmark negation (E1b item 5) --------------------------------------------------------------


@pytest.mark.parametrize(
    ("prompt", "denied", "named"),
    [
        ("người ở Vịnh Hạ Long, không có Landmark 81", ["Landmark 81"], ()),
        ("Landmark 81 lúc hoàng hôn, không có mưa", ["mưa"], ("Landmark 81",)),
        ("Landmark 81 and Bitexco, no Bitexco", ["Bitexco"], ("Landmark 81",)),
        ("LANDMARK 81 at dusk", [], ("Landmark 81",)),
        # Word-bounded on both sides: a longer word that merely contains the name is no mention.
        ("the landmark 811 tower", [], ()),
        # A denied text that holds only a part of the name does not deny the name.
        ("Landmark 81 view, not 81 floors", ["81 floors"], ("Landmark 81",)),
    ],
)
def test_a_landmark_inside_a_denied_text_is_not_named(
    prompt: str, denied: list[str], named: tuple[str, ...]
) -> None:
    assert landmark_named(prompt, NAMES, denied) == named


def test_an_unproven_negative_scope_names_no_landmark() -> None:
    assert landmark_mentioned("Landmark 81 at dusk", NAMES) == ("Landmark 81",)
    assert landmark_named("Landmark 81 at dusk", NAMES, None) == ()


def test_the_denied_match_is_script_aware() -> None:
    names = ("東京タワー",)
    assert landmark_named("東京タワーの夜景", names, ["雨"]) == names
    assert landmark_named("東京タワーなし、夜景", names, ["東京タワー"]) == ()


_WORDS = st.text(alphabet=st.sampled_from("abc xyz8"), min_size=1, max_size=12).map(str.strip)


@given(
    prompt=st.text(alphabet=st.sampled_from("abc xyz8"), max_size=40),
    names=st.lists(_WORDS.filter(bool), max_size=3, unique=True),
    denied=st.lists(st.text(alphabet=st.sampled_from("abc xyz8"), max_size=20), max_size=3),
)
def test_property_denial_only_ever_removes_a_name(
    prompt: str, names: list[str], denied: list[str]
) -> None:
    mentioned = landmark_mentioned(prompt, names)
    named = landmark_named(prompt, names, denied)
    assert set(named) <= set(mentioned)
    assert landmark_named(prompt, names, ()) == mentioned
    assert landmark_named(prompt, names, None) == ()
    # A longer denied list never names more.
    assert set(landmark_named(prompt, names, [*denied, prompt])) <= set(named)


def test_the_place_record_counts_a_denied_landmark_and_keeps_the_label() -> None:
    document = place_label_document(
        "ở Hạ Long, không có Landmark 81", [record()], settings(), ["Landmark 81"]
    )
    assert document is not None
    assert document["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED
    assert (document["landmarks_named"], document["landmarks_denied"]) == (0, 1)
    assert document["named_by"] is None


def test_a_named_landmark_outside_the_negative_text_removes_the_label() -> None:
    document = place_label_document(
        "Landmark 81 lúc hoàng hôn, không có mưa", [record()], settings(), ["mưa"]
    )
    assert document is not None
    assert document["label"] is None and document["named_by"] == "prompt"
    assert (document["landmarks_named"], document["landmarks_denied"]) == (1, 0)


def test_an_unproven_negative_scope_keeps_the_label() -> None:
    document = place_label_document("Landmark 81 at dusk", [record()], settings(), None)
    assert document is not None and document["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED


# --- the concept-kind signal (E1b item 4) ---------------------------------------------------------


def test_a_landmark_kind_reference_names_the_place_itself() -> None:
    config = settings(landmark_kinds=(ConceptKind.LANDMARK,), place_kinds=(ConceptKind.PLACE,))
    landmark = place_label_document("a tower", [record(kind="landmark")], config)
    assert landmark is not None
    assert landmark["label"] is None and landmark["named_by"] == "reference_kind"
    place = place_label_document("a street", [record(kind="place")], config)
    assert place is not None
    assert place["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED and place["named_by"] is None


def test_a_kind_alone_makes_a_place_reference_and_a_role_still_does() -> None:
    config = settings(reference_roles=(), place_kinds=(ConceptKind.PLACE,))
    assert place_label_document("a street", [record(role="illustration")], config) is None
    by_kind = place_label_document("a street", [record(role="illustration", kind="place")], config)
    assert by_kind is not None and by_kind["reference_asset_ids"] == ["place-1"]
    by_role = place_label_document("a street", [record()], settings())
    assert by_role is not None and by_role["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED


def test_a_reference_of_another_kind_is_no_place() -> None:
    config = settings(reference_roles=(), place_kinds=(ConceptKind.PLACE,))
    assert place_label_document("a street", [record(role="x", kind="style")], config) is None
    assert place_label_document("a street", [record(role="x")], config) is None


def test_the_kind_lists_are_optional_unique_and_left_out_of_the_dump_while_empty() -> None:
    plain = settings()
    assert plain.place_kinds == () and plain.landmark_kinds == ()
    dumped = plain.model_dump(mode="json")
    assert "place_kinds" not in dumped and "landmark_kinds" not in dumped
    with_kinds = settings(landmark_kinds=(ConceptKind.LANDMARK,))
    assert with_kinds.model_dump(mode="json")["landmark_kinds"] == ["landmark"]
    with pytest.raises(ValidationError, match="kinds must be unique"):
        settings(place_kinds=(ConceptKind.PLACE, ConceptKind.PLACE))
    with pytest.raises(ValidationError):
        settings(landmark_kinds=("not-a-kind",))
    with pytest.raises(ValidationError, match="needs reference_roles or place_kinds"):
        settings(reference_roles=())
    assert settings(reference_roles=(), place_kinds=(ConceptKind.PLACE,)).mode == "label"
    with pytest.raises(ValidationError, match="every setting explicitly"):
        GenerationPlaceIdentitySettings.model_validate({"mode": "label"})


def test_a_record_and_an_asset_without_a_kind_keep_their_serialized_form() -> None:
    assert "concept_kind" not in record().model_dump(mode="json")
    assert record(kind="landmark").model_dump(mode="json")["concept_kind"] == "landmark"
    asset = {
        "asset_id": "asset-1",
        "version_id": "asset-1-v1",
        "sha256": "c" * 64,
        "content_type": "image/png",
        "roles": ["illustration"],
        "rights_policy_id": "rights-1",
    }
    plain = ReferenceAsset.model_validate(asset)
    assert "concept_kind" not in plain.model_dump(mode="json")
    stamped = ReferenceAsset.model_validate({**asset, "concept_kind": "landmark"})
    assert stamped.model_dump(mode="json")["concept_kind"] == "landmark"
    with pytest.raises(ValidationError):
        ReferenceAsset.model_validate({**asset, "concept_kind": "building"})


# --- the editor route's reference long side (E1b item 3, decision 349) ----------------------------


def _cap(
    max_pixels: int = 1_048_576, *, long_side: int | None = None, shrink: bool = True
) -> ReferenceCap:
    return ReferenceCap(
        max_pixels=max_pixels,
        size_multiple=16,
        max_decode_pixels=1 << 26,
        max_aspect_error=0.02,
        size_policy="one_size",
        long_side=long_side,
        shrink=shrink,
    )


def test_the_cap_plans_with_the_same_pure_function() -> None:
    cap = _cap(long_side=512)
    request = _reference_request(_reference_replay(), _png((2_048, 1_024)), (2_048, 1_024))
    expected = planned_reference_size(2_048, 1_024, 1_048_576, 16, 0.02, long_side=512, shrink=True)
    sent, sent_record = cap_reference(request.references[0], cap)
    assert (sent_record.sent_width, sent_record.sent_height) == expected == (512, 256)
    assert sent_record.long_side == 512 and sent_record.downscaled
    assert sent_record.original_sha256 != sent_record.sent_sha256
    assert sent.image.descriptor.sha256 == sent_record.sent_sha256
    capped, (via_request,) = cap_request_references(request, cap)
    assert via_request == sent_record and capped.references[0] == sent


def test_no_long_side_refuses_an_over_bound_reference_and_only_rounds_one_that_fits() -> None:
    refusing = _cap(262_144, shrink=False)
    big = _reference_request(_reference_replay(), _png((1_024, 1_024)), (1_024, 1_024))
    with pytest.raises(ReferenceTooLargeError) as refused:
        cap_reference(big.references[0], refusing)
    assert refused.value.code == "reference_too_large_for_hardware"
    fits = _reference_request(_reference_replay(), _png((500, 400)), (500, 400))
    _sent, sent_record = cap_reference(fits.references[0], refusing)
    assert (sent_record.sent_width, sent_record.sent_height) == (496, 400)
    assert sent_record.long_side is None and "long_side" not in sent_record.model_dump(mode="json")


def test_a_long_side_never_enlarges_and_keeps_the_hardware_bound() -> None:
    request = _reference_request(_reference_replay(), _png((320, 160)), (320, 160))
    _sent, kept = cap_reference(request.references[0], _cap(long_side=4_096))
    assert (kept.sent_width, kept.sent_height) == (320, 160) and not kept.downscaled
    wide = _reference_request(_reference_replay(), _png((4_096, 2_048)), (4_096, 2_048))
    _sent, bounded = cap_reference(wide.references[0], _cap(524_288, long_side=2_048))
    assert (bounded.sent_width, bounded.sent_height) == (1_024, 512)


@pytest.mark.parametrize(
    "changes",
    [
        {"long_side": 8},
        {"long_side": 0},
        {"long_side": -1},
        {"long_side": "512"},
        {"long_side": 512, "shrink": False},
        {"shrink": "yes"},
    ],
)
def test_the_cap_refuses_an_invalid_long_side(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"long side|invalid"):
        _cap(**changes)


def test_a_sent_record_without_a_long_side_keeps_its_serialized_form() -> None:
    request = _reference_request(_reference_replay(), _png((64, 64)), (64, 64))
    _sent, plain = cap_reference(request.references[0], _cap())
    assert plain.long_side is None and "long_side" not in plain.model_dump(mode="json")
    again = SentReferenceRecord.model_validate(plain.model_dump(mode="json"))
    assert again == plain


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(payload))


@pytest.mark.parametrize(("profile", "value"), [(R1_PRIVATE, 1536), (VLLM_OMNI, 1536)])
def test_the_committed_capped_routes_state_a_long_side(profile: str, value: int) -> None:
    payload = _raw(profile)
    route = _binding(payload) if profile == R1_PRIVATE else payload["editor"]["openai_images"]
    assert route["reference_long_side"] == value
    loaded = _validate(payload)
    binding = (
        loaded.editor.openai_images_routes["flux2-klein-images-edit"]
        if profile == R1_PRIVATE
        else loaded.editor.openai_images
    )
    assert binding is not None and binding.reference_long_side == value


def test_a_route_without_the_key_keeps_its_dump_and_a_value_moves_it() -> None:
    payload = _raw(VLLM_OMNI)
    del payload["editor"]["openai_images"]["reference_long_side"]
    without = _validate(payload)
    binding = without.editor.openai_images
    assert binding is not None and binding.reference_long_side is None
    assert "reference_long_side" not in binding.model_dump(mode="json")
    payload["editor"]["openai_images"]["reference_long_side"] = 1024
    with_value = _validate(payload)
    assert with_value.editor.openai_images is not None
    assert with_value.editor.openai_images.model_dump(mode="json")["reference_long_side"] == 1024


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (0, "greater than or equal to 1"),
        (-5, "greater than or equal to 1"),
        ("1536", "valid"),
        (8, "reference_long_side is valid only with reference_max_pixels"),
    ],
)
def test_the_route_refuses_an_invalid_long_side(value: Any, message: str) -> None:
    payload = _raw(VLLM_OMNI)
    payload["editor"]["openai_images"]["reference_long_side"] = value
    with pytest.raises(ValidationError, match=message):
        _validate(payload)
