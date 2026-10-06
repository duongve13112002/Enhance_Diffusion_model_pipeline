"""Owned B3 loopback cluster driver; CPU dry-run is separate from confirmed live work.

Existing security, serve commands and keyed editor qualification remain authoritative.
No provider document or exception text is persisted. All credentials are generated here.
"""

from __future__ import annotations

import _thread
import argparse
import base64
import concurrent.futures
import copy
import hashlib
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol, cast

import httpx
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    ValidationError,
    model_validator,
)

from .config import (
    STANDALONE_COMMON_SECTIONS,
    ResolvedRuntimeSettings,
    ServiceProfileKind,
    load_service_settings,
)
from .correction_jobs import CorrectionJobState
from .correction_jobs_api import CorrectionJobReceipt, CorrectionJobSubmissionEnvelope
from .editor_concurrency_smoke import run_sdxl_editor_service_concurrency_smoke
from .images_edit_endpoint import IMAGES_EDIT_PATH
from .images_edit_qualification import (
    MAX_POLL_MILLISECONDS,
    MIN_POLL_MILLISECONDS,
    ImagesEditQualificationError,
    _boundary_transport,
    _checked_json,
    _owned_https_transport,
    plan_images_edit_qualification,
    run_images_edit_qualification,
    uniform_png,
    wire_mask,
)
from .knowledge_runtime import assemble_knowledge_runtime_settings
from .linux_process_ownership import LinuxLaunchError, LinuxOwnedProcess
from .managed_service_server import managed_runtime_environment
from .openai_embeddings import OpenAIEmbeddingClient, OpenAIEmbeddingConfig, OpenAIEmbeddingError
from .outbound_tls import client_verify
from .owned_service_diagnostics import (
    CREDENTIALS_REFUSED,
    SETUP_REFUSED,
    failure_events,
    run_with_diagnostics,
    startup_failure,
)
from .owned_service_events import EVENTS
from .paths import ProjectPaths
from .sam3_client import validate_sam_response
from .sam3_contracts import SamQuery, SamRequest, SamResponse
from .sam3_process_ownership import WindowsJob
from .secrets import _WINDOWS_ACL_PROBE_TIMEOUT_SECONDS, SecretLoader
from .windows_acl_adapter import (
    trusted_powershell,
    trusted_powershell_environment,
    trusted_powershell_working_directory,
)

# Protocol identities and fixed startup order, not deployment defaults.
SERVICES: tuple[ServiceProfileKind, ...] = (
    "vlm",
    "sam3",
    "editor",
    "embedding",
    "knowledge",
    "correction",
)
GPU_SERVICES = ("vlm", "sam3", "editor", "embedding")
COMMANDS: dict[str, str] = dict(
    zip(
        SERVICES,
        (
            "vlm-serve",
            "sam3-serve",
            "editor-serve",
            "embedding-serve",
            "knowledge-serve",
            "correction-serve",
        ),
        strict=True,
    )
)
KINDS: dict[str, ServiceProfileKind] = {name: name for name in SERVICES}
REPORT_SCHEMA: Literal["b3-cluster-smoke-v1"] = "b3-cluster-smoke-v1"
MAX_RESPONSE_BYTES = 16_777_216  # Bounded wire/parser limit.
TOKEN_BYTES = 48  # Safety-bound entropy for disposable credentials.
STOP_SUFFIX = ".stop"  # Launcher-child control protocol.
# Protocol-bound credential schemes. The SAM 3 routes and the project editor routes take the
# key itself as the whole header value; the editor Images Edit route follows the OpenAI SDK
# convention (`Bearer <key>`), see `editor_service.create_editor_app`.
RAW_KEY_SERVICES = frozenset({"sam3", "editor"})
BEARER_ROUTES = frozenset({("editor", IMAGES_EDIT_PATH)})
Reason = Literal[
    "setup_refused",
    "credential_permissions_refused",
    "owned_child_credentials_refused",
    "owned_child_setup_refused",
    "live_confirmation_required",
    "editor_evidence_required",
    "startup_timeout",
    "child_crashed",
    "boundary_refused",
    "request_timeout",
    "response_invalid",
    "idle_lease_refused",
    "device_mismatch",
    "jobs_refused",
    "jobs_timeout",
    "probe_refused",
    "lease_timeout_below_probe_hold",
    "shared_gpu_lease_budget_unsatisfiable",
    "interrupted",
    "unexpected_exception",
    "cleanup_failed",
    "gpu_not_returned",
    "secret_scan_refused",
]


class LauncherError(RuntimeError):
    """Fixed, non-sensitive failure code only."""

    def __init__(self, code: Reason, services: tuple[str, ...] = ()):
        self.code = code
        # Fixed service identities only; never arbitrary settings or exception text.
        if any(service not in GPU_SERVICES for service in services):
            raise ValueError("unknown GPU service")
        self.services = services
        super().__init__(code)


# Protocol-bound diagnosis, never response text or arbitrary exception messages.
ProbeReason = Literal[
    "settings_refused",
    "request_budget_refused",
    "deadline_exceeded",
    "cancelled",
    "service_http_refused",
    "request_transport_refused",
    "response_invalid",
    "unexpected_failure",
    "interrupted",
]

# Protocol-bound projections: only known typed codes carry provenance across wrappers.
LAUNCHER_PROBE_REASONS: dict[str, ProbeReason] = {
    "setup_refused": "settings_refused",
    "editor_evidence_required": "settings_refused",
    "lease_timeout_below_probe_hold": "request_budget_refused",
    "shared_gpu_lease_budget_unsatisfiable": "request_budget_refused",
    "jobs_timeout": "deadline_exceeded",
    "request_timeout": "deadline_exceeded",
    "jobs_refused": "service_http_refused",
    "boundary_refused": "request_transport_refused",
    "response_invalid": "response_invalid",
    "device_mismatch": "response_invalid",
    "idle_lease_refused": "response_invalid",
    "interrupted": "interrupted",
}
EMBEDDING_PROBE_REASONS: dict[str, ProbeReason] = {
    "embedding_timeout": "deadline_exceeded",
    "embedding_http_refused": "service_http_refused",
    "embedding_request_failed": "request_transport_refused",
    "embedding_response_invalid": "response_invalid",
    "embedding_overloaded": "request_budget_refused",
    "embedding_client_closed": "settings_refused",
    "embedding_close_failed": "unexpected_failure",
    "embedding_input_invalid": "settings_refused",
    "embedding_batch_size_invalid": "request_budget_refused",
    "embedding_input_too_large": "request_budget_refused",
    "embedding_model_mismatch": "response_invalid",
    "embedding_count_mismatch": "response_invalid",
    "embedding_index_mismatch": "response_invalid",
    "embedding_vector_invalid": "response_invalid",
    "embedding_dimension_mismatch": "response_invalid",
    "embedding_vector_non_finite": "response_invalid",
    "embedding_response_too_large": "response_invalid",
}


def probe_failure_reason(error: BaseException) -> ProbeReason:
    if isinstance(error, ProbeRefusedError):
        return error.subreason
    if isinstance(error, LauncherError):
        return LAUNCHER_PROBE_REASONS.get(error.code, "unexpected_failure")
    if isinstance(error, OpenAIEmbeddingError):
        return EMBEDDING_PROBE_REASONS.get(error.code, "unexpected_failure")
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "deadline_exceeded"
    if isinstance(error, ValueError):
        return "response_invalid"
    return "unexpected_failure"


class ProbeRefusedError(LauncherError):
    def __init__(self, subreason: ProbeReason):
        self.subreason = subreason
        super().__init__("probe_refused")


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class QualificationSettings(StrictModel):
    source_path: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_directory: str
    service_output_directory: str
    prompt: str = Field(min_length=1, max_length=16384, repr=False)
    seed: StrictInt = Field(ge=0, le=2_147_483_647)
    strength: float = Field(gt=0, lt=1)
    rounds: StrictInt = Field(ge=1, le=8)
    poll_milliseconds: StrictInt = Field(ge=MIN_POLL_MILLISECONDS, le=MAX_POLL_MILLISECONDS)


class JobInput(StrictModel):
    source_path: str
    envelope_path: str


class ProbeSettings(StrictModel):
    request_count: StrictInt = Field(ge=1, le=32)
    width: StrictInt = Field(ge=64, le=1536, multiple_of=8)
    height: StrictInt = Field(ge=64, le=1536, multiple_of=8)
    deadline_seconds: StrictFloat = Field(gt=0, le=600)
    prompt: str = Field(min_length=1, max_length=512, repr=False)


class EditorProbeSettings(ProbeSettings):
    seed: StrictInt = Field(ge=0, le=2_147_483_647)
    strength: StrictFloat = Field(gt=0, lt=1)


class LauncherSettings(StrictModel):
    """Every operational setting is required; examples own the defaults."""

    bind_host: Literal["127.0.0.1", "::1"]
    ports: dict[str, StrictInt]
    vlm_private_port_base: StrictInt = Field(ge=1024, le=65535)
    profile_paths: dict[str, str]
    startup_seconds: StrictFloat = Field(gt=0, le=3600)
    readiness_seconds: StrictFloat = Field(gt=0, le=3600)
    request_seconds: StrictFloat = Field(gt=0, le=3600)
    health_poll_seconds: StrictFloat = Field(gt=0, le=60)
    graceful_seconds: StrictFloat = Field(gt=0, le=600)
    kill_seconds: StrictFloat = Field(gt=0, le=600)
    port_release_seconds: StrictFloat = Field(gt=0, le=600)
    jobs_seconds: StrictFloat = Field(gt=0, le=14400)
    gpu_return_seconds: StrictFloat = Field(gt=0, le=600)
    gpu_probe_seconds: StrictFloat = Field(gt=0, le=60)
    gpu_memory_tolerance_mib: StrictInt = Field(ge=0, le=1024)
    lease_timeout_seconds: StrictFloat = Field(gt=0, le=3600)
    # None preserves the explicitly configured uniform wait for existing launchers.
    service_lease_timeout_seconds: dict[str, StrictFloat] | None = None
    observation_window_seconds: StrictFloat = Field(gt=0, le=14400)
    observation_interval_seconds: StrictFloat = Field(gt=0, le=60)
    concurrency: StrictInt = Field(ge=2, le=32)
    job_count: StrictInt = Field(ge=2, le=64)
    jobs: tuple[JobInput, ...]
    sam_probe: ProbeSettings
    editor_probe: EditorProbeSettings
    qualification: QualificationSettings | None
    report_path: str

    @model_validator(mode="after")
    def consistent(self) -> LauncherSettings:
        if set(self.ports) != set(SERVICES) or set(self.profile_paths) != set(SERVICES):
            raise ValueError("exactly six standalone services are required")
        ports = list(self.ports.values())
        if any(not 1024 <= port <= 65535 for port in ports) or len(set(ports)) != len(ports):
            raise ValueError("service ports must be distinct unprivileged ports")
        if self.vlm_private_port_base in ports:
            raise ValueError("private VLM port collides with a listener")
        if self.observation_interval_seconds > self.observation_window_seconds:
            raise ValueError("observation interval exceeds window")
        if self.health_poll_seconds > min(self.readiness_seconds, self.port_release_seconds):
            raise ValueError("health poll exceeds a lifecycle deadline")
        if self.concurrency > self.job_count or (self.jobs and len(self.jobs) != self.job_count):
            raise ValueError("job count/concurrency/input count are inconsistent")
        if self.service_lease_timeout_seconds is not None and (
            set(self.service_lease_timeout_seconds) != set(GPU_SERVICES)
            or any(
                not 0 < value <= self.lease_timeout_seconds
                for value in self.service_lease_timeout_seconds.values()
            )
        ):
            raise ValueError("service leases require exactly four finite positive bounded waits")
        return self


def restrict_file_permissions(path: Path) -> None:
    """Restrict generated artifacts, then verify with the loader's own policy."""
    try:
        if os.name == "nt":
            _restrict_windows_file_permissions(path)
        elif os.name == "posix":
            path.chmod(0o600)  # Safety-bound: current user read/write only.
        else:
            raise ValueError("Unsupported permission platform.")
        SecretLoader._validate_permissions(path)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise LauncherError("credential_permissions_refused") from None


def _restrict_windows_file_permissions(path: Path) -> None:
    """Replace the DACL with current-user access; never retain inherited grants."""
    executable = str(trusted_powershell())
    # Safety-bound access set: the current SID is accepted by SecretLoader. A fresh
    # DACL also removes arbitrary explicit trustees, not just known broad groups.
    script = (
        "& { $ErrorActionPreference='Stop'; $p=[Console]::In.ReadLine(); "
        "$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User; "
        "$acl=[Security.AccessControl.FileSecurity]::new(); "
        "$acl.SetOwner($sid); $acl.SetAccessRuleProtection($true,$false); "
        "$rule=[Security.AccessControl.FileSystemAccessRule]::new("
        "$sid,[Security.AccessControl.FileSystemRights]::FullControl,"
        "[Security.AccessControl.AccessControlType]::Allow); "
        "$acl.AddAccessRule($rule); Set-Acl -LiteralPath $p -AclObject $acl }"
    )
    subprocess.run(
        [executable, "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        capture_output=True,
        text=True,
        timeout=_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS,
        input=str(path) + "\n",
        env=trusted_powershell_environment(),
        cwd=trusted_powershell_working_directory(),
    )


class ServiceCheck(StrictModel):
    correct_key: bool = False
    wrong_key_refused: bool = False
    plaintext_refused: bool = False
    tls_verified: bool = False
    idle_lease: Literal["passed", "not_run", "failed"] = "not_run"
    configured_gpu_ids: tuple[StrictInt, ...] = ()
    device_observation: Literal["observed", "not_observed", "not_run", "mismatch"] = "not_run"
    samples: StrictInt = Field(default=0, ge=0)


class ChildCheck(StrictModel):
    service: Literal["vlm", "sam3", "editor", "embedding", "knowledge", "correction"]
    pid: StrictInt = Field(gt=0)
    reaped: bool
    tree_reaped: bool


class DeviceMemoryObservation(StrictModel):
    """Total usage on each configured device, never this service's own allocation."""

    status: Literal["observed", "not_observed"]
    used_mib: dict[StrictInt, StrictInt] = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounded(self) -> DeviceMemoryObservation:
        if any(gpu < 0 or used < 0 for gpu, used in self.used_mib.items()):
            raise ValueError("device memory must be non-negative")
        if self.status == "not_observed" and self.used_mib:
            raise ValueError("unobserved memory cannot contain measurements")
        return self


class ProbeServiceObservation(StrictModel):
    before: DeviceMemoryObservation
    after: DeviceMemoryObservation
    events_before: tuple[str, ...] = ()
    events_after: tuple[str, ...] = ()

    @model_validator(mode="after")
    def allowlisted(self) -> ProbeServiceObservation:
        if any(event not in EVENTS for event in (*self.events_before, *self.events_after)):
            raise ValueError("probe events must be allowlisted")
        return self


class ProbeCheck(StrictModel):
    probe_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    service: Literal["sam3", "editor", "embedding", "correction"]
    outcome: Literal["running", "passed", "refused", "aborted"]
    reason: ProbeReason | None
    services: dict[str, ProbeServiceObservation]

    @model_validator(mode="after")
    def consistent(self) -> ProbeCheck:
        if set(self.services) != set(GPU_SERVICES):
            raise ValueError("each probe observes every GPU service")
        if (self.outcome in {"refused", "aborted"}) != (self.reason is not None):
            raise ValueError("probe failure requires a fixed reason")
        return self


class JobCheck(StrictModel):
    job_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    state: str
    durable_readback: Literal[True]

    @model_validator(mode="after")
    def known_state(self) -> JobCheck:
        CorrectionJobState(self.state)
        return self


class ClusterReport(StrictModel):
    schema_version: Literal["b3-cluster-smoke-v1"] = REPORT_SCHEMA
    evidence_type: Literal["cpu_dry_run", "cpu_process_double", "gpu_live"]
    outcome: Literal["dry_run_validated", "boundary_observed", "incomplete", "failed"]
    reason: Reason | None
    lease_budget_services: tuple[str, ...] = ()
    services: dict[str, ServiceCheck]
    children: tuple[ChildCheck, ...]
    jobs: tuple[JobCheck, ...]
    probes: tuple[ProbeCheck, ...] = ()
    concurrent_submission: bool
    gpu_returned: Literal["passed", "failed", "not_run"]
    host_lease_cross_check: Literal["not_available_read_only_api"] = "not_available_read_only_api"
    ports_free: bool
    scratch_removed: bool
    reclaimed_bytes: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def honest_outcome(self) -> ClusterReport:
        if any(service not in GPU_SERVICES for service in self.lease_budget_services):
            raise ValueError("unknown GPU budget service")
        if set(self.services) != set(SERVICES):
            raise ValueError("report needs exactly six services")
        if self.outcome in {"dry_run_validated", "boundary_observed"} and (
            self.reason or not self.ports_free or not self.scratch_removed
        ):
            raise ValueError("successful outcome requires cleanup")
        if self.outcome == "dry_run_validated" and (self.children or self.jobs):
            raise ValueError("dry run cannot contain live work")
        if self.outcome == "boundary_observed":
            if (
                not self.concurrent_submission
                or len(self.jobs) < 2
                or self.gpu_returned != "passed"
            ):
                raise ValueError("boundary observation requires jobs and GPU return")
            if len(self.children) != len(SERVICES) or any(
                not c.reaped or not c.tree_reaped for c in self.children
            ):
                raise ValueError("boundary observation requires six reaped children")
            for name, check in self.services.items():
                if not all(
                    (
                        check.correct_key,
                        check.wrong_key_refused,
                        check.plaintext_refused,
                        check.tls_verified,
                    )
                ):
                    raise ValueError("boundary observation requires every authentication check")
                if name in GPU_SERVICES and (
                    check.idle_lease != "passed" or check.device_observation != "observed"
                ):
                    raise ValueError("boundary observation requires active devices")
        return self


def no_links(path: Path, root: Path) -> None:
    """Check lexical ancestors and resolved containment, including Windows junctions."""
    try:
        relative = path.absolute().relative_to(root.absolute())
    except ValueError:
        raise LauncherError("setup_refused") from None
    current = root
    for part in ("", *relative.parts):
        current = current / part
        if current.is_symlink() or current.is_junction():
            raise LauncherError("setup_refused")
    if not path.resolve().is_relative_to(root.resolve()):
        raise LauncherError("setup_refused")


def directory_identity(path: Path) -> tuple[int, int]:
    stat = path.stat(follow_symlinks=False)
    return stat.st_dev, stat.st_ino


@dataclass
class OwnedScratch:
    root: Path
    run: Path
    trees: dict[Path, tuple[int, int]] = field(default_factory=dict)
    tokens: dict[str, str] = field(default_factory=dict, repr=False)
    private_material: list[str] = field(default_factory=list, repr=False)
    retained: set[Path] = field(default_factory=set)
    child_owners: dict[int, tuple[object, int]] = field(default_factory=dict, repr=False)
    failed_children: list[Child] = field(default_factory=list, repr=False)
    unverified_launch: bool = False

    @classmethod
    def create(cls, project_root: Path) -> OwnedScratch:
        root = project_root.resolve(strict=True)
        no_links(root / ".tmp", root)
        (root / ".tmp").mkdir(exist_ok=True)
        run = (
            root
            / ".tmp"
            / (
                "b3-"
                + datetime.now(UTC).strftime("%Y%m%dT%H%M%S").lower()
                + "-"
                + secrets.token_hex(8)
            )
        )
        owned = cls(root, run)
        owned.add_tree(run)
        return owned

    def add_tree(self, path: Path) -> None:
        no_links(path, self.root)
        if path.parent == self.root or path == self.root:
            raise LauncherError("setup_refused")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.mkdir(mode=0o700, exist_ok=False)
        self.trees[path] = directory_identity(path)

    def assert_run(self) -> None:
        if (
            self.run.parent != self.root / ".tmp"
            or not re.fullmatch(r"b3-[0-9]{8}t[0-9]{6}-[0-9a-f]{16}", self.run.name)
            or self.run not in self.trees
        ):
            raise LauncherError("setup_refused")
        no_links(self.run, self.root)
        if directory_identity(self.run) != self.trees[self.run]:
            raise LauncherError("setup_refused")

    def write(self, path: Path, value: bytes) -> None:
        self.assert_run()
        if not any(path.is_relative_to(tree) for tree in self.trees):
            raise LauncherError("setup_refused")
        no_links(path, self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(value)
        restrict_file_permissions(path)

    def remove(self) -> int:
        self.assert_run()
        # Preflight every tree before removing any; do not follow an inserted link.
        size = 0
        for tree, identity in self.trees.items():
            no_links(tree, self.root)
            if directory_identity(tree) != identity:
                raise LauncherError("cleanup_failed")
            for parent, directories, files in os.walk(tree, followlinks=False):
                for name in (*directories, *files):
                    path = Path(parent) / name
                    no_links(path, self.root)
                    if path.is_file() and tree not in self.retained:
                        size += path.stat().st_size
        for tree in reversed(self.trees):
            if tree not in self.retained:
                shutil.rmtree(tree)
        return size


def generate_material(owned: OwnedScratch, host: str) -> None:
    """Generate one ephemeral CA and separate leaf/private/service keys (no real secrets)."""
    owned.assert_run()
    authority_key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "B3 disposable CA")])
    authority = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(authority_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=24))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(authority_key, hashes.SHA256())
    )
    owned.write(owned.run / "ca.pem", authority.public_bytes(serialization.Encoding.PEM))
    for service in SERVICES:
        private = ec.generate_private_key(ec.SECP256R1())
        leaf = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
            .issuer_name(name)
            .public_key(private.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=24))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]),
                critical=False,
            )
            .add_extension(
                x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
            )
            .sign(authority_key, hashes.SHA256())
        )
        key_bytes = private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        owned.private_material.append(key_bytes.decode("ascii"))
        owned.tokens[service] = secrets.token_urlsafe(TOKEN_BYTES)
        owned.write(owned.run / ".secrets" / f"{service}.api-key", owned.tokens[service].encode())
        owned.write(
            owned.run / ".secrets" / f"{service}-outbound.api-key", owned.tokens[service].encode()
        )
        owned.write(
            owned.run / ".secrets" / f"{service}.crt", leaf.public_bytes(serialization.Encoding.PEM)
        )
        owned.write(owned.run / ".secrets" / f"{service}.key", key_bytes)
    # CA private material is disposable too; never printed or retained outside the run.
    ca_private = authority_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    owned.private_material.append(ca_private.decode("ascii"))
    owned.write(owned.run / ".secrets" / "ca.key", ca_private)


@dataclass
class Overlay:
    service: ServiceProfileKind
    path: Path
    raw: dict[str, Any]
    resolved: ResolvedRuntimeSettings
    gpu_ids: tuple[int, ...]
    private_ports: tuple[int, ...] = ()


def gpu_ids_from_profile(service: str, raw: Mapping[str, Any]) -> tuple[int, ...]:
    if service == "vlm":
        vision = raw["vision"]
        devices = vision["server_gpu_devices"] or [vision["server_device"]]
        ids = [int(device.removeprefix("CUDA")) for device in devices]
    elif service in {"sam3", "editor"}:
        section = raw["segmentation"] if service == "sam3" else raw["editor"]["local"]
        ids = list(section["gpu_ids"])
    elif service == "embedding":
        ids = [
            int(device.removeprefix("CUDA"))
            for device in raw["knowledge"]["embedding"]["device_ids"]
        ]
    else:
        return ()
    if not ids or len(set(ids)) != len(ids) or any(type(gpu) is not int or gpu < 0 for gpu in ids):
        raise LauncherError("setup_refused")
    return tuple(sorted(ids))


def _endpoint(host: str, port: int) -> str:
    return f"https://{'[::1]' if host == '::1' else host}:{port}/v1"


@dataclass(frozen=True)
class ServiceLeaseBudget:
    gpu_ids: tuple[int, ...]
    hold_seconds: float
    deadline_seconds: float
    wait_seconds: float


def validate_shared_gpu_budgets(budgets: Mapping[str, ServiceLeaseBudget]) -> None:
    """Both inequalities are safety invariants; only common GPU IDs impose holds."""
    for waiter, budget in budgets.items():
        for holder, other in budgets.items():
            if waiter == holder or not set(budget.gpu_ids).intersection(other.gpu_ids):
                continue
            if other.hold_seconds >= budget.deadline_seconds:
                raise LauncherError("shared_gpu_lease_budget_unsatisfiable", (waiter, holder))
    for waiter, budget in budgets.items():
        if budget.wait_seconds >= budget.deadline_seconds:
            raise LauncherError("shared_gpu_lease_budget_unsatisfiable", (waiter,))
    for waiter, budget in budgets.items():
        for holder, other in budgets.items():
            if (
                waiter != holder
                and set(budget.gpu_ids).intersection(other.gpu_ids)
                and budget.wait_seconds < other.hold_seconds
            ):
                raise LauncherError("lease_timeout_below_probe_hold", (waiter, holder))


def load_launcher_profiles(
    settings: LauncherSettings, root: Path
) -> dict[str, ResolvedRuntimeSettings]:
    """Validate settings and server lease budgets before creating runtime scratch."""
    profiles: dict[str, ResolvedRuntimeSettings] = {}
    for service in SERVICES:
        path = ProjectPaths(root).resolve(
            settings.profile_paths[service], approved_directories={"configs"}, require_exists=True
        )
        no_links(path, root)
        # Only the standalone protocol selector is inspected before schema loading.
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document.get("service_profile") != service:
            raise LauncherError("setup_refused") from None
        resolved = load_service_settings(path, root, KINDS[service])
        if resolved.settings.service_profile != service:
            raise LauncherError("setup_refused")
        profiles[service] = resolved
    validate_shared_gpu_budgets(server_lease_budgets(settings, profiles))
    return profiles


def server_lease_budgets(
    settings: LauncherSettings, profiles: Mapping[str, ResolvedRuntimeSettings]
) -> dict[str, ServiceLeaseBudget]:
    """Bound server-owned holds from effective configuration, including schema defaults."""
    vision = profiles["vlm"].settings.require_vision()
    sam = profiles["sam3"].settings.require_segmentation()
    editor = profiles["editor"].settings.editor.local
    knowledge = profiles["embedding"].settings.knowledge
    assert knowledge is not None
    embedding = knowledge.embedding
    embedding_api = knowledge.embedding_service
    correction_sam = profiles["correction"].settings.require_segmentation()
    assert vision.service is not None and vision.shutdown_timeout_seconds is not None
    assert vision.startup_timeout_seconds is not None and editor is not None
    assert sam.worker_shutdown_seconds is not None and sam.worker_kill_seconds is not None
    assert editor.worker_shutdown_seconds is not None and editor.worker_kill_seconds is not None
    assert embedding_api.request_timeout_seconds is not None
    assert embedding_api.cleanup_timeout_seconds is not None
    assert embedding.request_timeout_seconds is not None
    assert embedding.backend_close_timeout_seconds is not None
    assert embedding.idle_timeout_seconds is not None
    # VLM/embedding caller disconnects do not shorten server-owned request deadlines.
    holds = {
        "vlm": vision.service.request_timeout_seconds + 2 * vision.shutdown_timeout_seconds,
        # SAM honours its request timeout; clamp both callers to the server limit.
        "sam3": min(
            sam.end_to_end_deadline_seconds,
            max(settings.sam_probe.deadline_seconds, correction_sam.end_to_end_deadline_seconds),
        )
        + sam.worker_shutdown_seconds
        + sam.worker_kill_seconds,
        "editor": editor.end_to_end_deadline_seconds
        + editor.worker_shutdown_seconds
        + editor.worker_kill_seconds,
        "embedding": max(embedding.request_timeout_seconds, embedding_api.request_timeout_seconds)
        + embedding_api.cleanup_timeout_seconds
        + embedding.idle_timeout_seconds
        + embedding.backend_close_timeout_seconds,
    }
    deadlines = {
        "vlm": vision.startup_timeout_seconds,
        "sam3": sam.end_to_end_deadline_seconds,
        "editor": editor.end_to_end_deadline_seconds,
        "embedding": embedding.request_timeout_seconds,
    }
    waits = settings.service_lease_timeout_seconds or dict.fromkeys(
        GPU_SERVICES, settings.lease_timeout_seconds
    )
    return {
        service: ServiceLeaseBudget(
            gpu_ids_from_profile(service, profiles[service].settings.model_dump(mode="json")),
            holds[service],
            deadlines[service],
            waits[service],
        )
        for service in GPU_SERVICES
    }


def build_overlays(settings: LauncherSettings, owned: OwnedScratch) -> dict[str, Overlay]:
    """Preserve standalone deployment identities; only ephemeral wiring is overridden."""
    owned.assert_run()
    profiles = load_launcher_profiles(settings, owned.root)
    # Every mapping read below is from a validated model dump, never source YAML.
    documents = {
        service: resolved.settings.model_dump(
            mode="json", include=resolved.settings.model_fields_set | STANDALONE_COMMON_SECTIONS
        )
        for service, resolved in profiles.items()
    }
    waits = settings.service_lease_timeout_seconds or dict.fromkeys(
        GPU_SERVICES, settings.lease_timeout_seconds
    )
    identifier = owned.run.name
    for directory in ("configs", ".cache", "data", "runs", "build", "wheelhouse"):
        owned.add_tree(owned.root / directory / identifier)
    ca = (owned.run / "ca.pem").relative_to(owned.root).as_posix()
    run_relative = owned.run.relative_to(owned.root).as_posix()
    results: dict[str, Overlay] = {}

    def client(section: dict[str, Any], target: str, *, external: bool = False) -> None:
        section.update(
            base_url=_endpoint(settings.bind_host, settings.ports[target]),
            tls_ca_bundle_file=ca,
            service_api_key_file=f".secrets/{target}-outbound.api-key",
            allow_remote_endpoint=external,
        )

    def listener(section: dict[str, Any], service: str) -> None:
        section.update(
            bind_host=settings.bind_host,
            port=settings.ports[service],
            allow_remote_bind=False,
            inbound_api_key_file=f".secrets/{service}.api-key",
            access_log_enabled=False,
            proxy_headers_enabled=False,
            tls={
                "mode": "service",
                "certificate_file": f".secrets/{service}.crt",
                "private_key_file": f".secrets/{service}.key",
                "trusted_proxy_addresses": [],
            },
        )

    def sharing(section: dict[str, Any], service: str) -> None:
        section["gpu_sharing"] = {
            "mode": "host_lease",
            "lease_directory": f"{run_relative}/leases",
            "lease_timeout_seconds": waits[service],
            "host_service_set": None,
        }

    for service in SERVICES:
        raw = documents[service]
        gpu_ids = gpu_ids_from_profile(service, raw)
        raw["loopback_test_security"] = {
            "mode": "temporary_credentials_v1",
            "credential_project_root": run_relative,
        }
        raw["paths"].update(
            cache_root=f".cache/{identifier}",
            temp_root=run_relative,
            output_root=f"runs/{identifier}",
            build_root=f"build/{identifier}",
            wheelhouse_root=f"wheelhouse/{identifier}",
        )
        # Do not acquire any missing artifact in this smoke.
        if raw.get("model_setup"):
            raw["model_setup"].update(
                download_missing=False,
                allow_network=False,
                inference_local_only=True,
                hf_token_file=None,
            )
        private_ports: tuple[int, ...] = ()
        if service == "vlm":
            vision = raw["vision"]
            sharing(vision, service)
            listener(vision["service"], service)
            count = len(gpu_ids) if vision["server_strategy"] == "replicated" else 1
            private_ports = tuple(
                range(settings.vlm_private_port_base, settings.vlm_private_port_base + count)
            )
            if max(private_ports) > 65535 or set(private_ports) & set(settings.ports.values()):
                raise LauncherError("setup_refused")
            # The gateway alone exposes HTTPS; its owned llama child is private loopback.
            vision["base_url"] = f"http://127.0.0.1:{settings.vlm_private_port_base}/v1"
            vision["reasoning_evidence"]["output_directory"] = f"runs/{identifier}/vlm-evidence"
        elif service == "sam3":
            section = raw["segmentation"]
            client(section, service)
            section["service_api_key_file"] = None
            sharing(section, service)
            listener(section["service"], service)
        elif service == "editor":
            section = raw["editor"]["local"]
            client(section, service)
            section["service_api_key_file"] = None
            sharing(section, service)
            listener(section["service"], service)
            raw["editor"]["local_services"] = {"sdxl": copy.deepcopy(section)}
            # Qualify exactly the correction profile's declared fields, not the listener's
            # supported superset; the consumer must match the recorded binding unchanged.
            binding = copy.deepcopy(
                documents["correction"]["editor"]["openai_images_routes"]["editor-images-edit"]
            )
            client(binding, service)
            raw["editor"]["openai_images_routes"] = {"editor-images-edit": binding}
            raw["editor"]["services"] = copy.deepcopy(documents["correction"]["editor"]["services"])
        if service in {"embedding", "knowledge"}:
            knowledge = raw["knowledge"]
            knowledge["store"].update(
                database_path=f"data/{identifier}/{service}.sqlite3",
                blob_root=f"data/{identifier}/{service}-blobs",
            )
            knowledge["index"]["snapshot_path"] = f"data/{identifier}/{service}-index.sqlite3"
            if service == "embedding":
                embedding = knowledge["embedding"]
                sharing(embedding, service)
                embedding.update(
                    cache_path=f".cache/{identifier}/embedding",
                    temp_path=f"{run_relative}/embedding",
                    allow_download=False,
                )
                listener(knowledge["embedding_service"], service)
            else:
                client(knowledge["embedding"], "embedding", external=True)
                listener(knowledge["api"], service)
                knowledge["api"]["allowed_origins"] = []
        if service == "correction":
            listener(raw["correction"]["service"], service)
            raw["correction"]["service"].update(
                max_concurrent_jobs=settings.concurrency, allowed_origins=[]
            )
            raw["correction"]["store"].update(
                database_path=f"data/{identifier}/correction.sqlite3",
                artifact_root=f"runs/{identifier}/corrections",
            )
            raw["policy"]["allow_cloud"] = False
            raw["editor"]["gemini"]["enabled"] = False
            raw["requirement_planner"]["gemini_fallback"]["enabled"] = False
            raw["requirement_planner"]["gemini_call_ledger_path"] = (
                f"{run_relative}/unused-ledger.sqlite3"
            )
            client(raw["vision"], "vlm", external=True)
            raw["vision"]["reasoning_evidence"]["output_directory"] = (
                f"runs/{identifier}/correction-vlm"
            )
            client(raw["segmentation"], "sam3", external=True)
            for binding in raw["editor"]["openai_images_routes"].values():
                client(binding, "editor")
        path = owned.root / "configs" / identifier / f"{service}.yaml"
        owned.write(path, yaml.safe_dump(raw, sort_keys=False).encode())
        resolved = load_service_settings(path, owned.root, KINDS[service])
        results[service] = Overlay(service, path, raw, resolved, gpu_ids, private_ports)
    return results


class Process(Protocol):
    pid: int

    def poll(self) -> int | None: ...
    def wait(self, timeout: float | None = None) -> int: ...
    def kill(self) -> None: ...
    def close(self) -> None: ...


@dataclass
class Child:
    service: ServiceProfileKind
    process: Process
    stop_file: Path
    job: WindowsJob | None = None
    cleanup_check: ChildCheck | None = None
    log_path: Path | None = None

    def tree_reaped(self) -> bool:
        if self.job is not None:
            return not self.job.process_ids()
        return bool(getattr(self.process, "cleanup_verified", False))


def authorization_value(service: str, path: str, token: str) -> str:
    """Return the Authorization header value that the producer of ``path`` accepts."""
    if service in RAW_KEY_SERVICES and (service, path) not in BEARER_ROUTES:
        return token
    return f"Bearer {token}"


class Runtime(Protocol):
    @property
    def evidence_type(self) -> Literal["cpu_process_double", "gpu_live"]: ...

    def spawn(self, overlay: Overlay, owned: OwnedScratch, settings: LauncherSettings) -> Child: ...

    def request(
        self,
        service: str,
        method: str,
        path: str,
        *,
        timeout: float,
        wrong_key: bool = False,
        data: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[int, dict[str, Any]]: ...
    def plaintext_refused(self, service: str, timeout: float) -> bool: ...
    def port_free(self, port: int, host: str) -> bool: ...
    def gpu_snapshot(self, ids: tuple[int, ...], timeout: float) -> dict[int, int]: ...

    def qualify(
        self, overlays: dict[str, Overlay], owned: OwnedScratch, settings: LauncherSettings
    ) -> None: ...


class SystemRuntime:
    evidence_type: Literal["gpu_live"] = "gpu_live"

    def __init__(self, settings: LauncherSettings, owned: OwnedScratch):
        self.settings = settings
        self.owned = owned

    def spawn(self, overlay: Overlay, owned: OwnedScratch, settings: LauncherSettings) -> Child:
        python = owned.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.is_file() or Path(sys.prefix).resolve() != (owned.root / ".venv").resolve():
            raise LauncherError("setup_refused")
        stop = owned.run / (overlay.service + STOP_SUFFIX)
        argv = [
            str(python),
            "-m",
            "image_correction.b3_cluster_smoke",
            "--serve-child",
            overlay.service,
            str(owned.root),
            str(overlay.path),
            str(stop),
            str(settings.health_poll_seconds),
        ]
        environment = dict(os.environ)
        source = Path(__file__).resolve().parents[1]
        environment.update(
            PYTHONPATH=str(source),
            PYTHONNOUSERSITE="1",
            PYTHONDONTWRITEBYTECODE="1",
            TMP=str(owned.run),
            TEMP=str(owned.run),
            TMPDIR=str(owned.run),
        )
        if sys.platform == "win32":
            job = WindowsJob()
            try:
                process = job.spawn_project_python(
                    project_root=owned.root,
                    argv=argv,
                    cwd=owned.root,
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000,
                    cleanup_timeout_seconds=settings.graceful_seconds + settings.kill_seconds,
                )
            except BaseException:
                try:
                    job.close()
                except BaseException:
                    # Atomic launch retains a failed handle when rollback cannot be proved.
                    owned.unverified_launch = True
                    raise
                raise
            return Child(
                overlay.service,
                process,
                stop,
                job,
                log_path=(owned_child_log(owned.root, owned.run.name, overlay.service)),
            )
        try:
            linux = LinuxOwnedProcess.spawn(
                argv=argv,
                cwd=owned.root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startup_timeout_seconds=settings.startup_seconds,
                shutdown_seconds=settings.graceful_seconds,
                kill_seconds=settings.kill_seconds,
                lease_custody=True,
            )
        except LinuxLaunchError as error:
            if error.owner is not None and not error.owner.cleanup_verified:
                child = Child(overlay.service, error.owner, stop)
                owned.failed_children.append(child)
                owned.child_owners[id(child)] = (child.process, child.process.pid)
            raise LauncherError("setup_refused") from None
        return Child(
            overlay.service,
            linux,
            stop,
            log_path=(owned_child_log(owned.root, owned.run.name, overlay.service)),
        )

    def request(
        self,
        service: str,
        method: str,
        path: str,
        *,
        timeout: float,
        wrong_key: bool = False,
        data: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        token = (
            "B3-deliberately-wrong-dummy-token-000000000000"
            if wrong_key
            else self.owned.tokens[service]
        )
        headers = {
            "Authorization": authorization_value(service, path, token),
            "Accept-Encoding": "identity",
        }
        if content_type:
            headers["Content-Type"] = content_type
        secret_values = (*self.owned.tokens.values(), token)
        transport = _boundary_transport(
            httpx,
            _owned_https_transport(
                httpx, client_verify(self.owned.run / "ca.pem"), total_timeout_seconds=timeout
            ),
            secret_values,
            error_bodies=True,
            max_body_bytes=MAX_RESPONSE_BYTES,
        )
        try:
            with httpx.Client(
                transport=transport, trust_env=False, follow_redirects=False, timeout=timeout
            ) as client:
                response = client.request(
                    method,
                    _endpoint(self.settings.bind_host, self.settings.ports[service]).removesuffix(
                        "/v1"
                    )
                    + path,
                    headers=headers,
                    content=data,
                )
                if response.status_code >= 400:
                    return response.status_code, {}
                document = response.json()
                if not isinstance(document, dict):
                    raise ValueError
                _checked_json(document, secret_values)
                return response.status_code, document
        except httpx.TimeoutException:
            code: Reason = "request_timeout"
        except ValueError:
            code = "response_invalid"
        except Exception:
            code = "boundary_refused"
        raise LauncherError(code) from None

    def plaintext_refused(self, service: str, timeout: float) -> bool:
        # No credential is ever sent over plaintext, including the negative probe.
        try:
            with socket.create_connection(
                (self.settings.bind_host, self.settings.ports[service]), timeout=timeout
            ) as peer:
                peer.settimeout(timeout)
                peer.sendall(b"GET /health HTTP/1.0\r\nHost: localhost\r\n\r\n")
                return not peer.recv(16).startswith(b"HTTP/")
        except (OSError, TimeoutError):
            return True

    def port_free(self, port: int, host: str) -> bool:
        family = socket.AF_INET6 if host == "::1" else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, vars(socket)["SO_EXCLUSIVEADDRUSE"], 1)
            else:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
                return True
            except OSError:
                return False

    def gpu_snapshot(self, ids: tuple[int, ...], timeout: float) -> dict[int, int]:
        # NVIDIA executable is an inspected system prerequisite, never installed here.
        completed = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        values: dict[int, int] = {}
        for line in completed.stdout.decode("ascii").splitlines():
            index, used = (int(item.strip()) for item in line.split(","))
            if index in ids:
                values[index] = used
        if set(values) != set(ids) or any(value < 0 for value in values.values()):
            raise LauncherError("gpu_not_returned")
        return values

    def qualify(
        self, overlays: dict[str, Overlay], owned: OwnedScratch, settings: LauncherSettings
    ) -> None:
        qualification = settings.qualification
        if qualification is None:
            raise LauncherError("editor_evidence_required")
        overlay = overlays["editor"]
        local = overlay.resolved.settings.editor.local
        if local is None or local.service is None or local.service.capability_evidence_path is None:
            raise LauncherError("editor_evidence_required")
        base = ProjectPaths(owned.root).resolve(
            local.service.capability_evidence_path,
            approved_directories={"runs"},
            require_exists=True,
        )
        service_output = Path(qualification.service_output_directory)
        with managed_runtime_environment(overlay.resolved, local.service.service_id):
            result = run_sdxl_editor_service_concurrency_smoke(
                overlay.resolved, base, service_output
            )
        if not result.passed or not result.service_stopped:
            raise LauncherError("editor_evidence_required")
        service_report = ProjectPaths(owned.root).resolve(
            service_output / "sdxl-editor-service-concurrency.json",
            approved_directories={"runs"},
            require_exists=True,
        )
        service_digest = hashlib.sha256(service_report.read_bytes()).hexdigest()
        for section in (
            overlay.raw["editor"]["local"],
            *overlay.raw["editor"]["local_services"].values(),
        ):
            section["service"].update(
                concurrency_evidence_path=service_report.relative_to(owned.root).as_posix(),
                concurrency_evidence_sha256=service_digest,
            )
        no_links(overlay.path, owned.root)
        overlay.path.write_text(yaml.safe_dump(overlay.raw, sort_keys=False), encoding="utf-8")
        overlay.resolved = load_service_settings(overlay.path, owned.root, "editor")
        plan = plan_images_edit_qualification(
            overlay.resolved,
            route_id="editor-images-edit",
            source_path=Path(qualification.source_path),
            source_sha256=qualification.source_sha256,
            output_directory=Path(qualification.output_directory),
            prompt=qualification.prompt,
            seed=qualification.seed,
            strength=qualification.strength,
            concurrent_rounds=qualification.rounds,
            poll_milliseconds=qualification.poll_milliseconds,
        )
        try:
            with managed_runtime_environment(overlay.resolved, local.service.service_id):
                summary = run_images_edit_qualification(
                    overlay.resolved, plan, config_path=overlay.path
                )
        except ImagesEditQualificationError as error:
            if str(error) in {CREDENTIALS_REFUSED, SETUP_REFUSED}:
                raise LauncherError(cast(Reason, str(error))) from None
            raise
        evidence = ProjectPaths(owned.root).resolve(
            summary["evidence"], approved_directories={"runs"}, require_exists=True
        )
        digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
        correction = overlays["correction"]
        for binding in correction.raw["editor"]["openai_images_routes"].values():
            binding.update(
                capability_evidence_path=evidence.relative_to(owned.root).as_posix(),
                capability_evidence_sha256=digest,
            )
        # Update only our newly created, unbound overlay; never an operator profile.
        no_links(correction.path, owned.root)
        correction.path.write_text(
            yaml.safe_dump(correction.raw, sort_keys=False), encoding="utf-8"
        )
        correction.resolved = load_service_settings(correction.path, owned.root, "correction")


def lease_ids(document: Mapping[str, Any]) -> tuple[int, ...]:
    leases = document.get("gpu_lease")
    items = leases if isinstance(leases, list) else [leases]
    ids: set[int] = set()
    if not items:
        raise LauncherError("idle_lease_refused")
    for item in items:
        if not isinstance(item, dict) or item.get("mode") != "host_lease":
            raise LauncherError("idle_lease_refused")
        held = item.get("held_gpu_ids")
        if not isinstance(held, list) or any(type(gpu) is not int or gpu < 0 for gpu in held):
            raise LauncherError("idle_lease_refused")
        if len(set(held)) != len(held):
            raise LauncherError("idle_lease_refused")
        ids.update(held)
    return tuple(sorted(ids))


def observe_devices(
    document: Mapping[str, Any], expected: tuple[int, ...], previous: ServiceCheck
) -> ServiceCheck:
    held = lease_ids(document)
    if set(held) - set(expected):
        raise LauncherError("device_mismatch")
    return previous.model_copy(
        update={
            "samples": previous.samples + 1,
            "device_observation": "observed"
            if held == expected and held
            else ("observed" if previous.device_observation == "observed" else "not_observed"),
        }
    )


def qualify_embedding(
    runtime: Runtime,
    settings: LauncherSettings,
    owned: OwnedScratch,
    overlays: dict[str, Overlay],
    checks: dict[str, ServiceCheck],
    abort: threading.Event | None = None,
) -> None:
    """Exercise TLS before knowledge starts and retain typed embedding probe evidence."""
    abort_flag = abort if abort is not None else threading.Event()
    external = assemble_knowledge_runtime_settings(
        overlays["knowledge"].resolved
    ).external_embedding
    if external is None:
        raise ProbeRefusedError("settings_refused")
    config = OpenAIEmbeddingConfig.model_validate(
        external.config.model_dump()
        | {
            "request_timeout_seconds": min(
                external.config.request_timeout_seconds, settings.jobs_seconds
            )
        }
    )

    class Transport:
        def create_embeddings(
            self,
            *,
            input_texts: Sequence[str],
            model: str,
            dimensions: int | None,
            encoding_format: Literal["float"],
            timeout_seconds: float,
        ) -> Any:
            if abort_flag.is_set():
                raise concurrent.futures.CancelledError
            payload = json.dumps(
                {
                    "model": model,
                    "input": list(input_texts),
                    "dimensions": dimensions,
                    "encoding_format": encoding_format,
                }
            ).encode()
            try:
                status, document = runtime.request(
                    "embedding",
                    "POST",
                    "/v1/embeddings",
                    timeout=timeout_seconds,
                    data=payload,
                    content_type="application/json",
                )
            except LauncherError as error:
                # The embedding client preserves its typed transport vocabulary.
                code = {
                    "request_timeout": "embedding_timeout",
                    "response_invalid": "embedding_response_invalid",
                    "boundary_refused": "embedding_request_failed",
                }.get(error.code, "embedding_unexpected_failure")
                raise OpenAIEmbeddingError(code, "B3 embedding exchange refused") from None
            if status != 200:
                raise OpenAIEmbeddingError("embedding_http_refused", "B3 embedding HTTP refused")
            return document

        def close(self) -> None:
            pass  # Every Runtime.request exchange already owns and closes its transport.

    client = OpenAIEmbeddingClient(config, lambda: owned.tokens["embedding"], transport=Transport())

    def probe() -> Any:
        try:
            if abort_flag.is_set():
                raise concurrent.futures.CancelledError
            return client.probe(
                ("B3 lease observation",), backend_revision=external.backend_revision
            )
        finally:
            client.close()

    worker = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        future = worker.submit(probe)
        jobs_deadline = time.monotonic() + settings.jobs_seconds
        deadline = time.monotonic() + settings.observation_window_seconds
        checks["embedding"] = checks["embedding"].model_copy(
            update={"device_observation": "not_observed"}
        )
        while time.monotonic() < deadline:
            remaining = min(settings.request_seconds, deadline - time.monotonic())
            if remaining <= 0:
                break
            status, document = runtime.request(
                "embedding", "GET", "/v1/service-info", timeout=remaining
            )
            if status != 200:
                raise ProbeRefusedError("service_http_refused")
            checks["embedding"] = observe_devices(
                document, overlays["embedding"].gpu_ids, checks["embedding"]
            )
            if future.done():
                break
            time.sleep(
                min(settings.observation_interval_seconds, max(0, deadline - time.monotonic()))
            )
        evidence = future.result(timeout=max(0.0, jobs_deadline - time.monotonic()))
    except BaseException:
        abort_flag.set()
        raise
    finally:
        worker.shutdown(wait=False, cancel_futures=True)
    path = owned.root / "configs" / owned.run.name / "embedding-probe.json"
    encoded = _checked_json(evidence.model_dump(mode="json"), tuple(owned.tokens.values()))
    owned.write(path, encoded)
    knowledge = overlays["knowledge"]
    knowledge.raw["knowledge"]["embedding"].update(
        capability_evidence_path=path.relative_to(owned.root).as_posix(),
        capability_evidence_sha256=hashlib.sha256(encoded).hexdigest(),
    )
    no_links(knowledge.path, owned.root)
    knowledge.path.write_text(yaml.safe_dump(knowledge.raw, sort_keys=False), encoding="utf-8")
    knowledge.resolved = load_service_settings(knowledge.path, owned.root, "knowledge")


def wait_ready(
    runtime: Runtime, child: Child, settings: LauncherSettings, gpu_ids: tuple[int, ...]
) -> ServiceCheck:
    service = child.service
    deadline = time.monotonic() + settings.readiness_seconds
    protected = (
        "/knowledge-v1/records"
        if service == "knowledge"
        else ("/v1/correction/jobs/b3-readiness" if service == "correction" else "/v1/service-info")
    )
    expected_status = 404 if service == "correction" else 200
    health = "/health/live" if service == "correction" else "/health"
    document: dict[str, Any] = {}
    while time.monotonic() < deadline:
        if child.process.poll() is not None:
            if child.log_path is not None:
                reason = startup_failure(child.log_path)
                if reason is not None:
                    raise LauncherError(reason)
            raise LauncherError("child_crashed")
        remaining = min(settings.request_seconds, deadline - time.monotonic())
        if remaining <= 0:
            break
        try:
            status, _ = runtime.request(service, "GET", health, timeout=remaining)
            if status == 200:
                remaining = min(settings.request_seconds, deadline - time.monotonic())
                if remaining > 0:
                    status, document = runtime.request(service, "GET", protected, timeout=remaining)
                    if status == expected_status:
                        break
        except LauncherError:
            pass
        time.sleep(min(settings.health_poll_seconds, max(0, deadline - time.monotonic())))
    else:
        raise LauncherError("startup_timeout")
    if time.monotonic() >= deadline:
        raise LauncherError("startup_timeout")
    wrong, _ = runtime.request(
        service, "GET", protected, timeout=settings.request_seconds, wrong_key=True
    )
    if wrong != 401 or not runtime.plaintext_refused(service, settings.request_seconds):
        raise LauncherError("boundary_refused")
    if service in GPU_SERVICES and lease_ids(document):
        raise LauncherError("idle_lease_refused")
    return ServiceCheck(
        correct_key=True,
        wrong_key_refused=True,
        plaintext_refused=True,
        tls_verified=True,
        idle_lease="passed" if service in GPU_SERVICES else "not_run",
        configured_gpu_ids=gpu_ids,
    )


def multipart(envelope: CorrectionJobSubmissionEnvelope, source: bytes) -> tuple[bytes, str]:
    boundary = "b3-" + secrets.token_hex(16)
    chunks = []
    for name, filename, content_type, content in (
        ("metadata", "metadata.json", "application/json", envelope.model_dump_json().encode()),
        ("source", "source", envelope.source_media_type, source),
    ):
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'
            ).encode()
            + content
            + b"\r\n"
        )
    return b"".join(
        chunks
    ) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def load_jobs(
    settings: LauncherSettings, owned: OwnedScratch
) -> list[tuple[CorrectionJobSubmissionEnvelope, bytes]]:
    if len(settings.jobs) != settings.job_count:
        raise LauncherError("jobs_refused")
    result = []
    for index, job in enumerate(settings.jobs):
        paths = ProjectPaths(owned.root)
        envelope_path = paths.resolve(
            job.envelope_path, approved_directories={"configs", ".tmp"}, require_exists=True
        )
        source_path = paths.resolve(
            job.source_path, approved_directories={"runs", ".tmp", "outputs"}, require_exists=True
        )
        no_links(envelope_path, owned.root)
        no_links(source_path, owned.root)
        if (
            envelope_path.stat().st_size > MAX_RESPONSE_BYTES
            or source_path.stat().st_size > MAX_RESPONSE_BYTES
        ):
            raise LauncherError("jobs_refused")
        envelope = CorrectionJobSubmissionEnvelope.model_validate_json(envelope_path.read_bytes())
        source = source_path.read_bytes()
        if (
            envelope.request.policy.allow_cloud
            or envelope.reference_bundle is not None
            or hashlib.sha256(source).hexdigest() != envelope.request.source_sha256
            or len(source) != envelope.source_byte_count
        ):
            raise LauncherError("jobs_refused")
        request = envelope.request.model_dump(mode="json")
        request["output_dir"] = f"runs/{owned.run.name}/job-{index}"
        # Request permissions and model semantics remain operator input.
        request["request_id"] = f"{owned.run.name}-job-{index}"
        raw = envelope.model_dump(mode="json")
        raw.update(request=request, idempotency_key=f"{owned.run.name}-submit-{index}")
        result.append((CorrectionJobSubmissionEnvelope.model_validate(raw), source))
    return result


def run_job(
    runtime: Runtime,
    envelope: CorrectionJobSubmissionEnvelope,
    source: bytes,
    settings: LauncherSettings,
    barrier: threading.Barrier,
    deadline: float,
    abort: threading.Event,
) -> JobCheck:
    if abort.is_set():
        raise concurrent.futures.CancelledError
    barrier.wait(timeout=settings.request_seconds)
    if abort.is_set():
        raise concurrent.futures.CancelledError
    if deadline <= time.monotonic():
        raise LauncherError("jobs_timeout")
    body, content_type = multipart(envelope, source)
    status, document = runtime.request(
        "correction",
        "POST",
        "/v1/correction/jobs",
        timeout=min(settings.request_seconds, deadline - time.monotonic()),
        data=body,
        content_type=content_type,
    )
    if status != 202:
        raise LauncherError("jobs_refused")
    receipt = CorrectionJobReceipt.model_validate(document)
    job_id = receipt.job_id
    while time.monotonic() < deadline:
        if abort.is_set():
            raise concurrent.futures.CancelledError
        status, document = runtime.request(
            "correction",
            "GET",
            f"/v1/correction/jobs/{job_id}",
            timeout=min(settings.request_seconds, deadline - time.monotonic()),
        )
        if status != 200:
            raise LauncherError("jobs_refused")
        current = CorrectionJobReceipt.model_validate(document)
        if current.job_id != job_id or current.version < receipt.version:
            raise LauncherError("response_invalid")
        state = CorrectionJobState(current.state)
        if state.is_terminal or state.is_review_pause:
            return JobCheck(job_id=job_id, state=state.value, durable_readback=True)
        abort.wait(min(settings.health_poll_seconds, max(0, deadline - time.monotonic())))
    raise LauncherError("jobs_timeout")


def probe_multipart(
    parts: Sequence[tuple[str, str | None, str | None, bytes]],
) -> tuple[bytes, str]:
    """Encode existing public wire parts; never use filesystem paths as uploads.

    A text part has no media type: the Images Edit parser rejects a text field that
    carries a Content-Type header.
    """
    boundary = "b3-" + secrets.token_hex(16)
    chunks = []
    for name, filename, media, value in parts:
        disposition = f'form-data; name="{name}"'
        if filename is not None:
            disposition += f'; filename="{filename}"'
        head = f"--{boundary}\r\nContent-Disposition: {disposition}\r\n"
        if media is not None:
            head += f"Content-Type: {media}\r\n"
        chunks.append((head + "\r\n").encode() + value + b"\r\n")
    return b"".join(
        chunks
    ) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


class ProbeDiagnostics:
    """Thread-safe observations around probes, not attribution of shared GPU usage.

    Each boundary samples devices once, then projects only the configured IDs of
    each service. Fixed before/after log events make overlapping/older failures
    visible without claiming that a particular probe caused them.
    """

    def __init__(
        self,
        runtime: Runtime,
        settings: LauncherSettings,
        owned: OwnedScratch,
        overlays: dict[str, Overlay],
    ) -> None:
        self.runtime, self.settings, self.owned, self.overlays = runtime, settings, owned, overlays
        self._lock = threading.Lock()
        self._records: dict[str, ProbeCheck] = {}
        self._sealed = False

    def _observe(self) -> dict[str, tuple[DeviceMemoryObservation, tuple[str, ...]]]:
        ids = tuple(sorted({gpu for name in GPU_SERVICES for gpu in self.overlays[name].gpu_ids}))
        measured: dict[int, int] | None = None
        try:
            snapshot = (
                self.runtime.gpu_snapshot(ids, self.settings.gpu_probe_seconds) if ids else {}
            )
            if set(snapshot) != set(ids):
                raise ValueError("device snapshot topology differs")
            measured = DeviceMemoryObservation(status="observed", used_mib=snapshot).used_mib
        except Exception:
            pass  # Unknown observation is explicit, never a zero-memory measurement.
        observations = {}
        for name in GPU_SERVICES:
            path = owned_child_log(self.owned.root, self.owned.run.name, name)
            events: tuple[str, ...] = ()
            try:
                no_links(path, self.owned.root)
                events = failure_events(path)
            except (LauncherError, OSError):
                pass
            memory = DeviceMemoryObservation(
                status="not_observed" if measured is None else "observed",
                used_mib={}
                if measured is None
                else {gpu: measured[gpu] for gpu in self.overlays[name].gpu_ids},
            )
            observations[name] = (memory, events)
        return observations

    def run(
        self,
        service: Literal["sam3", "editor", "embedding", "correction"],
        identifier: str,
        function: Callable[..., Any],
        *args: Any,
    ) -> Any:
        before = self._observe()
        record = ProbeCheck(
            probe_id=identifier,
            service=service,
            outcome="running",
            reason=None,
            services={
                name: ProbeServiceObservation(
                    before=memory,
                    after=DeviceMemoryObservation(status="not_observed"),
                    events_before=events,
                )
                for name, (memory, events) in before.items()
            },
        )
        with self._lock:
            if self._sealed or identifier in self._records:
                raise LauncherError("setup_refused")
            self._records[identifier] = record
        outcome: Literal["passed", "refused", "aborted"] = "passed"
        reason: ProbeReason | None = None
        try:
            return function(*args)
        except BaseException as error:
            outcome = "refused"
            reason = probe_failure_reason(error)
            if isinstance(error, concurrent.futures.CancelledError):
                outcome, reason = "aborted", "cancelled"
            raise
        finally:
            try:
                after = self._observe()
            except OSError:
                after = {
                    name: (DeviceMemoryObservation(status="not_observed"), ())
                    for name in record.services
                }
            updated = ProbeCheck(
                probe_id=identifier,
                service=service,
                outcome=outcome,
                reason=reason,
                services={
                    name: ProbeServiceObservation(
                        before=record.services[name].before,
                        after=memory,
                        events_before=record.services[name].events_before,
                        events_after=events,
                    )
                    for name, (memory, events) in after.items()
                },
            )
            with self._lock:
                if not self._sealed:
                    self._records[identifier] = updated

    def snapshot(self) -> tuple[ProbeCheck, ...]:
        """Freeze after teardown; never report an outstanding request as passed."""
        with self._lock:
            self._sealed = True
            return tuple(
                record.model_copy(update={"outcome": "aborted", "reason": "interrupted"})
                if record.outcome == "running"
                else record
                for _, record in sorted(self._records.items())
            )


def run_service_probe(
    runtime: Runtime,
    service: str,
    probe: ProbeSettings,
    overlay: Overlay,
    identifier: str,
    abort: threading.Event,
    deadline: float,
) -> None:
    if abort.is_set():
        raise concurrent.futures.CancelledError
    source = uniform_png(probe.width, probe.height)
    parts: list[tuple[str, str | None, str | None, bytes]]
    if service == "sam3":
        request = SamRequest(
            request_id=identifier,
            image_id=identifier,
            image_sha256=hashlib.sha256(source).hexdigest(),
            image_width=probe.width,
            image_height=probe.height,
            timeout_seconds=probe.deadline_seconds,
            queries=(
                SamQuery(query_id="probe", text=probe.prompt, selection="one", max_candidates=1),
            ),
        )
        parts = [
            ("metadata", "request.json", "application/json", request.model_dump_json().encode()),
            ("image", "source.png", "image/png", source),
        ]
        path = "/v1/segment"
    else:
        assert isinstance(probe, EditorProbeSettings)
        local = overlay.raw["editor"]["local"]
        if (
            min(probe.width, probe.height) < local["source_min_side"]
            or max(probe.width, probe.height) > local["source_max_side"]
            or probe.width * probe.height > local["source_max_pixels"]
            or probe.width % local["source_size_multiple"]
            or probe.height % local["source_size_multiple"]
            or not {"seed", "strength"}.issubset(local["images_edit"]["extension_fields"])
        ):
            raise ProbeRefusedError("settings_refused")
        model = overlay.raw["editor"]["openai_images_routes"]["editor-images-edit"]["model"]
        fields = {
            "model": model,
            "prompt": probe.prompt,
            "n": "1",
            "size": f"{probe.width}x{probe.height}",
            "output_format": "png",
            "response_format": "b64_json",
            "stream": "false",
            "seed": str(probe.seed),
            "strength": str(probe.strength),
        }
        parts = [(name, None, None, value.encode()) for name, value in fields.items()]
        parts.extend(
            [
                ("image[]", "source.png", "image/png", source),
                (
                    "mask",
                    "mask.png",
                    "image/png",
                    wire_mask(
                        local["images_edit"]["mask_encoding"],
                        probe.width,
                        probe.height,
                        (0, 0, probe.width, probe.height),
                    ),
                ),
            ]
        )
        path = IMAGES_EDIT_PATH
    body, content_type = probe_multipart(parts)
    limits = overlay.raw["segmentation"] if service == "sam3" else local
    if (
        len(source) > limits["max_image_bytes"]
        or probe.width * probe.height > limits["max_image_pixels"]
        or len(body) > limits["max_request_body_bytes"]
    ):
        raise ProbeRefusedError("request_budget_refused")
    remaining = min(probe.deadline_seconds, deadline - time.monotonic())
    if remaining <= 0:
        raise ProbeRefusedError("deadline_exceeded")
    if abort.is_set():
        raise ProbeRefusedError("cancelled")
    status, document = runtime.request(
        service, "POST", path, timeout=remaining, data=body, content_type=content_type
    )
    if status != 200:
        raise ProbeRefusedError("service_http_refused")
    if service == "sam3":
        validate_sam_response(SamResponse.model_validate(document), request)
    else:
        data = document.get("data")
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            raise ProbeRefusedError("response_invalid")
        encoded = data[0].get("b64_json")
        if not isinstance(encoded, str) or len(encoded) > MAX_RESPONSE_BYTES:
            raise ProbeRefusedError("response_invalid")
        decoded = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(decoded)) as image:
            if image.format != "PNG" or image.size != (probe.width, probe.height):
                raise ProbeRefusedError("response_invalid")
            image.load()


def exercise(
    runtime: Runtime,
    settings: LauncherSettings,
    owned: OwnedScratch,
    overlays: dict[str, Overlay],
    checks: dict[str, ServiceCheck],
    children: list[Child],
    abort: threading.Event | None = None,
    diagnostics: ProbeDiagnostics | None = None,
) -> list[JobCheck]:
    abort = abort if abort is not None else threading.Event()
    jobs = load_jobs(settings, owned)
    # One pool, bounded by launcher concurrency. First wave must overlap at submission.
    barrier = threading.Barrier(settings.concurrency)
    jobs_deadline = time.monotonic() + settings.jobs_seconds
    workers = concurrent.futures.ThreadPoolExecutor(max_workers=settings.concurrency)
    probes = concurrent.futures.ThreadPoolExecutor(
        max_workers=settings.sam_probe.request_count + settings.editor_probe.request_count
    )
    worker_error: BaseException | None = None
    failure_lock = threading.Lock()

    def guarded(function: Callable[..., Any], *args: Any) -> Any:
        nonlocal worker_error
        try:
            if abort.is_set():
                raise concurrent.futures.CancelledError
            return function(*args)
        except BaseException as error:
            with failure_lock:
                if worker_error is None:
                    worker_error = error
            abort.set()
            raise

    try:
        futures = [
            workers.submit(
                guarded,
                diagnostics.run if diagnostics is not None else run_job,
                *(
                    ("correction", envelope.request.request_id, run_job)
                    if diagnostics is not None
                    else ()
                ),
                runtime,
                envelope,
                source,
                settings,
                barrier if i < settings.concurrency else threading.Barrier(1),
                jobs_deadline,
                abort,
            )
            for i, (envelope, source) in enumerate(jobs)
            if not abort.is_set()
        ]
        probe_futures = []
        probe_deadlines = []
        for service, probe in (("sam3", settings.sam_probe), ("editor", settings.editor_probe)):
            probe_deadline = time.monotonic() + probe.deadline_seconds
            probe_deadlines.append(probe_deadline)
            for index in range(probe.request_count):
                if abort.is_set():
                    break
                probe_futures.append(
                    probes.submit(
                        guarded,
                        diagnostics.run if diagnostics is not None else run_service_probe,
                        *(
                            (service, f"{owned.run.name}-{service}-{index}", run_service_probe)
                            if diagnostics is not None
                            else ()
                        ),
                        runtime,
                        service,
                        probe,
                        overlays[service],
                        f"{owned.run.name}-{service}-{index}",
                        abort,
                        probe_deadline,
                    )
                )
        deadline = time.monotonic() + settings.observation_window_seconds
        for service in GPU_SERVICES:
            if checks[service].device_observation != "observed":
                checks[service] = checks[service].model_copy(
                    update={"device_observation": "not_observed"}
                )
        while time.monotonic() < deadline:
            if worker_error is not None:
                raise worker_error
            for future in [*futures, *probe_futures]:
                if future.done():
                    future.result()  # Surface worker failure before further sampling.
            if any(child.process.poll() is not None for child in children):
                raise LauncherError("child_crashed")
            for service in GPU_SERVICES:
                if service == "embedding":
                    continue  # Its dedicated probe window has a fixed outcome.
                remaining = min(settings.request_seconds, deadline - time.monotonic())
                if remaining <= 0:
                    break
                status, document = runtime.request(
                    service, "GET", "/v1/service-info", timeout=remaining
                )
                if status != 200:
                    raise LauncherError("boundary_refused")
                try:
                    checks[service] = observe_devices(
                        document, overlays[service].gpu_ids, checks[service]
                    )
                except LauncherError:
                    checks[service] = checks[service].model_copy(
                        update={"device_observation": "mismatch"}
                    )
                    raise
            if all(future.done() for future in [*futures, *probe_futures]):
                break
            time.sleep(
                min(settings.observation_interval_seconds, max(0, deadline - time.monotonic()))
            )
        # Monitor every outstanding worker together. A worker failure sets the shared abort
        # flag, which wakes this wait at once, so the retained first error is raised (and owned
        # teardown starts) without waiting for an earlier, still-running request.
        probe_set = set(probe_futures)
        probe_limit = max(probe_deadlines)
        outstanding = {*probe_futures, *futures}
        while True:
            outstanding = {item for item in outstanding if not item.done()}
            if worker_error is not None:
                raise worker_error
            if not outstanding:
                break
            now = time.monotonic()
            horizons = []
            if outstanding & probe_set:
                if now >= probe_limit:
                    raise LauncherError("probe_refused")
                horizons.append(probe_limit - now)
            if outstanding - probe_set:
                if now >= jobs_deadline:
                    raise LauncherError("jobs_timeout")
                horizons.append(jobs_deadline - now)
            abort.wait(min(settings.health_poll_seconds, *horizons))
        results = [future.result() for future in futures]
        if len({item.job_id for item in results}) != settings.job_count:
            raise LauncherError("jobs_refused")
        return results
    except BaseException:
        abort.set()
        barrier.abort()
        raise
    finally:
        workers.shutdown(wait=False, cancel_futures=True)
        probes.shutdown(wait=False, cancel_futures=True)


def stop_child(child: Child, owned: OwnedScratch, settings: LauncherSettings) -> ChildCheck:
    registered = owned.child_owners.get(id(child))
    if registered != (child.process, child.process.pid) or child.stop_file != owned.run / (
        child.service + STOP_SUFFIX
    ):
        raise LauncherError("cleanup_failed")
    first_error: BaseException | None = None
    reaped = False
    tree_reaped = False

    def retain(error: BaseException) -> None:
        nonlocal first_error
        if first_error is None:
            first_error = error

    try:
        if child.process.poll() is None:
            owned.write(child.stop_file, b"stop")
            with suppress(subprocess.TimeoutExpired):
                child.process.wait(timeout=settings.graceful_seconds)
    except BaseException as error:
        retain(error)
    try:
        if first_error is not None or not child.tree_reaped():
            deadline = time.monotonic() + settings.kill_seconds
            try:
                if child.job is not None:
                    child.job.terminate()  # Registered Job, even when its leader exited.
                else:
                    child.process.kill()  # Guardian-owned group, never a raw PID.
            except BaseException as error:
                retain(error)
            try:
                child.process.wait(
                    timeout=min(settings.kill_seconds, max(0.0, deadline - time.monotonic()))
                )
            except BaseException as error:
                retain(error)
            while not child.tree_reaped() and time.monotonic() < deadline:
                time.sleep(min(settings.health_poll_seconds, max(0.0, deadline - time.monotonic())))
        reaped = child.process.poll() is not None
        tree_reaped = child.tree_reaped()
        if not reaped or not tree_reaped:
            raise LauncherError("cleanup_failed")
    except BaseException as error:
        retain(error)
    # Proof is captured while the ownership handles are still open.
    child.cleanup_check = ChildCheck(
        service=child.service, pid=child.process.pid, reaped=reaped, tree_reaped=tree_reaped
    )
    try:
        child.process.close()
    except BaseException as error:
        retain(error)
    try:
        if child.job is not None:
            child.job.close()
    except BaseException as error:
        retain(error)
    if first_error is not None:
        raise first_error
    return child.cleanup_check


def wait_ports(runtime: Runtime, ports: set[tuple[str, int]], settings: LauncherSettings) -> bool:
    deadline = time.monotonic() + settings.port_release_seconds
    while True:
        if all(runtime.port_free(port, host) for host, port in ports):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(settings.health_poll_seconds, remaining))


def gpu_return(runtime: Runtime, baseline: dict[int, int], settings: LauncherSettings) -> bool:
    deadline = time.monotonic() + settings.gpu_return_seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        current = runtime.gpu_snapshot(
            tuple(sorted(baseline)), min(settings.gpu_probe_seconds, remaining)
        )
        if set(current) == set(baseline) and all(
            current[gpu] <= used + settings.gpu_memory_tolerance_mib
            for gpu, used in baseline.items()
        ):
            return True
        time.sleep(min(settings.health_poll_seconds, max(0, deadline - time.monotonic())))


def write_report(path: Path, report: ClusterReport, owned: OwnedScratch) -> None:
    no_links(path, owned.root)
    if any(path.is_relative_to(tree) for tree in owned.trees):
        raise LauncherError("setup_refused")
    document = report.model_dump(mode="json", warnings=False)
    encoded = _checked_json(document, tuple(owned.tokens.values()) + tuple(owned.private_material))
    if b"PRIVATE KEY" in encoded:
        raise LauncherError("secret_scan_refused")
    ClusterReport.model_validate_json(encoded)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(encoded)


def run_cluster(
    settings: LauncherSettings,
    project_root: Path,
    *,
    dry_run: bool,
    confirm_live: bool,
    qualify_editor: bool,
    runtime_factory: Callable[[LauncherSettings, OwnedScratch], Runtime] = SystemRuntime,
) -> ClusterReport:
    settings = LauncherSettings.model_validate(settings.model_dump())
    report_path = ProjectPaths(project_root).resolve(
        settings.report_path, approved_directories={".tmp"}
    )
    no_links(report_path, project_root.resolve())
    if report_path.exists():
        raise LauncherError("setup_refused")
    owned = OwnedScratch.create(project_root)
    runtime: Runtime | None = None
    checks: dict[str, ServiceCheck] = {name: ServiceCheck() for name in SERVICES}
    children: list[Child] = []
    reaped: list[ChildCheck] = []
    jobs: list[JobCheck] = []
    ports: set[tuple[str, int]] = set()
    baseline: dict[int, int] | None = None
    reason: Reason | None = None
    lease_budget_services: tuple[str, ...] = ()
    gpu_status: Literal["passed", "failed", "not_run"] = "not_run"
    scratch_removed = False
    reclaimed = 0
    ports_free = False
    abort = threading.Event()
    diagnostics: ProbeDiagnostics | None = None
    try:
        runtime = runtime_factory(settings, owned)
        if not dry_run and not confirm_live:
            raise LauncherError("live_confirmation_required")
        if not dry_run and not qualify_editor:
            raise LauncherError("editor_evidence_required")
        generate_material(owned, settings.bind_host)
        overlays = build_overlays(settings, owned)
        if not dry_run:
            diagnostics = ProbeDiagnostics(runtime, settings, owned, overlays)
            ports = {(settings.bind_host, port) for port in settings.ports.values()}
            ports.update(("127.0.0.1", port) for port in overlays["vlm"].private_ports)
            owned.retained.update(
                owned.root / directory / owned.run.name for directory in ("data", "runs")
            )
            load_jobs(settings, owned)  # Refuse bad inputs before launching anything.
            if not all(runtime.port_free(port, host) for host, port in ports):
                raise LauncherError("setup_refused")
            all_ids = tuple(
                sorted({gpu for overlay in overlays.values() for gpu in overlay.gpu_ids})
            )
            baseline = runtime.gpu_snapshot(all_ids, settings.gpu_probe_seconds)
            # Explicit, separately selected qualification owns and tears down its listener.
            runtime.qualify(overlays, owned, settings)
            for service in SERVICES:
                started = time.monotonic()
                child = runtime.spawn(overlays[service], owned, settings)
                children.append(child)  # Ownership is recorded before the first probe.
                owned.child_owners[id(child)] = (child.process, child.process.pid)
                if time.monotonic() - started > settings.startup_seconds:
                    raise LauncherError("startup_timeout")
                checks[service] = wait_ready(runtime, child, settings, overlays[service].gpu_ids)
                if service == "embedding":
                    diagnostics.run(
                        "embedding",
                        f"{owned.run.name}-embedding",
                        qualify_embedding,
                        runtime,
                        settings,
                        owned,
                        overlays,
                        checks,
                        abort,
                    )
            jobs = exercise(
                runtime, settings, owned, overlays, checks, children, abort, diagnostics
            )
    except KeyboardInterrupt:
        reason = "interrupted"
    except LauncherError as error:
        reason = error.code
        lease_budget_services = error.services
    except BaseException:
        reason = "unexpected_exception"
    finally:
        abort.set()
        for child in reversed([*children, *owned.failed_children]):
            try:
                reaped.append(stop_child(child, owned, settings))
            except BaseException:
                reaped.append(
                    child.cleanup_check
                    or ChildCheck(
                        service=child.service,
                        pid=child.process.pid,
                        reaped=False,
                        tree_reaped=False,
                    )
                )
                reason = reason or "cleanup_failed"
        try:
            ports_free = not ports if runtime is None else wait_ports(runtime, ports, settings)
            if not ports_free:
                reason = reason or "cleanup_failed"
        except BaseException:
            reason = reason or "cleanup_failed"
        if baseline is not None:
            assert runtime is not None
            try:
                gpu_status = "passed" if gpu_return(runtime, baseline, settings) else "failed"
            except BaseException:
                gpu_status = "failed"
            if gpu_status == "failed":
                reason = reason or "gpu_not_returned"
        # Never delete scratch while a child tree is still using it.
        if owned.unverified_launch:
            reason = reason or "cleanup_failed"
        if not owned.unverified_launch and all(
            child.reaped and child.tree_reaped for child in reaped
        ):
            try:
                reclaimed = owned.remove()
                scratch_removed = True
            except BaseException:
                reason = reason or "cleanup_failed"
    outcome: Literal["dry_run_validated", "boundary_observed", "incomplete", "failed"]
    if reason:
        outcome = "failed"
    elif dry_run:
        outcome = "dry_run_validated"
    elif any(checks[service].device_observation != "observed" for service in GPU_SERVICES):
        outcome = "incomplete"
    else:
        outcome = "boundary_observed"
    report = ClusterReport(
        evidence_type="cpu_dry_run"
        if dry_run
        else ("gpu_live" if runtime is None else runtime.evidence_type),
        outcome=outcome,
        reason=reason,
        lease_budget_services=lease_budget_services,
        services=checks,
        children=tuple(reaped),
        jobs=tuple(jobs),
        probes=() if diagnostics is None else diagnostics.snapshot(),
        concurrent_submission=bool(jobs),
        gpu_returned=gpu_status,
        ports_free=ports_free,
        scratch_removed=scratch_removed,
        reclaimed_bytes=reclaimed,
    )
    write_report(report_path, report, owned)
    return report


def owned_child_log(root: Path, run_name: str, service: str) -> Path:
    """One artifact-bound identity shared by the producer and launcher consumer."""
    if service not in SERVICES or Path(run_name).name != run_name:
        raise LauncherError("setup_refused")
    return root / "runs" / run_name / f"{service}.log"


def serve_child(service: str, root: Path, config: Path, stop: Path, interval: float) -> int:
    """Invoke the existing serve CLI in-process, with a portable graceful SIGINT mailbox."""
    source = Path(__file__).resolve().parents[1]
    if Path(os.environ["PYTHONPATH"]).resolve() != source:
        raise LauncherError("setup_refused")
    no_links(stop, root)
    ended = threading.Event()

    def watch() -> None:
        while not ended.wait(interval):
            if stop.exists():
                _thread.interrupt_main(signal.SIGINT)
                return

    watcher = threading.Thread(target=watch, name="b3-owned-stop", daemon=True)
    watcher.start()

    def invoke() -> int:
        from .cli import main as serve_main

        args = [COMMANDS[service], "--project-root", str(root), "--config", str(config)]
        if service == "editor":
            resolved = load_service_settings(config, root, "editor")
            local = resolved.settings.editor.local
            if local is None or local.service is None:
                raise LauncherError("setup_refused")
            args += ["--service-id", local.service.service_id]
        return serve_main(args)

    try:
        return run_with_diagnostics(
            root,
            config,
            KINDS[service],
            None,
            owned_child_log(root, stop.parent.name, service),
            invoke,
            require_test_security=True,
        )
    finally:
        ended.set()
        watcher.join()


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] == "--serve-child":
        _, service, root, config, stop, interval = arguments
        return serve_child(service, Path(root), Path(config), Path(stop), float(interval))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument(
        "--qualify-editor",
        action="store_true",
        help="Separately authorize fresh keyed Images Edit qualification",
    )
    args = parser.parse_args(arguments)
    try:
        path = ProjectPaths(args.project_root).resolve(
            args.settings, approved_directories={"configs", "scripts", ".tmp"}, require_exists=True
        )
        no_links(path, args.project_root.resolve())
        settings = LauncherSettings.model_validate_json(path.read_bytes())
        load_launcher_profiles(settings, args.project_root.resolve())
        report = run_cluster(
            settings,
            args.project_root,
            dry_run=args.dry_run,
            confirm_live=args.confirm_live,
            qualify_editor=args.qualify_editor,
        )
    except ValidationError:
        print(json.dumps({"outcome": "failed", "reason": "setup_refused"}))
        return 2
    except LauncherError as error:
        print(json.dumps({"outcome": "failed", "reason": error.code, "services": error.services}))
        return 2
    except BaseException:
        print(json.dumps({"outcome": "failed", "reason": "setup_refused"}))
        return 2
    print(
        json.dumps(
            {
                "outcome": report.outcome,
                "reason": report.reason,
                "services": report.lease_budget_services,
                "scratch_removed": report.scratch_removed,
            }
        )
    )
    return 0 if report.outcome in {"dry_run_validated", "boundary_observed"} else 3


if __name__ == "__main__":
    raise SystemExit(main())
