"""Vietnamese diacritics restoration for unaccented prompts (R3-CONCEPT-RETRIEVAL lever (c)).

A prompt written without any Latin mark cannot tell a Vietnamese negator from another
syllable (``concept_mentions`` rule 6). The restorer, the pinned seq2seq model
``nrl-ai/vn-diacritic-vit5-base``, writes the marks back; the restored text then only
*adds* candidates, and never changes the plain reading of the original prompt.

Fail-closed rules:

1. Eligibility: only a prompt with a Latin letter and no Latin mark (no ``đ``) is restored
   (``restoration_eligible``); every other prompt is ``not_eligible``.
2. Over-limit input is refused (``over_limit``), never truncated: the model card says longer
   inputs are cut at its 256-token training length.
3. Integrity: the restored text is kept only when its trigram fold equals the original's
   character for character (``restoration_integrity``). The model may add marks or turn
   ``d`` into ``đ``; any other change (a letter, a space, a delimiter, a dropped or added
   word) discards it (``integrity_failed``), because an inserted delimiter or a changed
   word could move a negation scope.
4. A generation that stops at its token budget without the end token is ``incomplete``.

Only ``restored`` yields a restored text; ``unchanged`` means the model added nothing.

The profile (block ``diacritics_restorer``) is validated here; every key is required. The
snapshot is verified offline against the committed manifest (repository, revision,
manifest digest, safetensors-only file set, sizes, sha256) and never downloaded at run time.
"""

from __future__ import annotations

import math
import re
from pathlib import Path, PurePosixPath
from typing import Final, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from .concept_mentions import normalize_query, trigram_fold, unaccented_prompt
from .config import (
    GpuLeaseSettings,
    GpuSharingSettings,
    gpu_sharing_view,
    refuse_removed_resource_keys,
    validate_resource_lease,
)
from .model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadRequest,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadPolicy,
    load_artifact_manifest,
    relocate_artifact_manifest,
)
from .paths import ProjectPaths
from .pool_member_resources import (
    MEMBER_REMOVED_RESOURCE_KEYS,
    pool_member_device_ids,
    pool_member_vram_budget_bytes,
    validate_pool_member_host_set,
    validate_pool_member_resources,
)
from .resource_settings import ResourceSettings

# Artifact-bound: the approved immutable snapshot identity (PM go, 2026-10-16); the family names
# the restoration implementation (the ViT5 text-to-text pipeline) that this snapshot belongs to.
# ``RESTORER_MODEL`` is the repository of that snapshot, classified with its manifest
# (``RESTORER_MANIFEST_PATH``): the profile states the same value and ``verify_restorer_snapshot``
# refuses any other, so a model is never inferred from a name.
RESTORER_FAMILY: Final = "vit5_diacritics"
RESTORER_MODEL: Final = "nrl-ai/vn-diacritic-vit5-base"
RESTORER_REVISION: Final = "30ea5a9e4a0b9436e18915fd4dbb5876eaee7325"
RESTORER_MANIFEST_PATH: Final = (
    "configs/artifacts/vn-diacritic-vit5-base-30ea5a9e4a0b9436e18915fd4dbb5876eaee7325.json"
)
RESTORER_MANIFEST_SHA256: Final = "f6681af2bb8bb96d2af97acd34ca270928e8cc2a439e3ec81ecd476c6dab3796"
RESTORER_SNAPSHOT_BYTES: Final = 909_071_471
# Artifact-bound: the pinned file set; the repository's pickle ``training_args.bin`` and
# ``.gitattributes`` are excluded, and no listed file may be a pickle.
_RESTORER_FILES: Final = frozenset(
    {
        (ArtifactRole.DOCUMENTATION, "README.md"),
        (ArtifactRole.MODEL_CONFIG, "config.json"),
        (ArtifactRole.MODEL_CONFIG, "generation_config.json"),
        (ArtifactRole.MODEL, "model.safetensors"),
        (ArtifactRole.TOKENIZER, "special_tokens_map.json"),
        (ArtifactRole.TOKENIZER, "spiece.model"),
        (ArtifactRole.TOKENIZER, "tokenizer.json"),
        (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
    }
)
# Safety-bound: suffixes of pickle-based weight or state files, never loaded.
PICKLE_SUFFIXES: Final = frozenset({".bin", ".pt", ".pth", ".pkl", ".pickle", ".ckpt"})

# Protocol-bound: the restoration states (module rules 1-4).
RestorationStatus = Literal[
    "not_eligible", "over_limit", "incomplete", "integrity_failed", "unchanged", "restored"
]
RESTORATION_STATUSES: Final[tuple[str, ...]] = (
    "not_eligible",
    "over_limit",
    "incomplete",
    "integrity_failed",
    "unchanged",
    "restored",
)

# Protocol-bound: Hugging Face repository ids, git revisions and digests.
_REPOSITORY: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$"
_REVISION: Final = r"^[0-9a-f]{40}$"
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# Wire-bound: a restorer profile is a small YAML file.
_MAX_PROFILE_BYTES: Final = 65_536
PROFILE_KEY: Final = "diacritics_restorer"

# Protocol-bound: the shape of a restoration family name. Which family is allowed is the
# artifact-bound pin ``RESTORER_FAMILY``, checked against the snapshot at load, not here.
_FAMILY_ID: Final = r"^[a-z][a-z0-9_]{0,63}$"
RestorerDtype = Literal["float32", "float16", "bfloat16"]
RestorerAttention = Literal["eager", "sdpa"]


class RestorerArtifactError(RuntimeError):
    """Raised when the exact offline restorer snapshot cannot be trusted."""

    def __init__(self) -> None:
        super().__init__("The diacritics restorer snapshot is unavailable or invalid.")


def restoration_eligible(text: str) -> bool:
    """Rule 1: the normalised prompt has an ASCII letter and no Latin mark (no ``đ``).

    A script test only, with no word or language list: no language signal reaches the restorer
    before it runs (the planner reply comes later and the pool and retrieval requests carry
    none), so a language gate would be an ignored profile key. The gate is the profile's
    ``restoration`` switch and the restorer's own integrity rule 3.
    """

    normalized = normalize_query(text).text
    return any(c.isascii() and c.isalpha() for c in normalized) and unaccented_prompt(normalized)


def restoration_integrity(original: str, restored: str) -> bool:
    """Rule 3: the restored text differs from the original only by Latin marks and ``đ``.

    Character by character on the normalised (NFC) texts, so both have the same length and
    an offset of one is the same character of the other: a fold that changes the length
    ("ß"/"ss", "ﬁ"/"fi") or a letter is refused.
    """

    before, after = normalize_query(original).text, normalize_query(restored).text
    return len(before) == len(after) and all(
        old == new or trigram_fold(old) == trigram_fold(new)
        for old, new in zip(before, after, strict=True)
    )


class _Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


def _relative_under(value: str, first: str, label: str) -> str:
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized.removeprefix("./"))
    if (
        normalized.startswith("/")
        or ":" in normalized
        or len(path.parts) < 2
        or path.parts[0] != first
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError(f"{label} must be a relative path under {first}/")
    return value


class RestorerIdentity(_Model):
    """Everything a restoration depends on."""

    family: StrictStr = Field(pattern=_FAMILY_ID)
    model: StrictStr = Field(pattern=_REPOSITORY, max_length=256)
    revision: StrictStr = Field(pattern=_REVISION)
    dtype: RestorerDtype
    # TF32 matmuls change float32 outputs, so the policy is part of the identity.
    allow_tf32: StrictBool
    max_input_tokens: StrictInt = Field(ge=1)
    max_new_tokens: StrictInt = Field(ge=1)
    num_beams: StrictInt = Field(ge=1)


class RestorerSettings(_Model):
    """The restorer pool member: artifacts, resources, bounds and deadlines."""

    identity: RestorerIdentity
    snapshot_path: StrictStr
    manifest_sha256: StrictStr
    allow_download: StrictBool
    attention_implementation: RestorerAttention
    max_batch_prompts: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0)
    load_timeout_seconds: StrictFloat = Field(gt=0)
    close_timeout_seconds: StrictFloat = Field(gt=0)
    resource_probe_timeout_seconds: StrictFloat = Field(gt=0)
    # Device, RAM, per-GPU VRAM budget, reserve, threads, sharing and unload live here; the
    # pool-member capability table (``pool_member_resources``) bounds the choices.
    resources: ResourceSettings
    gpu_lease: GpuLeaseSettings | None
    cache_path: StrictStr
    temp_path: StrictStr

    @model_validator(mode="before")
    @classmethod
    def refuse_removed_keys(cls, value: object) -> object:
        refuse_removed_resource_keys(value, MEMBER_REMOVED_RESOURCE_KEYS, "restorer")
        return value

    @field_validator("snapshot_path")
    @classmethod
    def under_models(cls, value: str) -> str:
        return _relative_under(value, "models", "restorer snapshot_path")

    @field_validator("cache_path")
    @classmethod
    def under_cache(cls, value: str) -> str:
        return _relative_under(value, ".cache", "restorer cache_path")

    @field_validator("temp_path")
    @classmethod
    def under_tmp(cls, value: str) -> str:
        return _relative_under(value, ".tmp", "restorer temp_path")

    @field_validator("manifest_sha256")
    @classmethod
    def manifest_digest(cls, value: str) -> str:
        if _SHA256.fullmatch(value) is None:
            raise ValueError("restorer manifest_sha256 must be sha256 hex")
        return value

    @model_validator(mode="after")
    def consistent(self) -> Self:
        timeouts = (
            self.request_timeout_seconds,
            self.load_timeout_seconds,
            self.close_timeout_seconds,
            self.resource_probe_timeout_seconds,
        )
        if any(not math.isfinite(value) for value in timeouts):
            raise ValueError("restorer timeouts must be finite")
        validate_pool_member_resources(self.resources)
        validate_pool_member_host_set(
            None if self.gpu_lease is None else self.gpu_lease.host_service_set
        )
        # The member's own lease wait (the standalone evaluation harness) must end before the
        # load deadline; the pool takes the same wait from its gpu_sharing (load_pool_profiles
        # refuses a difference).
        validate_resource_lease(
            self.resources,
            self.gpu_lease,
            deadline_seconds=self.load_timeout_seconds,
            label="restorer",
        )
        # The snapshot is acquired once from the pinned revision, never at run time.
        if self.allow_download:
            raise ValueError("a pinned restorer snapshot is verified, not downloaded")
        return self

    @property
    def device_ids(self) -> tuple[str, ...]:
        """The member's device: ``("cpu",)`` or ``cuda:<id>``."""
        return pool_member_device_ids(self.resources)

    @property
    def max_ram_bytes(self) -> int:
        return self.resources.ram_budget_bytes

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        return gpu_sharing_view(self.resources, self.gpu_lease)

    def vram_budget_bytes(self, device: str) -> int:
        """The VRAM budget of the member on ``device`` (0 on the CPU)."""
        return pool_member_vram_budget_bytes(self.resources, device)


def load_restorer_profile(root: Path, profile: Path) -> RestorerSettings:
    """The ``diacritics_restorer`` block of a YAML profile under ``<root>/configs``."""

    from .config import UniqueKeySafeLoader

    base = (root / "configs").resolve()
    path = (profile if profile.is_absolute() else root / profile).resolve()
    if not path.is_relative_to(base):
        raise ValueError("the restorer profile must lie under configs/")
    data = path.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise ValueError("the restorer profile is empty or too large")
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (UnicodeError, yaml.YAMLError) as error:
        raise ValueError("the restorer profile is not valid YAML") from error
    if not isinstance(raw, dict) or set(raw) != {PROFILE_KEY}:
        raise ValueError(f"the restorer profile holds exactly one {PROFILE_KEY!r} block")
    return RestorerSettings.model_validate(raw[PROFILE_KEY])


class _RejectingOfflineDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("restorer verification must not download artifacts")


def verify_restorer_snapshot(
    root: Path,
    settings: RestorerSettings,
    *,
    manifest_root: Path | None = None,
    bootstrapper: ArtifactBootstrapper | None = None,
) -> Path:
    """Return the exact verified local snapshot without network or credential access.

    ``root`` holds ``models/``; ``manifest_root`` (default ``root``) is the checkout whose
    ``configs/artifacts/`` holds the committed manifest. The verifier refuses any file the
    manifest does not list, so a pickle dropped into the snapshot fails verification.
    """

    try:
        identity = settings.identity
        if (
            identity.family != RESTORER_FAMILY
            or identity.model != RESTORER_MODEL
            or identity.revision != RESTORER_REVISION
            or settings.manifest_sha256 != RESTORER_MANIFEST_SHA256
        ):
            raise ValueError("restorer identity is not the pinned offline snapshot")
        paths = ProjectPaths(root)
        manifest_paths = paths if manifest_root is None else ProjectPaths(manifest_root)
        source_manifest = load_artifact_manifest(manifest_paths, RESTORER_MANIFEST_PATH)
        validate_restorer_manifest(source_manifest)
        snapshot = paths.resolve(settings.snapshot_path, approved_directories={"models"})
        manifest = relocate_artifact_manifest(paths, source_manifest, snapshot)
        verifier = bootstrapper or ArtifactBootstrapper(
            paths, _RejectingOfflineDownloader(), policy=DownloadPolicy(enabled=False)
        )
        if verifier.paths.root != paths.root:
            raise ValueError("restorer verifier uses a different project root")
        verified = verifier.verify(manifest)
        if verified.directory != snapshot:
            raise ValueError("verified restorer directory does not match configuration")
        return verified.directory
    except (
        ArtifactBootstrapError,
        ArtifactManifestError,
        ArtifactVerificationError,
        OSError,
        ValueError,
    ):
        raise RestorerArtifactError() from None


def validate_restorer_manifest(manifest: ArtifactManifest) -> None:
    """The pinned safetensors-only file set, digest and byte total."""

    if any(
        PurePosixPath(item.filename).suffix.lower() in PICKLE_SUFFIXES for item in manifest.files
    ):
        raise ArtifactManifestError("restorer manifest lists a pickle file")
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != RESTORER_MODEL
        or manifest.revision != RESTORER_REVISION
        or manifest.sha256 != RESTORER_MANIFEST_SHA256
        or manifest.archives
        or {(item.role, item.filename) for item in manifest.files} != _RESTORER_FILES
        or sum(item.size_bytes or 0 for item in manifest.files) != RESTORER_SNAPSHOT_BYTES
    ):
        raise ArtifactManifestError(
            "restorer manifest does not match the approved safetensors snapshot"
        )


__all__ = [
    "PICKLE_SUFFIXES",
    "RESTORATION_STATUSES",
    "RESTORER_MANIFEST_PATH",
    "RESTORER_MANIFEST_SHA256",
    "RESTORER_MODEL",
    "RESTORER_REVISION",
    "RESTORER_SNAPSHOT_BYTES",
    "RestorationStatus",
    "RestorerArtifactError",
    "RestorerIdentity",
    "RestorerSettings",
    "load_restorer_profile",
    "restoration_eligible",
    "restoration_integrity",
    "validate_restorer_manifest",
    "verify_restorer_snapshot",
]
