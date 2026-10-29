"""R3-REQUEST-V2 B3/B4: request images over multipart, durable under ``resume`` (doubles, no model).

Fail-closed invariant: a declared request image is admitted only as exactly one multipart part
named for its position (``input_image``, ``user_reference-<i>``), whose part type and encoded
bytes are its declared media type, within the listener's byte and pixel bounds, a single still
frame, and hashing to its declared digest; the bytes are kept unchanged (never re-encoded). A
resumed job re-reads them from the store and refuses any that no longer match the declaration.

Test names cite the pre-mortem classes of ``.tmp/pm-state/reqv2-pm-g.md`` (``AC-nn``).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import random
import sqlite3
import struct
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction import generation_http_client, generation_jobs_api
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_jobs_api import (
    ROUTE_PREFIX,
    request_image_part_names,
    request_image_parts,
)
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    RequestImage,
)
from image_correction.generation_resume import REQUEST_IMAGE_UNAVAILABLE
from tests.config_factories import make_correction_api_limits
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_http_client import adapter, real_app
from tests.unit.test_generation_jobs_api import CONTRACT, KEY, build_app, client_for, limits, post
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_wp8_live_io import _server_read as server_read

ALL = frozenset(OPTIONAL_REQUEST_FIELDS)
BOUNDARY = "reqv2-images"
PNG, JPEG, WEBP = "image/png", "image/jpeg", "image/webp"


def encoded(image: Image.Image, image_format: str, **options: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **options)
    return buffer.getvalue()


def still(color: tuple[int, int, int], image_format: str = "PNG") -> bytes:
    options = {"lossless": True} if image_format == "WEBP" else {}
    return encoded(Image.new("RGB", (8, 8), color), image_format, **options)


def png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def declared_png(width: int, height: int) -> bytes:
    """A PNG whose IHDR declares ``width x height`` over one empty IDAT: opening it reads the
    header only, so a bomb is refused without any pixel allocation (AC-13)."""

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b""))
        + png_chunk(b"IEND", b"")
    )


def two_frames(image_format: str) -> bytes:
    frames = [Image.new("RGB", (8, 8), color) for color in ((255, 0, 0), (0, 255, 0))]
    options = {"lossless": True} if image_format == "WEBP" else {}
    return encoded(frames[0], image_format, save_all=True, append_images=frames[1:], **options)


def single_frame_apng() -> bytes:
    """One ``acTL``/``fcTL`` pair: Pillow reports one frame (copied from the single-frame tests)."""

    data = still((9, 8, 7))
    control = png_chunk(b"acTL", struct.pack(">II", 1, 0))
    frame = png_chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, 8, 8, 0, 0, 1, 1, 0, 0))
    return data[:33] + control + frame + data[33:]


def riff_chunk(kind: bytes, body: bytes) -> bytes:
    return kind + len(body).to_bytes(4, "little") + body + (b"\0" if len(body) % 2 else b"")


def single_frame_animated_webp() -> bytes:
    frame = still((9, 8, 7), "WEBP")[12:]
    side = (7).to_bytes(3, "little")
    vp8x = riff_chunk(b"VP8X", bytes([0x02, 0, 0, 0]) + side + side)
    anim = riff_chunk(b"ANIM", bytes(6))
    anmf = riff_chunk(b"ANMF", bytes(6) + side + side + (100).to_bytes(3, "little") + b"\0" + frame)
    body = b"WEBP" + vp8x + anim + anmf
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def oriented_jpeg(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    return encoded(Image.new("RGB", (16, 8), (40, 80, 120)), "JPEG", exif=exif.tobytes())


IMAGE_A = still((200, 10, 10))
IMAGE_B = still((10, 200, 10))
IMAGE_C = still((10, 10, 200), "WEBP")
IMAGE_D = still((90, 90, 90), "JPEG")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def declare(data: bytes, media_type: str = PNG, **extra: Any) -> dict[str, Any]:
    return {"sha256": sha(data), "media_type": media_type, **extra}


def form(parts: list[tuple[str, str, bytes]], *, boundary: str = BOUNDARY) -> bytes:
    body = b""
    for name, media_type, data in parts:
        body += (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"; filename="part.bin"\r\n'
                f"Content-Type: {media_type}\r\n\r\n"
            ).encode()
            + data
            + b"\r\n"
        )
    return body + f"--{boundary}--\r\n".encode()


def metadata(fields: dict[str, Any]) -> tuple[str, str, bytes]:
    document = {"schema_version": CONTRACT, "prompt": PROMPT_TAGS, **fields}
    return ("metadata", "application/json", json.dumps(document).encode())


async def send(
    client: httpx.AsyncClient,
    parts: list[tuple[str, str, bytes]],
    *,
    key: str = KEY,
    content_type: str = f"multipart/form-data; boundary={BOUNDARY}",
) -> httpx.Response:
    return await client.post(
        ROUTE_PREFIX,
        content=form(parts),
        headers={"content-type": content_type, "idempotency-key": key},
    )


def capture(service: GenerationPipelineService) -> list[tuple[bytes, ...]]:
    """Record the image bytes each ``submit`` receives (a spy around the real method)."""

    seen: list[tuple[bytes, ...]] = []
    original = service.submit

    async def spy(**kwargs: Any) -> Any:
        seen.append(tuple(kwargs.get("images", ())))
        return await original(**kwargs)

    service.submit = spy  # type: ignore[method-assign]
    return seen


def image_settings() -> Any:
    """Correction on and one candidate by default: the shape an ``input_image`` edit needs."""

    base = corrected()
    return base.model_copy(update={"n": base.n.model_copy(update={"default": 1})})


def reference_stages(settings: Any = None) -> ScriptedStages:
    """A self-hosted generator that takes references (a hosted one refuses user references)."""

    stages = ScriptedStages(settings or pipeline_settings())
    stages.reference_family = "qwen_image"
    return stages


def images_service(root: Path, **kwargs: Any) -> Any:
    """A service that admits either request-image kind on its own (never both in one request)."""

    settings = image_settings()
    stages = reference_stages(settings)
    kwargs.setdefault("request_capabilities", ALL)
    return make_service(root, stages, settings=settings, corrector=StubCorrector(), **kwargs)


def full_submission(**fields: Any) -> GenerationSubmission:
    return GenerationSubmission(PROMPT_TAGS, **fields)


# --- B3: admitted multipart submits --------------------------------------------------------


@pytest.mark.asyncio
async def test_ac08_each_image_part_reaches_admission_in_declaration_order(tmp_path: Path) -> None:
    service, _, _ = images_service(tmp_path)
    seen = capture(service)
    fields = {
        "user_references": [
            declare(IMAGE_D, JPEG),
            declare(IMAGE_A, label="hat"),
            declare(IMAGE_C, WEBP),
        ],
    }
    # Parts arrive out of declaration order: the position comes from the part name.
    parts = [
        ("user_reference-2", WEBP, IMAGE_C),
        metadata(fields),
        ("user_reference-0", JPEG, IMAGE_D),
        ("user_reference-1", PNG, IMAGE_A),
    ]
    async with client_for(build_app(service)) as client:
        response = await send(client, parts)
    assert response.status_code == 202, response.json()
    assert seen == [(IMAGE_D, IMAGE_A, IMAGE_C)]
    expected = service._resolve(
        full_submission(
            user_references=(
                RequestImage(sha(IMAGE_D), JPEG),
                RequestImage(sha(IMAGE_A), PNG, "hat"),
                RequestImage(sha(IMAGE_C), WEBP),
            ),
        )
    )
    assert response.json()["request_sha256"] == expected.sha256()
    await service.wait_idle()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_multipart_submit_without_images_is_the_json_submit(tmp_path: Path) -> None:
    service, _, _ = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        sent = await send(client, [metadata({"size": "768x1024"})])
        replay = await post(client, {"prompt": PROMPT_TAGS, "size": "768x1024"})
    assert (sent.status_code, replay.status_code) == (202, 200)
    assert replay.json()["job_id"] == sent.json()["job_id"]
    await service.wait_idle()
    await service.aclose()


@pytest.mark.parametrize(
    ("data", "media_type", "check"),
    [
        # AC-14: EXIF orientation 6 is admitted and kept, never applied or stripped.
        (oriented_jpeg(6), JPEG, lambda opened: opened.getexif()[274] == 6),
        # AC-15: alpha is kept (no flattening onto a background).
        (
            encoded(Image.new("RGBA", (8, 8), (1, 2, 3, 4)), "PNG"),
            PNG,
            lambda opened: opened.mode == "RGBA",
        ),
        # AC-16: CMYK is kept (no colour conversion before the digest or the store).
        (
            encoded(Image.new("CMYK", (8, 8), (10, 20, 30, 40)), "JPEG"),
            JPEG,
            lambda opened: opened.mode == "CMYK",
        ),
    ],
    ids=["ac14-exif-orientation", "ac15-alpha", "ac16-cmyk"],
)
@pytest.mark.asyncio
async def test_ac14_ac15_ac16_images_are_admitted_unconverted_under_their_raw_digest(
    tmp_path: Path, data: bytes, media_type: str, check: Callable[[Image.Image], bool]
) -> None:
    service, _, _ = images_service(tmp_path)
    seen = capture(service)
    async with client_for(build_app(service)) as client:
        response = await send(
            client,
            [
                metadata({"input_image": declare(data, media_type)}),
                ("input_image", media_type, data),
            ],
        )
    assert response.status_code == 202, response.json()
    assert seen == [(data,)]
    with Image.open(io.BytesIO(seen[0][0])) as opened:
        assert check(opened)
    await service.wait_idle()
    await service.aclose()


# --- B3: refusals, each before any job or stage call ---------------------------------------


Case = Callable[[], tuple[list[tuple[str, str, bytes]], int, str]]


def one_input(data: bytes, declared_media: str = PNG, part_media: str | None = None) -> Any:
    return [
        metadata({"input_image": declare(data, declared_media)}),
        ("input_image", part_media or declared_media, data),
    ]


REFUSALS: dict[str, Case] = {
    "missing-part": lambda: (
        [metadata({"input_image": declare(IMAGE_A)})],
        400,
        "request_image_parts_mismatch",
    ),
    "extra-reference": lambda: (
        [
            metadata({"user_references": [declare(IMAGE_B)]}),
            ("user_reference-0", PNG, IMAGE_B),
            ("user_reference-1", PNG, IMAGE_A),
        ],
        400,
        "request_image_parts_mismatch",
    ),
    "undeclared-input": lambda: (
        [
            metadata({"user_references": [declare(IMAGE_B)]}),
            ("input_image", PNG, IMAGE_A),
            ("user_reference-0", PNG, IMAGE_B),
        ],
        400,
        "request_image_parts_mismatch",
    ),
    # AC-09: a reference's position is bound; swapped parts fail their digests.
    "swapped-references": lambda: (
        [
            metadata({"user_references": [declare(IMAGE_A), declare(IMAGE_B)]}),
            ("user_reference-0", PNG, IMAGE_B),
            ("user_reference-1", PNG, IMAGE_A),
        ],
        400,
        "request_image_digest_mismatch",
    ),
    "digest-mismatch": lambda: (
        [metadata({"input_image": declare(IMAGE_A)}), ("input_image", PNG, IMAGE_B)],
        400,
        "request_image_digest_mismatch",
    ),
    "part-type-mismatch": lambda: (
        one_input(IMAGE_A, PNG, JPEG),
        400,
        "request_image_media_type_mismatch",
    ),
    "bytes-type-mismatch": lambda: (
        one_input(IMAGE_D, PNG),
        400,
        "request_image_media_type_mismatch",
    ),
    "webp-declared-png": lambda: (
        one_input(IMAGE_C, PNG),
        400,
        "request_image_media_type_mismatch",
    ),
    "undecodable": lambda: (one_input(b"\x89PNG\r\n\x1a\nnot-a-png"), 422, "request_image_invalid"),
    "gif": lambda: (
        one_input(encoded(Image.new("P", (8, 8)), "GIF")),
        422,
        "request_image_invalid",
    ),
    "empty-part": lambda: (one_input(b""), 422, "request_image_invalid"),
    # AC-18: animation is refused, also where Pillow reports a single frame.
    "two-frame-apng": lambda: (one_input(two_frames("PNG")), 422, "request_image_not_single_frame"),
    "single-frame-apng": lambda: (
        one_input(single_frame_apng()),
        422,
        "request_image_not_single_frame",
    ),
    # Review P3-1: a two-frame MPO has no media type of its own; it is named a frame refusal.
    "two-frame-mpo": lambda: (
        one_input(two_frames("MPO"), JPEG),
        422,
        "request_image_not_single_frame",
    ),
    "two-frame-webp": lambda: (
        one_input(two_frames("WEBP"), WEBP),
        422,
        "request_image_not_single_frame",
    ),
    "single-frame-animated-webp": lambda: (
        one_input(single_frame_animated_webp(), WEBP),
        422,
        "request_image_not_single_frame",
    ),
    # AC-13: a decompression bomb is refused from its header, before any pixel allocation.
    "bomb": lambda: (one_input(declared_png(30_000, 30_000)), 413, "request_image_too_large"),
    "above-listener-pixels": lambda: (
        one_input(declared_png(8_193, 8_193)),
        413,
        "request_image_too_large",
    ),
    "metadata-not-json": lambda: (
        [("metadata", "text/plain", metadata({})[2])],
        422,
        "generation_multipart_invalid",
    ),
    "no-metadata": lambda: ([("input_image", PNG, IMAGE_A)], 422, "generation_multipart_invalid"),
    "duplicate-metadata": lambda: (
        [metadata({}), metadata({})],
        422,
        "generation_multipart_invalid",
    ),
    "duplicate-input": lambda: (
        [*one_input(IMAGE_A), ("input_image", PNG, IMAGE_A)],
        422,
        "generation_multipart_invalid",
    ),
    "metadata-v1": lambda: (
        [("metadata", "application/json", json.dumps({"prompt": PROMPT_TAGS}).encode())],
        400,
        "generation_contract_unsupported",
    ),
    "metadata-unknown-field": lambda: (
        [metadata({"input_image_path": "x.png"})],
        422,
        "generation_request_invalid",
    ),
}
UNKNOWN_NAMES = [
    "reference-0",
    "source",
    "user_reference-01",
    "user_reference-+1",
    "user_reference--1",
    "user_reference-",
    "user_reference_0",
    "user_references-0",
    "INPUT_IMAGE",
    "input_image.png",
    "input_image ",
    # A non-ASCII digit (ARABIC-INDIC ONE), built from its code point.
    f"user_reference-{chr(0x0661)}",
]


@pytest.mark.parametrize("case", sorted(REFUSALS))
@pytest.mark.asyncio
async def test_ac09_ac13_ac18_a_part_outside_its_declaration_is_refused_by_name(
    tmp_path: Path, case: str
) -> None:
    parts, status, code = REFUSALS[case]()
    service, stages, store = images_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await send(client, parts)
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize("name", UNKNOWN_NAMES)
@pytest.mark.asyncio
async def test_a_part_name_outside_the_protocol_is_refused(tmp_path: Path, name: str) -> None:
    service, stages, store = images_service(tmp_path)
    parts = [metadata({"user_references": [declare(IMAGE_A)]}), (name, PNG, IMAGE_A)]
    async with client_for(build_app(service)) as client:
        response = await send(client, parts)
    assert (response.status_code, response.json()) == (
        422,
        {"error": "generation_multipart_invalid"},
    )
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


def _total_bytes_case() -> tuple[dict[str, int], list[tuple[str, str, bytes]]]:
    """Bounds that admit the metadata and each image alone, but not the whole body."""

    fields = {"input_image": declare(IMAGE_A), "user_references": [declare(IMAGE_B)]}
    head = metadata(fields)
    largest = max(len(IMAGE_A), len(IMAGE_B))
    update = {
        "max_metadata_bytes": len(head[2]),
        "max_image_bytes": largest,
        "max_total_body_bytes": len(head[2]) + largest,
    }
    return update, [head, ("input_image", PNG, IMAGE_A), ("user_reference-0", PNG, IMAGE_B)]


LIMIT_CASES: dict[str, Callable[[], tuple[dict[str, int], list[tuple[str, str, bytes]]]]] = {
    "parts": lambda: (
        {"max_parts": 2},
        [metadata({}), ("input_image", PNG, IMAGE_A), ("user_reference-0", PNG, IMAGE_B)],
    ),
    "image-bytes": lambda: ({"max_image_bytes": len(IMAGE_A) - 1}, one_input(IMAGE_A)),
    "metadata-bytes": lambda: ({"max_metadata_bytes": 32}, [metadata({})]),
    "total-bytes": _total_bytes_case,
}


@pytest.mark.parametrize("case", sorted(LIMIT_CASES))
@pytest.mark.asyncio
async def test_a_body_over_a_listener_multipart_bound_is_413(tmp_path: Path, case: str) -> None:
    update, parts = LIMIT_CASES[case]()
    service, stages, store = images_service(tmp_path)
    bounded = limits(multipart=make_correction_api_limits(**{"max_metadata_bytes": 4096, **update}))
    async with client_for(build_app(service, bounded)) as client:
        response = await send(client, parts)
    assert (response.status_code, response.json()) == (
        413,
        {"error": "generation_request_too_large"},
    )
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_the_listener_pixel_bound_is_the_configured_value(tmp_path: Path) -> None:
    service, _, store = images_service(tmp_path)
    bounded = limits(
        multipart=make_correction_api_limits(max_metadata_bytes=4096, max_image_pixels=63)
    )
    async with client_for(build_app(service, bounded)) as client:
        refused = await send(client, one_input(IMAGE_A), key="k-small")
    async with client_for(build_app(service)) as client:
        admitted = await send(client, one_input(IMAGE_A), key="k-default")
    assert (refused.status_code, refused.json()) == (413, {"error": "request_image_too_large"})
    assert admitted.status_code == 202
    await service.wait_idle()
    assert store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    "content_type",
    [
        "multipart/form-data",
        f"multipart/form-data; boundary={BOUNDARY}; charset=utf-8",
        "multipart/form-data; boundary=other",
    ],
)
@pytest.mark.asyncio
async def test_an_invalid_multipart_envelope_is_422(tmp_path: Path, content_type: str) -> None:
    service, stages, store = images_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await send(client, [metadata({})], content_type=content_type)
    assert (response.status_code, response.json()) == (
        422,
        {"error": "generation_multipart_invalid"},
    )
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_another_multipart_type_is_not_read_as_a_form(tmp_path: Path) -> None:
    service, _, store = images_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await send(
            client, one_input(IMAGE_A), content_type=f"multipart/mixed; boundary={BOUNDARY}"
        )
    assert (response.status_code, response.json()) == (
        415,
        {"error": "generation_content_type_invalid"},
    )
    assert store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize("field", ["input_image", "user_references"])
@pytest.mark.asyncio
async def test_the_production_gate_refuses_images_before_any_header_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    reads: list[bytes] = []
    monkeypatch.setattr(
        generation_jobs_api, "read_encoded_image_header", lambda data, **_: reads.append(data)
    )
    # A deployment that does not name the image fields refuses them before any header is read.
    service, stages, store = images_service(
        tmp_path, request_capabilities=frozenset({"aspect_ratio", "size"})
    )
    bomb = declared_png(30_000, 30_000)
    if field == "input_image":
        parts = one_input(bomb)
    else:
        parts = [metadata({"user_references": [declare(bomb)]}), ("user_reference-0", PNG, bomb)]
    async with client_for(build_app(service)) as client:
        response = await send(client, parts)
    assert (response.status_code, response.json()) == (400, {"error": f"{field}_unsupported"})
    assert reads == [] and stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_a_json_body_that_declares_images_is_refused_without_a_job(tmp_path: Path) -> None:
    service, stages, store = images_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await post(client, {"prompt": PROMPT_TAGS, "input_image": declare(IMAGE_A)})
    assert (response.status_code, response.json()) == (
        400,
        {"error": "request_image_parts_mismatch"},
    )
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_ac28_another_image_under_the_same_key_is_409(tmp_path: Path) -> None:
    service, stages, _ = images_service(tmp_path)
    async with client_for(build_app(service)) as client:
        created = await send(client, one_input(IMAGE_A))
        changed = await send(client, one_input(IMAGE_B))
        replay = await send(client, one_input(IMAGE_A))
    assert created.status_code == 202
    assert (changed.status_code, changed.json()) == (409, {"error": "idempotency_key_reused"})
    assert replay.status_code == 200 and replay.json()["job_id"] == created.json()["job_id"]
    await service.wait_idle()
    assert stages.names().count("plan") == 1
    await service.aclose()


# Review P3-2: a part identity with a repeated or extended parameter is ambiguous, refused on
# both routes (the shared reader). The first row is the admitted control.
DISPOSITIONS = [
    ('name="{name}"; filename="part.bin"', True),
    ('filename="part.bin"; name="{name}"', True),
    ('name="{name}"; name="{other}"; filename="part.bin"', False),
    ('name="{other}"; name="{name}"; filename="part.bin"', False),
    ('name="{name}"; filename="part.bin"; filename="other.bin"', False),
    ('NAME="{name}"; name="{other}"; filename="part.bin"', False),
    ('name="{name}"; name*=UTF-8\'\'{other}; filename="part.bin"', False),
    ('name="{name}"; filename="part.bin"; filename*=UTF-8\'\'other.bin', False),
    ('name="{name}"; name; filename="part.bin"', False),
    ('name="{name}"', False),
]


def raw_form(parts: list[tuple[str, str, bytes]], dispositions: dict[str, str]) -> bytes:
    body = b""
    for name, media_type, data in parts:
        body += (
            (
                f"--{BOUNDARY}\r\nContent-Disposition: form-data; {dispositions[name]}\r\n"
                f"Content-Type: {media_type}\r\n\r\n"
            ).encode()
            + data
            + b"\r\n"
        )
    return body + f"--{BOUNDARY}--\r\n".encode()


@pytest.mark.parametrize(("template", "admitted"), DISPOSITIONS)
@pytest.mark.asyncio
async def test_a_repeated_or_extended_disposition_parameter_is_refused_on_the_generation_route(
    tmp_path: Path, template: str, admitted: bool
) -> None:
    service, stages, store = images_service(tmp_path)
    parts = one_input(IMAGE_A)
    dispositions = {
        "metadata": 'name="metadata"; filename="part.bin"',
        "input_image": template.format(name="input_image", other="user_reference-0"),
    }
    async with client_for(build_app(service)) as client:
        response = await client.post(
            ROUTE_PREFIX,
            content=raw_form(parts, dispositions),
            headers={
                "content-type": f"multipart/form-data; boundary={BOUNDARY}",
                "idempotency-key": KEY,
            },
        )
    if admitted:
        assert response.status_code == 202, response.json()
        await service.wait_idle()
    else:
        assert (response.status_code, response.json()) == (
            422,
            {"error": "generation_multipart_invalid"},
        )
        assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(("template", "admitted"), DISPOSITIONS)
def test_a_repeated_or_extended_disposition_parameter_is_refused_by_the_correction_reader(
    template: str, admitted: bool
) -> None:
    parts = [("metadata", "application/json", b"{}"), ("source", PNG, IMAGE_A)]
    dispositions = {
        "metadata": 'name="metadata"; filename="part.bin"',
        "source": template.format(name="source", other="guide"),
    }
    body = raw_form(parts, dispositions)
    content_type = f"multipart/form-data; boundary={BOUNDARY}"
    if admitted:
        assert server_read(content_type, body)[1] == {"source": IMAGE_A}
    else:
        with pytest.raises(ValueError, match="multipart part is invalid"):
            server_read(content_type, body)


# --- the part binding as a property ---------------------------------------------------------


UNIVERSE = ("input_image", *(f"user_reference-{index}" for index in range(5)))
PART_BYTES = {name: still((index * 40, 255 - index * 40, 7)) for index, name in enumerate(UNIVERSE)}


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    has_input=st.booleans(),
    references=st.integers(0, 4),
    data=st.data(),
    order=st.randoms(use_true_random=False),
)
def test_property_parts_bind_by_name_and_return_in_declaration_order(
    tmp_path: Path, has_input: bool, references: int, data: st.DataObject, order: random.Random
) -> None:
    head = ["input_image"] if has_input else []
    names = head + [f"user_reference-{index}" for index in range(references)]
    service = images_service(tmp_path)[0]
    # Labelled double: admission of the input-plus-references combination is covered in
    # test_generation_batch_e1_pipeline.py; this property is only the part binding.
    service._check_request_images = lambda *_args: None  # type: ignore[method-assign]
    try:
        resolved = service._resolve(
            full_submission(
                input_image=RequestImage(sha(PART_BYTES["input_image"]), PNG)
                if has_input
                else None,
                user_references=tuple(
                    RequestImage(sha(PART_BYTES[name]), PNG) for name in names[len(head) :]
                ),
            )
        )
    finally:
        asyncio.run(service.aclose())
    assert request_image_part_names(resolved) == tuple(names)
    sent = data.draw(st.just(set(names)) | st.sets(st.sampled_from(UNIVERSE)))
    arrival = sorted(sent)
    order.shuffle(arrival)
    parts = {name: PART_BYTES[name] for name in arrival}
    media = dict.fromkeys(arrival, PNG)
    if sent == set(names):
        images = request_image_parts(resolved, parts, media, max_image_pixels=64)
        assert images == tuple(PART_BYTES[name] for name in names)
    else:
        with pytest.raises(GenerationPipelineError) as refused:
            request_image_parts(resolved, parts, media, max_image_pixels=64)
        assert refused.value.code == "request_image_parts_mismatch"


# --- the client sends the same parts ----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_http_client_submits_images_the_route_admits(tmp_path: Path) -> None:
    service, _, _ = images_service(tmp_path)
    seen = capture(service)
    submission = full_submission(
        user_references=(
            RequestImage(sha(IMAGE_D), JPEG),
            RequestImage(sha(IMAGE_A), PNG, "hat"),
            RequestImage(sha(IMAGE_C), WEBP),
        ),
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    try:
        await http.start()
        job, created = await http.submit(
            actor_id="ignored",
            idempotency_key="key-1",
            submission=submission,
            images=(IMAGE_D, IMAGE_A, IMAGE_C),
        )
        assert created and job.request_sha256 == service._resolve(submission).sha256()
        assert seen == [(IMAGE_D, IMAGE_A, IMAGE_C)]
        with pytest.raises(GenerationPipelineError) as short:
            await http.submit(
                actor_id="ignored",
                idempotency_key="key-2",
                submission=submission,
                images=(IMAGE_D,),
            )
        assert short.value.code == "request_image_parts_mismatch"
        assert len(seen) == 1  # refused before any request
    finally:
        await http.aclose()
        await service.wait_idle()
        await service.aclose()


def test_the_client_boundary_never_occurs_in_a_part(monkeypatch: pytest.MonkeyPatch) -> None:
    colliding = IMAGE_A[20:44].hex()[:48]
    data = IMAGE_A + colliding.encode("ascii")
    drawn = iter([colliding, "f" * 48])
    monkeypatch.setattr(generation_http_client.secrets, "token_hex", lambda _bytes: next(drawn))
    submission = full_submission(input_image=RequestImage(sha(data), PNG))
    body, content_type = generation_http_client._encode_multipart(submission, b"{}", (data,))
    assert content_type == f"multipart/form-data; boundary={'f' * 48}"
    assert body.count(b"--" + b"f" * 48) == 3


@pytest.mark.parametrize(
    ("submission", "code"),
    [
        (
            full_submission(input_image=RequestImage(sha(IMAGE_A), "image/gif")),
            "input_image_invalid",
        ),
        # Non-ASCII, and a header line break: refused by name, never written into a header.
        (
            full_submission(input_image=RequestImage(sha(IMAGE_A), "image/pngé")),
            "input_image_invalid",
        ),
        (
            full_submission(
                user_references=(RequestImage(sha(IMAGE_A), "image/png\r\nX-Injected: 1"),)
            ),
            "user_references_invalid",
        ),
    ],
    ids=["gif", "non-ascii", "line-break"],
)
@pytest.mark.asyncio
async def test_the_client_refuses_an_unlisted_declared_media_type_before_any_request(
    tmp_path: Path, submission: GenerationSubmission, code: str
) -> None:
    with pytest.raises(GenerationPipelineError) as refused:
        generation_http_client._encode_multipart(submission, b"{}", (IMAGE_A,))
    assert (refused.value.code, refused.value.status) == (code, 400)
    service, _, _ = images_service(tmp_path)
    seen = capture(service)
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    try:
        await http.start()
        with pytest.raises(GenerationPipelineError) as sent:
            await http.submit(
                actor_id="ignored", idempotency_key="k", submission=submission, images=(IMAGE_A,)
            )
        assert sent.value.code == code and seen == []
    finally:
        await http.aclose()
        await service.aclose()


# --- B4: durable request images under ``resume`` (AC-05, AC-10) -----------------------------


V2_IMAGES = (IMAGE_D, IMAGE_A, IMAGE_C)
V2_SUBMISSION = full_submission(
    n=2,
    user_references=(
        RequestImage(sha(IMAGE_D), JPEG),
        RequestImage(sha(IMAGE_A), PNG, "hat"),
        RequestImage(sha(IMAGE_C), WEBP),
    ),
)


async def crashed_v2(tmp_path: Path) -> Any:
    return await crash(
        tmp_path,
        at="plan",
        submission=V2_SUBMISSION,
        images=V2_IMAGES,
        stages=reference_stages(),
        service_kwargs={"request_capabilities": ALL},
    )


@pytest.mark.asyncio
async def test_ac05_request_images_are_stored_and_restored_on_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crashed = await crashed_v2(tmp_path)
    stored = crashed.store.artifacts(crashed.job_id, "request_image")
    assert [(item.ordinal, item.sha256, item.media_type) for item in stored] == [
        (0, sha(IMAGE_D), JPEG),
        (1, sha(IMAGE_A), PNG),
        (2, sha(IMAGE_C), WEBP),
    ]
    restored: list[tuple[bytes, ...]] = []
    original = GenerationPipelineService._restore_request_images

    async def spy(self: GenerationPipelineService, job_id: str, resolved: Any) -> tuple[bytes, ...]:
        images = await original(self, job_id, resolved)
        restored.append(images)
        return images

    monkeypatch.setattr(GenerationPipelineService, "_restore_request_images", spy)
    service, second, _ = await restart(
        crashed, tmp_path, stages=reference_stages(), request_capabilities=ALL
    )
    assert restored == [V2_IMAGES]
    assert second.names()[:2] == ["resume", "plan"]
    assert job_of(crashed).state is GenerationJobState.COMPLETED
    await service.aclose()


def _rewrite(crashed: Any, ordinal: int, *, data: bytes | None, row: dict[str, Any]) -> None:
    """Change a stored request image (labelled: simulates disk tampering or a foreign write)."""

    store = crashed.store
    artifact = store.artifacts(crashed.job_id, "request_image")[ordinal]
    path = store.artifact_root / artifact.relative_path
    if data is None:
        path.unlink()
    else:
        path.write_bytes(data)
    if row:
        assignments = ", ".join(f"{column} = ?" for column in row)
        with sqlite3.connect(store.database_path) as connection:
            connection.execute(
                # Column names come from the fixed parametrize rows above, never from input.
                f"UPDATE generation_artifacts SET {assignments} "
                "WHERE job_id = ? AND kind = 'request_image' AND ordinal = ?",
                (*row.values(), crashed.job_id, ordinal),
            )
        connection.close()


@pytest.mark.parametrize(
    ("ordinal", "data", "row"),
    [
        (0, IMAGE_B, {}),  # bytes changed under the stored digest
        (2, None, {}),  # file missing
        # Store-consistent rows that are not the declaration: another image, another type.
        (1, IMAGE_B, {"sha256": sha(IMAGE_B), "byte_size": len(IMAGE_B)}),
        (0, IMAGE_D, {"media_type": PNG}),
    ],
    ids=["tampered", "missing", "rebound", "media-type"],
)
@pytest.mark.asyncio
async def test_a_request_image_that_no_longer_matches_refuses_the_resume(
    tmp_path: Path, ordinal: int, data: bytes | None, row: dict[str, Any]
) -> None:
    crashed = await crashed_v2(tmp_path)
    _rewrite(crashed, ordinal, data=data, row=row)
    service, second, recovered = await restart(
        crashed, tmp_path, stages=reference_stages(), request_capabilities=ALL
    )
    assert recovered == ((crashed.job_id, GenerationJobState.FAILED, REQUEST_IMAGE_UNAVAILABLE),)
    assert second.names() == []
    assert job_of(crashed).record["failure"] == REQUEST_IMAGE_UNAVAILABLE
    await service.aclose()


@pytest.mark.asyncio
async def test_ac10_a_v2_job_with_images_under_another_configuration_ends_config_changed(
    tmp_path: Path,
) -> None:
    crashed = await crashed_v2(tmp_path)
    service, second, recovered = await restart(
        crashed,
        tmp_path,
        stages=reference_stages(),
        config_sha256="e" * 64,
        request_capabilities=ALL,
    )
    assert recovered == ((crashed.job_id, GenerationJobState.FAILED, "config_changed"),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_request_images_are_not_stored_under_the_fail_policy(tmp_path: Path) -> None:
    stages = reference_stages()
    service, _, store = make_service(tmp_path, stages, request_capabilities=ALL)
    job, created = await service.submit(
        actor_id="a", idempotency_key="k", submission=V2_SUBMISSION, images=V2_IMAGES
    )
    assert created
    await service.wait_idle()
    assert store.artifacts(job.job_id, "request_image") == ()
    assert store.artifacts(job.job_id, "request") == ()
    await service.aclose()
