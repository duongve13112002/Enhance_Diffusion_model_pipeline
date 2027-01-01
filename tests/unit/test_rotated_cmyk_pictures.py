"""A rotated CMYK JPEG is sent upright as a named RGB conversion (decision 1237; R-062, R-261).

Labelled doubles only: no socket, no key, no model. The refusals of a file whose colour profile
cannot be applied run with the other refusals in ``test_rotated_picture_checks.py`` and
``test_openai_added_object_audit.py``.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from PIL import Image, ImageCms, UnidentifiedImageError

from image_correction.audit_provider_clients import (
    ClaudeAuditClient,
    GeminiAuditClient,
    OpenAIAuditClient,
    _claude_transfers,
)
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    AuditImageTransfer,
    AuditReceiptError,
    parse_audit_receipt,
)
from image_correction.audit_service import AuditExecutionError, AuditInvocation
from image_correction.claude_call_ledger import ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeImageTransferError
from image_correction.claude_client import ClaudeImage, transfer_entries
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.image_transfer import (
    IMAGE_TRANSFER_UNSUPPORTED_MODE,
    TONE_NONE,
    TONE_UPRIGHT_CMYK_TO_SRGB,
    ImageTransferError,
    SentPicture,
    encode_png,
    fit_encoded_image,
    transfer_is_proven,
)
from image_correction.secrets import SecretLoader
from image_correction.visual_verifier import VisualVerifierError
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_cloud_audit_features as cloud
from tests.unit.audit_provider_rig import cloud_invocation
from tests.unit.claude_fixtures import DummySecretLoader, client, reserve_evaluation, settings
from tests.unit.claude_fixtures import request as stage_request
from tests.unit.cmyk_jpegs import (
    BROKEN_PROFILES,
    KINDS,
    PLACED_PROFILES,
    app2_jpeg,
    cmyk_jpeg,
    cmyk_profile,
    flat_white_jpeg,
    malformed_profiles,
    unrelated_app2,
)
from tests.unit.test_cloud_audit_service import ALL_MET
from tests.unit.test_gemini_vlm_provider import SpyLoader
from tests.unit.test_observation_audit import ledger as trusted_ledger
from tests.unit.test_observation_audit import observations
from tests.unit.test_openai_added_object_audit import _lane_audit, _with_source, shown
from tests.unit.test_rotated_picture_checks import (
    TURNED,
    claude_verifier,
    displayed_size,
    photo,
    wire_images,
)
from tests.unit.test_visual_verifier import verification_request

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]
TURNS = range(2, 9)
LANES = {"claude": ClaudeAuditClient, "gemini": GeminiAuditClient, "openai": OpenAIAuditClient}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pixels(data: bytes) -> Any:
    with Image.open(io.BytesIO(data)) as opened:
        assert opened.mode == "RGB" and opened.getexif().get(274, 1) == 1
        assert "icc_profile" not in opened.info  # An untagged PNG is read as sRGB.
        return np.asarray(opened)


def unrotated_colours(kind: str) -> Any:
    """The RGB pixels of the same file without a tag, through the library and not our helper."""

    with Image.open(io.BytesIO(cmyk_jpeg(kind))) as opened:
        profile = opened.info.get("icc_profile")
        if not profile:
            return np.asarray(opened.convert("RGB"))
        return np.asarray(
            ImageCms.profileToProfile(
                opened, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        )


def claude_image(data: bytes, size: tuple[int, int]) -> ClaudeImage:
    return ClaudeImage("CANDIDATE", "candidate", "image/jpeg", *size, _sha(data), data)


def claude_send(root: Path, data: bytes, orientation: int, *, exact: bool) -> tuple[bytes, Any]:
    """The bytes one Claude form sends for the picture, and its record."""

    stage, _, _ = client(root)
    image = claude_image(data, displayed_size(orientation))
    request = stage_request(role="verification", images=(image,))
    kwargs, receipt = stage.prepare(request, exact_images=exact)
    (sent,) = wire_images(kwargs)
    (record,) = cast(list[dict[str, Any]], receipt["images"])
    return sent, record


# --- the conversion ---


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("orientation", TURNS)
def test_every_lane_sends_the_turned_colours_of_the_unrotated_picture(
    tmp_path: Path, kind: str, orientation: int
) -> None:
    data = cmyk_jpeg(kind, orientation)
    fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    sent = {
        "gemini, openai": (fitted.data, fitted.record.as_dict()),
        "claude": claude_send(tmp_path / "fit", data, orientation, exact=False),
        "claude exact": claude_send(tmp_path / "exact", data, orientation, exact=True),
    }
    expected = TURNED[orientation](unrotated_colours(kind))
    for name, (item, record) in sent.items():
        assert np.array_equal(pixels(item), expected), name
        assert record["tone_transform"] == TONE_UPRIGHT_CMYK_TO_SRGB, name
        assert record["original_sha256"] == _sha(data), name
        assert record["transfer_sha256"] == _sha(item), name
        entry = record if name == "gemini, openai" else transfer_entries([record])[0]
        assert transfer_is_proven(data, SentPicture.of(item), entry), name
    # One helper: the three forms send the very same file.
    assert len({item for item, _ in sent.values()}) == 1
    exact = sent["claude exact"][1]
    assert exact["normalization_revision"] == "named-edit-upright-srgb-v1"
    assert exact["exif_orientation"] == orientation and exact["transfer_scaled"] is False


def test_the_colours_of_each_form_are_the_right_ones() -> None:
    """Absolute colours, so a fault shared with the library's conversion is seen as well."""

    for kind in KINDS:
        fitted = fit_encoded_image(cmyk_jpeg(kind, 2), "image/jpeg", settings().image_transfer)
        shown = pixels(fitted.data)[:, ::-1].astype(int)
        full_inks = shown[8, [8, 24, 40]]  # Cyan, magenta and yellow.
        if kind == "icc":  # The test profile prints them green, blue and red.
            assert full_inks.argmax(axis=1).tolist() == [1, 2, 0]
        else:
            assert np.allclose(full_inks, 255 - 255 * np.eye(3), rtol=0, atol=2), kind
        white_and_black = shown[24, [8, 24]]
        assert np.allclose(white_and_black, [[255] * 3, [0] * 3], rtol=0, atol=2), kind


@pytest.mark.parametrize("kind", PLACED_PROFILES)
def test_a_profile_is_applied_wherever_it_stands_before_the_scan(tmp_path: Path, kind: str) -> None:
    data = cmyk_jpeg(kind, 6)
    fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    expected = TURNED[6](unrotated_colours("icc"))
    assert np.array_equal(pixels(fitted.data), expected)
    for exact in (False, True):
        sent, record = claude_send(tmp_path / str(exact), data, 6, exact=exact)
        assert sent == fitted.data
        assert record["tone_transform"] == TONE_UPRIGHT_CMYK_TO_SRGB


def test_a_flat_white_page_with_its_profile_after_the_frame_header_stays_white(
    tmp_path: Path,
) -> None:
    data = flat_white_jpeg(6)
    fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    width, height = displayed_size(6)
    assert np.array_equal(pixels(fitted.data), np.full((height, width, 3), 255))
    assert claude_send(tmp_path, data, 6, exact=False)[0] == fitted.data


@pytest.mark.parametrize("kind", KINDS)
def test_a_cmyk_picture_without_a_rotation_keeps_its_former_form(tmp_path: Path, kind: str) -> None:
    for orientation in (None, 1):
        data = cmyk_jpeg(kind, orientation)
        fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
        assert fitted.data == data and fitted.record.tone_transform == TONE_NONE
        sent, record = claude_send(tmp_path / f"e{orientation}", data, 1, exact=True)
        assert sent == data and record["tone_transform"] == TONE_NONE
        assert record["normalization_revision"] == "named-edit-exact-v1"
        assert "exif_orientation" not in record
        sent, record = claude_send(tmp_path / f"f{orientation}", data, 1, exact=False)
        with Image.open(io.BytesIO(sent)) as opened:
            assert opened.format == "PNG" and opened.mode == "RGB"
            assert np.array_equal(np.asarray(opened), unrotated_colours(kind))
        assert record["tone_transform"] == TONE_NONE
        assert transfer_is_proven(data, SentPicture.of(sent), transfer_entries([record])[0])


@pytest.mark.parametrize("kind", BROKEN_PROFILES)
def test_an_unusable_colour_profile_is_a_typed_refusal_in_every_form(
    tmp_path: Path, kind: str
) -> None:
    data = cmyk_jpeg(kind, 6)
    with pytest.raises(ImageTransferError, match="ICC profile") as fitted:
        fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    assert fitted.value.code == IMAGE_TRANSFER_UNSUPPORTED_MODE
    for exact in (False, True):
        with pytest.raises(ClaudeImageTransferError, match="ICC profile") as refused:
            claude_send(tmp_path / str(exact), data, 6, exact=exact)
        assert refused.value.code == IMAGE_TRANSFER_UNSUPPORTED_MODE


# --- the proof ---


def small_fit(data: bytes) -> Any:
    bound = settings().image_transfer.model_copy(update={"max_edge_px": 24, "min_edge_px": 1})
    return fit_encoded_image(data, "image/jpeg", bound)


@pytest.mark.parametrize("kind", ["adobe", "icc"])
def test_a_scaled_conversion_is_proven_at_its_sent_size_only(kind: str) -> None:
    data = cmyk_jpeg(kind, 6)
    fitted = small_fit(data)
    record = fitted.record.as_dict()
    sent = SentPicture.of(fitted.data)
    assert fitted.record.scaled and pixels(fitted.data).shape == (24, 16, 3)
    assert transfer_is_proven(data, sent, record)
    width = record["transfer_width"]
    for forged in (width - 1, width + 1, 0, -1, 10**9, str(width), None, True):
        assert not transfer_is_proven(data, sent, record | {"transfer_width": forged}), forged
    # Both records are true, but each belongs to another sent picture.
    whole = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    assert not transfer_is_proven(data, SentPicture.of(whole.data), record)
    assert not transfer_is_proven(data, sent, whole.record.as_dict())


@pytest.mark.parametrize("field", range(10))
def test_every_field_of_the_record_is_bound(field: int) -> None:
    for data, media_type in ((cmyk_jpeg("icc", 6), "image/jpeg"), (photo(6), "image/png")):
        fitted = fit_encoded_image(data, media_type, settings().image_transfer)
        record, sent = fitted.record.as_dict(), SentPicture.of(fitted.data)
        assert len(record) == 10 and transfer_is_proven(data, sent, record)
        name, value = list(record.items())[field]
        wrong = value + "0" if isinstance(value, str) else int(value) + 1
        for forged in (wrong, None, float(value) if isinstance(value, int) else value.encode()):
            assert not transfer_is_proven(data, sent, record | {name: forged}), name
        del record[name]
        assert not transfer_is_proven(data, sent, record), name


def other_conversion(data: bytes, orientation: int) -> bytes:
    """A labelled wrong derivative: upright RGB, but the embedded profile was ignored."""

    with Image.open(io.BytesIO(data)) as opened, opened.convert("RGB") as rgb:
        turned = TURNED[orientation](np.asarray(rgb))
    with Image.fromarray(np.ascontiguousarray(turned), "RGB") as picture:
        return encode_png(picture)


Forgery = Callable[[bytes], dict[str, Any]]
FORGERIES: dict[str, Forgery] = {
    "swapped-original": lambda data: {"original_sha256": _sha(cmyk_jpeg("adobe", 6))},
    "swapped-derivative": lambda data: {
        "transfer_sha256": small_fit(cmyk_jpeg("icc", 8)).record.transfer_sha256
    },
    "stripped-name": lambda data: {"tone_transform": TONE_NONE},
    "missing-name": lambda data: {"tone_transform": None},
    "other-version": lambda data: {"tone_transform": "upright_cmyk_to_srgb_v0"},
    "other-conversion": lambda data: {"transfer_sha256": _sha(other_conversion(data, 6))},
    "original-sent": lambda data: {"transfer_sha256": _sha(data)},
}


@pytest.mark.parametrize("forgery", FORGERIES)
def test_the_proof_accepts_exactly_the_named_conversion(forgery: str) -> None:
    data = cmyk_jpeg("icc", 6)
    fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    record = fitted.record.as_dict()
    sent = SentPicture.of(fitted.data)
    assert transfer_is_proven(data, sent, record)
    assert not transfer_is_proven(data, sent, record | FORGERIES[forgery](data))


def test_a_wrong_conversion_is_refused_although_the_record_describes_what_was_sent() -> None:
    data = cmyk_jpeg("icc", 6)
    record = fit_encoded_image(data, "image/jpeg", settings().image_transfer).record
    wrong = SentPicture.of(other_conversion(data, 6))
    honest = replace(record, transfer_sha256=wrong.sha256, transfer_bytes=wrong.byte_count)
    assert (wrong.width, wrong.height) == (record.transfer_width, record.transfer_height)
    assert not transfer_is_proven(data, wrong, honest.as_dict())


def test_the_proof_of_one_picture_proves_no_other() -> None:
    data = cmyk_jpeg("adobe", 6)
    fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    record, sent = fitted.record.as_dict(), SentPicture.of(fitted.data)
    # Same pixels, other file: the tag, the marker or one trailing byte makes another original.
    for other in (cmyk_jpeg("adobe", 8), cmyk_jpeg("no-adobe-marker", 6), data + b"\x00"):
        assert not transfer_is_proven(other, sent, record)
    assert not transfer_is_proven(b"not a picture", sent, record)
    unreadable = SentPicture.of(b"not a picture")
    assert (unreadable.width, unreadable.height) == (0, 0)
    assert not transfer_is_proven(data, unreadable, record)


@pytest.mark.parametrize(
    ("original", "media_type"),
    [
        pytest.param(photo(6), "image/png", id="rotated-rgb"),
        pytest.param(photo(1), "image/png", id="upright-rgb"),
        pytest.param(cmyk_jpeg("adobe"), "image/jpeg", id="untagged-cmyk"),
        pytest.param(cmyk_jpeg("icc", 1), "image/jpeg", id="upright-cmyk-with-profile"),
    ],
)
def test_no_other_picture_may_name_the_conversion(original: bytes, media_type: str) -> None:
    fitted = fit_encoded_image(original, media_type, settings().image_transfer)
    record, sent = fitted.record.as_dict(), SentPicture.of(fitted.data)
    assert transfer_is_proven(original, sent, record)
    assert not transfer_is_proven(
        original, sent, record | {"tone_transform": TONE_UPRIGHT_CMYK_TO_SRGB}
    )


@pytest.mark.parametrize("orientation", [1, 6])
def test_an_honest_record_of_a_16_bit_picture_is_proven_on_every_lane(
    tmp_path: Path, orientation: int
) -> None:
    """The proof covers every audited picture, so it must name the tone as each lane does."""

    exif = Image.Exif()
    exif[274] = orientation
    with Image.open(io.BytesIO(photo(1))) as opened:
        grey = np.asarray(opened.convert("L")).astype(np.uint16) * 257
    with Image.fromarray(grey) as picture, io.BytesIO() as output:
        picture.save(output, format="PNG", exif=exif)
        data = output.getvalue()
    size = displayed_size(orientation)
    fitted = fit_encoded_image(data, "image/png", settings().image_transfer)
    stage, _, _ = client(tmp_path)
    image = ClaudeImage("CANDIDATE", "candidate", "image/png", *size, _sha(data), data)
    kwargs, receipt = stage.prepare(stage_request(role="audit", images=(image,)))
    (sent,) = wire_images(kwargs)
    (record,) = transfer_entries(cast(list[dict[str, Any]], receipt["images"]))
    assert record["tone_transform"] == "rescale_16_to_8"
    assert transfer_is_proven(data, SentPicture.of(sent), record)
    assert transfer_is_proven(data, SentPicture.of(fitted.data), fitted.record.as_dict())
    assert not transfer_is_proven(
        data, SentPicture.of(sent), record | {"tone_transform": TONE_NONE}
    )


@pytest.mark.parametrize("exact", [False, True])
def test_a_recorded_claude_call_replays_only_its_own_conversion(
    tmp_path: Path, exact: bool
) -> None:
    data = cmyk_jpeg("icc", 6)
    _, ledger, _ = client(tmp_path)
    _, record = claude_send(tmp_path, data, 6, exact=exact)
    reservation = reserve_evaluation(ledger, "test-call", "verification")
    ledger.dispatch(reservation)
    ledger.settle(reservation, "succeeded", {"images": [record]})
    ledger.settle(reservation, "succeeded", {"images": [record]})
    for name, forgery in FORGERIES.items():
        with pytest.raises(ClaudeLedgerError):
            ledger.settle(reservation, "succeeded", {"images": [record | forgery(data)]})
            pytest.fail(name)


# --- the audit ---


def cmyk_invocation(root: Path, kind: str, orientation: int) -> AuditInvocation:
    invoked = replace(
        cloud_invocation(root), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    return _with_source(invoked, cmyk_jpeg(kind, orientation), displayed_size(orientation))


@pytest.mark.parametrize("provider", LANES)
@pytest.mark.parametrize("kind", ["adobe", "icc"])
def test_the_audit_receipt_names_and_binds_the_conversion(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, kind: str
) -> None:
    invoked = cmyk_invocation(project_tmp, kind, 6)
    replies = [json.dumps(observations(*ALL_MET))]
    audit = _lane_audit(provider, project_tmp, replies, invoked, monkeypatch)
    execution = audit.service.audit(invoked)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    (record,) = [item for call in receipt.calls for item in call.image_transfers or ()]
    assert record.colour_conversion == TONE_UPRIGHT_CMYK_TO_SRGB
    assert record.original_sha256 == _sha(cmyk_jpeg(kind, 6))
    fitted = fit_encoded_image(cmyk_jpeg(kind, 6), "image/jpeg", settings().image_transfer)
    assert record.transfer_sha256 == fitted.record.transfer_sha256
    cloud.verify(audit, invoked, execution)
    # The stored picture record holds the name too, so a receipt that loses it no longer verifies.
    for change in (
        {"colour_conversion": None},
        {"original_sha256": _sha(cmyk_jpeg(kind, 8))},
        {"transfer_sha256": _sha(photo(6))},
    ):
        raw = receipt.model_dump(mode="json")
        raw["calls"][0]["image_transfers"][0].update(change)
        with pytest.raises(AuditReceiptError):
            cloud.verify(audit, invoked, replace(execution, audit_receipt=parse_audit_receipt(raw)))


@pytest.mark.parametrize("provider", LANES)
@pytest.mark.parametrize("forgery", ["none", *FORGERIES])
def test_an_audit_whose_record_misstates_the_conversion_gives_no_receipt(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, forgery: str
) -> None:
    data = cmyk_jpeg("icc", 6)
    invoked = cmyk_invocation(project_tmp, "icc", 6)
    replies = [json.dumps(observations(*ALL_MET))]
    audit = _lane_audit(provider, project_tmp, replies, invoked, monkeypatch)
    real = LANES[provider]._call

    async def forged(self: Any, **arguments: Any) -> Any:
        answer = await real(self, **arguments)
        (record,) = answer.image_transfers
        changed = {} if forgery == "none" else FORGERIES[forgery](data)
        return replace(answer, image_transfers=(dict(record) | changed,))

    monkeypatch.setattr(LANES[provider], "_call", forged)
    if forgery == "none":  # The double alone changes nothing.
        cloud.verify(audit, invoked, audit.service.audit(invoked))
        return
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit-image-attribution-mismatch"


def resized(sent: bytes, record: Mapping[str, Any]) -> dict[str, Any]:
    """A record that is true for a smaller copy of the sent picture, which nobody sent."""

    with Image.open(io.BytesIO(sent)) as opened:
        size = (3, opened.height - 3)
        with opened.convert("RGB") as rgb, rgb.resize(size, Image.Resampling.LANCZOS) as small:
            data = encode_png(small)
    return {
        "transfer_sha256": _sha(data),
        "transfer_bytes": len(data),
        "transfer_width": size[0],
        "transfer_height": size[1],
        "transfer_scaled": True,
    }


MISDESCRIPTIONS: dict[str, Callable[[bytes, Mapping[str, Any]], dict[str, Any]]] = {
    "none": lambda sent, record: {},
    "resized-copy": resized,
    "encoded-length": lambda sent, record: {"transfer_bytes": record["transfer_bytes"] + 1},
    "dimensions": lambda sent, record: {"transfer_width": record["transfer_width"] - 1},
    "swapped-dimensions": lambda sent, record: {
        "transfer_width": record["transfer_height"],
        "transfer_height": record["transfer_width"],
    },
    "original-length": lambda sent, record: {"original_bytes": record["original_bytes"] + 1},
    "original-dimensions": lambda sent, record: {"original_height": record["original_height"] + 1},
    "scaled-flag": lambda sent, record: {"transfer_scaled": not record["transfer_scaled"]},
    "original-hash": lambda sent, record: {"original_sha256": _sha(sent)},
    "sent-hash": lambda sent, record: {"transfer_sha256": record["original_sha256"]},
    "transform-name": lambda sent, record: {"tone_transform": "rescale_16_to_8"},
}


def sent_by(provider: str, body: dict[str, Any]) -> list[bytes]:
    """The pictures in the request that reached the labelled SDK double."""

    if provider == "openai":
        return [data for _, data in shown(body)]
    if provider == "claude":
        return wire_images(body)
    parts = body["contents"].parts
    return [part.inline_data.data for part in parts if part.inline_data is not None]


@pytest.mark.parametrize("provider", LANES)
@pytest.mark.parametrize("picture", ["cmyk", "orientation-only"])
@pytest.mark.parametrize("fault", MISDESCRIPTIONS)
def test_an_audit_record_must_describe_the_picture_that_was_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, picture: str, fault: str
) -> None:
    invoked = cmyk_invocation(project_tmp, "icc", 6)
    if picture == "orientation-only":
        invoked = _with_source(invoked, photo(6), displayed_size(6))
    replies = [json.dumps(observations(*ALL_MET))]
    audit = _lane_audit(provider, project_tmp, replies, invoked, monkeypatch)
    real = LANES[provider]._call

    async def forged(self: Any, **arguments: Any) -> Any:
        answer = await real(self, **arguments)
        (body,) = audit.sdk_calls()
        (sent,) = sent_by(provider, body)
        # Measured from the request itself, and the only thing the record is checked against.
        assert answer.sent_pictures == (SentPicture.of(sent),)
        (record,) = answer.image_transfers
        changed = MISDESCRIPTIONS[fault](sent, record)
        return replace(answer, image_transfers=(dict(record) | changed,))

    monkeypatch.setattr(LANES[provider], "_call", forged)
    if fault == "none":  # The double alone changes nothing.
        cloud.verify(audit, invoked, audit.service.audit(invoked))
        return
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit-image-attribution-mismatch"


@pytest.mark.parametrize("provider", LANES)
def test_an_audit_without_a_measured_picture_proves_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    invoked = cmyk_invocation(project_tmp, "icc", 6)
    replies = [json.dumps(observations(*ALL_MET))]
    audit = _lane_audit(provider, project_tmp, replies, invoked, monkeypatch)
    real = LANES[provider]._call

    async def unmeasured(self: Any, **arguments: Any) -> Any:
        return replace(await real(self, **arguments), sent_pictures=())

    monkeypatch.setattr(LANES[provider], "_call", unmeasured)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit-image-attribution-mismatch"


# --- a damaged ICC header in APP2 ---

MALFORMED = malformed_profiles()
MALFORMED_PLACES = [
    (form, place)
    for form, payloads in MALFORMED.items()
    for place in ("before", "after", "around")
    if place != "around" or len(payloads) > 1
]
# A part that ends before its two numbers and stands before the frame header: Pillow opens no such
# file, so every lane refuses it as unreadable, also before the key.
UNREADABLE = ("ends-after-nul", "ends-after-number", "whole-profile-and-short-part")


def count_key_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every credential double read from now on, on any lane."""

    reads: list[str] = []
    for owner in (SecretLoader, SpyLoader, DummySecretLoader):

        def load(self: Any, *arguments: Any, _real: Any = owner.load) -> Any:
            reads.append(type(self).__name__)
            return _real(self, *arguments)

        monkeypatch.setattr(owner, "load", load)
    return reads


def checked_source(data: bytes) -> dict[str, Any]:
    width, height = displayed_size(6)
    descriptor = ImageDescriptor(
        image_id="source-image",
        role=ImageRole.SOURCE,
        sha256=_sha(data),
        media_type=ImageMediaType.JPEG,
        size=ImageSize(width=width, height=height),
        byte_count=len(data),
    )
    return {"allow_cloud": True, "source": ImagePayload(descriptor=descriptor, data=data)}


@pytest.mark.parametrize(("form", "place"), MALFORMED_PLACES)
def test_a_damaged_icc_header_never_counts_as_no_profile(
    tmp_path: Path, form: str, place: str
) -> None:
    data = app2_jpeg(MALFORMED[form], place, 6)
    if place == "before" and form in UNREADABLE:
        with pytest.raises(UnidentifiedImageError):
            Image.open(io.BytesIO(data))
        return
    with pytest.raises(ImageTransferError, match="unreadable ICC profile") as fitted:
        fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    assert fitted.value.code == IMAGE_TRANSFER_UNSUPPORTED_MODE
    for exact in (False, True):
        with pytest.raises(ClaudeImageTransferError, match="unreadable ICC profile") as refused:
            claude_send(tmp_path / str(exact), data, 6, exact=exact)
        assert refused.value.code == IMAGE_TRANSFER_UNSUPPORTED_MODE


@pytest.mark.parametrize("provider", LANES)
@pytest.mark.parametrize(("form", "place"), MALFORMED_PLACES)
def test_an_audit_refuses_a_damaged_icc_header_before_key_and_spend(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, form: str, place: str
) -> None:
    invoked = cmyk_invocation(project_tmp, "adobe", 6)
    invoked = _with_source(invoked, app2_jpeg(MALFORMED[form], place, 6), displayed_size(6))
    audit = _lane_audit(provider, project_tmp, ["never sent"], invoked, monkeypatch)
    reads = count_key_reads(monkeypatch)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    unreadable = place == "before" and form in UNREADABLE
    assert refused.value.code == ("audit_image_unreadable" if unreadable else "audit_setup_refused")
    assert reads == [] and audit.sdk_calls() == [] and audit.ledger_rows() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("form", "place"), MALFORMED_PLACES)
async def test_the_claude_check_refuses_a_damaged_icc_header_before_key_and_spend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, place: str
) -> None:
    verifier, fake, ledger, factory = claude_verifier(tmp_path)
    reads = count_key_reads(monkeypatch)
    change = checked_source(app2_jpeg(MALFORMED[form], place, 6))
    with pytest.raises(VisualVerifierError) as refused:
        await verifier.verify_live(verification_request().model_copy(update=change))
    if place == "before" and form in UNREADABLE:
        assert refused.value.code == "claude_spatial_image_invalid"
    else:
        assert refused.value.code == "claude_request_refused"
        assert refused.value.reason == IMAGE_TRANSFER_UNSUPPORTED_MODE
    assert reads == [] and factory.calls == [] and fake.calls == []
    assert ledger.counts()["consumed_or_held"] == 0


@pytest.mark.parametrize("place", ["before", "after"])
@pytest.mark.parametrize("other", unrelated_app2())
def test_unrelated_app2_data_changes_no_colour(tmp_path: Path, other: str, place: str) -> None:
    unrelated, whole = unrelated_app2()[other], b"ICC_PROFILE\x00\x01\x01" + cmyk_profile()
    for payloads, same_as in (((unrelated,), "adobe"), ((unrelated, whole), "icc")):
        data = app2_jpeg(payloads, place, 6)
        fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
        assert np.array_equal(pixels(fitted.data), TURNED[6](unrotated_colours(same_as)))
        for exact in (False, True):
            sent, _ = claude_send(tmp_path / f"{same_as}-{exact}", data, 6, exact=exact)
            assert sent == fitted.data


@pytest.mark.parametrize("provider", LANES)
@pytest.mark.parametrize("other", unrelated_app2())
def test_an_audit_still_sends_a_picture_with_unrelated_app2_data(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, other: str
) -> None:
    data = app2_jpeg((unrelated_app2()[other],), "after", 6)
    invoked = _with_source(cmyk_invocation(project_tmp, "adobe", 6), data, displayed_size(6))
    replies = [json.dumps(observations(*ALL_MET))]
    audit = _lane_audit(provider, project_tmp, replies, invoked, monkeypatch)
    reads = count_key_reads(monkeypatch)
    cloud.verify(audit, invoked, audit.service.audit(invoked))
    (body,) = audit.sdk_calls()
    (sent,) = sent_by(provider, body)
    assert np.array_equal(pixels(sent), TURNED[6](unrotated_colours("adobe")))
    # The same counters that stay empty on a refusal.
    assert reads and len(audit.ledger_rows()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("other", unrelated_app2())
async def test_the_claude_check_still_sends_a_picture_with_unrelated_app2_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    verifier, fake, ledger, factory = claude_verifier(tmp_path)
    reads = count_key_reads(monkeypatch)
    change = checked_source(app2_jpeg((unrelated_app2()[other],), "after", 6))
    await verifier.verify_live(verification_request().model_copy(update=change))
    (kwargs,) = fake.calls
    assert np.array_equal(pixels(wire_images(kwargs)[0]), TURNED[6](unrotated_colours("adobe")))
    assert reads and len(factory.calls) == 1 and ledger.counts()["successful"] == 1


def icc_named_payloads() -> st.SearchStrategy[tuple[bytes, ...]]:
    """One to three APP2 payloads that all start with the reserved name, many close to legal."""

    whole = cmyk_profile()
    cut = len(whole) // 2
    number = st.integers(0, 3).map(lambda value: bytes((value,)))
    body = st.sampled_from((whole, whole[:cut], whole[cut:])) | st.binary(max_size=8)
    separator = st.sampled_from((b"\x00", b"\x00", b"", b" ", b"\x01"))
    near = st.tuples(separator, number, number, body).map(b"".join)
    tail = near | st.binary(max_size=24)
    return st.lists(tail.map(lambda rest: b"ICC_PROFILE" + rest), min_size=1, max_size=3).map(tuple)


@given(payloads=icc_named_payloads(), place=st.sampled_from(("before", "after", "around")))
@example(payloads=(b"ICC_PROFILE\x00\x01\x01" + cmyk_profile(),), place="after")
@example(payloads=(b"ICC_PROFILE",), place="after")
@example(payloads=(b"ICC_PROFILE\x01\x01" + cmyk_profile(),), place="after")
def test_a_payload_with_the_icc_name_is_applied_or_refused(
    payloads: tuple[bytes, ...], place: str
) -> None:
    data = app2_jpeg(payloads, place, 6)
    try:
        fitted = fit_encoded_image(data, "image/jpeg", settings().image_transfer)
    except ImageTransferError as refused:
        assert refused.code == IMAGE_TRANSFER_UNSUPPORTED_MODE
        return
    if fitted.record.original_width == 0:
        # Not a conversion: Pillow opens no file whose early part ends before its two numbers. The
        # fit keeps such bytes as they are, and the lanes refuse them (the tests above).
        assert fitted.data == data and place != "after"
        assert any(len(payload) < 14 for payload in payloads)
        return
    # Accepted, so each header is whole and the colours are those of the profile that they spell.
    assert all(payload[11] == 0 and payload[13] == len(payloads) for payload in payloads)
    parts = {payload[12]: payload[14:] for payload in payloads}
    assert sorted(parts) == list(range(1, len(payloads) + 1))
    profile = b"".join(parts[number] for number in sorted(parts))
    with Image.open(io.BytesIO(cmyk_jpeg("adobe"))) as opened:
        managed = ImageCms.profileToProfile(
            opened, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
        )
    assert np.array_equal(pixels(fitted.data), TURNED[6](np.asarray(managed)))


def test_an_audit_accepts_only_the_picture_form_it_sends(tmp_path: Path) -> None:
    _, ordinary = claude_send(tmp_path / "ordinary", cmyk_jpeg("icc", 6), 6, exact=False)
    _, exact = claude_send(tmp_path / "exact", cmyk_jpeg("icc", 6), 6, exact=True)
    (entry,) = _claude_transfers([ordinary])
    assert entry["transfer_sha256"] == exact["transfer_sha256"]
    # The same bytes under another form's name, and a record without a name.
    assert _claude_transfers([exact]) == ()
    del ordinary["normalization_revision"]
    assert _claude_transfers([ordinary]) == ()


def test_the_receipt_field_is_absent_for_every_other_picture() -> None:
    """Receipts and picture records of other pictures keep their former bytes."""

    sizes: Mapping[str, Any] = {
        "original_width": 4,
        "original_height": 4,
        "transfer_width": 4,
        "transfer_height": 4,
    }
    plain = {
        "image_id": "source",
        "original_sha256": "a" * 64,
        "transfer_sha256": "b" * 64,
        "original_bytes": 10,
        "transfer_bytes": 12,
        **sizes,
    }
    record = AuditImageTransfer.model_validate({"label": "SOURCE", **plain})
    assert "colour_conversion" not in record.model_dump(mode="json")
    for bad in ("upright_cmyk_to_srgb_v0", "rescale_16_to_8", ""):
        with pytest.raises(ValueError):
            AuditImageTransfer.model_validate(
                {"label": "SOURCE", **plain, "colour_conversion": bad}
            )
    same = plain | {"transfer_sha256": "a" * 64, "transfer_bytes": 10}
    AuditImageTransfer.model_validate({"label": "SOURCE", **same})
    with pytest.raises(ValueError):
        AuditImageTransfer.model_validate(
            {"label": "SOURCE", **same, "colour_conversion": TONE_UPRIGHT_CMYK_TO_SRGB}
        )
