"""Cold-start probes: the committed synthetic probes parse for their service, bad probes refuse."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from starlette.requests import Request

from image_correction.cold_start_harness import load_profile
from image_correction.cold_start_probe import (
    MAX_GENERATED_PIXELS,
    MAX_GENERATED_SIDE,
    MAX_PARTS,
    MAX_PROBE_DOCUMENT_BYTES,
    ProbeError,
    build_multipart,
    generate_image,
    read_probe,
)
from image_correction.images_edit_endpoint import IMAGES_EDIT_PATH, ImagesEditLimits

ROOT = Path(__file__).resolve().parents[2]
PROBES = Path("tests/fixtures/cold_start_probes")
DATA_URI = re.compile(r"data:image/png;base64,([A-Za-z0-9+/=]+)")


def png_of(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def data_uri_image(value: str) -> Image.Image:
    import base64

    match = DATA_URI.fullmatch(value)
    assert match is not None
    return png_of(base64.b64decode(match.group(1), validate=True))


def request_of(body: bytes, content_type: str) -> Request:
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    headers = [
        (b"content-type", content_type.encode()),
        (b"content-length", str(len(body)).encode()),
    ]
    return Request({"type": "http", "method": "POST", "path": "/", "headers": headers}, receive)


@pytest.mark.parametrize(
    "profile",
    [
        "configs/services/dino.example.yaml",
        "configs/services/dino-dev-8gb.example.yaml",
        "configs/services/dino-h200.example.yaml",
    ],
)
def test_the_dino_probe_parses_for_every_dino_profile(profile: str) -> None:
    from image_correction.dino_server import DinoRequest

    probe = read_probe(ROOT, PROBES / "dino.json")
    settings = load_profile("dino", Path(profile), ROOT).settings.dino
    assert probe.path == "/v1/embeddings"
    request = DinoRequest.model_validate(json.loads(probe.body))
    assert request.model == settings.model
    assert request.dimensions is None
    assert isinstance(request.input, list)
    assert 1 <= len(request.input) <= settings.max_images_per_request
    for value in request.input:
        width, height = data_uri_image(value).size
        assert width * height <= settings.max_image_pixels


@pytest.mark.parametrize(
    ("name", "profile"),
    [("embedding-gemma2.json", "configs/services/embedding-gemma2.example.yaml")],
)
def test_the_embedding_probe_parses_for_its_profile(name: str, profile: str) -> None:
    from image_correction.embedding_server import EmbeddingHttpRequest

    probe = read_probe(ROOT, PROBES / name)
    engine = load_profile("embedding", Path(profile), ROOT).settings.embedding.engine
    request = EmbeddingHttpRequest.model_validate(json.loads(probe.body))
    assert probe.path == "/v1/embeddings"
    assert request.model == engine.model
    assert request.dimensions is None
    assert request.messages is None
    assert request.input


@pytest.mark.parametrize(
    "profile",
    [
        "configs/services/ocr-paddle-dev-8gb.example.yaml",
        "configs/services/ocr-paddle-h200.example.yaml",
    ],
)
def test_the_ocr_probe_parses_for_its_profiles(profile: str) -> None:
    from image_correction.ocr_contracts import parse_ocr_request

    probe = read_probe(ROOT, PROBES / "ocr-paddle.json")
    settings = load_profile("ocr", Path(profile), ROOT).settings.ocr
    request = parse_ocr_request(probe.body)
    assert probe.path == "/v1/ocr"
    assert request.model == settings.model
    assert len(request.images) >= 1
    for value in request.images:
        data_uri_image(value)
    assert len(probe.body) <= settings.api.max_request_bytes


def test_the_vlm_probe_passes_the_gateway_request_policy() -> None:
    from image_correction.vlm_gateway import gateway_request_policy, validate_gateway_request

    probe = read_probe(ROOT, PROBES / "vlm.json")
    vision = load_profile("vlm", Path("configs/services/vlm.example.yaml"), ROOT).settings.vision
    assert probe.path == "/v1/chat/completions"
    forwarded = validate_gateway_request(probe.body, gateway_request_policy(vision))
    assert json.loads(forwarded)["model"] == vision.model_alias
    assert len(probe.body) <= vision.service.max_request_bytes


async def test_the_sam3_probe_parses_for_the_sam3_service() -> None:
    from image_correction.sam3_service import (
        _parse_request_metadata,
        _read_multipart_request,
        _validate_wire_image,
    )

    probe = read_probe(ROOT, PROBES / "sam3.json")
    segmentation = load_profile(
        "sam3", Path("configs/services/sam3.example.yaml"), ROOT
    ).settings.segmentation
    assert probe.path == "/v1/segment"
    config = SimpleNamespace(
        max_request_body_bytes=segmentation.max_request_body_bytes,
        max_image_bytes=segmentation.max_image_bytes,
    )
    metadata, image, media = await _read_multipart_request(
        request_of(probe.body, probe.content_type), config
    )
    request = _parse_request_metadata(metadata)
    _validate_wire_image(request, image, media, segmentation.max_image_pixels)
    assert request.image_sha256 == hashlib.sha256(image).hexdigest()
    assert request.timeout_seconds <= segmentation.end_to_end_deadline_seconds


@pytest.mark.parametrize(
    ("name", "profile", "model_id", "backend"),
    [
        (
            "editor-sdxl.json",
            "configs/services/editor-sdxl.example.yaml",
            "sdxl-inpaint-0.1",
            "sdxl_inpainting",
        ),
        (
            "editor-flux2.json",
            "configs/flux2-klein-native-mask.example.yaml",
            "flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
            "flux2_klein_native_mask",
        ),
    ],
)
async def test_the_editor_probes_parse_for_their_images_edit_service(
    name: str, profile: str, model_id: str, backend: str
) -> None:
    from image_correction.flux2_editor import FLUX2_MODEL_ID
    from image_correction.images_edit_endpoint import read_images_edit_upload
    from image_correction.local_editor import SDXL_MODEL_ID

    assert model_id in {SDXL_MODEL_ID, FLUX2_MODEL_ID}
    probe = read_probe(ROOT, PROBES / name)
    editor = load_profile("editor", Path(profile), ROOT).settings.editor
    local = next(
        item
        for item in [*editor.local_services.values(), editor.local]
        if item is not None and item.backend == backend
    )
    assert probe.path == IMAGES_EDIT_PATH
    upload = await read_images_edit_upload(
        request_of(probe.body, probe.content_type),
        ImagesEditLimits(local.max_image_bytes, local.max_request_body_bytes, 2),
    )
    fields = upload.fields
    assert fields["model"] == model_id
    assert fields["prompt"].strip()
    assert {"seed", "strength"} <= set(local.images_edit.extension_fields)
    assert len(upload.images) == 1
    assert upload.mask is not None
    source = png_of(upload.images[0][1])
    mask = png_of(upload.mask[1])
    width, height = source.size
    assert fields["size"] == f"{width}x{height}"
    assert mask.size == source.size
    assert local.images_edit.mask_encoding == "openai_alpha"
    assert mask.mode == "RGBA"
    assert mask.getpixel((width // 2, height // 2))[3] == 0
    assert mask.getpixel((0, 0))[3] == 255
    assert local.source_min_side <= min(width, height)
    assert max(width, height) <= local.source_max_side
    assert width * height <= local.source_max_pixels
    assert width % local.source_size_multiple == 0
    assert height % local.source_size_multiple == 0
    assert len(probe.body) <= local.max_request_body_bytes


def test_every_committed_probe_is_synthetic_and_bound_by_its_file_hash() -> None:
    files = sorted((ROOT / PROBES).glob("*.json"))
    assert len(files) >= 7
    for file in files:
        probe = read_probe(ROOT, PROBES / file.name)
        document = json.loads(file.read_text(encoding="utf-8"))
        assert document["synthetic"] is True
        assert probe.file_sha256 == hashlib.sha256(file.read_bytes()).hexdigest()
        assert probe.body_sha256 == hashlib.sha256(probe.body).hexdigest()
        # Reading twice builds the same bytes: the report binds a reproducible request.
        again = read_probe(ROOT, PROBES / file.name)
        assert again.body == probe.body
        assert again.content_type == probe.content_type
        assert b"@image:" not in probe.body
        assert b"@sha256:" not in probe.body


def write_probe(root: Path, **override: Any) -> Path:
    (root / "runs").mkdir(exist_ok=True)
    document: dict[str, Any] = {
        "label": "unit",
        "synthetic": True,
        "path": "/v1/embeddings",
        "images": {"source": {"kind": "uniform_png", "width": 8, "height": 8}},
        "json": {"model": "m", "input": ["@image:source"], "digest": "@sha256:source"},
    }
    document.update(override)
    document = {key: value for key, value in document.items() if value is not None}
    path = root / "runs" / "probe.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_placeholders_become_a_data_uri_and_the_digest_of_the_same_image(tmp_path: Path) -> None:
    probe = read_probe(tmp_path, write_probe(tmp_path))
    body = json.loads(probe.body)
    image = data_uri_image(body["input"][0])
    assert image.size == (8, 8)
    import base64

    raw = base64.b64decode(body["input"][0].split(",", 1)[1])
    assert body["digest"] == hashlib.sha256(raw).hexdigest()
    assert probe.content_type == "application/json"


@pytest.mark.parametrize(
    "override",
    [
        {"synthetic": False},
        {"synthetic": "yes"},
        {"synthetic": None},
        {"path": "v1/embeddings"},
        {"path": "/health"},
        {"path": "/ready"},
        {"path": "/v1/drain"},
        {"path": "/v1/service-info"},
        {"path": "/metrics"},
        {"path": "/v1/x?y=1"},
        {"path": 7},
        {"label": ""},
        {"label": "  "},
        {"label": 7},
        {"extra": "x"},
        {"images": None},
        {"images": {"Bad": {"kind": "uniform_png", "width": 8, "height": 8}}},
        {"images": {"source": {"kind": "photo", "width": 8, "height": 8}}},
        {"images": {"source": {"kind": "uniform_png", "width": 0, "height": 8}}},
        {"images": {"source": {"kind": "uniform_png", "width": True, "height": 8}}},
        {"images": {"source": {"kind": "uniform_png", "width": 8, "height": 8, "path": "x"}}},
        {"images": {"source": "/some/private.png"}},
        {"json": {"input": "@image:absent"}},
        {"json": None, "parts": []},
        {"parts": [{"name": "a", "text": "x"}]},
    ],
)
def test_an_unsafe_or_malformed_probe_is_refused(tmp_path: Path, override: dict[str, Any]) -> None:
    path = write_probe(tmp_path, **override)
    with pytest.raises(ProbeError):
        read_probe(tmp_path, path)


def test_a_probe_outside_the_project_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = write_probe(tmp_path)
    for candidate in (
        outside,
        Path("..") / "runs" / "probe.json",
        root / ".." / "runs" / "probe.json",
    ):
        with pytest.raises(ProbeError):
            read_probe(root, candidate)


@pytest.mark.skipif(os.name == "nt", reason="creating a directory link needs a privilege here")
def test_a_link_out_of_the_project_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    (root / "runs").mkdir(parents=True)
    outside = write_probe(tmp_path)
    (root / "runs" / "link.json").symlink_to(outside)
    with pytest.raises(ProbeError):
        read_probe(root, Path("runs/link.json"))


def test_a_missing_corrupt_or_oversized_probe_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "bad.json").write_text("{", encoding="utf-8")
    (tmp_path / "runs" / "list.json").write_text("[]", encoding="utf-8")
    (tmp_path / "runs" / "big.json").write_bytes(b" " * (MAX_PROBE_DOCUMENT_BYTES + 1))
    (tmp_path / "runs" / "binary.json").write_bytes(b"\xff\xfe")
    for name in ("bad.json", "list.json", "big.json", "binary.json", "absent.json"):
        with pytest.raises(ProbeError):
            read_probe(tmp_path, Path("runs") / name)


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "uniform_png", "width": MAX_GENERATED_SIDE + 1, "height": 8},
        {"kind": "uniform_png", "width": MAX_GENERATED_SIDE, "height": MAX_GENERATED_SIDE},
        {"kind": "text_png", "width": 8, "height": 8, "text": "é"},
        {"kind": "text_png", "width": 8, "height": 8, "text": ""},
        {"kind": "text_png", "width": 8, "height": 8, "text": "x" * 65},
        {"kind": "text_png", "width": 8, "height": 8},
        {"kind": "alpha_mask_png", "width": 8, "height": 8, "box": [0, 0, 9, 8]},
        {"kind": "alpha_mask_png", "width": 8, "height": 8, "box": [4, 4, 4, 8]},
        {"kind": "alpha_mask_png", "width": 8, "height": 8, "box": [0, 0, 8]},
        {"kind": "alpha_mask_png", "width": 8, "height": 8, "box": [0, 0, 8.0, 8]},
        {"kind": "alpha_mask_png", "width": 8, "height": 8},
        "uniform_png",
        None,
    ],
)
def test_the_image_generators_refuse_anything_outside_their_closed_description(spec: Any) -> None:
    assert MAX_GENERATED_PIXELS < MAX_GENERATED_SIDE * MAX_GENERATED_SIDE
    with pytest.raises(ProbeError):
        generate_image(spec)


@given(width=st.integers(1, 64), height=st.integers(1, 64))
def test_property_a_generated_image_has_the_requested_geometry(width: int, height: int) -> None:
    uniform = png_of(generate_image({"kind": "uniform_png", "width": width, "height": height}))
    assert uniform.size == (width, height)
    assert uniform.format == "PNG"
    mask = png_of(
        generate_image(
            {"kind": "alpha_mask_png", "width": width, "height": height, "box": [0, 0, 1, 1]}
        )
    )
    assert mask.size == (width, height)
    assert mask.getpixel((0, 0))[3] == 0


def test_the_multipart_body_is_reproducible_and_its_boundary_is_never_in_a_part() -> None:
    parts = [("a", None, None, b"one"), ("b", "f.png", "image/png", b"\x89PNG\r\n")]
    body, content_type = build_multipart(parts)
    assert build_multipart(parts) == (body, content_type)
    boundary = content_type.split("boundary=")[1]
    assert re.fullmatch(r"[0-9A-Za-z'()+_,./:=?-]{1,70}", boundary)
    assert body.count(f"--{boundary}".encode()) == len(parts) + 1
    assert build_multipart([("a", None, None, b"two")])[1] != content_type


@pytest.mark.parametrize(
    "parts",
    [
        [],
        "x",
        [7],
        [{"name": "a"}],
        [{"name": "a", "text": "x", "json": {}}],
        [{"name": "a b", "text": "x"}],
        [{"name": "a", "text": "x", "content_type": "text/plain"}],
        [{"name": "a", "text": 7}],
        [{"name": "a", "text": "x\u0000"}],
        [{"name": "a", "image": "absent"}],
        [{"name": "a", "image": "source", "filename": "../x.png"}],
        [{"name": "a", "image": "source", "content_type": "not a media type"}],
        [{"name": "a", "image": "source", "extra": 1}],
        [{"name": "a", "text": "x"}] * (MAX_PARTS + 1),
    ],
)
def test_malformed_multipart_parts_are_refused(tmp_path: Path, parts: Any) -> None:
    path = write_probe(tmp_path, json=None, parts=parts)
    with pytest.raises(ProbeError):
        read_probe(tmp_path, path)


MUTATIONS = [
    ("synthetic", [False, None, 1, "true"]),
    ("path", ["", "/", "health", "/ready", 3, None]),
    ("images", [[], "x", None, 3]),
    ("label", ["", None, 3]),
    ("json", [None, "x", [], 5]),
]


@given(index=st.integers(0, len(MUTATIONS) - 1), pick=st.integers(0, 5), drop=st.booleans())
def test_property_a_mutated_probe_is_built_or_refused_never_crashes(
    tmp_path_factory: pytest.TempPathFactory, index: int, pick: int, drop: bool
) -> None:
    root = tmp_path_factory.mktemp("probe")
    key, values = MUTATIONS[index]
    path = write_probe(root)
    document = json.loads(path.read_text(encoding="utf-8"))
    if drop:
        document.pop(key, None)
    else:
        document[key] = values[pick % len(values)]
    path.write_text(json.dumps(document), encoding="utf-8")
    try:
        read_probe(root, path)
    except ProbeError:
        return
