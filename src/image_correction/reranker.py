"""Cross-encoder reranker profile (R3-CONCEPT-RETRIEVAL): identity, artifacts, bounds, resources.

The reranker is an in-process member of the knowledge host's ``ConceptModelPool`` (decision
411): the pool loads the Transformers backend (``qwen_reranker_backend``) and owns its
residency, so this module holds only the validated profile. No served ``rerank-v1`` route
exists, hence no listener, client or service-key keys (decision 411; R3-SERVICE-RESOURCES B4);
a served route would return through a new decision. Devices, RAM and VRAM budgets, sharing and
unload behaviour live in the shared ``resources`` block (``pool_member_resources``).

Scores feed fitted thresholds, so a score is only usable under the exact identity that
produced it: family, model, revision, instruction, dtype and token bound. ``RerankerIdentity``
digests all of them together with the ``rerank-v1`` score-protocol marker.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Final, Literal, Self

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

from image_correction.config import (
    GpuLeaseSettings,
    GpuSharingSettings,
    UniqueKeySafeLoader,
    gpu_sharing_view,
    refuse_removed_resource_keys,
    validate_resource_lease,
)
from image_correction.pool_member_resources import (
    MEMBER_REMOVED_RESOURCE_KEYS,
    pool_member_device_ids,
    pool_member_vram_budget_bytes,
    validate_pool_member_host_set,
    validate_pool_member_resources,
)
from image_correction.resource_settings import ResourceSettings

# Protocol-bound: the score-protocol marker bound into the identity digest, so fitted
# thresholds keep their digest (the marker names the score definition, not a served route).
RERANK_PROTOCOL_VERSION: Final = "rerank-v1"
# Protocol-bound: Hugging Face repository ids and git revisions.
_REPOSITORY: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$"
_REVISION: Final = r"^[0-9a-f]{40}$"
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# Protocol-bound bound of a reranker profile file.
_MAX_PROFILE_BYTES: Final = 262_144

# Keys removed from the service block, each with where it went (decision 411, B4).
RERANKER_REMOVED_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        **MEMBER_REMOVED_RESOURCE_KEYS,
        "unload_when_idle": "resources.lifecycle.unload (the pool owns residency)",
        "idle_timeout_seconds": "the pool's warm_pool block (residency belongs to the pool)",
        "api": "removed: the reranker is an in-process pool member, no served route exists",
        "max_concurrent_requests": "removed: the pool bounds concurrency, no served route exists",
        "max_queue_requests": "removed: the pool bounds concurrency, no served route exists",
    }
)

RerankerFamily = Literal["qwen3_reranker"]
RerankerDtype = Literal["float32", "float16", "bfloat16"]
RerankerAttention = Literal["eager", "sdpa"]


class RerankerModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


def _finite(values: Sequence[float], label: str) -> None:
    if any(not math.isfinite(value) for value in values):
        raise ValueError(f"{label} must be finite")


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


class RerankerIdentity(RerankerModel):
    """Everything a score depends on; thresholds bind to its digest."""

    family: RerankerFamily
    model: StrictStr = Field(pattern=_REPOSITORY, max_length=256)
    revision: StrictStr = Field(pattern=_REVISION)
    instruction: StrictStr = Field(min_length=1)
    dtype: RerankerDtype
    # TF32 matmuls change float32 scores, so the policy is part of the identity.
    allow_tf32: StrictBool
    max_length_tokens: StrictInt = Field(ge=1)

    def digest(self) -> str:
        payload = {**self.model_dump(mode="json"), "protocol": RERANK_PROTOCOL_VERSION}
        data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(data.encode("utf-8")).hexdigest()


class RerankerServiceSettings(RerankerModel):
    """The reranker pool member: model artifacts, resources, bounds and deadlines."""

    identity: RerankerIdentity
    snapshot_path: StrictStr
    manifest_sha256: StrictStr | None
    allow_download: StrictBool
    attention_implementation: RerankerAttention
    max_batch_pairs: StrictInt = Field(ge=1)
    max_documents_per_request: StrictInt = Field(ge=1)
    max_query_characters: StrictInt = Field(ge=1)
    max_document_characters: StrictInt = Field(ge=1)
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
        refuse_removed_resource_keys(value, RERANKER_REMOVED_KEYS, "reranker")
        return value

    @field_validator("snapshot_path")
    @classmethod
    def under_models(cls, value: str) -> str:
        return _relative_under(value, "models", "reranker snapshot_path")

    @field_validator("cache_path")
    @classmethod
    def under_cache(cls, value: str) -> str:
        return _relative_under(value, ".cache", "reranker cache_path")

    @field_validator("temp_path")
    @classmethod
    def under_tmp(cls, value: str) -> str:
        return _relative_under(value, ".tmp", "reranker temp_path")

    @field_validator("manifest_sha256")
    @classmethod
    def manifest_digest(cls, value: str | None) -> str | None:
        if value is not None and _SHA256.fullmatch(value) is None:
            raise ValueError("reranker manifest_sha256 must be sha256 hex")
        return value

    @model_validator(mode="after")
    def consistent(self) -> Self:
        _finite(
            (
                self.request_timeout_seconds,
                self.load_timeout_seconds,
                self.close_timeout_seconds,
                self.resource_probe_timeout_seconds,
            ),
            "reranker timeouts",
        )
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
            label="reranker",
        )
        if self.allow_download and self.manifest_sha256 is not None:
            raise ValueError("a pinned reranker manifest is verified, not downloaded")
        if not self.allow_download and self.manifest_sha256 is None:
            raise ValueError("a local reranker snapshot needs its manifest_sha256")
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


class RerankerProfile(RerankerModel):
    """A reranker profile file: the pool member block."""

    service: RerankerServiceSettings

    @model_validator(mode="before")
    @classmethod
    def refuse_client_block(cls, value: object) -> object:
        if isinstance(value, Mapping) and "client" in value:
            raise ValueError(
                "reranker no longer accepts client: the reranker is an in-process pool member "
                "and no served route exists (decision 411)"
            )
        return value


def load_reranker_profile(root: Path, profile: Path) -> RerankerProfile:
    """The ``reranker`` block of a YAML profile under ``<root>/configs`` (duplicates refused)."""

    base = (root / "configs").resolve()
    path = (profile if profile.is_absolute() else root / profile).resolve()
    if not path.is_relative_to(base):
        raise ValueError("the reranker profile must lie under configs/")
    data = path.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise ValueError("the reranker profile is empty or too large")
    try:
        raw: Any = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (UnicodeError, yaml.YAMLError) as error:
        raise ValueError("the reranker profile is not valid YAML") from error
    if not isinstance(raw, dict) or set(raw) != {"reranker"}:
        raise ValueError("the reranker profile holds exactly one 'reranker' block")
    return RerankerProfile.model_validate(raw["reranker"])


__all__ = [
    "RERANKER_REMOVED_KEYS",
    "RERANK_PROTOCOL_VERSION",
    "RerankerIdentity",
    "RerankerProfile",
    "RerankerServiceSettings",
    "load_reranker_profile",
]
