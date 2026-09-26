"""Live qualification of one managed ``editor-serve`` OpenAI Images Edit endpoint.

R2 WP12-B1. A correction ``openai_images_edit`` route that targets a managed, loopback
``editor-serve`` binds ``openai_images_edit_probe_v2`` capability evidence of that exact
endpoint. This driver produces it only from observed behavior:

* it starts the real configured ``editor-serve`` as an owned child (a Windows Job holds the
  whole process tree, as in the FLUX HTTP harness), after checking that the listener port
  is free, so the endpoint it calls is the one it owns;
* it calls ``POST /v1/images/edits`` through the pinned OpenAI SDK with the same request
  shape and extension-field projection as the correction adapter;
* it exercises the refusals (wrong model, empty mask, mask geometry), full and partial
  native-mask edits, every listener extension field with a non-default value, and rounds
  of concurrent requests whose service admission times give the P2-A arrival gaps;
* it waits for the served scheduler to drain and release the model, stops the tree,
  confirms the endpoint is gone and the GPU returned to its baseline, and only then writes
  the full report and the evidence that binds the report's SHA-256.

A run that does not pass writes a fixed-code failure record and no evidence. Live runs are
Windows-only; other platforms fail closed before any process starts, because the plain
``editor-serve`` child has no Linux parent-death hook (the same limit as the FLUX harness).
"""

from __future__ import annotations

import argparse
import base64
import binascii
import ctypes
import hashlib
import importlib.metadata
import io
import json
import math
import os
import platform
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageChops, ImageStat

from .config import (
    OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
)
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    ConcurrencyMode,
    EditorCapabilities,
    IdempotencySupport,
    MaskTransport,
    ReferenceSupport,
)
from .editor_process import (
    _creation_flags,
    _process_tree_rss_bytes,
    project_editor_environment,
    project_editor_python,
)
from .editor_smoke import (
    _EDIT_REGION_MIN_MAE,
    _OUTSIDE_MASK_MAX_MAE,
    _VRAM_RETURN_TOLERANCE_MIB,
    _backend_config,
    _process_config,
    _verify_configured_snapshot,
)
from .flux2_private_http import service_settle_failures
from .image_headers import read_encoded_image_header
from .openai_images_editor import (
    OPENAI_IMAGES_EDIT_EVIDENCE_REVISION,
    OPENAI_SDK_REVISION,
    ExtensionField,
    OpenAIImagesEditCapabilityEvidence,
    _extension_body,
)
from .openai_transport_safety import reject_ambient_openai_configuration
from .qwen_client import validate_base_url
from .qwen_smoke import _gpu_memory_snapshot, _process_rss_bytes
from .r1_cli_manifests import runtime_settings_sha256
from .runtime_pins import (
    DIFFUSERS_COMMIT,
    DIFFUSERS_DISTRIBUTION,
    DIFFUSERS_RUNTIME_LABEL,
    DIFFUSERS_SOURCE_URL,
    DIFFUSERS_VERSION,
    RuntimePinError,
    verify_vcs_distribution,
)
from .safe_artifact_io import read_bounded_project_file
from .sam3_process_ownership import WindowsJob, WindowsOwnedProcess

REPORT_NAME = "images-edit-qualification.json"
EVIDENCE_NAME = "images-edit-capability.json"
FAILURE_NAME = "images-edit-failure.json"
SERVER_LOG_NAME = "editor-serve.log"
REPORT_SCHEMA_VERSION = "images_edit_served_qualification_v1"
# Protocol-bound parser limits of this driver's own inputs and service-info reads.
MAX_REPORT_BYTES = 4 * 1024 * 1024
MAX_SERVICE_INFO_BYTES = 4 * 1024 * 1024
MIN_POLL_MILLISECONDS = 50
MAX_POLL_MILLISECONDS = 5_000
MAX_CONCURRENT_ROUNDS = 8
MAX_SEED = 0x7FFF_FFFF_FFFF_FFFF
MAX_CPU_SAMPLES = 100_000
# Protocol-bound probe value: a model name no served endpoint can carry.
WRONG_MODEL = "images-edit-qualification-wrong-model"
# Test-fixture geometry, the same centered box the SDXL base qualification uses.
PARTIAL_MARGIN_DIVISOR = 4
_SUPPORTED_MASK_ENCODINGS = frozenset({"openai_alpha", "binary"})
_EXTENSION_FIELDS: tuple[ExtensionField, ...] = ("seed", "strength")
_RUNTIME_DISTRIBUTIONS = (
    "torch",
    "diffusers",
    "transformers",
    "accelerate",
    "safetensors",
    "openai",
    "httpx",
    "fastapi",
    "starlette",
    "uvicorn",
    "python-multipart",
    "pillow",
    "numpy",
)
IMPLEMENTATION_FILES = (
    "images_edit_qualification.py",
    "images_edit_endpoint.py",
    "editor_service.py",
    "managed_service_server.py",
    "service_boundary.py",
    "openai_images_editor.py",
    "masking.py",
    "image_headers.py",
    "editor_contracts.py",
    "editor_process.py",
    "editor_worker.py",
    "editor_worker_protocol.py",
    "concurrency.py",
    "local_editor.py",
)


class ImagesEditQualificationError(RuntimeError):
    """The served endpoint lacks a complete, passing live qualification."""


@dataclass(frozen=True, slots=True)
class EndpointProbe:
    """Everything the endpoint exercise needs; built and validated by the plan."""

    base_url: str
    model: str
    source: bytes
    width: int
    height: int
    mask_encoding: str
    prompt: str
    seed: int
    strength: float | None
    concurrency: int
    rounds: int
    request_timeout_seconds: float
    settle_timeout_seconds: float
    poll_seconds: float
    max_response_bytes: int
    max_image_pixels: int
    api_key: str


@dataclass(frozen=True, slots=True)
class ImagesEditQualificationPlan:
    """A validated live qualification of one route's managed endpoint."""

    route_id: str
    binding: OpenAIImagesEditorSettings
    local: LocalEditorSettings
    service_id: str
    service_base_url: str
    port: int
    source_path: Path
    source_sha256: str
    output_directory: Path
    readiness_timeout_seconds: float
    teardown_timeout_seconds: float
    gpu_ids: tuple[int, ...]
    probe: EndpointProbe


@dataclass(frozen=True, slots=True)
class RoundObservation:
    """What the service reported for one round of concurrent requests."""

    round_index: int
    request_count: int
    batch_sizes: tuple[int, ...]
    micro_batched: bool
    concurrently_admitted: int
    arrival_gaps_ms: tuple[float, ...]
    max_arrival_gap_ms: float
    client_elapsed_seconds: tuple[float, ...]
    batch_seconds: tuple[float, ...]


@dataclass(slots=True)
class ExerciseResult:
    """Observed endpoint behavior of one exercise."""

    cases: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[RoundObservation] = field(default_factory=list)
    extension_fields_tested: set[str] = field(default_factory=set)
    completed_requests: int = 0
    service_info_before: dict[str, Any] = field(default_factory=dict)
    service_info_after: dict[str, Any] = field(default_factory=dict)


def implementation_files_sha256() -> dict[str, str]:
    """Return each served-path file's SHA-256 (the report binds the exact code)."""

    here = Path(__file__).parent
    return {
        name: hashlib.sha256((here / name).read_bytes()).hexdigest()
        for name in IMPLEMENTATION_FILES
    }


def implementation_sha256() -> str:
    """Bind the served endpoint, its scheduler and this driver, not mutable Git state."""

    digest = hashlib.sha256()
    here = Path(__file__).parent
    for name in IMPLEMENTATION_FILES:
        digest.update(name.encode("ascii") + b"\0")
        digest.update((here / name).read_bytes() + b"\0")
    return digest.hexdigest()


def select_served_binding(
    settings: RuntimeSettings, route_id: str
) -> tuple[OpenAIImagesEditorSettings, LocalEditorSettings]:
    """Return the route's Images Edit binding and the one managed listener it targets.

    Only a self-hosted, keyless, plaintext loopback binding without references is in
    scope: the driver owns that listener and speaks to it without credentials.
    """

    editor = settings.editor
    route = editor.services.get(route_id)
    if route is None or route.protocol != "openai_images_edit" or not route.enabled:
        raise ImagesEditQualificationError("route is not an enabled openai_images_edit route")
    binding = editor.openai_images_for_route(route_id)
    if binding is None:
        raise ImagesEditQualificationError("route has no Images Edit binding")
    if (
        binding.data_boundary != "self_hosted"
        or binding.allow_remote_endpoint
        or binding.service_api_key_file is not None
        or binding.tls_ca_bundle_file is not None
    ):
        raise ImagesEditQualificationError(
            "only a self-hosted keyless loopback Images Edit binding is qualified here"
        )
    if (
        binding.max_reference_images != 0
        or binding.output_format != "png"
        or binding.fixed_output_width is not None
        or binding.fixed_output_height is not None
        or binding.mask_encoding not in _SUPPORTED_MASK_ENCODINGS
    ):
        raise ImagesEditQualificationError(
            "the binding needs references, a fixed canvas or a mask encoding this driver "
            "does not exercise"
        )
    try:
        base = validate_base_url(binding.base_url, allow_remote_endpoint=False)
    except ValueError as error:
        raise ImagesEditQualificationError("binding base URL is not loopback") from error
    listeners: list[LocalEditorSettings] = []
    for local in (editor.local, *editor.local_services.values()):
        if local is None or local.deployment_mode != "managed_local" or not local.base_url:
            continue
        if validate_base_url(local.base_url, allow_remote_endpoint=True) != base:
            continue
        if local not in listeners:
            listeners.append(local)
    if len(listeners) != 1:
        raise ImagesEditQualificationError("binding does not target exactly one managed listener")
    local = listeners[0]
    api = local.service
    if (
        api is None
        or api.tls.mode != "none"
        or api.inbound_api_key_file is not None
        or local.images_edit is None
    ):
        raise ImagesEditQualificationError(
            "managed listener must serve Images Edit over plaintext loopback without a key"
        )
    if local.images_edit.mask_encoding != binding.mask_encoding or not set(
        binding.extension_fields
    ).issubset(local.images_edit.extension_fields):
        raise ImagesEditQualificationError("binding differs from its managed endpoint")
    if binding.max_concurrent_requests > local.max_concurrent_requests:
        raise ImagesEditQualificationError("binding concurrency exceeds the managed listener")
    if local.device != "cuda" or not local.gpu_ids:
        raise ImagesEditQualificationError("managed listener has no configured CUDA GPU")
    if local.backend != "sdxl_inpainting":
        # The artifact preflight and the runtime identity binding below are SDXL/Diffusers
        # specific; a WeeLLM backend needs its own before this driver may qualify it.
        raise ImagesEditQualificationError(
            "served-endpoint qualification is implemented for sdxl_inpainting only"
        )
    return binding, local


def plan_images_edit_qualification(
    resolved: ResolvedRuntimeSettings,
    *,
    route_id: str,
    source_path: Path,
    source_sha256: str,
    output_directory: Path,
    prompt: str,
    seed: int,
    strength: float | None,
    concurrent_rounds: int,
    poll_milliseconds: int,
) -> ImagesEditQualificationPlan:
    """Validate every operator input and profile setting before any process starts."""

    binding, local = select_served_binding(resolved.settings, route_id)
    assert local.service is not None and local.images_edit is not None
    paths = resolved.project_paths
    if type(concurrent_rounds) is not int or not 1 <= concurrent_rounds <= MAX_CONCURRENT_ROUNDS:
        raise ImagesEditQualificationError("concurrent round count is outside its bound")
    if type(poll_milliseconds) is not int or not (
        MIN_POLL_MILLISECONDS <= poll_milliseconds <= MAX_POLL_MILLISECONDS
    ):
        raise ImagesEditQualificationError("poll interval is outside its bound")
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ImagesEditQualificationError("seed is outside its bound")
    accepts_strength = "strength" in local.images_edit.extension_fields
    if accepts_strength:
        if (
            not isinstance(strength, float)
            or not math.isfinite(strength)
            or not 0 < strength < 1
            or strength == local.strength
        ):
            # The extension field is exercised with a value the profile does not default to.
            raise ImagesEditQualificationError(
                "strength must be a float in (0, 1) that differs from the profile default"
            )
    elif strength is not None:
        raise ImagesEditQualificationError("the managed endpoint does not accept strength")
    prompt_limit = min(binding.max_prompt_characters, local.max_prompt_characters)
    if not isinstance(prompt, str) or not prompt.strip() or "\x00" in prompt:
        raise ImagesEditQualificationError("prompt is required")
    if len(prompt) > prompt_limit:
        raise ImagesEditQualificationError("prompt exceeds the configured bound")
    if not isinstance(source_sha256, str) or len(source_sha256) != 64:
        raise ImagesEditQualificationError("source SHA-256 is invalid")
    try:
        source_file = paths.resolve(source_path, approved_directories={"runs"}, require_exists=True)
        output = paths.resolve(output_directory, approved_directories={"runs"})
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError("source or output path is outside runs/") from error
    if output.exists() or not output.parent.is_dir():
        raise ImagesEditQualificationError("output directory must be new, under an existing parent")
    byte_limit = min(binding.max_input_image_bytes, local.max_image_bytes)
    try:
        source = read_bounded_project_file(
            source_file,
            max_bytes=byte_limit,
            project_root=paths.root,
            expected_sha256=source_sha256.lower(),
        )
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError("source image is invalid or its hash differs") from error
    width, height = validate_source_geometry(source, binding=binding, local=local)
    listener_url = validate_base_url(local.base_url, allow_remote_endpoint=True)
    port = urlsplit(listener_url).port
    if port is None or port != local.service.port:
        raise ImagesEditQualificationError("listener URL and port differ")
    assert local.worker_startup_timeout_seconds is not None
    assert local.worker_shutdown_seconds is not None
    assert local.worker_kill_seconds is not None
    teardown = (
        float(local.service.graceful_shutdown_seconds)
        + local.worker_shutdown_seconds
        + local.worker_kill_seconds
    )
    assert local.gpu_ids is not None
    probe = EndpointProbe(
        base_url=validate_base_url(binding.base_url, allow_remote_endpoint=False),
        model=binding.model,
        source=source,
        width=width,
        height=height,
        mask_encoding=binding.mask_encoding,
        prompt=prompt,
        seed=seed,
        strength=strength if accepts_strength else None,
        concurrency=binding.max_concurrent_requests,
        rounds=concurrent_rounds,
        request_timeout_seconds=binding.request_timeout_seconds,
        settle_timeout_seconds=teardown,
        poll_seconds=poll_milliseconds / 1_000,
        max_response_bytes=binding.max_response_bytes,
        max_image_pixels=min(binding.max_output_pixels, local.max_image_pixels),
        api_key=OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY,
    )
    return ImagesEditQualificationPlan(
        route_id=route_id,
        binding=binding,
        local=local,
        service_id=local.service.service_id,
        service_base_url=listener_url,
        port=port,
        source_path=source_file,
        source_sha256=source_sha256.lower(),
        output_directory=output,
        readiness_timeout_seconds=local.worker_startup_timeout_seconds,
        teardown_timeout_seconds=teardown,
        gpu_ids=tuple(local.gpu_ids),
        probe=probe,
    )


def validate_source_geometry(
    source: bytes, *, binding: OpenAIImagesEditorSettings, local: LocalEditorSettings
) -> tuple[int, int]:
    """Require a PNG source inside both the binding's and the listener's envelopes."""

    try:
        header = read_encoded_image_header(source, max_image_pixels=local.max_image_pixels)
    except ValueError as error:
        raise ImagesEditQualificationError("source image cannot be read") from error
    width, height = header.width, header.height
    assert local.source_min_side is not None
    assert local.source_max_side is not None
    assert local.source_max_pixels is not None
    if (
        header.media_type != "image/png"
        or width % binding.source_size_multiple
        or height % binding.source_size_multiple
        or min(width, height) < local.source_min_side
        or max(width, height) > local.source_max_side
        or width * height > min(local.source_max_pixels, binding.max_input_pixels)
    ):
        raise ImagesEditQualificationError("source geometry is outside the configured envelope")
    return width, height


def wire_mask(
    encoding: str, width: int, height: int, box: tuple[int, int, int, int] | None
) -> bytes:
    """Encode one wire mask; ``box`` is the editable region, None selects nothing."""

    if encoding == "openai_alpha":
        image = Image.new("RGBA", (width, height), (0, 0, 0, 255))
        if box is not None:
            image.paste((0, 0, 0, 0), box)
    elif encoding == "binary":
        image = Image.new("L", (width, height), 0)
        if box is not None:
            image.paste(255, box)
    else:
        raise ImagesEditQualificationError("mask encoding is not exercised by this driver")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def partial_box(width: int, height: int) -> tuple[int, int, int, int]:
    left, top = width // PARTIAL_MARGIN_DIVISOR, height // PARTIAL_MARGIN_DIVISOR
    return left, top, width - left, height - top


def difference_metrics(
    source: bytes, candidate: bytes, box: tuple[int, int, int, int]
) -> dict[str, float]:
    """Mean absolute RGB difference overall, inside and outside the editable box."""

    with (
        Image.open(io.BytesIO(source)) as loaded_source,
        Image.open(io.BytesIO(candidate)) as loaded_candidate,
    ):
        before = loaded_source.convert("RGB")
        after = loaded_candidate.convert("RGB")
    if before.size != after.size:
        raise ImagesEditQualificationError("candidate geometry differs from the source")
    difference = ImageChops.difference(before, after)
    inside_mask = Image.new("L", before.size, 0)
    inside_mask.paste(255, box)
    outside_mask = inside_mask.point(lambda value: 255 - value)
    result = {
        "overall_mae": sum(ImageStat.Stat(difference).mean) / 3,
        "inside_mae": sum(ImageStat.Stat(difference, mask=inside_mask).mean) / 3,
        "outside_mae": sum(ImageStat.Stat(difference, mask=outside_mask).mean) / 3,
    }
    return {name: round(value, 6) for name, value in result.items()}


def require_mask_locality(metrics: Mapping[str, float]) -> None:
    """Apply the SDXL base qualification's partial-mask bounds to a served edit.

    The edit must change the editable box, stay within the outside bound and change the
    box more than its surroundings; an inverted mask polarity fails the last check.
    """

    if not (
        metrics["inside_mae"] >= _EDIT_REGION_MIN_MAE
        and metrics["outside_mae"] <= _OUTSIDE_MASK_MAX_MAE
        and metrics["inside_mae"] > metrics["outside_mae"]
    ):
        raise ImagesEditQualificationError("partial-mask edit is not local to its mask")


def analyze_round(
    round_index: int,
    batches: Sequence[Mapping[str, Any]],
    *,
    expected_requests: int,
    client_elapsed_seconds: Sequence[float],
) -> RoundObservation:
    """Derive overlap and P2-A arrival gaps from the service's completed batches.

    Gaps are measured from each caller's service admission time, so they include the
    HTTP transfer, multipart parsing and request validation the batch window must cover.
    """

    request_ids: list[str] = []
    admissions: list[float] = []
    ends: list[float] = []
    sizes: list[int] = []
    durations: list[float] = []
    for batch in batches:
        ids = tuple(batch["request_ids"])
        admitted = tuple(float(value) for value in batch["admitted_monotonic"])
        if batch.get("outcome") != "completed" or len(admitted) != len(ids) or not ids:
            raise ImagesEditQualificationError(
                "a round batch did not complete with admission times"
            )
        request_ids.extend(ids)
        admissions.extend(admitted)
        ends.append(float(batch["ended_monotonic"]))
        sizes.append(len(ids))
        durations.append(
            round(float(batch["ended_monotonic"]) - float(batch["started_monotonic"]), 3)
        )
    if len(request_ids) != expected_requests or len(set(request_ids)) != expected_requests:
        raise ImagesEditQualificationError("round batches do not account for every request")
    ordered = sorted(admissions)
    first_end = min(ends)
    gaps = tuple(round((value - ordered[0]) * 1_000, 3) for value in ordered[1:])
    return RoundObservation(
        round_index=round_index,
        request_count=expected_requests,
        batch_sizes=tuple(sizes),
        micro_batched=any(size >= 2 for size in sizes),
        concurrently_admitted=sum(1 for value in admissions if value < first_end),
        arrival_gaps_ms=gaps,
        max_arrival_gap_ms=max(gaps, default=0.0),
        client_elapsed_seconds=tuple(round(value, 3) for value in client_elapsed_seconds),
        batch_seconds=tuple(durations),
    )


def fetch_service_info(service_base_url: str, timeout_seconds: float) -> dict[str, Any]:
    """Read ``service-info`` with a bounded body; the listener checks no key."""

    with (
        httpx.Client(follow_redirects=False, trust_env=False, timeout=timeout_seconds) as client,
        client.stream(
            "GET", f"{service_base_url}/service-info", headers={"Accept-Encoding": "identity"}
        ) as response,
    ):
        response.raise_for_status()
        payload = bytearray()
        for chunk in response.iter_raw(chunk_size=65_536):
            payload.extend(chunk)
            if len(payload) > MAX_SERVICE_INFO_BYTES:
                raise ValueError("service-info exceeded its protocol bound")
    result = json.loads(payload)
    if not isinstance(result, dict):
        raise ValueError("service-info is invalid")
    return result


def _settled(
    fetch: Callable[[], dict[str, Any]],
    expected_completed: int,
    *,
    settle_seconds: float,
    poll_seconds: float,
) -> dict[str, Any]:
    """Return service-info once drained and idle; bounded by the teardown budget."""

    deadline = time.monotonic() + settle_seconds
    while True:
        info = fetch()
        failures = service_settle_failures(info, expected_completed)
        if not failures:
            return info
        if time.monotonic() >= deadline:
            raise ImagesEditQualificationError(
                "served scheduler did not settle: " + ", ".join(failures)
            )
        time.sleep(poll_seconds)


def _openai_client(probe: EndpointProbe) -> Any:
    import openai
    from openai import DefaultHttpxClient, OpenAI

    if f"openai-{openai.__version__}" != OPENAI_SDK_REVISION:
        raise ImagesEditQualificationError("installed OpenAI SDK revision is not the pinned one")
    reject_ambient_openai_configuration()
    return OpenAI(
        api_key=probe.api_key,
        admin_api_key="",
        organization="",
        project="",
        webhook_secret="",
        base_url=probe.base_url,
        timeout=probe.request_timeout_seconds,
        max_retries=0,
        default_headers={},
        default_query={},
        http_client=DefaultHttpxClient(follow_redirects=False, trust_env=False),
    )


def _call_edit(
    client: Any,
    probe: EndpointProbe,
    *,
    mask: bytes,
    model: str,
    extension: Mapping[str, int | float],
) -> tuple[int, str | None, bytes | None, float]:
    """One SDK call with the correction adapter's request shape; returns status and body."""

    import openai

    kwargs: dict[str, Any] = {
        "image": [("source.png", probe.source, "image/png")],
        "prompt": probe.prompt,
        "model": model,
        "n": 1,
        "output_format": "png",
        "response_format": "b64_json",
        "size": f"{probe.width}x{probe.height}",
        "stream": False,
        "timeout": probe.request_timeout_seconds,
        "mask": ("mask.png", mask, "image/png"),
    }
    if extension:
        kwargs["extra_body"] = _extension_body(extension)
    started = time.monotonic()
    try:
        response = client.images.edit(**kwargs)
    except openai.APIStatusError as error:
        code = error.code if isinstance(error.code, str) else None
        return error.status_code, code, None, time.monotonic() - started
    elapsed = time.monotonic() - started
    data = getattr(response, "data", None)
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0].b64_json, str):
        raise ImagesEditQualificationError("endpoint response is not one base64 image")
    encoded = data[0].b64_json
    if len(encoded) > probe.max_response_bytes:
        raise ImagesEditQualificationError("endpoint response exceeds the binding bound")
    try:
        candidate = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ImagesEditQualificationError("endpoint response is not base64") from error
    try:
        header = read_encoded_image_header(candidate, max_image_pixels=probe.max_image_pixels)
    except ValueError as error:
        raise ImagesEditQualificationError("endpoint candidate is not an image") from error
    if header.media_type != "image/png" or (header.width, header.height) != (
        probe.width,
        probe.height,
    ):
        raise ImagesEditQualificationError("endpoint candidate is not a source-size PNG")
    return 200, None, candidate, elapsed


def _write_new(path: Path, data: bytes) -> str:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return hashlib.sha256(data).hexdigest()


def exercise_images_edit_endpoint(
    probe: EndpointProbe,
    output: Path,
    *,
    fetch: Callable[[], dict[str, Any]],
    check_alive: Callable[[], None] = lambda: None,
) -> ExerciseResult:
    """Exercise refusals, native-mask edits, extensions and concurrent rounds.

    ``fetch`` reads the endpoint's service-info; ``check_alive`` raises when the owned
    server died. Images are written to ``output`` as they arrive, before any report.
    """

    result = ExerciseResult()
    before = fetch()
    concurrency = before.get("concurrency")
    if (
        before.get("status") != "configured"
        or not isinstance(concurrency, dict)
        or concurrency.get("admitted") != 0
        or before.get("recent_batches") != []
    ):
        raise ImagesEditQualificationError("served endpoint is not a fresh configured service")
    advertised = before.get("images_edit")
    if not isinstance(advertised, dict) or advertised.get("model") != probe.model:
        raise ImagesEditQualificationError("served endpoint model differs from the binding")
    if advertised.get("mask_encoding") != probe.mask_encoding:
        raise ImagesEditQualificationError("served mask encoding differs from the binding")
    served_fields = set(advertised.get("extension_fields", ()))
    if "seed" not in served_fields or (probe.strength is not None) != ("strength" in served_fields):
        raise ImagesEditQualificationError("served extension fields differ from the plan")
    result.service_info_before = before
    width, height = probe.width, probe.height
    box = partial_box(width, height)
    masks = {
        "empty": wire_mask(probe.mask_encoding, width, height, None),
        "full": wire_mask(probe.mask_encoding, width, height, (0, 0, width, height)),
        "partial": wire_mask(probe.mask_encoding, width, height, box),
        "geometry": wire_mask(
            probe.mask_encoding,
            width // 2,
            height // 2,
            (0, 0, width // 2, height // 2),
        ),
    }
    for name, data in masks.items():
        _write_new(output / f"mask-{name}.png", data)
    _write_new(output / "source.png", probe.source)
    client = _openai_client(probe)
    try:
        refusals = (
            ("wrong_model", masks["partial"], WRONG_MODEL, "model_mismatch"),
            ("empty_mask", masks["empty"], probe.model, "mask_invalid"),
            ("mask_geometry", masks["geometry"], probe.model, "mask_geometry_mismatch"),
        )
        for name, mask, model, expected_code in refusals:
            check_alive()
            status, code, candidate, elapsed = _call_edit(
                client, probe, mask=mask, model=model, extension={"seed": probe.seed}
            )
            if status != 400 or code != expected_code or candidate is not None:
                raise ImagesEditQualificationError(f"{name} was not refused as {expected_code}")
            result.cases.append(
                {"case": name, "status": status, "code": code, "elapsed_seconds": round(elapsed, 3)}
            )
        after_refusals = fetch()
        if after_refusals.get("concurrency", {}).get("admitted") != 0:
            raise ImagesEditQualificationError("a refused request reached the scheduler")
        edits: list[tuple[str, bytes, dict[str, int | float]]] = [
            ("full", masks["full"], {"seed": probe.seed}),
            ("partial", masks["partial"], {"seed": probe.seed}),
        ]
        if probe.strength is not None:
            edits.append(
                (
                    "partial_strength",
                    masks["partial"],
                    {"seed": probe.seed, "strength": probe.strength},
                )
            )
        for name, mask, extension in edits:
            check_alive()
            status, code, candidate, elapsed = _call_edit(
                client, probe, mask=mask, model=probe.model, extension=extension
            )
            if status != 200 or candidate is None:
                raise ImagesEditQualificationError(f"{name} edit failed with {status} {code}")
            digest = _write_new(output / f"candidate-{name}.png", candidate)
            metrics = difference_metrics(
                probe.source, candidate, (0, 0, width, height) if name == "full" else box
            )
            if name != "full":
                require_mask_locality(metrics)
            result.completed_requests += 1
            result.extension_fields_tested.update(extension)
            _settled(
                fetch,
                result.completed_requests,
                settle_seconds=probe.settle_timeout_seconds,
                poll_seconds=probe.poll_seconds,
            )
            result.cases.append(
                {
                    "case": name,
                    "status": status,
                    "elapsed_seconds": round(elapsed, 3),
                    "extension_fields": sorted(extension),
                    "candidate_file": f"candidate-{name}.png",
                    "candidate_sha256": digest,
                    "candidate_bytes": len(candidate),
                    **metrics,
                }
            )
    finally:
        client.close()
    seen: set[tuple[str, ...]] = {
        tuple(batch["request_ids"]) for batch in fetch().get("recent_batches", ())
    }
    for round_index in range(probe.rounds):
        check_alive()
        observation = _concurrent_round(probe, output, round_index, masks["partial"])
        result.completed_requests += probe.concurrency
        info = _settled(
            fetch,
            result.completed_requests,
            settle_seconds=probe.settle_timeout_seconds,
            poll_seconds=probe.poll_seconds,
        )
        fresh = [
            batch
            for batch in info.get("recent_batches", ())
            if tuple(batch["request_ids"]) not in seen
        ]
        seen.update(tuple(batch["request_ids"]) for batch in fresh)
        result.rounds.append(
            analyze_round(
                round_index,
                fresh,
                expected_requests=probe.concurrency,
                client_elapsed_seconds=observation,
            )
        )
    result.service_info_after = fetch()
    return result


def _concurrent_round(
    probe: EndpointProbe, output: Path, round_index: int, mask: bytes
) -> list[float]:
    """Send ``probe.concurrency`` identical-shape requests at once from separate clients."""

    barrier = threading.Barrier(probe.concurrency)
    outcomes: list[tuple[int, str | None, bytes | None, float] | BaseException | None] = [
        None
    ] * probe.concurrency

    def caller(index: int) -> None:
        client = _openai_client(probe)
        try:
            barrier.wait(timeout=probe.request_timeout_seconds)
            outcomes[index] = _call_edit(
                client,
                probe,
                mask=mask,
                model=probe.model,
                extension={"seed": probe.seed + index},
            )
        except BaseException as error:  # reported below; the thread must not die silently
            outcomes[index] = error
        finally:
            client.close()

    threads = [
        threading.Thread(target=caller, args=(index,), daemon=True)
        for index in range(probe.concurrency)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=probe.request_timeout_seconds + probe.settle_timeout_seconds)
    if any(thread.is_alive() for thread in threads):
        raise ImagesEditQualificationError("a concurrent caller did not finish in its bound")
    elapsed: list[float] = []
    for index, outcome in enumerate(outcomes):
        if not isinstance(outcome, tuple):
            raise ImagesEditQualificationError("a concurrent caller failed") from (
                outcome if isinstance(outcome, BaseException) else None
            )
        status, code, candidate, seconds = outcome
        if status != 200 or candidate is None:
            raise ImagesEditQualificationError(f"a concurrent edit failed with {status} {code}")
        _write_new(output / f"candidate-round{round_index}-caller{index}.png", candidate)
        elapsed.append(seconds)
    return elapsed


def build_capability_evidence(
    plan_binding: OpenAIImagesEditorSettings,
    capabilities: EditorCapabilities,
    exercise: ExerciseResult,
    *,
    report_sha256: str,
) -> OpenAIImagesEditCapabilityEvidence:
    """Derive the v2 evidence from the exercised behavior; never from the profile alone."""

    if capabilities.model_id != plan_binding.model:
        raise ImagesEditQualificationError("served model identity differs from the binding")
    if capabilities.mask_transport is not MaskTransport.NATIVE_MASK:
        raise ImagesEditQualificationError("served endpoint is not a native-mask editor")
    if capabilities.reference_support is not ReferenceSupport.NONE:
        raise ImagesEditQualificationError("served endpoint advertises references")
    names = {case["case"] for case in exercise.cases}
    required = {"wrong_model", "empty_mask", "mask_geometry", "full", "partial"}
    if not required.issubset(names):
        raise ImagesEditQualificationError("the exercise is missing a required case")
    if not set(plan_binding.extension_fields).issubset(exercise.extension_fields_tested):
        raise ImagesEditQualificationError("a bound extension field was not exercised")
    if not exercise.rounds or not any(item.micro_batched for item in exercise.rounds):
        # A service that runs every concurrent request one-by-one is not qualified.
        raise ImagesEditQualificationError("no concurrent round was micro-batched")
    observed = max(item.concurrently_admitted for item in exercise.rounds)
    if observed < plan_binding.max_concurrent_requests:
        raise ImagesEditQualificationError("observed concurrency is below the binding")
    return OpenAIImagesEditCapabilityEvidence(
        evidence_revision=OPENAI_IMAGES_EDIT_EVIDENCE_REVISION,
        report_sha256=report_sha256,
        protocol=plan_binding.protocol,
        protocol_revision=plan_binding.protocol_revision,
        endpoint_route=plan_binding.endpoint_route,
        base_url=plan_binding.base_url,
        data_boundary=plan_binding.data_boundary,
        model=plan_binding.model,
        model_variant=plan_binding.model_variant,
        provider_id=plan_binding.provider_id,
        capability_id=capabilities.capability_id,
        backend_id=capabilities.backend_id,
        model_revision=capabilities.model_revision,
        runtime_id=plan_binding.runtime_id,
        runtime_revision=plan_binding.runtime_revision,
        mask_transport=MaskTransport.NATIVE_MASK,
        mask_encoding=plan_binding.mask_encoding,
        extension_fields_tested=frozenset(
            name for name in _EXTENSION_FIELDS if name in exercise.extension_fields_tested
        ),
        source_size_multiple=plan_binding.source_size_multiple,
        qualification_kind="live_endpoint",
        production_qualified=plan_binding.production_qualification == "live_endpoint",
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        fixed_output_size=None,
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.REQUEST_OVERLAP,
        output_format="png",
        source_edit_tested=True,
        base64_output_tested=True,
        model_identity_verified=True,
        mask_empty_full_partial_tested=True,
        mask_source_canvas_tested=True,
        observed_reference_images=0,
        observed_concurrent_requests=observed,
    )


def arrival_gap_summary(rounds: Sequence[RoundObservation], window_ms: int) -> dict[str, Any]:
    """Summarize the P2-A gaps against the configured batch window."""

    gaps = [gap for item in rounds for gap in item.arrival_gaps_ms]
    return {
        "configured_batch_window_milliseconds": window_ms,
        "gaps_ms": gaps,
        "max_gap_ms": max(gaps, default=0.0),
        "min_gap_ms": min(gaps, default=0.0),
        "rounds": len(rounds),
        "micro_batched_rounds": sum(1 for item in rounds if item.micro_batched),
        "gaps_within_window": sum(1 for gap in gaps if gap <= window_ms),
    }


def verify_runtime_identity(
    binding: OpenAIImagesEditorSettings, capabilities: EditorCapabilities
) -> None:
    """Bind the served runtime to the binding's pinned Diffusers commit."""

    if binding.runtime_revision != f"diffusers:{DIFFUSERS_COMMIT}":
        raise ImagesEditQualificationError("binding runtime revision is not the pinned Diffusers")
    if capabilities.runtime_revision != DIFFUSERS_RUNTIME_LABEL:
        raise ImagesEditQualificationError("served runtime revision is not the pinned Diffusers")
    try:
        verify_vcs_distribution(
            importlib.metadata.distribution(DIFFUSERS_DISTRIBUTION),
            version=DIFFUSERS_VERSION,
            source_url=DIFFUSERS_SOURCE_URL,
            commit=DIFFUSERS_COMMIT,
        )
    except (importlib.metadata.PackageNotFoundError, RuntimePinError) as error:
        raise ImagesEditQualificationError("installed Diffusers is not the pinned build") from error


def runtime_pins() -> dict[str, Any]:
    versions: dict[str, str | None] = {}
    for name in _RUNTIME_DISTRIBUTIONS:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "distributions": versions,
        "diffusers_commit": DIFFUSERS_COMMIT,
        "diffusers_runtime_label": DIFFUSERS_RUNTIME_LABEL,
        "openai_sdk_revision": OPENAI_SDK_REVISION,
    }


class _HostCpu:
    """Whole-host CPU utilization between samples (Windows GetSystemTimes, Linux /proc)."""

    def __init__(self) -> None:
        self._last = _cpu_times()

    def sample(self) -> float | None:
        current = _cpu_times()
        last, self._last = self._last, current
        if current is None or last is None:
            return None
        return _cpu_percent(last, current)


def _cpu_percent(last: tuple[int, int], current: tuple[int, int]) -> float | None:
    """Busy share between two (idle, total) readings, or None for an inconsistent pair.

    The counters are not read atomically, so a short interval can show idle time moving
    backwards or ahead of total time; such a pair is discarded rather than reported.
    """

    idle, total = current[0] - last[0], current[1] - last[1]
    if total <= 0 or not 0 <= idle <= total:
        return None
    return round(100.0 * (1.0 - idle / total), 2)


def _cpu_times() -> tuple[int, int] | None:
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        idle, kernel, user = (ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong())
        if not kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        # Kernel time includes idle time on Windows.
        return idle.value, kernel.value + user.value
    try:
        fields = Path("/proc/stat").read_text(encoding="ascii").splitlines()[0].split()[1:]
        values = [int(value) for value in fields]
    except (OSError, ValueError, IndexError):
        return None
    return values[3] + (values[4] if len(values) > 4 else 0), sum(values)


class _Sampler:
    """Background GPU, owned-tree RSS and host CPU sampling for the whole run."""

    def __init__(
        self,
        gpu_ids: tuple[int, ...],
        owned_ids: Callable[[], tuple[int, ...]],
        interval_seconds: float,
    ) -> None:
        self._gpu_ids = gpu_ids
        self._owned_ids = owned_ids
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._cpu = _HostCpu()
        self.gpu_peak_mib: dict[int, int] = {}
        self.rss_peak_bytes = 0
        self.cpu_percent: list[float] = []
        self.samples = 0
        self.errors = 0
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=max(10.0, 4 * self._interval))

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.sample_once()
            except Exception:
                self.errors += 1

    def sample_once(self) -> None:
        for item in _gpu_memory_snapshot(self._gpu_ids):
            index = int(item["index"])  # type: ignore[call-overload]
            used = int(item["memory_used_mib"])  # type: ignore[call-overload]
            self.gpu_peak_mib[index] = max(self.gpu_peak_mib.get(index, 0), used)
        rss = _process_tree_rss_bytes(self._owned_ids())
        if rss is not None:
            self.rss_peak_bytes = max(self.rss_peak_bytes, rss)
        cpu = self._cpu.sample()
        if cpu is not None and len(self.cpu_percent) < MAX_CPU_SAMPLES:
            self.cpu_percent.append(cpu)
        self.samples += 1

    def cpu_summary(self) -> dict[str, Any]:
        values = self.cpu_percent
        return {
            "samples": len(values),
            "mean_percent": round(sum(values) / len(values), 2) if values else None,
            "max_percent": max(values, default=None),
            "note": "whole-host utilization; another agent's CPU test run may have shared the host",
        }


def _gpu_boards(gpu_ids: tuple[int, ...]) -> list[dict[str, Any]]:
    boards = _gpu_memory_snapshot(gpu_ids)
    if len(boards) != len(gpu_ids):
        raise ImagesEditQualificationError("GPU sample is unavailable")
    return boards


def _gpu_returned(
    baseline: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]
) -> bool:
    before = {item["index"]: item for item in baseline}
    current = {item["index"]: item for item in after}
    return before.keys() == current.keys() and all(
        current[index]["name"] == item["name"]
        and current[index]["driver_version"] == item["driver_version"]
        and current[index]["memory_used_mib"]
        <= item["memory_used_mib"] + _VRAM_RETURN_TOLERANCE_MIB
        for index, item in before.items()
    )


def port_is_free(port: int, timeout_seconds: float) -> bool:
    """Return True only when a loopback TCP connection to ``port`` is actively refused.

    A timeout or any other error is an unknown state and counts as in use (fail closed).
    Windows reports a refused loopback connection only after about two seconds of SYN
    retries, so callers pass the teardown budget rather than a short poll interval.
    """

    return _probe_port(port, timeout_seconds) == "refused"


def _probe_port(port: int, timeout_seconds: float) -> str:
    """Classify one loopback connect as ``refused``, ``accepted`` or an error class name."""

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout_seconds):
            return "accepted"
    except ConnectionRefusedError:
        return "refused"
    except OSError as error:
        return type(error).__name__


def wait_for_port_release(
    port: int, timeout_seconds: float, poll_seconds: float
) -> tuple[bool, int, str]:
    """Poll until ``port`` is refused or the deadline passes; return (released, attempts, last).

    A terminated listener can keep accepting briefly while the OS runs down its handles,
    so one probe right after the process exits is not a verdict. Every attempt gets the
    whole remaining budget, because Windows reports a refusal only after its SYN retries.
    """

    deadline = time.monotonic() + timeout_seconds
    attempts = 0
    while True:
        attempts += 1
        remaining = deadline - time.monotonic()
        last = _probe_port(port, max(remaining, poll_seconds))
        if last == "refused":
            return True, attempts, last
        if time.monotonic() + poll_seconds >= deadline:
            return False, attempts, last
        time.sleep(poll_seconds)


def run_images_edit_qualification(
    resolved: ResolvedRuntimeSettings,
    plan: ImagesEditQualificationPlan,
    *,
    config_path: Path,
) -> dict[str, Any]:
    """Run the owned endpoint, publish the report and evidence, and return a summary."""

    if sys.platform != "win32":
        raise ImagesEditQualificationError(
            "live Images Edit qualification needs Windows Job ownership of editor-serve"
        )
    if plan.binding.runtime_revision != f"diffusers:{DIFFUSERS_COMMIT}":
        raise ImagesEditQualificationError("binding runtime revision is not the pinned Diffusers")
    if not port_is_free(plan.port, plan.teardown_timeout_seconds):
        raise ImagesEditQualificationError("the listener port is already in use")
    paths = resolved.project_paths
    try:
        config_file = paths.resolve(
            config_path, approved_directories={"configs"}, require_exists=True
        )
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError("profile path is outside configs/") from error
    local = plan.local
    process_config = _process_config(
        paths.root,
        _backend_config(paths.root, _verify_configured_snapshot(paths, local), local),
        local,
    )
    started_utc = datetime.now(UTC).isoformat()
    started = time.monotonic()
    baseline = _gpu_boards(plan.gpu_ids)
    plan.output_directory.mkdir(parents=False, exist_ok=False)
    output = plan.output_directory
    job: WindowsJob | None = None
    process: WindowsOwnedProcess | None = None
    sampler: _Sampler | None = None
    log = None
    exercise: ExerciseResult | None = None
    failure: BaseException | None = None
    reaped = tree_reaped = endpoint_gone = False
    try:
        job = WindowsJob()
        log = (output / SERVER_LOG_NAME).open("xb")
        argv = [
            str(project_editor_python(paths.root)),
            "-m",
            "image_correction",
            "editor-serve",
            "--project-root",
            str(paths.root),
            "--config",
            str(config_file),
            "--service-id",
            plan.service_id,
        ]
        process = job.spawn_project_python(
            project_root=paths.root,
            argv=argv,
            cwd=paths.root,
            env=project_editor_environment(process_config),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=log,
            creationflags=_creation_flags(),
            cleanup_timeout_seconds=plan.teardown_timeout_seconds,
        )
        owned_job = job
        sampler = _Sampler(plan.gpu_ids, lambda: owned_job.process_ids(), plan.probe.poll_seconds)
        sampler.start()
        owned_process = process

        def check_alive() -> None:
            if owned_process.poll() is not None:
                raise ImagesEditQualificationError("the owned editor-serve exited")

        def fetch() -> dict[str, Any]:
            check_alive()
            return fetch_service_info(plan.service_base_url, plan.teardown_timeout_seconds)

        deadline = time.monotonic() + plan.readiness_timeout_seconds
        while True:
            check_alive()
            try:
                fetch()
                break
            except (httpx.HTTPError, ValueError) as error:
                if time.monotonic() >= deadline:
                    raise ImagesEditQualificationError("editor-serve readiness expired") from error
                time.sleep(plan.probe.poll_seconds)
        exercise = exercise_images_edit_endpoint(
            plan.probe, output, fetch=fetch, check_alive=check_alive
        )
        after = exercise.service_info_after
        scheduler = after["concurrency"]
        strict = [
            name
            for name, passed in (
                ("admitted", scheduler["admitted"] == exercise.completed_requests),
                ("completed", scheduler["completed"] == exercise.completed_requests),
                ("rejected", scheduler["rejected"] == 0),
                ("worker_count", scheduler["worker_count"] == 0),
                ("model_resident", after["model_resident"] is False),
                ("cleanup_verified", after["lifecycle"]["cleanup_verified"] is True),
            )
            if not passed
        ]
        if strict:
            raise ImagesEditQualificationError("final idle check failed: " + ", ".join(strict))
        capabilities = EditorCapabilities.model_validate(
            exercise.service_info_before["capabilities"]
        )
        verify_runtime_identity(plan.binding, capabilities)
        # Dry-derive the evidence so a non-qualifying exercise fails before any report.
        build_capability_evidence(plan.binding, capabilities, exercise, report_sha256="0" * 64)
    except BaseException as error:
        failure = error
    finally:
        if sampler is not None:
            sampler.stop()
        if process is not None and job is not None:
            try:
                _stop_owned(process, job, plan.teardown_timeout_seconds)
                reaped = process.poll() is not None
                tree_reaped = reaped and all(
                    _process_rss_bytes(pid) is None for pid in job.process_ids()
                )
            except BaseException as error:
                failure = failure or error
            finally:
                try:
                    process.close()
                except BaseException as error:
                    failure = failure or error
        if job is not None:
            try:
                job.close()
            except BaseException as error:
                failure = failure or error
        if log is not None:
            log.close()
    endpoint_gone, endpoint_attempts, endpoint_last = wait_for_port_release(
        plan.port, plan.teardown_timeout_seconds, plan.probe.poll_seconds
    )
    after_gpu = _gpu_boards(plan.gpu_ids)
    return_deadline = time.monotonic() + plan.teardown_timeout_seconds
    while not _gpu_returned(baseline, after_gpu) and time.monotonic() < return_deadline:
        time.sleep(plan.probe.poll_seconds)
        after_gpu = _gpu_boards(plan.gpu_ids)
    returned = _gpu_returned(baseline, after_gpu)
    if (
        failure is not None
        or not (reaped and tree_reaped and endpoint_gone and returned)
        or (exercise is None)
    ):
        _write_new(
            output / FAILURE_NAME,
            _json_bytes(
                {
                    "schema_version": REPORT_SCHEMA_VERSION,
                    "passed": False,
                    "error_type": type(failure).__name__ if failure is not None else "teardown",
                    # Only this module's fixed messages are kept; other text may carry detail.
                    "error_reason": (
                        str(failure)[:200]
                        if isinstance(failure, ImagesEditQualificationError)
                        else None
                    ),
                    "process_reaped": reaped,
                    "process_tree_reaped": tree_reaped,
                    "endpoint_gone": endpoint_gone,
                    "endpoint_probe_attempts": endpoint_attempts,
                    "endpoint_last_probe": endpoint_last,
                    "resource_returned": returned,
                    "completed_cases": []
                    if exercise is None
                    else [c["case"] for c in exercise.cases],
                    # Measured rounds are kept so a non-batching run still sizes the window.
                    "rounds": []
                    if exercise is None
                    else [asdict(item) for item in exercise.rounds],
                    "arrival_gaps": None
                    if exercise is None or local.batch_window_milliseconds is None
                    else arrival_gap_summary(exercise.rounds, local.batch_window_milliseconds),
                    "host_cpu": None if sampler is None else sampler.cpu_summary(),
                }
            ),
        )
        raise ImagesEditQualificationError("Images Edit qualification failed") from failure
    assert sampler is not None
    assert local.batch_window_milliseconds is not None
    before_info = exercise.service_info_before
    capabilities = EditorCapabilities.model_validate(before_info["capabilities"])
    gap_summary = arrival_gap_summary(exercise.rounds, local.batch_window_milliseconds)
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "evidence_type": "http_gpu_live",
        "test": "managed_images_edit_endpoint",
        "passed": True,
        "cloud_called": False,
        "credential_loaded": False,
        "route_id": plan.route_id,
        "binding": plan.binding.model_dump(mode="json"),
        "listener": local.model_dump(mode="json"),
        "service_id": plan.service_id,
        "service_base_url": plan.service_base_url,
        "served": {
            "capabilities": before_info["capabilities"],
            "capacity": before_info["capacity"],
            "images_edit": before_info["images_edit"],
            "gpu_lease": before_info.get("gpu_lease"),
        },
        "scheduler_after": exercise.service_info_after["concurrency"],
        "lifecycle_after": exercise.service_info_after["lifecycle"],
        "profile": {
            "config_file": config_file.relative_to(paths.root).as_posix(),
            "config_file_sha256": hashlib.sha256(config_file.read_bytes()).hexdigest(),
            "runtime_settings_sha256": runtime_settings_sha256(resolved),
        },
        "runtime": runtime_pins(),
        "implementation_sha256": implementation_sha256(),
        "implementation_files": implementation_files_sha256(),
        "source": {
            "path": plan.source_path.relative_to(paths.root).as_posix(),
            "sha256": plan.source_sha256,
            "width": plan.probe.width,
            "height": plan.probe.height,
            "byte_count": len(plan.probe.source),
        },
        "prompt_sha256": hashlib.sha256(plan.probe.prompt.encode("utf-8")).hexdigest(),
        "seed": plan.probe.seed,
        "strength": plan.probe.strength,
        "partial_box": list(partial_box(plan.probe.width, plan.probe.height)),
        "cases": exercise.cases,
        "rounds": [asdict(item) for item in exercise.rounds],
        "arrival_gaps": gap_summary,
        "gpu": {
            "baseline": baseline,
            "peak_used_mib": {str(k): v for k, v in sorted(sampler.gpu_peak_mib.items())},
            "after": after_gpu,
            "samples": sampler.samples,
            "sample_errors": sampler.errors,
        },
        "process_tree_peak_rss_bytes": sampler.rss_peak_bytes,
        "host_cpu": sampler.cpu_summary(),
        "teardown": {
            "process_reaped": reaped,
            "process_tree_reaped": tree_reaped,
            "endpoint_gone": endpoint_gone,
            "endpoint_probe_attempts": endpoint_attempts,
            "endpoint_last_probe": endpoint_last,
            "resource_returned": returned,
        },
        "started_utc": started_utc,
        "finished_utc": datetime.now(UTC).isoformat(),
        "wall_seconds": round(time.monotonic() - started, 3),
    }
    encoded = _json_bytes(report)
    if len(encoded) > MAX_REPORT_BYTES:
        raise ImagesEditQualificationError("report exceeds its protocol bound")
    report_sha256 = _write_new(output / REPORT_NAME, encoded)
    evidence = build_capability_evidence(
        plan.binding, capabilities, exercise, report_sha256=report_sha256
    )
    evidence_sha256 = _write_new(
        output / EVIDENCE_NAME, _json_bytes(evidence.model_dump(mode="json"))
    )
    return {
        "status": "passed",
        "report": (output / REPORT_NAME).relative_to(paths.root).as_posix(),
        "report_sha256": report_sha256,
        "evidence": (output / EVIDENCE_NAME).relative_to(paths.root).as_posix(),
        "evidence_sha256": evidence_sha256,
        "arrival_gaps": gap_summary,
    }


def _stop_owned(process: WindowsOwnedProcess, job: WindowsJob, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    job.terminate()
    try:
        process.wait(timeout=max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        job.terminate()
        process.wait(timeout=max(0.0, deadline - time.monotonic()))


def _json_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False).encode("utf-8") + b"\n"


def main(argv: Sequence[str] | None = None) -> int:
    from .config import load_runtime_settings

    parser = argparse.ArgumentParser(
        prog="python -m image_correction.images_edit_qualification",
        description="Live qualification of a managed editor-serve Images Edit endpoint.",
    )
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--route-id", required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--strength", type=float, default=None)
    parser.add_argument("--concurrent-rounds", type=int, required=True)
    parser.add_argument("--poll-milliseconds", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        plan = plan_images_edit_qualification(
            resolved,
            route_id=args.route_id,
            source_path=args.source,
            source_sha256=args.source_sha256,
            output_directory=args.output_dir,
            prompt=args.prompt,
            seed=args.seed,
            strength=args.strength,
            concurrent_rounds=args.concurrent_rounds,
            poll_milliseconds=args.poll_milliseconds,
        )
        summary = run_images_edit_qualification(resolved, plan, config_path=args.config)
    except ImagesEditQualificationError as error:
        print(json.dumps({"status": "failed", "reason": str(error)[:200]}))
        return 2
    except Exception as error:
        # Setup failures (profile, artifact or process ownership) keep only their type.
        print(json.dumps({"status": "failed", "reason": type(error).__name__}))
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
