"""Synthetic first-request probes for the cold-start harness (S6; R-254, R-261).

A probe file is a project-local JSON document that names one request path and describes its body.
Every image is generated here from a closed set of generators, so a probe never carries a private
or user image, a credential or a downloaded file; the document must say ``"synthetic": true``.

::

    {"label": "...", "synthetic": true, "path": "/v1/embeddings",
     "images": {"source": {"kind": "uniform_png", "width": 512, "height": 512}},
     "json": {"model": "m", "input": ["@image:source"]}}                    # JSON body
     "parts": [{"name": "image[]", "filename": "source.png", "content_type": "image/png",
                "image": "source"}, {"name": "prompt", "text": "..."}]      # multipart body

Placeholders inside JSON strings (an exact match of the whole string): ``@image:NAME`` becomes a
PNG data URI and ``@sha256:NAME`` the hex digest of the generated PNG. The probe path must be
project-local (containment is checked after resolving links) and may not be a signal or drain
route. The hash of the probe file and of the built body are both reported.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.service_drain import DRAIN_PATH

# Parser-bound: largest probe document read, generated image side and pixel count, and part count.
MAX_PROBE_DOCUMENT_BYTES = 262_144
MAX_GENERATED_SIDE = 8_192
MAX_GENERATED_PIXELS = 16_777_216
MAX_PARTS = 16
_RESERVED_PATHS = frozenset({"/health", "/ready", DRAIN_PATH, "/v1/service-info", "/metrics"})
_NAME = re.compile(r"[A-Za-z0-9_.\[\]-]{1,64}")
_IMAGE_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_PLACEHOLDER = re.compile(r"@(image|sha256):([a-z][a-z0-9_]{0,31})")
_FILENAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_MEDIA = re.compile(r"[a-z]+/[a-z0-9.+-]+")
# Safety-bound: the fill of every generated image is a neutral grey; it carries no content.
_FILL = (128, 128, 128)

Generator = Literal["uniform_png", "text_png", "alpha_mask_png"]


class ProbeError(ValueError):
    """A probe file or description that the harness refuses."""


@dataclass(frozen=True, slots=True)
class Probe:
    """The labelled first request, with the hashes that bind it into the report."""

    label: str
    method: Literal["POST"]
    path: str
    content_type: str
    body: bytes
    file_sha256: str

    @property
    def body_sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()


def _png(image: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _dimension(spec: dict[str, Any], key: str) -> int:
    value = spec.get(key)
    if type(value) is not int or not 1 <= value <= MAX_GENERATED_SIDE:
        raise ProbeError("image dimension is invalid")
    return value


def generate_image(spec: object) -> bytes:
    """Build one synthetic PNG from a closed generator description; refuse anything else."""
    from PIL import Image, ImageDraw

    if not isinstance(spec, dict):
        raise ProbeError("image spec is invalid")
    kind = spec.get("kind")
    width = _dimension(spec, "width")
    height = _dimension(spec, "height")
    if width * height > MAX_GENERATED_PIXELS:
        raise ProbeError("image is too large")
    if kind == "uniform_png" and set(spec) == {"kind", "width", "height"}:
        return _png(Image.new("RGB", (width, height), _FILL))
    if kind == "text_png" and set(spec) == {"kind", "width", "height", "text"}:
        text = spec["text"]
        if not isinstance(text, str) or not text.isascii() or not 1 <= len(text) <= 64:
            raise ProbeError("image text is invalid")
        image = Image.new("RGB", (width, height), (255, 255, 255))
        ImageDraw.Draw(image).text((8, height // 2 - 6), text, fill=(0, 0, 0))
        return _png(image)
    if kind == "alpha_mask_png" and set(spec) == {"kind", "width", "height", "box"}:
        box = spec["box"]
        if (
            not isinstance(box, list)
            or len(box) != 4
            or any(type(item) is not int for item in box)
            or not 0 <= box[0] < box[2] <= width
            or not 0 <= box[1] < box[3] <= height
        ):
            raise ProbeError("mask box is invalid")
        # The OpenAI wire mask: opaque everywhere except the editable (transparent) box.
        image = Image.new("RGBA", (width, height), (0, 0, 0, 255))
        image.paste((0, 0, 0, 0), tuple(box))
        return _png(image)
    raise ProbeError("image generator is unknown")


def _substitute(value: Any, images: dict[str, bytes]) -> Any:
    if isinstance(value, str):
        match = _PLACEHOLDER.fullmatch(value)
        if match is None:
            return value
        data = images.get(match.group(2))
        if data is None:
            raise ProbeError("placeholder names no image")
        if match.group(1) == "sha256":
            return hashlib.sha256(data).hexdigest()
        return "data:image/png;base64," + base64.b64encode(data).decode("ascii")
    if isinstance(value, list):
        return [_substitute(item, images) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, images) for key, item in value.items()}
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    raise ProbeError("json value is invalid")


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def build_multipart(parts: list[tuple[str, str | None, str | None, bytes]]) -> tuple[bytes, str]:
    """Encode parts with a boundary derived from their bytes (reproducible, never reused)."""
    digest = hashlib.sha256()
    for name, filename, media, data in parts:
        digest.update(repr((name, filename, media)).encode() + data)
    boundary = "cold-start-" + digest.hexdigest()[:32]
    chunks = []
    for name, filename, media, data in parts:
        disposition = f'form-data; name="{name}"'
        if filename is not None:
            disposition += f'; filename="{filename}"'
        head = f"--{boundary}\r\nContent-Disposition: {disposition}\r\n"
        if media is not None:
            head += f"Content-Type: {media}\r\n"
        chunks.append((head + "\r\n").encode() + data + b"\r\n")
    body = b"".join(chunks) + f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def _part(entry: object, images: dict[str, bytes]) -> tuple[str, str | None, str | None, bytes]:
    if not isinstance(entry, dict):
        raise ProbeError("part is invalid")
    name = entry.get("name")
    content = [key for key in ("text", "json", "image") if key in entry]
    allowed = {"name", "filename", "content_type", *content}
    if (
        not isinstance(name, str)
        or _NAME.fullmatch(name) is None
        or len(content) != 1
        or set(entry) - allowed
    ):
        raise ProbeError("part is invalid")
    filename = entry.get("filename")
    media = entry.get("content_type")
    if filename is not None and (
        not isinstance(filename, str) or not _FILENAME.fullmatch(filename)
    ):
        raise ProbeError("part filename is invalid")
    if media is not None and (not isinstance(media, str) or not _MEDIA.fullmatch(media)):
        raise ProbeError("part media type is invalid")
    if content[0] == "text":
        # A text field carries no media type: the Images Edit parser refuses one.
        text = entry["text"]
        if not isinstance(text, str) or media is not None or "\x00" in text:
            raise ProbeError("text part is invalid")
        return name, None, None, text.encode()
    if content[0] == "json":
        return (
            name,
            filename,
            media or "application/json",
            _json_bytes(_substitute(entry["json"], images)),
        )
    image = entry["image"]
    if not isinstance(image, str) or image not in images:
        raise ProbeError("part names no image")
    return name, filename, media or "image/png", images[image]


def read_probe(project_root: Path, probe_path: Path) -> Probe:
    """Read and build one probe; any malformed or out-of-root input raises :class:`ProbeError`."""
    try:
        path = ProjectPaths(project_root).resolve(
            probe_path, approved_directories=None, require_exists=True
        )
        if path.stat().st_size > MAX_PROBE_DOCUMENT_BYTES:
            raise ProbeError("probe file is too large")
        raw = path.read_bytes()
        document = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
    except (OSError, ValueError, RecursionError, ProjectPathError) as error:
        raise ProbeError("probe file is unreadable") from error
    if not isinstance(document, dict):
        raise ProbeError("probe is invalid")
    body_key = "json" if "json" in document else "parts"
    if set(document) != {"label", "synthetic", "path", "images", body_key} or (
        ("json" in document) == ("parts" in document)
    ):
        raise ProbeError("probe keys are invalid")
    label, route, specs = document["label"], document["path"], document["images"]
    if (
        document["synthetic"] is not True
        or not isinstance(label, str)
        or not label.strip()
        or not isinstance(route, str)
        or not route.startswith("/")
        or route in _RESERVED_PATHS
        or "?" in route
        or "#" in route
        or not isinstance(specs, dict)
        or any(_IMAGE_NAME.fullmatch(name) is None for name in specs)
    ):
        raise ProbeError("probe fields are invalid")
    images = {name: generate_image(spec) for name, spec in specs.items()}
    if body_key == "json":
        body, content_type = _json_bytes(_substitute(document["json"], images)), "application/json"
    else:
        parts = document["parts"]
        if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
            raise ProbeError("parts are invalid")
        body, content_type = build_multipart([_part(entry, images) for entry in parts])
    return Probe(label, "POST", route, content_type, body, hashlib.sha256(raw).hexdigest())


__all__ = [
    "MAX_GENERATED_PIXELS",
    "MAX_GENERATED_SIDE",
    "MAX_PARTS",
    "MAX_PROBE_DOCUMENT_BYTES",
    "Probe",
    "ProbeError",
    "build_multipart",
    "generate_image",
    "read_probe",
]
