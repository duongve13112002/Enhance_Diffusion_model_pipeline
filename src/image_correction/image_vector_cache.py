"""Project-local cache for identity-bound picture embeddings."""

from __future__ import annotations

import hashlib
import math
import os
import struct
import tempfile
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator

from image_correction.embedding_families import (
    EMBEDDING_IMAGE_MEDIA_TYPES,
    MISTRAL_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_FAMILY,
)
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)

# Protocol-bound cache frame: key, checksum, then exactly dimensions little-endian doubles.
_CACHE_KEY_DOMAIN = b"knowledge-image-vector-v1\0"
_DIGEST_BYTES = hashlib.sha256().digest_size
# Families whose service-info binds the served picture preprocessing.
IMAGE_VECTOR_FAMILIES = frozenset({MISTRAL_EMBEDDING_FAMILY, QWEN3_VL_EMBEDDING_FAMILY})


class ImageVectorSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    max_new_images_per_build: StrictInt = Field(ge=1)
    image_max_soft_tokens: StrictInt | None = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    allowed_media_types: tuple[StrictStr, ...] = Field(min_length=1)
    cache_directory: StrictStr = Field(min_length=1)

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        allowed = set(self.allowed_media_types)
        if (
            len(allowed) != len(self.allowed_media_types)
            or not allowed <= EMBEDDING_IMAGE_MEDIA_TYPES
        ):
            raise ValueError("image vector media types must be unique supported rasters")
        if not self.cache_directory.strip():
            raise ValueError("image vector cache directory cannot be blank")
        return self


def resolve_cache_directory(project_root: Path, configured_directory: str) -> Path:
    candidate = Path(os.path.abspath(project_root / configured_directory))
    if candidate == project_root or candidate.is_relative_to(project_root / ".secrets"):
        raise ValueError("image vector cache requires a dedicated project directory")
    directory = require_safe_project_artifact_path(
        candidate, project_root=project_root, must_exist=False, require_file=False
    )
    if directory.exists() and not directory.is_dir():
        raise ValueError("image vector cache path is not a directory")
    return directory


class ImageVectorCache:
    """Read verified entries and publish complete frames under their exact content key."""

    def __init__(
        self, directory: Path, *, project_root: Path, binding_sha256: str, dimensions: int
    ) -> None:
        self._directory = directory
        self._root = project_root
        self._binding = bytes.fromhex(binding_sha256)
        self._vector = struct.Struct(f"<{dimensions}d")

    def _key(self, picture_sha256: str) -> bytes:
        return hashlib.sha256(
            _CACHE_KEY_DOMAIN + self._binding + bytes.fromhex(picture_sha256)
        ).digest()

    def read(self, picture_sha256: str) -> tuple[float, ...] | None:
        key = self._key(picture_sha256)
        size = 2 * _DIGEST_BYTES + self._vector.size
        try:
            data = read_bounded_project_file(
                self._directory / key.hex(),
                project_root=self._root,
                max_bytes=size,
                expected_bytes=size,
                require_single_link=True,
            )
        except (OSError, ValueError):
            return None
        checksum = data[_DIGEST_BYTES : 2 * _DIGEST_BYTES]
        payload = data[2 * _DIGEST_BYTES :]
        if data[:_DIGEST_BYTES] != key or hashlib.sha256(key + payload).digest() != checksum:
            return None
        vector = self._vector.unpack(payload)
        return vector if _valid_vector(vector) else None

    def write(self, picture_sha256: str, vector: tuple[float, ...]) -> None:
        if not _valid_vector(vector):
            raise ValueError("image embedding vector is non-finite or zero")
        key = self._key(picture_sha256)
        payload = self._vector.pack(*vector)
        path = self._directory / key.hex()
        directory = self._ensure_directory()
        require_safe_project_artifact_path(path, project_root=self._root, must_exist=False)
        owned_directory = directory.stat()
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            staging = Path(stream.name)
            try:
                stream.write(key + hashlib.sha256(key + payload).digest() + payload)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                staging.unlink()
                raise
        try:
            require_safe_project_artifact_path(path, project_root=self._root, must_exist=False)
            if not os.path.samestat(directory.stat(), owned_directory):
                raise ValueError("image vector cache directory changed during write")
            os.replace(staging, path)
        finally:
            if os.path.samestat(directory.stat(), owned_directory):
                staging.unlink(missing_ok=True)

    def _ensure_directory(self) -> Path:
        # With a verified parent, a missing child has one Windows resolution error even
        # while another writer creates it. Probing a leaf through missing parents can
        # switch from PATH_NOT_FOUND to FILE_NOT_FOUND within one realpath call.
        root = self._root.resolve(strict=True)
        relative = self._directory.relative_to(root)
        directory = root
        for part in relative.parts:
            directory = require_safe_project_artifact_path(
                directory / part, project_root=root, must_exist=False, require_file=False
            )
            directory.mkdir(exist_ok=True)
            require_safe_project_artifact_path(
                directory, project_root=root, must_exist=True, require_file=False
            )
        return directory


def _valid_vector(vector: tuple[float, ...]) -> bool:
    return any(vector) and all(math.isfinite(value) for value in vector)
