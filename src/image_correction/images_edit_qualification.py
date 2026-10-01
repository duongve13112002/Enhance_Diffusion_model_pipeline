"""Live qualification of one managed ``editor-serve`` OpenAI Images Edit endpoint.

R2 WP12-B1, extended to the WeeLLM FLUX.2 Klein and Qwen-Image-2.1 listeners in WP12-B2
and to the reference pixel cap and prompt projections in WP12-B2b. A correction
``openai_images_edit`` route that targets a managed, loopback ``editor-serve`` binds
``openai_images_edit_probe_v4`` capability evidence for SDXL/Qwen or v5 for FLUX. This driver
produces it only from observed behavior:

* it starts the real configured ``editor-serve`` as an owned child (a Windows Job holds the
  whole process tree, as in the FLUX HTTP harness), after checking that the listener port
  is free and, for a WeeLLM listener, that its base report is current; a ``service-info``
  reading that names a serving process outside the job fails the run;
* it calls ``POST /v1/images/edits`` through the pinned OpenAI SDK with the same request
  shape and extension-field projection as the correction adapter, uploading the source and
  every ordered reference as image bytes;
* it sends each operator reference as the correction pipeline would: under the binding's
  ``reference_max_pixels`` a larger reference is downscaled first, and any reference whose
  sides are not size multiples is resized to them (``reference_downscale``, decision 55
  and WP12-B2e); the report records its original and sent size and digest;
* the reference edit's prompt is the binding's projection (``flux_reference_compact_v1`` or
  ``edit_instruction_v06``) of a test-owned request built from the operator prompt and the
  ordered references, so the evidence names the projection it exercised (decision 54);
* it exercises the refusals (wrong model, a size other than the source's, one reference
  more than the listener serves, and either the empty-mask and mask-geometry refusals of a
  native-mask route or the mask refusal of an instruction-only route), the edits (full and
  partial native-mask edits, or one instruction edit), one edit that carries the binding's
  full reference count, every listener extension field with a non-default value, and
  rounds of concurrent requests whose service admission times give the P2-A arrival gaps;
  every partial-mask candidate, including each round candidate, must stay local to its
  mask, and every instruction-only candidate must visibly differ from the source;
* after each settled edit and round it records the served worker's startup and inference
  seconds and the GPU peak sampled while that case ran (QA P3-2);
* it waits for the served scheduler to drain and release the model, stops the tree,
  confirms the endpoint is gone and the GPU returned to its baseline, and only then writes
  the full report and the evidence that binds the report's SHA-256.

The capacity-one listener of decision 56 is qualified through the same runner by
``images_edit_capacity_one_qualification`` (``ServedQualificationMode``).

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
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageChops, ImageStat

from .config import (
    FLUX_IMAGES_MODEL_VARIANTS,
    OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY,
    WEELLM_EDITOR_BACKENDS,
    WEELLM_REVISION,
    WEELLM_RUNTIME_LABEL_PREFIX,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    loopback_test_security_identity,
    resolve_runtime_settings,
    validate_weellm_runtime_label,
)
from .contracts import ImageSize
from .edit_compiler import compile_edit_instruction
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from .editor_process import (
    EditorProcessConfig,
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
from .flux2_editor import (
    _EXPECTED_WEELLM_VERSION,
    FLUX2_RUNTIME_REVISION,
    _verify_weellm_provenance,
)
from .flux2_private_http import service_settle_failures
from .flux_reference_prompt import (
    FLUX_REFERENCE_PROMPT_PROJECTION,
    compile_flux_reference_instruction,
)
from .image_headers import read_encoded_image_header
from .images_edit_served_evidence import (
    MAX_REPORT_BYTES,
    MICRO_BATCH_IMPLEMENTATION_FILES,
    MICRO_BATCH_REPORT_SCHEMA_VERSION,
    MICRO_BATCH_REPORT_TEST,
    REPORT_NAME,
    served_runtime_identity,
)
from .images_edit_served_evidence import (
    implementation_files_sha256 as _files_sha256,
)
from .images_edit_served_evidence import (
    implementation_sha256 as _combined_sha256,
)
from .local_editor import LocalEditorError
from .openai_images_editor import (
    OPENAI_IMAGES_EDIT_EVIDENCE_REVISION,
    OPENAI_SDK_REVISION,
    ExtensionField,
    ManagedListenerBudget,
    OpenAIImagesEditCapabilityEvidence,
    _extension_body,
    managed_listener_budget,
)
from .openai_transport_safety import reject_ambient_openai_configuration
from .qwen_client import validate_base_url
from .qwen_smoke import _gpu_memory_snapshot, _process_rss_bytes
from .r1_cli_manifests import runtime_settings_sha256
from .reference_downscale import (
    ReferenceGeometryMismatchError,
    downscale_reference_png,
    planned_reference_size,
    require_uniform_reference_sizes,
)
from .references import ReferenceRole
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

EVIDENCE_NAME = "images-edit-capability.json"
FAILURE_NAME = "images-edit-failure.json"
SERVER_LOG_NAME = "editor-serve.log"
# The report identity and hash scope live in ``images_edit_served_evidence``, which
# composition re-checks without importing this driver (R2 WP12-B2d).
REPORT_SCHEMA_VERSION = MICRO_BATCH_REPORT_SCHEMA_VERSION
REPORT_TEST = MICRO_BATCH_REPORT_TEST
IMPLEMENTATION_FILES = MICRO_BATCH_IMPLEMENTATION_FILES
# Protocol-bound parser limit of this driver's service-info reads.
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
# Test-fixture geometry of the generated references of the overflow refusal probe. The
# endpoint refuses that request at the extra image part's header, so the references are
# kept tiny: the refused tail of the body stays small enough that the loopback server
# reads it before it closes the connection, and the client receives the 400 response.
OVERFLOW_REFERENCE_SIDE = 16
# Test-fixture geometry of the capped listener's geometry refusal probe (R2 WP12-B2d): two
# uniform references of one and two size multiples in height, both far under the cap.
GEOMETRY_PROBE_MULTIPLES = ((1, 1), (1, 2))
# Test-fixture geometry of the capped listener's size-multiple refusal probe (R2 WP12-B2e):
# one uniform square reference this many pixels narrower than one size multiple, so
# neither side is a multiple and its area stays under the smallest valid cap (the
# multiple squared); the cap check, which runs first, therefore never answers it.
NON_MULTIPLE_PROBE_SHORTFALL_PIXELS = 1
# Protocol-bound: the capped FLUX.2 Klein listener refuses these before admission with 422.
_REFERENCE_REFUSAL_STATUS = 422
# Test-only probe content (WP12-B2d QA P3-7): the uniform probe references carry geometry
# only; every probe that uses them is refused, or checked, before any pixel matters.
# Mid-grey is neither the black nor the white of a mask.
_UNIFORM_PROBE_FILL = (128, 128, 128)
_EXTENSION_FIELDS: tuple[ExtensionField, ...] = ("seed", "strength")
# Test-owned identifiers and cues of the reference case's structured request. Only its
# projected text is sent, as the ``prompt`` field; none of these is a wire field.
_REFERENCE_CASE = "images-edit-reference-case"
_REFERENCE_CASE_ALLOWED = ("color", "lighting", "material")
_REFERENCE_CASE_FORBIDDEN = ("identity", "new objects", "source layout")
_REFERENCE_CASE_KEEP = "Keep every part of the source outside the edited area unchanged."
_V06_PROJECTION = "edit_instruction_v06"
# Served ``capabilities.backend_id`` of each listener backend (protocol-bound names).
_SERVED_BACKEND_IDS = {
    "sdxl_inpainting": "sdxl_inpaint",
    "flux2_klein_native_mask": "flux2_klein_native_mask",
    "qwen_image_2_1": "qwen_image_2_1",
}
_WEELLM_DISTRIBUTION = "weellm"


class ImagesEditQualificationError(RuntimeError):
    """The served endpoint lacks a complete, passing live qualification."""


@dataclass(frozen=True, slots=True)
class EndpointProbe:
    """Everything the endpoint exercise needs; built and validated by the plan.

    ``references`` are the ordered reference PNGs as sent, after the binding's downscale
    (as many as the binding advertises); ``served_reference_limit`` is what the listener
    serves, so the overflow probe sends one more than that.
    """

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
    references: tuple[bytes, ...] = ()
    served_reference_limit: int = 0
    # The binding's projection of the reference edit's prompt; None without references.
    reference_prompt_projection: str | None = None
    # A capped FLUX reference listener's per-reference cap and size multiple (decision
    # 59); None for any other listener. With them the exercise proves the listener's live
    # ``reference_too_large`` and ``reference_geometry_mismatch`` refusals (WP12-B2d)
    # and its ``reference_size_not_multiple`` refusal (WP12-B2e).
    listener_reference_cap: int | None = None
    listener_size_multiple: int | None = None

    @property
    def native_mask(self) -> bool:
        return self.mask_encoding != "none"


@dataclass(frozen=True, slots=True)
class ReferenceInput:
    """One validated operator reference: its file and geometry, and what is sent.

    Under the binding's ``reference_max_pixels`` a reference is sent as the correction
    pipeline's resize (within the cap and a size multiple on both sides); otherwise
    the sent values equal the original ones.
    """

    path: Path
    sha256: str
    width: int
    height: int
    byte_count: int
    sent_sha256: str
    sent_width: int
    sent_height: int
    sent_byte_count: int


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
    references: tuple[ReferenceInput, ...] = ()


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
    # Per caller, the candidate's difference from the source (R2 WP12-B2 round check).
    candidate_metrics: tuple[dict[str, float], ...] = ()
    # The served worker's startup and inference seconds of the round (QA P3-2).
    worker_timings: tuple[dict[str, Any], ...] = ()


@dataclass(slots=True)
class ExerciseResult:
    """Observed endpoint behavior of one exercise."""

    cases: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[RoundObservation] = field(default_factory=list)
    extension_fields_tested: set[str] = field(default_factory=set)
    completed_requests: int = 0
    # The most references one completed edit carried.
    observed_reference_images: int = 0
    service_info_before: dict[str, Any] = field(default_factory=dict)
    service_info_after: dict[str, Any] = field(default_factory=dict)
    # Capacity one: a concurrent second request was refused with 429 ``overloaded``.
    capacity_rejection_observed: bool = False
    # Projection, digest and length of the reference edit's prompt; None without one.
    reference_prompt: dict[str, Any] | None = None

    @property
    def reference_prompt_projection(self) -> str | None:
        return None if self.reference_prompt is None else self.reference_prompt["projection"]


@dataclass(slots=True)
class CaseTimings:
    """Serving-side timings of what completed since the previous service-info reading.

    Each served batch runs in a fresh worker generation (load on demand, unload when
    idle), so a worker's ``last_*_seconds`` belong to its newest generation. When a
    reading shows more than one new generation, only the last one's timings remain, and
    ``generations_started`` says so.
    """

    generations: dict[int, int] = field(default_factory=dict)
    batches: set[tuple[str, ...]] = field(default_factory=set)

    def observe(self, info: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
        batches: list[dict[str, Any]] = []
        for batch in info.get("recent_batches", ()):
            ids = tuple(batch["request_ids"])
            if ids in self.batches:
                continue
            self.batches.add(ids)
            started = float(batch["started_monotonic"])
            batches.append(
                {
                    "size": len(ids),
                    "outcome": batch.get("outcome"),
                    "batch_seconds": round(float(batch["ended_monotonic"]) - started, 3),
                    "admission_to_start_seconds": [
                        round(started - float(value), 3)
                        for value in batch.get("admitted_monotonic", ())
                    ],
                }
            )
        workers: list[dict[str, Any]] = []
        lifecycle = info.get("lifecycle")
        for item in lifecycle.get("workers", ()) if isinstance(lifecycle, Mapping) else ():
            slot, generation = item.get("slot"), item.get("generation")
            if type(slot) is not int or type(generation) is not int:
                raise ImagesEditQualificationError("service-info worker timing is invalid")
            previous = self.generations.get(slot, 0)
            if generation == previous:
                continue
            self.generations[slot] = generation
            workers.append(
                {
                    "slot": slot,
                    "generation": generation,
                    "generations_started": generation - previous,
                    "startup_seconds": _seconds(item.get("last_startup_seconds")),
                    "inference_seconds": _seconds(item.get("last_inference_seconds")),
                }
            )
        return {"batches": batches, "worker_timings": workers}


def _seconds(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ImagesEditQualificationError("service-info worker timing is invalid")
    return round(float(value), 3)


def implementation_files_sha256(files: Sequence[str] = IMPLEMENTATION_FILES) -> dict[str, str]:
    """Return each driver-scope file's SHA-256 (the report binds the exact code)."""

    return _files_sha256(files)


def implementation_sha256(files: Sequence[str] = IMPLEMENTATION_FILES) -> str:
    """Bind the served endpoint, its scheduler and the driver, not mutable Git state."""

    return _combined_sha256(files)


def served_reference_limit(local: LocalEditorSettings) -> int:
    """Return how many references the listener's endpoint accepts after the source."""

    return local.reference_hard_limit if local.reference_evaluation_enabled else 0


def select_served_binding(
    settings: RuntimeSettings, route_id: str
) -> tuple[OpenAIImagesEditorSettings, LocalEditorSettings]:
    """Return the route's Images Edit binding and the one managed listener it targets.

    Only a self-hosted, keyless, plaintext loopback binding with a PNG source-size canvas
    is in scope: the driver owns that listener and speaks to it without credentials. A
    WeeLLM listener must be a named ``local_services`` route, as ``editor-serve`` needs.
    """

    if settings.loopback_test_security is not None:
        raise ImagesEditQualificationError(
            "the anonymous Images Edit qualification runner cannot use loopback test security"
        )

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
        binding.output_format != "png"
        or binding.fixed_output_width is not None
        or binding.fixed_output_height is not None
    ):
        # A managed editor-serve answers only on the source canvas, as a PNG.
        raise ImagesEditQualificationError(
            "the binding needs a canvas or output format a managed listener does not serve"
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
    if binding.max_reference_images > served_reference_limit(local):
        raise ImagesEditQualificationError("binding references exceed the managed listener")
    if local.device != "cuda" or not local.gpu_ids:
        raise ImagesEditQualificationError("managed listener has no configured CUDA GPU")
    if local.backend not in _SERVED_BACKEND_IDS:
        raise ImagesEditQualificationError("managed listener backend is not qualified here")
    if local.backend in WEELLM_EDITOR_BACKENDS and local not in editor.local_services.values():
        raise ImagesEditQualificationError("a WeeLLM listener must be a named editor route")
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
    references: Sequence[tuple[Path, str]] = (),
    listener_mode: str = "micro_batch",
) -> ImagesEditQualificationPlan:
    """Validate every operator input and profile setting before any process starts.

    ``references`` are the ordered ``(path, sha256)`` reference PNGs under ``runs/``; the
    reference edit sends exactly the binding's ``max_reference_images``, each downscaled
    first when the binding sets ``reference_max_pixels``. ``listener_mode`` is the
    listener ``concurrency_mode`` the calling qualification exercises.
    """

    binding, local = select_served_binding(resolved.settings, route_id)
    assert local.service is not None and local.images_edit is not None
    if local.concurrency_mode != listener_mode:
        raise ImagesEditQualificationError(
            "listener concurrency mode is not the one this qualification exercises"
        )
    projection = binding.prompt_projection if binding.max_reference_images else None
    if projection not in {None, FLUX_REFERENCE_PROMPT_PROJECTION, _V06_PROJECTION}:
        raise ImagesEditQualificationError("the binding's reference projection is not exercised")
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
    if len(references) != binding.max_reference_images:
        raise ImagesEditQualificationError(
            "reference count must equal the binding's max_reference_images"
        )
    try:
        output = paths.resolve(output_directory, approved_directories={"runs"})
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError("source or output path is outside runs/") from error
    if output.exists() or not output.parent.is_dir():
        raise ImagesEditQualificationError("output directory must be new, under an existing parent")
    byte_limit = min(binding.max_input_image_bytes, local.max_image_bytes)
    source_file, source = _read_run_input(
        resolved, source_path, source_sha256, byte_limit, label="source image"
    )
    width, height = validate_source_geometry(source, binding=binding, local=local)
    reference_inputs: list[ReferenceInput] = []
    reference_bytes: list[bytes] = []
    for reference_path, reference_sha256 in references:
        reference_file, data = _read_run_input(
            resolved, reference_path, reference_sha256, byte_limit, label="reference image"
        )
        try:
            header = read_encoded_image_header(data, max_image_pixels=local.max_image_pixels)
        except ValueError as error:
            raise ImagesEditQualificationError("reference image cannot be read") from error
        if header.media_type != "image/png":
            raise ImagesEditQualificationError("reference image must be a PNG")
        sent, sent_width, sent_height = _sent_reference(binding, data, header.width, header.height)
        if len(sent) > byte_limit:
            raise ImagesEditQualificationError("sent reference exceeds the byte bound")
        reference_inputs.append(
            ReferenceInput(
                path=reference_file,
                sha256=reference_sha256.lower(),
                width=header.width,
                height=header.height,
                byte_count=len(data),
                sent_sha256=hashlib.sha256(sent).hexdigest(),
                sent_width=sent_width,
                sent_height=sent_height,
                sent_byte_count=len(sent),
            )
        )
        reference_bytes.append(sent)
    if binding.reference_max_pixels is not None:
        # R2 WP12-B2d: a capped FLUX route sends only references that all share the first
        # one's size, as correction does; the pinned pipeline would crop any other.
        try:
            require_uniform_reference_sizes(
                [(item.sent_width, item.sent_height) for item in reference_inputs]
            )
        except ReferenceGeometryMismatchError as error:
            raise ImagesEditQualificationError(
                "sent references do not share the first reference's size "
                "(reference_geometry_mismatch)"
            ) from error
    if reference_inputs and (
        sum(item.sent_width * item.sent_height for item in reference_inputs)
        > local.max_total_reference_pixels
    ):
        raise ImagesEditQualificationError("references exceed the listener's reference pixels")
    capped_listener = (
        served_reference_limit(local) >= 1 and local.max_pixels_per_reference is not None
    )
    if capped_listener:
        assert local.max_pixels_per_reference is not None
        if local.source_size_multiple is None or local.source_size_multiple < 2:
            # The size-multiple refusal probe needs a multiple that some side can miss.
            raise ImagesEditQualificationError("capped listener has no usable size multiple")
        if local.max_pixels_per_reference < 2 * local.source_size_multiple**2:
            raise ImagesEditQualificationError(
                "capped listener cannot fit the reference geometry-mismatch probe"
            )
        side = reference_cap_probe_side(local.max_pixels_per_reference, local.source_size_multiple)
        if side * side > local.max_image_pixels or served_reference_limit(local) < len(
            GEOMETRY_PROBE_MULTIPLES
        ):
            raise ImagesEditQualificationError(
                "the listener's reference refusal probes exceed another listener bound"
            )
    if len(source) + sum(len(item) for item in reference_bytes) > binding.max_total_input_bytes:
        raise ImagesEditQualificationError("source and references exceed the binding's bytes")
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
        references=tuple(reference_bytes),
        served_reference_limit=served_reference_limit(local),
        reference_prompt_projection=projection,
        listener_reference_cap=local.max_pixels_per_reference if capped_listener else None,
        listener_size_multiple=local.source_size_multiple if capped_listener else None,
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
        references=tuple(reference_inputs),
    )


def _read_run_input(
    resolved: ResolvedRuntimeSettings,
    path: Path,
    sha256: str,
    byte_limit: int,
    *,
    label: str,
) -> tuple[Path, bytes]:
    """Read one hash-bound operator input under ``runs/`` within ``byte_limit``."""

    if not isinstance(sha256, str) or len(sha256) != 64:
        raise ImagesEditQualificationError(f"{label} SHA-256 is invalid")
    paths = resolved.project_paths
    try:
        resolved_path = paths.resolve(path, approved_directories={"runs"}, require_exists=True)
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError("source or output path is outside runs/") from error
    try:
        data = read_bounded_project_file(
            resolved_path,
            max_bytes=byte_limit,
            project_root=paths.root,
            expected_sha256=sha256.lower(),
        )
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError(f"{label} is invalid or its hash differs") from error
    return resolved_path, data


def _sent_reference(
    binding: OpenAIImagesEditorSettings, data: bytes, width: int, height: int
) -> tuple[bytes, int, int]:
    """Return one reference as the correction pipeline sends it under the binding's cap.

    The cap, size multiple and decode bound are the ones ``openai_images_correction_route``
    gives ``reference_downscale``; only a reference that fits and whose sides are already
    size multiples is sent unchanged (WP12-B2e).
    """

    cap = binding.reference_max_pixels
    ceiling = binding.max_raw_reference_pixels
    if cap is None or ceiling is None:
        return data, width, height
    if width * height > ceiling:
        # Decision 63: correction refuses a reference above the raw ceiling at preflight.
        raise ImagesEditQualificationError("reference exceeds the binding's raw ceiling")
    try:
        target = planned_reference_size(
            width, height, cap, binding.source_size_multiple, binding.reference_max_aspect_error
        )
        if target == (width, height):
            return data, width, height
        sent = downscale_reference_png(data, target, max_decode_pixels=ceiling)
    except ValueError as error:
        raise ImagesEditQualificationError("reference cannot be brought under the cap") from error
    return sent, target[0], target[1]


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


def overflow_reference() -> bytes:
    """Return the small generated PNG the reference-overflow refusal sends."""

    return uniform_png(OVERFLOW_REFERENCE_SIDE, OVERFLOW_REFERENCE_SIDE)


def uniform_png(width: int, height: int) -> bytes:
    """Return a test-owned uniform PNG; it carries no content, only geometry."""

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), _UNIFORM_PROBE_FILL).save(buffer, format="PNG")
    return buffer.getvalue()


def reference_cap_probe_side(cap: int, size_multiple: int) -> int:
    """Return the smallest square side, a size multiple, whose area exceeds ``cap``.

    A listener that resized such a reference instead of refusing it would be caught; the
    FLUX HTTP harness sizes its own cap probe the same way (decision 59).
    """

    if type(cap) is not int or type(size_multiple) is not int or cap < 1 or size_multiple < 1:
        raise ImagesEditQualificationError("reference cap probe geometry is invalid")
    return (math.isqrt(cap) // size_multiple + 1) * size_multiple


def reference_refusal_probes(
    probe: EndpointProbe,
) -> tuple[tuple[str, tuple[tuple[int, int], ...]], ...]:
    """Return the capped listener's three reference refusal probes, or none.

    Each probe is its case name (also the expected code) and the sizes of the uniform
    references it sends: ``reference_too_large`` one reference just above the listener
    cap, ``reference_size_not_multiple`` one small reference whose sides are not size
    multiples (WP12-B2e), and ``reference_geometry_mismatch`` two small references of
    different sizes (WP12-B2d).
    """

    cap, multiple = probe.listener_reference_cap, probe.listener_size_multiple
    if cap is None or multiple is None:
        return ()
    if multiple < 2:
        raise ImagesEditQualificationError("a size multiple of one admits no non-multiple probe")
    side = reference_cap_probe_side(cap, multiple)
    odd = multiple - NON_MULTIPLE_PROBE_SHORTFALL_PIXELS
    return (
        ("reference_too_large", ((side, side),)),
        ("reference_size_not_multiple", ((odd, odd),)),
        (
            "reference_geometry_mismatch",
            tuple(
                (width * multiple, height * multiple) for width, height in GEOMETRY_PROBE_MULTIPLES
            ),
        ),
    )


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


def require_visible_edit(metrics: Mapping[str, float]) -> None:
    """Require an instruction-only candidate to differ from its source.

    A maskless route has no region to hold a candidate to, so the check is the base
    qualification's edit floor applied to the whole canvas.
    """

    if not metrics["overall_mae"] >= _EDIT_REGION_MIN_MAE:
        raise ImagesEditQualificationError("instruction edit did not change the source")


def candidate_metrics(
    probe: EndpointProbe, candidate: bytes, *, full_mask: bool = False
) -> dict[str, float]:
    """Measure one candidate as its route and mask call for, without applying a bound.

    An instruction-only candidate records only its whole-canvas difference.
    """

    width, height = probe.width, probe.height
    if not probe.native_mask:
        metrics = difference_metrics(probe.source, candidate, (0, 0, width, height))
        return {"overall_mae": metrics["overall_mae"]}
    box = (0, 0, width, height) if full_mask else partial_box(width, height)
    return difference_metrics(probe.source, candidate, box)


def require_candidate(
    probe: EndpointProbe, metrics: Mapping[str, float], *, full_mask: bool = False
) -> None:
    """Apply the check a candidate's route and mask call for; a full mask has no bound."""

    if not probe.native_mask:
        require_visible_edit(metrics)
    elif not full_mask:
        require_mask_locality(metrics)


def check_candidate(
    probe: EndpointProbe, candidate: bytes, *, full_mask: bool = False
) -> dict[str, float]:
    """Measure one candidate and apply the check its route and mask call for."""

    metrics = candidate_metrics(probe, candidate, full_mask=full_mask)
    require_candidate(probe, metrics, full_mask=full_mask)
    return metrics


def analyze_round(
    round_index: int,
    batches: Sequence[Mapping[str, Any]],
    *,
    expected_requests: int,
    client_elapsed_seconds: Sequence[float],
    candidate_metrics: Sequence[Mapping[str, float]] = (),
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
        candidate_metrics=tuple(dict(item) for item in candidate_metrics),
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


def require_owned_server(
    info: Mapping[str, Any], owned_ids: Sequence[int], *, required: bool
) -> None:
    """Refuse a ``service-info`` reading whose serving process is not an owned one.

    A WeeLLM listener reports ``server_pid``; the SDXL listener does not expose it, and
    its ownership rests on the free-port check and the owned job alone.
    """

    pid = info.get("server_pid")
    if pid is None:
        if required:
            raise ImagesEditQualificationError("served endpoint does not name its server process")
        return
    if type(pid) is not int or pid not in owned_ids:
        raise ImagesEditQualificationError("served endpoint is not the owned server")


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
    mask: bytes | None,
    model: str,
    extension: Mapping[str, int | float],
    references: Sequence[bytes] = (),
    size: str | None = None,
    prompt: str | None = None,
) -> tuple[int, str | None, bytes | None, float]:
    """One SDK call with the correction adapter's request shape; returns status and body.

    The source is the first ``image[]`` part and the references follow it in order, as
    image bytes. ``size`` defaults to the source size; the canvas refusal overrides it.
    ``prompt`` defaults to the operator prompt; the reference edit sends its projection.
    """

    import openai

    images = [("source.png", probe.source, "image/png")]
    images.extend(
        (f"reference-{index:03d}.png", data, "image/png") for index, data in enumerate(references)
    )
    kwargs: dict[str, Any] = {
        "image": images,
        "prompt": probe.prompt if prompt is None else prompt,
        "model": model,
        "n": 1,
        "output_format": "png",
        "response_format": "b64_json",
        "size": size if size is not None else f"{probe.width}x{probe.height}",
        "stream": False,
        "timeout": probe.request_timeout_seconds,
    }
    if mask is not None:
        kwargs["mask"] = ("mask.png", mask, "image/png")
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


CaseScope = Callable[[str], AbstractContextManager[None]]


def _no_case_scope(_label: str) -> AbstractContextManager[None]:
    return nullcontext()


def _image_payload(
    image_id: str, role: ImageRole, data: bytes, width: int, height: int
) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def reference_case_request(probe: EndpointProbe, capabilities: EditorCapabilities) -> EditRequest:
    """Build the test-owned request whose projection is the reference edit's prompt.

    It has the shape a reviewed correction plan hands the Images Edit client: the operator
    prompt as the one required outcome and change, one kept item, one visible region (the
    partial box of a native-mask route, else the whole canvas) and the probe's ordered
    references as illustrations. Only the projected text reaches the endpoint.
    """

    width, height = probe.width, probe.height
    requirement, keep, region, edit = (
        f"{_REFERENCE_CASE}-{name}" for name in ("requirement", "keep", "region", "edit")
    )
    source = _image_payload(
        f"{_REFERENCE_CASE}-source", ImageRole.SOURCE, probe.source, width, height
    )
    references = []
    for index, data in enumerate(probe.references):
        header = read_encoded_image_header(data, max_image_pixels=probe.max_image_pixels)
        references.append(
            EditorReferenceBinding(
                reference_id=f"{_REFERENCE_CASE}-reference-{index}",
                image=_image_payload(
                    f"{_REFERENCE_CASE}-reference-image-{index}",
                    ImageRole.REFERENCE,
                    data,
                    header.width,
                    header.height,
                ),
                role=ReferenceRole.ILLUSTRATION,
                role_description="An operator reference image that supplies appearance cues.",
                requirement_ids=(requirement,),
                edit_ids=(edit,),
                region_ids=(region,),
                allowed_transfers=_REFERENCE_CASE_ALLOWED,
                do_not_transfer=_REFERENCE_CASE_FORBIDDEN,
            )
        )
    native_mask = None
    if probe.native_mask:
        mask = wire_mask("binary", width, height, partial_box(width, height))
        native_mask = NativeMaskBinding(
            image=_image_payload(
                f"{_REFERENCE_CASE}-mask", ImageRole.NATIVE_MASK, mask, width, height
            ),
            region_ids=(region,),
            edit_ids=(edit,),
        )
    return EditRequest(
        schema_version="0.2",
        request_id=_REFERENCE_CASE,
        plan_id=f"{_REFERENCE_CASE}-plan",
        plan_sha256=hashlib.sha256(probe.prompt.encode("utf-8")).hexdigest(),
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id=requirement,
                text=probe.prompt,
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(preservation_id=keep, text=_REFERENCE_CASE_KEEP, mandatory=True),
        ),
        regions=(
            RegionBinding(
                region_id=region,
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=(requirement,),
                edit_ids=(edit,),
                source_sha256=source.descriptor.sha256,
                description="The area the operator prompt edits.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id=edit,
                requirement_ids=(requirement,),
                region_ids=(region,),
                preservation_ids=(keep,),
                change_instruction=probe.prompt,
                reference_ids=tuple(item.reference_id for item in references),
            ),
        ),
        references=tuple(references),
        selected_mask_transport=(
            MaskTransport.NATIVE_MASK if probe.native_mask else MaskTransport.NONE
        ),
        native_mask=native_mask,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=capabilities,
        seed=probe.seed,
    )


def reference_case_prompt(probe: EndpointProbe, capabilities: EditorCapabilities) -> str:
    """Project the reference case's request with the binding's prompt projection."""

    projection = probe.reference_prompt_projection
    if projection not in {FLUX_REFERENCE_PROMPT_PROJECTION, _V06_PROJECTION}:
        raise ImagesEditQualificationError("reference prompt projection is not exercised here")
    try:
        request = reference_case_request(probe, capabilities)
        if projection == FLUX_REFERENCE_PROMPT_PROJECTION:
            return compile_flux_reference_instruction(request)
        return compile_edit_instruction(request).text
    except ValueError as error:
        raise ImagesEditQualificationError("reference case request cannot be projected") from error


def require_fresh_service(probe: EndpointProbe, before: Mapping[str, Any]) -> None:
    """Refuse a service that already ran work or that serves another endpoint shape."""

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
    if advertised.get("max_reference_images") != probe.served_reference_limit:
        raise ImagesEditQualificationError("served reference limit differs from the plan")


def write_exercise_inputs(
    probe: EndpointProbe, output: Path
) -> tuple[dict[str, bytes], bytes | None]:
    """Write the source, the sent references and the wire masks; return the masks.

    The second value is the mask every edit and refusal carries: the partial mask of a
    native-mask route, or None for an instruction-only route.
    """

    width, height = probe.width, probe.height
    if probe.native_mask:
        masks = {
            "empty": wire_mask(probe.mask_encoding, width, height, None),
            "full": wire_mask(probe.mask_encoding, width, height, (0, 0, width, height)),
            "partial": wire_mask(probe.mask_encoding, width, height, partial_box(width, height)),
            "geometry": wire_mask(
                probe.mask_encoding,
                width // 2,
                height // 2,
                (0, 0, width // 2, height // 2),
            ),
        }
        edit_mask: bytes | None = masks["partial"]
    else:
        # One valid PNG mask part, only to prove an instruction-only route refuses it.
        masks = {"refused": wire_mask("openai_alpha", width, height, partial_box(width, height))}
        edit_mask = None
    for name, data in masks.items():
        _write_new(output / f"mask-{name}.png", data)
    _write_new(output / "source.png", probe.source)
    for index, data in enumerate(probe.references):
        _write_new(output / f"reference-{index}.png", data)
    return masks, edit_mask


def run_refusals(
    client: Any,
    probe: EndpointProbe,
    masks: Mapping[str, bytes],
    edit_mask: bytes | None,
    result: ExerciseResult,
    *,
    check_alive: Callable[[], None],
) -> None:
    """Send every refusal probe and require its fixed status and code and no candidate.

    The wire refusals answer HTTP 400. A capped FLUX reference listener also answers 422
    ``reference_too_large``, ``reference_size_not_multiple`` (R2 WP12-B2e) and
    ``reference_geometry_mismatch`` (R2 WP12-B2d); each of those cases records the
    reference sizes it sent.
    """

    width, height = probe.width, probe.height
    overflow = tuple(overflow_reference() for _ in range(probe.served_reference_limit + 1))
    refusals: list[tuple[str, dict[str, Any], int, str]] = [
        ("wrong_model", {"mask": edit_mask, "model": WRONG_MODEL}, 400, "model_mismatch"),
    ]
    if probe.native_mask:
        refusals += [
            ("empty_mask", {"mask": masks["empty"]}, 400, "mask_invalid"),
            ("mask_geometry", {"mask": masks["geometry"]}, 400, "mask_geometry_mismatch"),
        ]
    else:
        refusals.append(("mask_unsupported", {"mask": masks["refused"]}, 400, "mask_unsupported"))
    refusals += [
        (
            "size_mismatch",
            {"mask": edit_mask, "size": f"{width // 2}x{height // 2}"},
            400,
            "size_mismatch",
        ),
        (
            "reference_overflow",
            {"mask": edit_mask, "references": overflow},
            400,
            "reference_limit_exceeded",
        ),
    ]
    probe_sizes: dict[str, tuple[tuple[int, int], ...]] = {}
    for name, sizes in reference_refusal_probes(probe):
        probe_sizes[name] = sizes
        references = tuple(uniform_png(width, height) for width, height in sizes)
        refusals.append(
            (name, {"mask": edit_mask, "references": references}, _REFERENCE_REFUSAL_STATUS, name)
        )
    for name, call, expected_status, expected_code in refusals:
        check_alive()
        status, code, candidate, elapsed = _call_edit(
            client, probe, **{"model": probe.model, "extension": {"seed": probe.seed}, **call}
        )
        if status != expected_status or code != expected_code or candidate is not None:
            raise ImagesEditQualificationError(f"{name} was not refused as {expected_code}")
        case: dict[str, Any] = {
            "case": name,
            "status": status,
            "code": code,
            "elapsed_seconds": round(elapsed, 3),
        }
        if name in probe_sizes:
            case["reference_sizes"] = [list(size) for size in probe_sizes[name]]
            case["listener_reference_cap"] = probe.listener_reference_cap
        result.cases.append(case)


def record_edit_case(
    probe: EndpointProbe,
    output: Path,
    result: ExerciseResult,
    timings: CaseTimings,
    *,
    name: str,
    outcome: tuple[int, str | None, bytes | None, float],
    extension: Mapping[str, int | float],
    references: Sequence[bytes],
    fetch: Callable[[], dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, float]]:
    """Retain one completed edit, settle the scheduler and record the case with timings.

    The case and its measurements are recorded before the caller applies the candidate
    check, so a run that fails that check keeps them (QA P3-2).
    """

    status, code, candidate, elapsed = outcome
    if status != 200 or candidate is None:
        raise ImagesEditQualificationError(f"{name} edit failed with {status} {code}")
    digest = _write_new(output / f"candidate-{name}.png", candidate)
    metrics = candidate_metrics(probe, candidate, full_mask=name == "full")
    result.completed_requests += 1
    result.extension_fields_tested.update(extension)
    result.observed_reference_images = max(result.observed_reference_images, len(references))
    info = _settled(
        fetch,
        result.completed_requests,
        settle_seconds=probe.settle_timeout_seconds,
        poll_seconds=probe.poll_seconds,
    )
    case = {
        "case": name,
        "status": status,
        "elapsed_seconds": round(elapsed, 3),
        "extension_fields": sorted(extension),
        "reference_count": len(references),
        "candidate_file": f"candidate-{name}.png",
        "candidate_sha256": digest,
        "candidate_bytes": len(candidate),
        **metrics,
        **timings.observe(info),
        "candidate_check_passed": False,
    }
    result.cases.append(case)
    return case, metrics


def exercise_images_edit_endpoint(
    probe: EndpointProbe,
    output: Path,
    *,
    fetch: Callable[[], dict[str, Any]],
    check_alive: Callable[[], None] = lambda: None,
    case_scope: CaseScope = _no_case_scope,
    result: ExerciseResult | None = None,
) -> ExerciseResult:
    """Exercise refusals, edits, references, extensions and concurrent rounds.

    ``fetch`` reads the endpoint's service-info; ``check_alive`` raises when the owned
    server died; ``case_scope(name)`` brackets each edit and round (the runner's GPU
    sampler). Images are written to ``output`` as they arrive, and each case is recorded
    in ``result`` as it completes, so a failing run keeps what it measured.
    """

    result = ExerciseResult() if result is None else result
    before = fetch()
    require_fresh_service(probe, before)
    result.service_info_before = before
    timings = CaseTimings()
    timings.observe(before)
    masks, edit_mask = write_exercise_inputs(probe, output)
    reference_prompt: str | None = None
    if probe.references:
        try:
            served = EditorCapabilities.model_validate(before["capabilities"])
        except (KeyError, ValueError) as error:
            raise ImagesEditQualificationError("served capabilities are invalid") from error
        reference_prompt = reference_case_prompt(probe, served)
        result.reference_prompt = {
            "projection": probe.reference_prompt_projection,
            "sha256": hashlib.sha256(reference_prompt.encode("utf-8")).hexdigest(),
            "characters": len(reference_prompt),
        }
    client = _openai_client(probe)
    try:
        run_refusals(client, probe, masks, edit_mask, result, check_alive=check_alive)
        after_refusals = fetch()
        if after_refusals.get("concurrency", {}).get("admitted") != 0:
            raise ImagesEditQualificationError("a refused request reached the scheduler")
        edits: list[tuple[str, bytes | None, dict[str, int | float], tuple[bytes, ...], str | None]]
        if probe.native_mask:
            edits = [
                ("full", masks["full"], {"seed": probe.seed}, (), None),
                ("partial", masks["partial"], {"seed": probe.seed}, (), None),
            ]
            if probe.strength is not None:
                edits.append(
                    (
                        "partial_strength",
                        masks["partial"],
                        {"seed": probe.seed, "strength": probe.strength},
                        (),
                        None,
                    )
                )
        else:
            edits = [("instruction", None, {"seed": probe.seed}, (), None)]
        if probe.references:
            edits.append(
                ("reference", edit_mask, {"seed": probe.seed}, probe.references, reference_prompt)
            )
        for name, mask, extension, references, prompt in edits:
            check_alive()
            with case_scope(name):
                outcome = _call_edit(
                    client,
                    probe,
                    mask=mask,
                    model=probe.model,
                    extension=extension,
                    references=references,
                    prompt=prompt,
                )
                case, metrics = record_edit_case(
                    probe,
                    output,
                    result,
                    timings,
                    name=name,
                    outcome=outcome,
                    extension=extension,
                    references=references,
                    fetch=fetch,
                )
            require_candidate(probe, metrics, full_mask=name == "full")
            case["candidate_check_passed"] = True
    finally:
        client.close()
    seen: set[tuple[str, ...]] = {
        tuple(batch["request_ids"]) for batch in fetch().get("recent_batches", ())
    }
    for round_index in range(probe.rounds):
        check_alive()
        with case_scope(f"round{round_index}"):
            elapsed_seconds, candidates = _concurrent_round(probe, output, round_index, edit_mask)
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
        metrics_list = [candidate_metrics(probe, candidate) for candidate in candidates]
        observation = analyze_round(
            round_index,
            fresh,
            expected_requests=probe.concurrency,
            client_elapsed_seconds=elapsed_seconds,
            candidate_metrics=metrics_list,
        )
        result.rounds.append(
            replace(
                observation,
                worker_timings=tuple(timings.observe(info)["worker_timings"]),
            )
        )
        for metrics in metrics_list:
            require_candidate(probe, metrics)
    result.service_info_after = fetch()
    return result


def _concurrent_round(
    probe: EndpointProbe, output: Path, round_index: int, mask: bytes | None
) -> tuple[list[float], list[bytes]]:
    """Send ``probe.concurrency`` identical-shape requests at once from separate clients.

    Rounds carry no references. Each candidate is written first; the caller records the
    round and then holds every candidate to the single edits' check (R2 WP12-B2 closes
    the B1 known gap).
    """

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
    candidates: list[bytes] = []
    for outcome in outcomes:
        if not isinstance(outcome, tuple):
            raise ImagesEditQualificationError("a concurrent caller failed") from (
                outcome if isinstance(outcome, BaseException) else None
            )
        status, code, candidate, seconds = outcome
        if status != 200 or candidate is None:
            raise ImagesEditQualificationError(f"a concurrent edit failed with {status} {code}")
        candidates.append(candidate)
        elapsed.append(seconds)
    for index, candidate in enumerate(candidates):
        _write_new(output / f"candidate-round{round_index}-caller{index}.png", candidate)
    return elapsed, candidates


def _reference_support(count: int) -> ReferenceSupport:
    if count == 0:
        return ReferenceSupport.NONE
    return ReferenceSupport.SINGLE if count == 1 else ReferenceSupport.MULTIPLE


def build_capability_evidence(
    plan_binding: OpenAIImagesEditorSettings,
    capabilities: EditorCapabilities,
    exercise: ExerciseResult,
    *,
    report_sha256: str,
    listener_budget: ManagedListenerBudget | None,
) -> OpenAIImagesEditCapabilityEvidence:
    """Derive the v4 evidence from the exercised behavior; never from the profile alone.

    ``listener_budget`` is the WeeLLM budget of the listener that served the exercise
    (``managed_listener_budget``), and None for any other backend.
    """

    if capabilities.model_id != plan_binding.model:
        raise ImagesEditQualificationError("served model identity differs from the binding")
    native = plan_binding.mask_encoding != "none"
    transport = MaskTransport.NATIVE_MASK if native else MaskTransport.NONE
    if capabilities.mask_transport is not transport:
        raise ImagesEditQualificationError("served mask transport differs from the binding")
    references = plan_binding.max_reference_images
    if capabilities.max_reference_images < references:
        raise ImagesEditQualificationError(
            "served endpoint advertises fewer references than the binding"
        )
    names = {case["case"] for case in exercise.cases}
    required = {"wrong_model", "size_mismatch", "reference_overflow"}
    if native:
        required |= {"empty_mask", "mask_geometry", "full", "partial"}
    else:
        required |= {"mask_unsupported", "instruction"}
    if references:
        required.add("reference")
    if references and plan_binding.reference_max_pixels is not None:
        # R2 WP12-B2d and B2e: a capped route's listener proved its reference refusals live.
        required |= {
            "reference_too_large",
            "reference_size_not_multiple",
            "reference_geometry_mismatch",
        }
    if not required.issubset(names):
        raise ImagesEditQualificationError("the exercise is missing a required case")
    if exercise.observed_reference_images != references:
        raise ImagesEditQualificationError("exercised reference count differs from the binding")
    if not set(plan_binding.extension_fields).issubset(exercise.extension_fields_tested):
        raise ImagesEditQualificationError("a bound extension field was not exercised")
    if not exercise.rounds or not any(item.micro_batched for item in exercise.rounds):
        # A service that runs every concurrent request one-by-one is not qualified.
        raise ImagesEditQualificationError("no concurrent round was micro-batched")
    observed = max(item.concurrently_admitted for item in exercise.rounds)
    if observed < plan_binding.max_concurrent_requests:
        raise ImagesEditQualificationError("observed concurrency is below the binding")
    projection = exercise.reference_prompt_projection
    if plan_binding.flux_prompt_contract is not None and (
        capabilities.flux_prompt_contract != plan_binding.flux_prompt_contract
        or plan_binding.prompt_projection not in capabilities.flux_prompt_projections
    ):
        raise ImagesEditQualificationError("listener FLUX prompt capability differs")
    if plan_binding.model_variant == "qwen-image-2.1" and (
        capabilities.qwen_prompt_contract != plan_binding.qwen_prompt_contract
        or plan_binding.prompt_projection != "edit_instruction_v06"
    ):
        raise ImagesEditQualificationError("listener Qwen prompt capability differs")
    if projection != (plan_binding.prompt_projection if references else None):
        # Decision 54: the evidence names the projection its reference edit exercised.
        raise ImagesEditQualificationError("exercised reference prompt projection differs")
    try:
        return OpenAIImagesEditCapabilityEvidence(
            evidence_revision=(
                OPENAI_IMAGES_EDIT_EVIDENCE_REVISION
                if plan_binding.model_variant in FLUX_IMAGES_MODEL_VARIANTS
                else (
                    "openai_images_edit_probe_v6"
                    if plan_binding.model_variant == "qwen-image-2.1"
                    else "openai_images_edit_probe_v4"
                )
            ),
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
            mask_transport=transport,
            mask_encoding=plan_binding.mask_encoding,
            extension_fields_tested=frozenset(
                name for name in _EXTENSION_FIELDS if name in exercise.extension_fields_tested
            ),
            source_size_multiple=plan_binding.source_size_multiple,
            qualification_kind="live_endpoint",
            production_qualified=plan_binding.production_qualification == "live_endpoint",
            reference_support=_reference_support(references),
            max_reference_images=references,
            canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
            fixed_output_size=None,
            cancellation=CancellationSupport.NONE,
            idempotency=IdempotencySupport.NONE,
            concurrency_mode=ConcurrencyMode.REQUEST_OVERLAP,
            output_format="png",
            source_edit_tested=True,
            base64_output_tested=True,
            model_identity_verified=True,
            mask_empty_full_partial_tested=native,
            mask_source_canvas_tested=native,
            observed_reference_images=exercise.observed_reference_images,
            observed_concurrent_requests=observed,
            capacity_rejection_observed=False,
            reference_prompt_projection=projection,
            prompt_projection=(
                plan_binding.prompt_projection
                if plan_binding.model_variant in FLUX_IMAGES_MODEL_VARIANTS
                or plan_binding.model_variant == "qwen-image-2.1"
                else None
            ),
            flux_prompt_contract=plan_binding.flux_prompt_contract,
            qwen_prompt_contract=plan_binding.qwen_prompt_contract,
            managed_listener_budget=listener_budget,
        )
    except ValueError as error:
        raise ImagesEditQualificationError("exercised behavior does not form evidence") from error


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


def expected_binding_runtime_revision(backend: str | None) -> str:
    """Return the binding label that names the pinned runtime of a listener backend."""

    if backend in WEELLM_EDITOR_BACKENDS:
        return f"{WEELLM_RUNTIME_LABEL_PREFIX}:{WEELLM_REVISION}"
    return f"diffusers:{DIFFUSERS_COMMIT}"


def _runtime_name(backend: str | None) -> str:
    return "WeeLLM" if backend in WEELLM_EDITOR_BACKENDS else "Diffusers"


def _verify_installed_diffusers() -> None:
    try:
        verify_vcs_distribution(
            importlib.metadata.distribution(DIFFUSERS_DISTRIBUTION),
            version=DIFFUSERS_VERSION,
            source_url=DIFFUSERS_SOURCE_URL,
            commit=DIFFUSERS_COMMIT,
        )
    except (importlib.metadata.PackageNotFoundError, RuntimePinError) as error:
        raise ImagesEditQualificationError("installed Diffusers is not the pinned build") from error


def _verify_installed_weellm() -> None:
    """Bind the installed WeeLLM to the approved commit, as the FLUX backend does."""

    try:
        distribution = importlib.metadata.distribution(_WEELLM_DISTRIBUTION)
        if distribution.version != _EXPECTED_WEELLM_VERSION:
            raise LocalEditorError("unsupported_runtime", "WeeLLM version is not pinned.")
        _verify_weellm_provenance(distribution)
    except (importlib.metadata.PackageNotFoundError, LocalEditorError) as error:
        raise ImagesEditQualificationError("installed WeeLLM is not the pinned build") from error


def verify_runtime_identity(
    binding: OpenAIImagesEditorSettings, capabilities: EditorCapabilities
) -> None:
    """Bind the served runtime to the binding's pinned label and the installed build.

    A WeeLLM backend serves ``FLUX2_RUNTIME_REVISION``, which names both the WeeLLM and
    the Diffusers commits, so both installed distributions are verified.
    """

    backend = capabilities.backend_id
    name = _runtime_name(backend)
    expected = expected_binding_runtime_revision(backend)
    try:
        validate_weellm_runtime_label(binding.runtime_revision, label="binding runtime revision")
    except ValueError as error:
        raise ImagesEditQualificationError(
            f"binding runtime revision is not the pinned {name}"
        ) from error
    if binding.runtime_revision != expected:
        raise ImagesEditQualificationError(f"binding runtime revision is not the pinned {name}")
    weellm = backend in WEELLM_EDITOR_BACKENDS
    served = FLUX2_RUNTIME_REVISION if weellm else DIFFUSERS_RUNTIME_LABEL
    if capabilities.runtime_revision != served:
        raise ImagesEditQualificationError(f"served runtime revision is not the pinned {name}")
    if weellm:
        _verify_installed_weellm()
    _verify_installed_diffusers()


def runtime_pins() -> dict[str, Any]:
    """Return the report's runtime record.

    The interpreter, operating system, machine and distribution versions come from
    ``served_runtime_identity``, which composition compares with the current environment
    (WP12-B2e P3-1). The full platform string and the pinned labels are provenance only:
    the OS build changes with every patch, and the labels are constants of hashed files.
    """

    return {
        **served_runtime_identity(),
        "platform": platform.platform(),
        "diffusers_commit": DIFFUSERS_COMMIT,
        "diffusers_runtime_label": DIFFUSERS_RUNTIME_LABEL,
        "weellm_revision": WEELLM_REVISION,
        "weellm_runtime_label": FLUX2_RUNTIME_REVISION,
        "openai_sdk_revision": OPENAI_SDK_REVISION,
    }


def listener_process_config(
    resolved: ResolvedRuntimeSettings, local: LocalEditorSettings
) -> EditorProcessConfig:
    """Build the owned child's process settings after the backend's own preflight.

    SDXL verifies its configured snapshot. A WeeLLM listener runs the checks its private
    HTTP harness runs before any process starts: the base report named by the listener
    must be current for this exact listener, and FLUX re-verifies its artifact bundle.
    """

    paths = resolved.project_paths
    if local.backend == "sdxl_inpainting":
        return _process_config(
            paths.root,
            _backend_config(paths.root, _verify_configured_snapshot(paths, local), local),
            local,
        )
    return _weellm_process_config(resolved, local)


def _weellm_process_config(
    resolved: ResolvedRuntimeSettings, local: LocalEditorSettings
) -> EditorProcessConfig:
    from .resource_envelope import GIB_BYTES

    assert local.service is not None and local.service.capability_evidence_path is not None
    paths = resolved.project_paths
    settings = resolved.settings
    route_resolved = resolve_runtime_settings(
        settings.model_copy(update={"editor": settings.editor.model_copy(update={"local": local})}),
        paths.root,
    )
    base_path = paths.resolve(
        local.service.capability_evidence_path, approved_directories={"runs"}, require_exists=True
    )
    if local.backend == "flux2_klein_native_mask":
        from .flux2_artifacts import verify_flux2_artifact_bundle
        from .flux2_smoke import _backend_config as flux2_backend_config
        from .flux2_smoke import _process_config as flux2_process_config
        from .flux2_smoke import (
            _recompute_reported_resource_envelope,
            validate_flux2_qualification_report,
        )

        assert local.model_snapshot_path is not None
        assert local.transformer_gguf_path is not None
        assert local.text_encoder_gguf_path is not None
        base = validate_flux2_qualification_report(route_resolved, base_path)
        bundle = verify_flux2_artifact_bundle(
            paths,
            component_snapshot_path=local.model_snapshot_path,
            transformer_gguf_path=local.transformer_gguf_path,
            text_encoder_gguf_path=local.text_encoder_gguf_path,
        )
        envelope = _recompute_reported_resource_envelope(local, base.resource_envelope)
        assert envelope.effective_device_vram_bytes is not None
        backend = flux2_backend_config(
            paths.root,
            bundle,
            local,
            effective_ram_budget_gb=envelope.per_worker_host_ram_bytes / GIB_BYTES,
            effective_vram_budget_gb=envelope.effective_device_vram_bytes / GIB_BYTES,
        )
        return flux2_process_config(paths.root, backend, local)
    from .qwen21_qualification import _backend_config as qwen21_backend_config
    from .qwen21_qualification import _process_config as qwen21_process_config
    from .qwen21_qualification import (
        _recompute_envelope,
        validate_qwen21_qualification_report,
    )

    report = validate_qwen21_qualification_report(route_resolved, base_path)
    qwen_envelope = _recompute_envelope(local, report.resource_envelope)
    qwen_backend = qwen21_backend_config(paths.root, paths, local, qwen_envelope)
    return qwen21_process_config(paths.root, qwen_backend, local, qwen_envelope)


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
        # Per case label (``case``), the GPU peaks sampled while that case ran.
        self.case_peak_mib: dict[str, dict[int, int]] = {}
        self._label: str | None = None
        self._lock = threading.Lock()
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

    @contextmanager
    def case(self, label: str) -> Iterator[None]:
        """Attribute the GPU samples taken while ``label`` runs to that case."""

        with self._lock:
            self._label = label
        try:
            yield
        finally:
            with self._lock:
                self._label = None

    def case_peaks(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {
                label: {str(index): used for index, used in sorted(peaks.items())}
                for label, peaks in self.case_peak_mib.items()
            }

    def sample_once(self) -> None:
        readings: list[tuple[int, int]] = []
        for item in _gpu_memory_snapshot(self._gpu_ids):
            index = int(item["index"])  # type: ignore[call-overload]
            used = int(item["memory_used_mib"])  # type: ignore[call-overload]
            readings.append((index, used))
            self.gpu_peak_mib[index] = max(self.gpu_peak_mib.get(index, 0), used)
        with self._lock:
            if self._label is not None:
                peaks = self.case_peak_mib.setdefault(self._label, {})
                for index, used in readings:
                    peaks[index] = max(peaks.get(index, 0), used)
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


@dataclass(frozen=True, slots=True)
class ServedQualificationMode:
    """One served qualification kind: what it exercises, derives and binds.

    The micro-batch kind (``MICRO_BATCH_MODE``) and the capacity-one kind of decision 56
    (``images_edit_capacity_one_qualification``) share the owned-process runner, its idle,
    identity and teardown checks and the report layout; each binds its own driver files,
    exercise and evidence rule.
    """

    listener_mode: str
    schema_version: str
    test: str
    implementation_files: tuple[str, ...]
    exercise: Callable[..., ExerciseResult]
    build_evidence: Callable[..., OpenAIImagesEditCapabilityEvidence]


MICRO_BATCH_MODE = ServedQualificationMode(
    listener_mode="micro_batch",
    schema_version=REPORT_SCHEMA_VERSION,
    test=REPORT_TEST,
    implementation_files=IMPLEMENTATION_FILES,
    exercise=exercise_images_edit_endpoint,
    build_evidence=build_capability_evidence,
)


def verify_served_exercise(
    plan: ImagesEditQualificationPlan,
    exercise: ExerciseResult,
    *,
    listener_budget: ManagedListenerBudget | None,
    mode: ServedQualificationMode,
) -> EditorCapabilities:
    """Check the drained service, the served identity and a dry evidence derivation.

    The runner calls it before any report is written, so a non-qualifying exercise, a
    service left resident or a served backend other than the listener's fails closed.
    """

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
    capabilities = EditorCapabilities.model_validate(exercise.service_info_before["capabilities"])
    if capabilities.backend_id != _SERVED_BACKEND_IDS.get(str(plan.local.backend)):
        raise ImagesEditQualificationError("served backend differs from the listener")
    verify_runtime_identity(plan.binding, capabilities)
    # Dry-derive the evidence so a non-qualifying exercise fails before any report.
    mode.build_evidence(
        plan.binding,
        capabilities,
        exercise,
        report_sha256="0" * 64,
        listener_budget=listener_budget,
    )
    return capabilities


def timing_summary(exercise: ExerciseResult, inference_steps: int | None) -> dict[str, Any]:
    """Seconds per denoising step of every served generation the exercise timed.

    A worker's inference seconds run from its readiness to its result, so they include
    text encoding, VAE decoding and PNG encoding as well as the denoising steps.
    """

    labelled = [(str(case["case"]), case.get("worker_timings", ())) for case in exercise.cases]
    labelled += [(f"round{item.round_index}", item.worker_timings) for item in exercise.rounds]
    entries: list[dict[str, Any]] = []
    for label, workers in labelled:
        for worker in workers:
            inference = worker.get("inference_seconds")
            per_step = None
            if inference is not None and inference_steps and worker["generations_started"] == 1:
                per_step = round(inference / inference_steps, 3)
            entries.append({"case": label, **worker, "seconds_per_step": per_step})
    return {
        "inference_steps": inference_steps,
        "note": (
            "inference seconds run from worker readiness to its result and include text "
            "encoding, VAE decoding and PNG encoding as well as the denoising steps"
        ),
        "entries": entries,
    }


def run_images_edit_qualification(
    resolved: ResolvedRuntimeSettings,
    plan: ImagesEditQualificationPlan,
    *,
    config_path: Path,
    mode: ServedQualificationMode = MICRO_BATCH_MODE,
) -> dict[str, Any]:
    """Run the owned endpoint, publish the report and evidence, and return a summary."""

    if resolved.settings.loopback_test_security is not None:
        raise ImagesEditQualificationError(
            "loopback test security needs a TLS/key-aware qualification runner"
        )
    if sys.platform != "win32":
        raise ImagesEditQualificationError(
            "live Images Edit qualification needs Windows Job ownership of editor-serve"
        )
    local = plan.local
    if local.concurrency_mode != mode.listener_mode:
        raise ImagesEditQualificationError(
            "listener concurrency mode is not the one this qualification exercises"
        )
    if plan.binding.runtime_revision != expected_binding_runtime_revision(local.backend):
        raise ImagesEditQualificationError(
            f"binding runtime revision is not the pinned {_runtime_name(local.backend)}"
        )
    if not port_is_free(plan.port, plan.teardown_timeout_seconds):
        raise ImagesEditQualificationError("the listener port is already in use")
    paths = resolved.project_paths
    try:
        config_file = paths.resolve(
            config_path, approved_directories={"configs"}, require_exists=True
        )
    except (OSError, ValueError) as error:
        raise ImagesEditQualificationError("profile path is outside configs/") from error
    process_config = listener_process_config(resolved, local)
    weellm = local.backend in WEELLM_EDITOR_BACKENDS
    listener_budget = managed_listener_budget(local)
    started_utc = datetime.now(UTC).isoformat()
    started = time.monotonic()
    baseline = _gpu_boards(plan.gpu_ids)
    plan.output_directory.mkdir(parents=False, exist_ok=False)
    output = plan.output_directory
    job: WindowsJob | None = None
    process: WindowsOwnedProcess | None = None
    sampler: _Sampler | None = None
    log = None
    # Filled case by case, so a failing run still records what it measured (QA P3-2).
    exercise = ExerciseResult()
    exercised = False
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
        owned_sampler = sampler = _Sampler(
            plan.gpu_ids, lambda: owned_job.process_ids(), plan.probe.poll_seconds
        )
        sampler.start()
        owned_process = process

        def check_alive() -> None:
            if owned_process.poll() is not None:
                raise ImagesEditQualificationError("the owned editor-serve exited")

        def fetch() -> dict[str, Any]:
            check_alive()
            info = fetch_service_info(plan.service_base_url, plan.teardown_timeout_seconds)
            require_owned_server(info, owned_job.process_ids(), required=weellm)
            return info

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
        mode.exercise(
            plan.probe,
            output,
            fetch=fetch,
            check_alive=check_alive,
            case_scope=owned_sampler.case,
            result=exercise,
        )
        exercised = True
        verify_served_exercise(plan, exercise, listener_budget=listener_budget, mode=mode)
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
        or not exercised
    ):
        _write_new(
            output / FAILURE_NAME,
            _json_bytes(
                {
                    "schema_version": mode.schema_version,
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
                    "completed_cases": [case["case"] for case in exercise.cases],
                    # Every measured case and round is kept, so a failed run still sizes
                    # the window and records its timings (QA P3-2).
                    "cases": exercise.cases,
                    "rounds": [asdict(item) for item in exercise.rounds],
                    "arrival_gaps": None
                    if not exercise.rounds or local.batch_window_milliseconds is None
                    else arrival_gap_summary(exercise.rounds, local.batch_window_milliseconds),
                    "reference_prompt": exercise.reference_prompt,
                    "capacity_rejection_observed": exercise.capacity_rejection_observed,
                    "timings": timing_summary(exercise, local.inference_steps),
                    "gpu_peak_used_mib": None
                    if sampler is None
                    else {str(k): v for k, v in sorted(sampler.gpu_peak_mib.items())},
                    "gpu_case_peak_used_mib": None if sampler is None else sampler.case_peaks(),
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
    width, height = plan.probe.width, plan.probe.height
    report = {
        "schema_version": mode.schema_version,
        "evidence_type": "http_gpu_live",
        "test": mode.test,
        "passed": True,
        "cloud_called": False,
        "credential_loaded": False,
        "route_id": plan.route_id,
        "listener_mode": local.concurrency_mode,
        "binding": plan.binding.model_dump(mode="json"),
        "listener": local.model_dump(mode="json"),
        "managed_listener_budget": None
        if listener_budget is None
        else listener_budget.model_dump(mode="json"),
        "service_id": plan.service_id,
        "service_base_url": plan.service_base_url,
        "served": {
            "capabilities": before_info["capabilities"],
            "capacity": before_info["capacity"],
            "images_edit": before_info["images_edit"],
            "gpu_lease": before_info.get("gpu_lease"),
            # Every reading that named its serving process was checked against the job.
            "server_pid_checked": "server_pid" in before_info,
        },
        "scheduler_after": exercise.service_info_after["concurrency"],
        "lifecycle_after": exercise.service_info_after["lifecycle"],
        "profile": {
            "config_file": config_file.relative_to(paths.root).as_posix(),
            "config_file_sha256": hashlib.sha256(config_file.read_bytes()).hexdigest(),
            "runtime_settings_sha256": runtime_settings_sha256(resolved),
        },
        "runtime": runtime_pins(),
        "implementation_sha256": implementation_sha256(mode.implementation_files),
        "implementation_files": implementation_files_sha256(mode.implementation_files),
        "source": {
            "path": plan.source_path.relative_to(paths.root).as_posix(),
            "sha256": plan.source_sha256,
            "width": width,
            "height": height,
            "byte_count": len(plan.probe.source),
        },
        "reference_max_pixels": plan.binding.reference_max_pixels,
        # ``file`` is the retained sent image; ``path`` and ``sha256`` name the original.
        "references": [
            {
                "file": f"reference-{index}.png",
                "path": item.path.relative_to(paths.root).as_posix(),
                "sha256": item.sha256,
                "width": item.width,
                "height": item.height,
                "byte_count": item.byte_count,
                "sent_sha256": item.sent_sha256,
                "sent_width": item.sent_width,
                "sent_height": item.sent_height,
                "sent_byte_count": item.sent_byte_count,
                "downscaled": item.sent_sha256 != item.sha256,
            }
            for index, item in enumerate(plan.references)
        ],
        "reference_prompt": exercise.reference_prompt,
        "overflow_reference_count": plan.probe.served_reference_limit + 1,
        "mask_encoding": plan.probe.mask_encoding,
        "prompt_sha256": hashlib.sha256(plan.probe.prompt.encode("utf-8")).hexdigest(),
        "seed": plan.probe.seed,
        "strength": plan.probe.strength,
        "partial_box": list(partial_box(width, height)) if plan.probe.native_mask else None,
        "cases": exercise.cases,
        "rounds": [asdict(item) for item in exercise.rounds],
        "arrival_gaps": gap_summary,
        "capacity_rejection_observed": exercise.capacity_rejection_observed,
        "timings": timing_summary(exercise, local.inference_steps),
        "gpu": {
            "baseline": baseline,
            "peak_used_mib": {str(k): v for k, v in sorted(sampler.gpu_peak_mib.items())},
            "case_peak_used_mib": sampler.case_peaks(),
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
    test_identity = loopback_test_security_identity(resolved)
    if test_identity is not None:
        report["loopback_test_security"] = test_identity
    encoded = _json_bytes(report)
    if len(encoded) > MAX_REPORT_BYTES:
        raise ImagesEditQualificationError("report exceeds its protocol bound")
    report_sha256 = _write_new(output / REPORT_NAME, encoded)
    evidence = mode.build_evidence(
        plan.binding,
        capabilities,
        exercise,
        report_sha256=report_sha256,
        listener_budget=listener_budget,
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
    # Ordered references, each followed by its SHA-256 (repeat both, in the same order).
    parser.add_argument("--reference", type=Path, action="append", default=[])
    parser.add_argument("--reference-sha256", action="append", default=[])
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--strength", type=float, default=None)
    parser.add_argument("--concurrent-rounds", type=int, required=True)
    parser.add_argument("--poll-milliseconds", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if len(args.reference) != len(args.reference_sha256):
            raise ImagesEditQualificationError("every reference needs exactly one SHA-256")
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
            references=tuple(zip(args.reference, args.reference_sha256, strict=True)),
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
