"""Helpers for the rented Vast.ai GPU host kit (R3-VAST-READY, user decision 218).

The module is stdlib-only at import time because ``scripts/vast/bootstrap.sh`` runs its
preflight before the project ``.venv`` exists. Anything that needs the project packages
(the artifact registry, settings, bootstrap functions) is imported inside the function that
uses it. Every deployment value (GPU identity, VRAM budget, headroom, VLM sizing, step
timings, input paths) comes from one validated host profile JSON (``configs/vast``); the
code holds only parsing, arithmetic and process-control logic.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

# protocol-bound: nvidia-smi CSV query and the unit conversion it reports in.
NVIDIA_SMI_QUERY = "index,name,memory.total,memory.used,driver_version,compute_cap"
MIB = 1024 * 1024
# protocol-bound: schema identifier of the host profile JSON files.
HOST_PROFILE_SCHEMA = "vast-host-v1"
STEP_PHASES = ("bootstrap", "plan", "serve")
STEP_OUTCOMES = ("passed", "failed", "not_run")

_DRIVER_PATTERN = re.compile(r"^\d+(\.\d+){1,2}$")
_CAPABILITY_PATTERN = re.compile(r"^\d+\.\d+$")
_STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]{1,47}$")
_PLACEHOLDER_PATTERN = re.compile(r"\{([a-z_]+)\}")


class VastHostError(ValueError):
    """A host profile, nvidia-smi sample, path or plan is invalid; the message is safe to log."""


# ---------------------------------------------------------------------------------------
# nvidia-smi parsing
# ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GpuInfo:
    """One GPU row from ``nvidia-smi --query-gpu`` in CSV mode without units."""

    index: int
    name: str
    memory_total_mib: int
    memory_used_mib: int
    driver_version: str
    compute_capability: str


def parse_nvidia_smi_csv(text: str) -> tuple[GpuInfo, ...]:
    """Parse ``--query-gpu=<NVIDIA_SMI_QUERY> --format=csv,noheader,nounits`` output.

    Anything that is not a complete numeric row (``[N/A]``, a missing column, a header) is
    refused, so a partial driver answer can never be read as a small or zero memory value.
    """

    rows: list[GpuInfo] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 6:
            raise VastHostError("nvidia-smi row must have six fields")
        index, name, total, used, driver, capability = parts
        if not (index.isdigit() and total.isdigit() and used.isdigit()):
            raise VastHostError("nvidia-smi row has a non-numeric index or memory field")
        if not name or not _DRIVER_PATTERN.fullmatch(driver):
            raise VastHostError("nvidia-smi row has an invalid name or driver version")
        if not _CAPABILITY_PATTERN.fullmatch(capability):
            raise VastHostError("nvidia-smi row has an invalid compute capability")
        rows.append(GpuInfo(int(index), name, int(total), int(used), driver, capability))
    if not rows:
        raise VastHostError("nvidia-smi reported no GPU")
    if [row.index for row in rows] != list(range(len(rows))):
        raise VastHostError("nvidia-smi GPU indexes are not contiguous from zero")
    return tuple(rows)


def version_key(version: str) -> tuple[int, ...]:
    """Return a numeric comparison key for a dotted driver or tool version."""

    if not _DRIVER_PATTERN.fullmatch(version) and not re.fullmatch(r"^\d+$", version):
        raise VastHostError("version is not a dotted number")
    return tuple(int(part) for part in version.split("."))


def driver_at_least(driver: str, minimum: str) -> bool:
    """Compare driver versions component-wise, padding the shorter one with zeros."""

    left, right = version_key(driver), version_key(minimum)
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) >= right + (0,) * (width - len(right))


# ---------------------------------------------------------------------------------------
# Path containment
# ---------------------------------------------------------------------------------------


def resolve_in_root(root: Path, relative: str) -> Path:
    """Resolve a project-relative path; absolute, parent-escaping and link-escaping paths fail."""

    if not relative or "\x00" in relative:
        raise VastHostError("path is empty or contains a NUL byte")
    normalized = relative.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or re.match(r"^[A-Za-z]:", normalized) or ".." in pure.parts:
        raise VastHostError("path must be relative to the project root without parent segments")
    resolved_root = root.resolve()
    candidate = (resolved_root / pure).resolve()
    if candidate != resolved_root and not candidate.is_relative_to(resolved_root):
        raise VastHostError("path resolves outside the project root")
    return candidate


# ---------------------------------------------------------------------------------------
# Host profile
# ---------------------------------------------------------------------------------------


def _mapping(
    raw: object, label: str, required: set[str], optional: set[str] | None = None
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise VastHostError(f"{label} must be an object")
    allowed = required | (optional or set())
    unknown = set(raw) - allowed
    missing = required - set(raw)
    if unknown or missing:
        raise VastHostError(
            f"{label} fields are invalid (missing {sorted(missing)}, unknown {sorted(unknown)})"
        )
    return dict(raw)


def _positive_int(value: object, label: str, *, maximum: int = 10**13) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= maximum:
        raise VastHostError(f"{label} must be a positive integer")
    return value


def _positive_float(value: object, label: str, *, maximum: float = 10**6) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0 < value <= maximum
    ):
        raise VastHostError(f"{label} must be a positive finite number")
    return float(value)


def _port(value: object, label: str) -> int:
    # protocol-bound: unprivileged TCP port range.
    if isinstance(value, bool) or not isinstance(value, int) or not 1024 <= value <= 65535:
        raise VastHostError(f"{label} must be an unprivileged TCP port (1024-65535)")
    return value


def _text(value: object, label: str, pattern: str | None = None) -> str:
    if not isinstance(value, str) or not value or len(value) > 512 or "\x00" in value:
        raise VastHostError(f"{label} must be a non-empty string")
    if pattern is not None and not re.fullmatch(pattern, value):
        raise VastHostError(f"{label} has an invalid format")
    return value


def _text_list(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise VastHostError(f"{label} must be a list")
    return tuple(_text(item, f"{label}[]") for item in value)


@dataclass(frozen=True, slots=True)
class GpuRequirement:
    """The accepted GPU: name fragment, compute capability, count and expected memory."""

    name_contains: str
    compute_capability: str
    cuda_architecture: str
    physical_vram_mib: int
    gpu_count: int


@dataclass(frozen=True, slots=True)
class VramPolicy:
    """VRAM budget (decimal bytes), reserved headroom and watcher timing."""

    budget_bytes: int
    headroom_mib: int
    idle_used_limit_mib: int
    watch_interval_seconds: float
    release_wait_seconds: float


@dataclass(frozen=True, slots=True)
class VlmArchitecture:
    """Layer geometry from the pinned model ``config.json`` (Qwen3.5 hybrid family)."""

    source: str
    full_attention_layers: int
    linear_attention_layers: int
    kv_heads: int
    head_dim: int
    linear_key_heads: int
    linear_key_head_dim: int
    linear_value_heads: int
    linear_value_head_dim: int
    conv_kernel: int


@dataclass(frozen=True, slots=True)
class VlmSizing:
    """Launch sizing of the managed llama.cpp server and the overhead estimates."""

    model_id: str
    context_size: int
    parallel_slots: int
    gpu_layers: int
    kv_bytes_per_element: int
    state_bytes_per_element: int
    compute_buffer_mib: int
    cuda_context_mib: int
    request_timeout_seconds: float
    startup_timeout_seconds: float
    architecture: VlmArchitecture


@dataclass(frozen=True, slots=True)
class ResidentService:
    """One service whose resident VRAM is estimated from artifact manifests and activations."""

    service_id: str
    manifests: tuple[str, ...]
    weights_bytes: int
    activation_mib: int
    basis: str


@dataclass(frozen=True, slots=True)
class StepSpec:
    """One ordered plan step; ``command`` placeholders are filled by :func:`format_command`."""

    step_id: str
    phase: str
    title: str
    minutes: float
    timeout_minutes: float
    gpu: bool
    heavy: str | None
    command: tuple[str, ...]
    requires_files: tuple[str, ...]
    requires_credentials: tuple[str, ...]
    depends_on: tuple[str, ...]
    blocking: bool
    fallback: str


SGLANG_PERFORMANCE_MODES = ("manual", "auto", "speed", "memory")


@dataclass(frozen=True, slots=True)
class RuntimeFlags:
    """Operator-chosen runtime memory behaviour (the cap itself is enforced by the watcher)."""

    sglang_performance_mode: str
    sglang_attention_backend: str
    sglang_model_id: str
    sglang_port: int
    vllm_pass_memory_utilization: bool
    vllm_port: int
    health_timeout_seconds: float
    probe_timeout_seconds: float
    probe_size: str
    probe_prompt: str


@dataclass(frozen=True, slots=True)
class HostProfile:
    """The validated host profile loaded from ``configs/vast/*.json``."""

    host_id: str
    gpu: GpuRequirement
    min_driver: str
    min_free_disk_gb: int
    min_ram_gb: int
    python_version: str
    required_tools: tuple[str, ...]
    optional_tools: tuple[str, ...]
    vram: VramPolicy
    vlm: VlmSizing
    resident_services: tuple[ResidentService, ...]
    runtime_flags: RuntimeFlags
    inputs: Mapping[str, str]
    prompts: Mapping[str, str]
    llama_build_jobs: int
    steps: tuple[StepSpec, ...]
    raw: Mapping[str, Any] = field(repr=False, default_factory=dict)


def _parse_architecture(raw: object) -> VlmArchitecture:
    data = _mapping(
        raw,
        "vlm.architecture",
        {
            "source",
            "full_attention_layers",
            "linear_attention_layers",
            "kv_heads",
            "head_dim",
            "linear_key_heads",
            "linear_key_head_dim",
            "linear_value_heads",
            "linear_value_head_dim",
            "conv_kernel",
        },
    )
    return VlmArchitecture(
        source=_text(data["source"], "vlm.architecture.source"),
        **{
            key: _positive_int(data[key], f"vlm.architecture.{key}", maximum=100_000)
            for key in (
                "full_attention_layers",
                "linear_attention_layers",
                "kv_heads",
                "head_dim",
                "linear_key_heads",
                "linear_key_head_dim",
                "linear_value_heads",
                "linear_value_head_dim",
                "conv_kernel",
            )
        },
    )


def _parse_step(raw: object, index: int) -> StepSpec:
    label = f"steps[{index}]"
    data = _mapping(
        raw,
        label,
        {
            "id",
            "phase",
            "title",
            "minutes",
            "timeout_minutes",
            "gpu",
            "heavy",
            "command",
            "requires_files",
            "requires_credentials",
            "depends_on",
            "blocking",
            "fallback",
        },
    )
    step_id = _text(data["id"], f"{label}.id", _STEP_ID_PATTERN.pattern)
    phase = _text(data["phase"], f"{label}.phase")
    if phase not in STEP_PHASES:
        raise VastHostError(f"{label}.phase is not one of {STEP_PHASES}")
    if not isinstance(data["gpu"], bool) or not isinstance(data["blocking"], bool):
        raise VastHostError(f"{label}.gpu and .blocking must be booleans")
    heavy = data["heavy"]
    if heavy is not None:
        heavy = _text(heavy, f"{label}.heavy", r"[a-z0-9_]+")
    command = _text_list(data["command"], f"{label}.command")
    if not command:
        raise VastHostError(f"{label}.command must not be empty")
    minutes = _positive_float(data["minutes"], f"{label}.minutes", maximum=1000)
    timeout = _positive_float(data["timeout_minutes"], f"{label}.timeout_minutes", maximum=1000)
    if timeout < minutes:
        raise VastHostError(f"{label}.timeout_minutes cannot be below the estimate")
    return StepSpec(
        step_id=step_id,
        phase=phase,
        title=_text(data["title"], f"{label}.title"),
        minutes=minutes,
        timeout_minutes=timeout,
        gpu=data["gpu"],
        heavy=heavy,
        command=command,
        requires_files=_text_list(data["requires_files"], f"{label}.requires_files"),
        requires_credentials=_text_list(
            data["requires_credentials"], f"{label}.requires_credentials"
        ),
        depends_on=_text_list(data["depends_on"], f"{label}.depends_on"),
        blocking=data["blocking"],
        fallback=_text(data["fallback"], f"{label}.fallback"),
    )


def parse_host_profile(raw: object) -> HostProfile:
    """Validate a decoded host profile; every unknown or missing key is refused."""

    top = _mapping(
        raw,
        "host profile",
        {
            "schema_version",
            "host_id",
            "gpu",
            "driver",
            "host",
            "vram",
            "vlm",
            "residency",
            "runtime_flags",
            "inputs",
            "prompts",
            "llama_build_jobs",
            "steps",
        },
        {"notes"},
    )
    if top["schema_version"] != HOST_PROFILE_SCHEMA:
        raise VastHostError("host profile schema_version is not supported")
    gpu = _mapping(
        top["gpu"],
        "gpu",
        {
            "name_contains",
            "compute_capability",
            "cuda_architecture",
            "physical_vram_mib",
            "gpu_count",
        },
    )
    driver = _mapping(top["driver"], "driver", {"min_version"})
    host = _mapping(
        top["host"],
        "host",
        {"min_free_disk_gb", "min_ram_gb", "python_version", "required_tools", "optional_tools"},
    )
    vram = _mapping(
        top["vram"],
        "vram",
        {
            "budget_bytes",
            "headroom_mib",
            "idle_used_limit_mib",
            "watch_interval_seconds",
            "release_wait_seconds",
        },
    )
    vlm = _mapping(
        top["vlm"],
        "vlm",
        {
            "model_id",
            "context_size",
            "parallel_slots",
            "gpu_layers",
            "kv_bytes_per_element",
            "state_bytes_per_element",
            "compute_buffer_mib",
            "cuda_context_mib",
            "request_timeout_seconds",
            "startup_timeout_seconds",
            "architecture",
        },
    )
    residency = _mapping(top["residency"], "residency", {"services"})
    flags = _mapping(
        top["runtime_flags"],
        "runtime_flags",
        {
            "sglang_performance_mode",
            "sglang_attention_backend",
            "sglang_model_id",
            "sglang_port",
            "vllm_pass_memory_utilization",
            "vllm_port",
            "health_timeout_seconds",
            "probe_timeout_seconds",
            "probe_size",
            "probe_prompt",
        },
    )
    capability = _text(gpu["compute_capability"], "gpu.compute_capability", r"\d+\.\d+")
    arch = _text(gpu["cuda_architecture"], "gpu.cuda_architecture", r"\d{2,3}")
    if arch != capability.replace(".", ""):
        raise VastHostError("gpu.cuda_architecture must equal the compute capability digits")
    min_driver = _text(driver["min_version"], "driver.min_version")
    version_key(min_driver)
    services: list[ResidentService] = []
    seen: set[str] = set()
    if not isinstance(residency["services"], list):
        raise VastHostError("residency.services must be a list")
    for index, item in enumerate(residency["services"]):
        data = _mapping(
            item,
            f"residency.services[{index}]",
            {"id", "manifests", "weights_bytes", "activation_mib", "basis"},
        )
        service_id = _text(data["id"], "residency.services[].id", r"[a-z0-9_-]+")
        if service_id in seen:
            raise VastHostError("residency service ids must be unique")
        seen.add(service_id)
        manifests = _text_list(data["manifests"], "residency.services[].manifests")
        weights = data["weights_bytes"]
        if isinstance(weights, bool) or not isinstance(weights, int) or weights < 0:
            raise VastHostError("residency.services[].weights_bytes must be a non-negative integer")
        if not manifests and weights == 0:
            raise VastHostError("a resident service needs manifests or explicit weight bytes")
        services.append(
            ResidentService(
                service_id,
                manifests,
                weights,
                _positive_int(data["activation_mib"], "residency.services[].activation_mib"),
                _text(data["basis"], "residency.services[].basis"),
            )
        )
    inputs = _mapping(
        top["inputs"], "inputs", set(top["inputs"]) if isinstance(top["inputs"], dict) else set()
    )
    prompts = _mapping(
        top["prompts"],
        "prompts",
        set(top["prompts"]) if isinstance(top["prompts"], dict) else set(),
    )
    steps_raw = top["steps"]
    if not isinstance(steps_raw, list) or not steps_raw:
        raise VastHostError("steps must be a non-empty list")
    steps = tuple(_parse_step(item, index) for index, item in enumerate(steps_raw))
    ids = [step.step_id for step in steps]
    if len(set(ids)) != len(ids):
        raise VastHostError("step ids must be unique")
    for position, step in enumerate(steps):
        for dependency in step.depends_on:
            if dependency not in ids[:position]:
                raise VastHostError("a step may only depend on an earlier step")
    sglang_mode = _text(flags["sglang_performance_mode"], "runtime_flags.sglang_performance_mode")
    if sglang_mode not in SGLANG_PERFORMANCE_MODES:
        raise VastHostError("runtime_flags.sglang_performance_mode is not a documented mode")
    if not isinstance(flags["vllm_pass_memory_utilization"], bool):
        raise VastHostError("runtime_flags.vllm_pass_memory_utilization must be a boolean")
    architecture = _parse_architecture(vlm["architecture"])
    profile = HostProfile(
        host_id=_text(top["host_id"], "host_id", r"[a-z0-9_-]+"),
        gpu=GpuRequirement(
            _text(gpu["name_contains"], "gpu.name_contains"),
            capability,
            arch,
            _positive_int(gpu["physical_vram_mib"], "gpu.physical_vram_mib", maximum=10**7),
            _positive_int(gpu["gpu_count"], "gpu.gpu_count", maximum=64),
        ),
        min_driver=min_driver,
        min_free_disk_gb=_positive_int(
            host["min_free_disk_gb"], "host.min_free_disk_gb", maximum=10**6
        ),
        min_ram_gb=_positive_int(host["min_ram_gb"], "host.min_ram_gb", maximum=10**6),
        python_version=_text(host["python_version"], "host.python_version", r"3\.\d+"),
        required_tools=_text_list(host["required_tools"], "host.required_tools"),
        optional_tools=_text_list(host["optional_tools"], "host.optional_tools"),
        vram=VramPolicy(
            _positive_int(vram["budget_bytes"], "vram.budget_bytes"),
            _positive_int(vram["headroom_mib"], "vram.headroom_mib", maximum=10**6),
            _positive_int(vram["idle_used_limit_mib"], "vram.idle_used_limit_mib", maximum=10**6),
            _positive_float(
                vram["watch_interval_seconds"], "vram.watch_interval_seconds", maximum=600
            ),
            _positive_float(
                vram["release_wait_seconds"], "vram.release_wait_seconds", maximum=3600
            ),
        ),
        vlm=VlmSizing(
            model_id=_text(vlm["model_id"], "vlm.model_id", r"[a-z0-9][a-z0-9._-]*"),
            context_size=_positive_int(vlm["context_size"], "vlm.context_size", maximum=10**7),
            parallel_slots=_positive_int(vlm["parallel_slots"], "vlm.parallel_slots", maximum=256),
            gpu_layers=_positive_int(vlm["gpu_layers"], "vlm.gpu_layers", maximum=1000),
            kv_bytes_per_element=_positive_int(
                vlm["kv_bytes_per_element"], "vlm.kv_bytes_per_element", maximum=8
            ),
            state_bytes_per_element=_positive_int(
                vlm["state_bytes_per_element"], "vlm.state_bytes_per_element", maximum=8
            ),
            compute_buffer_mib=_positive_int(
                vlm["compute_buffer_mib"], "vlm.compute_buffer_mib", maximum=10**6
            ),
            cuda_context_mib=_positive_int(
                vlm["cuda_context_mib"], "vlm.cuda_context_mib", maximum=10**6
            ),
            request_timeout_seconds=_positive_float(
                vlm["request_timeout_seconds"], "vlm.request_timeout_seconds", maximum=600
            ),
            startup_timeout_seconds=_positive_float(
                vlm["startup_timeout_seconds"], "vlm.startup_timeout_seconds", maximum=600
            ),
            architecture=architecture,
        ),
        resident_services=tuple(services),
        runtime_flags=RuntimeFlags(
            sglang_mode,
            _text(
                flags["sglang_attention_backend"],
                "runtime_flags.sglang_attention_backend",
                r"[a-z0-9_]+",
            ),
            _text(flags["sglang_model_id"], "runtime_flags.sglang_model_id", r"[A-Za-z0-9._-]+"),
            _port(flags["sglang_port"], "runtime_flags.sglang_port"),
            flags["vllm_pass_memory_utilization"],
            _port(flags["vllm_port"], "runtime_flags.vllm_port"),
            _positive_float(
                flags["health_timeout_seconds"],
                "runtime_flags.health_timeout_seconds",
                maximum=7200,
            ),
            _positive_float(
                flags["probe_timeout_seconds"], "runtime_flags.probe_timeout_seconds", maximum=7200
            ),
            _text(flags["probe_size"], "runtime_flags.probe_size", r"\d{2,5}x\d{2,5}"),
            _text(flags["probe_prompt"], "runtime_flags.probe_prompt"),
        ),
        inputs={key: _text(value, f"inputs.{key}") for key, value in inputs.items()},
        prompts={key: _text(value, f"prompts.{key}") for key, value in prompts.items()},
        llama_build_jobs=_positive_int(top["llama_build_jobs"], "llama_build_jobs", maximum=256),
        steps=steps,
        raw=dict(top),
    )
    for relative in profile.inputs.values():
        _check_relative(relative)
    return profile


def _check_relative(relative: str) -> None:
    resolve_in_root(Path("."), relative)


def load_host_profile(path: Path) -> HostProfile:
    """Load and validate one host profile JSON file."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise VastHostError("host profile could not be read as JSON") from error
    return parse_host_profile(raw)


# ---------------------------------------------------------------------------------------
# VRAM arithmetic
# ---------------------------------------------------------------------------------------


def effective_cap_bytes(budget_bytes: int, physical_mib: int, headroom_mib: int) -> int:
    """The hard cap: the configured budget, never above the physical card minus headroom."""

    physical_limit = (physical_mib - headroom_mib) * MIB
    if physical_limit <= 0:
        raise VastHostError("headroom leaves no usable VRAM")
    return min(budget_bytes, physical_limit)


def estimate_vlm_vram(vlm: VlmSizing, weights_bytes: int, projector_bytes: int) -> dict[str, int]:
    """Estimate the llama.cpp footprint in bytes: weights, projector, KV, recurrent state, buffers.

    KV covers only full-attention layers (``ctx_size`` is the total across slots in
    llama-server). The Gated-DeltaNet layers keep a fixed per-slot state: the convolution
    window over key/key/value channels plus the key x value matrix per value head.
    """

    arch = vlm.architecture
    kv = (
        vlm.context_size
        * arch.full_attention_layers
        * 2
        * arch.kv_heads
        * arch.head_dim
        * vlm.kv_bytes_per_element
    )
    conv_channels = (
        2 * arch.linear_key_heads * arch.linear_key_head_dim
        + arch.linear_value_heads * arch.linear_value_head_dim
    )
    per_layer_state = (
        (arch.conv_kernel - 1) * conv_channels
        + arch.linear_value_heads * arch.linear_key_head_dim * arch.linear_value_head_dim
    ) * vlm.state_bytes_per_element
    recurrent = vlm.parallel_slots * arch.linear_attention_layers * per_layer_state
    components = {
        "weights": weights_bytes,
        "projector": projector_bytes,
        "kv_cache": kv,
        "recurrent_state": recurrent,
        "compute_buffers": vlm.compute_buffer_mib * MIB,
        "cuda_context": vlm.cuda_context_mib * MIB,
    }
    components["total"] = sum(components.values())
    return components


def _manifest_bytes(root: Path, relative: str) -> int:
    try:
        data = json.loads(resolve_in_root(root, relative).read_text(encoding="utf-8"))
        files = data["files"]
        return sum(int(item["size_bytes"]) for item in files)
    except (OSError, UnicodeError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise VastHostError("a residency manifest could not be read") from error


def plan_residency(
    profile: HostProfile,
    root: Path,
    *,
    physical_mib: int,
    weights_bytes: int,
    projector_bytes: int,
) -> dict[str, Any]:
    """Compute the cap, the VLM estimate and which services may stay resident beside it."""

    cap = effective_cap_bytes(profile.vram.budget_bytes, physical_mib, profile.vram.headroom_mib)
    vlm = estimate_vlm_vram(profile.vlm, weights_bytes, projector_bytes)
    services: list[dict[str, Any]] = []
    for service in profile.resident_services:
        weights = service.weights_bytes or sum(
            _manifest_bytes(root, relative) for relative in service.manifests
        )
        total = weights + service.activation_mib * MIB
        services.append(
            {
                "id": service.service_id,
                "weights_bytes": weights,
                "activation_bytes": service.activation_mib * MIB,
                "total_bytes": total,
                "alone_fits": total <= cap,
                "with_vlm_fits": total + vlm["total"] <= cap,
                "basis": service.basis,
            }
        )
    return {
        "host_id": profile.host_id,
        "physical_mib": physical_mib,
        "budget_bytes": profile.vram.budget_bytes,
        "headroom_mib": profile.vram.headroom_mib,
        "cap_bytes": cap,
        "cap_source": "budget" if cap == profile.vram.budget_bytes else "physical_minus_headroom",
        "vlm": vlm,
        "vlm_fits": vlm["total"] <= cap,
        "services": services,
    }


def runtime_memory_settings(profile: HostProfile, physical_mib: int) -> dict[str, float]:
    """Derive the per-runtime memory fractions from the effective cap.

    vLLM's ``--gpu-memory-utilization`` bounds the whole instance, so it is the cap fraction
    rounded down. SGLang Diffusion documents no memory-fraction flag (only offload and
    performance modes), so its cap is enforced by the watcher, not by a flag.
    """

    cap = effective_cap_bytes(profile.vram.budget_bytes, physical_mib, profile.vram.headroom_mib)
    fraction = cap / (physical_mib * MIB)
    vllm = math.floor(fraction * 100) / 100
    if vllm <= 0:
        raise VastHostError("the VRAM cap leaves no usable memory fraction")
    return {"cap_fraction": fraction, "vllm_gpu_memory_utilization": vllm}


# ---------------------------------------------------------------------------------------
# Environment probes and preflight
# ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One preflight line: ``status`` is ``pass``, ``warn`` or ``fail``."""

    name: str
    status: str
    detail: str


CommandRunner = Callable[[Sequence[str]], tuple[int, str]]


def default_runner(argv: Sequence[str]) -> tuple[int, str]:
    """Run one fixed argument vector with a bounded time limit and return (code, stdout)."""

    try:
        completed = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return completed.returncode, completed.stdout


def query_gpus(runner: CommandRunner = default_runner) -> tuple[GpuInfo, ...]:
    """Read every GPU through nvidia-smi; a failing tool is an error, never an empty list."""

    code, output = runner(
        ["nvidia-smi", f"--query-gpu={NVIDIA_SMI_QUERY}", "--format=csv,noheader,nounits"]
    )
    if code != 0:
        raise VastHostError("nvidia-smi is unavailable or failed")
    return parse_nvidia_smi_csv(output)


def meminfo_total_bytes(text: str) -> int | None:
    """Parse ``MemTotal`` (kB) from /proc/meminfo text."""

    match = re.search(r"^MemTotal:\s+(\d+)\s+kB\s*$", text, re.MULTILINE)
    return int(match.group(1)) * 1024 if match else None


@dataclass(slots=True)
class Probes:
    """Injectable host probes so the preflight is testable without a GPU host."""

    runner: CommandRunner = default_runner
    which: Callable[[str], str | None] = shutil.which
    disk_free_bytes: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free
    mem_total_bytes: Callable[[], int | None] = lambda: _read_meminfo()
    platform: str = sys.platform
    python_version: tuple[int, int] = (sys.version_info.major, sys.version_info.minor)


def _read_meminfo() -> int | None:
    try:
        return meminfo_total_bytes(Path("/proc/meminfo").read_text(encoding="utf-8"))
    except OSError:
        return None


def run_preflight(
    profile: HostProfile,
    root: Path,
    probes: Probes,
    *,
    gpus: tuple[GpuInfo, ...] | None = None,
) -> list[CheckResult]:
    """Check GPU identity, driver, VRAM cap, idle memory, disk, RAM and build tools.

    Weight bytes for the VRAM-fit line are read lazily from the artifact registry; when the
    project package is not importable yet (first bootstrap step) that line is a warning.
    """

    results: list[CheckResult] = []

    def add(name: str, ok: bool, detail: str, *, warn: bool = False) -> None:
        results.append(CheckResult(name, "pass" if ok else ("warn" if warn else "fail"), detail))

    add("platform", probes.platform.startswith("linux"), f"platform={probes.platform}")
    try:
        found = gpus if gpus is not None else query_gpus(probes.runner)
    except VastHostError as error:
        add("gpu_query", False, str(error))
        found = ()
    if found:
        add(
            "gpu_count",
            len(found) == profile.gpu.gpu_count,
            f"found={len(found)} expected={profile.gpu.gpu_count}",
        )
        first = found[0]
        add(
            "gpu_name",
            profile.gpu.name_contains.casefold() in first.name.casefold(),
            f"name={first.name} expected_fragment={profile.gpu.name_contains}",
        )
        add(
            "compute_capability",
            first.compute_capability == profile.gpu.compute_capability,
            f"found={first.compute_capability} expected={profile.gpu.compute_capability}",
        )
        add(
            "driver",
            driver_at_least(first.driver_version, profile.min_driver),
            f"found={first.driver_version} minimum={profile.min_driver}",
        )
        # A card reporting clearly less memory than the profile expects (shared or MIG slice)
        # cannot honour the budget even when the name matches.
        add(
            "physical_vram",
            first.memory_total_mib >= int(profile.gpu.physical_vram_mib * 0.98),
            f"found_mib={first.memory_total_mib} expected_mib={profile.gpu.physical_vram_mib}",
        )
        try:
            cap = effective_cap_bytes(
                profile.vram.budget_bytes, first.memory_total_mib, profile.vram.headroom_mib
            )
            add(
                "vram_cap",
                cap >= profile.vram.budget_bytes,
                f"cap_bytes={cap} budget_bytes={profile.vram.budget_bytes}",
                warn=True,
            )
        except VastHostError as error:
            add("vram_cap", False, str(error))
        add(
            "gpu_idle",
            first.memory_used_mib <= profile.vram.idle_used_limit_mib,
            f"used_mib={first.memory_used_mib} limit_mib={profile.vram.idle_used_limit_mib}",
        )
    add(
        "python",
        probes.python_version >= (3, 10),
        f"preflight python={probes.python_version[0]}.{probes.python_version[1]}",
    )
    free = probes.disk_free_bytes(root)
    add(
        "disk",
        free >= profile.min_free_disk_gb * 10**9,
        f"free_gb={free // 10**9} required_gb={profile.min_free_disk_gb}",
    )
    memory = probes.mem_total_bytes()
    if memory is None:
        add("ram", False, "MemTotal is unavailable", warn=True)
    else:
        add(
            "ram",
            memory >= profile.min_ram_gb * 10**9,
            f"total_gb={memory // 10**9} required_gb={profile.min_ram_gb}",
        )
    for tool in profile.required_tools:
        path = probes.which(tool)
        add(f"tool_{tool}", path is not None, "found" if path else "missing")
    for tool in profile.optional_tools:
        path = probes.which(tool)
        add(f"tool_{tool}", path is not None, "found" if path else "missing (optional)", warn=True)
    try:
        weights, projector = registry_weight_bytes(profile.vlm.model_id)
    except VastHostError as error:
        add("vlm_vram_fit", False, str(error), warn=True)
    else:
        physical = found[0].memory_total_mib if found else profile.gpu.physical_vram_mib
        plan = (
            plan_residency(
                profile,
                root,
                physical_mib=physical,
                weights_bytes=weights,
                projector_bytes=projector,
            )
            if _residency_readable(profile, root)
            else None
        )
        if plan is None:
            estimate = estimate_vlm_vram(profile.vlm, weights, projector)["total"]
            cap = effective_cap_bytes(
                profile.vram.budget_bytes, physical, profile.vram.headroom_mib
            )
            add("vlm_vram_fit", estimate <= cap, f"estimate_bytes={estimate} cap_bytes={cap}")
        else:
            add(
                "vlm_vram_fit",
                bool(plan["vlm_fits"]),
                f"estimate_bytes={plan['vlm']['total']} cap_bytes={plan['cap_bytes']}",
            )
    return results


def _residency_readable(profile: HostProfile, root: Path) -> bool:
    return all(
        resolve_in_root(root, relative).is_file()
        for service in profile.resident_services
        if not service.weights_bytes
        for relative in service.manifests
    )


def registry_weight_bytes(model_id: str) -> tuple[int, int]:
    """Return (model bytes, projector bytes) of one registered VLM identity."""

    try:
        from image_correction.model_artifacts import (
            ArtifactManifestError,
            approved_vlm_gguf_identity,
        )
    except ImportError as error:
        raise VastHostError(
            "project package is not importable yet; VRAM fit not checked"
        ) from error
    try:
        identity = approved_vlm_gguf_identity(model_id)
    except ArtifactManifestError as error:
        raise VastHostError("VLM model id is not a registered identity") from error
    return identity.model_size_bytes, identity.projector_size_bytes


def preflight_ok(results: Sequence[CheckResult]) -> bool:
    """A preflight passes when no line failed (warnings are allowed)."""

    return all(item.status != "fail" for item in results)


# ---------------------------------------------------------------------------------------
# Vast profile generation (the existing derived-profile mechanism: configs/evaluation/*.local.yaml)
# ---------------------------------------------------------------------------------------


def _replace_block_values(
    text: str, start: str, end: str, values: Mapping[str, str], indent: str
) -> str:
    """Replace ``key: value`` lines of one top-level block, asserting each key matches once."""

    begin = text.index(start)
    stop = text.index(end, begin + len(start))
    block = text[begin:stop]
    for key, value in values.items():
        pattern = re.compile(rf"^{re.escape(indent)}{re.escape(key)}: .*$", re.MULTILINE)
        matches = list(pattern.finditer(block))
        if len(matches) != 1:
            raise VastHostError(f"base profile key {key} matched {len(matches)} times")
        only = matches[0]
        block = block[: only.start()] + f"{indent}{key}: {value}" + block[only.end() :]
    return text[:begin] + block + text[stop:]


def render_vast_profile(
    base_text: str, profile: HostProfile, *, model_id: str | None = None
) -> str:
    """Derive the Vast runtime profile from ``dev.yaml`` text and the host profile.

    Only the VLM identity block, the Linux runtime, the sizing and timeouts change; every
    other setting of ``dev.yaml`` is kept byte for byte. A drifted base profile (a key that no
    longer matches exactly once) raises instead of producing a partial profile.
    """

    from image_correction.model_artifacts import (
        approved_vlm_gguf_identity,
    )

    if "\r\n" in base_text:
        raise VastHostError("base profile must use LF line endings")
    chosen = model_id or profile.vlm.model_id
    try:
        identity = approved_vlm_gguf_identity(chosen)
    except ValueError as error:
        raise VastHostError("VLM model id is not a registered identity") from error
    vlm = profile.vlm
    llama_dir = "./models/llama.cpp/linux-x86_64-cuda-b10883"
    model_dir = f"./models/{identity.model_id}"
    vision_values = {
        "model_alias": identity.model_id,
        "quantization_variant": identity.quantization,
        "artifact_repository": identity.repository,
        "artifact_revision": identity.revision,
        "gguf_filename": identity.model_filename,
        "gguf_sha256": identity.model_sha256,
        "mmproj_filename": identity.projector_filename,
        "mmproj_sha256": identity.projector_sha256,
        "artifact_manifest_path": f"{model_dir}/.artifact-manifest.json",
        "gguf_model_path": f"{model_dir}/{identity.model_filename}",
        "mmproj_path": f"{model_dir}/{identity.projector_filename}",
        "runtime_os": "linux",
        "runtime_distribution": "source_build",
        "runtime_artifact_manifest_path": f"{llama_dir}/.artifact-manifest.json",
        "runtime_executable_path": f"{llama_dir}/llama-server",
        "context_size": str(vlm.context_size),
        "request_timeout_seconds": repr(vlm.request_timeout_seconds),
        "startup_timeout_seconds": repr(vlm.startup_timeout_seconds),
        "server_parallel_slots": str(vlm.parallel_slots),
        "server_gpu_layers": str(vlm.gpu_layers),
    }
    text = _replace_block_values(base_text, "\nvision:\n", "\nsegmentation:\n", vision_values, "  ")
    descriptor_values = {
        "family": identity.family,
        "variant": identity.variant,
        "quantization": identity.quantization,
        "model_id": identity.model_id,
        "artifact_repository": identity.repository,
        "artifact_revision": identity.revision,
    }
    text = _replace_block_values(
        text, "\nvlm:\n  providers:\n", "\n  roles:\n", descriptor_values, "      "
    )
    hashes_values = {
        "checkpoint": identity.model_sha256,
        "projector": identity.projector_sha256,
    }
    text = _replace_block_values(
        text, "      artifact_hashes:\n", "      runtime: llama_cpp\n", hashes_values, "        "
    )
    profile_name = f"dev_vast_{profile.host_id.replace('-', '_')}"
    if text.count("\nprofile: dev_gemini_8gb\n") != 1:
        raise VastHostError("base profile name line did not match exactly once")
    return text.replace("\nprofile: dev_gemini_8gb\n", f"\nprofile: {profile_name}\n")


# ---------------------------------------------------------------------------------------
# Process control, watcher and step runner
# ---------------------------------------------------------------------------------------


def terminate_process_group(process: subprocess.Popen[bytes], *, grace_seconds: float) -> None:
    """Stop a child and its group: SIGTERM, wait, then SIGKILL (Windows falls back to kill)."""

    if process.poll() is not None:
        return
    if sys.platform == "win32":  # pragma: no cover - exercised only on non-POSIX hosts
        process.terminate()
        try:
            process.wait(timeout=grace_seconds)
            return
        except subprocess.TimeoutExpired:
            process.kill()
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=grace_seconds)
            return
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=grace_seconds)


class VramWatcher(threading.Thread):
    """Sample GPU memory and stop the owned process group when the hard cap is exceeded."""

    def __init__(
        self,
        *,
        cap_bytes: int,
        interval_seconds: float,
        sample: Callable[[], int],
        on_overrun: Callable[[int], None],
    ) -> None:
        super().__init__(daemon=True, name="vram-watcher")
        self._cap_mib = cap_bytes / MIB
        self._interval = interval_seconds
        self._sample = sample
        self._on_overrun = on_overrun
        self._stop_event = threading.Event()
        self.peak_mib = 0
        self.overrun_mib: int | None = None
        self.sample_errors = 0

    def run(self) -> None:
        while not self._stop_event.wait(self._interval):
            try:
                used = self._sample()
            except VastHostError:
                self.sample_errors += 1
                continue
            self.peak_mib = max(self.peak_mib, used)
            if used > self._cap_mib and self.overrun_mib is None:
                self.overrun_mib = used
                self._on_overrun(used)
                return

    def stop(self) -> None:
        self._stop_event.set()


def wait_gpu_free(
    profile: HostProfile, runner: CommandRunner, *, sleep: Callable[[float], None] = time.sleep
) -> tuple[bool, int]:
    """Wait until every GPU is back under the idle limit; return (released, last used MiB)."""

    deadline = time.monotonic() + profile.vram.release_wait_seconds
    used = 0
    while True:
        used = max(gpu.memory_used_mib for gpu in query_gpus(runner))
        if used <= profile.vram.idle_used_limit_mib:
            return True, used
        if time.monotonic() >= deadline:
            return False, used
        sleep(min(2.0, profile.vram.watch_interval_seconds))


def format_command(command: Sequence[str], context: Mapping[str, str]) -> list[str]:
    """Fill ``{placeholder}`` tokens; an unknown placeholder is an error, never left in place."""

    result: list[str] = []
    for token in command:

        def substitute(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in context:
                raise VastHostError(f"unknown command placeholder {name}")
            return context[name]

        result.append(_PLACEHOLDER_PATTERN.sub(substitute, token))
    return result


@dataclass(slots=True)
class StepResult:
    """Outcome of one step; ``reason`` explains every ``failed`` and ``not_run``."""

    step_id: str
    outcome: str
    reason: str
    started_at: str | None = None
    elapsed_seconds: float = 0.0
    peak_vram_mib: int | None = None
    log: str | None = None


def select_steps(
    profile: HostProfile, *, phase: str | None, only: Sequence[str]
) -> tuple[StepSpec, ...]:
    """Return the ordered steps for one phase or an explicit id list."""

    known = {step.step_id for step in profile.steps}
    unknown = set(only) - known
    if unknown:
        raise VastHostError(f"unknown step ids {sorted(unknown)}")
    if phase is not None and phase not in STEP_PHASES:
        raise VastHostError("unknown phase")
    return tuple(
        step
        for step in profile.steps
        if (phase is None or step.phase == phase) and (not only or step.step_id in only)
    )


def schedule_table(steps: Sequence[StepSpec]) -> list[dict[str, Any]]:
    """Minute-by-minute schedule: cumulative start and end of every step's estimate."""

    clock = 0.0
    rows: list[dict[str, Any]] = []
    for step in steps:
        rows.append(
            {
                "id": step.step_id,
                "phase": step.phase,
                "start_minute": round(clock, 1),
                "end_minute": round(clock + step.minutes, 1),
                "title": step.title,
                "gpu": step.gpu,
                "fallback": step.fallback,
            }
        )
        clock += step.minutes
    return rows


def run_plan(
    profile: HostProfile,
    root: Path,
    run_dir: Path,
    *,
    steps: Sequence[StepSpec],
    context: Mapping[str, str],
    physical_mib: int,
    dry_run: bool,
    runner: CommandRunner = default_runner,
    popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
) -> list[StepResult]:
    """Run steps in order; a missing input, credential or dependency becomes ``not_run``.

    A blocking step that fails or a heavy runtime that does not release VRAM stops every later
    GPU step (``not_run: previous_runtime_not_released``): there is no debugging on the host.
    """

    cap = effective_cap_bytes(profile.vram.budget_bytes, physical_mib, profile.vram.headroom_mib)
    results: list[StepResult] = []
    outcome_by_id: dict[str, str] = {}
    gpu_blocked: str | None = None

    def record(step_id: str, outcome: str, reason: str, **extra: Any) -> None:
        results.append(StepResult(step_id, outcome, reason, **extra))
        outcome_by_id[step_id] = outcome

    for step in steps:
        finish = partial(record, step.step_id)
        failed_dependency = next(
            (dep for dep in step.depends_on if outcome_by_id.get(dep, "not_run") != "passed"), None
        )
        if failed_dependency is not None:
            finish("not_run", f"dependency_{failed_dependency}_not_passed")
            continue
        if step.gpu and gpu_blocked is not None:
            finish("not_run", gpu_blocked)
            continue
        try:
            argv = format_command(step.command, context)
            missing = [
                relative
                for relative in (*step.requires_files, *step.requires_credentials)
                if not resolve_in_root(root, format_command([relative], context)[0]).exists()
            ]
        except VastHostError as error:
            finish("failed", f"invalid_step_definition:{error}")
            continue
        if dry_run:
            note = f" [missing_input:{','.join(sorted(missing))}]" if missing else ""
            finish("not_run", "dry_run:" + " ".join(argv) + note)
            # A dry run lists every later step's command too instead of cascading dependency skips.
            outcome_by_id[step.step_id] = "passed"
            continue
        if missing:
            finish("not_run", "missing_input:" + ",".join(sorted(missing)))
            continue
        log_path = run_dir / f"{step.step_id}.log"
        started = datetime.now(UTC).isoformat()
        begin = time.monotonic()
        overrun: list[int] = []
        process: subprocess.Popen[bytes] | None = None
        watcher: VramWatcher | None = None
        with log_path.open("wb") as log:
            try:
                process = popen(
                    argv,
                    cwd=root,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError:
                finish("failed", "start_failed", started_at=started, log=log_path.name)
                continue
            if step.gpu:

                def on_overrun(
                    used: int,
                    owned: subprocess.Popen[bytes] = process,
                    hits: list[int] = overrun,
                ) -> None:
                    hits.append(used)
                    terminate_process_group(owned, grace_seconds=10.0)

                watcher = VramWatcher(
                    cap_bytes=cap,
                    interval_seconds=profile.vram.watch_interval_seconds,
                    sample=lambda: max(g.memory_used_mib for g in query_gpus(runner)),
                    on_overrun=on_overrun,
                )
                watcher.start()
            try:
                code = process.wait(timeout=step.timeout_minutes * 60)
                timed_out = False
            except subprocess.TimeoutExpired:
                terminate_process_group(process, grace_seconds=10.0)
                code, timed_out = -1, True
            finally:
                if watcher is not None:
                    watcher.stop()
                    watcher.join(timeout=5.0)
        elapsed = time.monotonic() - begin
        peak = watcher.peak_mib if watcher is not None else None
        if overrun or (watcher is not None and watcher.overrun_mib is not None):
            finish(
                "failed",
                f"vram_cap_exceeded_mib={overrun[0] if overrun else watcher.overrun_mib}"
                if watcher
                else "vram_cap_exceeded",
                started_at=started,
                elapsed_seconds=elapsed,
                peak_vram_mib=peak,
                log=log_path.name,
            )
        elif timed_out:
            finish(
                "failed",
                "timeout",
                started_at=started,
                elapsed_seconds=elapsed,
                peak_vram_mib=peak,
                log=log_path.name,
            )
        elif code != 0:
            finish(
                "failed",
                f"exit_code_{code}",
                started_at=started,
                elapsed_seconds=elapsed,
                peak_vram_mib=peak,
                log=log_path.name,
            )
        else:
            finish(
                "passed",
                "ok",
                started_at=started,
                elapsed_seconds=elapsed,
                peak_vram_mib=peak,
                log=log_path.name,
            )
        if step.gpu and step.heavy is not None:
            released, used = wait_gpu_free(profile, runner)
            if not released:
                gpu_blocked = f"previous_runtime_not_released_{used}_mib_after_{step.step_id}"
        if results[-1].outcome == "failed" and step.blocking:
            gpu_blocked = gpu_blocked or f"blocking_step_{step.step_id}_failed"
    return results


# ---------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------


def _print_json(value: object) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def _gpus_for_cli(args: argparse.Namespace) -> tuple[GpuInfo, ...] | None:
    sample = getattr(args, "gpu_csv_file", None)
    if sample is None:
        return None
    try:
        return parse_nvidia_smi_csv(Path(sample).read_text(encoding="utf-8"))
    except OSError as error:
        raise VastHostError("gpu csv sample could not be read") from error


def _physical_mib(profile: HostProfile, args: argparse.Namespace) -> int:
    gpus = _gpus_for_cli(args)
    if gpus is not None:
        return gpus[0].memory_total_mib
    explicit = getattr(args, "physical_mib", None)
    if explicit is not None:
        return int(explicit)
    try:
        return query_gpus()[0].memory_total_mib
    except VastHostError:
        return profile.gpu.physical_vram_mib


def _cmd_preflight(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    probes = Probes()
    results = run_preflight(profile, Path(args.project_root), probes, gpus=_gpus_for_cli(args))
    for item in results:
        print(f"{item.status.upper():4} {item.name}: {item.detail}")
    ok = preflight_ok(results)
    print("preflight:", "ok" if ok else "FAILED")
    return 0 if ok else 2


def _cmd_vram_plan(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    weights, projector = registry_weight_bytes(profile.vlm.model_id)
    physical = _physical_mib(profile, args)
    plan = plan_residency(
        profile,
        Path(args.project_root),
        physical_mib=physical,
        weights_bytes=weights,
        projector_bytes=projector,
    )
    plan["runtime_memory"] = runtime_memory_settings(profile, physical)
    _print_json(plan)
    return 0 if plan["vlm_fits"] else 2


def _cmd_profile(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    root = Path(args.project_root)
    base = resolve_in_root(root, args.base_config)
    output = resolve_in_root(root, args.output)
    if output.parent.name != "evaluation" or not output.name.endswith(".local.yaml"):
        raise VastHostError("generated profile must be configs/evaluation/*.local.yaml")
    weights, projector = registry_weight_bytes(profile.vlm.model_id)
    physical = _physical_mib(profile, args)
    plan = plan_residency(
        profile, root, physical_mib=physical, weights_bytes=weights, projector_bytes=projector
    )
    if not plan["vlm_fits"]:
        raise VastHostError("the VLM estimate exceeds the VRAM cap; refusing to write a profile")
    text = render_vast_profile(base.read_text(encoding="utf-8"), profile)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print(f"wrote {args.output}")
    return 0


def _cmd_steps(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    steps = select_steps(profile, phase=args.phase, only=args.only or ())
    rows = schedule_table(steps)
    if args.format == "json":
        _print_json({"total_minutes": sum(step.minutes for step in steps), "steps": rows})
        return 0
    for row in rows:
        print(
            f"t+{row['start_minute']:>6}..{row['end_minute']:>6} min  {row['phase']:9} "
            f"{row['id']:30} {row['title']}  [fallback: {row['fallback']}]"
        )
    print(f"total estimate: {sum(step.minutes for step in steps):.0f} min")
    return 0


def _plan_context(
    profile: HostProfile, root: Path, run_dir: Path, args: argparse.Namespace
) -> dict[str, str]:
    python = Path(args.python) if args.python else root / ".venv" / "bin" / "python"
    context = {
        "python": str(python),
        "root": str(root),
        "run_dir": str(run_dir.relative_to(root).as_posix()),
        "config": args.config,
        "host_profile": args.host_profile,
        "build_jobs": str(profile.llama_build_jobs),
        "cuda_architecture": profile.gpu.cuda_architecture,
    }
    context.update(profile.inputs)
    context.update(profile.prompts)
    return context


def _cmd_run_plan(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    root = Path(args.project_root).resolve()
    stamp = args.run_id or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    run_dir = resolve_in_root(root, f"runs/vast/{stamp}")
    steps = select_steps(profile, phase=args.phase, only=args.only or ())
    if not args.dry_run:
        run_dir.mkdir(parents=True, exist_ok=False)
    physical = _physical_mib(profile, args)
    results = run_plan(
        profile,
        root,
        run_dir,
        steps=steps,
        context=_plan_context(profile, root, run_dir, args),
        physical_mib=physical,
        dry_run=bool(args.dry_run),
    )
    report = {
        "schema_version": "vast-plan-report-v1",
        "host_id": profile.host_id,
        "dry_run": bool(args.dry_run),
        "results": [{key: getattr(item, key) for key in item.__slots__} for item in results],
    }
    for item in results:
        print(f"{item.outcome.upper():8} {item.step_id}: {item.reason}")
    if not args.dry_run:
        with (run_dir / "plan-report.json").open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0 if all(item.outcome != "failed" for item in results) else 3


def _cmd_gpu_free(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    released, used = wait_gpu_free(profile, default_runner)
    print(f"gpu_used_mib={used} released={str(released).lower()}")
    return 0 if released else 3


def _cmd_watch(args: argparse.Namespace) -> int:
    """Watch one pid's process group until it exits; kill it when the cap is exceeded."""

    profile = load_host_profile(Path(args.host_profile))
    physical = _physical_mib(profile, args)
    cap = effective_cap_bytes(profile.vram.budget_bytes, physical, profile.vram.headroom_mib)
    pid = int(args.pid)
    killed: list[int] = []

    def on_overrun(used: int) -> None:
        killed.append(used)
        killpg = getattr(os, "killpg", None)
        if killpg is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                killpg(pid, signal.SIGTERM)

    watcher = VramWatcher(
        cap_bytes=cap,
        interval_seconds=profile.vram.watch_interval_seconds,
        sample=lambda: max(g.memory_used_mib for g in query_gpus()),
        on_overrun=on_overrun,
    )
    watcher.start()
    try:
        while _pid_alive(pid) and not killed:
            time.sleep(profile.vram.watch_interval_seconds)
    finally:
        watcher.stop()
        watcher.join(timeout=5.0)
    print(
        json.dumps(
            {"peak_mib": watcher.peak_mib, "overrun_mib": watcher.overrun_mib, "cap_bytes": cap}
        )
    )
    return 3 if killed else 0


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _cmd_acquire_flux(args: argparse.Namespace) -> int:
    """Acquire the FLUX.2 Klein component bundle named by one local route of a profile."""

    from image_correction.cli import _require_hf_token_path
    from image_correction.config import load_runtime_settings
    from image_correction.flux2_artifacts import bootstrap_flux2_artifact_bundle
    from image_correction.secrets import SecretLoader

    resolved = load_runtime_settings(args.config, args.project_root)
    local = resolved.settings.editor.local_for_route(args.route_id)
    if local is None or local.backend != "flux2_klein_native_mask":
        raise VastHostError("route is not a managed FLUX.2 Klein route")
    setup = resolved.settings.require_model_setup()
    if not (setup.download_missing and setup.allow_network):
        raise VastHostError("selected config does not authorize artifact download")
    _require_hf_token_path(setup, bool(args.use_hf_token))
    assert (
        local.model_snapshot_path and local.transformer_gguf_path and local.text_encoder_gguf_path
    )
    bootstrap_flux2_artifact_bundle(
        resolved.project_paths,
        allow_download=True,
        component_snapshot_path=local.model_snapshot_path,
        transformer_gguf_path=local.transformer_gguf_path,
        text_encoder_gguf_path=local.text_encoder_gguf_path,
        use_hf_token=bool(args.use_hf_token),
        hf_token_path=(setup.hf_token_file if args.use_hf_token else None),
        secret_loader=SecretLoader(resolved.project_paths) if args.use_hf_token else None,
        stale_lock_seconds=setup.bootstrap_stale_lock_seconds,
        lock_timeout_seconds=setup.bootstrap_lock_timeout_seconds,
    )
    print(json.dumps({"status": "ok", "route": args.route_id}))
    return 0


def _cmd_get(args: argparse.Namespace) -> int:
    """Print one value of the host profile by dotted path (used by the shell scripts)."""

    profile = load_host_profile(Path(args.host_profile))
    value: Any = dict(profile.raw)
    for part in args.key.split("."):
        if not isinstance(value, dict) or part not in value:
            raise VastHostError("host profile key was not found")
        value = value[part]
    print(value if isinstance(value, (str, int, float)) else json.dumps(value, sort_keys=True))
    return 0


def _cmd_runtime_memory(args: argparse.Namespace) -> int:
    """Print one derived per-runtime memory value for the (measured or declared) card."""

    profile = load_host_profile(Path(args.host_profile))
    settings = runtime_memory_settings(profile, _physical_mib(profile, args))
    if args.key not in settings:
        raise VastHostError("unknown runtime memory key")
    print(settings[args.key])
    return 0


def _cmd_acquire_manifest(args: argparse.Namespace) -> int:
    """Verify, or with ``--download`` acquire, one project manifest (hash-verified files)."""

    from image_correction.config import load_runtime_settings
    from image_correction.model_artifacts import (
        ArtifactBootstrapper,
        DownloadAuthentication,
        DownloadPolicy,
        HuggingFaceHubDownloader,
        load_artifact_manifest,
    )
    from image_correction.secrets import SecretLoader

    resolved = load_runtime_settings(args.config, args.project_root)
    setup = resolved.settings.require_model_setup()
    manifest = load_artifact_manifest(resolved.project_paths, args.manifest)
    if args.download and not (setup.download_missing and setup.allow_network):
        raise VastHostError("selected config does not authorize artifact download")
    if args.use_hf_token and not args.download:
        raise VastHostError("token use requires --download")
    authentication = (
        DownloadAuthentication.TOKEN if args.use_hf_token else DownloadAuthentication.ANONYMOUS
    )
    policy = DownloadPolicy(
        enabled=bool(args.download),
        authentication=authentication,
        token_path=setup.hf_token_file if args.use_hf_token else None,
    )
    verified = ArtifactBootstrapper(
        resolved.project_paths,
        HuggingFaceHubDownloader(),
        policy=policy,
        secret_loader=SecretLoader(resolved.project_paths) if args.use_hf_token else None,
        stale_lock_seconds=setup.bootstrap_stale_lock_seconds,
        lock_timeout_seconds=setup.bootstrap_lock_timeout_seconds,
    ).ensure(manifest)
    print(
        json.dumps(
            {
                "status": "ok",
                "repository": manifest.repository,
                "revision": manifest.revision,
                "manifest_sha256": verified.manifest_sha256,
                "acquired": verified.downloaded,
            },
            sort_keys=True,
        )
    )
    return 0


def _is_loopback(host: str | None) -> bool:
    return host in {"127.0.0.1", "localhost", "::1"}


def probe_images(
    *,
    base_url: str,
    model: str,
    prompt: str,
    size: str,
    api_key: str | None,
    timeout_seconds: float,
    output_dir: Path,
    max_response_bytes: int = 256 * MIB,
) -> dict[str, Any]:
    """POST one loopback Images Generations request and record the returned image.

    This is a smoke probe, not a capability qualification: it proves a decodable image came
    back from the served model, nothing about edit quality or request-field semantics.
    """

    import base64
    import hashlib
    import urllib.error
    import urllib.parse
    import urllib.request

    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme != "http" or not _is_loopback(parsed.hostname) or parsed.username:
        raise VastHostError("probe endpoint must be a plain loopback http URL")
    body = json.dumps(
        {"model": model, "prompt": prompt, "n": 1, "size": size, "response_format": "b64_json"}
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/images/generations", data=body, headers=headers, method="POST"
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.monotonic()
    try:
        with opener.open(request, timeout=timeout_seconds) as response:
            status = response.status
            raw = response.read(max_response_bytes + 1)
    except urllib.error.HTTPError as error:
        return {"status": "failed", "http_status": error.code, "reason": "http_error"}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"status": "failed", "http_status": None, "reason": "transport_error"}
    if len(raw) > max_response_bytes:
        return {"status": "failed", "http_status": status, "reason": "response_too_large"}
    try:
        item = json.loads(raw)["data"][0]
        image = base64.b64decode(item["b64_json"], validate=True)
    except (KeyError, IndexError, TypeError, ValueError):
        return {"status": "failed", "http_status": status, "reason": "no_b64_image"}
    width = height = None
    image_format = "unknown"
    if image.startswith(b"\x89PNG\r\n\x1a\n") and len(image) >= 24:
        image_format = "png"
        width = int.from_bytes(image[16:20], "big")
        height = int.from_bytes(image[20:24], "big")
    elif image.startswith(b"\xff\xd8\xff"):
        image_format = "jpeg"
    output_dir.mkdir(parents=True, exist_ok=True)
    (
        output_dir / f"probe-image.{image_format if image_format != 'unknown' else 'bin'}"
    ).write_bytes(image)
    return {
        "status": "ok" if image_format != "unknown" else "failed",
        "reason": "ok" if image_format != "unknown" else "undecodable_image",
        "http_status": status,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "image_format": image_format,
        "width": width,
        "height": height,
        "bytes": len(image),
        "sha256": hashlib.sha256(image).hexdigest(),
    }


def _cmd_probe_images(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    output_dir = resolve_in_root(root, args.output_dir)
    if not output_dir.is_relative_to(resolve_in_root(root, "runs")):
        raise VastHostError("probe output must stay under runs/")
    key: str | None = None
    if args.api_key_file:
        key_path = resolve_in_root(root, args.api_key_file)
        try:
            key = key_path.read_text(encoding="utf-8").strip() or None
        except OSError as error:
            raise VastHostError("the service key file could not be read") from error
    result = probe_images(
        base_url=args.base_url,
        model=args.model,
        prompt=args.prompt or profile.runtime_flags.probe_prompt,
        size=args.size or profile.runtime_flags.probe_size,
        api_key=key,
        timeout_seconds=profile.runtime_flags.probe_timeout_seconds,
        output_dir=output_dir,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "probe.json").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ok" else 3


def _cmd_runtime_record(args: argparse.Namespace) -> int:
    """Write the run-directory record of one served runtime: versions, model, flags, VRAM."""

    root = Path(args.project_root).resolve()
    venv_python = resolve_in_root(root, args.venv) / "bin" / "python"
    code, output = default_runner(
        [
            str(venv_python),
            "-c",
            "import importlib.metadata as m, json, sys\n"
            "print(json.dumps({n: m.version(n) for n in sys.argv[1:]}))",
            *args.package,
        ]
    )
    versions: object = json.loads(output) if code == 0 and output.strip() else {}
    record = {
        "schema_version": "vast-runtime-record-v1",
        "runtime": args.runtime,
        "model_manifest": args.manifest,
        "flags": list(args.flag),
        "package_versions": versions,
        "cap_bytes": args.cap_bytes,
        "peak_used_mib": args.peak_mib,
        "released_after_stop": args.released == "true",
        "probe": args.probe,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    output_path = resolve_in_root(root, args.output)
    if not output_path.is_relative_to(resolve_in_root(root, "runs")):
        raise VastHostError("runtime record must stay under runs/")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {args.output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the ``python -m image_correction.vast_host`` parser."""

    parser = argparse.ArgumentParser(prog="vast_host", description="Vast.ai GPU host kit helpers")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(item: argparse.ArgumentParser, *, gpu_inputs: bool = True) -> None:
        item.add_argument("--project-root", default=".")
        item.add_argument("--host-profile", default="configs/vast/l40s-host.json")
        if gpu_inputs:
            item.add_argument("--gpu-csv-file", default=None)
            item.add_argument("--physical-mib", type=int, default=None)

    preflight = sub.add_parser("preflight", help="Check the host before any download")
    common(preflight)
    preflight.set_defaults(func=_cmd_preflight)
    vram = sub.add_parser("vram-plan", help="Print the VRAM cap, VLM estimate and residency plan")
    common(vram)
    vram.set_defaults(func=_cmd_vram_plan)
    profile = sub.add_parser("profile", help="Write the derived configs/evaluation/*.local.yaml")
    common(profile)
    profile.add_argument("--base-config", default="configs/dev.yaml")
    profile.add_argument("--output", default="configs/evaluation/vast-l40s.local.yaml")
    profile.set_defaults(func=_cmd_profile)
    steps = sub.add_parser("steps", help="Print the ordered step schedule")
    common(steps, gpu_inputs=False)
    steps.add_argument("--phase", choices=STEP_PHASES, default=None)
    steps.add_argument("--only", action="append", default=None)
    steps.add_argument("--format", choices=("table", "json"), default="table")
    steps.set_defaults(func=_cmd_steps)
    plan = sub.add_parser("run-plan", help="Run (or dry-run) the ordered plan steps")
    common(plan)
    plan.add_argument("--phase", choices=STEP_PHASES, default="plan")
    plan.add_argument("--only", action="append", default=None)
    plan.add_argument("--dry-run", action="store_true")
    plan.add_argument("--run-id", default=None)
    plan.add_argument("--config", default="configs/evaluation/vast-l40s.local.yaml")
    plan.add_argument("--python", default=None)
    plan.set_defaults(func=_cmd_run_plan)
    free = sub.add_parser("gpu-free", help="Wait until GPU memory is released")
    common(free, gpu_inputs=False)
    free.set_defaults(func=_cmd_gpu_free)
    watch = sub.add_parser("watch", help="Kill a process group that exceeds the VRAM cap")
    common(watch)
    watch.add_argument("--pid", required=True)
    watch.set_defaults(func=_cmd_watch)
    flux = sub.add_parser("acquire-flux", help="Acquire the FLUX.2 Klein bundle for one route")
    flux.add_argument("--project-root", default=".")
    flux.add_argument("--config", required=True)
    flux.add_argument("--route-id", default="flux2-klein")
    flux.add_argument("--use-hf-token", action="store_true")
    flux.set_defaults(func=_cmd_acquire_flux)
    get = sub.add_parser("get", help="Print one host profile value by dotted path")
    common(get, gpu_inputs=False)
    get.add_argument("key")
    get.set_defaults(func=_cmd_get)
    memory = sub.add_parser("runtime-memory", help="Print a derived per-runtime memory fraction")
    common(memory)
    memory.add_argument("key")
    memory.set_defaults(func=_cmd_runtime_memory)
    manifest = sub.add_parser("acquire-manifest", help="Verify or acquire one project manifest")
    manifest.add_argument("--project-root", default=".")
    manifest.add_argument("--config", required=True)
    manifest.add_argument("--manifest", required=True)
    manifest.add_argument("--download", action="store_true")
    manifest.add_argument("--use-hf-token", action="store_true")
    manifest.set_defaults(func=_cmd_acquire_manifest)
    probe = sub.add_parser(
        "probe-images", help="Smoke-probe a loopback Images Generations endpoint"
    )
    common(probe, gpu_inputs=False)
    probe.add_argument("--base-url", required=True)
    probe.add_argument("--model", required=True)
    probe.add_argument("--prompt", default=None)
    probe.add_argument("--size", default=None)
    probe.add_argument("--api-key-file", default=None)
    probe.add_argument("--output-dir", required=True)
    probe.set_defaults(func=_cmd_probe_images)
    record = sub.add_parser("runtime-record", help="Write the record of one served runtime")
    record.add_argument("--project-root", default=".")
    record.add_argument("--runtime", required=True)
    record.add_argument("--venv", required=True)
    record.add_argument("--manifest", required=True)
    record.add_argument("--package", action="append", default=[])
    record.add_argument("--flag", action="append", default=[])
    record.add_argument("--cap-bytes", type=int, required=True)
    record.add_argument("--peak-mib", type=int, required=True)
    record.add_argument("--released", choices=("true", "false"), required=True)
    record.add_argument("--probe", choices=("ok", "failed", "not_run"), required=True)
    record.add_argument("--output", required=True)
    record.set_defaults(func=_cmd_runtime_record)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point; every expected failure prints one safe line and returns 2."""

    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args))
    except VastHostError as error:
        print(f"vast_host: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
