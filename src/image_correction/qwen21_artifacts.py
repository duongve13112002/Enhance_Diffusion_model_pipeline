"""Pinned Qwen-Image-2.1 package identity and bounded CPU tensor preflight.

This module does not register an editor capability. Exact component conversion
and runtime qualification must succeed before a Qwen editor is advertised.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from .model_artifacts import (
    ArtifactBootstrapper,
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    DownloadAuthentication,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    VerifiedArtifactSet,
)
from .paths import ProjectPaths
from .secrets import SecretLoader

QWEN21_OFFICIAL_REPOSITORY = "Qwen/Qwen-Image-2.1"
QWEN21_OFFICIAL_REVISION = "b3179ad355be050328e483a9dfdd9e60cd62adfa"
QWEN21_COMPONENT_REPOSITORY = "abenzerps/Qwen-Image-2.1-Uncensored-GGUF"
QWEN21_COMPONENT_REVISION = "9413f0d899d055df39504a93561ca4671d11e3b6"
# Superseded and unused since R2 WP1 (N031); WP4 re-derives it from config.WEELLM_REVISION.
QWEN21_WEELLM_REVISION = "d833211e8f307282db2147dc2c9a92bf4363bf5b"

# Immutable approved artifact identities, verified against the pinned Hub
# revisions on 2026-09-23. These are not deployment defaults.
_OFFICIAL_FILES: tuple[tuple[ArtifactRole, str, int, str], ...] = (
    (
        ArtifactRole.LICENSE,
        "LICENSE",
        7831,
        "8dc973f024ff95966bea25866efa443fd16776dcb1001e681e3d467ea572b28d",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "model_index.json",
        447,
        "cf1ecd104ea090855d60d8cec0895c1e9d6ee41b2f87e231b678beecd1cf7809",
    ),
    (
        ArtifactRole.PROCESSOR,
        "processor/added_tokens.json",
        707,
        "c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680",
    ),
    (
        ArtifactRole.PROCESSOR,
        "processor/chat_template.jinja",
        5292,
        "3636d0f0bd6bef02654cdffdc447b79cb2cef8ab02cc75267345946291a489e4",
    ),
    (
        ArtifactRole.TOKENIZER,
        "processor/merges.txt",
        1671853,
        "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
    ),
    (
        ArtifactRole.PROCESSOR,
        "processor/preprocessor_config.json",
        782,
        "93585062a80db5e8ca038efc7726a3e6411d9db948472d81d63c6303993be8c5",
    ),
    (
        ArtifactRole.TOKENIZER,
        "processor/special_tokens_map.json",
        613,
        "76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd",
    ),
    (
        ArtifactRole.TOKENIZER,
        "processor/tokenizer.json",
        11422654,
        "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    ),
    (
        ArtifactRole.TOKENIZER,
        "processor/tokenizer_config.json",
        5445,
        "81ec7bb9530159b326c0bef1d0b6c33d392090524014ea3f0123a3c1eb9c2af5",
    ),
    (
        ArtifactRole.PROCESSOR,
        "processor/video_preprocessor_config.json",
        817,
        "59c5c9eb52182eb14c06ffb10ca9effd29adce5f238a95de23ca14a38dbd2cb1",
    ),
    (
        ArtifactRole.TOKENIZER,
        "processor/vocab.json",
        2776833,
        "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "scheduler/scheduler_config.json",
        485,
        "5895f3a167c14a967fe9ac70c64924ae5acc79799e0679fd12907e594a713cd1",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "text_encoder/config.json",
        1517,
        "6001331949f7f86ab6d791a80b12246d4f8da5159fa08c3e62368a39f36d63a9",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "text_encoder/generation_config.json",
        213,
        "4d9818c3d27895c0058828a5f68bc7a4de80c3ae1bcdac90936ce24178063f59",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "text_encoder/model.safetensors.index.json",
        67795,
        "859146bff8db1d617fca8b457a5223edff963bb70076b3645f2189fe0540a147",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "transformer/config.json",
        370,
        "56ae3281c4e6c2d1aa3658252d187488071815fd79bef15808bb0205fc1a2241",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "transformer/diffusion_pytorch_model.safetensors.index.json",
        30283,
        "17987f6623b1c814d0ef55a137d99142b7b3b040eb1bf241b5575dd35af803a2",
    ),
    (
        ArtifactRole.MODEL_CONFIG,
        "vae/config.json",
        2079,
        "9785d527b278cb8b210e9f48a8028d92a4190968ce7e24c8fc85d9d1b82f6ba2",
    ),
)

_COMPONENT_FILES: tuple[tuple[str, str, int, str], ...] = (
    (
        "transformer",
        "qwen-image-2.1-Q4_K_M.gguf",
        4604557984,
        "833439e91bc1152d28f37aa198c7f6f4218b7de95754c2f7a318a2422ab4b2f8",
    ),
    (
        "text_encoder",
        "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
        9350798360,
        "8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f",
    ),
    (
        "vae",
        "vae/qwen_image_2.1_vae_bf16.safetensors",
        675509688,
        "bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9",
    ),
)

# Bounded parser invariants. No deployment or quality decision is encoded here.
MAX_QWEN21_PROFILE_BYTES = 16_384
MAX_SAFETENSORS_HEADER_BYTES = 4_194_304
MAX_TENSOR_ENTRIES = 100_000
MAX_GGUF_METADATA_ENTRIES = 100_000
MAX_TENSOR_RANK = 8
MAX_TENSOR_DIMENSION = 2_147_483_647
_SAFETENSORS_DTYPE_BYTES = {"BF16": 2, "F32": 4, "I8": 1, "U8": 1}


class Qwen21PackageError(ValueError):
    """A package/profile/header cannot be trusted for editor inference."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Qwen21PackageSettings:
    """Explicit storage and acquisition choices for the selected package."""

    paths: ProjectPaths
    official_destination: str
    transformer_destination: str
    text_encoder_destination: str
    vae_destination: str
    allow_network: bool
    download_missing: bool
    authentication: DownloadAuthentication
    token_path: str | None

    def __post_init__(self) -> None:
        destinations = (
            self.official_destination,
            self.transformer_destination,
            self.text_encoder_destination,
            self.vae_destination,
        )
        resolved = tuple(
            self.paths.resolve(value, approved_directories={"models"}) for value in destinations
        )
        if any(
            left == right or left in right.parents or right in left.parents
            for index, left in enumerate(resolved)
            for right in resolved[index + 1 :]
        ):
            raise Qwen21PackageError(
                "overlapping_destinations", "Qwen package destinations overlap."
            )
        if type(self.allow_network) is not bool or type(self.download_missing) is not bool:
            raise Qwen21PackageError(
                "invalid_policy", "Qwen package network policy must be boolean."
            )
        if self.download_missing and not self.allow_network:
            raise Qwen21PackageError(
                "invalid_policy", "Download requires explicit network permission."
            )
        if self.authentication is DownloadAuthentication.TOKEN:
            if (
                not isinstance(self.token_path, str)
                or len(Path(self.token_path).parts) != 2
                or Path(self.token_path).parts[0] != ".secrets"
            ):
                raise Qwen21PackageError("invalid_policy", "Token path must be a project secret.")
        elif self.token_path is not None:
            raise Qwen21PackageError("invalid_policy", "Anonymous download cannot use a token.")
        DownloadPolicy(
            enabled=self.download_missing,
            authentication=self.authentication,
            token_path=self.token_path,
        )

    @classmethod
    def from_file(cls, paths: ProjectPaths, configured_path: str | Path) -> Qwen21PackageSettings:
        """Read a strict, bounded project-local package profile."""

        profile = paths.resolve(
            configured_path, approved_directories={"configs"}, require_exists=True
        )
        if profile.stat().st_size > MAX_QWEN21_PROFILE_BYTES:
            raise Qwen21PackageError("invalid_profile", "Qwen package profile is too large.")
        try:
            data = json.loads(profile.read_text(encoding="utf-8"))
            expected = {
                "schema_version",
                "official_destination",
                "transformer_destination",
                "text_encoder_destination",
                "vae_destination",
                "allow_network",
                "download_missing",
                "authentication",
                "token_path",
            }
            if (
                not isinstance(data, dict)
                or set(data) != expected
                or type(data["schema_version"]) is not int
                or data["schema_version"] != 1
            ):
                raise ValueError("profile schema")
            if any(
                not isinstance(data[key], str)
                for key in (
                    "official_destination",
                    "transformer_destination",
                    "text_encoder_destination",
                    "vae_destination",
                )
            ):
                raise ValueError("profile destination")
            return cls(
                paths=paths,
                official_destination=data["official_destination"],
                transformer_destination=data["transformer_destination"],
                text_encoder_destination=data["text_encoder_destination"],
                vae_destination=data["vae_destination"],
                allow_network=data["allow_network"],
                download_missing=data["download_missing"],
                authentication=DownloadAuthentication(data["authentication"]),
                token_path=data["token_path"],
            )
        except (OSError, UnicodeError, ValueError, TypeError, KeyError):
            raise Qwen21PackageError(
                "invalid_profile", "Qwen package profile is invalid."
            ) from None

    @property
    def policy(self) -> DownloadPolicy:
        return DownloadPolicy(
            enabled=self.download_missing,
            authentication=self.authentication,
            token_path=self.token_path,
        )


def approved_qwen21_manifests(settings: Qwen21PackageSettings) -> tuple[ArtifactManifest, ...]:
    """Return exact official metadata and three selected component manifests."""

    official = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=QWEN21_OFFICIAL_REPOSITORY,
        revision=QWEN21_OFFICIAL_REVISION,
        destination=_project_relative(settings.paths, settings.official_destination),
        files=tuple(
            ArtifactFile(role, filename, sha256, size)
            for role, filename, size, sha256 in _OFFICIAL_FILES
        ),
    )
    component_destinations = (
        settings.transformer_destination,
        settings.text_encoder_destination,
        settings.vae_destination,
    )
    roles = (ArtifactRole.MODEL, ArtifactRole.MODEL, ArtifactRole.MODEL)
    components = tuple(
        ArtifactManifest(
            source=ArtifactSource.HUGGING_FACE,
            repository=QWEN21_COMPONENT_REPOSITORY,
            revision=QWEN21_COMPONENT_REVISION,
            destination=_project_relative(settings.paths, destination),
            files=(ArtifactFile(role, filename, sha256, size),),
        )
        for (_, filename, size, sha256), destination, role in zip(
            _COMPONENT_FILES, component_destinations, roles, strict=True
        )
    )
    return (official, *components)


def ensure_qwen21_metadata(settings: Qwen21PackageSettings) -> VerifiedArtifactSet:
    """Verify local official metadata, or acquire it under explicit policy."""

    manifest = approved_qwen21_manifests(settings)[0]
    loader = (
        SecretLoader(settings.paths)
        if settings.authentication is DownloadAuthentication.TOKEN
        else None
    )
    bootstrapper = ArtifactBootstrapper(
        paths=settings.paths,
        downloader=HuggingFaceHubDownloader(),
        policy=settings.policy,
        secret_loader=loader,
    )
    return bootstrapper.ensure(manifest)


def verify_qwen21_components(settings: Qwen21PackageSettings) -> tuple[VerifiedArtifactSet, ...]:
    """Hash-check selected local components without initiating a large download."""

    bootstrapper = ArtifactBootstrapper(
        paths=settings.paths,
        downloader=HuggingFaceHubDownloader(),
        policy=DownloadPolicy(),
    )
    return tuple(
        bootstrapper.verify(manifest) for manifest in approved_qwen21_manifests(settings)[1:]
    )


@dataclass(frozen=True, slots=True)
class TensorHeader:
    shape: tuple[int, ...]
    dtype: str


@dataclass(frozen=True, slots=True)
class TensorComparison:
    missing: tuple[str, ...]
    extra: tuple[str, ...]
    shape_mismatch: tuple[str, ...]
    dtype_mismatch: tuple[str, ...]

    @property
    def compatible(self) -> bool:
        return not (self.missing or self.extra or self.shape_mismatch or self.dtype_mismatch)


@dataclass(frozen=True, slots=True)
class TensorNameCoverage:
    """Name coverage is preliminary; it cannot establish shape or loader readiness."""

    missing: tuple[str, ...]
    extra: tuple[str, ...]

    @property
    def exact(self) -> bool:
        return not self.missing and not self.extra


def assess_direct_text_encoder_names(
    official_metadata: VerifiedArtifactSet,
    observed: Mapping[str, TensorHeader],
) -> TensorNameCoverage:
    """Compare raw companion names with the pinned official text index.

    A mismatch proves that a direct, unremapped Diffusers load is unsupported.
    An exact match would still require shape, dtype and runtime checks.
    """

    manifest = official_metadata.manifest
    approved_index_sha256 = next(
        (
            sha256
            for _, filename, _, sha256 in _OFFICIAL_FILES
            if filename == "text_encoder/model.safetensors.index.json"
        ),
        None,
    )
    index_spec = next(
        (
            item
            for item in manifest.files
            if item.filename == "text_encoder/model.safetensors.index.json"
        ),
        None,
    )
    if (
        manifest.repository != QWEN21_OFFICIAL_REPOSITORY
        or manifest.revision != QWEN21_OFFICIAL_REVISION
        or approved_index_sha256 is None
        or index_spec is None
        or index_spec.sha256 != approved_index_sha256
        or not observed
    ):
        raise Qwen21PackageError("invalid_metadata", "Official text index identity is invalid.")
    index_path = official_metadata.directory / "text_encoder" / "model.safetensors.index.json"
    try:
        index_bytes = index_path.read_bytes()
        if (
            len(index_bytes) != index_spec.size_bytes
            or hashlib.sha256(index_bytes).hexdigest() != index_spec.sha256
        ):
            raise ValueError("index integrity")
        raw = json.loads(index_bytes, object_pairs_hook=_unique_pairs)
        weight_map = raw["weight_map"]
        if (
            not isinstance(weight_map, dict)
            or not 0 < len(weight_map) <= MAX_TENSOR_ENTRIES
            or any(not isinstance(key, str) or not key for key in weight_map)
        ):
            raise ValueError("weight map")
        expected = set(weight_map)
        return TensorNameCoverage(
            missing=tuple(sorted(expected - observed.keys())),
            extra=tuple(sorted(observed.keys() - expected)),
        )
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        raise Qwen21PackageError("invalid_metadata", "Official text index is invalid.") from None


def compare_exact_tensors(
    expected: Mapping[str, TensorHeader], observed: Mapping[str, TensorHeader]
) -> TensorComparison:
    """Compare every remapped key, shape and dtype against an explicit contract."""

    if not expected or not observed:
        raise Qwen21PackageError("missing_tensor_contract", "Tensor contract is empty.")
    common = expected.keys() & observed.keys()
    return TensorComparison(
        missing=tuple(sorted(expected.keys() - observed.keys())),
        extra=tuple(sorted(observed.keys() - expected.keys())),
        shape_mismatch=tuple(
            sorted(key for key in common if expected[key].shape != observed[key].shape)
        ),
        dtype_mismatch=tuple(
            sorted(key for key in common if expected[key].dtype != observed[key].dtype)
        ),
    )


def read_safetensors_header(path: Path) -> dict[str, TensorHeader]:
    """Inspect a bounded safetensors header without loading tensor payloads."""

    size = path.stat().st_size
    if size < 9:
        raise Qwen21PackageError("invalid_safetensors", "Safetensors file is truncated.")
    with path.open("rb") as stream:
        prefix = stream.read(8)
        header_size = struct.unpack("<Q", prefix)[0]
        if header_size < 2 or header_size > MAX_SAFETENSORS_HEADER_BYTES:
            raise Qwen21PackageError("invalid_safetensors", "Safetensors header length is invalid.")
        if header_size + 8 > size:
            raise Qwen21PackageError(
                "invalid_safetensors", "Safetensors header exceeds file length."
            )
        header_bytes = stream.read(header_size)
    if len(header_bytes) != header_size:
        raise Qwen21PackageError("invalid_safetensors", "Safetensors header is truncated.")
    try:
        raw = json.loads(header_bytes, object_pairs_hook=_unique_pairs)
        if not isinstance(raw, dict):
            raise ValueError("root")
        raw.pop("__metadata__", None)
        if not raw or len(raw) > MAX_TENSOR_ENTRIES:
            raise ValueError("tensor count")
        tensors: dict[str, TensorHeader] = {}
        spans: list[tuple[int, int]] = []
        for key, entry in raw.items():
            if not isinstance(key, str) or not key or len(key) > 512 or not isinstance(entry, dict):
                raise ValueError("tensor key")
            if set(entry) != {"dtype", "shape", "data_offsets"}:
                raise ValueError("tensor entry")
            dtype, shape, offsets = entry["dtype"], entry["shape"], entry["data_offsets"]
            if (
                dtype not in _SAFETENSORS_DTYPE_BYTES
                or not isinstance(shape, list)
                or len(shape) > MAX_TENSOR_RANK
                or any(
                    type(dim) is not int or dim < 1 or dim > MAX_TENSOR_DIMENSION for dim in shape
                )
                or not isinstance(offsets, list)
                or len(offsets) != 2
                or any(type(value) is not int for value in offsets)
                or offsets[0] < 0
                or offsets[1] <= offsets[0]
                or offsets[1] > size - 8 - header_size
                or offsets[1] - offsets[0] != math.prod(shape) * _SAFETENSORS_DTYPE_BYTES[dtype]
            ):
                raise ValueError("tensor metadata")
            tensors[key] = TensorHeader(tuple(shape), dtype)
            spans.append((offsets[0], offsets[1]))
        spans.sort()
        if any(left[1] > right[0] for left, right in pairwise(spans)):
            raise ValueError("overlapping tensors")
        return tensors
    except (UnicodeError, ValueError, TypeError, KeyError):
        raise Qwen21PackageError("invalid_safetensors", "Safetensors header is invalid.") from None


def read_gguf_header(path: Path) -> dict[str, TensorHeader]:
    """Inspect a bounded GGUF tensor directory with the pinned reader API."""

    with path.open("rb") as stream:
        prefix = stream.read(24)
    if len(prefix) != 24:
        raise Qwen21PackageError("invalid_gguf", "GGUF header is truncated.")
    magic, version, tensors, metadata = struct.unpack("<4sIQQ", prefix)
    if (
        magic != b"GGUF"
        or version not in {2, 3}
        or not 0 < tensors <= MAX_TENSOR_ENTRIES
        or metadata > MAX_GGUF_METADATA_ENTRIES
    ):
        raise Qwen21PackageError("invalid_gguf", "GGUF header counts or version are invalid.")
    reader = None
    try:
        gguf = importlib.import_module("gguf")
        reader = gguf.GGUFReader(path)
        if len(reader.tensors) != tensors:
            raise ValueError("tensor count mismatch")
        return {
            str(item.name): TensorHeader(
                tuple(int(dim) for dim in reversed(item.shape)),
                str(item.tensor_type.name),
            )
            for item in reader.tensors
        }
    except (ImportError, OSError, ValueError, AttributeError, OverflowError):
        raise Qwen21PackageError(
            "invalid_gguf", "GGUF tensor metadata is invalid or unavailable."
        ) from None
    finally:
        if reader is not None:
            mapped = getattr(reader.data, "_mmap", None)
            if mapped is not None:
                mapped.close()


def _project_relative(paths: ProjectPaths, configured: str) -> str:
    resolved = paths.resolve(configured, approved_directories={"models"})
    return resolved.relative_to(paths.root).as_posix()


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result
