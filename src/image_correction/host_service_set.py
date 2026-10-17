"""Declared GPU service set of one host (R2 WP12-A1; ``host-resources/1`` since B2).

A ``configs/hosts/*.yaml`` file (``resource_admission.HostResourceProfile``) names the host's
GPUs with their board totals, the shared lease directory and the standalone GPU service
profiles that run on it. Before a GPU service serves, it loads that file and every member
profile, computes each member's GPU claims from its own validated settings and refuses the
set when:

* a member profile is invalid, uses another lease directory or declares another host file;
* a GPU claimed by a ``dedicated`` (``exclusive``) member is also claimed by another member;
* a member claims a GPU the host does not declare;
* the members that carry a ``resources`` block do not fit the board totals
  (``resource_admission.admit_static``: per-worker budget plus reserve, phases, idle bytes);
* a ``budgeted`` member shares a GPU with a member that has no ``resources`` block (its
  bytes are unknown; PM answer Q2; every managed GPU service carries one since batch B3);
* a ``reranker`` member is listed (no reranker service exists until batch B4; Q3).

The serving process must itself be a member, so an undeclared service cannot use the
declaration of another one. A ``budgeted`` service also obtains its ledger claim here
(:func:`budgeted_lease_claim`): its per-GPU need and each GPU's budgeted capacity. The file
never holds credentials. The ``0.1`` schema (no GPU totals) is refused by name.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from pydantic import ValidationError

from .config import (
    ConfigurationError,
    GpuSharingSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_service_settings,
)
from .gpu_ledger import BudgetedClaim, GpuCapacity
from .paths import ProjectPathError
from .resource_admission import (
    AdmissionError,
    GpuBudgetClaim,
    HostMember,
    HostResourceProfile,
    HostServiceKind,
    admit_static,
    budgeted_capacity,
    claim_from_resources,
)
from .resource_settings import ResourceSettings

# Parser-bound: a host profile is a small YAML document.
MAX_HOST_SERVICE_SET_BYTES = 65_536
# The host-file vocabulary; kept under the historic names for existing callers.
GpuServiceKind = HostServiceKind
HostServiceMember = HostMember
HostServiceSet = HostResourceProfile


class HostServiceSetError(ConfigurationError):
    """The declared host service set is missing, invalid or contradicts a member."""


@dataclass(frozen=True, slots=True)
class GpuClaim:
    """One member's GPU indices, sharing policy and (if declared) resource block."""

    member: HostMember
    sharing: GpuSharingSettings
    gpu_ids: frozenset[int]
    resources: ResourceSettings | None = None


def member_gpu_claim(
    settings: RuntimeSettings, kind: GpuServiceKind, service_id: str | None
) -> tuple[GpuSharingSettings | None, frozenset[int]]:
    """Return the sharing block and CUDA indices this service can occupy."""

    sharing, gpu_ids, _ = _member_claim(settings, kind, service_id)
    return sharing, gpu_ids


def _member_claim(
    settings: RuntimeSettings, kind: GpuServiceKind, service_id: str | None
) -> tuple[GpuSharingSettings | None, frozenset[int], ResourceSettings | None]:
    if kind == "sam3":
        segmentation = settings.require_segmentation()
        resources = segmentation.resources
        return (
            segmentation.gpu_sharing,
            frozenset() if resources is None else _cuda_ids(resources),
            resources,
        )
    if kind == "editor":
        local = (
            settings.editor.local_services.get(service_id)
            if service_id is not None
            else settings.editor.local
        )
        if local is None:
            raise HostServiceSetError("editor member names no configured editor route")
        resources = local.resources
        return (
            local.gpu_sharing,
            frozenset() if resources is None else _cuda_ids(resources),
            resources,
        )
    if kind == "vlm":
        vision = settings.require_vision()
        groups = vision.replica_device_groups()
        # An external VLM keeps no resources block; its replicas run elsewhere.
        return (
            vision.gpu_sharing,
            frozenset(index for group in groups for index in group),
            vision.resources if groups else None,
        )
    if kind == "embedding":
        binding = settings.served_embedding_binding()
        if binding is None:
            raise HostServiceSetError("embedding member has no embedding section")
        return binding.gpu_sharing, frozenset(binding.cuda_device_indices()), binding.resources
    if kind == "dino":
        dino = settings.dino
        if dino is None:
            raise HostServiceSetError("dino member has no dino section")
        return dino.gpu_sharing, _cuda_ids(dino.resources), dino.resources
    if kind == "ocr":
        ocr = settings.ocr
        if ocr is None:
            raise HostServiceSetError("ocr member has no ocr section")
        return ocr.gpu_sharing, _cuda_ids(ocr.resources), ocr.resources
    # The vocabulary names it so a host file can be written ahead; no service exists yet.
    raise HostServiceSetError("reranker members are refused: no reranker service exists (B4)")


def _cuda_ids(resources: ResourceSettings) -> frozenset[int]:
    return frozenset(resources.gpu_ids) if resources.device == "cuda" else frozenset()


def load_host_service_set(project_root: Path, configured: str) -> HostResourceProfile:
    """Load one host profile without following links outside ``configs/hosts``."""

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
    except (UnicodeError, yaml.YAMLError) as error:
        raise HostServiceSetError("host service set is invalid") from error
    if isinstance(payload, dict) and payload.get("schema_version") == "0.1":
        raise HostServiceSetError(
            "host service set schema 0.1 is replaced by host-resources/1: declare "
            "gpus [{id, vram_total_bytes}] (R3-SERVICE-RESOURCES B2)"
        )
    try:
        return HostResourceProfile.model_validate(payload)
    except ValidationError as error:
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

    return _validate(resolved, kind, service_id)[0]


def budgeted_lease_claim(
    resolved: ResolvedRuntimeSettings,
    kind: GpuServiceKind,
    *,
    service_id: str | None = None,
) -> BudgetedClaim | None:
    """The ledger claim of a ``budgeted`` service; ``None`` for any other share.

    Validates the whole host set first (the capacity is only meaningful for a consistent,
    admitted set).
    """

    return _validate(resolved, kind, service_id)[1]


def _validate(
    resolved: ResolvedRuntimeSettings, kind: GpuServiceKind, service_id: str | None
) -> tuple[tuple[GpuClaim, ...], BudgetedClaim | None]:
    own_sharing, _, own_resources = _member_claim(resolved.settings, kind, service_id)
    if own_sharing is None or own_sharing.host_service_set is None:
        if own_sharing is not None and own_sharing.mode == "budgeted":
            raise HostServiceSetError("a budgeted service requires a declared host profile")
        return (), None
    root = resolved.project_paths.root
    host = load_host_service_set(root, own_sharing.host_service_set)
    if _normal(host.lease_directory) != _normal(own_sharing.lease_directory):
        raise HostServiceSetError("service lease directory differs from its host service set")
    if resolved.config_path is None:
        raise HostServiceSetError("host service set validation requires a loaded profile")
    own_profile = resolved.config_path.resolve()
    claims: list[GpuClaim] = []
    own: GpuClaim | None = None
    for member in host.members:
        if member.kind == "reranker":
            raise HostServiceSetError(
                "reranker members are refused: no reranker service exists (B4)"
            )
        member_path = (root / member.profile).resolve()
        try:
            member_settings = _load_member(root, member)
        except ConfigurationError as error:
            raise HostServiceSetError("a host service set member profile is invalid") from error
        sharing, gpu_ids, resources = _member_claim(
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
        claim = GpuClaim(member=member, sharing=sharing, gpu_ids=gpu_ids, resources=resources)
        claims.append(claim)
        if member_path == own_profile and member.kind == kind and member.service_id == service_id:
            own = claim
    if own is None:
        raise HostServiceSetError("this service is not a member of its declared host service set")
    if own_resources is not None and own.resources != own_resources:
        raise HostServiceSetError("this service's resources differ from its host member profile")
    budget_claims = _check_gpus(host, claims)
    if own_sharing.mode != "budgeted":
        return tuple(claims), None
    assert own.resources is not None  # only a resources block maps to budgeted
    own_budget = claim_from_resources(_label(own.member), own.resources)
    assert own_budget is not None
    totals = host.vram_totals()
    try:
        capacity = {
            gpu: GpuCapacity(totals[gpu], budgeted_capacity(totals[gpu], gpu, budget_claims))
            for gpu in own_budget.budgets
        }
        ledger_claim = BudgetedClaim(
            need_bytes={gpu: own_budget.need_bytes(gpu) for gpu in own_budget.budgets},
            capacity=capacity,
        )
    except (AdmissionError, ValueError) as error:
        raise HostServiceSetError(str(error)) from error
    return tuple(claims), ledger_claim


def _load_member(root: Path, member: HostMember) -> ResolvedRuntimeSettings:
    """Load a member so its claim obeys the rules its own service applies.

    The OCR resource rules live in its owned loader. The DINO ones run in the shared shape,
    so this module never imports a DINO module (qualified evidence scopes stay DINO-free).
    """

    if member.kind == "ocr":
        from .ocr_settings import load_ocr_service_settings

        return load_ocr_service_settings(member.profile, root)
    if member.kind == "reranker":  # refused by the caller; no loader exists until B4
        raise HostServiceSetError("reranker members are refused: no reranker service exists (B4)")
    return load_service_settings(member.profile, root, member.kind)


def _check_gpus(host: HostResourceProfile, claims: list[GpuClaim]) -> list[GpuBudgetClaim]:
    """Every GPU is declared; exclusivity, legacy co-tenancy and the byte admission hold."""

    totals = host.vram_totals()
    budget_claims: list[GpuBudgetClaim] = []
    for claim in claims:
        if claim.resources is None:
            continue
        converted = claim_from_resources(_label(claim.member), claim.resources)
        if converted is not None:
            budget_claims.append(converted)
    for gpu in sorted({gpu for claim in claims for gpu in claim.gpu_ids}):
        if gpu not in totals:
            raise HostServiceSetError(f"GPU {gpu} is not declared by the host profile")
        claimants = [claim for claim in claims if gpu in claim.gpu_ids]
        if len(claimants) > 1 and any(claim.sharing.mode == "dedicated" for claim in claimants):
            raise HostServiceSetError(f"dedicated GPU {gpu} is claimed by more than one service")
        if any(claim.sharing.mode == "budgeted" for claim in claimants) and any(
            claim.resources is None for claim in claimants
        ):
            raise HostServiceSetError(
                f"budgeted GPU {gpu} is also claimed by a member without a resources block, "
                "whose bytes cannot be admitted"
            )
    try:
        admit_static(totals, budget_claims)
    except AdmissionError as error:
        raise HostServiceSetError(str(error)) from error
    return budget_claims


def _label(member: HostMember) -> str:
    suffix = "" if member.service_id is None else f"#{member.service_id}"
    return f"{member.kind}:{_normal(member.profile)}{suffix}"


def _normal(value: str) -> str:
    return PurePosixPath(value.replace("\\", "/").removeprefix("./")).as_posix()


__all__ = [
    "GpuClaim",
    "GpuServiceKind",
    "HostServiceMember",
    "HostServiceSet",
    "HostServiceSetError",
    "budgeted_lease_claim",
    "load_host_service_set",
    "member_gpu_claim",
    "peer_lease_labels",
    "validate_host_service_set",
]
