"""Helpers for the rented Vast.ai GPU host kit (R3-VAST-READY, user decision 218).

The module is stdlib-only at import time because ``scripts/vast/bootstrap.sh`` runs its
preflight before the project ``.venv`` exists, on whatever system ``python3`` the image
ships (Ubuntu 22.04 has 3.10). It therefore uses no stdlib name added after Python 3.10
(``tests/unit/test_vast_host.py`` checks the module AST against a denylist of 3.11+ names)
and imports nothing from the project at module level. Anything that needs the project
packages (the artifact registry, settings, bootstrap functions) is imported inside the
function that uses it. Every deployment value (GPU identity, VRAM budget, headroom, VLM
sizing, step timings, input paths) comes from one validated host profile JSON
(``configs/vast``); the code holds only parsing, arithmetic and process-control logic.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import heapq
import hmac
import http.client
import http.server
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
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from itertools import groupby, pairwise
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

# protocol-bound: nvidia-smi CSV query and the unit conversion it reports in.
NVIDIA_SMI_QUERY = "index,name,memory.total,memory.used,driver_version,compute_cap"
MIB = 1024 * 1024
# protocol-bound: schema identifier of the host profile JSON files.
HOST_PROFILE_SCHEMA = "vast-host-v1"
STEP_PHASES = ("bootstrap", "plan", "serve")
STEP_OUTCOMES = ("passed", "failed", "not_run")
# protocol-bound: ``datetime.UTC`` was added in Python 3.11; this alias is the 3.10 spelling.
UTC = timezone.utc  # noqa: UP017
# protocol-bound: oldest system interpreter on which this module imports (see module doc).
PREFLIGHT_MIN_PYTHON = (3, 10)
# protocol-bound: bounded JSON nesting for the stdlib-only readers below; mirrors the
# ``MAX_STORED_JSON_DEPTH`` of ``image_correction.json_depth`` (not importable on 3.10).
MAX_JSON_DEPTH = 64
# safety-bound: byte caps of the local JSON files and the loopback probe response.
MAX_PROFILE_BYTES = 1 * MIB
MAX_MANIFEST_BYTES = 4 * MIB
MAX_TOOL_JSON_BYTES = 1 * MIB
MAX_PROBE_RESPONSE_BYTES = 256 * MIB
MAX_EDIT_IMAGE_BYTES = 32 * MIB
# protocol-bound: multipart field names an Images Edit endpoint takes for its input images.
IMAGE_FIELD_NAMES = ("image", "image[]")
# safety-bound: a reference-count probe never sends more input images than this in one request.
MAX_PROBE_INPUT_IMAGES = 16
MAX_PROBE_IMAGE_SIDE = 2048
# test-only fixture: the solid colours the VLM image probe can send; the profile names one and
# the probe checks the answer for that name (a vision-less server cannot guess it twice).
PROBE_COLOURS = {"red": (255, 0, 0), "green": (0, 160, 0), "blue": (0, 0, 255)}
# safety-bound: a VLM probe reply larger than this is refused unread.
MAX_VLM_PROBE_RESPONSE_BYTES = 1 * MIB
# protocol-bound: process groups a serve script stops one after the other (the key proxy, then
# the server; ``serve_common.sh`` ``lc_stop_processes``), each with its own SIGTERM grace.
SCRIPT_STOP_GROUPS = 2
# safety-bound: seconds beyond the script's graces and the watcher wait that the runner leaves a
# step for its own cleanup (two one-second settle sleeps after SIGKILL, process start-up); a
# runner that gave up earlier would SIGKILL the script mid-cleanup and orphan its server group.
STEP_STOP_SLACK_SECONDS = 10.0
# protocol-bound: loopback bind address of the key-checking proxy and of every probe target.
LOOPBACK_HOST = "127.0.0.1"

_DRIVER_PATTERN = re.compile(r"^\d+(\.\d+){1,2}$")
_CAPABILITY_PATTERN = re.compile(r"^\d+\.\d+$")
_STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]{1,47}$")
# Placeholder names may contain digits (reference_image_0, sam3_fixture_dir): a pattern that
# skipped them left the literal token in the argv and the input check.
_PLACEHOLDER_PATTERN = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class VastHostError(ValueError):
    """A host profile, nvidia-smi sample, path or plan is invalid; the message is safe to log."""


# ---------------------------------------------------------------------------------------
# Bounded JSON (stdlib-only mirror of image_correction.json_depth, which needs Python 3.12)
# ---------------------------------------------------------------------------------------

# Skip complete strings (and an unterminated tail) in C so brackets inside strings never count.
_JSON_TOKENS = re.compile(r'"[^"\\]*(?:\\[\s\S][^"\\]*)*(?:"|\\?\Z)|[\[\]{}]')


def _nesting_exceeds(text: str, maximum: int) -> bool:
    """True when the container nesting of ``text`` is deeper than ``maximum`` (root counts 1)."""

    if text.count("[") + text.count("{") <= maximum:
        return False
    depth = 0
    for match in _JSON_TOKENS.finditer(text):
        token = match[0]
        if token[0] in "[{":
            depth += 1
            if depth > maximum:
                return True
        elif token[0] in "]}":
            depth = max(0, depth - 1)
    return False


def _loads_guarded(payload: str | bytes) -> Any:
    """Decode one JSON document after the nesting guard; every failure is a VastHostError."""

    if isinstance(payload, bytes):
        try:
            text = payload.decode("utf-8")
        except UnicodeError as error:
            raise VastHostError("JSON input is not UTF-8") from error
    else:
        text = payload
    if _nesting_exceeds(text, MAX_JSON_DEPTH):
        raise VastHostError("JSON nesting is too deep")
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as error:
        raise VastHostError("JSON input could not be parsed") from error


def _read_json_file(path: Path, *, max_bytes: int, label: str) -> Any:
    """Read a size-capped local JSON file through :func:`_loads_guarded`."""

    try:
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as error:
        raise VastHostError(f"{label} could not be read") from error
    if len(raw) > max_bytes:
        raise VastHostError(f"{label} is larger than {max_bytes} bytes")
    return _loads_guarded(raw)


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


# Protocol-bound: the Win32 extended-length spelling of a drive path (``\\?\D:\``) only; the
# module imports nothing from the project, so ``paths._without_extended_drive_prefix`` is not
# available here.
_EXTENDED_DRIVE_PREFIX = re.compile(r"^\\\\\?\\(?=[A-Za-z]:[\\/])")


def resolve_in_root(root: Path, relative: str) -> Path:
    """Resolve a project-relative path; absolute, parent-escaping and link-escaping paths fail."""

    if not relative or "\x00" in relative:
        raise VastHostError("path is empty or contains a NUL byte")
    normalized = relative.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or re.match(r"^[A-Za-z]:", normalized) or ".." in pure.parts:
        raise VastHostError("path must be relative to the project root without parent segments")
    resolved_root = root.resolve()
    # A non-strict resolve of a path whose parent another thread creates meanwhile can keep the
    # ``\\?\D:\`` spelling (CPython 3.12 ``ntpath.realpath``); it names the same path, so compare
    # without the drive prefix. A device or UNC ``\\?\`` form is left as it is and is refused.
    candidate = Path(_EXTENDED_DRIVE_PREFIX.sub("", str((resolved_root / pure).resolve())))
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


def _positive_int(value: object, label: str, *, maximum: int | None = None) -> int:
    # Decision 315: a deployment value has no source ceiling; ``maximum`` names a real limit only
    # (a numeric width or a safety bound) and is passed explicitly at that call.
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
        or (maximum is not None and value > maximum)
    ):
        raise VastHostError(f"{label} must be a positive integer")
    return value


def _positive_float(value: object, label: str, *, maximum: float | None = None) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
        or (maximum is not None and value > maximum)
    ):
        raise VastHostError(f"{label} must be a positive finite number")
    return float(value)


def _non_negative_float(value: object, label: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise VastHostError(f"{label} must be a non-negative finite number")
    return float(value)


def _fraction(value: object, label: str) -> float:
    number = _positive_float(value, label, maximum=1.0)
    if number < 0.5:
        raise VastHostError(f"{label} must be between 0.5 and 1.0")
    return number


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
    min_reported_fraction: float


@dataclass(frozen=True, slots=True)
class VramPolicy:
    """VRAM budget (decimal bytes), reserved headroom and watcher timing."""

    budget_bytes: int
    headroom_mib: int
    idle_used_limit_mib: int
    watch_interval_seconds: float
    release_wait_seconds: float
    terminate_grace_seconds: float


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
    parallel_group: str | None = None
    # User approvals (source images) the step needs; a missing one is not_run:
    # source_approval_missing, never a generic missing input (PM ruling on decision 485).
    requires_source_approvals: tuple[str, ...] = ()


SGLANG_PERFORMANCE_MODES = ("manual", "auto", "speed", "memory")
# protocol-bound: weight formats a serve script knows how to launch; the profile picks one.
WEIGHTS_FORMATS = ("gguf", "bf16")


@dataclass(frozen=True, slots=True)
class RuntimeFlags:
    """Operator-chosen runtime behaviour (the VRAM cap itself is enforced by the watcher)."""

    sglang_performance_mode: str
    sglang_attention_backend: str
    sglang_model_id: str
    sglang_weights_format: str
    sglang_port: int
    sglang_proxy_port: int
    sglang_proxy_max_body_bytes: int
    vllm_pass_memory_utilization: bool
    vllm_port: int
    vllm_flux_served_name: str
    vllm_flux_weights_format: str
    vllm_qwen_served_name: str
    vllm_qwen_weights_format: str
    vllm_qwen_vae_tiling: bool
    vllm_qwen_text_encoder_fp8: bool
    health_timeout_seconds: float
    probe_timeout_seconds: float
    probe_size: str
    probe_prompt: str
    probe_edit_prompt: str
    probe_inference_steps: int
    vlm_fp8_served_name: str
    vlm_gguf_served_name: str
    vlm_probe_requests: int
    vlm_probe_max_tokens: int
    vlm_probe_prompt: str
    vlm_probe_image_prompt: str
    vlm_probe_image_colour: str


@dataclass(frozen=True, slots=True)
class SessionPlan:
    """The rental session budget: wall-clock deadline and the order in which work is cut.

    ``deadline_minutes`` is the whole rental (decision 505: setup, downloads, runs, evidence
    transfer, teardown); ``finish_reserve_minutes`` of it is kept for the transfer and the
    teardown, so no step is started that would eat into it.
    """

    deadline_minutes: float
    finish_reserve_minutes: float
    cut_order: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HostSetup:
    """Fresh-image prerequisites the bootstrap installs or refuses with exact instructions."""

    apt_packages: tuple[str, ...]
    allow_apt_install: bool
    cuda_bin_dirs: tuple[str, ...]


# protocol-bound: artifact names the serve and bootstrap scripts look up; the profile maps
# each to a project-relative manifest, snapshot or file path (validated, never inferred).
ARTIFACT_KEYS = (
    "qwen_snapshot_manifest",
    "qwen_snapshot_dir",
    "qwen_transformer_gguf_manifest",
    "qwen_transformer_gguf",
    "vllm_flux_snapshot_manifest",
    "vllm_flux_snapshot_dir",
    "flux_transformer_gguf_manifest",
    "flux_transformer_gguf",
    "sdxl_manifest",
    "embedding_manifest",
    "vlm_fp8_snapshot_manifest",
    "vlm_fp8_snapshot_dir",
    "restorer_manifest",
    "reranker_manifest",
    "concept_embedder_manifest",
    "dino_manifest",
)
EMBEDDING_DTYPES = ("float32", "float16", "bfloat16")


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
    setup: HostSetup
    vram: VramPolicy
    vlm: VlmSizing
    resident_services: tuple[ResidentService, ...]
    runtime_flags: RuntimeFlags
    session: SessionPlan
    artifacts: Mapping[str, str]
    embedding_dtype: str
    embedding_gpu_id: int
    embedding_port: int
    inputs: Mapping[str, str]
    prompts: Mapping[str, str]
    llama_build_jobs: int
    llama_build_timeout_seconds: float
    fetch_jobs: int
    steps: tuple[StepSpec, ...]
    raw: Mapping[str, Any] = field(repr=False, default_factory=dict)
    optional_variants: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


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
            key: _positive_int(data[key], f"vlm.architecture.{key}")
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
        {"parallel_group", "requires_source_approvals"},
    )
    approvals = _text_list(
        data.get("requires_source_approvals", []), f"{label}.requires_source_approvals"
    )
    group = data.get("parallel_group")
    if group is not None:
        group = _text(group, f"{label}.parallel_group", r"[a-z0-9-]+")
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
    minutes = _positive_float(data["minutes"], f"{label}.minutes")
    timeout = _positive_float(data["timeout_minutes"], f"{label}.timeout_minutes")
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
        parallel_group=group,
        requires_source_approvals=approvals,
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
            "session",
            "artifacts",
            "derived_profile",
            "inputs",
            "prompts",
            "llama_build_jobs",
            "llama_build_timeout_seconds",
            "fetch_jobs",
            "steps",
        },
        {"notes", "optional_variants"},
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
            "min_reported_fraction",
        },
    )
    driver = _mapping(top["driver"], "driver", {"min_version"})
    host = _mapping(
        top["host"],
        "host",
        {
            "min_free_disk_gb",
            "min_ram_gb",
            "python_version",
            "required_tools",
            "optional_tools",
            "apt_packages",
            "allow_apt_install",
            "cuda_bin_dirs",
        },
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
            "terminate_grace_seconds",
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
            "sglang_weights_format",
            "sglang_port",
            "sglang_proxy_port",
            "sglang_proxy_max_body_bytes",
            "vllm_pass_memory_utilization",
            "vllm_port",
            "vllm_flux_served_name",
            "vllm_flux_weights_format",
            "vllm_qwen_served_name",
            "vllm_qwen_weights_format",
            "vllm_qwen_vae_tiling",
            "vllm_qwen_text_encoder_fp8",
            "health_timeout_seconds",
            "probe_timeout_seconds",
            "probe_size",
            "probe_prompt",
            "probe_edit_prompt",
            "probe_inference_steps",
            "vlm_fp8_served_name",
            "vlm_gguf_served_name",
            "vlm_probe_requests",
            "vlm_probe_max_tokens",
            "vlm_probe_prompt",
            "vlm_probe_image_prompt",
            "vlm_probe_image_colour",
        },
    )
    session = _mapping(
        top["session"], "session", {"deadline_minutes", "finish_reserve_minutes", "cut_order"}
    )
    artifacts = _mapping(top["artifacts"], "artifacts", set(ARTIFACT_KEYS))
    derived = _mapping(
        top["derived_profile"],
        "derived_profile",
        {"embedding_dtype", "embedding_gpu_id", "embedding_port"},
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
    _check_parallel_groups(steps)
    fetch_jobs = top["fetch_jobs"]
    if isinstance(fetch_jobs, bool) or not isinstance(fetch_jobs, int) or fetch_jobs < 0:
        raise VastHostError("fetch_jobs must be a non-negative integer")
    deadline_minutes = _positive_float(session["deadline_minutes"], "session.deadline_minutes")
    finish_reserve_minutes = _non_negative_float(
        session["finish_reserve_minutes"], "session.finish_reserve_minutes"
    )
    if finish_reserve_minutes >= deadline_minutes:
        raise VastHostError("session.finish_reserve_minutes must be below session.deadline_minutes")
    cut_order = _text_list(session["cut_order"], "session.cut_order")
    if len(set(cut_order)) != len(cut_order) or not set(cut_order) <= set(ids):
        raise VastHostError("session.cut_order must list distinct known step ids")
    # A blocking step failing stops every later GPU step; cutting one would only hide that.
    cut_blocking = sorted(
        step.step_id for step in steps if step.blocking and step.step_id in cut_order
    )
    if cut_blocking:
        raise VastHostError(f"session.cut_order must not name blocking steps {cut_blocking}")
    sglang_mode = _text(flags["sglang_performance_mode"], "runtime_flags.sglang_performance_mode")
    if sglang_mode not in SGLANG_PERFORMANCE_MODES:
        raise VastHostError("runtime_flags.sglang_performance_mode is not a documented mode")
    for key in (
        "vllm_pass_memory_utilization",
        "vllm_qwen_vae_tiling",
        "vllm_qwen_text_encoder_fp8",
    ):
        if not isinstance(flags[key], bool):
            raise VastHostError(f"runtime_flags.{key} must be a boolean")
    weights_formats = {
        key: _choice(flags[key], f"runtime_flags.{key}", WEIGHTS_FORMATS)
        for key in (
            "sglang_weights_format",
            "vllm_flux_weights_format",
            "vllm_qwen_weights_format",
        )
    }
    ports = [
        _port(flags[key], f"runtime_flags.{key}")
        for key in ("sglang_port", "sglang_proxy_port", "vllm_port")
    ]
    if len(set(ports)) != len(ports):
        raise VastHostError("runtime_flags ports must be distinct")
    if not isinstance(host["allow_apt_install"], bool):
        raise VastHostError("host.allow_apt_install must be a boolean")
    cuda_bin_dirs = _text_list(host["cuda_bin_dirs"], "host.cuda_bin_dirs")
    for directory in cuda_bin_dirs:
        if not directory.startswith("/") or ".." in PurePosixPath(directory).parts:
            raise VastHostError("host.cuda_bin_dirs entries must be absolute POSIX paths")
    embedding_dtype = _choice(
        derived["embedding_dtype"], "derived_profile.embedding_dtype", EMBEDDING_DTYPES
    )
    embedding_gpu_id = derived["embedding_gpu_id"]
    gpu_count = _positive_int(gpu["gpu_count"], "gpu.gpu_count")
    if (
        isinstance(embedding_gpu_id, bool)
        or not isinstance(embedding_gpu_id, int)
        or not 0 <= embedding_gpu_id < gpu_count
    ):
        raise VastHostError(
            "derived_profile.embedding_gpu_id must be a GPU index below gpu.gpu_count"
        )
    embedding_port = _port(derived["embedding_port"], "derived_profile.embedding_port")
    if embedding_port in ports:
        raise VastHostError(
            "derived_profile.embedding_port must differ from the runtime_flags ports"
        )
    artifact_paths = {
        key: _text(artifacts[key], f"artifacts.{key}", r"[A-Za-z0-9._/-]+") for key in ARTIFACT_KEYS
    }
    architecture = _parse_architecture(vlm["architecture"])
    profile = HostProfile(
        host_id=_text(top["host_id"], "host_id", r"[a-z0-9_-]+"),
        gpu=GpuRequirement(
            _text(gpu["name_contains"], "gpu.name_contains"),
            capability,
            arch,
            _positive_int(gpu["physical_vram_mib"], "gpu.physical_vram_mib"),
            _positive_int(gpu["gpu_count"], "gpu.gpu_count"),
            _fraction(gpu["min_reported_fraction"], "gpu.min_reported_fraction"),
        ),
        min_driver=min_driver,
        min_free_disk_gb=_positive_int(host["min_free_disk_gb"], "host.min_free_disk_gb"),
        min_ram_gb=_positive_int(host["min_ram_gb"], "host.min_ram_gb"),
        python_version=_text(host["python_version"], "host.python_version", r"3\.\d+"),
        required_tools=_text_list(host["required_tools"], "host.required_tools"),
        optional_tools=_text_list(host["optional_tools"], "host.optional_tools"),
        setup=HostSetup(
            apt_packages=tuple(
                _text(item, "host.apt_packages[]", r"[a-z0-9][a-z0-9+.-]*")
                for item in _text_list(host["apt_packages"], "host.apt_packages")
            ),
            allow_apt_install=host["allow_apt_install"],
            cuda_bin_dirs=cuda_bin_dirs,
        ),
        vram=VramPolicy(
            _positive_int(vram["budget_bytes"], "vram.budget_bytes"),
            _positive_int(vram["headroom_mib"], "vram.headroom_mib"),
            _positive_int(vram["idle_used_limit_mib"], "vram.idle_used_limit_mib"),
            _positive_float(vram["watch_interval_seconds"], "vram.watch_interval_seconds"),
            _positive_float(vram["release_wait_seconds"], "vram.release_wait_seconds"),
            _positive_float(vram["terminate_grace_seconds"], "vram.terminate_grace_seconds"),
        ),
        vlm=VlmSizing(
            model_id=_text(vlm["model_id"], "vlm.model_id", r"[a-z0-9][a-z0-9._-]*"),
            context_size=_positive_int(vlm["context_size"], "vlm.context_size"),
            parallel_slots=_positive_int(vlm["parallel_slots"], "vlm.parallel_slots"),
            gpu_layers=_positive_int(vlm["gpu_layers"], "vlm.gpu_layers"),
            # protocol-bound: a cache element is at most 8 bytes wide (float64).
            kv_bytes_per_element=_positive_int(
                vlm["kv_bytes_per_element"], "vlm.kv_bytes_per_element", maximum=8
            ),
            state_bytes_per_element=_positive_int(
                vlm["state_bytes_per_element"], "vlm.state_bytes_per_element", maximum=8
            ),
            compute_buffer_mib=_positive_int(vlm["compute_buffer_mib"], "vlm.compute_buffer_mib"),
            cuda_context_mib=_positive_int(vlm["cuda_context_mib"], "vlm.cuda_context_mib"),
            request_timeout_seconds=_positive_float(
                vlm["request_timeout_seconds"], "vlm.request_timeout_seconds"
            ),
            startup_timeout_seconds=_positive_float(
                vlm["startup_timeout_seconds"], "vlm.startup_timeout_seconds"
            ),
            architecture=architecture,
        ),
        resident_services=tuple(services),
        runtime_flags=RuntimeFlags(
            sglang_performance_mode=sglang_mode,
            sglang_attention_backend=_text(
                flags["sglang_attention_backend"],
                "runtime_flags.sglang_attention_backend",
                r"[a-z0-9_]+",
            ),
            sglang_model_id=_text(
                flags["sglang_model_id"], "runtime_flags.sglang_model_id", r"[A-Za-z0-9._-]+"
            ),
            sglang_weights_format=weights_formats["sglang_weights_format"],
            sglang_port=ports[0],
            sglang_proxy_port=ports[1],
            sglang_proxy_max_body_bytes=_positive_int(
                flags["sglang_proxy_max_body_bytes"], "runtime_flags.sglang_proxy_max_body_bytes"
            ),
            vllm_pass_memory_utilization=flags["vllm_pass_memory_utilization"],
            vllm_port=ports[2],
            vllm_flux_served_name=_text(
                flags["vllm_flux_served_name"],
                "runtime_flags.vllm_flux_served_name",
                r"[A-Za-z0-9._-]+",
            ),
            vllm_flux_weights_format=weights_formats["vllm_flux_weights_format"],
            vllm_qwen_served_name=_text(
                flags["vllm_qwen_served_name"],
                "runtime_flags.vllm_qwen_served_name",
                r"[A-Za-z0-9._-]+",
            ),
            vllm_qwen_weights_format=weights_formats["vllm_qwen_weights_format"],
            vllm_qwen_vae_tiling=flags["vllm_qwen_vae_tiling"],
            vllm_qwen_text_encoder_fp8=flags["vllm_qwen_text_encoder_fp8"],
            health_timeout_seconds=_positive_float(
                flags["health_timeout_seconds"], "runtime_flags.health_timeout_seconds"
            ),
            probe_timeout_seconds=_positive_float(
                flags["probe_timeout_seconds"], "runtime_flags.probe_timeout_seconds"
            ),
            probe_size=_text(flags["probe_size"], "runtime_flags.probe_size", r"\d{2,5}x\d{2,5}"),
            probe_prompt=_text(flags["probe_prompt"], "runtime_flags.probe_prompt"),
            probe_edit_prompt=_text(flags["probe_edit_prompt"], "runtime_flags.probe_edit_prompt"),
            probe_inference_steps=_positive_int(
                flags["probe_inference_steps"], "runtime_flags.probe_inference_steps"
            ),
            vlm_fp8_served_name=_text(
                flags["vlm_fp8_served_name"],
                "runtime_flags.vlm_fp8_served_name",
                r"[A-Za-z0-9._-]+",
            ),
            vlm_gguf_served_name=_text(
                flags["vlm_gguf_served_name"],
                "runtime_flags.vlm_gguf_served_name",
                r"[A-Za-z0-9._-]+",
            ),
            vlm_probe_requests=_positive_int(
                flags["vlm_probe_requests"], "runtime_flags.vlm_probe_requests"
            ),
            vlm_probe_max_tokens=_positive_int(
                flags["vlm_probe_max_tokens"], "runtime_flags.vlm_probe_max_tokens"
            ),
            vlm_probe_prompt=_text(flags["vlm_probe_prompt"], "runtime_flags.vlm_probe_prompt"),
            vlm_probe_image_prompt=_text(
                flags["vlm_probe_image_prompt"], "runtime_flags.vlm_probe_image_prompt"
            ),
            vlm_probe_image_colour=_choice(
                flags["vlm_probe_image_colour"],
                "runtime_flags.vlm_probe_image_colour",
                tuple(PROBE_COLOURS),
            ),
        ),
        # The deadline is the rental's wall-clock budget: required, positive, enforced by
        # ``DeadlineGuard`` on every step and by the command-line override (no source ceiling).
        session=SessionPlan(deadline_minutes, finish_reserve_minutes, cut_order),
        artifacts=artifact_paths,
        embedding_dtype=embedding_dtype,
        embedding_gpu_id=embedding_gpu_id,
        embedding_port=embedding_port,
        inputs={key: _text(value, f"inputs.{key}") for key, value in inputs.items()},
        prompts={key: _text(value, f"prompts.{key}") for key, value in prompts.items()},
        llama_build_jobs=_positive_int(top["llama_build_jobs"], "llama_build_jobs"),
        llama_build_timeout_seconds=_positive_float(
            top["llama_build_timeout_seconds"], "llama_build_timeout_seconds"
        ),
        fetch_jobs=fetch_jobs,
        steps=steps,
        raw=dict(top),
        optional_variants=_parse_optional_variants(top.get("optional_variants", {})),
    )
    for relative in (*profile.inputs.values(), *profile.artifacts.values()):
        _check_relative(relative)
    return profile


# protocol-bound: runtimes a model variant can be judged against, and the allowed verdicts.
VARIANT_RUNTIMES = ("weellm", "sglang", "vllm_omni")
VARIANT_VERDICTS = ("supported", "unverified", "unsupported")
_VARIANT_KEYS = {
    "enabled",
    "decision",
    "repository",
    "filename",
    "size_bytes",
    "base_model",
    "steps",
    "cfg_scale",
    "sigmas",
    "sigmas_source",
    "companions",
    "runtime_support",
    "manifest",
    "revision",
    "sha256",
}


def _parse_variant(name: str, raw: object) -> dict[str, Any]:
    """Validate one separately qualified optional model variant (never enabled by default).

    The identity (repository, filename, size) is recorded, but the pinned revision and sha256
    stay null until the PM pins them and writes the artifact manifest; a variant is enabled
    only with a complete pin and at least one runtime verdict ``supported``.
    """

    label = f"optional_variants.{name}"
    data = _mapping(raw, label, _VARIANT_KEYS)
    if not isinstance(data["enabled"], bool):
        raise VastHostError(f"{label}.enabled must be a boolean")
    _text(data["decision"], f"{label}.decision", r"[0-9]+[a-z]?")
    _text(data["repository"], f"{label}.repository", r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
    _text(data["filename"], f"{label}.filename", r"[A-Za-z0-9._-]+\.gguf")
    _positive_int(data["size_bytes"], f"{label}.size_bytes")
    _text(data["base_model"], f"{label}.base_model", r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
    steps = _positive_int(data["steps"], f"{label}.steps")
    _positive_float(data["cfg_scale"], f"{label}.cfg_scale")
    sigmas = data["sigmas"]
    if (
        not isinstance(sigmas, list)
        or len(sigmas) != steps + 1
        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in sigmas)
    ):
        raise VastHostError(f"{label}.sigmas must list steps + 1 numbers")
    if (
        not 0 < sigmas[0] <= 1.0
        or sigmas[-1] != 0
        or any(left <= right for left, right in pairwise(sigmas))
    ):
        raise VastHostError(f"{label}.sigmas must fall strictly from at most 1.0 to 0.0")
    _text(data["sigmas_source"], f"{label}.sigmas_source")
    _text_list(data["companions"], f"{label}.companions")
    support = _mapping(data["runtime_support"], f"{label}.runtime_support", set(VARIANT_RUNTIMES))
    for runtime, verdict in support.items():
        _choice(verdict, f"{label}.runtime_support.{runtime}", VARIANT_VERDICTS)
    pin = (data["manifest"], data["revision"], data["sha256"])
    if any(item is not None for item in pin):
        _text(data["manifest"], f"{label}.manifest", r"[A-Za-z0-9._/-]+")
        _check_relative(data["manifest"])
        _text(data["revision"], f"{label}.revision", r"[0-9a-f]{40}")
        _text(data["sha256"], f"{label}.sha256", r"[0-9a-f]{64}")
    if data["enabled"] and (
        any(item is None for item in pin)
        or not any(verdict == "supported" for verdict in support.values())
    ):
        raise VastHostError(
            f"{label} can be enabled only with a complete pin and a supported runtime"
        )
    return data


def _parse_optional_variants(raw: object) -> dict[str, Mapping[str, Any]]:
    if not isinstance(raw, dict):
        raise VastHostError("optional_variants must be an object")
    return {
        _text(name, "optional_variants key", r"[a-z][a-z0-9_]*"): _parse_variant(name, value)
        for name, value in raw.items()
    }


def _check_relative(relative: str) -> None:
    resolve_in_root(Path("."), relative)


def _choice(value: object, label: str, allowed: Sequence[str]) -> str:
    text = _text(value, label)
    if text not in allowed:
        raise VastHostError(f"{label} must be one of {tuple(allowed)}")
    return text


def _check_parallel_groups(steps: Sequence[StepSpec]) -> None:
    """The fetch group contains adjacent, independent bootstrap steps that use no GPU."""

    closed: set[str] = set()
    previous: str | None = None
    grouped_ids = {step.step_id for step in steps if step.parallel_group is not None}
    for step in steps:
        group = step.parallel_group
        if group != previous and previous is not None:
            closed.add(previous)
        if group is not None and group in closed:
            raise VastHostError("steps of one parallel_group must be adjacent")
        if group is not None and (
            group != "fetch"
            or step.phase != "bootstrap"
            or step.gpu
            or grouped_ids.intersection(step.depends_on)
        ):
            raise VastHostError("parallel_group must contain independent CPU bootstrap fetches")
        previous = group


def load_host_profile(path: Path) -> HostProfile:
    """Load and validate one host profile JSON file."""

    return parse_host_profile(
        _read_json_file(path, max_bytes=MAX_PROFILE_BYTES, label="host profile")
    )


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


def _manifest_files(root: Path, relative: str) -> list[dict[str, Any]]:
    """Return the ``files`` rows of one artifact manifest (bounded read, shape-checked)."""

    data = _read_json_file(
        resolve_in_root(root, relative), max_bytes=MAX_MANIFEST_BYTES, label="artifact manifest"
    )
    try:
        files = data["files"]
        rows = [dict(item) for item in files]
        for item in rows:
            filename, size, digest = item["filename"], item["size_bytes"], item["sha256"]
            if (
                not isinstance(filename, str)
                or isinstance(size, bool)
                or not isinstance(size, int)
                or size < 0
                or not isinstance(digest, str)
            ):
                raise TypeError("manifest row has an invalid field")
    except (KeyError, TypeError, ValueError) as error:
        raise VastHostError("an artifact manifest has an unexpected shape") from error
    return rows


def _manifest_bytes(root: Path, relative: str) -> int:
    return sum(int(item["size_bytes"]) for item in _manifest_files(root, relative))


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
    # protocol-bound: the flag value is rounded down to two decimals so it never exceeds the cap.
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
    is_file: Callable[[Path], bool] = lambda path: path.is_file()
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
    check_tools: bool = True,
) -> list[CheckResult]:
    """Check GPU identity, driver, VRAM cap, idle memory, disk, RAM and build tools.

    ``check_tools=False`` skips the tool lines: the first bootstrap step runs before the
    prerequisites step that installs missing tools on a fresh image.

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
            first.memory_total_mib
            >= int(profile.gpu.physical_vram_mib * profile.gpu.min_reported_fraction),
            f"found_mib={first.memory_total_mib} expected_mib={profile.gpu.physical_vram_mib} "
            f"min_fraction={profile.gpu.min_reported_fraction}",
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
        probes.python_version >= PREFLIGHT_MIN_PYTHON,
        f"preflight python={probes.python_version[0]}.{probes.python_version[1]} "
        f"minimum={PREFLIGHT_MIN_PYTHON[0]}.{PREFLIGHT_MIN_PYTHON[1]}",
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
    for tool in profile.required_tools if check_tools else ():
        path = probes.which(tool)
        detail = "found" if path else "missing"
        if path is None:
            # A toolkit installed outside the non-login PATH is reported with the exact fix.
            for directory in profile.setup.cuda_bin_dirs:
                if probes.is_file(Path(directory) / tool):
                    detail = f"found in {directory} but not on PATH; export PATH={directory}:$PATH"
                    break
        add(f"tool_{tool}", path is not None, detail)
    for tool in profile.optional_tools if check_tools else ():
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
    if identity.additional_parts:
        raise VastHostError("split VLM measurements require their own sizing and profile")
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

    try:
        begin = text.index(start)
        stop = text.index(end, begin + len(start))
    except ValueError as error:
        raise VastHostError(f"profile block {start.strip()!r} was not found") from error
    block = text[begin:stop]
    for key, value in values.items():
        pattern = re.compile(rf"^{re.escape(indent)}{re.escape(key)}: .*$", re.MULTILINE)
        matches = list(pattern.finditer(block))
        if len(matches) != 1:
            raise VastHostError(f"profile key {key} matched {len(matches)} times")
        only = matches[0]
        block = block[: only.start()] + f"{indent}{key}: {value}" + block[only.end() :]
    return text[:begin] + block + text[stop:]


def _retarget_primary_vlm_registry(
    text: str,
    model_id: str,
    descriptor_values: Mapping[str, str],
    hash_values: Mapping[str, str],
) -> str:
    """Retarget only the registry entries on ``vision``, retaining unrelated YAML bytes."""
    import yaml

    from image_correction.config import UniqueKeySafeLoader, load_profile_yaml
    from image_correction.vlm_backends import VlmBackendDefinition

    def mapping(node: Any) -> dict[str, Any]:
        if not isinstance(node, yaml.MappingNode) or not all(
            isinstance(key, yaml.ScalarNode) for key, _ in node.value
        ):
            raise VastHostError("VLM registry must be a YAML mapping")
        return {key.value: value for key, value in node.value}

    replacements: dict[tuple[int, int], str] = {}

    def replace_values(node: Any, values: Mapping[str, str]) -> None:
        fields = mapping(node)
        for key, value in values.items():
            scalar = fields.get(key)
            if not isinstance(scalar, yaml.ScalarNode) or scalar.style not in (None, "'", '"'):
                raise VastHostError(f"VLM registry field {key!r} must be an editable scalar")
            first, last = scalar.start_mark.index, scalar.end_mark.index
            if not (node.start_mark.index <= first < last <= node.end_mark.index):
                raise VastHostError(f"VLM registry field {key!r} is an indirect YAML alias")
            if (first, last) in replacements:
                raise VastHostError(f"VLM registry field {key!r} shares an alias")
            replacements[first, last] = json.dumps(value) if scalar.style is not None else value

    try:
        raw = load_profile_yaml(text)
        root = mapping(yaml.compose(text, Loader=UniqueKeySafeLoader))
        descriptors = raw["vlm"]["providers"]
        backends = raw["vlm_backends"]
        descriptor_nodes = mapping(mapping(root["vlm"])["providers"])
        backend_nodes = mapping(root["vlm_backends"])
        expected_descriptors = dict(descriptors)
        expected_backends = dict(backends)
        primary_descriptors = [
            name for name, item in descriptors.items() if item["connection"] == "vision"
        ]
        primary_backends = [
            name
            for name, item in backends.items()
            if VlmBackendDefinition.model_validate(item).connection == "vision"
        ]
        if not primary_descriptors or not primary_backends:
            raise VastHostError(
                "VLM registry names no primary vision connection backend or descriptor"
            )
        for name in primary_descriptors:
            node = descriptor_nodes[name]
            replace_values(node, descriptor_values)
            replace_values(mapping(node)["artifact_hashes"], hash_values)
            item = descriptors[name]
            expected_descriptors[name] = {
                **item,
                **descriptor_values,
                "artifact_hashes": {**item["artifact_hashes"], **hash_values},
            }
        for name in primary_backends:
            replace_values(backend_nodes[name], {"model_id": model_id})
            expected_backends[name] = {**backends[name], "model_id": model_id}
        rendered = text
        for (first, last), value in sorted(replacements.items(), reverse=True):
            rendered = rendered[:first] + value + rendered[last:]
        expected = {
            **raw,
            "vlm": {**raw["vlm"], "providers": expected_descriptors},
            "vlm_backends": expected_backends,
        }
        if load_profile_yaml(rendered) != expected:
            raise VastHostError("VLM registry retargeting changed an independent profile field")
        return rendered
    except VastHostError:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, yaml.YAMLError) as error:
        raise VastHostError("profile VLM registry could not be retargeted") from error


def _validate_retargeted_profile(text: str) -> str:
    """Refuse any selected backend whose model mirror the host renderer cannot retarget."""
    import yaml

    from image_correction.config import CountVerificationSettings, load_profile_yaml
    from image_correction.vlm_backends import (
        VlmBackendDefinition,
        VlmRoleBackendsSettings,
        role_bound,
    )

    try:
        raw = load_profile_yaml(text)
        bindings = VlmRoleBackendsSettings.model_validate(raw["vlm_role_backends"])

        def require_mirror(role: str, model: str) -> None:
            names = role_bound(bindings, role)
            if names is None:
                return
            backend = VlmBackendDefinition.model_validate(raw["vlm_backends"][names[0]])
            if backend.model_id != model:
                raise VastHostError(
                    f"derived VLM profile is unsupported after retargeting {role}'s model mirror"
                )

        if raw.get("correction") is not None:
            require_mirror("edit_verifier", raw["verification"]["model_id"])
        generation = raw.get("generation_pipeline") or {}
        if (
            generation.get("enabled")
            and generation.get("named_claude_verification") is None
            and generation.get("generation_verifier") is None
        ):
            require_mirror("generation_verifier", raw["verification"]["model_id"])
        count = CountVerificationSettings.model_validate(raw["count_verification"])
        if count.local_vlm is not None:
            if count.source_counter() == "vlm":
                require_mirror("count_source", count.local_vlm.model_id)
            elif count.sam is not None and count.sam.concept_provider_id == "local":
                require_mirror("sam_concept", count.local_vlm.model_id)
    except VastHostError:
        raise
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        raise VastHostError("derived VLM profile is unsupported after retargeting") from error
    return text


_VLM_BASE_URL_PATTERN = re.compile(r"^  - url: https?://[^/:\s]+:(\d+)(?:/\S*)?$", re.MULTILINE)


def _vlm_port(base_text: str) -> int:
    """Port of the managed VLM endpoint in the base profile's ``vision`` block."""

    try:
        begin = base_text.index("\nvision:\n")
        block = base_text[begin : base_text.index("\nsegmentation:\n", begin)]
    except ValueError as error:
        raise VastHostError("base profile has no vision block") from error
    matches = _VLM_BASE_URL_PATTERN.findall(block)
    if len(matches) != 1:
        raise VastHostError("base profile vision.endpoints needs exactly one explicit port")
    return int(matches[0])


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
    vlm_port = _vlm_port(base_text)
    flags = profile.runtime_flags
    clashing = sorted(
        name
        for name, port in (
            ("sglang_port", flags.sglang_port),
            ("sglang_proxy_port", flags.sglang_proxy_port),
            ("vllm_port", flags.vllm_port),
            ("embedding_port", profile.embedding_port),
        )
        if port == vlm_port
    )
    if clashing:
        raise VastHostError(
            f"host ports {clashing} equal the VLM port {vlm_port} of the base profile"
        )
    chosen = model_id or profile.vlm.model_id
    try:
        identity = approved_vlm_gguf_identity(chosen)
    except ValueError as error:
        raise VastHostError("VLM model id is not a registered identity") from error
    if identity.additional_parts:
        raise VastHostError("split VLM measurements require their own sizing and profile")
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
    # The verifier is the host's selected VLM: one source of truth for its identity.
    text = _replace_block_values(
        text, "\nverification:\n", "\nservice_profile:", {"model_id": identity.model_id}, "  "
    )
    # Decision 659: the count block's own local VLM is the same host VLM (it was the verifier
    # before the split), so its model id follows the host identity too.
    count_start = text.find("\ncount_verification:\n")
    if count_start < 0:
        raise VastHostError("profile block 'count_verification:' was not found")
    text = text[:count_start] + _replace_block_values(
        text[count_start:],
        "\n  local_vlm:",
        "\n  sam:",
        {"model_id": identity.model_id},
        "    ",
    )
    hashes_values = {
        "checkpoint": identity.model_sha256,
        "projector": identity.projector_sha256,
    }
    text = _retarget_primary_vlm_registry(text, identity.model_id, descriptor_values, hashes_values)
    # The knowledge embedding block is a client of the embedding service (decision 426) and
    # carries no dtype; the host's dtype lives in the service profile rendered below.
    profile_name = f"dev_vast_{profile.host_id.replace('-', '_')}"
    if text.count("\nprofile: dev_gemini_8gb\n") != 1:
        raise VastHostError("base profile name line did not match exactly once")
    return _validate_retargeted_profile(
        text.replace("\nprofile: dev_gemini_8gb\n", f"\nprofile: {profile_name}\n")
    )


_EMBEDDING_CLIENT_START = "\n  embedding:\n    provider: openai_embeddings\n"
_EMBEDDING_CLIENT_END = "\n  embedding_service:\n"
_EMBEDDING_CLIENT_URL = re.compile(r"^    - url: http://([^/:\s]+):(\d+)(?:/\S*)?$", re.MULTILINE)
_EMBEDDING_CLIENT_KEY = re.compile(
    r"^    service_api_key_file: (\./\.secrets/[A-Za-z0-9._-]+)$", re.M
)


_ENGINE_IDENTITY = re.compile(r"^    family: (\w+)\n    model: (\S+)$", re.MULTILINE)


def _embedding_pair_identity(text: str, start: str, end: str, label: str) -> tuple[str, str]:
    """``(family, model)`` of one embedding block, so client and service can be compared."""

    try:
        begin = text.index(start)
        block = text[begin : text.index(end, begin)]
    except ValueError as error:
        raise VastHostError(f"{label} has no embedding block") from error
    matches = _ENGINE_IDENTITY.findall(block)
    if len(matches) != 1:
        raise VastHostError(f"{label} embedding block needs exactly one family and model")
    family, model = matches[0]
    return family, model


def _embedding_client(base_text: str) -> tuple[int, str]:
    """Port and key file of the base profile's loopback ``knowledge.embedding`` client."""

    try:
        begin = base_text.index(_EMBEDDING_CLIENT_START)
        block = base_text[begin : base_text.index(_EMBEDDING_CLIENT_END, begin)]
    except ValueError as error:
        raise VastHostError("base profile has no openai_embeddings knowledge client") from error
    urls = _EMBEDDING_CLIENT_URL.findall(block)
    keys = _EMBEDDING_CLIENT_KEY.findall(block)
    if len(urls) != 1 or len(keys) != 1:
        raise VastHostError("base profile knowledge.embedding needs one loopback endpoint and key")
    host, port = urls[0]
    if host != LOOPBACK_HOST:
        raise VastHostError("the knowledge embedding client must reach the loopback service")
    return int(port), keys[0]


def _single_match(pattern: str, text: str, label: str) -> re.Match[str]:
    matches = list(re.finditer(pattern, text, re.MULTILINE))
    if len(matches) != 1:
        raise VastHostError(f"embedding service profile key {label} matched {len(matches)} times")
    return matches[0]


def render_vast_embedding_profile(service_text: str, base_text: str, profile: HostProfile) -> str:
    """Derive the host's embedding service profile from ``configs/services/embedding.example.yaml``.

    Decision 426 moved the embedding model out of ``dev.yaml`` into its own service, so the
    host's dtype (user decision 222: bfloat16; the Qwen3-VL-Embedding-2B example is bfloat16
    too, decision 560) lives in this standalone ``embedding`` section, not in the dev-derived
    profile. Overrides, and nothing else: ``engine.dtype``; the GPU index (``gpu_ids`` and its
    budget key); and the loopback pairing of an SSH-tunnelled service (decision 265: the tunnel
    is the encrypted channel, the key stays required): ``api.bind_host`` loopback, the host
    port, no remote bind, no service TLS, and the inbound key equal to the key file of the
    base profile's knowledge client. The client port must equal the host port (refused otherwise).
    """

    if "\r\n" in service_text or "\r\n" in base_text:
        raise VastHostError("base profiles must use LF line endings")
    client_port, client_key = _embedding_client(base_text)
    if client_port != profile.embedding_port:
        raise VastHostError(
            f"derived_profile.embedding_port {profile.embedding_port} differs from the "
            f"knowledge client port {client_port} of the base profile"
        )
    gpu = str(profile.embedding_gpu_id)
    text = _replace_block_values(
        service_text,
        "\nembedding:\n  engine:\n",
        "\n  api:\n",
        {"dtype": profile.embedding_dtype},
        "    ",
    )
    ids = _single_match(r"^      gpu_ids: \[(\d+)\]$", text, "gpu_ids")
    budget = _single_match(
        r"^      gpu_vram_budget_bytes:\n        (\d+): (\d+)\n(?=      \w)",
        text,
        "gpu_vram_budget_bytes",
    )
    if ids.group(1) != budget.group(1):
        raise VastHostError("embedding service profile gpu_ids and budget key disagree")
    text = text.replace(ids.group(0), f"      gpu_ids: [{gpu}]", 1)
    text = text.replace(
        budget.group(0),
        f"      gpu_vram_budget_bytes:\n        {gpu}: {budget.group(2)}\n",
        1,
    )
    api_values = {
        "bind_host": LOOPBACK_HOST,
        "port": str(profile.embedding_port),
        "allow_remote_bind": "false",
        "inbound_api_key_file": client_key,
    }
    text = _replace_block_values(text, "\n  api:\n", "\n    tls:\n", api_values, "    ")
    tls_values = {"mode": "none", "certificate_file": "null", "private_key_file": "null"}
    text = _replace_block_values(
        text, "\n    tls:\n", "\n    server_header_enabled:", tls_values, "      "
    )
    # One embedding model on the host (decision 560): the knowledge client must name the
    # family and model the rendered service serves. Checked after the structural renders so a
    # malformed service profile keeps its own refusal message.
    client_identity = _embedding_pair_identity(
        base_text, _EMBEDDING_CLIENT_START, _EMBEDDING_CLIENT_END, "base profile knowledge"
    )
    service_identity = _embedding_pair_identity(
        service_text, "\nembedding:\n  engine:\n", "\n  api:\n", "embedding service profile"
    )
    if client_identity != service_identity:
        raise VastHostError(
            "the knowledge embedding client and the embedding service profile name different "
            "embedding models"
        )
    name = f"dev_vast_{profile.host_id.replace('-', '_')}_embedding"
    if text.count("\nprofile: embedding_service_example\n") != 1:
        raise VastHostError("embedding service profile name line did not match exactly once")
    return text.replace("\nprofile: embedding_service_example\n", f"\nprofile: {name}\n")


# ---------------------------------------------------------------------------------------
# Process control, watcher and step runner
# ---------------------------------------------------------------------------------------


def runner_stop_grace(vram: VramPolicy) -> float:
    """Seconds the plan runner waits for a step's process group before it is killed.

    A serve step is a bash script whose own cleanup trap stops its key proxy and its server,
    each with ``terminate_grace_seconds``, then waits for the VRAM watcher. The runner's wait
    must exceed that whole sequence, or its SIGKILL would land on the script mid-cleanup and
    leave the server group (its own session) running with the VRAM held.
    """

    return (
        SCRIPT_STOP_GROUPS * vram.terminate_grace_seconds
        + vram.watch_interval_seconds
        + STEP_STOP_SLACK_SECONDS
    )


def _group_exists(pgid: int) -> bool:
    """True while any process of group ``pgid`` exists (a leader that exited does not end it)."""

    if sys.platform == "win32":  # pragma: no cover - exercised only on non-POSIX hosts
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def terminate_process_group(
    process: subprocess.Popen[bytes], *, grace_seconds: float, poll_seconds: float
) -> None:
    """Stop a child and its whole group: SIGTERM, wait, then SIGKILL (Windows: terminate, kill).

    The wait ends when the *group* is empty, not when the leader exits: a leader that obeys
    SIGTERM can leave a member that ignores it, and that member still holds the GPU memory.
    Whatever is left after the grace period receives SIGKILL.
    """

    if sys.platform == "win32":  # pragma: no cover - exercised only on non-POSIX hosts
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=grace_seconds)
            return
        except subprocess.TimeoutExpired:
            process.kill()
        process.wait(timeout=grace_seconds)
        return
    if process.poll() is not None and not _group_exists(process.pid):
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGTERM)
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        # poll() reaps the leader so that a zombie does not keep the group alive.
        process.poll()
        if not _group_exists(process.pid):
            break
        time.sleep(min(poll_seconds, max(0.0, deadline - time.monotonic())))
    if _group_exists(process.pid):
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
        sleep(profile.vram.watch_interval_seconds)


# protocol-bound: nvidia-smi CSV query for the processes that hold GPU memory.
NVIDIA_SMI_COMPUTE_APPS_QUERY = "pid,used_memory"
_COMPUTE_APP_ROW = re.compile(r"^\s*(\d+)\s*,\s*(\d+)\s*$")


def query_compute_apps(runner: CommandRunner = default_runner) -> tuple[int, ...]:
    """Return the pids nvidia-smi lists as compute processes; an unreadable row is an error."""

    code, output = runner(
        [
            "nvidia-smi",
            f"--query-compute-apps={NVIDIA_SMI_COMPUTE_APPS_QUERY}",
            "--format=csv,noheader,nounits",
        ]
    )
    if code != 0:
        raise VastHostError("nvidia-smi could not list the compute processes")
    pids: list[int] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        match = _COMPUTE_APP_ROW.match(line)
        if match is None:
            raise VastHostError("nvidia-smi listed a compute process row that cannot be parsed")
        pids.append(int(match.group(1)))
    return tuple(pids)


def wait_gpu_released(
    profile: HostProfile, runner: CommandRunner, *, sleep: Callable[[float], None] = time.sleep
) -> tuple[bool, int, tuple[int, ...]]:
    """Wait until memory is idle and no compute process remains; return (released, MiB, pids).

    Idle memory alone does not prove the owning process is gone (a process can hold a context
    with little memory), and a process list alone does not prove the memory came back, so a
    release needs both.
    """

    deadline = time.monotonic() + profile.vram.release_wait_seconds
    while True:
        used = max(gpu.memory_used_mib for gpu in query_gpus(runner))
        apps = query_compute_apps(runner)
        if used <= profile.vram.idle_used_limit_mib and not apps:
            return True, used, apps
        if time.monotonic() >= deadline:
            return False, used, apps
        sleep(profile.vram.watch_interval_seconds)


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


@dataclass(slots=True)
class _RunningFetch:
    step: StepSpec
    started_at: str
    began: float
    log: str
    process: subprocess.Popen[bytes] | None = None
    ready: threading.Event = field(default_factory=threading.Event, init=False)
    _stop_ready: threading.Event = field(default_factory=threading.Event, init=False)
    _state_lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _observed: bool = field(default=False, init=False)
    _stop_requested: bool = field(default=False, init=False)
    cancelled: bool = field(default=False, init=False)

    def retire_unlaunched(self) -> None:
        self.ready.set()
        self._stop_ready.set()

    def wait(
        self,
        halt: Callable[[str | None, BaseException | None], None],
        deadline: DeadlineGuard | None,
    ) -> tuple[int | None, float]:
        self.ready.wait()
        if self.process is None:
            return None, 0.0
        code: int | None
        try:
            code = _wait_for_plan_step(self.process, self.step, self.began, deadline)
        except subprocess.TimeoutExpired:
            code = None
        except BaseException as error:
            halt(None, error)
            raise
        with self._state_lock:
            self._observed = True
            if code is None:
                self._stop_requested = True
            self._stop_ready.set()
        if self.step.blocking and code != 0 and not self.cancelled:
            halt(self.step.step_id, None)
        return code, time.monotonic() - self.began

    def cancel(self) -> None:
        with self._state_lock:
            if not self._observed:
                self.cancelled = True
                self._stop_requested = True
                self._stop_ready.set()

    def stop(
        self,
        terminate: Callable[[subprocess.Popen[bytes]], None],
        halt: Callable[[str | None, BaseException | None], None],
    ) -> float:
        self._stop_ready.wait()
        with self._state_lock:
            process = self.process if self._stop_requested else None
        if process is not None:
            try:
                terminate(process)
            except BaseException as error:
                halt(None, error)
                raise
        return time.monotonic() - self.began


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
    if phase is not None and only:
        # An explicit id outside the requested phase would otherwise select nothing silently.
        outside = sorted(
            step.step_id for step in profile.steps if step.step_id in only and step.phase != phase
        )
        if outside:
            raise VastHostError(f"step ids {outside} are not in phase {phase!r}")
    return tuple(
        step
        for step in profile.steps
        if (phase is None or step.phase == phase) and (not only or step.step_id in only)
    )


def _execution_groups(
    steps: Sequence[StepSpec], fetch_jobs: int
) -> Iterator[tuple[tuple[StepSpec, ...], int]]:
    for (grouped, _), members in groupby(
        steps,
        key=lambda step: (step.parallel_group is not None, step.parallel_group or step.step_id),
    ):
        group = tuple(members)
        # Zero is the bootstrap protocol's unlimited capacity for the selected fetches.
        yield group, min(fetch_jobs or len(group), len(group)) if grouped else 1


def schedule_table(steps: Sequence[StepSpec], *, fetch_jobs: int) -> list[dict[str, Any]]:
    """Estimate when each step starts as runner slots become available."""

    clock = 0.0
    rows: list[dict[str, Any]] = []
    for group, capacity in _execution_groups(steps, fetch_jobs):
        slots = [clock] * capacity
        for member in group:
            start = slots[0]
            end = start + member.minutes
            heapq.heapreplace(slots, end)
            rows.append(
                {
                    "id": member.step_id,
                    "phase": member.phase,
                    "start_minute": round(start, 1),
                    "end_minute": round(end, 1),
                    "title": member.title,
                    "gpu": member.gpu,
                    "fallback": member.fallback,
                    "parallel_group": member.parallel_group,
                }
            )
        clock = max(slots)
    return rows


def total_minutes(steps: Sequence[StepSpec], *, fetch_jobs: int) -> float:
    """Total wall-clock estimate with the configured fetch capacity."""

    rows = schedule_table(steps, fetch_jobs=fetch_jobs)
    return max((float(row["end_minute"]) for row in rows), default=0.0)


@dataclass(frozen=True, slots=True)
class DeadlineGuard:
    """Wall-clock budget of the rental: a step whose estimate no longer fits is not started.

    ``reserve_minutes`` of the deadline stay free for the evidence transfer and the teardown
    (decision 505: the deadline is all-in), so a step must fit before ``deadline - reserve``.
    """

    started_at_epoch: float
    deadline_minutes: float
    clock: Callable[[], float] = time.time
    reserve_minutes: float = 0.0
    hard_cutoff: bool = False

    def elapsed_minutes(self) -> float:
        return (self.clock() - self.started_at_epoch) / 60.0

    def work_remaining_seconds(self) -> float:
        return (self.deadline_minutes - self.reserve_minutes - self.elapsed_minutes()) * 60.0

    def refusal(self, step: StepSpec) -> str | None:
        """Return the ``not_run`` reason when the step estimate exceeds the remaining time."""

        elapsed = self.elapsed_minutes()
        limit = self.deadline_minutes - self.reserve_minutes
        if elapsed + step.minutes > limit:
            return (
                f"deadline:elapsed={elapsed:.1f}m+estimate={step.minutes:.1f}m>limit={limit:.1f}m"
            )
        return None


def _wait_for_plan_step(
    process: subprocess.Popen[bytes], step: StepSpec, began: float, deadline: DeadlineGuard | None
) -> int:
    timeout = step.timeout_minutes * 60.0
    if deadline is not None and deadline.hard_cutoff:
        timeout = min(timeout - (time.monotonic() - began), deadline.work_remaining_seconds())
        if timeout <= 0.0:
            raise subprocess.TimeoutExpired(step.command, 0.0)
    return process.wait(timeout=timeout)


def unselected_dependencies(steps: Sequence[StepSpec]) -> dict[str, tuple[str, ...]]:
    """Per step, the dependencies that are not part of the selection (``--only`` ignores them)."""

    selected = {step.step_id for step in steps}
    return {
        step.step_id: tuple(dep for dep in step.depends_on if dep not in selected)
        for step in steps
        if any(dep not in selected for dep in step.depends_on)
    }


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
    deadline: DeadlineGuard | None = None,
    cut_ids: frozenset[str] = frozenset(),
    ignore_unselected_dependencies: bool = False,
) -> list[StepResult]:
    """Run ordered steps and bounded fetch groups with per-step outcomes.

    A blocking step that fails or a heavy runtime that does not release VRAM stops every later
    GPU step (``not_run: previous_runtime_not_released``): there is no debugging on the host.
    A blocking fetch failure also cancels its in-flight peers and stops the rest of the plan.
    A step named in ``cut_ids`` is ``not_run: cut_order``; with a ``deadline`` a step whose
    estimate no longer fits the remaining rental time is ``not_run: deadline:...`` (a later,
    shorter step may still run). Neither applies to a dry run, which lists every command.
    With ``ignore_unselected_dependencies`` (the ``--only`` form) a dependency that is not among
    ``steps`` does not gate its dependent: the operator named the step to rerun it, and the
    steps outside the selection ran in an earlier invocation.
    """

    cap = effective_cap_bytes(profile.vram.budget_bytes, physical_mib, profile.vram.headroom_mib)
    grace = runner_stop_grace(profile.vram)
    selected = {step.step_id for step in steps}
    results: dict[str, StepResult] = {}
    outcome_by_id: dict[str, str] = {}
    gpu_blocked: str | None = None

    def record(step_id: str, outcome: str, reason: str, **extra: Any) -> None:
        results[step_id] = StepResult(step_id, outcome, reason, **extra)
        outcome_by_id[step_id] = outcome

    def prepare(step: StepSpec) -> list[str] | None:
        finish = partial(record, step.step_id)
        gating = (
            [dep for dep in step.depends_on if dep in selected]
            if ignore_unselected_dependencies
            else step.depends_on
        )
        failed_dependency = next(
            (dep for dep in gating if outcome_by_id.get(dep, "not_run") != "passed"), None
        )
        if failed_dependency is not None:
            finish("not_run", f"dependency_{failed_dependency}_not_passed")
            return None
        if step.gpu and gpu_blocked is not None:
            finish("not_run", gpu_blocked)
            return None
        if not dry_run:
            if step.step_id in cut_ids:
                finish("not_run", "cut_order")
                return None
            refusal = deadline.refusal(step) if deadline is not None else None
            if refusal is not None:
                finish("not_run", refusal)
                return None
        try:
            argv = format_command(step.command, context)
            required = format_command([*step.requires_files, *step.requires_credentials], context)
            missing = [
                relative for relative in required if not resolve_in_root(root, relative).exists()
            ]
            approvals = format_command(step.requires_source_approvals, context)
            unapproved = [
                relative for relative in approvals if not resolve_in_root(root, relative).exists()
            ]
        except VastHostError as error:
            finish("failed", f"invalid_step_definition:{error}")
            return None
        if dry_run:
            note = f" [missing_input:{','.join(sorted(missing))}]" if missing else ""
            if unapproved:
                note += f" [source_approval_missing:{','.join(sorted(unapproved))}]"
            finish("not_run", "dry_run:" + " ".join(argv) + note)
            # A dry run lists every later step's command too instead of cascading dependency skips.
            outcome_by_id[step.step_id] = "passed"
            return None
        if missing:
            finish("not_run", "missing_input:" + ",".join(sorted(missing)))
            return None
        if unapproved:
            finish("not_run", "source_approval_missing:" + ",".join(sorted(unapproved)))
            return None
        return argv

    def spawn(argv: list[str], log: BinaryIO) -> subprocess.Popen[bytes]:
        return popen(
            argv,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def stop(process: subprocess.Popen[bytes]) -> None:
        terminate_process_group(
            process, grace_seconds=grace, poll_seconds=profile.vram.watch_interval_seconds
        )

    def run_fetches(group: tuple[StepSpec, ...], capacity: int) -> str | None:
        admission = threading.Lock()
        active: dict[
            str, tuple[_RunningFetch, Future[tuple[int | None, float]], Future[float]]
        ] = {}
        pending = iter(group)
        blocked: str | None = None
        fatal: BaseException | None = None

        def halt(step_id: str | None, error: BaseException | None) -> None:
            nonlocal blocked, fatal
            with admission:
                first = blocked is None and fatal is None
                if first and step_id is not None:
                    blocked = f"blocking_step_{step_id}_failed"
                if fatal is None and error is not None:
                    fatal = error
                peers = tuple(active.values()) if first else ()
            for child, _, _ in peers:
                child.cancel()

        def record_fetch(
            child: _RunningFetch, waiter: Future[tuple[int | None, float]], stopper: Future[float]
        ) -> None:
            code, elapsed = waiter.result()
            stopped_at = stopper.result()
            if child.cancelled:
                assert blocked is not None
                record(
                    child.step.step_id,
                    "not_run",
                    blocked,
                    started_at=child.started_at,
                    elapsed_seconds=max(elapsed, stopped_at),
                    log=child.log,
                )
                return
            reason = "timeout" if code is None else f"exit_code_{code}"
            record(
                child.step.step_id,
                "passed" if code == 0 else "failed",
                "ok" if code == 0 else reason,
                started_at=child.started_at,
                elapsed_seconds=max(elapsed, stopped_at) if code is None else elapsed,
                log=child.log,
            )

        with (
            ThreadPoolExecutor(max_workers=capacity) as waiters,
            ThreadPoolExecutor(max_workers=capacity) as stoppers,
        ):

            def launch_fetch(step: StepSpec, argv: list[str]) -> None:
                log_path = run_dir / f"{step.step_id}.log"
                child = _RunningFetch(
                    step, datetime.now(UTC).isoformat(), time.monotonic(), log_path.name
                )
                try:
                    log = log_path.open("xb")
                except OSError:
                    record(step.step_id, "failed", "start_failed", started_at=child.started_at)
                    return
                attempted = False
                reason: str | None = None
                try:
                    with log as output:
                        # Reserve both workers before spawn. Either can be woken without the
                        # coordinator even if it is inside the next member's Popen.
                        waiter = waiters.submit(child.wait, halt, deadline)
                        stopper = stoppers.submit(child.stop, stop, halt)
                        refusal = deadline.refusal(step) if deadline is not None else None
                        with admission:
                            reason = blocked or refusal
                            if reason is None and fatal is None:
                                active[step.step_id] = (child, waiter, stopper)
                                attempted = True
                                try:
                                    child.process = spawn(argv, output)
                                except OSError:
                                    pass
                                finally:
                                    if child.process is None:
                                        del active[step.step_id]
                                    else:
                                        child.ready.set()
                except BaseException as error:
                    halt(None, error)
                    raise
                finally:
                    if child.process is None:
                        child.retire_unlaunched()
                    if not attempted:
                        log_path.unlink(missing_ok=True)
                if reason is not None:
                    record(step.step_id, "not_run", reason)
                elif attempted and child.process is None:
                    record(
                        step.step_id,
                        "failed",
                        "start_failed",
                        started_at=child.started_at,
                        log=child.log,
                    )

            try:
                while True:
                    with admission:
                        if blocked is not None or fatal is not None:
                            break
                    for step_id, receipts in tuple(active.items()):
                        _, waiter, stopper = receipts
                        # An observed expiry does not free a slot until the stop has joined.
                        if waiter.done() and stopper.done():
                            with admission:
                                if blocked is not None or fatal is not None:
                                    break
                                del active[step_id]
                            record_fetch(*receipts)

                    if len(active) < capacity:
                        step = next(pending, None)
                        if step is not None:
                            argv = prepare(step)
                            if argv is not None:
                                launch_fetch(step, argv)
                            result = results.get(step.step_id)
                            if step.blocking and result is not None and result.outcome == "failed":
                                halt(step.step_id, None)
                            continue
                    if not active:
                        break
                    unfinished: list[Future[Any]] = [
                        future
                        for _, waiter, stopper in active.values()
                        for future in (waiter, stopper)
                        if not future.done()
                    ]
                    wait(unfinished, return_when=FIRST_COMPLETED)
            except BaseException as error:
                halt(None, error)

        if fatal is not None:
            raise fatal
        for receipts in active.values():
            record_fetch(*receipts)
        if blocked is not None:
            for step in pending:
                record(step.step_id, "not_run", blocked)
        return blocked

    def run_step(step: StepSpec) -> None:
        nonlocal gpu_blocked
        argv = prepare(step)
        if argv is None:
            return
        finish = partial(record, step.step_id)
        if deadline is not None and deadline.hard_cutoff:
            refusal = deadline.refusal(step)
            if refusal is not None:
                finish("not_run", refusal)
                return
        log_path = run_dir / f"{step.step_id}.log"
        started = datetime.now(UTC).isoformat()
        begin = time.monotonic()
        overrun: list[int] = []
        watcher: VramWatcher | None = None
        try:
            with log_path.open("wb") as log:
                process = spawn(argv, log)
        except OSError:
            finish("failed", "start_failed", started_at=started, log=log_path.name)
            return
        if step.gpu:

            def on_overrun(used: int) -> None:
                overrun.append(used)
                stop(process)

            watcher = VramWatcher(
                cap_bytes=cap,
                interval_seconds=profile.vram.watch_interval_seconds,
                sample=lambda: max(g.memory_used_mib for g in query_gpus(runner)),
                on_overrun=on_overrun,
            )
            watcher.start()
        try:
            code = _wait_for_plan_step(process, step, begin, deadline)
            timed_out = False
        except subprocess.TimeoutExpired:
            stop(process)
            code, timed_out = -1, True
        finally:
            if watcher is not None:
                watcher.stop()
                watcher.join(timeout=grace)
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
        if results[step.step_id].outcome == "failed" and step.blocking:
            gpu_blocked = gpu_blocked or f"blocking_step_{step.step_id}_failed"

    blocked = None
    for group, capacity in _execution_groups(steps, profile.fetch_jobs):
        if blocked is not None:
            for step in group:
                record(step.step_id, "not_run", blocked)
        elif group[0].parallel_group is not None and not dry_run:
            blocked = run_fetches(group, capacity)
        else:
            for step in group:
                run_step(step)
    return [results[step.step_id] for step in steps]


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
    if getattr(args, "dry_run", False):
        return profile.gpu.physical_vram_mib
    try:
        return query_gpus()[0].memory_total_mib
    except VastHostError:
        return profile.gpu.physical_vram_mib


def _cmd_preflight(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    probes = Probes()
    results = run_preflight(
        profile,
        Path(args.project_root),
        probes,
        gpus=_gpus_for_cli(args),
        check_tools=not args.skip_tools,
    )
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
    embedding_base = resolve_in_root(root, args.embedding_base_config)
    embedding_output = resolve_in_root(root, args.embedding_output)
    for generated in (output, embedding_output):
        if generated.parent.name != "evaluation" or not generated.name.endswith(".local.yaml"):
            raise VastHostError("generated profile must be configs/evaluation/*.local.yaml")
    if output == embedding_output:
        raise VastHostError("the dev-derived and embedding profiles need different output files")
    weights, projector = registry_weight_bytes(profile.vlm.model_id)
    physical = _physical_mib(profile, args)
    plan = plan_residency(
        profile, root, physical_mib=physical, weights_bytes=weights, projector_bytes=projector
    )
    if not plan["vlm_fits"]:
        raise VastHostError("the VLM estimate exceeds the VRAM cap; refusing to write a profile")
    base_text = base.read_text(encoding="utf-8")
    # Both texts are rendered before either file is written: a refusal leaves no partial pair.
    rendered = {
        output: render_vast_profile(base_text, profile),
        embedding_output: render_vast_embedding_profile(
            embedding_base.read_text(encoding="utf-8"), base_text, profile
        ),
    }
    for path, text in rendered.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    print(f"wrote {args.output}")
    print(f"wrote {args.embedding_output}")
    return 0


def _cmd_steps(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    steps = select_steps(profile, phase=args.phase, only=args.only or ())
    if args.group is not None:
        steps = tuple(step for step in steps if step.parallel_group == args.group)
    if args.blocking is not None:
        want = args.blocking == "yes"
        steps = tuple(step for step in steps if step.blocking == want)
    if args.ids:
        for step in steps:
            print(step.step_id)
        return 0
    rows = schedule_table(steps, fetch_jobs=profile.fetch_jobs)
    total = total_minutes(steps, fetch_jobs=profile.fetch_jobs)
    if args.format == "json":
        _print_json(
            {
                "total_minutes": total,
                "deadline_minutes": profile.session.deadline_minutes,
                "finish_reserve_minutes": profile.session.finish_reserve_minutes,
                "cut_order": list(profile.session.cut_order),
                "steps": rows,
            }
        )
        return 0
    for row in rows:
        group = f" ||{row['parallel_group']}" if row["parallel_group"] else ""
        print(
            f"t+{row['start_minute']:>6}..{row['end_minute']:>6} min  {row['phase']:9} "
            f"{row['id']:30} {row['title']}{group}  [fallback: {row['fallback']}]"
        )
    print(
        f"total estimate: {total:.0f} min (deadline {profile.session.deadline_minutes:.0f} min, "
        f"{profile.session.finish_reserve_minutes:.0f} min kept for transfer and teardown)"
    )
    print("cut order (first cut first): " + ", ".join(profile.session.cut_order))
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
        "embedding_config": args.embedding_config,
        "host_profile": args.host_profile,
        "build_jobs": str(profile.llama_build_jobs),
        "cuda_architecture": profile.gpu.cuda_architecture,
    }
    context.update(profile.inputs)
    context.update(profile.prompts)
    return context


# Protocol-bound: the shared marker path and exact on-disk rental origin record.
SESSION_START_FILE = ".cache/vast/rental-origin"
_LEGACY_SESSION_START_FILE = ".tmp/vast/session-start"
_RENTAL_EPOCH_PATTERN = re.compile(r"[1-9][0-9]{8,11}")
_BOOT_ID_PATTERN = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_RENTAL_ORIGIN_VERSION = "vast-rental-origin-v2"
_RENTAL_ORIGIN_RECORD = re.compile(
    rf"{_RENTAL_ORIGIN_VERSION} ([1-9][0-9]{{8,11}}) ({_BOOT_ID_PATTERN}) "
    r"([0-9]{1,18}) ([0-9]{1,18})\n"
)
_MAX_RENTAL_ORIGIN_BYTES = len(_RENTAL_ORIGIN_VERSION) + 1 + 12 + 1 + 36 + 1 + 18 + 1 + 18 + 1
_MILLISECONDS_PER_SECOND = 1000
# Safety-bound: the approved L40S gate cannot take the compatibility clock path.
_L40S_GATE_HOST_ID = "vast-l40s"
_L40S_GPU_NAME = "l40s"


def rental_origin_required(profile: HostProfile) -> bool:
    return (
        profile.host_id == _L40S_GATE_HOST_ID
        or _L40S_GPU_NAME in profile.gpu.name_contains.casefold()
    )


def parse_rental_start_epoch(text: str, *, now: float) -> int:
    """Validate a canonical decimal Unix epoch supplied by the rental operator."""

    if _RENTAL_EPOCH_PATTERN.fullmatch(text) is None:
        raise VastHostError("the rental start must be an integer Unix epoch in seconds")
    started = int(text)
    if started > now:
        raise VastHostError("the rental start lies in the future")
    return started


def _boot_identity() -> str:
    """Read the current Linux boot identifier. Unknown continuity cannot authorize a rental."""

    try:
        with Path("/proc/sys/kernel/random/boot_id").open("rb") as handle:
            boot_id = handle.read(38).decode("ascii").removesuffix("\n")
    except (OSError, UnicodeError) as error:
        raise VastHostError("the rental host boot identity is unavailable") from error
    if re.fullmatch(_BOOT_ID_PATTERN, boot_id) is None:
        raise VastHostError("the rental host boot identity is invalid")
    return boot_id


def _boot_seconds() -> float:
    try:
        # CLOCK_BOOTTIME also counts suspend, which consumes rental time.
        posix_time = vars(time)
        return float(posix_time["clock_gettime"](posix_time["CLOCK_BOOTTIME"]))
    except (KeyError, OSError) as error:
        raise VastHostError("the rental host boot clock is unavailable") from error


@dataclass(frozen=True, slots=True)
class _RentalOrigin:
    epoch: int
    boot_id: str
    boot_ms: int
    elapsed_ms: int

    def record(self) -> bytes:
        return (
            f"{_RENTAL_ORIGIN_VERSION} {self.epoch} {self.boot_id} "
            f"{self.boot_ms} {self.elapsed_ms}\n"
        ).encode("ascii")

    def elapsed(self, boot: float) -> float:
        current_ms = math.floor(boot * _MILLISECONDS_PER_SECOND)
        if self.boot_id != _boot_identity() or current_ms < self.boot_ms:
            raise VastHostError("the recorded rental boot continuity could not be verified")
        return (current_ms - self.boot_ms + self.elapsed_ms) / _MILLISECONDS_PER_SECOND


def parse_rental_boot_sample(text: str) -> tuple[str, int]:
    match = re.fullmatch(rf"({_BOOT_ID_PATTERN}):([0-9]{{1,18}})", text)
    if match is None:
        raise VastHostError("the staging rental boot sample is invalid")
    return match[1], int(match[2])


def _cmd_rental_boot_sample(_args: argparse.Namespace) -> int:
    print(f"{_boot_identity()}:{math.floor(_boot_seconds() * _MILLISECONDS_PER_SECOND)}")
    return 0


def _read_rental_start(path: Path) -> _RentalOrigin:
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_RENTAL_ORIGIN_BYTES + 1)
    except FileNotFoundError as error:
        raise VastHostError(
            "the explicit rental start marker is missing; stage the rental first"
        ) from error
    except OSError as error:
        raise VastHostError("the rental start marker could not be read") from error
    match = _RENTAL_ORIGIN_RECORD.fullmatch(raw.decode("ascii", errors="replace"))
    if match is None:
        raise VastHostError("the rental start marker is not a boot-bound rental origin")
    return _RentalOrigin(int(match[1]), match[2], int(match[3]), int(match[4]))


def _rental_marker_path(root: Path) -> Path:
    path = resolve_in_root(root, SESSION_START_FILE)
    parts = path.relative_to(root.resolve()).parts
    if not parts or parts[0].casefold() in SCRUB_ROOTS:
        raise VastHostError("the rental marker must resolve outside the runtime scrub roots")
    return path


def read_session_start(path: Path, *, now: float) -> float:
    """Epoch seconds of the rental session start; an absent marker means "starts now"."""

    try:
        with path.open("rb") as handle:
            raw = handle.read(33)
    except FileNotFoundError:
        return now
    except OSError as error:
        raise VastHostError("the session start marker could not be read") from error
    text = raw.decode("ascii", errors="replace").strip()
    if not re.fullmatch(r"\d{9,12}", text):
        raise VastHostError("the session start marker is not an epoch-seconds integer")
    started = float(int(text))
    if started > now + 60:
        raise VastHostError("the session start marker lies in the future")
    return started


def _plan_deadline(
    profile: HostProfile,
    root: Path,
    marker: str | None,
    limit: float,
    expected_epoch: str | None = None,
) -> DeadlineGuard:
    strict = rental_origin_required(profile) or expected_epoch is not None
    if strict:
        path = _rental_marker_path(root)
        if marker is not None and resolve_in_root(root, marker) != path:
            raise VastHostError("the live rental requires the staged rental start marker")
        origin = _read_rental_start(path)
        if expected_epoch is not None and expected_epoch != str(origin.epoch):
            raise VastHostError("the rental start marker conflicts with the supplied origin")
        clock = _boot_seconds
        sample = clock()
        started = sample - origin.elapsed(sample)
    else:
        clock = time.time
        started = read_session_start(
            resolve_in_root(root, marker or _LEGACY_SESSION_START_FILE), now=clock()
        )
    return DeadlineGuard(
        started, limit, clock, profile.session.finish_reserve_minutes, hard_cutoff=strict
    )


def select_cut_ids(profile: HostProfile, count: int) -> frozenset[str]:
    """The first ``count`` entries of the profile's cut order (first cut first)."""

    if count < 0 or count > len(profile.session.cut_order):
        raise VastHostError("--cut must be between 0 and the length of session.cut_order")
    return frozenset(profile.session.cut_order[:count])


def measured_rows(steps: Sequence[StepSpec], results: Sequence[StepResult]) -> list[dict[str, Any]]:
    """What the rental measured per step run: wall time against the estimate, peak VRAM.

    The next rental takes its step minutes and VRAM budgets from these rows, not from the
    estimates (PM ruling: unmeasured values are measured on the rental).
    """

    by_id = {step.step_id: step for step in steps}
    rows: list[dict[str, Any]] = []
    for item in results:
        if item.started_at is None:
            continue
        step = by_id[item.step_id]
        rows.append(
            {
                "step": item.step_id,
                "outcome": item.outcome,
                "estimate_minutes": step.minutes,
                "elapsed_minutes": round(item.elapsed_seconds / 60.0, 2),
                "peak_vram_mib": item.peak_vram_mib,
            }
        )
    return rows


def _cmd_run_plan(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    root = Path(args.project_root).resolve()
    stamp = args.run_id or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    run_dir = resolve_in_root(root, f"runs/vast/{stamp}")
    # The plan phase is the default only when no explicit step ids are given.
    phase = args.phase if args.phase is not None else (None if args.only else "plan")
    steps = select_steps(profile, phase=phase, only=args.only or ())
    if args.deadline_minutes is not None and not 0 < args.deadline_minutes <= (
        profile.session.deadline_minutes
    ):
        raise VastHostError(
            "--deadline-minutes must be positive and within session.deadline_minutes"
        )
    limit = (
        args.deadline_minutes
        if args.deadline_minutes is not None
        else profile.session.deadline_minutes
    )
    deadline = (
        None
        if args.dry_run
        else _plan_deadline(profile, root, args.session_start_file, limit, args.rental_start_epoch)
    )
    cut_ids = select_cut_ids(profile, int(args.cut))
    # --only names the steps to (re)run: dependencies outside the selection ran earlier.
    ignore_unselected = bool(args.only)
    ignored = unselected_dependencies(steps) if ignore_unselected else {}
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
        deadline=deadline,
        cut_ids=cut_ids,
        ignore_unselected_dependencies=ignore_unselected,
    )
    report = {
        "schema_version": "vast-plan-report-v1",
        "host_id": profile.host_id,
        "dry_run": bool(args.dry_run),
        "deadline_minutes": limit,
        "finish_reserve_minutes": profile.session.finish_reserve_minutes,
        "elapsed_minutes_at_end": round(deadline.elapsed_minutes(), 1) if deadline else None,
        "cut_ids": sorted(cut_ids),
        "ignored_dependencies": {key: list(value) for key, value in sorted(ignored.items())},
        "results": [{key: getattr(item, key) for key in item.__slots__} for item in results],
        "measured": measured_rows(steps, results),
    }
    for step_id, dependencies in sorted(ignored.items()):
        print(
            f"NOTE     {step_id}: dependencies outside --only not checked: "
            + ", ".join(dependencies)
        )
    for item in results:
        print(f"{item.outcome.upper():8} {item.step_id}: {item.reason}")
    if not args.dry_run:
        with (run_dir / "plan-report.json").open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if (
        deadline is not None
        and deadline.hard_cutoff
        and any(item.reason.startswith("deadline:") for item in results)
    ):
        return 3
    return 0 if all(item.outcome != "failed" for item in results) else 3


def _cmd_gpu_free(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    released, used, apps = wait_gpu_released(profile, default_runner)
    print(f"gpu_used_mib={used} released={str(released).lower()} compute_apps={len(apps)}")
    return 0 if released else 3


def _holder_work_deadline(root: Path, cutoff: str) -> float:
    if _RENTAL_EPOCH_PATTERN.fullmatch(cutoff) is None:
        raise VastHostError("the holder cutoff must be an integer Unix epoch in seconds")
    origin = _read_rental_start(_rental_marker_path(root))
    sample = _boot_seconds()
    return sample + (int(cutoff) - origin.epoch - origin.elapsed(sample))


def _cmd_holder_time(args: argparse.Namespace) -> int:
    limit = _holder_work_deadline(Path(args.project_root).resolve(), args.hold_deadline_epoch)
    remaining = math.floor(limit - _boot_seconds())
    if remaining <= 0:
        raise VastHostError("the rental holder cutoff reached before service start")
    print(remaining)
    return 0


def _cmd_holder_state(args: argparse.Namespace) -> int:
    """Report whether the requested Linux holder has affirmatively exited."""

    if sys.platform != "linux":
        raise VastHostError("holder process state requires a Linux host")
    pid = _positive_int(args.pid, "--pid", maximum=999_999_999)
    state = "running"
    try:
        os.kill(pid, 0)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
        except FileNotFoundError:
            # The holder may have exited between the signal probe and the stat read.
            os.kill(pid, 0)
            raise VastHostError("the holder state could not be read") from None
        prefix, separator, suffix = stat.rpartition(")")
        fields = suffix.split()
        if not prefix.startswith(f"{pid} (") or not separator or not fields:
            raise VastHostError("the holder state is malformed")
        if fields[0] == "Z":
            state = "exited"
    except ProcessLookupError:
        state = "exited"
    except OSError as error:
        raise VastHostError("the holder state could not be verified") from error
    print(f"{pid} {state}")
    return 0


def _cmd_watch(args: argparse.Namespace) -> int:
    """Watch one pid's process group until it exits; kill it when the cap is exceeded."""

    profile = load_host_profile(Path(args.host_profile))
    hold_deadline = None
    if args.hold_deadline_epoch is not None:
        hold_deadline = _holder_work_deadline(
            Path(args.project_root).resolve(), args.hold_deadline_epoch
        )
    if args.cap_bytes is not None:
        cap = _positive_int(args.cap_bytes, "--cap-bytes", maximum=profile.vram.budget_bytes)
    elif hold_deadline is not None:
        raise VastHostError("a rental holder watcher requires the preflight VRAM cap")
    else:
        physical = _physical_mib(profile, args)
        cap = effective_cap_bytes(profile.vram.budget_bytes, physical, profile.vram.headroom_mib)
    pid = int(args.pid)
    grace = profile.vram.terminate_grace_seconds
    interval = profile.vram.watch_interval_seconds
    killed: list[int] = []
    expired = False

    def on_overrun(used: int) -> None:
        killed.append(used)
        stop_group_by_pid(pid, grace_seconds=grace, poll_seconds=interval)

    watcher = VramWatcher(
        cap_bytes=cap,
        interval_seconds=interval,
        sample=lambda: max(g.memory_used_mib for g in query_gpus()),
        on_overrun=on_overrun,
    )
    watcher.start()
    try:
        while _pid_alive(pid) and not killed:
            pause = interval
            if hold_deadline is not None:
                remaining = hold_deadline - _boot_seconds()
                if remaining <= 0.0:
                    stop_group_by_pid(pid, grace_seconds=grace, poll_seconds=interval)
                    expired = True
                    break
                pause = min(pause, remaining)
            time.sleep(pause)
    finally:
        watcher.stop()
        watcher.join(timeout=grace)
    print(
        json.dumps(
            {"peak_mib": watcher.peak_mib, "overrun_mib": watcher.overrun_mib, "cap_bytes": cap}
        )
    )
    return 3 if killed or expired else 0


def _pid_alive(pid: int) -> bool:
    """True while ``pid`` runs; a zombie (exited, not yet reaped by its shell) counts as gone."""

    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return True
    # The state letter follows the parenthesised command name, which may itself contain ")".
    state = stat.rsplit(")", 1)[-1].split()[:1]
    return state != ["Z"]


_KILLPG: Callable[[int, int], None] | None = getattr(os, "killpg", None)


def stop_group_by_pid(
    pid: int,
    *,
    grace_seconds: float,
    poll_seconds: float,
    alive: Callable[[int], bool] = _group_exists,
    sleep: Callable[[float], None] = time.sleep,
    killpg: Callable[[int, int], None] | None = _KILLPG,
) -> str:
    """SIGTERM the process group of ``pid``, wait the grace period, then SIGKILL it.

    ``alive`` tells whether the *group* still has a member: a leader that exits on SIGTERM
    must not end the wait while a member that ignores SIGTERM keeps the GPU memory, so the
    SIGKILL goes to every group that is not empty after the grace period.
    Returns ``gone`` (nothing to stop), ``terminated`` (empty before SIGKILL) or ``killed``. On
    a platform without process groups the call is a no-op returning ``unsupported`` (the kit
    targets Linux).
    """

    if killpg is None:
        return "unsupported"
    if not alive(pid):
        return "gone"
    with contextlib.suppress(ProcessLookupError, PermissionError):
        killpg(pid, signal.SIGTERM)
    waited = 0.0
    step = min(poll_seconds, grace_seconds)
    while waited < grace_seconds:
        if not alive(pid):
            return "terminated"
        sleep(step)
        waited += step
    with contextlib.suppress(ProcessLookupError, PermissionError):
        killpg(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    return "killed"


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
        lock_poll_seconds=setup.bootstrap_lock_poll_seconds if setup is not None else None,
        max_extracted_bytes=setup.bootstrap_max_extracted_bytes if setup is not None else None,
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
    if args.lines:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise VastHostError("--lines needs a list of strings")
        for item in value:
            print(item)
    else:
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
        lock_poll_seconds=setup.bootstrap_lock_poll_seconds if setup is not None else None,
        max_extracted_bytes=setup.bootstrap_max_extracted_bytes if setup is not None else None,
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


def encode_multipart(
    fields: Sequence[tuple[str, str]],
    files: Sequence[tuple[str, str, str, bytes]],
    *,
    boundary: str,
) -> bytes:
    """Encode ``multipart/form-data``: text fields, then (name, filename, type, bytes) files."""

    if not re.fullmatch(r"[A-Za-z0-9]{16,70}", boundary):
        raise VastHostError("multipart boundary must be 16-70 alphanumeric characters")
    parts: list[bytes] = []
    for name, value in fields:
        if '"' in name or "\r" in name or "\n" in name:
            raise VastHostError("multipart field name is invalid")
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            + value.encode("utf-8")
            + b"\r\n"
        )
    for name, filename, content_type, payload in files:
        if any(ch in name + filename + content_type for ch in '"\r\n'):
            raise VastHostError("multipart file header is invalid")
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'
            ).encode()
            + payload
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts)


def probe_images(
    *,
    base_url: str,
    model: str,
    prompt: str,
    size: str,
    api_key: str | None,
    timeout_seconds: float,
    output_dir: Path,
    inference_steps: int,
    edit_image: bytes | None = None,
    edit_images: Sequence[bytes] = (),
    image_field: str = "image",
    output_stem: str | None = None,
    max_response_bytes: int = MAX_PROBE_RESPONSE_BYTES,
) -> dict[str, Any]:
    """POST one loopback Images Generations (or, with images, Images Edit) request.

    The returned image is decoded and recorded. This is a smoke probe, not a capability
    qualification: it proves a decodable image came back from the served model, nothing
    about edit quality, mask handling or request-field semantics. The edit form carries each
    input as a real multipart part named ``image_field`` (``edit_image`` is one such part;
    ``edit_images`` is the reference-count probe, one part per image).
    """

    import base64
    import secrets
    import urllib.error
    import urllib.parse
    import urllib.request

    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme != "http" or not _is_loopback(parsed.hostname) or parsed.username:
        raise VastHostError("probe endpoint must be a plain loopback http URL")
    if image_field not in IMAGE_FIELD_NAMES:
        raise VastHostError(f"the multipart image field must be one of {IMAGE_FIELD_NAMES}")
    if edit_image is not None and edit_images:
        raise VastHostError("give edit_image or edit_images, not both")
    inputs = [edit_image] if edit_image is not None else list(edit_images)
    if output_stem is not None and not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", output_stem):
        raise VastHostError("the probe output stem is not a plain slug")
    if not inputs:
        path = "/v1/images/generations"
        body = json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "n": 1,
                "size": size,
                "response_format": "b64_json",
                "num_inference_steps": inference_steps,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    else:
        path = "/v1/images/edits"
        boundary = secrets.token_hex(16)
        body = encode_multipart(
            [
                ("model", model),
                ("prompt", prompt),
                ("n", "1"),
                ("size", size),
                ("response_format", "b64_json"),
                ("num_inference_steps", str(inference_steps)),
            ],
            [
                (image_field, f"input-{index}.png", "image/png", payload)
                for index, payload in enumerate(inputs)
            ],
            boundary=boundary,
        )
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        base_url.rstrip("/") + path, data=body, headers=headers, method="POST"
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
        item = _loads_guarded(raw)["data"][0]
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
    mode = "generation" if not inputs else "edit"
    stem = output_stem or f"probe-{mode}"
    (output_dir / f"{stem}.{image_format if image_format != 'unknown' else 'bin'}").write_bytes(
        image
    )
    return {
        "mode": mode,
        "input_images": len(inputs),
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


def synthetic_png(width: int, height: int, index: int) -> bytes:
    """A deterministic RGB gradient PNG; ``index`` shifts the colours so inputs differ.

    Used only by the reference-count probe: it needs distinct real image bytes, not content.
    """

    import struct
    import zlib

    for side in (width, height):
        if (
            isinstance(side, bool)
            or not isinstance(side, int)
            or not 1 <= side <= (MAX_PROBE_IMAGE_SIDE)
        ):
            raise VastHostError(f"a synthetic image side must be 1..{MAX_PROBE_IMAGE_SIDE}")
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows += bytes(((x * 255) // width, (y * 255) // height, (index * 53 + x + y) % 256))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + chunk(b"IEND", b"")
    )


def solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A single-colour RGB PNG used by the VLM image probe."""

    import struct
    import zlib

    for side in (width, height):
        if (
            isinstance(side, bool)
            or not isinstance(side, int)
            or not 1 <= side <= MAX_PROBE_IMAGE_SIDE
        ):
            raise VastHostError(f"a synthetic image side must be 1..{MAX_PROBE_IMAGE_SIDE}")
    row = b"\x00" + bytes(rgb) * width

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height, 6))
        + chunk(b"IEND", b"")
    )


def parse_json_reply(content: object) -> dict[str, Any] | None:
    """The first JSON object in a model reply (code fences and prose around it are tolerated).

    A reply that nests deeper than ``MAX_JSON_DEPTH`` reads as no object, before any parse."""

    if not isinstance(content, str):
        return None
    start = content.find("{")
    if start < 0:
        return None
    tail = content[start:]
    if _nesting_exceeds(tail, MAX_JSON_DEPTH):
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(tail)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _chat_once(
    opener: Any,
    *,
    base_url: str,
    model: str,
    content: object,
    max_tokens: int,
    api_key: str | None,
    timeout_seconds: float,
) -> dict[str, Any]:
    """POST one chat completion; the result carries a status, a reason and the reply text."""

    import urllib.error
    import urllib.request

    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/chat/completions", data=body, headers=headers, method="POST"
    )
    started = time.monotonic()
    try:
        with opener.open(request, timeout=timeout_seconds) as response:
            raw = response.read(MAX_VLM_PROBE_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        return {"status": "failed", "reason": "http_error", "http_status": error.code}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"status": "failed", "reason": "transport_error", "http_status": None}
    if len(raw) > MAX_VLM_PROBE_RESPONSE_BYTES:
        return {"status": "failed", "reason": "response_too_large", "http_status": 200}
    try:
        text = _loads_guarded(raw)["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError):
        return {"status": "failed", "reason": "no_message_content", "http_status": 200}
    return {
        "status": "ok",
        "reason": "ok",
        "http_status": 200,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "text": text if isinstance(text, str) else "",
    }


def probe_vlm(
    *,
    base_url: str,
    model: str,
    prompt: str,
    requests: int,
    max_tokens: int,
    api_key: str | None,
    timeout_seconds: float,
    image_prompt: str | None = None,
    image_colour: str | None = None,
) -> dict[str, Any]:
    """Call a loopback chat endpoint ``requests`` times and parse each reply as a JSON object.

    This is the decision-408 call-and-parse check: it proves the served model answers and its
    reply parses, nothing about answer quality. With ``image_prompt`` one more request carries a
    solid-colour PNG as an ``image_url`` part; ``image_seen`` is true only when the reply parses
    and names the colour. A server that rejects or ignores the image yields ``image_seen`` false,
    which is a recorded finding, not a failure of the call-and-parse check.
    """

    import base64
    import urllib.parse
    import urllib.request

    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme != "http" or not _is_loopback(parsed.hostname) or parsed.username:
        raise VastHostError("probe endpoint must be a plain loopback http URL")
    if image_prompt is not None and image_colour not in PROBE_COLOURS:
        raise VastHostError("the image probe needs a known colour name")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    calls: list[dict[str, Any]] = []
    for _ in range(requests):
        reply = _chat_once(
            opener,
            base_url=base_url,
            model=model,
            content=prompt,
            max_tokens=max_tokens,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
        )
        text = reply.pop("text", None)
        reply["parsed"] = reply["status"] == "ok" and parse_json_reply(text) is not None
        calls.append(reply)
    result: dict[str, Any] = {
        "requests": requests,
        "calls": calls,
        "parsed_count": sum(1 for call in calls if call["parsed"]),
        "image_probe": None,
    }
    if image_prompt is not None and image_colour is not None:
        png = solid_png(64, 64, PROBE_COLOURS[image_colour])
        content = [
            {"type": "text", "text": image_prompt},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()},
            },
        ]
        reply = _chat_once(
            opener,
            base_url=base_url,
            model=model,
            content=content,
            max_tokens=max_tokens,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
        )
        answer = parse_json_reply(reply.pop("text", "")) if reply["status"] == "ok" else None
        seen = answer is not None and any(
            isinstance(value, str) and image_colour in value.casefold() for value in answer.values()
        )
        reply["parsed"] = answer is not None
        reply["expected_colour"] = image_colour
        reply["image_seen"] = bool(seen)
        result["image_probe"] = reply
    result["status"] = "ok" if result["parsed_count"] == requests else "failed"
    return result


def check_auth_enforced(
    *,
    base_url: str,
    api_key: str,
    path: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Prove a loopback endpoint enforces its service key.

    A GET without a key must be refused (401 or 403) and the same GET with the key must be
    accepted (HTTP 200); anything else means the runtime ignored its key option and the
    caller must stop it. Only the status codes are recorded, never a header or key.
    """

    import urllib.error
    import urllib.parse
    import urllib.request

    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme != "http" or not _is_loopback(parsed.hostname) or parsed.username:
        raise VastHostError("auth check endpoint must be a plain loopback http URL")
    if not path.startswith("/") or "?" in path or "#" in path:
        raise VastHostError("auth check path must be an absolute path without a query")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def status_for(headers: dict[str, str]) -> int | None:
        request = urllib.request.Request(base_url.rstrip("/") + path, headers=headers)
        try:
            with opener.open(request, timeout=timeout_seconds) as response:
                response.read(MAX_TOOL_JSON_BYTES)
                return int(response.status)
        except urllib.error.HTTPError as error:
            return int(error.code)
        except (urllib.error.URLError, TimeoutError, OSError):
            return None

    without_key, with_key, wrong_key = map(status_for, _auth_probe_headers(api_key))
    ok = _auth_probe_passed(without_key, with_key, wrong_key)
    return {
        "status": "ok" if ok else "failed",
        "without_key_status": without_key,
        "wrong_key_status": wrong_key,
        "with_key_status": with_key,
    }


def _auth_probe_headers(api_key: str) -> tuple[dict[str, str], ...]:
    return (
        {},
        {"Authorization": f"Bearer {api_key}"},
        {"Authorization": "Bearer " + "x" * 8 + api_key[::-1]},
    )


def _auth_probe_passed(
    without_key: int | None, with_key: int | None, wrong_key: int | None
) -> bool:
    return without_key in (401, 403) and wrong_key in (401, 403) and with_key == 200


_HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
        "authorization",
    }
)


_PROXY_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def bearer_matches(header: str | None, key_digest: bytes) -> bool:
    """Constant-time check of ``Authorization: Bearer <key>`` against a SHA-256 key digest."""

    if not header or not header.startswith("Bearer "):
        return False
    token = header[len("Bearer ") :].strip()
    return hmac.compare_digest(hashlib.sha256(token.encode("utf-8")).digest(), key_digest)


def _read_chunked_body(rfile: Any, limit: int) -> bytes | None:
    """Read a chunked request body; ``None`` when malformed or larger than ``limit``."""

    body = bytearray()
    while True:
        size_line = rfile.readline(1024)
        try:
            size = int(size_line.split(b";", 1)[0].strip(), 16)
        except ValueError:
            return None
        if size < 0:
            return None
        if size == 0:
            while rfile.readline(1024).strip():
                pass
            return bytes(body)
        if len(body) + size > limit:
            return None
        chunk = rfile.read(size)
        if len(chunk) != size:
            return None
        body += chunk
        rfile.read(2)


def make_key_proxy(
    *,
    key: str,
    listen_port: int,
    upstream_port: int,
    max_body_bytes: int,
    upstream_timeout_seconds: float,
    max_response_bytes: int = MAX_PROBE_RESPONSE_BYTES,
) -> http.server.ThreadingHTTPServer:
    """A loopback reverse proxy that requires the service key before forwarding.

    SGLang Diffusion v0.5.21 has no API key option (its ``ServerArgs`` define none), so the
    kit binds the runtime to loopback on ``upstream_port`` and exposes only this proxy.
    Requests are forwarded concurrently (one thread each); bodies and responses are buffered
    within the given byte caps, which suits the non-streaming Images endpoints. The key is
    held only as a SHA-256 digest after startup and is never written to a log.
    """

    if not key:
        raise VastHostError("the proxy key is empty")
    digest = hashlib.sha256(key.encode("utf-8")).digest()

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"  # one request per connection, no keep-alive state
        server_version = "VastKeyProxy"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _reply(self, status: int, body: bytes, headers: Sequence[tuple[str, str]] = ()) -> None:
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _error(self, status: int, code: str) -> None:
            body = json.dumps({"error": code}).encode("utf-8")
            self._reply(status, body, [("Content-Type", "application/json")])

        def _forward(self) -> None:
            if not bearer_matches(self.headers.get("Authorization"), digest):
                self._error(401, "unauthorized")
                return
            if not self.path.startswith("/") or self.path.startswith("//"):
                self._error(400, "bad_path")
                return
            body: bytes | None
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                body = _read_chunked_body(self.rfile, max_body_bytes)
            else:
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    length = -1
                if length < 0:
                    body = None
                elif length > max_body_bytes:
                    self._error(413, "body_too_large")
                    return
                else:
                    body = self.rfile.read(length) if length else b""
                    if len(body) != length:
                        body = None
            if body is None:
                self._error(400, "bad_body")
                return
            headers = {
                name: value
                for name, value in self.headers.items()
                if name.lower() not in _HOP_BY_HOP_HEADERS
            }
            headers["Content-Length"] = str(len(body))
            connection = http.client.HTTPConnection(
                LOOPBACK_HOST, upstream_port, timeout=upstream_timeout_seconds
            )
            try:
                connection.request(self.command, self.path, body=body or None, headers=headers)
                upstream = connection.getresponse()
                payload = upstream.read(max_response_bytes + 1)
                if len(payload) > max_response_bytes:
                    self._error(502, "upstream_response_too_large")
                    return
                forwarded = [
                    (name, value)
                    for name, value in upstream.getheaders()
                    if name.lower() not in _HOP_BY_HOP_HEADERS
                ]
                self._reply(upstream.status, payload, forwarded)
            except (OSError, http.client.HTTPException):
                self._error(502, "upstream_unreachable")
            finally:
                connection.close()

    for http_method in _PROXY_METHODS:
        setattr(Handler, f"do_{http_method}", Handler._forward)

    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    return Server((LOOPBACK_HOST, listen_port), Handler)


def parse_proc_net_listeners(text: str, *, ipv6: bool) -> list[tuple[str, int, int]]:
    """Return (address, port, socket inode) of every LISTEN row of ``/proc/net/tcp[6]`` text."""

    import ipaddress

    rows: list[tuple[str, int, int]] = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        if parts[3] != "0A":
            continue
        try:
            inode = int(parts[9]) if len(parts) > 9 else 0
            address_hex, port_hex = parts[1].rsplit(":", 1)
            port = int(port_hex, 16)
            if ipv6:
                if len(address_hex) != 32:
                    raise ValueError("bad IPv6 length")
                raw = b"".join(
                    bytes.fromhex(address_hex[index : index + 8])[::-1] for index in range(0, 32, 8)
                )
                address = str(ipaddress.IPv6Address(raw))
            else:
                if len(address_hex) != 8:
                    raise ValueError("bad IPv4 length")
                address = str(ipaddress.IPv4Address(bytes.fromhex(address_hex)[::-1]))
        except ValueError as error:
            raise VastHostError("a /proc/net/tcp row is malformed") from error
        rows.append((address, port, inode))
    return rows


def parse_proc_net_tcp(text: str, *, ipv6: bool) -> list[tuple[str, int]]:
    """Return (address, port) of every LISTEN row in ``/proc/net/tcp`` or ``tcp6`` text."""

    return [(address, port) for address, port, _ in parse_proc_net_listeners(text, ipv6=ipv6)]


def address_is_loopback(address: str) -> bool:
    """True for 127.0.0.0/8, ::1 and IPv4-mapped loopback; false for wildcards and the rest."""

    import ipaddress

    parsed = ipaddress.ip_address(address)
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped.is_loopback
    return parsed.is_loopback


def listener_report(
    tcp4: str, tcp6: str, ports: Sequence[int], group_inodes: Collection[int] = ()
) -> dict[str, Any]:
    """Map each port to its listening addresses; ``ok`` needs every port bound loopback-only.

    ``group_inodes`` are the socket inodes held by the runtime's process group: every
    listening socket among them must be loopback-only too, whatever its port (a runtime's
    internal coordination ports are covered, not only its HTTP port).
    """

    listening = parse_proc_net_listeners(tcp4, ipv6=False) + parse_proc_net_listeners(
        tcp6, ipv6=True
    )
    report: dict[str, list[str]] = {}
    ok = True
    for port in ports:
        addresses = sorted({address for address, found, _ in listening if found == port})
        report[str(port)] = addresses
        if not addresses or not all(address_is_loopback(item) for item in addresses):
            ok = False
    wildcard = sorted(
        {
            f"{address}:{found}"
            for address, found, inode in listening
            if inode in group_inodes and not address_is_loopback(address)
        }
    )
    if wildcard:
        ok = False
    return {"status": "ok" if ok else "failed", "listeners": report, "group_non_loopback": wildcard}


def process_group_socket_inodes(pgid: int, proc: Path = Path("/proc")) -> set[int]:
    """Socket inodes open in any process of group ``pgid`` (Linux ``/proc``; races are skipped)."""

    inodes: set[int] = set()
    try:
        entries = list(proc.iterdir())
    except OSError as error:
        raise VastHostError("/proc is not readable (Linux only)") from error
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="ascii", errors="replace")
            if int(stat.rsplit(")", 1)[-1].split()[2]) != pgid:
                continue
            for descriptor in (entry / "fd").iterdir():
                match = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(descriptor))
                if match:
                    inodes.add(int(match.group(1)))
        except (OSError, ValueError, IndexError):
            continue
    return inodes


def find_tool_dir(
    tool: str,
    *,
    path_env: str,
    extra_dirs: Sequence[str],
    is_executable: Callable[[Path], bool] = lambda candidate: (
        candidate.is_file() and os.access(candidate, os.X_OK)
    ),
) -> str | None:
    """The first directory holding an executable ``tool``: ``PATH`` entries, then ``extra_dirs``.

    Used for a CUDA toolkit installed outside a non-login shell's ``PATH``; ``extra_dirs`` are
    the profile's validated absolute ``host.cuda_bin_dirs``.
    """

    if not re.fullmatch(r"[A-Za-z0-9._+-]{1,64}", tool):
        raise VastHostError("tool name is invalid")
    for directory in (*path_env.split(os.pathsep), *extra_dirs):
        if directory and Path(directory).is_absolute() and is_executable(Path(directory) / tool):
            return directory
    return None


def wait_for_http_ok(
    urls: Sequence[str],
    *,
    timeout_seconds: float,
    poll_seconds: float,
    pid: int | None,
    api_key: str | None,
    alive: Callable[[int], bool] = _pid_alive,
    fetch: Callable[[str, dict[str, str]], int | None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Poll loopback URLs until one returns HTTP 200, the owned process exits or time runs out.

    ``pid`` is the runtime the caller started: its death ends the wait at once with
    ``process_exited`` instead of burning the whole health timeout. The key (when given) is
    sent as a bearer header on every poll, so a guarded ``/v1`` path can serve as the fallback
    health URL; it never appears in an argument vector, a log or the returned report.
    """

    import urllib.error
    import urllib.parse
    import urllib.request

    if not urls:
        raise VastHostError("at least one health URL is required")
    for url in urls:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "http" or not _is_loopback(parsed.hostname) or parsed.username:
            raise VastHostError("health URL must be a plain loopback http URL")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def default_fetch(url: str, headers: dict[str, str]) -> int | None:
        request = urllib.request.Request(url, headers=headers)
        try:
            with opener.open(request, timeout=poll_seconds) as response:
                response.read(MAX_TOOL_JSON_BYTES)
                return int(response.status)
        except urllib.error.HTTPError as error:
            return int(error.code)
        except (urllib.error.URLError, TimeoutError, OSError):
            return None

    get_status = fetch or default_fetch
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    started = clock()
    while True:
        for url in urls:
            if get_status(url, headers) == 200:
                return {
                    "status": "ok",
                    "reason": "ok",
                    "waited_seconds": round(clock() - started, 1),
                }
        if pid is not None and not alive(pid):
            return {
                "status": "failed",
                "reason": "process_exited",
                "waited_seconds": round(clock() - started, 1),
            }
        if clock() - started >= timeout_seconds:
            return {
                "status": "failed",
                "reason": "timeout",
                "waited_seconds": round(clock() - started, 1),
            }
        sleep(poll_seconds)


def _cmd_deadline_check(args: argparse.Namespace) -> int:
    """Refuse (exit 3) to start a step whose profile estimate no longer fits the rental."""

    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    step = next((item for item in profile.steps if item.step_id == args.step), None)
    if step is None:
        raise VastHostError("deadline-check names an unknown step id")
    limit = float(
        args.deadline_minutes
        if args.deadline_minutes is not None
        else profile.session.deadline_minutes
    )
    if not 0 < limit <= profile.session.deadline_minutes:
        raise VastHostError(
            "--deadline-minutes must be positive and within session.deadline_minutes"
        )
    guard = _plan_deadline(profile, root, args.session_start_file, limit)
    refusal = guard.refusal(step)
    print(
        json.dumps(
            {
                "step": step.step_id,
                "elapsed_minutes": round(guard.elapsed_minutes(), 1),
                "estimate_minutes": step.minutes,
                "deadline_minutes": limit,
                "finish_reserve_minutes": guard.reserve_minutes,
                "status": "ok" if refusal is None else "refused",
                "reason": refusal or "ok",
            },
            sort_keys=True,
        )
    )
    return 0 if refusal is None else 3


# safety-bound: a Hugging Face access token is far below this; the cap keeps stdin bounded.
MAX_TOKEN_BYTES = 4096


def store_secret_from_stream(root: Path, relative: str, stream: Any) -> int:
    """Store one single-line secret read from ``stream`` as ``.secrets/<name>`` (mode 0600).

    The value is validated (printable ASCII without spaces, bounded) and never printed or
    logged; only its length is returned. The file must sit directly in ``<root>/.secrets``.
    """

    target = resolve_in_root(root, relative)
    secrets_dir = resolve_in_root(root, ".secrets")
    if target.parent != secrets_dir:
        raise VastHostError("a secret file must sit directly in .secrets/")
    raw = stream.read(MAX_TOKEN_BYTES + 1)
    if not isinstance(raw, bytes) or len(raw) > MAX_TOKEN_BYTES:
        raise VastHostError("the secret on stdin is missing or too large")
    value = raw.strip()
    if not value or any(not 0x21 <= byte <= 0x7E for byte in value):
        raise VastHostError("the secret must be one printable ASCII token without spaces")
    secrets_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(secrets_dir, 0o700)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(value + b"\n")
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)
    return len(value)


def _cmd_store_token(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve()
    size = store_secret_from_stream(root, args.file, sys.stdin.buffer)
    print(f"stored a {size}-byte secret in {args.file}")
    return 0


def _cmd_json_get(args: argparse.Namespace) -> int:
    """Print one value of a bounded JSON file under the project root by dotted key."""

    root = Path(args.project_root).resolve()
    value: Any = _loads_guarded(
        _read_bytes_capped(resolve_in_root(root, args.file), MAX_TOOL_JSON_BYTES, "JSON file")
    )
    for part in args.key.split("."):
        if not isinstance(value, dict) or part not in value:
            raise VastHostError("the JSON key was not found")
        value = value[part]
    print(value if isinstance(value, (str, int, float)) else json.dumps(value, sort_keys=True))
    return 0


def redact_key_in_file(key: str, target: Path) -> int:
    """Replace every occurrence of ``key`` in ``target`` with a marker; return the count."""

    if not key:
        raise VastHostError("the key to redact is empty")
    try:
        size = target.stat().st_size
    except FileNotFoundError:
        return 0
    except OSError as error:
        raise VastHostError("the log to redact could not be read") from error
    if size > MAX_PROBE_RESPONSE_BYTES:
        raise VastHostError("the log to redact is larger than the redaction limit")
    data = target.read_bytes()
    needle = key.encode("utf-8")
    count = data.count(needle)
    if count:
        scratch = target.with_name(target.name + ".redact")
        scratch.write_bytes(data.replace(needle, b"<redacted>"))
        os.replace(scratch, target)
    return count


def _cmd_redact_key(args: argparse.Namespace) -> int:
    """Remove the service key from run-directory logs (defence in depth; it is never on argv)."""

    root = Path(args.project_root).resolve()
    key = _read_key_file(root, args.key_file)
    total = 0
    for item in args.target:
        total += redact_key_in_file(key, resolve_in_root(root, item))
    print(json.dumps({"redactions": total}, sort_keys=True))
    return 0


def _cmd_find_tool(args: argparse.Namespace) -> int:
    profile = load_host_profile(Path(args.host_profile))
    found = find_tool_dir(
        args.tool,
        path_env=os.environ.get("PATH", ""),
        extra_dirs=profile.setup.cuda_bin_dirs,
    )
    if found is None:
        print(
            f"vast_host: {args.tool} was not found on PATH or in host.cuda_bin_dirs",
            file=sys.stderr,
        )
        return 3
    print(found)
    return 0


def _cmd_wait_http(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    key = _read_key_file(root, args.api_key_file) if args.api_key_file else None
    result = wait_for_http_ok(
        args.url,
        timeout_seconds=float(
            args.timeout_seconds
            if args.timeout_seconds is not None
            else profile.runtime_flags.health_timeout_seconds
        ),
        poll_seconds=profile.vram.watch_interval_seconds,
        pid=args.pid,
        api_key=key,
    )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ok" else 3


def _cmd_verify_bind(args: argparse.Namespace) -> int:
    """Fail unless every given port has a listener and all of them are loopback-only."""

    try:
        tcp4 = Path("/proc/net/tcp").read_text(encoding="ascii", errors="replace")
        tcp6 = (
            Path("/proc/net/tcp6").read_text(encoding="ascii", errors="replace")
            if Path("/proc/net/tcp6").exists()
            else ""
        )
    except OSError as error:
        raise VastHostError("/proc/net/tcp is not readable (Linux only)") from error
    inodes = process_group_socket_inodes(int(args.pgid)) if args.pgid else set()
    report = listener_report(tcp4, tcp6, [int(port) for port in args.port], inodes)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "ok" else 3


def _read_key_file(root: Path, relative: str) -> str:
    path = resolve_in_root(root, relative)
    try:
        with path.open("rb") as handle:
            raw = handle.read(4097)
    except OSError as error:
        raise VastHostError("the service key file could not be read") from error
    key = raw.decode("utf-8", errors="strict").strip() if len(raw) <= 4096 else ""
    if not key:
        raise VastHostError("the service key file is empty or too large")
    return key


def _cmd_serve_proxy(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    flags = profile.runtime_flags
    server = make_key_proxy(
        key=_read_key_file(root, args.api_key_file),
        listen_port=args.listen_port or flags.sglang_proxy_port,
        upstream_port=args.upstream_port or flags.sglang_port,
        max_body_bytes=flags.sglang_proxy_max_body_bytes,
        upstream_timeout_seconds=flags.probe_timeout_seconds,
    )

    def stop(_signum: int, _frame: object) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(
        json.dumps({"proxy": "listening", "port": server.server_address[1]}, sort_keys=True),
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


def _cmd_check_auth(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    result = check_auth_enforced(
        base_url=args.base_url,
        api_key=_read_key_file(root, args.api_key_file),
        path=args.path,
        timeout_seconds=profile.runtime_flags.probe_timeout_seconds,
    )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ok" else 3


def _cmd_session_start(args: argparse.Namespace) -> int:
    """Create the session start marker once (epoch seconds); an existing marker is kept."""

    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile)) if args.host_profile is not None else None
    rental = profile.session if profile is not None and rental_origin_required(profile) else None
    work_limit = (
        None if rental is None else (rental.deadline_minutes - rental.finish_reserve_minutes) * 60.0
    )
    if args.rental_start_epoch is not None:
        path = _rental_marker_path(root)
        if args.file is not None and resolve_in_root(root, args.file) != path:
            raise VastHostError("an explicit rental origin requires the canonical start marker")
        age = args.minimum_rental_elapsed_seconds
        sample = args.rental_boot_sample
        if (age is None) != (sample is None) or (args.verify and sample is not None):
            raise VastHostError("a staging rental age must accompany its boot sample")
        boot_sample = parse_rental_boot_sample(sample) if sample is not None else None
        if age is not None and re.fullmatch(r"[0-9]{1,12}", age) is None:
            raise VastHostError("the staging rental age must be a nonnegative integer")
        if not args.verify and not path.exists():
            boot_id = _boot_identity()
            boot_ms = math.floor(_boot_seconds() * _MILLISECONDS_PER_SECOND)
            now = time.time()
            started = parse_rental_start_epoch(args.rental_start_epoch, now=now)
            elapsed_ms = math.ceil((now - started) * _MILLISECONDS_PER_SECOND)
            if boot_sample is not None and age is not None:
                sample_boot_id, sampled_ms = boot_sample
                if sample_boot_id != boot_id or sampled_ms > boot_ms:
                    raise VastHostError("the staging rental boot continuity could not be verified")
                elapsed_ms = max(
                    elapsed_ms, int(age) * _MILLISECONDS_PER_SECOND + boot_ms - sampled_ms
                )
            if work_limit is not None and elapsed_ms / _MILLISECONDS_PER_SECOND >= work_limit:
                raise VastHostError("the rental cutoff was reached before staging")
            origin = _RentalOrigin(started, boot_id, boot_ms, elapsed_ms)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as handle:
                    handle.write(origin.record())
            except FileExistsError:
                pass
            except OSError as error:
                raise VastHostError("the rental start marker could not be written") from error
            else:
                print(f"rental start written: {started}")
                return 0
        origin = _read_rental_start(path)
        if args.rental_start_epoch != str(origin.epoch):
            raise VastHostError("the rental start marker conflicts with the supplied origin")
        elapsed = origin.elapsed(_boot_seconds())
        if args.verify:
            print(json.dumps({"rental_start_epoch": origin.epoch, "elapsed_seconds": elapsed}))
        else:
            if work_limit is not None and elapsed >= work_limit:
                raise VastHostError("the rental cutoff was reached before staging")
            print(f"rental start kept: {origin.epoch}")
        return 0
    if (
        args.verify
        or rental is not None
        or args.minimum_rental_elapsed_seconds is not None
        or args.rental_boot_sample is not None
    ):
        raise VastHostError("the L40S rental requires --rental-start-epoch from before staging")
    path = resolve_in_root(root, args.file or _LEGACY_SESSION_START_FILE)
    if path == resolve_in_root(root, SESSION_START_FILE):
        raise VastHostError("the canonical rental origin requires an explicit epoch")
    if path.exists():
        print(f"session start kept: {read_session_start(path, now=time.time()):.0f}")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    with path.open("x", encoding="ascii", newline="\n") as handle:
        handle.write(f"{now}\n")
    print(f"session start written: {now}")
    return 0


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
    edit_bytes: bytes | None = None
    if args.edit_image:
        edit_path = resolve_in_root(root, args.edit_image)
        try:
            with edit_path.open("rb") as handle:
                edit_bytes = handle.read(MAX_EDIT_IMAGE_BYTES + 1)
        except OSError as error:
            raise VastHostError("the edit source image could not be read") from error
        if not edit_bytes or len(edit_bytes) > MAX_EDIT_IMAGE_BYTES:
            raise VastHostError("the edit source image is empty or too large")
    result = probe_images(
        base_url=args.base_url,
        model=args.model,
        prompt=args.prompt
        or (
            profile.runtime_flags.probe_prompt
            if edit_bytes is None
            else profile.runtime_flags.probe_edit_prompt
        ),
        size=args.size or profile.runtime_flags.probe_size,
        api_key=key,
        timeout_seconds=profile.runtime_flags.probe_timeout_seconds,
        output_dir=output_dir,
        inference_steps=profile.runtime_flags.probe_inference_steps,
        edit_image=edit_bytes,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    requested_mode = "generation" if edit_bytes is None else "edit"
    with (output_dir / f"probe-{requested_mode}.json").open(
        "w", encoding="utf-8", newline="\n"
    ) as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ok" else 3


def _cmd_probe_references(args: argparse.Namespace) -> int:
    """One Images Edit request with ``--count`` real input images; the result is a probe record."""

    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    output_dir = resolve_in_root(root, args.output_dir)
    if not output_dir.is_relative_to(resolve_in_root(root, "runs")):
        raise VastHostError("probe output must stay under runs/")
    if not 1 <= args.count <= MAX_PROBE_INPUT_IMAGES:
        raise VastHostError(f"--count must be 1..{MAX_PROBE_INPUT_IMAGES}")
    match = re.fullmatch(r"([0-9]{2,4})x([0-9]{2,4})", args.image_size)
    if match is None:
        raise VastHostError("--image-size must look like 256x256")
    width, height = int(match.group(1)), int(match.group(2))
    key = _read_key_file(root, args.api_key_file)
    result = probe_images(
        base_url=args.base_url,
        model=args.model,
        prompt=profile.runtime_flags.probe_edit_prompt,
        size=profile.runtime_flags.probe_size,
        api_key=key,
        timeout_seconds=float(args.timeout_seconds),
        output_dir=output_dir,
        inference_steps=profile.runtime_flags.probe_inference_steps,
        edit_images=[synthetic_png(width, height, index) for index in range(args.count)],
        image_field=args.field_name,
        output_stem=f"reference-probe-{args.count}",
    )
    result["requested_count"] = args.count
    result["field_name"] = args.field_name
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / f"reference-probe-{args.count}.json").open(
        "w", encoding="utf-8", newline="\n"
    ) as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ok" else 3


def _cmd_probe_vlm(args: argparse.Namespace) -> int:
    """Call-and-parse check of a loopback chat endpoint; an optional one-image check (408)."""

    root = Path(args.project_root).resolve()
    profile = load_host_profile(Path(args.host_profile))
    output_dir = resolve_in_root(root, args.output_dir)
    if not output_dir.is_relative_to(resolve_in_root(root, "runs")):
        raise VastHostError("probe output must stay under runs/")
    if re.fullmatch(r"[a-z][a-z0-9-]{0,47}\.json", args.record_name) is None:
        raise VastHostError("the record name is not a plain slug")
    flags = profile.runtime_flags
    result = probe_vlm(
        base_url=args.base_url,
        model=args.model,
        prompt=flags.vlm_probe_prompt,
        requests=flags.vlm_probe_requests,
        max_tokens=flags.vlm_probe_max_tokens,
        api_key=_read_key_file(root, args.api_key_file) if args.api_key_file else None,
        timeout_seconds=flags.probe_timeout_seconds,
        image_prompt=flags.vlm_probe_image_prompt if args.image else None,
        image_colour=flags.vlm_probe_image_colour if args.image else None,
    )
    result["model"] = args.model
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / args.record_name).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    if result["status"] != "ok":
        return 3
    image = result["image_probe"]
    if args.require_image_seen and (image is None or not image["image_seen"]):
        return 3
    return 0


def _cmd_gpu_used(args: argparse.Namespace) -> int:
    """Print the highest GPU memory in use, the smallest card size and the compute pids."""

    gpus = query_gpus(default_runner)
    print(
        json.dumps(
            {
                "used_mib": max(gpu.memory_used_mib for gpu in gpus),
                "total_mib": min(gpu.memory_total_mib for gpu in gpus),
                "compute_pids": sorted(query_compute_apps(default_runner)),
            },
            sort_keys=True,
        )
    )
    return 0


def _read_bytes_capped(path: Path, max_bytes: int, label: str) -> bytes:
    try:
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as error:
        raise VastHostError(f"{label} could not be read") from error
    if len(raw) > max_bytes:
        raise VastHostError(f"{label} is larger than {max_bytes} bytes")
    return raw


def _parse_assignments(
    items: Sequence[str], option: str, *, allowed_values: Sequence[str] | None = None
) -> dict[str, str]:
    """Parse repeated ``key=value`` options; keys are slugs, duplicates are refused."""

    result: dict[str, str] = {}
    for item in items:
        key, separator, value = item.partition("=")
        if not separator or not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", key) or key in result:
            raise VastHostError(f"{option} needs distinct key=value pairs with slug keys")
        if allowed_values is not None and value not in allowed_values:
            raise VastHostError(f"{option} value must be one of {tuple(allowed_values)}")
        if not value or len(value) > 256 or "\x00" in value or "\n" in value:
            raise VastHostError(f"{option} value is empty or too long")
        result[key] = value
    return result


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
    versions: object = {}
    versions_status = "failed"
    if code == 0 and output.strip() and len(output) <= MAX_TOOL_JSON_BYTES:
        try:
            versions = _loads_guarded(output)
            versions_status = "ok"
        except VastHostError:
            versions = {}
    manifest_path = resolve_in_root(root, args.manifest)
    manifest_bytes = _read_bytes_capped(manifest_path, MAX_MANIFEST_BYTES, "artifact manifest")
    manifest_doc = _loads_guarded(manifest_bytes)
    files = _manifest_files(root, args.manifest)
    files_digest = hashlib.sha256(
        "\n".join(
            f"{item['filename']}\t{item['size_bytes']}\t{item['sha256']}"
            for item in sorted(files, key=lambda row: str(row["filename"]))
        ).encode("utf-8")
    ).hexdigest()
    verification: dict[str, Any] | None = None
    if args.verify_json:
        verify_path = resolve_in_root(root, args.verify_json)
        verify_bytes = _read_bytes_capped(verify_path, MAX_TOOL_JSON_BYTES, "verification report")
        verification = {
            "report_sha256": hashlib.sha256(verify_bytes).hexdigest(),
            "report": _loads_guarded(verify_bytes),
        }
    checks = _parse_assignments(args.check, "--check", allowed_values=("ok", "failed", "not_run"))
    labels = _parse_assignments(args.label, "--label")
    record = {
        "schema_version": "vast-runtime-record-v2",
        "runtime": args.runtime,
        "model_manifest": args.manifest,
        "model_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "model_repository": manifest_doc.get("repository")
        if isinstance(manifest_doc, dict)
        else None,
        "model_revision": manifest_doc.get("revision") if isinstance(manifest_doc, dict) else None,
        "model_files_digest_sha256": files_digest,
        "model_file_count": len(files),
        "snapshot_verification": verification,
        "labels": labels,
        "flags": list(args.flag),
        "package_versions": versions,
        "package_versions_status": versions_status,
        "cap_bytes": args.cap_bytes,
        "peak_used_mib": args.peak_mib,
        "released_after_stop": args.released == "true",
        "checks": checks,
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


# ---------------------------------------------------------------------------------------
# Option (b) remote-side helpers: credential preflight, ready record, scrub, VLM command
# ---------------------------------------------------------------------------------------

# safety-bound (decision 217): the only provider credential that may exist on a rented host is
# the Hugging Face token file. These prefixes name the other providers' credential variables;
# the Hugging Face variables are refused too because the token is read from its file only.
FOREIGN_ENV_PREFIXES = (
    "ANTHROPIC",
    "CLAUDE",
    "GEMINI",
    "GOOGLE_API",
    "GOOGLE_GENAI",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "OPENAI",
    "VAST_API",
    "VASTAI",
)
HF_ENV_NAMES = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACE_HUB_TOKEN")


# safety-bound: the families of ``route_a_credential_shape.SECRET_FAMILIES`` a rented host refuses
# in an env value or a key file. The Hugging Face family is left out because ``huggingface.token``
# is the one credential the project places there, and the ``sk-`` plus 20 characters family because
# about 1 in 10,700 random urlsafe service keys would match it (measured, 2,000,000 keys).
FOREIGN_CREDENTIAL_FAMILIES = ("anthropic", "openai_project", "google", "pem_private_key")


def _foreign_value_shaped(text: str) -> bool:
    """Whether an env value or key-file text holds a foreign credential shape (checked in env and
    key files). The shapes are the project's one owner, ``route_a_credential_shape``; it is a leaf
    that imports only the standard library, and it is imported here, not at module level, because
    this module must import nothing from the project before the ``.venv`` exists."""

    from image_correction.route_a_credential_shape import secret_value_shaped

    return secret_value_shaped(text, families=FOREIGN_CREDENTIAL_FAMILIES)


# safety-bound: the one credential file name a host may hold besides the session service keys.
HF_TOKEN_NAME = "huggingface.token"
_SECRET_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
# artifact-bound: a bundle clone carries the tracked, non-secret placeholder files of `.secrets/`
# (today `.secrets/README.md`). They are accepted by exact path plus the SHA-256 that the release
# manifest records for that path, never by name alone; only Markdown files qualify (a credential is
# never Markdown), and a modified placeholder is a finding.
RELEASE_MANIFEST_NAME = "MANIFEST.json"
PLACEHOLDER_SUFFIX = ".md"
MAX_PLACEHOLDER_BYTES = 64 * 1024
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# safety-bound: top-level directories the scrub may empty (never models, venvs or source).
SCRUB_ROOTS = (".tmp", "runs")


def tracked_secret_placeholders(root: Path) -> dict[str, str]:
    """File name -> SHA-256 of the tracked Markdown files the release manifest lists directly
    below ``.secrets/``. A missing, unreadable or malformed manifest yields nothing (fail
    closed: the placeholder is then a finding), and a path listed with two hashes is dropped."""

    try:
        manifest = resolve_in_root(root, RELEASE_MANIFEST_NAME)
        if not manifest.is_file():
            return {}
        document = _loads_guarded(_read_bytes_capped(manifest, MAX_MANIFEST_BYTES, "manifest"))
    except VastHostError:
        return {}
    files = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, list):
        return {}
    found: dict[str, str] = {}
    conflicting: set[str] = set()
    for item in files:
        path = item.get("path") if isinstance(item, dict) else None
        digest = item.get("sha256") if isinstance(item, dict) else None
        if not isinstance(path, str) or not isinstance(digest, str):
            continue
        parts = PurePosixPath(path).parts
        if len(parts) != 2 or parts[0] != ".secrets" or not parts[1].endswith(PLACEHOLDER_SUFFIX):
            continue
        if not _SECRET_NAME_PATTERN.fullmatch(parts[1]) or not _SHA256_HEX.fullmatch(digest):
            continue
        if found.setdefault(parts[1], digest) != digest:
            conflicting.add(parts[1])
    return {name: digest for name, digest in found.items() if name not in conflicting}


def _placeholder_finding(entry: Path, digest: str) -> dict[str, str] | None:
    """A finding for a ``.secrets/`` placeholder that is not exactly the tracked file."""

    if entry.is_symlink() or not entry.is_file():
        return {"kind": "secret_not_regular", "name": entry.name}
    try:
        with entry.open("rb") as handle:
            raw = handle.read(MAX_PLACEHOLDER_BYTES + 1)
    except OSError:
        return {"kind": "secret_unreadable", "name": entry.name}
    if len(raw) > MAX_PLACEHOLDER_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        return {"kind": "secret_placeholder_modified", "name": entry.name}
    return None


def foreign_credential_findings(
    root: Path, env: Mapping[str, str], allowed_secret_names: Collection[str]
) -> list[dict[str, str]]:
    """List credential findings (kind and name only, never a value) for one host.

    Besides the Hugging Face token and ``allowed_secret_names`` (the expected session service
    keys), only the tracked placeholder files of the release manifest may sit in ``.secrets/``.
    """

    findings: list[dict[str, str]] = []
    for name in sorted(env):
        upper = name.upper()
        if upper.startswith(FOREIGN_ENV_PREFIXES):
            findings.append({"kind": "env_name", "name": name})
        elif upper in HF_ENV_NAMES:
            findings.append({"kind": "env_hf_token", "name": name})
        elif _foreign_value_shaped(env[name]):
            findings.append({"kind": "env_value", "name": name})
    allowed = {HF_TOKEN_NAME, *allowed_secret_names}
    secrets_dir = resolve_in_root(root, ".secrets")
    if not secrets_dir.is_dir():
        return findings
    placeholders = tracked_secret_placeholders(root)
    for entry in sorted(secrets_dir.iterdir(), key=lambda item: item.name):
        if entry.name not in allowed:
            if entry.name in placeholders:
                finding = _placeholder_finding(entry, placeholders[entry.name])
                if finding is not None:
                    findings.append(finding)
            else:
                findings.append({"kind": "secret_file", "name": entry.name})
            continue
        if entry.is_symlink() or not entry.is_file():
            findings.append({"kind": "secret_not_regular", "name": entry.name})
            continue
        try:
            with entry.open("rb") as handle:
                raw = handle.read(MAX_TOKEN_BYTES + 1)
        except OSError:
            findings.append({"kind": "secret_unreadable", "name": entry.name})
            continue
        if len(raw) > MAX_TOKEN_BYTES or _foreign_value_shaped(
            raw.decode("latin-1", errors="replace")
        ):
            findings.append({"kind": "secret_value", "name": entry.name})
    return findings


def profile_session_key_names(root: Path, profile_file: str) -> list[str]:
    """File names of every service key the remote profile expects directly below ``.secrets/``.

    A host that runs several services holds all their keys once the orchestrator has pushed
    them, so each service's preflight must expect exactly this set and nothing else.
    """

    document = _loads_guarded(
        _read_bytes_capped(resolve_in_root(root, profile_file), MAX_TOOL_JSON_BYTES, "profile")
    )
    services = document.get("services") if isinstance(document, dict) else None
    if not isinstance(services, dict) or not services:
        raise VastHostError("the remote profile lists no services")
    names: list[str] = []
    for service in services.values():
        key_file = service.get("key_file") if isinstance(service, dict) else None
        path = PurePosixPath(key_file) if isinstance(key_file, str) else None
        if path is None or path.parent != PurePosixPath(".secrets"):
            raise VastHostError("every service key file must sit directly in .secrets/")
        if path.name == HF_TOKEN_NAME or not _SECRET_NAME_PATTERN.fullmatch(path.name):
            raise VastHostError("a service key file needs a plain service key file name")
        names.append(path.name)
    return names


def _cmd_foreign_credentials(args: argparse.Namespace) -> int:
    """Fail when the host holds any provider credential besides the Hugging Face token."""

    root = Path(args.project_root).resolve()
    for name in args.allow:
        if name == HF_TOKEN_NAME or not _SECRET_NAME_PATTERN.fullmatch(name):
            raise VastHostError("--allow needs a plain service key file name")
    allowed = list(args.allow)
    if args.profile:
        allowed += profile_session_key_names(root, args.profile)
    findings = foreign_credential_findings(root, os.environ, allowed)
    print(json.dumps({"status": "failed" if findings else "ok", "findings": findings}))
    return 3 if findings else 0


def write_ready_record(
    root: Path, relative: str, fields: Mapping[str, object], key_file: str
) -> dict[str, object]:
    """Write the ready record of one held service, bound to the SHA-256 of its service key."""

    target = resolve_in_root(root, relative)
    if not target.is_relative_to(resolve_in_root(root, ".tmp")):
        raise VastHostError("a ready record must stay under .tmp/")
    key = _read_key_file(root, key_file)
    record: dict[str, object] = dict(fields)
    record["schema_version"] = "vast-ready-v1"
    record["key_sha256"] = hashlib.sha256(key.encode("utf-8")).hexdigest()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    with partial.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    os.replace(partial, target)
    return record


def _cmd_write_ready(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve()
    fields: dict[str, object] = {
        "service_id": args.service_id,
        "provider": args.provider,
        "runtime": args.runtime,
        "model": args.model,
        "runtime_version": args.runtime_version,
        "port": args.port,
        "pid": args.pid,
        "hold_deadline_epoch": args.hold_deadline_epoch,
    }
    for name in ("service_id", "provider", "runtime", "model", "runtime_version"):
        _text(fields[name], name, r"[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}")
    _port(args.port, "port")
    write_ready_record(root, args.file, fields, args.key_file)
    print(f"ready record written: {args.file}")
    return 0


def scrub_paths(
    root: Path, relatives: Sequence[str], secret_names: Sequence[str]
) -> dict[str, int]:
    """Remove the given trees below the scrub roots and the named files in ``.secrets/``."""

    # Every request is validated before anything is deleted, and no deletion ever follows a
    # link: a symlink or junction in a middle segment (the scrub root and `.secrets`
    # included) is refused, one in the last segment is removed without touching its target.
    base = resolve_in_root(root, ".")
    targets: list[Path] = []
    for relative in relatives:
        parts = PurePosixPath(relative.replace("\\", "/")).parts
        if (
            not parts
            or parts[0] not in SCRUB_ROOTS
            # Windows strips a trailing dot or space, so such a part is never a plain name.
            or any(
                part in ("", ".", "..") or ":" in part or part[-1:] in (".", " ") for part in parts
            )
        ):
            raise VastHostError(f"scrub is limited to {SCRUB_ROOTS}")
        target = base.joinpath(*parts)
        for depth in range(1, len(parts)):
            if _is_link(base.joinpath(*parts[:depth])):
                raise VastHostError("scrub path crosses a link or junction")
        targets.append(target)
    for name in secret_names:
        if not _SECRET_NAME_PATTERN.fullmatch(name):
            raise VastHostError("a scrubbed secret must be a plain file name in .secrets/")
    secrets_dir = base / ".secrets"
    if secret_names and _is_link(secrets_dir):
        raise VastHostError("scrub path crosses a link or junction")
    counts = {"removed_files": 0, "removed_dirs": 0}
    for target in targets:
        _remove_without_following(target, counts)
    for name in secret_names:
        path = secrets_dir / name
        if _is_link(path) or path.is_file():
            _remove_without_following(path, counts)
    return counts


def _is_link(path: Path) -> bool:
    """A symlink, or a Windows directory junction (which ``is_symlink`` does not report)."""

    return path.is_symlink() or path.is_junction()


def _remove_without_following(path: Path, counts: dict[str, int]) -> None:
    """Delete ``path``; a link or junction is removed itself, never its target, at any depth."""

    if _is_link(path):
        try:
            path.unlink()
        except OSError:
            if os.name != "nt":
                raise
            # Some Windows directory links and junctions are removable with rmdir only;
            # rmdir on a link removes the link, never the directory it points to.
            os.rmdir(path)
        counts["removed_files"] += 1
        return
    if not path.exists():
        return
    if not path.is_dir():
        path.unlink()
        counts["removed_files"] += 1
        return
    # Iterative post-order walk (no recursion limit): a directory is removed after its
    # entries; a link or junction entry is removed itself and never entered.
    stack: list[tuple[Path, bool]] = [(path, False)]
    while stack:
        current, expanded = stack.pop()
        if expanded:
            current.rmdir()
            counts["removed_dirs"] += 1
            continue
        stack.append((current, True))
        with os.scandir(current) as entries:
            children = [Path(entry.path) for entry in entries]
        for child in children:
            if _is_link(child) or not child.is_dir():
                _remove_without_following(child, counts)
            else:
                stack.append((child, False))


def _cmd_scrub(args: argparse.Namespace) -> int:
    """Remove run state and session keys; destroying the instance is the real guarantee."""

    root = Path(args.project_root).resolve()
    print(json.dumps(scrub_paths(root, args.path, args.secret), sort_keys=True))
    return 0


def _cmd_vlm_command(args: argparse.Namespace) -> int:
    """Print the managed VLM server argument vector (one token per line) or one field of it."""

    from image_correction.config import load_runtime_settings
    from image_correction.qwen_service import managed_qwen_server_config

    resolved = load_runtime_settings(args.config, args.project_root)
    try:
        server = managed_qwen_server_config(resolved)
    except ValueError as error:
        raise VastHostError(f"the VLM server config is invalid: {error}") from error
    if server.host != LOOPBACK_HOST:
        raise VastHostError("the VLM server must listen on loopback")
    if args.field == "port":
        print(server.port)
    elif args.field == "alias":
        print(server.model_alias)
    elif args.field == "model":
        print(server.model_path)
    elif args.field == "mmproj":
        print(server.mmproj_path)
    elif args.field == "context":
        print(server.context_size)
    else:
        for token in server.command():
            if "\n" in token:
                raise VastHostError("a VLM server argument contains a newline")
            print(token)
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
    preflight.add_argument("--skip-tools", action="store_true")
    preflight.set_defaults(func=_cmd_preflight)
    vram = sub.add_parser("vram-plan", help="Print the VRAM cap, VLM estimate and residency plan")
    common(vram)
    vram.set_defaults(func=_cmd_vram_plan)
    profile = sub.add_parser("profile", help="Write the derived configs/evaluation/*.local.yaml")
    common(profile)
    profile.add_argument("--base-config", default="configs/dev.yaml")
    profile.add_argument("--output", default="configs/evaluation/vast-l40s.local.yaml")
    profile.add_argument(
        "--embedding-base-config", default="configs/services/embedding.example.yaml"
    )
    profile.add_argument(
        "--embedding-output", default="configs/evaluation/vast-l40s-embedding.local.yaml"
    )
    profile.set_defaults(func=_cmd_profile)
    steps = sub.add_parser("steps", help="Print the ordered step schedule")
    common(steps, gpu_inputs=False)
    steps.add_argument("--phase", choices=STEP_PHASES, default=None)
    steps.add_argument("--only", action="append", default=None)
    steps.add_argument("--format", choices=("table", "json"), default="table")
    steps.add_argument("--ids", action="store_true", help="Print only the selected step ids")
    steps.add_argument("--group", default=None, help="Keep only this parallel group")
    steps.add_argument("--blocking", choices=("yes", "no"), default=None)
    steps.set_defaults(func=_cmd_steps)
    plan = sub.add_parser("run-plan", help="Run (or dry-run) the ordered plan steps")
    common(plan)
    plan.add_argument("--phase", choices=STEP_PHASES, default=None)
    plan.add_argument("--only", action="append", default=None)
    plan.add_argument("--dry-run", action="store_true")
    plan.add_argument("--run-id", default=None)
    plan.add_argument("--config", default="configs/evaluation/vast-l40s.local.yaml")
    plan.add_argument(
        "--embedding-config", default="configs/evaluation/vast-l40s-embedding.local.yaml"
    )
    plan.add_argument("--python", default=None)
    plan.add_argument("--deadline-minutes", type=float, default=None)
    plan.add_argument("--session-start-file", default=None)
    plan.add_argument("--rental-start-epoch", default=None)
    plan.add_argument("--cut", type=int, default=0)
    plan.set_defaults(func=_cmd_run_plan)
    free = sub.add_parser("gpu-free", help="Wait until GPU memory is released")
    common(free, gpu_inputs=False)
    free.set_defaults(func=_cmd_gpu_free)
    used = sub.add_parser("gpu-used", help="Print GPU memory in use and the compute pids")
    used.set_defaults(func=_cmd_gpu_used)
    watch = sub.add_parser("watch", help="Kill a process group that exceeds the VRAM cap")
    common(watch)
    watch.add_argument("--pid", required=True)
    watch.add_argument("--cap-bytes", type=int, default=None)
    watch.add_argument("--hold-deadline-epoch", default=None)
    watch.set_defaults(func=_cmd_watch)
    holder = sub.add_parser("holder-time", help="Verify the holder has work time before launch")
    holder.add_argument("--project-root", default=".")
    holder.add_argument("--hold-deadline-epoch", required=True)
    holder.set_defaults(func=_cmd_holder_time)
    holder_state = sub.add_parser("holder-state", help="Verify the state of the given holder PID")
    holder_state.add_argument("--pid", required=True, type=int)
    holder_state.set_defaults(func=_cmd_holder_state)
    flux = sub.add_parser("acquire-flux", help="Acquire the FLUX.2 Klein bundle for one route")
    flux.add_argument("--project-root", default=".")
    flux.add_argument("--config", required=True)
    flux.add_argument("--route-id", default="flux2-klein")
    flux.add_argument("--use-hf-token", action="store_true")
    flux.set_defaults(func=_cmd_acquire_flux)
    get = sub.add_parser("get", help="Print one host profile value by dotted path")
    common(get, gpu_inputs=False)
    get.add_argument("key")
    get.add_argument("--lines", action="store_true")
    get.set_defaults(func=_cmd_get)
    deadline = sub.add_parser("deadline-check", help="Refuse a step that no longer fits")
    common(deadline, gpu_inputs=False)
    deadline.add_argument("--step", required=True)
    deadline.add_argument("--deadline-minutes", type=float, default=None)
    deadline.add_argument("--session-start-file", default=None)
    deadline.set_defaults(func=_cmd_deadline_check)
    store = sub.add_parser("store-token", help="Store a one-line secret from stdin (mode 0600)")
    store.add_argument("--project-root", default=".")
    store.add_argument("--file", default=".secrets/huggingface.token")
    store.set_defaults(func=_cmd_store_token)
    jget = sub.add_parser("json-get", help="Print one value of a JSON file by dotted key")
    jget.add_argument("--project-root", default=".")
    jget.add_argument("--file", required=True)
    jget.add_argument("key")
    jget.set_defaults(func=_cmd_json_get)
    redact = sub.add_parser("redact-key", help="Replace the service key inside log files")
    redact.add_argument("--project-root", default=".")
    redact.add_argument("--key-file", required=True)
    redact.add_argument("--target", action="append", required=True)
    redact.set_defaults(func=_cmd_redact_key)
    find = sub.add_parser("find-tool", help="Print the directory holding an executable")
    common(find, gpu_inputs=False)
    find.add_argument("--tool", required=True)
    find.set_defaults(func=_cmd_find_tool)
    wait = sub.add_parser("wait-http", help="Wait for HTTP 200 while a pid stays alive")
    common(wait, gpu_inputs=False)
    wait.add_argument("--url", action="append", required=True)
    wait.add_argument("--pid", type=int, default=None)
    wait.add_argument("--timeout-seconds", type=float, default=None)
    wait.add_argument("--api-key-file", default=None)
    wait.set_defaults(func=_cmd_wait_http)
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
    probe.add_argument("--edit-image", default=None)
    probe.add_argument("--output-dir", required=True)
    probe.set_defaults(func=_cmd_probe_images)
    refs = sub.add_parser(
        "probe-references", help="Probe an Images Edit endpoint with N real input images"
    )
    common(refs, gpu_inputs=False)
    refs.add_argument("--base-url", required=True)
    refs.add_argument("--model", required=True)
    refs.add_argument("--api-key-file", required=True)
    refs.add_argument("--count", type=int, required=True)
    refs.add_argument("--field-name", required=True, choices=IMAGE_FIELD_NAMES)
    refs.add_argument("--image-size", required=True)
    refs.add_argument("--timeout-seconds", type=float, required=True)
    refs.add_argument("--output-dir", required=True)
    refs.set_defaults(func=_cmd_probe_references)
    vlm_probe = sub.add_parser(
        "probe-vlm", help="Call-and-parse check of a loopback chat endpoint (decision 408)"
    )
    common(vlm_probe, gpu_inputs=False)
    vlm_probe.add_argument("--base-url", required=True)
    vlm_probe.add_argument("--model", required=True)
    vlm_probe.add_argument("--api-key-file", default=None)
    vlm_probe.add_argument("--image", action="store_true", help="also send one solid-colour image")
    vlm_probe.add_argument("--require-image-seen", action="store_true")
    vlm_probe.add_argument("--record-name", default="probe-vlm.json")
    vlm_probe.add_argument("--output-dir", required=True)
    vlm_probe.set_defaults(func=_cmd_probe_vlm)
    bind = sub.add_parser("verify-bind", help="Fail unless every port listens on loopback only")
    bind.add_argument("--port", action="append", type=int, required=True)
    bind.add_argument("--pgid", type=int, default=None)
    bind.set_defaults(func=_cmd_verify_bind)
    proxy = sub.add_parser("serve-proxy", help="Loopback key-checking proxy for SGLang")
    common(proxy, gpu_inputs=False)
    proxy.add_argument("--api-key-file", required=True)
    proxy.add_argument("--listen-port", type=int, default=0)
    proxy.add_argument("--upstream-port", type=int, default=0)
    proxy.set_defaults(func=_cmd_serve_proxy)
    auth = sub.add_parser("check-auth", help="Prove a missing and a wrong key are refused")
    common(auth, gpu_inputs=False)
    auth.add_argument("--base-url", required=True)
    auth.add_argument("--api-key-file", required=True)
    auth.add_argument("--path", default="/v1/models")
    auth.set_defaults(func=_cmd_check_auth)
    session = sub.add_parser("session-start", help="Write the session start marker once")
    session.add_argument("--project-root", default=".")
    session.add_argument("--file", default=None)
    session.add_argument("--host-profile", default=None)
    session.add_argument("--rental-start-epoch", default=None)
    session.add_argument("--minimum-rental-elapsed-seconds", default=None)
    session.add_argument("--rental-boot-sample", default=None)
    session.add_argument(
        "--verify", action="store_true", help="Require a matching staged rental origin"
    )
    session.set_defaults(func=_cmd_session_start)
    sampling = sub.add_parser("rental-boot-sample", help="Read this host's boot clock sample")
    sampling.set_defaults(func=_cmd_rental_boot_sample)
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
    record.add_argument("--check", action="append", default=[])
    record.add_argument("--label", action="append", default=[])
    record.add_argument("--verify-json", default=None)
    record.add_argument("--output", required=True)
    record.set_defaults(func=_cmd_runtime_record)
    foreign = sub.add_parser(
        "foreign-credentials", help="Fail when the host holds a credential besides the HF token"
    )
    foreign.add_argument("--project-root", default=".")
    foreign.add_argument("--allow", action="append", default=[], help="A session service key name")
    foreign.add_argument(
        "--profile",
        default="",
        help="Remote profile whose services' key files are the expected session keys",
    )
    foreign.set_defaults(func=_cmd_foreign_credentials)
    ready = sub.add_parser("write-ready", help="Write the ready record of one held service")
    ready.add_argument("--project-root", default=".")
    ready.add_argument("--file", required=True)
    ready.add_argument("--key-file", required=True)
    ready.add_argument("--service-id", required=True)
    ready.add_argument("--provider", required=True)
    ready.add_argument("--runtime", required=True)
    ready.add_argument("--model", required=True)
    ready.add_argument("--runtime-version", required=True)
    ready.add_argument("--port", type=int, required=True)
    ready.add_argument("--pid", type=int, required=True)
    ready.add_argument("--hold-deadline-epoch", type=int, required=True)
    ready.set_defaults(func=_cmd_write_ready)
    scrub = sub.add_parser("scrub", help="Remove run state below .tmp/ and runs/ and session keys")
    scrub.add_argument("--project-root", default=".")
    scrub.add_argument("--path", action="append", default=[])
    scrub.add_argument("--secret", action="append", default=[])
    scrub.set_defaults(func=_cmd_scrub)
    vlm = sub.add_parser("vlm-command", help="Print the managed VLM server command")
    vlm.add_argument("--project-root", default=".")
    vlm.add_argument("--config", default="configs/evaluation/vast-l40s.local.yaml")
    vlm.add_argument(
        "--field", choices=("argv", "port", "alias", "model", "mmproj", "context"), default="argv"
    )
    vlm.set_defaults(func=_cmd_vlm_command)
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
