"""Pinned Qwen-Image-2.1 package identity, acquisition policy and tensor preflight.

This module does not register an editor capability. The editor route is enabled
only by ``qwen21_editor`` after exact component closure and runtime qualification.
"""

from __future__ import annotations

import hashlib
import importlib
import math
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise
from pathlib import Path

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .model_artifacts import (
    ArtifactBootstrapper,
    ArtifactFile,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    VerifiedArtifactSet,
    load_artifact_manifest,
    relocate_artifact_manifest,
    relocate_manifest_for_files,
)
from .paths import ProjectPaths
from .secrets import SecretLoader

QWEN21_OFFICIAL_REPOSITORY = "Qwen/Qwen-Image-2.1"
QWEN21_OFFICIAL_REVISION = "b3179ad355be050328e483a9dfdd9e60cd62adfa"
QWEN21_COMPONENT_REPOSITORY = "abenzerps/Qwen-Image-2.1-Uncensored-GGUF"
QWEN21_COMPONENT_REVISION = "9413f0d899d055df39504a93561ca4671d11e3b6"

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

# The transformer and text encoder come from the community component repository.
# The VAE is the official F32 Diffusers file (R2 WP4 selection over the community
# BF16 copy, so the decoder runs from the model owner's exact weights).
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
)

_OFFICIAL_VAE_FILE: tuple[str, int, str] = (
    "vae/diffusion_pytorch_model.safetensors",
    1350989512,
    "a07a1b7c4ee2966a1b3bdc37de9b4f983d56937e46619f709a80b6e490675417",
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


# Parser/protocol bounds for acquisition deadlines. ``huggingface_hub`` reads its
# HEAD and read-idle timeouts as integer seconds from the environment at import.
_ACQUISITION_INTEGER_BOUNDS = {
    "head_timeout_seconds": (1, 600),
    "read_idle_timeout_seconds": (1, 3_600),
}
_ACQUISITION_FLOAT_BOUNDS = {
    "operation_deadline_seconds": (1.0, 86_400.0),
    "lock_timeout_seconds": (0.0, 86_400.0),
    "stale_lock_seconds": (1.0, 86_400.0),
    "lock_poll_seconds": (0.01, 60.0),
    "teardown_seconds": (0.1, 600.0),
}


@dataclass(frozen=True, slots=True)
class Qwen21AcquisitionSettings:
    """Explicit deadlines for one supervised acquisition child per manifest.

    ``head_timeout_seconds`` and ``read_idle_timeout_seconds`` bound a single Hub
    metadata request and a single stalled read. Neither bounds a whole transfer, so
    the parent also enforces ``operation_deadline_seconds`` on the child's wall
    clock and terminates the owned process tree when it expires.
    """

    head_timeout_seconds: int
    read_idle_timeout_seconds: int
    operation_deadline_seconds: float
    lock_timeout_seconds: float
    stale_lock_seconds: float
    lock_poll_seconds: float
    teardown_seconds: float

    def __post_init__(self) -> None:
        for name, (lower, upper) in _ACQUISITION_INTEGER_BOUNDS.items():
            value = getattr(self, name)
            if type(value) is not int or not lower <= value <= upper:
                raise Qwen21PackageError("invalid_policy", f"Qwen acquisition {name} is invalid.")
        for name, (lower_float, upper_float) in _ACQUISITION_FLOAT_BOUNDS.items():
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not lower_float <= value <= upper_float
            ):
                raise Qwen21PackageError("invalid_policy", f"Qwen acquisition {name} is invalid.")
        if self.lock_timeout_seconds >= self.operation_deadline_seconds:
            raise Qwen21PackageError(
                "invalid_policy", "Qwen acquisition lock wait must fit inside the deadline."
            )
        # A child killed at the deadline leaves its lock file behind. The lock heartbeat
        # keeps a live holder fresh, so a lock untouched for ``stale_lock_seconds`` is
        # dead; a retry must be able to wait that long, or it would time out on the
        # dead lock instead of reclaiming it.
        if self.lock_timeout_seconds < self.stale_lock_seconds:
            raise Qwen21PackageError(
                "invalid_policy",
                "Qwen acquisition lock wait must cover the stale-lock age so a retry "
                "after a terminated child can reclaim its lock.",
            )
        if self.read_idle_timeout_seconds >= self.operation_deadline_seconds:
            raise Qwen21PackageError(
                "invalid_policy", "Qwen acquisition read-idle timeout must fit the deadline."
            )

    @classmethod
    def from_mapping(cls, raw: object) -> Qwen21AcquisitionSettings:
        if not isinstance(raw, dict) or set(raw) != {
            *_ACQUISITION_INTEGER_BOUNDS,
            *_ACQUISITION_FLOAT_BOUNDS,
        }:
            raise ValueError("acquisition schema")
        return cls(**raw)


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
    acquisition: Qwen21AcquisitionSettings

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
        if not isinstance(self.acquisition, Qwen21AcquisitionSettings):
            raise Qwen21PackageError("invalid_policy", "Qwen acquisition deadlines are missing.")
        DownloadPolicy(
            enabled=self.download_missing,
            authentication=self.authentication,
            token_path=self.token_path,
        )

    @classmethod
    def from_file(cls, paths: ProjectPaths, configured_path: str | Path) -> Qwen21PackageSettings:
        """Read a strict, bounded project-local package profile (schema version 2)."""

        profile = paths.resolve(
            configured_path, approved_directories={"configs"}, require_exists=True
        )
        if profile.stat().st_size > MAX_QWEN21_PROFILE_BYTES:
            raise Qwen21PackageError("invalid_profile", "Qwen package profile is too large.")
        try:
            data = loads_bounded(
                profile.read_text(encoding="utf-8"),
                object_pairs_hook=_unique_pairs,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            expected = {
                "acquisition",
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
                or data["schema_version"] != 2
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
                acquisition=Qwen21AcquisitionSettings.from_mapping(data["acquisition"]),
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


class Qwen21Component(StrEnum):
    """One separately acquired and verified manifest of the selected package."""

    OFFICIAL = "official"
    TRANSFORMER = "transformer"
    TEXT_ENCODER = "text_encoder"
    VAE = "vae"


def approved_qwen21_manifests(settings: Qwen21PackageSettings) -> tuple[ArtifactManifest, ...]:
    """Return exact official metadata, transformer, text-encoder and VAE manifests."""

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
    transformer, text_encoder = (
        ArtifactManifest(
            source=ArtifactSource.HUGGING_FACE,
            repository=QWEN21_COMPONENT_REPOSITORY,
            revision=QWEN21_COMPONENT_REVISION,
            destination=_project_relative(settings.paths, destination),
            files=(ArtifactFile(ArtifactRole.MODEL, filename, sha256, size),),
        )
        for (_, filename, size, sha256), destination in zip(
            _COMPONENT_FILES,
            (settings.transformer_destination, settings.text_encoder_destination),
            strict=True,
        )
    )
    vae_filename, vae_size, vae_sha256 = _OFFICIAL_VAE_FILE
    vae = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=QWEN21_OFFICIAL_REPOSITORY,
        revision=QWEN21_OFFICIAL_REVISION,
        destination=_project_relative(settings.paths, settings.vae_destination),
        files=(ArtifactFile(ArtifactRole.MODEL, vae_filename, vae_sha256, vae_size),),
    )
    return (official, transformer, text_encoder, vae)


def qwen21_component_manifest(
    settings: Qwen21PackageSettings, component: Qwen21Component
) -> ArtifactManifest:
    """Return the one pinned manifest for ``component``."""

    order = tuple(Qwen21Component)
    return approved_qwen21_manifests(settings)[order.index(Qwen21Component(component))]


def ensure_qwen21_component(
    settings: Qwen21PackageSettings, component: Qwen21Component, *, use_hf_token: bool
) -> VerifiedArtifactSet:
    """Verify or acquire one manifest with the profile's lock policy.

    This in-process call has no whole-operation deadline, so only the supervised
    acquisition child (``qwen21_acquisition``) calls it; setup commands go through
    ``acquire_qwen21_package``, which bounds that child by the operation deadline.
    """

    bootstrapper = qwen21_bootstrapper(settings, use_hf_token=use_hf_token)
    return bootstrapper.ensure(qwen21_component_manifest(settings, component))


def verify_qwen21_component(
    settings: Qwen21PackageSettings, component: Qwen21Component
) -> VerifiedArtifactSet:
    """Hash-check one local manifest without any acquisition."""

    bootstrapper = ArtifactBootstrapper(
        paths=settings.paths,
        downloader=HuggingFaceHubDownloader(),
        policy=DownloadPolicy(),
    )
    return bootstrapper.verify(qwen21_component_manifest(settings, component))


def verify_qwen21_components(settings: Qwen21PackageSettings) -> tuple[VerifiedArtifactSet, ...]:
    """Hash-check the transformer, text encoder and VAE without any acquisition."""

    return tuple(
        verify_qwen21_component(settings, component)
        for component in (
            Qwen21Component.TRANSFORMER,
            Qwen21Component.TEXT_ENCODER,
            Qwen21Component.VAE,
        )
    )


def qwen21_bootstrapper(
    settings: Qwen21PackageSettings, *, use_hf_token: bool
) -> ArtifactBootstrapper:
    """Build the bootstrapper that applies the profile's download and lock policy.

    A credential is loaded only when the profile declares token authentication and
    the command also passed the explicit ``--use-hf-token`` flag; either one alone
    fails closed before any network or secret access.
    """

    token_profile = settings.authentication is DownloadAuthentication.TOKEN
    if type(use_hf_token) is not bool or use_hf_token != token_profile:
        raise Qwen21PackageError(
            "credential_not_authorized",
            "Qwen token use needs both a token-authentication profile and --use-hf-token.",
        )
    loader = SecretLoader(settings.paths) if use_hf_token else None
    return ArtifactBootstrapper(
        paths=settings.paths,
        downloader=HuggingFaceHubDownloader(),
        policy=settings.policy,
        secret_loader=loader,
        lock_timeout_seconds=float(settings.acquisition.lock_timeout_seconds),
        stale_lock_seconds=float(settings.acquisition.stale_lock_seconds),
        lock_poll_seconds=float(settings.acquisition.lock_poll_seconds),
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
        raw = loads_bounded(
            index_bytes, object_pairs_hook=_unique_pairs, max_depth=MAX_STORED_JSON_DEPTH
        )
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
        raw = loads_bounded(
            header_bytes, object_pairs_hook=_unique_pairs, max_depth=MAX_STORED_JSON_DEPTH
        )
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


def read_safetensors_small_tensors(
    path: Path, names: tuple[str, ...], *, max_bytes: int
) -> dict[str, bytes]:
    """Read the raw payload bytes of a few small, bounded tensors by header offset."""

    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")
    size = path.stat().st_size
    with path.open("rb") as stream:
        prefix = stream.read(8)
        if len(prefix) != 8:
            raise Qwen21PackageError("invalid_safetensors", "Safetensors file is truncated.")
        header_size = struct.unpack("<Q", prefix)[0]
        if header_size < 2 or header_size > MAX_SAFETENSORS_HEADER_BYTES:
            raise Qwen21PackageError("invalid_safetensors", "Safetensors header length is invalid.")
        try:
            raw = loads_bounded(
                stream.read(header_size),
                object_pairs_hook=_unique_pairs,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        except (UnicodeError, ValueError):
            raise Qwen21PackageError(
                "invalid_safetensors", "Safetensors header is invalid."
            ) from None
        if not isinstance(raw, dict):
            raise Qwen21PackageError("invalid_safetensors", "Safetensors header is invalid.")
        payloads: dict[str, bytes] = {}
        for name in names:
            entry = raw.get(name)
            offsets = entry.get("data_offsets") if isinstance(entry, dict) else None
            if (
                not isinstance(offsets, list)
                or len(offsets) != 2
                or any(type(value) is not int for value in offsets)
                or not 0 <= offsets[0] < offsets[1]
                or offsets[1] - offsets[0] > max_bytes
                or 8 + header_size + offsets[1] > size
            ):
                raise Qwen21PackageError(
                    "invalid_safetensors", f"Small tensor {name} is absent or too large."
                )
            stream.seek(8 + header_size + offsets[0])
            payload = stream.read(offsets[1] - offsets[0])
            if len(payload) != offsets[1] - offsets[0]:
                raise Qwen21PackageError("invalid_safetensors", "Safetensors payload is truncated.")
            payloads[name] = payload
    return payloads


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


@dataclass(frozen=True, slots=True)
class Qwen21RuntimeBundle:
    """Hash-verified local files the Qwen-Image-2.1 runtime reads."""

    official_snapshot: Path
    transformer_gguf: Path
    text_encoder: Path
    vae: Path
    manifest_sha256: tuple[str, str, str, str]


class _OfflineDownloader:
    def download(self, _request: object) -> Path:
        raise AssertionError("Qwen runtime verification must not download artifacts")


def verify_qwen21_runtime_bundle(
    paths: ProjectPaths,
    *,
    metadata_manifest_path: str,
    official_snapshot_path: str,
    transformer_manifest_path: str,
    transformer_gguf_path: str,
    text_encoder_manifest_path: str,
    text_encoder_directory: str,
    vae_manifest_path: str,
    vae_directory: str,
) -> Qwen21RuntimeBundle:
    """Verify the four checked-in manifests and their local files without network.

    Each manifest must be byte-identical to its approved identity (manifest SHA-256)
    before it is relocated to the configured project-local path; a configured path is
    never trusted merely because it exists.
    """

    from .config import (
        QWEN21_METADATA_MANIFEST_SHA256,
        QWEN21_TEXT_ENCODER_MANIFEST_SHA256,
        QWEN21_TRANSFORMER_MANIFEST_SHA256,
        QWEN21_VAE_MANIFEST_SHA256,
    )

    try:
        loaded = tuple(
            load_artifact_manifest(paths, configured)
            for configured in (
                metadata_manifest_path,
                transformer_manifest_path,
                text_encoder_manifest_path,
                vae_manifest_path,
            )
        )
        expected = (
            QWEN21_METADATA_MANIFEST_SHA256,
            QWEN21_TRANSFORMER_MANIFEST_SHA256,
            QWEN21_TEXT_ENCODER_MANIFEST_SHA256,
            QWEN21_VAE_MANIFEST_SHA256,
        )
        if tuple(item.sha256 for item in loaded) != expected:
            raise ArtifactManifestError("Qwen manifest is not the approved identity")
        official, transformer, text_encoder, vae = loaded
        manifests = (
            relocate_artifact_manifest(paths, official, official_snapshot_path),
            relocate_manifest_for_files(paths, transformer, (transformer_gguf_path,)),
            relocate_artifact_manifest(paths, text_encoder, text_encoder_directory),
            relocate_artifact_manifest(paths, vae, vae_directory),
        )
        for manifest in manifests:
            destination = paths.resolve(manifest.destination, approved_directories={"models"})
            for candidate in (destination, *destination.rglob("*")):
                is_junction = getattr(candidate, "is_junction", lambda: False)
                if candidate.is_symlink() or is_junction():
                    raise ArtifactVerificationError("Qwen artifact set contains a link")
        verifier = ArtifactBootstrapper(
            paths, _OfflineDownloader(), policy=DownloadPolicy(enabled=False)
        )
        verified = tuple(verifier.verify(manifest) for manifest in manifests)
    except (ArtifactManifestError, ArtifactVerificationError, OSError) as error:
        raise Qwen21PackageError(
            "setup_required", "Qwen-Image-2.1 artifact bundle is unavailable or invalid."
        ) from error
    if any(len(item.files) != 1 for item in verified[1:]):
        raise Qwen21PackageError("setup_required", "Qwen component manifest is not one file.")
    return Qwen21RuntimeBundle(
        official_snapshot=verified[0].directory,
        transformer_gguf=verified[1].files[0],
        text_encoder=verified[2].files[0],
        vae=verified[3].files[0],
        manifest_sha256=(
            verified[0].manifest_sha256,
            verified[1].manifest_sha256,
            verified[2].manifest_sha256,
            verified[3].manifest_sha256,
        ),
    )
