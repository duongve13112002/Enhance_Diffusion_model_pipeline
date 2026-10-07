"""Fail-closed properties of the multimodal ``messages`` and data-URI parsers (R3-E2).

Evidence class: ``unit`` (Hypothesis properties, decision 130). The invariant is an
allowlist: a parse succeeds only for one ``user`` message per conversation made of
``text`` or ``image_url`` parts with a base64 ``data:`` URI of an allowed media type whose
bytes carry that type's signature and stay within the bounds; everything else raises
``EmbeddingInputError`` with one of the documented codes, never another exception.
"""

from __future__ import annotations

import base64
import hashlib
import io
from typing import Any

import pytest
from hypothesis import HealthCheck, assume, event, given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction.embedding_inputs import (
    IMAGE_INVALID,
    IMAGE_TOO_LARGE,
    INVALID_REQUEST,
    MIXED_INPUT_UNSUPPORTED,
    MODALITY_NOT_SUPPORTED,
    EmbeddingImage,
    EmbeddingImageLimits,
    EmbeddingInputError,
    EncodedEmbeddingImage,
    ParsedEmbeddingMessages,
    base64_encoded_length,
    decode_embedding_image,
    parse_embedding_messages,
    parse_image_data_uri,
)

_CODES = {
    INVALID_REQUEST,
    MODALITY_NOT_SUPPORTED,
    MIXED_INPUT_UNSUPPORTED,
    IMAGE_INVALID,
    IMAGE_TOO_LARGE,
}
_LIMITS = EmbeddingImageLimits(
    max_images_per_input=1,
    max_image_bytes=4_096,
    max_image_pixels=1_024,
    allowed_media_types=frozenset({"image/png", "image/jpeg", "image/webp"}),
)
_SIGNATURES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "image/webp": b"RIFF\x00\x00\x00\x00WEBP",
}


def _png(width: int = 4, height: int = 4) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


_VALID_PNG_URI = "data:image/png;base64," + base64.b64encode(_png()).decode("ascii")

_media_types = st.sampled_from(
    [
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "IMAGE/PNG",
        "image/png;charset=utf-8",
        "",
        "text/plain",
    ]
)
_payload_bytes = st.one_of(
    st.binary(max_size=64),
    st.builds(
        lambda signature, tail: signature + tail,
        st.sampled_from(list(_SIGNATURES.values())),
        st.binary(max_size=64),
    ),
    st.just(_png()),
    st.just(_png(40, 40)),
    st.just(b"\x89PNG\r\n\x1a\n" + b"\0" * 4_100),
)


def _encoded(image_format: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 20, 30)).save(buffer, format=image_format)
    return buffer.getvalue()


# Valid shapes first, then rare mutations: the grammar reaches every documented outcome
# (accepted text, accepted image and each refusal code) instead of mostly invalid noise.
_GOOD_IMAGES = (
    ("image/png", _encoded("PNG")),
    ("image/jpeg", _encoded("JPEG")),
    ("image/webp", _encoded("WEBP")),
)
_nonblank = st.text(min_size=1, max_size=8).filter(str.strip)


def _rarely(draw: st.DrawFn, odds: int) -> bool:
    return draw(st.integers(0, odds - 1)) == 0


@st.composite
def _urls(draw: st.DrawFn) -> str:
    media_type, data = draw(st.sampled_from(_GOOD_IMAGES))
    if _rarely(draw, 4):
        data = draw(_payload_bytes)
    if _rarely(draw, 6):
        media_type = draw(_media_types)
    prefix = "data:"
    if _rarely(draw, 6):
        prefix = draw(st.sampled_from(["DATA:", "data: ", "http://x/", "file:///", ""]))
    marker = ";base64" if not _rarely(draw, 6) else draw(st.sampled_from([";BASE64", "", ";b;"]))
    separator = "," if not _rarely(draw, 8) else draw(st.sampled_from([";", ""]))
    payload = base64.b64encode(data).decode("ascii")
    if _rarely(draw, 6):
        payload = draw(
            st.sampled_from(
                [payload.rstrip("="), payload + "\n", " " + payload, payload + "@", "é", ""]
            )
        )
    return prefix + media_type + marker + separator + payload


@st.composite
def _parts(draw: st.DrawFn, kind: str) -> object:
    if _rarely(draw, 12):
        return draw(st.sampled_from(["text", 1, None, []]))
    part_type = "text" if kind == "text" else "image_url"
    if _rarely(draw, 6):
        part_type = draw(
            st.sampled_from(["video_url", "input_audio", "audio_url", "file", "Text", ""])
        )
    part: dict[str, object] = {"type": part_type}
    if part_type == "text":
        part["text"] = draw(
            _nonblank
            if not _rarely(draw, 6)
            else st.one_of(st.text(max_size=8), st.integers(), st.none())
        )
    elif part_type == "image_url":
        source: object = {"url": draw(_urls())}
        if _rarely(draw, 10):
            source = draw(st.sampled_from([{"url": _VALID_PNG_URI, "detail": "high"}, "x", {}]))
        part["image_url"] = source
    else:
        part[part_type or "x"] = {"url": "x"}
    if _rarely(draw, 10):
        part["extra"] = 1
    return part


@st.composite
def _conversations(draw: st.DrawFn, kind: str | None = None) -> object:
    hint = kind or draw(st.sampled_from(["text", "image"]))
    content: object
    if _rarely(draw, 8):
        content = draw(st.one_of(st.text(max_size=8), st.integers(), st.just([])))
    elif hint == "text" and _rarely(draw, 3):
        content = draw(_nonblank)
    else:
        count = 1 if not _rarely(draw, 5) else draw(st.integers(2, 3))
        content = [
            draw(_parts(hint if not _rarely(draw, 5) else draw(st.sampled_from(["text", "image"]))))
            for _ in range(count)
        ]
    role = (
        "user" if not _rarely(draw, 8) else draw(st.sampled_from(["system", "assistant", "User"]))
    )
    message: dict[str, object] = {"role": role, "content": content}
    if _rarely(draw, 10):
        message["name"] = "x"
    return [message] * (1 if not _rarely(draw, 10) else draw(st.sampled_from([0, 2])))


@st.composite
def _batches(draw: st.DrawFn) -> object:
    hint = draw(st.sampled_from(["text", "image"]))
    size = draw(st.integers(1, 5))
    return [draw(_conversations(hint if not _rarely(draw, 6) else None)) for _ in range(size)]


_raw_messages = st.one_of(
    _conversations(),
    _batches(),
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=4),
        lambda children: (
            st.lists(children, max_size=3)
            | st.dictionaries(st.text(max_size=4), children, max_size=3)
        ),
        max_leaves=8,
    ),
)


def _assert_valid_success(raw: object, parsed: ParsedEmbeddingMessages) -> None:
    assert isinstance(raw, list)
    conversations: list[Any] = [raw] if all(isinstance(item, dict) for item in raw) else raw
    assert 1 <= len(conversations) <= 4
    for conversation in conversations:
        assert isinstance(conversation, list) and len(conversation) == 1
        (message,) = conversation
        assert set(message) == {"role", "content"} and message["role"] == "user"
        content = message["content"]
        if isinstance(content, list):
            assert {part["type"] for part in content} <= {"text", "image_url"}
            for part in content:
                if part["type"] == "image_url":
                    assert set(part) == {"type", "image_url"}
                    assert set(part["image_url"]) == {"url"}
                    assert part["image_url"]["url"].startswith("data:image/")
                else:
                    assert set(part) == {"type", "text"}
    if parsed.kind == "text":
        assert parsed.images == ()
        assert len(parsed.texts) == len(conversations)
        assert all(isinstance(text, str) and text.strip() for text in parsed.texts)
    else:
        assert parsed.kind == "image" and parsed.texts == ()
        assert len(parsed.images) == len(conversations)
        for image in parsed.images:
            assert image.media_type in _LIMITS.allowed_media_types
            assert 0 < len(image.data) <= _LIMITS.max_image_bytes
            assert image.sha256 == hashlib.sha256(image.data).hexdigest()


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(raw=_raw_messages)
def test_messages_parser_is_an_allowlist_that_fails_closed(raw: object) -> None:
    try:
        parsed = parse_embedding_messages(raw, limits=_LIMITS, max_inputs=4)
    except EmbeddingInputError as error:
        assert error.code in _CODES
        event(f"refused: {error.code}")
        return
    event(f"accepted: {parsed.kind}")
    _assert_valid_success(raw, parsed)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(raw=_raw_messages)
def test_a_text_only_service_never_accepts_an_image(raw: object) -> None:
    try:
        parsed = parse_embedding_messages(raw, limits=None, max_inputs=4)
    except EmbeddingInputError as error:
        assert error.code in {INVALID_REQUEST, MODALITY_NOT_SUPPORTED, MIXED_INPUT_UNSUPPORTED}
        return
    assert parsed.kind == "text" and parsed.images == ()


@given(
    texts=st.lists(st.text(min_size=1, max_size=8).filter(str.strip), min_size=1, max_size=3),
    position=st.integers(0, 3),
    nested=st.booleans(),
)
def test_text_and_image_together_are_always_mixed_input(
    texts: list[str],
    position: int,
    nested: bool,
) -> None:
    image = {"type": "image_url", "image_url": {"url": _VALID_PNG_URI}}
    text_parts: list[dict[str, object]] = [{"type": "text", "text": text} for text in texts]
    if nested:
        conversations: list[object] = [[{"role": "user", "content": [part]}] for part in text_parts]
        conversations.insert(
            min(position, len(conversations)), [{"role": "user", "content": [image]}]
        )
        raw: object = conversations
    else:
        parts: list[object] = [text_parts[0]]
        parts.insert(min(position, 1), image)
        raw = [{"role": "user", "content": parts}]
    assume(len(raw) <= 4)  # type: ignore[arg-type]

    with pytest.raises(EmbeddingInputError) as caught:
        parse_embedding_messages(raw, limits=_LIMITS, max_inputs=4)
    assert caught.value.code == MIXED_INPUT_UNSUPPORTED


@given(
    part_type=st.text(max_size=12).filter(lambda value: value not in {"text", "image_url", "type"})
)
def test_every_other_part_type_is_an_unsupported_modality(part_type: str) -> None:
    raw = [{"role": "user", "content": [{"type": part_type, part_type or "x": {"url": "x"}}]}]

    with pytest.raises(EmbeddingInputError) as caught:
        parse_embedding_messages(raw, limits=_LIMITS, max_inputs=4)
    assert caught.value.code == MODALITY_NOT_SUPPORTED


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(
    url=st.one_of(_urls(), st.text(max_size=40), st.integers(), st.none()),
    allowed=st.sets(st.sampled_from(sorted(_SIGNATURES)), min_size=1),
)
def test_data_uri_parser_accepts_only_bounded_signed_base64_images(
    url: object,
    allowed: set[str],
) -> None:
    # The configured allowlist varies too: a supported encoding outside it is refused.
    limits = EmbeddingImageLimits(1, _LIMITS.max_image_bytes, 1_024, frozenset(allowed))
    try:
        encoded = parse_image_data_uri(url, limits)
    except EmbeddingInputError as error:
        assert error.code in {IMAGE_INVALID, IMAGE_TOO_LARGE}
        return
    assert isinstance(url, str)
    media_type, _separator, payload = url.removeprefix("data:").partition(";base64,")
    assert url == f"data:{media_type};base64,{payload}"
    assert media_type == encoded.media_type and media_type in limits.allowed_media_types
    assert base64.b64decode(payload, validate=True) == encoded.data
    assert 0 < len(encoded.data) <= limits.max_image_bytes
    assert encoded.data.startswith(_SIGNATURES[media_type][:4])


@pytest.mark.parametrize(
    ("media_type", "data"), _GOOD_IMAGES, ids=[media for media, _data in _GOOD_IMAGES]
)
def test_a_supported_encoding_outside_the_configured_types_is_refused(
    media_type: str,
    data: bytes,
) -> None:
    url = f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"
    others = frozenset(_SIGNATURES) - {media_type}
    assert parse_image_data_uri(url, _LIMITS).media_type == media_type

    with pytest.raises(EmbeddingInputError) as caught:
        parse_image_data_uri(url, EmbeddingImageLimits(1, 4_096, 1_024, others))

    assert caught.value.code == IMAGE_INVALID


@given(url=st.text(max_size=40).filter(lambda value: not value.startswith("data:")))
def test_only_data_uris_are_ever_fetched(url: str) -> None:
    with pytest.raises(EmbeddingInputError) as caught:
        parse_image_data_uri(url, _LIMITS)
    assert caught.value.code == IMAGE_INVALID


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(
    media_type=st.sampled_from(sorted(_SIGNATURES)),
    tail=st.binary(max_size=256),
)
def test_decoder_turns_any_signed_garbage_into_a_documented_refusal(
    media_type: str,
    tail: bytes,
) -> None:
    data = _SIGNATURES[media_type] + tail
    encoded = EncodedEmbeddingImage(
        media_type=media_type,
        data=data,
        sha256=hashlib.sha256(data).hexdigest(),
    )
    try:
        image = decode_embedding_image(encoded, _LIMITS)
    except EmbeddingInputError as error:
        assert error.code in {IMAGE_INVALID, IMAGE_TOO_LARGE}
        return
    assert isinstance(image, EmbeddingImage)
    assert image.width * image.height <= _LIMITS.max_image_pixels


@given(
    width=st.integers(1, 48),
    height=st.integers(1, 48),
    image_format=st.sampled_from(["PNG", "JPEG", "WEBP"]),
)
def test_decoder_enforces_the_pixel_bound_on_real_images(
    width: int,
    height: int,
    image_format: str,
) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (1, 2, 3)).save(buffer, format=image_format)
    data = buffer.getvalue()
    media_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[image_format]
    encoded = EncodedEmbeddingImage(media_type, data, hashlib.sha256(data).hexdigest())

    if width * height > _LIMITS.max_image_pixels:
        with pytest.raises(EmbeddingInputError) as caught:
            decode_embedding_image(encoded, _LIMITS)
        assert caught.value.code == IMAGE_TOO_LARGE
    else:
        image = decode_embedding_image(encoded, _LIMITS)
        assert (image.width, image.height, image.pixels.mode) == (width, height, "RGB")
        assert image.sha256 == encoded.sha256


def test_decoder_rechecks_media_type_and_byte_bound() -> None:
    data = _png()
    digest = hashlib.sha256(data).hexdigest()
    narrow = EmbeddingImageLimits(1, 4_096, 1_024, frozenset({"image/jpeg"}))
    tiny = EmbeddingImageLimits(1, len(data) - 1, 1_024, frozenset({"image/png"}))

    for limits, code in ((narrow, IMAGE_INVALID), (tiny, IMAGE_TOO_LARGE)):
        with pytest.raises(EmbeddingInputError) as caught:
            decode_embedding_image(EncodedEmbeddingImage("image/png", data, digest), limits)
        assert caught.value.code == code
    with pytest.raises(EmbeddingInputError) as gif:
        decode_embedding_image(EncodedEmbeddingImage("image/gif", data, digest), _LIMITS)
    assert gif.value.code == IMAGE_INVALID


@given(st.integers(0, 10_000))
def test_base64_length_bound_is_exact(byte_count: int) -> None:
    assert base64_encoded_length(byte_count) == len(base64.b64encode(bytes(byte_count)))


def test_base64_length_rejects_a_negative_count() -> None:
    with pytest.raises(ValueError):
        base64_encoded_length(-1)
