"""Declared GPU service set of one host (R2 WP12-A1).

A ``configs/hosts/*.yaml`` file lists the standalone GPU service profiles that run on
one host. Before a GPU service serves, it loads that file and every member profile,
computes each member's GPU claims from its own validated settings and rejects the set
when a GPU claimed by a ``dedicated`` member is also claimed by another member. The
serving process must itself be a member, so an undeclared service cannot use the
declaration of another one. The file never holds credentials.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import yaml
from pydantic import Field, ValidationError, field_validator, model_validator

from .config import (
    ConfigurationError,
    FrozenConfigModel,
    GpuSharingSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_service_settings,
)
from .paths import ProjectPathError

# Parser-bound: one host declares a bounded number of GPU services.
MAX_HOST_SERVICE_MEMBERS = 32
# Parser-bound: a host service set is a small YAML document.
MAX_HOST_SERVICE_SET_BYTES = 65_536

GpuServiceKind = Literal["sam3", "editor", "vlm", "embedding"]


class HostServiceSetError(ConfigurationError):
    """The declared host service set is missing, invalid or contradicts a member."""


class HostServiceMember(FrozenConfigModel):
    profile: str = Field(min_length=1, max_length=512)
    kind: GpuServiceKind
    service_id: str | None = Field(min_length=1, max_length=128)

    @field_validator("profile")
    @classmethod
    def validate_profile(cls, value: str) -> str:
        path = PurePosixPath(value.replace("\\", "/"))
        if (
            path.is_absolute()
            or ":" in value
            or not path.parts
            or path.parts[0] != "configs"
            or any(part in {"", ".", ".."} for part in path.parts)
            or path.suffix != ".yaml"
        ):
            raise ValueError("host service member must name a configs/*.yaml profile")
        return value

    @model_validator(mode="after")
    def validate_route(self) -> HostServiceMember:
        if (self.kind == "editor") != (self.service_id is not None):
            raise ValueError("exactly editor members name their editor route")
        return self


class HostServiceSet(FrozenConfigModel):
    schema_version: Literal["0.1"]
    host_id: str = Field(min_length=1, max_length=128)
    lease_directory: str = Field(min_length=1, max_length=512)
    members: tuple[HostServiceMember, ...] = Field(
        min_length=1, max_length=MAX_HOST_SERVICE_MEMBERS
    )

    @field_validator("host_id")
    @classmethod
    def validate_host_id(cls, value: str) -> str:
        if re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", value) is None:
            raise ValueError("host ID is invalid")
        return value

    @model_validator(mode="after")
    def validate_members(self) -> HostServiceSet:
        keys = [
            (PurePosixPath(member.profile.replace("\\", "/")), member.service_id)
            for member in self.members
        ]
        if len(set(keys)) != len(keys):
            raise ValueError("host service set names one member twice")
        return self


@dataclass(frozen=True, slots=True)
class GpuClaim:
    """One member's GPU indices and sharing policy, computed from its own profile."""

    member: HostServiceMember
    sharing: GpuSharingSettings
    gpu_ids: frozenset[int]


def member_gpu_claim(
    settings: RuntimeSettings, kind: GpuServiceKind, service_id: str | None
) -> tuple[GpuSharingSettings | None, frozenset[int]]:
    """Return the sharing block and CUDA indices this service can occupy."""

    if kind == "sam3":
        segmentation = settings.require_segmentation()
        workers = segmentation.max_gpu_workers or 0
        gpus = segmentation.gpu_ids or ()
        used = gpus[:workers] if segmentation.device == "cuda" else ()
        return segmentation.gpu_sharing, frozenset(used)
    if kind == "editor":
        local = (
            settings.editor.local_services.get(service_id)
            if service_id is not None
            else settings.editor.local
        )
        if local is None:
            raise HostServiceSetError("editor member names no configured editor route")
        workers = local.max_gpu_workers or 0
        used_ids = (local.gpu_ids or ())[:workers] if local.device == "cuda" else ()
        return local.gpu_sharing, frozenset(used_ids)
    if kind == "vlm":
        vision = settings.require_vision()
        groups = vision.replica_device_groups()
        return vision.gpu_sharing, frozenset(index for group in groups for index in group)
    knowledge = settings.knowledge
    if knowledge is None:
        raise HostServiceSetError("embedding member has no knowledge section")
    return knowledge.embedding.gpu_sharing, frozenset(knowledge.embedding.cuda_device_indices())


def load_host_service_set(project_root: Path, configured: str) -> HostServiceSet:
    """Load one host service set without following links outside ``configs/hosts``."""

    from .paths import resolve_project_path

    try:
        path = resolve_project_path(
            project_root, configured, approved_directories={"configs"}, require_exists=True
        )
        if path.parent.name != "hosts" or not path.is_file():
            raise HostServiceSetError("host service set must be a configs/hosts file")
        raw = path.read_bytes()
    except (OSError, ProjectPathError) as error:
        raise HostServiceSetError("host service set is unavailable") from error
    if len(raw) > MAX_HOST_SERVICE_SET_BYTES:
        raise HostServiceSetError("host service set exceeds its size bound")
    try:
        payload = yaml.safe_load(raw.decode("utf-8"))
        return HostServiceSet.model_validate(payload)
    except (UnicodeError, yaml.YAMLError, ValidationError) as error:
        raise HostServiceSetError("host service set is invalid") from error


def peer_lease_labels(
    project_root: Path, sharing: Any | None, *, own_label: str
) -> tuple[str, ...] | None:
    """Return the lease labels of the other members of the declared host service set.

    ``None`` means the peers are unknown (no declared set, or it cannot be loaded), which
    a warm holder must treat as a refusal rather than a promise of no contention.
    """

    if sharing is None or sharing.host_service_set is None:
        return None
    try:
        host = load_host_service_set(project_root, sharing.host_service_set)
    except HostServiceSetError:
        return None
    return tuple(sorted({member.kind for member in host.members} - {own_label}))


def validate_host_service_set(
    resolved: ResolvedRuntimeSettings,
    kind: GpuServiceKind,
    *,
    service_id: str | None = None,
) -> tuple[GpuClaim, ...]:
    """Fail closed unless the serving process is a member of a consistent host set.

    A service without GPU sharing or without a declared host set returns no claims.
    """

    own_sharing, _ = member_gpu_claim(resolved.settings, kind, service_id)
    if own_sharing is None or own_sharing.host_service_set is None:
        return ()
    root = resolved.project_paths.root
    host = load_host_service_set(root, own_sharing.host_service_set)
    if _normal(host.lease_directory) != _normal(own_sharing.lease_directory):
        raise HostServiceSetError("service lease directory differs from its host service set")
    if resolved.config_path is None:
        raise HostServiceSetError("host service set validation requires a loaded profile")
    own_profile = resolved.config_path.resolve()
    claims: list[GpuClaim] = []
    is_member = False
    for member in host.members:
        member_path = (root / member.profile).resolve()
        try:
            member_settings = load_service_settings(member.profile, root, member.kind)
        except ConfigurationError as error:
            raise HostServiceSetError("a host service set member profile is invalid") from error
        sharing, gpu_ids = member_gpu_claim(
            member_settings.settings, member.kind, member.service_id
        )
        if sharing is None or not gpu_ids:
            raise HostServiceSetError("a host service set member uses no shared GPU")
        if _normal(sharing.lease_directory) != _normal(host.lease_directory):
            raise HostServiceSetError("a host service set member uses another lease directory")
        if sharing.host_service_set is None or _normal(sharing.host_service_set) != _normal(
            own_sharing.host_service_set
        ):
            raise HostServiceSetError("a host service set member declares another host set")
        claims.append(GpuClaim(member=member, sharing=sharing, gpu_ids=gpu_ids))
        if member_path == own_profile and member.kind == kind and member.service_id == service_id:
            is_member = True
    if not is_member:
        raise HostServiceSetError("this service is not a member of its declared host service set")
    for gpu in sorted({gpu for claim in claims for gpu in claim.gpu_ids}):
        claimants = [claim for claim in claims if gpu in claim.gpu_ids]
        if len(claimants) > 1 and any(claim.sharing.mode == "dedicated" for claim in claimants):
            raise HostServiceSetError(f"dedicated GPU {gpu} is claimed by more than one service")
    return tuple(claims)


def _normal(value: str) -> str:
    return PurePosixPath(value.replace("\\", "/").removeprefix("./")).as_posix()


__all__ = [
    "GpuClaim",
    "HostServiceMember",
    "HostServiceSet",
    "HostServiceSetError",
    "load_host_service_set",
    "member_gpu_claim",
    "peer_lease_labels",
    "validate_host_service_set",
]
