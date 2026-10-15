"""Profile of the shared CPU live-run preflight (R3-GPU-PREFLIGHT, decision 337(2)).

One validated YAML file under ``configs/preflight/`` configures one run kind. Every field
is required (a missing field is refused, never defaulted) and unknown fields are refused.
``enabled`` is an explicit value: a profile with ``enabled: false`` is refused by name, so a
GPU run can never silently skip the preflight. The runtime profiles and outputs it names are
bound to what the entry point actually receives (``gpu_preflight.RunBinding``).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

from image_correction.config import UniqueKeySafeLoader
from image_correction.paths import ProjectPathError, ProjectPaths

PROFILE_SCHEMA: Final = "gpu-preflight-profile/1"
# Parser bound for the profile file itself (a protocol limit, not a deployment choice).
MAX_PROFILE_BYTES: Final = 65_536
PROFILE_DIRECTORIES: Final = frozenset({"configs"})
OUTPUT_DIRECTORIES: Final = frozenset({"runs"})
RUNTIME_PROFILE_DIRECTORIES: Final = frozenset({"configs"})

ArtifactGroup = Literal["sam3", "editor_local", "vlm_qwen_gguf", "ocr_reader"]
ArtifactCheck = Literal["full", "size_and_manifest"]
SmiRequirement = Literal["required", "optional"]

_NAME: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Protocol-bound: the loader's credential keys (config.load_runtime_settings) include
# ``editor_route:<service id>`` and ``openai_images_route:<route id>``, and the ids may hold
# ``. : -`` and capitals, so every key the loader can produce is requirable; a name the
# runtime profile does not configure fails as ``credential_not_configured``, never silently.
_CREDENTIAL_NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}$")
_PROCESS: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$")


class PreflightProfileError(ValueError):
    """The preflight profile is missing, unreadable, invalid, disabled or points outside."""


class _Model(BaseModel):
    # Not model-strict: YAML lists become tuples; every scalar is strict per field.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


ProjectRelativePath = Annotated[StrictStr, Field(min_length=1, max_length=512)]


def _syntactic_path(value: str) -> str:
    text = value.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or ".." in text.split("/"):
        raise ValueError("a profile path is project-relative without traversal")
    return value


class GpuSettings(_Model):
    """Which GPUs the run uses and what may already be on them."""

    # Empty means the run starts no local GPU work (an HTTP client of a running service).
    gpu_ids: tuple[Annotated[StrictInt, Field(ge=0)], ...]
    lease_directory: ProjectRelativePath
    nvidia_smi: SmiRequirement
    nvidia_smi_timeout_seconds: Annotated[StrictFloat, Field(gt=0.0, allow_inf_nan=False)]
    # Memory already used on a selected GPU above which the run is refused.
    max_used_memory_mib: Annotated[StrictInt, Field(ge=0)]
    # Compute processes allowed to be resident on a selected GPU (e.g. a desktop app).
    allowed_resident_processes: tuple[Annotated[StrictStr, Field(pattern=_PROCESS.pattern)], ...]

    @model_validator(mode="after")
    def validate_gpu(self) -> Self:
        if len(set(self.gpu_ids)) != len(self.gpu_ids):
            raise ValueError("gpu_ids names one GPU twice")
        _syntactic_path(self.lease_directory)
        if self.lease_directory.replace("\\", "/").split("/")[0] != ".tmp":
            raise ValueError("the lease directory is under .tmp")
        return self


class PreflightProfile(_Model):
    schema_id: Annotated[StrictStr, Field(alias="schema")]
    enabled: StrictBool
    run_kind: Annotated[StrictStr, Field(pattern=_NAME.pattern)]
    runtime_profiles: tuple[ProjectRelativePath, ...] = Field(min_length=1, max_length=16)
    artifact_groups: tuple[ArtifactGroup, ...]
    artifact_check: ArtifactCheck
    outputs: tuple[ProjectRelativePath, ...]
    # Names of the runtime profile's credential files whose existence (never content) is needed.
    required_credentials: tuple[Annotated[StrictStr, Field(pattern=_CREDENTIAL_NAME.pattern)], ...]
    gpu: GpuSettings

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, populate_by_name=True
    )

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        if self.schema_id != PROFILE_SCHEMA:
            raise ValueError(f"schema must be {PROFILE_SCHEMA}")
        for value in (*self.runtime_profiles, *self.outputs):
            _syntactic_path(value)
        for name, values in (
            ("runtime_profiles", self.runtime_profiles),
            ("artifact_groups", self.artifact_groups),
            ("outputs", self.outputs),
            ("required_credentials", self.required_credentials),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"{name} repeats a value")
        return self


@dataclass(frozen=True, slots=True)
class LoadedPreflightProfile:
    profile: PreflightProfile
    sha256: str
    path: Path


def profile_sha256(profile: PreflightProfile) -> str:
    body = json.dumps(profile.model_dump(mode="json", by_alias=True), sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def load_preflight_profile(paths: ProjectPaths, candidate: str | Path) -> LoadedPreflightProfile:
    """Read and validate the profile under ``configs/``; every refusal names its cause."""

    try:
        resolved = paths.resolve(
            candidate, approved_directories=PROFILE_DIRECTORIES, require_exists=True
        )
        with resolved.open("rb") as handle:
            encoded = handle.read(MAX_PROFILE_BYTES + 1)
        if len(encoded) > MAX_PROFILE_BYTES:
            raise PreflightProfileError("the preflight profile exceeds its size bound")
        raw: Any = yaml.load(encoded.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise PreflightProfileError(
            f"preflight_profile_unreadable: {str(candidate)!r} could not be loaded "
            f"(it must be a file under configs/): {error}"
        ) from error
    try:
        profile = PreflightProfile.model_validate(raw)
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "document"
        raise PreflightProfileError(
            f"preflight_profile_invalid: {str(candidate)!r} has {error.error_count()} error(s); "
            f"first at {where}: {first['msg']}"
        ) from None
    if not profile.enabled:
        raise PreflightProfileError(
            f"preflight_disabled: {str(candidate)!r} sets enabled: false; a GPU run is refused "
            "until the preflight profile is enabled"
        )
    return LoadedPreflightProfile(profile=profile, sha256=profile_sha256(profile), path=resolved)
