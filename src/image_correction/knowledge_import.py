"""Bounded, fail-closed validation for versioned JSONL knowledge bundles."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import stat
import warnings
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import MappingProxyType
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.knowledge_contracts import (
    AssetPayload,
    AssetRegionPayload,
    ConflictPayload,
    KnowledgeContractError,
    KnowledgeRecord,
    validate_hierarchy_acyclic,
    validate_knowledge_links,
    validate_revision_chains,
)
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.wait_limits import bounded_ssize

_NETWORK_LOCATOR = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_HASH_READ_CHUNK_BYTES = 1_048_576
_MAX_JSON_NESTING = 128
STRUCTURALLY_VALIDATED_MEDIA_TYPES = frozenset(
    {"application/json", "image/jpeg", "image/png", "image/webp", "text/plain"}
)


class KnowledgeImportError(ValueError):
    """Raised when untrusted import content cannot be validated safely."""


class KnowledgeImagePixelBoundError(KnowledgeImportError):
    """An image is well-formed so far but exceeds the configured pixel bound.

    It is a size-policy result, not corruption: the automatic bundle route drops only the
    candidate (decision D7), while every other caller still sees a ``KnowledgeImportError``.
    """


class KnowledgeImportLimits(BaseModel):
    """Injected bounds for one JSONL and optional ZIP validation operation."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    max_jsonl_bytes: StrictInt = Field(gt=0)
    max_line_bytes: StrictInt = Field(gt=0)
    max_records: StrictInt = Field(gt=0)
    max_archive_bytes: StrictInt = Field(gt=0)
    max_archive_members: StrictInt = Field(gt=0)
    max_archive_uncompressed_bytes: StrictInt = Field(gt=0)
    max_asset_bytes: StrictInt = Field(gt=0)
    max_total_asset_bytes: StrictInt = Field(gt=0)
    max_compression_ratio: StrictFloat = Field(ge=1.0)
    max_image_pixels: StrictInt = Field(gt=0)
    allowed_media_types: tuple[str, ...] = Field(min_length=1)

    @field_validator("allowed_media_types")
    @classmethod
    def validate_media_types(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("allowed media types must be unique")
        unsupported = set(value).difference(STRUCTURALLY_VALIDATED_MEDIA_TYPES)
        if unsupported:
            raise ValueError("allowed media types include a type without structural validation")
        return value


@dataclass(frozen=True, slots=True)
class ValidatedAsset:
    """One hash- and media-verified immutable asset from an import bundle."""

    bundle_path: str
    sha256: str
    content_type: str
    data: bytes
    raster: ValidatedRaster | None = None


@dataclass(frozen=True, slots=True)
class ValidatedKnowledgeImport:
    """Fully validated records and asset bytes ready for one store transaction."""

    records: tuple[KnowledgeRecord, ...]
    assets: Mapping[str, ValidatedAsset]
    jsonl_sha256: str
    archive_sha256: str | None


class KnowledgeImportValidator:
    """Validate project-local JSONL and ZIP inputs without activating records."""

    def __init__(
        self,
        project_root: str | Path,
        limits: KnowledgeImportLimits,
    ) -> None:
        self._project_root = resolve_project_root(project_root)
        self._limits = limits

    def validate(
        self,
        jsonl_path: str | Path,
        asset_bundle_path: str | Path | None,
    ) -> ValidatedKnowledgeImport:
        """Return an immutable validated batch; this method performs no store mutation."""

        jsonl = self._resolve_input(jsonl_path, label="knowledge JSONL")
        records, jsonl_sha256 = self._read_records(jsonl)
        asset_payloads = tuple(
            record.payload for record in records if isinstance(record.payload, AssetPayload)
        )
        if asset_payloads and asset_bundle_path is None:
            raise KnowledgeImportError("asset records require an asset bundle")
        if not asset_payloads and asset_bundle_path is not None:
            raise KnowledgeImportError("an asset bundle may not contain unreferenced content")

        assets: Mapping[str, ValidatedAsset] = MappingProxyType({})
        archive_sha256: str | None = None
        if asset_bundle_path is not None:
            archive = self._resolve_input(asset_bundle_path, label="asset bundle")
            assets, archive_sha256 = self._read_assets(archive, asset_payloads)
        return ValidatedKnowledgeImport(
            records=records,
            assets=assets,
            jsonl_sha256=jsonl_sha256,
            archive_sha256=archive_sha256,
        )

    def _resolve_input(self, supplied: str | Path, *, label: str) -> Path:
        text = str(supplied)
        if _NETWORK_LOCATOR.match(text) or text.startswith(("//", "\\\\")):
            raise KnowledgeImportError(f"{label} may not be a network locator")
        try:
            resolved = resolve_project_path(
                self._project_root,
                supplied,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise KnowledgeImportError(f"{label} must remain inside the project root") from error
        if not resolved.is_file():
            raise KnowledgeImportError(f"{label} must be a regular file")
        return resolved

    def _read_records(self, path: Path) -> tuple[tuple[KnowledgeRecord, ...], str]:
        size = path.stat().st_size
        if size == 0 or size > self._limits.max_jsonl_bytes:
            raise KnowledgeImportError("knowledge JSONL violates the configured byte bound")

        digest = hashlib.sha256()
        records: list[KnowledgeRecord] = []
        with path.open("rb") as stream:
            for line_number, raw_line in enumerate(stream, start=1):
                digest.update(raw_line)
                if len(raw_line) > self._limits.max_line_bytes:
                    raise KnowledgeImportError("knowledge JSONL line exceeds the configured bound")
                if len(records) >= self._limits.max_records:
                    raise KnowledgeImportError(
                        "knowledge JSONL exceeds the configured record bound"
                    )
                if not raw_line.strip():
                    raise KnowledgeImportError("knowledge JSONL may not contain blank lines")
                try:
                    parsed = loads_bounded(
                        raw_line.decode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH
                    )
                    record = KnowledgeRecord.model_validate(parsed)
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                    raise KnowledgeImportError(
                        f"knowledge JSONL record {line_number} is invalid"
                    ) from error
                records.append(record)
        if not records:
            raise KnowledgeImportError("knowledge JSONL must contain at least one record")
        if any(isinstance(r.payload, (AssetRegionPayload, ConflictPayload)) for r in records):
            raise KnowledgeImportError("curation records require the dedicated curator routes")
        try:
            validate_revision_chains(records)
            current = _current_import_revisions(records)
            validate_hierarchy_acyclic(current)
            validate_knowledge_links(current)
        except KnowledgeContractError as error:
            raise KnowledgeImportError(str(error)) from error
        return tuple(records), digest.hexdigest()

    def _read_assets(
        self,
        path: Path,
        payloads: tuple[AssetPayload, ...],
    ) -> tuple[Mapping[str, ValidatedAsset], str]:
        archive_size = path.stat().st_size
        if archive_size == 0 or archive_size > self._limits.max_archive_bytes:
            raise KnowledgeImportError("asset bundle violates the configured archive byte bound")
        if not zipfile.is_zipfile(path):
            raise KnowledgeImportError("asset bundle must be a valid ZIP archive")

        expected: dict[str, AssetPayload] = {}
        for payload in payloads:
            prior = expected.get(payload.bundle_path)
            if prior is not None and (
                prior.asset.sha256 != payload.asset.sha256
                or prior.asset.content_type != payload.asset.content_type
            ):
                raise KnowledgeImportError("one bundle path has conflicting asset metadata")
            expected[payload.bundle_path] = payload

        validated: dict[str, ValidatedAsset] = {}
        archive_digest = _sha256_file(path)
        total_uncompressed = 0
        total_materialized = 0
        try:
            with zipfile.ZipFile(path, "r") as archive:
                members = archive.infolist()
                if len(members) > self._limits.max_archive_members:
                    raise KnowledgeImportError("asset bundle exceeds the configured member bound")
                names: set[str] = set()
                for info in members:
                    if info.is_dir():
                        raise KnowledgeImportError(
                            "asset bundle directory entries are not permitted"
                        )
                    name = _validate_member_name(info.filename)
                    if name in names:
                        raise KnowledgeImportError("asset bundle member names must be unique")
                    names.add(name)
                    if _zip_member_is_symlink(info):
                        raise KnowledgeImportError("asset bundle symlinks are not permitted")
                    if info.flag_bits & 0x1:
                        raise KnowledgeImportError("encrypted asset bundle members are unsupported")
                    if info.file_size > self._limits.max_asset_bytes:
                        raise KnowledgeImportError("asset exceeds the configured byte bound")
                    total_uncompressed += info.file_size
                    if total_uncompressed > self._limits.max_archive_uncompressed_bytes:
                        raise KnowledgeImportError(
                            "asset bundle exceeds the configured expansion bound"
                        )
                    ratio = info.file_size / max(info.compress_size, 1)
                    if ratio > self._limits.max_compression_ratio:
                        raise KnowledgeImportError(
                            "asset bundle member exceeds the configured expansion ratio"
                        )
                    expected_payload = expected.get(name)
                    if expected_payload is None:
                        raise KnowledgeImportError("asset bundle contains an unreferenced member")
                    with archive.open(info, "r") as member:
                        data = member.read(bounded_ssize(self._limits.max_asset_bytes + 1))
                    if len(data) != info.file_size or len(data) > self._limits.max_asset_bytes:
                        raise KnowledgeImportError("asset content violates its declared size")
                    total_materialized += len(data)
                    if total_materialized > self._limits.max_total_asset_bytes:
                        raise KnowledgeImportError(
                            "assets exceed the configured aggregate byte bound"
                        )
                    raster = (
                        validate_raster_image(data, max_image_pixels=self._limits.max_image_pixels)
                        if _raster_format(data) is not None
                        else None
                    )
                    content_type = (
                        raster.media_type
                        if raster is not None
                        else _detect_content_type(
                            data, max_image_pixels=self._limits.max_image_pixels
                        )
                    )
                    if content_type not in self._limits.allowed_media_types:
                        raise KnowledgeImportError("asset media type is not allowed")
                    if content_type != expected_payload.asset.content_type:
                        raise KnowledgeImportError("asset media type does not match its record")
                    digest = hashlib.sha256(data).hexdigest()
                    if not hmac.compare_digest(digest, expected_payload.asset.sha256):
                        raise KnowledgeImportError("asset hash does not match its record")
                    validated[name] = ValidatedAsset(
                        bundle_path=name,
                        sha256=digest,
                        content_type=content_type,
                        data=data,
                        raster=raster,
                    )
        except (OSError, zipfile.BadZipFile, RuntimeError) as error:
            if isinstance(error, KnowledgeImportError):
                raise
            raise KnowledgeImportError("asset bundle could not be read safely") from error

        if set(validated) != set(expected):
            raise KnowledgeImportError("asset bundle is missing a referenced member")
        return MappingProxyType(validated), archive_digest


def _current_import_revisions(records: list[KnowledgeRecord]) -> tuple[KnowledgeRecord, ...]:
    current: dict[str, KnowledgeRecord] = {}
    for record in records:
        prior = current.get(record.record_id)
        if prior is None or record.revision_number > prior.revision_number:
            current[record.record_id] = record
    return tuple(current.values())


def _validate_member_name(value: str) -> str:
    if not value or "\\" in value or _NETWORK_LOCATOR.match(value):
        raise KnowledgeImportError("asset bundle member path is unsafe")
    if PureWindowsPath(value).drive:
        raise KnowledgeImportError("asset bundle member path is drive-qualified")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise KnowledgeImportError("asset bundle member path is unsafe")
    normalized = path.as_posix()
    if normalized != value:
        raise KnowledgeImportError("asset bundle member path is not canonical")
    return normalized


def _zip_member_is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_IFMT(info.external_attr >> 16) == stat.S_IFLNK


def _detect_content_type(data: bytes, *, max_image_pixels: int) -> str:
    if _raster_format(data) is not None:
        return validate_raster_image(data, max_image_pixels=max_image_pixels).media_type
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if b"\x00" in data:
        return "application/octet-stream"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "application/octet-stream"
    if _is_valid_json(text):
        return "application/json"
    return "text/plain"


RasterMediaType = Literal["image/jpeg", "image/png", "image/webp"]


@dataclass(frozen=True, slots=True)
class ValidatedRaster:
    """A structurally decoded single-frame raster and its validated geometry."""

    media_type: RasterMediaType
    width: int
    height: int


# Protocol-bound: magic prefixes of the raster formats with a structural validator.
_RASTER_FORMATS: tuple[tuple[RasterMediaType, str], ...] = (
    ("image/png", "PNG"),
    ("image/jpeg", "JPEG"),
    ("image/webp", "WEBP"),
)


def validate_raster_image(data: bytes, *, max_image_pixels: int) -> ValidatedRaster:
    """Detect a PNG, JPEG or WebP by magic bytes and fully decode it (R3-A2 blob route).

    The media type comes only from the validated container, never from a file name or
    stored metadata; anything else (SVG, HTML, PDF, polyglot or truncated data) fails.
    """

    detected = _raster_format(data)
    if detected is None:
        raise KnowledgeImportError("blob is not an allowed raster image")
    media_type, expected_format = detected
    width, height = _validate_image(
        data, expected_format=expected_format, max_image_pixels=max_image_pixels
    )
    return ValidatedRaster(media_type=media_type, width=width, height=height)


def _raster_format(data: bytes) -> tuple[RasterMediaType, str] | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return _RASTER_FORMATS[0]
    if data.startswith(b"\xff\xd8\xff"):
        return _RASTER_FORMATS[1]
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _RASTER_FORMATS[2]
    return None


def _validate_image(data: bytes, *, expected_format: str, max_image_pixels: int) -> tuple[int, int]:
    if not _has_exact_container_end(data, expected_format=expected_format):
        raise KnowledgeImportError("asset image container is truncated or has trailing content")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                if opened.format != expected_format:
                    raise KnowledgeImportError("asset image format does not match its container")
                if getattr(opened, "n_frames", 1) != 1:
                    raise KnowledgeImportError("animated asset images are unsupported")
                if opened.width * opened.height > max_image_pixels:
                    raise KnowledgeImagePixelBoundError(
                        "asset image exceeds the configured pixel bound"
                    )
                opened.verify()
            with Image.open(io.BytesIO(data)) as decoded:
                if decoded.format != expected_format:
                    raise KnowledgeImportError("asset image format changed during decode")
                decoded.load()
                size = (decoded.width, decoded.height)
        if size[0] <= 0 or size[1] <= 0:
            raise KnowledgeImportError("asset image has no decodable pixels")
        return size
    except KnowledgeImportError:
        raise
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
        # Pillow signals a bomb above Image.MAX_IMAGE_PIXELS (89 478 485 at 12.3), which is
        # above the largest configurable max_image_pixels (67 108 864), so the signal also
        # means the configured bound is exceeded.
        raise KnowledgeImagePixelBoundError(
            "asset image exceeds the configured pixel bound"
        ) from error
    except Exception as error:
        # Fail closed on every decoder failure of untrusted bytes: besides OSError and
        # ValueError, Pillow 12.3 raises SyntaxError (for example a bad PNG chunk CRC in
        # ``verify``), EOFError, struct.error and zlib.error for malformed input (R3-A2).
        raise KnowledgeImportError("asset image could not be decoded safely") from error


def _has_exact_container_end(data: bytes, *, expected_format: str) -> bool:
    if expected_format == "PNG":
        return _png_has_exact_container_end(data)
    if expected_format == "JPEG":
        return _jpeg_has_exact_container_end(data)
    if expected_format == "WEBP":
        return _webp_has_exact_container_end(data)
    return False


def _png_has_exact_container_end(data: bytes) -> bool:
    offset = 8
    while offset + 12 <= len(data):
        payload_size = int.from_bytes(data[offset : offset + 4], "big")
        chunk_end = offset + 12 + payload_size
        if chunk_end > len(data):
            return False
        chunk_type = data[offset + 4 : offset + 8]
        if chunk_type == b"IEND":
            return payload_size == 0 and chunk_end == len(data)
        offset = chunk_end
    return False


def _jpeg_has_exact_container_end(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8"):
        return False
    offset = 2
    entropy_coded = False
    while offset < len(data):
        if entropy_coded:
            marker_start = data.find(b"\xff", offset)
            if marker_start < 0 or marker_start + 1 >= len(data):
                return False
            offset = marker_start + 1
            while offset < len(data) and data[offset] == 0xFF:
                offset += 1
            if offset >= len(data):
                return False
            marker = data[offset]
            offset += 1
            if marker == 0x00 or 0xD0 <= marker <= 0xD7:
                continue
            entropy_coded = False
        else:
            if data[offset] != 0xFF:
                return False
            while offset < len(data) and data[offset] == 0xFF:
                offset += 1
            if offset >= len(data):
                return False
            marker = data[offset]
            offset += 1
        if marker == 0xD9:
            return offset == len(data)
        if marker in {0x01, 0xD8} or 0xD0 <= marker <= 0xD7:
            continue
        if offset + 2 > len(data):
            return False
        segment_size = int.from_bytes(data[offset : offset + 2], "big")
        if segment_size < 2 or offset + segment_size > len(data):
            return False
        offset += segment_size
        entropy_coded = marker == 0xDA
    return False


def _webp_has_exact_container_end(data: bytes) -> bool:
    if len(data) < 20 or int.from_bytes(data[4:8], "little") + 8 != len(data):
        return False
    offset = 12
    while offset < len(data):
        if offset + 8 > len(data):
            return False
        chunk_size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        offset += 8 + chunk_size + (chunk_size % 2)
        if offset > len(data):
            return False
    return offset == len(data)


def _is_valid_json(text: str) -> bool:
    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object member")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON number is unsupported: {value}")

    json_shaped = text.lstrip().startswith(("[", "{"))
    try:
        parsed = loads_bounded(
            text,
            object_pairs_hook=object_pairs,
            parse_constant=reject_constant,
            max_depth=_MAX_JSON_NESTING,
        )
        _validate_json_nesting(parsed)
    except JsonDepthError:
        if json_shaped:
            raise KnowledgeImportError("JSON nesting exceeds the security bound") from None
        return False
    except (json.JSONDecodeError, RecursionError, ValueError):
        return False
    return True


def _validate_json_nesting(value: object, *, depth: int = 0) -> None:
    if depth > _MAX_JSON_NESTING:
        raise ValueError("JSON nesting exceeds the security bound")
    if isinstance(value, dict):
        for child in value.values():
            _validate_json_nesting(child, depth=depth + 1)
    elif isinstance(value, list):
        for child in value:
            _validate_json_nesting(child, depth=depth + 1)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_HASH_READ_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "KnowledgeImagePixelBoundError",
    "KnowledgeImportError",
    "KnowledgeImportLimits",
    "KnowledgeImportValidator",
    "ValidatedAsset",
    "ValidatedKnowledgeImport",
]
