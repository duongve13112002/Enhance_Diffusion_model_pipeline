"""Local side of the Vast kit for option (b): remote-service profile, SSH pinning and identity.

Option (b) keeps the orchestrator, the generation pipeline API and the cloud escalation on the
user's machine and reaches the GPU services of a rented Vast host through an SSH tunnel with
receiver-checked service keys. This module holds the pure, testable parts: the validated
remote-service profile (``configs/vast/l40s-remote.json``), the host-key fingerprint and
``known_hosts`` handling, the ``ssh`` argument builders with an allowlist audit, the POSIX-only
remote command builder, the endpoint identity checks and the SHA-256 ledger. The session runner
that starts processes is ``vast_remote_session``.

The fail-closed invariant (``OPTION-B-FAIL-CLOSED-ALLOWLIST`` in
``tasks/archive/closed-20261231/R3_VAST_B_TASK.md``): every ``ssh`` argument vector is audited
against an allowlist before it is launched, the tunnel forwards only ``127.0.0.1:<local>`` to
``127.0.0.1:<remote proxy port>`` of a profile service, and a service is usable only after its
identity matched the profile.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import ipaddress
import json
import re
import secrets
import shlex
import socket
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from image_correction.vast_host import (
    FOREIGN_ENV_PREFIXES,
    HF_TOKEN_NAME,
    IMAGE_FIELD_NAMES,
    LOOPBACK_HOST,
    MAX_PROBE_IMAGE_SIDE,
    MAX_PROBE_INPUT_IMAGES,
    MAX_PROFILE_BYTES,
    MAX_TOOL_JSON_BYTES,
    HostProfile,
    VastHostError,
    _auth_probe_headers,
    _auth_probe_passed,
    _loads_guarded,
    _mapping,
    _port,
    _positive_float,
    _positive_int,
    _read_json_file,
    _text,
    _text_list,
    check_auth_enforced,
    rental_origin_required,
    resolve_in_root,
)

# Roles the rendered profile's enabled generation pipeline uses (decision 1011: one backend each).
GENERATION_PIPELINE_ROLES = (
    "generation_verifier",
    "identity_judge",
    "model_text_reader",
    "reference_verifier",
)


class VastRemoteError(VastHostError):
    """A remote profile, host key, command or endpoint identity is invalid; safe to log."""


class HostKeyMismatchError(VastRemoteError):
    """The scanned host keys do not contain the pinned one; never retried."""


# protocol-bound: schema identifiers of the remote profile and of the files this module writes.
REMOTE_PROFILE_SCHEMA = "vast-remote-v2"
READY_SCHEMA = "vast-ready-v1"
LEDGER_SCHEMA = "vast-remote-ledger-v1"
# protocol-bound: generation modes a live run may use (``disabled`` is the committed default).
GENERATION_MODES = ("qualification", "qualified")
# protocol-bound: step kinds the session runner knows.
STEP_KINDS = ("remote_plan", "hold", "stop", "reference", "local_e2e")
# protocol-bound: step kinds that name one service.
SERVICE_STEP_KINDS = ("hold", "stop", "reference")
# protocol-bound: residency pools. ``resident`` services may stay up together; at most one
# ``diffusion`` service is resident at a time (user decision U3).
POOLS = ("resident", "diffusion")
# protocol-bound: the two console endpoints of a Vast instance (user decision U1).
ENDPOINT_KINDS = ("direct", "proxy")
# protocol-bound: weights formats the SGLang hold script accepts (user decision U4).
WEIGHTS_FORMATS = ("gguf", "bf16")
# protocol-bound: the only result labels; a double never carries the live label.
LABEL_TEST_DOUBLE = "test-double"
# safety-bound: identity fields are written by ``vast_host write-ready`` with this exact shape.
IDENTITY_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}"
_NAME_PATTERN = r"[a-z][a-z0-9-]{1,47}"
_SECRET_REL_PATTERN = re.compile(r"^\.secrets/[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_REL_POSIX_PATTERN = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]{0,255}$")
_ABS_POSIX_PATTERN = re.compile(r"^/[A-Za-z0-9._/-]{1,255}$")
_EXECUTABLE_PATTERN = re.compile(r"^[A-Za-z0-9._/:\\ -]{1,255}$")
# safety-bound: a service key is never shorter than this many bytes of entropy.
SERVICE_KEY_BYTES = 32


@dataclass(frozen=True, slots=True)
class SessionSettings:
    """Local session limits and directories (all project-relative).

    ``target_minutes`` is the recommended session length (and the longest deadline the remote
    ``run-plan`` accepts); ``max_deadline_minutes`` is the hard maximum the local watchdog allows.
    """

    target_minutes: int
    max_deadline_minutes: int
    evidence_dir: str
    known_hosts_dir: str
    profile_out: str
    max_pull_files: int
    max_pull_file_bytes: int
    stop_wait_seconds: int
    stage_timeout_seconds: int


@dataclass(frozen=True, slots=True)
class SshSettings:
    """``ssh`` behaviour and the remote project layout."""

    executable: str
    keyscan_executable: str
    endpoint_order: tuple[str, ...]
    host_key_type_preference: tuple[str, ...]
    connect_timeout_seconds: int
    keyscan_timeout_seconds: int
    server_alive_interval_seconds: int
    server_alive_count_max: int
    tunnel_ready_seconds: int
    remote_command_timeout_seconds: int
    remote_project_root: str
    remote_python: str
    reconnect_max_attempts: int
    reconnect_backoff_seconds: float
    watchdog_poll_seconds: float


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    """One remote service: its identity, ports and service key file."""

    name: str
    service_id: str
    provider: str
    runtime: str
    runtime_version: str
    model: str
    pool: str
    weights_formats: tuple[str, ...]
    hold_script: str
    local_port: int
    remote_proxy_port: int
    upstream_port: int
    key_file: str
    ready_name: str
    start_timeout_seconds: int
    request_timeout_seconds: float


@dataclass(frozen=True, slots=True)
class E2eStep:
    """One step of the option (b) run plan."""

    step_id: str
    kind: str
    service: str | None
    remote_steps: tuple[str, ...]
    requires_services: tuple[str, ...]
    estimate_minutes: int
    probe: bool
    count: int | None


@dataclass(frozen=True, slots=True)
class UnsupportedService:
    """A host-profile residency service the tunnel kit cannot start, with the reason."""

    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class ResidencySettings:
    """Warm-pool policy: idle reaping of resident services and the services reported unsupported."""

    idle_timeout_seconds: int
    unsupported: tuple[UnsupportedService, ...]


@dataclass(frozen=True, slots=True)
class ReferenceQualification:
    """Reference-image counts the image endpoint is probed with (user decision U5)."""

    counts: tuple[int, ...]
    field_names: tuple[str, ...]
    image_size: str
    timeout_seconds: float


@dataclass(frozen=True, slots=True)
class LocalProfileSettings:
    """Inputs of the rendered local runtime profile."""

    base_config: str
    vision_config: str
    generation_mode: str
    generation_request_timeout_seconds: float
    vision_request_timeout_seconds: float


@dataclass(frozen=True, slots=True)
class E2eSettings:
    """The local R3-E2E generation pass."""

    plan_file: str
    script: str
    run_timeout_minutes: int
    steps: tuple[E2eStep, ...]


@dataclass(frozen=True, slots=True)
class RemoteProfile:
    """The validated option (b) remote-service profile."""

    host_profile: str
    result_label: str
    session: SessionSettings
    ssh: SshSettings
    services: Mapping[str, ServiceSpec]
    residency: ResidencySettings
    reference_qualification: ReferenceQualification
    local_profile: LocalProfileSettings
    e2e: E2eSettings


def _relative(value: object, label: str) -> str:
    text = _text(value, label)
    if not _REL_POSIX_PATTERN.fullmatch(text) or ".." in PurePosixPath(text).parts:
        raise VastRemoteError(f"{label} must be a project-relative POSIX path")
    return text


def _executable(value: object, label: str) -> str:
    text = _text(value, label)
    if not _EXECUTABLE_PATTERN.fullmatch(text) or text.startswith("-"):
        raise VastRemoteError(f"{label} must be an executable name or path")
    return text


def _key_file(value: object, label: str) -> str:
    text = _text(value, label)
    if not _SECRET_REL_PATTERN.fullmatch(text):
        raise VastRemoteError(f"{label} must be a file directly in .secrets/")
    name = text.rsplit("/", 1)[1]
    upper = name.upper().replace("-", "_").replace(".", "_")
    if name == HF_TOKEN_NAME or upper.startswith(FOREIGN_ENV_PREFIXES):
        raise VastRemoteError(f"{label} must not name a provider credential file")
    if any(word in upper for word in ("ANTHROPIC", "GEMINI", "CLAUDE")):
        raise VastRemoteError(f"{label} must not name a provider credential file")
    return text


def _parse_service(name: str, raw: object) -> ServiceSpec:
    item = _mapping(
        raw,
        f"services.{name}",
        {
            "service_id",
            "provider",
            "runtime",
            "runtime_version",
            "model",
            "pool",
            "hold_script",
            "local_port",
            "remote_proxy_port",
            "upstream_port",
            "key_file",
            "ready_name",
            "start_timeout_seconds",
            "request_timeout_seconds",
        },
        {"weights_formats"},
    )
    label = f"services.{name}"
    pool = _text(item["pool"], f"{label}.pool")
    if pool not in POOLS:
        raise VastRemoteError(f"{label}.pool must be one of {POOLS}")
    formats = _text_list(item.get("weights_formats", []), f"{label}.weights_formats")
    if len(set(formats)) != len(formats) or not set(formats) <= set(WEIGHTS_FORMATS):
        raise VastRemoteError(f"{label}.weights_formats must be unique values of {WEIGHTS_FORMATS}")
    return ServiceSpec(
        name=name,
        service_id=_text(item["service_id"], f"{label}.service_id", IDENTITY_PATTERN),
        provider=_text(item["provider"], f"{label}.provider", IDENTITY_PATTERN),
        runtime=_text(item["runtime"], f"{label}.runtime", IDENTITY_PATTERN),
        runtime_version=_text(
            item["runtime_version"], f"{label}.runtime_version", IDENTITY_PATTERN
        ),
        model=_text(item["model"], f"{label}.model", IDENTITY_PATTERN),
        pool=pool,
        weights_formats=formats,
        hold_script=_relative(item["hold_script"], f"{label}.hold_script"),
        local_port=_port(item["local_port"], f"{label}.local_port"),
        remote_proxy_port=_port(item["remote_proxy_port"], f"{label}.remote_proxy_port"),
        upstream_port=_port(item["upstream_port"], f"{label}.upstream_port"),
        key_file=_key_file(item["key_file"], f"{label}.key_file"),
        ready_name=_text(item["ready_name"], f"{label}.ready_name", _NAME_PATTERN),
        start_timeout_seconds=_positive_int(
            item["start_timeout_seconds"], f"{label}.start_timeout_seconds"
        ),
        request_timeout_seconds=_positive_float(
            item["request_timeout_seconds"], f"{label}.request_timeout_seconds"
        ),
    )


def _parse_step(raw: object, index: int) -> E2eStep:
    label = f"e2e.steps[{index}]"
    item = _mapping(
        raw,
        label,
        {"id", "kind", "requires_services", "estimate_minutes"},
        {"service", "remote_steps", "probe", "count"},
    )
    kind = _text(item["kind"], f"{label}.kind")
    if kind not in STEP_KINDS:
        raise VastRemoteError(f"{label}.kind must be one of {STEP_KINDS}")
    service = item.get("service")
    if service is not None:
        service = _text(service, f"{label}.service", _NAME_PATTERN)
    remote_steps = _text_list(item.get("remote_steps", []), f"{label}.remote_steps")
    if kind in SERVICE_STEP_KINDS and service is None:
        raise VastRemoteError(f"{label} is a {kind} step and needs a service")
    if kind not in SERVICE_STEP_KINDS and service is not None:
        raise VastRemoteError(f"{label}: service belongs to hold, stop and reference steps only")
    if (kind == "remote_plan") != bool(remote_steps):
        raise VastRemoteError(f"{label}: remote_steps belong to remote_plan steps only")
    probe = item.get("probe")
    if (kind == "hold") != isinstance(probe, bool):
        raise VastRemoteError(f"{label}: probe is a boolean required on hold steps only")
    count = item.get("count")
    if (kind == "reference") != (count is not None):
        raise VastRemoteError(f"{label}: count belongs to reference steps only")
    if count is not None:
        count = _positive_int(count, f"{label}.count", maximum=MAX_PROBE_INPUT_IMAGES)
    return E2eStep(
        probe=bool(probe),
        count=count,
        step_id=_text(item["id"], f"{label}.id", _NAME_PATTERN),
        kind=kind,
        service=service,
        remote_steps=remote_steps,
        requires_services=_text_list(item["requires_services"], f"{label}.requires_services"),
        estimate_minutes=_positive_int(item["estimate_minutes"], f"{label}.estimate_minutes"),
    )


def _parse_residency(raw: object) -> ResidencySettings:
    item = _mapping(raw, "residency", {"idle_timeout_seconds", "unsupported"})
    entries = item["unsupported"]
    if not isinstance(entries, list):
        raise VastRemoteError("residency.unsupported must be a list")
    unsupported = []
    for index, entry in enumerate(entries):
        label = f"residency.unsupported[{index}]"
        data = _mapping(entry, label, {"service", "reason"})
        unsupported.append(
            UnsupportedService(
                name=_text(data["service"], f"{label}.service", r"[a-z0-9_-]+"),
                reason=_text(data["reason"], f"{label}.reason"),
            )
        )
    return ResidencySettings(
        idle_timeout_seconds=_positive_int(
            item["idle_timeout_seconds"], "residency.idle_timeout_seconds"
        ),
        unsupported=tuple(unsupported),
    )


def _parse_reference_qualification(raw: object) -> ReferenceQualification:
    label = "reference_qualification"
    item = _mapping(raw, label, {"counts", "field_names", "image_size", "timeout_seconds"})
    counts = item["counts"]
    if (
        not isinstance(counts, list)
        or not counts
        or counts != sorted(set(counts))
        or any(
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 1 <= count <= MAX_PROBE_INPUT_IMAGES
            for count in counts
        )
    ):
        raise VastRemoteError(
            f"{label}.counts must be ascending unique integers in 1..{MAX_PROBE_INPUT_IMAGES}"
        )
    names = _text_list(item["field_names"], f"{label}.field_names")
    if not names or len(set(names)) != len(names) or not set(names) <= set(IMAGE_FIELD_NAMES):
        raise VastRemoteError(f"{label}.field_names must be unique values of {IMAGE_FIELD_NAMES}")
    size = _text(item["image_size"], f"{label}.image_size", r"[0-9]{2,4}x[0-9]{2,4}")
    if any(int(side) > MAX_PROBE_IMAGE_SIDE for side in size.split("x")):
        raise VastRemoteError(f"{label}.image_size exceeds {MAX_PROBE_IMAGE_SIDE} pixels a side")
    return ReferenceQualification(
        counts=tuple(counts),
        field_names=names,
        image_size=size,
        timeout_seconds=_positive_float(item["timeout_seconds"], f"{label}.timeout_seconds"),
    )


def parse_remote_profile(raw: object) -> RemoteProfile:
    """Validate the remote-service profile; every deployment value is checked, none inferred."""

    top = _mapping(
        raw,
        "remote profile",
        {
            "schema_version",
            "host_profile",
            "result_label",
            "session",
            "ssh",
            "services",
            "residency",
            "reference_qualification",
            "local_profile",
            "e2e",
        },
        {"notes"},
    )
    if top["schema_version"] != REMOTE_PROFILE_SCHEMA:
        raise VastRemoteError(f"schema_version must be {REMOTE_PROFILE_SCHEMA}")
    label = _text(top["result_label"], "result_label", r"vast-[a-z0-9]+(?:-[a-z0-9]+)*")
    session_raw = _mapping(
        top["session"],
        "session",
        {
            "target_minutes",
            "max_deadline_minutes",
            "evidence_dir",
            "known_hosts_dir",
            "profile_out",
            "max_pull_files",
            "max_pull_file_bytes",
            "stop_wait_seconds",
            "stage_timeout_seconds",
        },
    )
    session = SessionSettings(
        # ``max_deadline_minutes`` is the required hard maximum of the rental (no source ceiling);
        # ``_check_consistency`` bounds the target, the e2e run and every step estimate by it.
        target_minutes=_positive_int(session_raw["target_minutes"], "session.target_minutes"),
        max_deadline_minutes=_positive_int(
            session_raw["max_deadline_minutes"], "session.max_deadline_minutes"
        ),
        evidence_dir=_relative(session_raw["evidence_dir"], "session.evidence_dir"),
        known_hosts_dir=_relative(session_raw["known_hosts_dir"], "session.known_hosts_dir"),
        profile_out=_relative(session_raw["profile_out"], "session.profile_out"),
        max_pull_files=_positive_int(session_raw["max_pull_files"], "session.max_pull_files"),
        max_pull_file_bytes=_positive_int(
            session_raw["max_pull_file_bytes"], "session.max_pull_file_bytes"
        ),
        stop_wait_seconds=_positive_int(
            session_raw["stop_wait_seconds"], "session.stop_wait_seconds"
        ),
        stage_timeout_seconds=_positive_int(
            session_raw["stage_timeout_seconds"], "session.stage_timeout_seconds"
        ),
    )
    ssh_raw = _mapping(
        top["ssh"],
        "ssh",
        {
            "executable",
            "keyscan_executable",
            "endpoint_order",
            "host_key_type_preference",
            "connect_timeout_seconds",
            "keyscan_timeout_seconds",
            "server_alive_interval_seconds",
            "server_alive_count_max",
            "tunnel_ready_seconds",
            "remote_command_timeout_seconds",
            "remote_project_root",
            "remote_python",
            "reconnect_max_attempts",
            "reconnect_backoff_seconds",
            "watchdog_poll_seconds",
        },
    )
    root = _text(ssh_raw["remote_project_root"], "ssh.remote_project_root")
    if not _ABS_POSIX_PATTERN.fullmatch(root) or ".." in PurePosixPath(root).parts:
        raise VastRemoteError("ssh.remote_project_root must be an absolute POSIX path")
    endpoint_order = _text_list(ssh_raw["endpoint_order"], "ssh.endpoint_order")
    if sorted(endpoint_order) != sorted(ENDPOINT_KINDS):
        raise VastRemoteError(f"ssh.endpoint_order must list each of {ENDPOINT_KINDS} once")
    key_types = _text_list(ssh_raw["host_key_type_preference"], "ssh.host_key_type_preference")
    if (
        not key_types
        or len(set(key_types)) != len(key_types)
        or not set(key_types) <= set(HOST_KEY_TYPES)
    ):
        raise VastRemoteError(
            "ssh.host_key_type_preference must be unique, non-empty values of the pinned key types"
        )
    ssh = SshSettings(
        executable=_executable(ssh_raw["executable"], "ssh.executable"),
        keyscan_executable=_executable(ssh_raw["keyscan_executable"], "ssh.keyscan_executable"),
        endpoint_order=endpoint_order,
        host_key_type_preference=key_types,
        connect_timeout_seconds=_positive_int(
            ssh_raw["connect_timeout_seconds"], "ssh.connect_timeout_seconds"
        ),
        keyscan_timeout_seconds=_positive_int(
            ssh_raw["keyscan_timeout_seconds"], "ssh.keyscan_timeout_seconds"
        ),
        server_alive_interval_seconds=_positive_int(
            ssh_raw["server_alive_interval_seconds"], "ssh.server_alive_interval_seconds"
        ),
        server_alive_count_max=_positive_int(
            ssh_raw["server_alive_count_max"], "ssh.server_alive_count_max"
        ),
        tunnel_ready_seconds=_positive_int(
            ssh_raw["tunnel_ready_seconds"], "ssh.tunnel_ready_seconds"
        ),
        remote_command_timeout_seconds=_positive_int(
            ssh_raw["remote_command_timeout_seconds"], "ssh.remote_command_timeout_seconds"
        ),
        remote_project_root=root,
        remote_python=_relative(ssh_raw["remote_python"], "ssh.remote_python"),
        reconnect_max_attempts=_positive_int(
            ssh_raw["reconnect_max_attempts"], "ssh.reconnect_max_attempts"
        ),
        reconnect_backoff_seconds=_positive_float(
            ssh_raw["reconnect_backoff_seconds"], "ssh.reconnect_backoff_seconds"
        ),
        watchdog_poll_seconds=_positive_float(
            ssh_raw["watchdog_poll_seconds"], "ssh.watchdog_poll_seconds"
        ),
    )
    services_raw = top["services"]
    if not isinstance(services_raw, dict) or not services_raw:
        raise VastRemoteError("services must be a non-empty object")
    services = {
        _text(name, "services key", _NAME_PATTERN): _parse_service(name, value)
        for name, value in services_raw.items()
    }
    residency = _parse_residency(top["residency"])
    references = _parse_reference_qualification(top["reference_qualification"])
    local_raw = _mapping(
        top["local_profile"],
        "local_profile",
        {
            "base_config",
            "vision_config",
            "generation_mode",
            "generation_request_timeout_seconds",
            "vision_request_timeout_seconds",
        },
    )
    mode = _text(local_raw["generation_mode"], "local_profile.generation_mode")
    if mode not in GENERATION_MODES:
        raise VastRemoteError(f"local_profile.generation_mode must be one of {GENERATION_MODES}")
    local = LocalProfileSettings(
        base_config=_relative(local_raw["base_config"], "local_profile.base_config"),
        vision_config=_relative(local_raw["vision_config"], "local_profile.vision_config"),
        generation_mode=mode,
        generation_request_timeout_seconds=_positive_float(
            local_raw["generation_request_timeout_seconds"],
            "local_profile.generation_request_timeout_seconds",
        ),
        vision_request_timeout_seconds=_positive_float(
            local_raw["vision_request_timeout_seconds"],
            "local_profile.vision_request_timeout_seconds",
        ),
    )
    e2e_raw = _mapping(top["e2e"], "e2e", {"plan_file", "script", "run_timeout_minutes", "steps"})
    steps_raw = e2e_raw["steps"]
    if not isinstance(steps_raw, list) or not steps_raw:
        raise VastRemoteError("e2e.steps must be a non-empty list")
    e2e = E2eSettings(
        plan_file=_relative(e2e_raw["plan_file"], "e2e.plan_file"),
        script=_relative(e2e_raw["script"], "e2e.script"),
        run_timeout_minutes=_positive_int(
            e2e_raw["run_timeout_minutes"], "e2e.run_timeout_minutes"
        ),
        steps=tuple(_parse_step(item, index) for index, item in enumerate(steps_raw)),
    )
    profile = RemoteProfile(
        host_profile=_relative(top["host_profile"], "host_profile"),
        result_label=label,
        session=session,
        ssh=ssh,
        services=services,
        residency=residency,
        reference_qualification=references,
        local_profile=local,
        e2e=e2e,
    )
    _check_consistency(profile)
    return profile


def _check_consistency(profile: RemoteProfile) -> None:
    """Cross-field rules: unique ports and keys, a replayable warm-pool plan, ordered references."""

    services = list(profile.services.values())
    for item in services:
        if (item.runtime == "sglang_diffusion") != (item.pool == "diffusion"):
            # The pool names the residency class: image services are diffusion, the rest resident.
            raise VastRemoteError(f"{item.name}: pool diffusion belongs to the image service only")
        if item.weights_formats and item.runtime != "sglang_diffusion":
            # Only the image service hold script takes --weights-format.
            raise VastRemoteError(f"{item.name}: weights_formats belong to the image service only")
    unsupported = [entry.name for entry in profile.residency.unsupported]
    if len(set(unsupported)) != len(unsupported):
        raise VastRemoteError("residency.unsupported names must be unique")
    if profile.session.target_minutes > profile.session.max_deadline_minutes:
        raise VastRemoteError("session.target_minutes exceeds session.max_deadline_minutes")
    # The rental's wall-clock spend is bounded by the profile's own hard maximum, not by a source
    # constant: the e2e run and every step estimate must fit inside it.
    if profile.e2e.run_timeout_minutes > profile.session.max_deadline_minutes:
        raise VastRemoteError("e2e.run_timeout_minutes exceeds session.max_deadline_minutes")
    for step in profile.e2e.steps:
        if step.estimate_minutes > profile.session.max_deadline_minutes:
            raise VastRemoteError(
                f"e2e step {step.step_id}: estimate_minutes exceeds session.max_deadline_minutes"
            )
    for field in (
        "local_port",
        "remote_proxy_port",
        "upstream_port",
        "key_file",
        "service_id",
        "ready_name",
    ):
        values = [getattr(item, field) for item in services]
        if len(set(values)) != len(values):
            raise VastRemoteError(f"services must not share {field}")
    upstream = {item.upstream_port for item in services}
    # NET-03: a forwarded remote port must be a key-checking proxy port, never a raw upstream.
    if upstream & {item.remote_proxy_port for item in services}:
        raise VastRemoteError("a remote proxy port equals an upstream port")
    step_ids = [step.step_id for step in profile.e2e.steps]
    if len(set(step_ids)) != len(step_ids):
        raise VastRemoteError("e2e step ids must be unique")
    # Warm-pool invariant: replay the plan; resident services may overlap, a diffusion start
    # first stops the other diffusion service, so two diffusion services never run together.
    running: set[str] = set()
    reference_counts: list[int] = []
    for step in profile.e2e.steps:
        unknown = [name for name in step.requires_services if name not in profile.services]
        if unknown or (step.service is not None and step.service not in profile.services):
            raise VastRemoteError(f"step {step.step_id} names an unknown service")
        spec = profile.services[step.service] if step.service is not None else None
        if spec is not None and step.kind == "hold":
            if spec.name in running:
                raise VastRemoteError(f"step {step.step_id} holds a service that is already held")
            if spec.pool == "diffusion":
                running -= {n for n in running if profile.services[n].pool == "diffusion"}
            running.add(spec.name)
        elif spec is not None and step.kind == "stop":
            if spec.name not in running:
                raise VastRemoteError(f"step {step.step_id} stops a service that is not held")
            running.discard(spec.name)
        elif spec is not None and step.kind == "reference":
            if spec.pool != "diffusion" or spec.runtime != "sglang_diffusion":
                raise VastRemoteError(f"step {step.step_id} probes a service without Images Edit")
            if spec.name not in running:
                raise VastRemoteError(f"step {step.step_id} probes a service that is not held")
            reference_counts.append(step.count or 0)
        if step.probe and (spec is None or spec.runtime != "sglang_diffusion"):
            # Only the image service hold script has generation and edit probes.
            raise VastRemoteError(f"step {step.step_id} probes a service without image probes")
    if reference_counts != list(profile.reference_qualification.counts):
        raise VastRemoteError("reference steps must probe exactly reference_qualification.counts")
    if sum(step.kind == "local_e2e" for step in profile.e2e.steps) > 1:
        raise VastRemoteError("at most one local_e2e step is supported")


def validate_against_host(profile: RemoteProfile, host: HostProfile) -> None:
    """Bind the remote profile to the host profile it drives (ports, ids, label)."""

    if profile.result_label != host.host_id:
        raise VastRemoteError("result_label must equal the host profile id")
    flags = host.runtime_flags
    sglang = profile.services.get("sglang")
    vlm = profile.services.get("vlm")
    if sglang is None or vlm is None:
        raise VastRemoteError("the remote profile needs the services vlm and sglang")
    if (
        sglang.remote_proxy_port != flags.sglang_proxy_port
        or sglang.upstream_port != flags.sglang_port
        or sglang.model != flags.sglang_model_id
    ):
        raise VastRemoteError("services.sglang differs from the host profile runtime flags")
    if vlm.model != host.vlm.model_id:
        raise VastRemoteError("services.vlm.model differs from the host profile VLM")
    # The remote run-plan enforces the host profile deadline, so the recommended target must fit
    # it; the hard maximum is a local watchdog bound only (user decision U6).
    if profile.session.target_minutes > host.session.deadline_minutes:
        raise VastRemoteError("session.target_minutes exceeds the host profile deadline")
    if rental_origin_required(host):
        # Budget a holder-stop interval, the key-scrub command, and operator shutdown.
        minimum_seconds = (
            2 * profile.session.stop_wait_seconds + profile.ssh.remote_command_timeout_seconds
        )
        if host.session.finish_reserve_minutes * 60 < minimum_seconds:
            raise VastRemoteError(
                "host session.finish_reserve_minutes must cover two session.stop_wait_seconds "
                f"intervals and ssh.remote_command_timeout_seconds ({minimum_seconds} seconds)"
            )
    known = {item.service_id for item in host.resident_services}
    for entry in profile.residency.unsupported:
        if entry.name not in known:
            raise VastRemoteError(f"residency.unsupported {entry.name} is not a host service")
    if {vlm.remote_proxy_port, vlm.upstream_port} & {
        flags.sglang_port,
        flags.sglang_proxy_port,
        flags.vllm_port,
    }:
        raise VastRemoteError("the VLM ports clash with a host profile runtime port")


def load_remote_profile(root: Path, relative: str) -> RemoteProfile:
    """Load and validate a remote profile and its host profile from the project root."""

    from image_correction.vast_host import load_host_profile

    raw = _read_json_file(
        resolve_in_root(root, relative), max_bytes=MAX_PROFILE_BYTES, label="remote profile"
    )
    profile = parse_remote_profile(raw)
    validate_against_host(profile, load_host_profile(resolve_in_root(root, profile.host_profile)))
    return profile


# ---------------------------------------------------------------------------------------
# Run-time connection arguments (never committed)
# ---------------------------------------------------------------------------------------

_HOSTNAME_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_USER_PATTERN = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def validate_host(host: str) -> str:
    """A hostname or IP literal; nothing that ssh or ``known_hosts`` would read as a pattern."""

    if not isinstance(host, str):
        raise VastRemoteError("host must be text")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not _HOSTNAME_PATTERN.fullmatch(host) or ".." in host:
            raise VastRemoteError("host is not a valid hostname or IP literal") from None
    return host


def validate_user(user: str) -> str:
    if not isinstance(user, str) or not _USER_PATTERN.fullmatch(user):
        raise VastRemoteError("user is not a valid account name")
    return user


def validate_ssh_port(port: int) -> int:
    # protocol-bound: any valid TCP port (Vast maps the SSH port; port 22 is also allowed).
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise VastRemoteError("ssh port must be a TCP port")
    return port


def validate_deadline_minutes(minutes: object, profile: RemoteProfile) -> int:
    """The session deadline is mandatory and bounded by the profile maximum; there is no default."""

    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0:
        raise VastRemoteError("the deadline in minutes must be a positive integer")
    if minutes > profile.session.max_deadline_minutes:
        raise VastRemoteError("the deadline exceeds session.max_deadline_minutes")
    return minutes


def remote_deadline_minutes(minutes: int, profile: RemoteProfile) -> int:
    """The deadline the remote ``run-plan`` receives: the host profile bounds it by the target."""

    return min(minutes, profile.session.target_minutes)


# ---------------------------------------------------------------------------------------
# Host-key fingerprint and known_hosts
# ---------------------------------------------------------------------------------------

_FINGERPRINT_PATTERN = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}$")
# protocol-bound: key types the kit pins (ssh-keyscan names); other types are refused.
HOST_KEY_TYPES = (
    "ssh-ed25519",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "ssh-rsa",
)


def parse_fingerprint(text: str) -> str:
    """The user-supplied ``SHA256:`` fingerprint in canonical unpadded base64 form."""

    candidate = text.strip() if isinstance(text, str) else ""
    if not _FINGERPRINT_PATTERN.fullmatch(candidate):
        raise VastRemoteError("the host key fingerprint must look like SHA256:<43 base64 chars>")
    digest = base64.b64decode(candidate[len("SHA256:") :] + "=")
    if len(digest) != 32 or _encode_digest(digest) != candidate:
        raise VastRemoteError("the host key fingerprint is not canonical base64 of a SHA-256")
    return candidate


def _encode_digest(digest: bytes) -> str:
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def key_fingerprint(blob: bytes) -> str:
    """``ssh-keygen -l`` style fingerprint of a decoded public key blob."""

    return _encode_digest(hashlib.sha256(blob).digest())


@dataclass(frozen=True, slots=True)
class HostKey:
    """A scanned host key: type and the base64 blob as printed by ``ssh-keyscan``."""

    key_type: str
    blob_b64: str

    @property
    def fingerprint(self) -> str:
        return key_fingerprint(base64.b64decode(self.blob_b64, validate=True))


def _blob_type(blob: bytes) -> str:
    if len(blob) < 4:
        raise VastRemoteError("host key blob is truncated")
    length = int.from_bytes(blob[:4], "big")
    if length == 0 or length > 64 or len(blob) < 4 + length:
        raise VastRemoteError("host key blob is malformed")
    return blob[4 : 4 + length].decode("ascii", errors="replace")


def parse_keyscan_output(text: str, *, max_keys: int = 16) -> tuple[HostKey, ...]:
    """Parse ``ssh-keyscan`` output; any malformed key line fails (no partial trust)."""

    keys: list[HostKey] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if len(fields) != 3:
            raise VastRemoteError("ssh-keyscan printed a malformed line")
        _, key_type, blob_b64 = fields
        if key_type not in HOST_KEY_TYPES:
            raise VastRemoteError("ssh-keyscan printed an unsupported key type")
        try:
            blob = base64.b64decode(blob_b64, validate=True)
        except (binascii.Error, ValueError):
            raise VastRemoteError("ssh-keyscan printed an invalid key blob") from None
        if _blob_type(blob) != key_type:
            raise VastRemoteError("a host key blob does not match its declared type")
        keys.append(HostKey(key_type, blob_b64))
        if len(keys) > max_keys:
            raise VastRemoteError("ssh-keyscan printed too many keys")
    return tuple(keys)


def select_host_key(keys: Sequence[HostKey], fingerprint: str) -> HostKey:
    """The scanned key whose fingerprint equals the pinned one; none means refuse."""

    pinned = parse_fingerprint(fingerprint)
    matches = [key for key in keys if key.fingerprint == pinned]
    if not matches:
        raise HostKeyMismatchError("no scanned host key matches the pinned fingerprint")
    return matches[0]


def known_hosts_line(host: str, port: int, key: HostKey) -> str:
    """One ``known_hosts`` line for exactly this host and port."""

    validate_host(host)
    validate_ssh_port(port)
    target = host if port == 22 else f"[{host}]:{port}"
    return f"{target} {key.key_type} {key.blob_b64}\n"


@dataclass(frozen=True, slots=True)
class Endpoint:
    """One SSH route to the instance (direct public IP or the Vast proxy); run-time input only."""

    kind: str
    host: str
    port: int
    user: str


def make_endpoint(kind: str, host: str, port: int, user: str) -> Endpoint:
    """Validate one endpoint's fields; nothing here is committed or defaulted."""

    if kind not in ENDPOINT_KINDS:
        raise VastRemoteError(f"endpoint kind must be one of {ENDPOINT_KINDS}")
    return Endpoint(kind, validate_host(host), validate_ssh_port(port), validate_user(user))


@dataclass(frozen=True, slots=True)
class HostKeyPin:
    """The pinned host key, how it was established and which endpoints presented it."""

    key: HostKey
    method: str
    endpoints: tuple[str, ...]

    @property
    def fingerprint(self) -> str:
        return self.key.fingerprint


# protocol-bound: how a pin was established (reported in the run record).
PIN_METHODS = ("cross-path", "user-fingerprint")


def pin_from_scans(scans: Mapping[str, Sequence[HostKey]], preference: Sequence[str]) -> HostKeyPin:
    """Pin the host key two independent network paths agree on (user decision U2).

    Fail-closed allowlist: every path must have presented a key, every key type seen on all
    paths must carry the same fingerprint set, and at least one such type must exist. A single
    reachable path, a conflicting fingerprint or disjoint key types refuse. The check defeats a
    man-in-the-middle on one path; it does not defeat a compromised Vast platform.
    """

    paths = {kind: tuple(keys) for kind, keys in scans.items() if keys}
    if len(paths) < 2:
        raise VastRemoteError(
            "cross-path host key pinning needs a key from both the direct and the proxy endpoint"
        )
    by_type = {
        kind: {
            key_type: {key.fingerprint for key in keys if key.key_type == key_type}
            for key_type in HOST_KEY_TYPES
        }
        for kind, keys in paths.items()
    }
    common = [
        key_type for key_type in HOST_KEY_TYPES if all(by_type[kind][key_type] for kind in paths)
    ]
    if not common:
        raise HostKeyMismatchError("the two endpoints present no host key type in common")
    for key_type in common:
        if len({frozenset(by_type[kind][key_type]) for kind in paths}) != 1:
            raise HostKeyMismatchError(f"the endpoints present different {key_type} host keys")
    reference = next(iter(paths))
    for key_type in preference:
        if key_type in common:
            first = sorted(by_type[reference][key_type])[0]
            chosen = next(key for key in paths[reference] if key.fingerprint == first)
            return HostKeyPin(chosen, "cross-path", tuple(sorted(paths)))
    raise HostKeyMismatchError("no common host key type is in ssh.host_key_type_preference")


def pin_from_fingerprint(scans: Mapping[str, Sequence[HostKey]], fingerprint: str) -> HostKeyPin:
    """Pin the key a user-supplied fingerprint names.

    An endpoint that presents another key is left out of the pin (ssh would refuse it under
    ``StrictHostKeyChecking=yes``); no endpoint presenting the key refuses.
    """

    pinned = parse_fingerprint(fingerprint)
    paths = {kind: tuple(keys) for kind, keys in scans.items() if keys}
    if not paths:
        raise VastRemoteError("no endpoint presented a host key")
    matched = {
        kind: key for kind, keys in paths.items() for key in keys if key.fingerprint == pinned
    }
    if not matched:
        raise HostKeyMismatchError("no scanned host key matches the pinned fingerprint")
    return HostKeyPin(next(iter(matched.values())), "user-fingerprint", tuple(sorted(matched)))


def known_hosts_text(pin: HostKeyPin, endpoints: Mapping[str, Endpoint]) -> str:
    """``known_hosts`` lines for the endpoints that presented the pinned key; none for others."""

    lines = [
        known_hosts_line(endpoints[kind].host, endpoints[kind].port, pin.key)
        for kind in pin.endpoints
    ]
    if not lines:
        raise VastRemoteError("the pinned key has no endpoint")
    return "".join(lines)


# ---------------------------------------------------------------------------------------
# ssh argument vectors and the allowlist audit
# ---------------------------------------------------------------------------------------


def _path_option(path: Path) -> str:
    text = path.as_posix()
    if re.search(r"[\s\"'\\]", text):
        raise VastRemoteError("a path given to ssh must not contain spaces, quotes or backslashes")
    return text


def common_ssh_options(
    ssh: SshSettings, *, known_hosts: Path, identity: Path, key_type: str
) -> list[str]:
    """Options shared by the tunnel and remote commands: pinned host key, no agent, no config."""

    if key_type not in HOST_KEY_TYPES:
        raise VastRemoteError("unsupported host key type")
    hosts = _path_option(known_hosts)
    options = {
        "BatchMode": "yes",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": hosts,
        "GlobalKnownHostsFile": hosts,
        "HostKeyAlgorithms": key_type,
        "VerifyHostKeyDNS": "no",
        "CheckHostIP": "no",
        "UpdateHostKeys": "no",
        "IdentitiesOnly": "yes",
        "IdentityAgent": "none",
        "ForwardAgent": "no",
        "ForwardX11": "no",
        "PasswordAuthentication": "no",
        "KbdInteractiveAuthentication": "no",
        "ControlMaster": "no",
        "ControlPath": "none",
        "ConnectTimeout": str(ssh.connect_timeout_seconds),
        "ServerAliveInterval": str(ssh.server_alive_interval_seconds),
        "ServerAliveCountMax": str(ssh.server_alive_count_max),
        # Clears every variable the system-wide ssh_config might send (SendEnv LANG LC_*).
        "SendEnv": "-*",
    }
    argv = ["-F", "none"]
    for name, value in options.items():
        argv += ["-o", f"{name}={value}"]
    return [*argv, "-i", _path_option(identity)]


def tunnel_argv(
    ssh: SshSettings,
    services: Sequence[ServiceSpec],
    *,
    host: str,
    port: int,
    user: str,
    known_hosts: Path,
    identity: Path,
    key_type: str,
) -> list[str]:
    """``ssh -N`` forwarding ``127.0.0.1:<local>`` to the remote key-checking proxy ports only."""

    if not services:
        raise VastRemoteError("a tunnel needs at least one service")
    argv = [
        ssh.executable,
        *common_ssh_options(ssh, known_hosts=known_hosts, identity=identity, key_type=key_type),
    ]
    argv += ["-N", "-T", "-o", "ExitOnForwardFailure=yes"]
    for service in services:
        argv += [
            "-L",
            f"{LOOPBACK_HOST}:{service.local_port}:{LOOPBACK_HOST}:{service.remote_proxy_port}",
        ]
    return [
        *argv,
        "-p",
        str(validate_ssh_port(port)),
        f"{validate_user(user)}@{validate_host(host)}",
    ]


def remote_exec_argv(
    ssh: SshSettings,
    command: str,
    *,
    host: str,
    port: int,
    user: str,
    known_hosts: Path,
    identity: Path,
    key_type: str,
) -> list[str]:
    """``ssh`` running one remote command string (built by :func:`remote_command`)."""

    argv = [
        ssh.executable,
        *common_ssh_options(ssh, known_hosts=known_hosts, identity=identity, key_type=key_type),
    ]
    argv += [
        "-T",
        "-p",
        str(validate_ssh_port(port)),
        f"{validate_user(user)}@{validate_host(host)}",
    ]
    return [*argv, command]


def keyscan_argv(ssh: SshSettings, *, host: str, port: int) -> list[str]:
    """``ssh-keyscan`` for one host and port; the result is only compared to the pinned key."""

    return [
        ssh.keyscan_executable,
        "-T",
        str(ssh.keyscan_timeout_seconds),
        "-p",
        str(validate_ssh_port(port)),
        validate_host(host),
    ]


# protocol-bound: ssh options the kit may pass, with the value shapes each allows.
_ALLOWED_OPTION_VALUES: dict[str, re.Pattern[str]] = {
    "BatchMode": re.compile(r"^yes$"),
    "StrictHostKeyChecking": re.compile(r"^yes$"),
    "UserKnownHostsFile": re.compile(r"^[^\s\"'\\]+$"),
    "GlobalKnownHostsFile": re.compile(r"^[^\s\"'\\]+$"),
    "HostKeyAlgorithms": re.compile("^(" + "|".join(HOST_KEY_TYPES) + ")$"),
    "VerifyHostKeyDNS": re.compile(r"^no$"),
    "CheckHostIP": re.compile(r"^no$"),
    "UpdateHostKeys": re.compile(r"^no$"),
    "IdentitiesOnly": re.compile(r"^yes$"),
    "IdentityAgent": re.compile(r"^none$"),
    "ForwardAgent": re.compile(r"^no$"),
    "ForwardX11": re.compile(r"^no$"),
    "PasswordAuthentication": re.compile(r"^no$"),
    "KbdInteractiveAuthentication": re.compile(r"^no$"),
    "ControlMaster": re.compile(r"^no$"),
    "ControlPath": re.compile(r"^none$"),
    "ConnectTimeout": re.compile(r"^[0-9]{1,3}$"),
    "ServerAliveInterval": re.compile(r"^[0-9]{1,4}$"),
    "ServerAliveCountMax": re.compile(r"^[0-9]{1,3}$"),
    "SendEnv": re.compile(r"^-\*$"),
    "ExitOnForwardFailure": re.compile(r"^yes$"),
}
# safety-bound: null devices would turn host-key checking into trust on every use.
_NULL_KNOWN_HOSTS = frozenset({"/dev/null", "nul", "none", "nul:"})
_FORWARD_PATTERN = re.compile(r"^127\.0\.0\.1:([0-9]{4,5}):127\.0\.0\.1:([0-9]{4,5})$")


def audit_ssh_argv(
    argv: Sequence[str], profile: RemoteProfile, *, tunnel: bool, allowed_services: Sequence[str]
) -> None:
    """Fail unless ``argv`` uses only allowlisted options and forwards only proxy ports.

    This is the enforcement point of the network invariant: nothing reaches ``subprocess`` that
    this audit has not accepted, so a refactor that adds ``-R``, ``-D``, ``-A``, ``-g``,
    ``ProxyCommand``, ``StrictHostKeyChecking=no`` or a raw upstream forward fails closed.
    """

    items = list(argv)
    if not items or items[0] not in (profile.ssh.executable,):
        raise VastRemoteError("ssh argv does not start with the configured executable")
    forwarded: list[tuple[int, int]] = []
    seen_options: set[str] = set()
    seen_identity = False
    seen_config = False
    index = 1
    flags = {"-N", "-T"} if tunnel else {"-T"}
    while index < len(items):
        token = items[index]
        if token == "-F":
            if items[index + 1 : index + 2] != ["none"]:
                raise VastRemoteError("ssh must run with -F none")
            seen_config = True
            index += 2
        elif token == "-o":
            raw = items[index + 1] if index + 1 < len(items) else ""
            name, _, value = raw.partition("=")
            pattern = _ALLOWED_OPTION_VALUES.get(name)
            if pattern is None or not pattern.fullmatch(value):
                raise VastRemoteError(f"ssh option {name or raw!r} is not allowed")
            if name in seen_options:
                # ssh keeps the first value, so a later one is dead weight at best: fail closed.
                raise VastRemoteError(f"ssh option {name} is given twice")
            if name.endswith("KnownHostsFile") and value.lower() in _NULL_KNOWN_HOSTS:
                raise VastRemoteError("the pinned known_hosts file must be a real file")
            seen_options.add(name)
            index += 2
        elif token == "-i":
            if index + 1 >= len(items) or items[index + 1].startswith("-"):
                raise VastRemoteError("ssh -i needs a file")
            seen_identity = True
            index += 2
        elif token == "-L":
            if not tunnel:
                raise VastRemoteError("only the tunnel may forward ports")
            match = _FORWARD_PATTERN.fullmatch(items[index + 1] if index + 1 < len(items) else "")
            if match is None:
                raise VastRemoteError("a forward must be 127.0.0.1:<local>:127.0.0.1:<proxy>")
            forwarded.append((int(match.group(1)), int(match.group(2))))
            index += 2
        elif token in flags:
            index += 1
        elif token == "-p":
            value = items[index + 1] if index + 1 < len(items) else ""
            validate_ssh_port(int(value) if value.isdecimal() and len(value) <= 5 else 0)
            index += 2
        else:
            break
    required = {
        "BatchMode",
        "StrictHostKeyChecking",
        "UserKnownHostsFile",
        "IdentitiesOnly",
        "ControlMaster",
        "ControlPath",
    }
    if not seen_config or not seen_identity or not required <= seen_options:
        raise VastRemoteError("ssh argv misses a mandatory pinning option")
    destination = items[index : index + 1]
    if len(destination) != 1 or not re.fullmatch(
        r"[a-z_][a-z0-9_-]{0,31}@[A-Za-z0-9.:-]+", destination[0]
    ):
        raise VastRemoteError("ssh destination is malformed")
    rest = items[index + 1 :]
    if tunnel:
        if rest or "ExitOnForwardFailure" not in seen_options or not forwarded:
            raise VastRemoteError("a tunnel needs ExitOnForwardFailure, forwards and no command")
        allowed = {
            (profile.services[name].local_port, profile.services[name].remote_proxy_port)
            for name in allowed_services
        }
        if any(pair not in allowed for pair in forwarded) or len(set(forwarded)) != len(forwarded):
            raise VastRemoteError("a forward is not a proxy port of an allowed service")
    elif len(rest) != 1:
        raise VastRemoteError("a remote command is exactly one string")


# ---------------------------------------------------------------------------------------
# Remote commands (POSIX only)
# ---------------------------------------------------------------------------------------

_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def _remote_token(token: str) -> str:
    if not isinstance(token, str) or not token or "\x00" in token or "\n" in token or "\r" in token:
        raise VastRemoteError("a remote command token is empty or contains a control character")
    if "\\" in token or _WINDOWS_PATH.match(token):
        raise VastRemoteError("remote commands take POSIX paths only")
    return shlex.quote(token)


def remote_command(
    remote_root: str, argv: Sequence[str], *, env: Mapping[str, str] | None = None
) -> str:
    """``cd <root> && env K=V <argv>`` with every token shell-quoted."""

    if not _ABS_POSIX_PATTERN.fullmatch(remote_root):
        raise VastRemoteError("the remote root must be an absolute POSIX path")
    if not argv:
        raise VastRemoteError("a remote command needs an argv")
    parts = [f"cd {shlex.quote(remote_root)}"]
    words: list[str] = []
    if env:
        words.append("env")
        for name, value in sorted(env.items()):
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
                raise VastRemoteError("an environment variable name is invalid")
            words.append(f"{name}={_remote_token(value)}")
    words += [_remote_token(token) for token in argv]
    parts.append(" ".join(words))
    return " && ".join(parts)


def remote_background(
    remote_root: str,
    argv: Sequence[str],
    log_relative: str,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    """Start a detached remote process whose output goes to a log below ``.tmp/``."""

    if (
        not _REL_POSIX_PATTERN.fullmatch(log_relative)
        or not log_relative.startswith(".tmp/")
        or ".." in PurePosixPath(log_relative).parts
    ):
        raise VastRemoteError("the remote log must be a relative path below .tmp/")
    inner = remote_command(remote_root, argv, env=env)
    log_dir = str(PurePosixPath(log_relative).parent)
    return (
        f"cd {shlex.quote(remote_root)} && mkdir -p {shlex.quote(log_dir)} && "
        f"{{ nohup setsid bash -c {shlex.quote(inner)} > {shlex.quote(log_relative)} 2>&1 "
        "< /dev/null & echo $!; }"
    )


def vast_host_argv(profile: RemoteProfile, *args: str) -> list[str]:
    """``<remote python> -B -m image_correction.vast_host ...`` for the remote helper."""

    return [profile.ssh.remote_python, "-B", "-m", "image_correction.vast_host", *args]


def remote_env() -> dict[str, str]:
    """Environment of every remote helper call (no user site, no bytecode, project source)."""

    return {"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": "src"}


# ---------------------------------------------------------------------------------------
# Local ports and service keys
# ---------------------------------------------------------------------------------------


def port_is_free(port: int, *, factory: Callable[[], Any] = lambda: socket.socket()) -> bool:
    """True when nothing listens on ``127.0.0.1:<port>`` (a connect attempt is refused)."""

    probe = factory()
    try:
        probe.settimeout(1.0)
        return bool(probe.connect_ex((LOOPBACK_HOST, port)) != 0)
    finally:
        probe.close()


def generate_service_key() -> str:
    """A fresh URL-safe service key (receiver-check key, not a provider credential)."""

    return secrets.token_urlsafe(SERVICE_KEY_BYTES)


def key_sha256(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def write_local_key(root: Path, relative: str, key: str) -> None:
    """Write one session key below the local ``.secrets/`` (mode 0600, directory 0700)."""

    import contextlib
    import os

    if not _SECRET_REL_PATTERN.fullmatch(relative):
        raise VastRemoteError("a service key file must sit directly in .secrets/")
    target = resolve_in_root(root, relative)
    directory = resolve_in_root(root, ".secrets")
    if target.parent != directory:
        raise VastRemoteError("a service key file must sit directly in .secrets/")
    directory.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(directory, 0o700)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(key + "\n")


# ---------------------------------------------------------------------------------------
# Endpoint identity (before any prompt)
# ---------------------------------------------------------------------------------------


def check_ready_record(record: object, service: ServiceSpec, key: str) -> None:
    """The remote ready record must match the profile identity and the pushed key digest."""

    if not isinstance(record, dict) or record.get("schema_version") != READY_SCHEMA:
        raise VastRemoteError(f"{service.name}: the ready record has the wrong schema")
    expected = {
        "service_id": service.service_id,
        "provider": service.provider,
        "runtime": service.runtime,
        "model": service.model,
        "runtime_version": service.runtime_version,
        "port": service.remote_proxy_port,
        "key_sha256": key_sha256(key),
    }
    for name, value in expected.items():
        if record.get(name) != value or isinstance(record.get(name), bool):
            raise VastRemoteError(f"{service.name}: ready record field {name} does not match")
    pid, deadline = record.get("pid"), record.get("hold_deadline_epoch")
    if not all(
        isinstance(item, int) and not isinstance(item, bool) and item > 0
        for item in (pid, deadline)
    ):
        raise VastRemoteError(f"{service.name}: ready record pid or hold deadline is invalid")


def parse_ready_record(text: str) -> object:
    return _loads_guarded(text)


def check_models_payload(payload: object, service: ServiceSpec) -> None:
    """``/v1/models`` must list the profile model; anything else fails."""

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise VastRemoteError(f"{service.name}: /v1/models has no model list")
    identifiers = [item.get("id") for item in data if isinstance(item, dict)]
    if service.model not in identifiers:
        raise VastRemoteError(f"{service.name}: /v1/models does not list the profile model")


def fetch_models(service: ServiceSpec, key: str, *, opener: Any = None) -> tuple[Any, bytes]:
    """GET ``/v1/models`` through the tunnel with the key; returns the payload and raw bytes."""

    import urllib.error
    import urllib.request

    client = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(
        f"http://{LOOPBACK_HOST}:{service.local_port}/v1/models",
        headers={"Authorization": f"Bearer {key}"},
    )
    try:
        with client.open(request, timeout=service.request_timeout_seconds) as response:
            body = response.read(MAX_TOOL_JSON_BYTES + 1)
            status = int(response.status)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise VastRemoteError(
            f"{service.name}: /v1/models is unreachable through the tunnel"
        ) from error
    if status != 200 or len(body) > MAX_TOOL_JSON_BYTES:
        raise VastRemoteError(f"{service.name}: /v1/models answered with status {status}")
    return _loads_guarded(body), body


async def _verify_endpoint_with_cutoff(
    service: ServiceSpec, key: str, timeout_budget: Callable[[float | None], float]
) -> bytes:
    """Bound the complete loopback model and auth proof by the caller's phase cutoff."""

    request_limit = service.request_timeout_seconds
    url = f"http://{LOOPBACK_HOST}:{service.local_port}/v1/models"
    keyless, keyed, wrong_key = _auth_probe_headers(key)
    loop = asyncio.get_running_loop()

    async def get(client: httpx.AsyncClient, headers: dict[str, str]) -> tuple[int, bytes]:
        # Each auth probe starts with only the credentials named by the probe.
        client.cookies.clear()
        started_at = loop.time()
        timeout = timeout_budget(request_limit)
        deadline_at = started_at + timeout
        body = bytearray()
        async with asyncio.timeout_at(deadline_at):
            async with client.stream("GET", url, headers=headers, timeout=timeout) as response:
                async for chunk in response.aiter_raw():
                    if len(chunk) > MAX_TOOL_JSON_BYTES - len(body):
                        raise VastRemoteError(f"{service.name}: /v1/models response is too large")
                    body.extend(chunk)
                status = response.status_code
        # Buffered reads and stream close can finish before the timer callback runs.
        if loop.time() >= deadline_at:
            raise TimeoutError
        timeout_budget(request_limit)
        return status, bytes(body)

    try:
        async with (
            asyncio.timeout(timeout_budget(None)),
            httpx.AsyncClient(
                trust_env=False,
                follow_redirects=False,
                headers={"Accept-Encoding": "identity", "Connection": "close"},
            ) as client,
        ):
            status, body = await get(client, keyed)
            if status != 200:
                raise VastRemoteError(f"{service.name}: /v1/models answered with status {status}")
            check_models_payload(_loads_guarded(body), service)
            without, _ = await get(client, keyless)
            with_key, _ = await get(client, keyed)
            wrong, _ = await get(client, wrong_key)
    except (TimeoutError, httpx.TimeoutException):
        raise VastRemoteError(f"{service.name}: /v1/models proof timed out") from None
    except httpx.RequestError:
        raise VastRemoteError(
            f"{service.name}: /v1/models is unreachable through the tunnel"
        ) from None
    timeout_budget(request_limit)
    if not _auth_probe_passed(without, with_key, wrong):
        raise VastRemoteError(
            f"{service.name}: the endpoint did not enforce its key "
            f"(keyless {without}, wrong key {wrong}, keyed {with_key})"
        )
    return body


def verify_endpoint_identity(
    service: ServiceSpec,
    key: str,
    record_text: str,
    *,
    opener: Any = None,
    timeout_budget: Callable[[float | None], float] | None = None,
) -> dict[str, str]:
    """Ready record, model list, keyless and wrong-key refusals all match; else raise.

    Returns the SHA-256 digests of the evidence it read (ready record, model list) for the ledger.
    """

    check_ready_record(parse_ready_record(record_text), service, key)
    if timeout_budget is not None:
        raw = asyncio.run(_verify_endpoint_with_cutoff(service, key, timeout_budget))
    else:
        payload, raw = fetch_models(service, key, opener=opener)
        check_models_payload(payload, service)
        auth = check_auth_enforced(
            base_url=f"http://{LOOPBACK_HOST}:{service.local_port}",
            api_key=key,
            path="/v1/models",
            timeout_seconds=service.request_timeout_seconds,
        )
        if auth["status"] != "ok":
            raise VastRemoteError(
                f"{service.name}: the endpoint did not enforce its key "
                f"(keyless {auth['without_key_status']}, wrong key {auth['wrong_key_status']}, "
                f"keyed {auth['with_key_status']})"
            )
    return {
        "ready_record_sha256": hashlib.sha256(record_text.encode("utf-8")).hexdigest(),
        "models_sha256": hashlib.sha256(raw).hexdigest(),
    }


# ---------------------------------------------------------------------------------------
# SHA-256 ledger
# ---------------------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class Ledger:
    """Append-only record of the bytes a run consumed and produced, keyed by SHA-256."""

    def __init__(self) -> None:
        self.entries: list[dict[str, object]] = []

    def add_bytes(self, kind: str, name: str, payload: bytes) -> None:
        self.entries.append(
            {
                "kind": kind,
                "name": name,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )

    def add_file(self, kind: str, root: Path, relative: str) -> None:
        path = resolve_in_root(root, relative)
        self.entries.append(
            {
                "kind": kind,
                "name": relative,
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
        )

    def add_tree(self, kind: str, root: Path, relative: str) -> int:
        base = resolve_in_root(root, relative)
        count = 0
        if not base.is_dir():
            return 0
        for path in sorted(base.rglob("*")):
            if path.is_file() and not path.is_symlink():
                self.add_file(kind, root, path.relative_to(root.resolve()).as_posix())
                count += 1
        return count

    def as_json(self) -> str:
        return (
            json.dumps(
                {"schema_version": LEDGER_SCHEMA, "entries": self.entries}, indent=2, sort_keys=True
            )
            + "\n"
        )


# ---------------------------------------------------------------------------------------
# Local runtime profile (the orchestrator side of option (b))
# ---------------------------------------------------------------------------------------


def _tunnel_url(service: ServiceSpec) -> str:
    return f"http://{LOOPBACK_HOST}:{service.local_port}/v1"


def _slice_block(text: str, start: str, end: str) -> str:
    try:
        begin = text.index(start)
        return text[begin : text.index(end, begin + len(start))]
    except ValueError:
        raise VastRemoteError(f"a base profile block {start.strip()!r} was not found") from None


def render_local_profile(
    profile: RemoteProfile,
    base_text: str,
    vision_text: str,
    *,
    evidence: tuple[str, str] | None = None,
    reference_cap: int | None = None,
) -> str:
    """Derive the local orchestrator profile that reaches both services through the tunnel.

    The SGLang example supplies everything except the vision block, which comes from the
    external Qwen example; the endpoints, key files, VLM identity and generation mode come from
    the remote profile. A base profile that drifted (a key that no longer matches exactly once)
    raises instead of producing a partial profile. Enhancement and verification stay ``off``
    until a measured-fit set holds the VLM and the generator together (warm pool). A positive
    ``reference_cap`` is the highest reference count the endpoint passed; it enables reference
    generation at that cap, and only together with capability evidence.
    """

    from image_correction.model_artifacts import approved_vlm_gguf_identity
    from image_correction.vast_host import (
        _replace_block_values,
        _retarget_primary_vlm_registry,
        _validate_retargeted_profile,
    )

    if "\r\n" in base_text or "\r\n" in vision_text:
        raise VastRemoteError("base profiles must use LF line endings")
    vlm = profile.services["vlm"]
    sglang = profile.services["sglang"]
    local = profile.local_profile
    if (local.generation_mode == "qualified") != (evidence is not None):
        raise VastRemoteError("capability evidence belongs to the qualified generation mode only")
    if reference_cap is not None and (
        isinstance(reference_cap, bool)
        or not isinstance(reference_cap, int)
        or not 0 <= reference_cap <= MAX_PROBE_INPUT_IMAGES
        or (reference_cap > 0 and evidence is None)
    ):
        raise VastRemoteError(
            "the reference cap is a qualified count and needs capability evidence"
        )
    try:
        identity = approved_vlm_gguf_identity(vlm.model)
    except ValueError as error:
        raise VastRemoteError("the VLM model is not a registered identity") from error
    if identity.additional_parts:
        raise VastRemoteError("split VLM measurements cannot use the remote service profile")
    vision = _slice_block(vision_text, "\nvision:\n", "\nrequirement_planner:\n")
    old_vision = _slice_block(base_text, "\nvision:\n", "\nsegmentation:\n")
    text = base_text.replace(old_vision, vision, 1)
    secrets_ref = "./" + vlm.key_file
    text = _replace_block_values(
        text,
        "\nvision:\n",
        "\nsegmentation:\n",
        {
            "- url": _tunnel_url(vlm),
            "service_api_key_file": secrets_ref,
            "model_alias": identity.model_id,
            "quantization_variant": identity.quantization,
            "request_timeout_seconds": repr(local.vision_request_timeout_seconds),
        },
        "  ",
    )
    descriptor_values = {
        "family": identity.family,
        "variant": identity.variant,
        "quantization": identity.quantization,
        "model_id": identity.model_id,
        "artifact_repository": identity.repository,
        "artifact_revision": identity.revision,
        "endpoint_mode": "external",
    }
    text = _replace_block_values(
        text, "\nverification:\n", "\nservice_profile:", {"model_id": identity.model_id}, "  "
    )
    # Decision 659: the count block's own local VLM is the same remote VLM, so its model id
    # follows the rendered identity too.
    count_start = text.find("\ncount_verification:\n")
    if count_start < 0:
        raise VastHostError("profile block 'count_verification:' was not found")
    text = text[:count_start] + _replace_block_values(
        text[count_start:], "\n  local_vlm:", "\n  sam:", {"model_id": identity.model_id}, "    "
    )
    text = _retarget_primary_vlm_registry(
        text,
        identity.model_id,
        descriptor_values,
        {"checkpoint": identity.model_sha256, "projector": identity.projector_sha256},
    )
    text = _replace_block_values(
        text,
        # Anchored on the block key alone: the keys inside it are replaced by name, so a template
        # that reorders or adds keys in the block must not break the render.
        "\n  openai_images:\n",
        "\n  # R2 WP12-A2: per-route Images Edit bindings",
        {"base_url": _tunnel_url(sglang), "service_api_key_file": "./" + sglang.key_file},
        "    ",
    )
    text = _replace_block_values(
        text,
        "      client:\n        runtime: sglang_diffusion\n",
        "        identity:\n",
        {"base_url": _tunnel_url(sglang), "service_api_key_file": sglang.key_file},
        "        ",
    )
    text = _replace_block_values(
        text,
        "        request:\n          mode: disabled\n",
        "          size: 1024x1024\n",
        {"mode": local.generation_mode},
        "          ",
    )
    if evidence is not None:
        text = _replace_block_values(
            text,
            "          encoding: null\n",
            "        request_timeout_seconds: 1200.0",
            {"evidence_path": evidence[0], "evidence_sha256": evidence[1]},
            "          ",
        )
    if reference_cap:
        text = _replace_block_values(
            text,
            "        reference_generation:\n",
            "      # R-245:",
            {"enabled": "true", "max_reference_images": str(reference_cap)},
            "          ",
        )
    text = _replace_block_values(
        text,
        "        extension_map: {}\n",
        "        max_concurrent_requests: 2\n",
        {"request_timeout_seconds": repr(local.generation_request_timeout_seconds)},
        "        ",
    )
    text = _replace_block_values(
        text, "\ngeneration_pipeline:\n", "\n  host_class:", {"enabled": "true"}, "  "
    )
    # Decision 1011: the enabled generation pipeline uses the roles below, each on the one backend
    # the base profile binds to its edit verifier (never a default, never a second provider).
    edit_binding = re.search(r"^  edit_verifier: (\S+)$", text, re.MULTILINE)
    if edit_binding is None or text.count("\nvlm_role_backends:\n") != 1:
        raise VastRemoteError("base profile binds no edit verifier backend to follow")
    missing = "".join(
        f"  {role}: {edit_binding.group(1)}\n"
        for role in GENERATION_PIPELINE_ROLES
        if f"\n  {role}: " not in text
    )
    text = text.replace("\nvlm_role_backends:\n", f"\nvlm_role_backends:\n{missing}", 1)
    name = f"vast_remote_{profile.result_label.removeprefix('vast-').replace('-', '_')}"
    marker = "\nprofile: external_sglang_qwen_image_2_1_example\n"
    if text.count(marker) != 1:
        raise VastRemoteError("base profile name line did not match exactly once")
    return _validate_retargeted_profile(text.replace(marker, f"\nprofile: {name}\n"))
