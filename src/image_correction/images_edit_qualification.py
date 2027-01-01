"""Live qualification of one managed ``editor-serve`` OpenAI Images Edit endpoint.

R2 WP12-B1, extended to the WeeLLM FLUX.2 Klein and Qwen-Image-2.1 listeners in WP12-B2
and to the reference pixel cap and prompt projections in WP12-B2b. A correction
``openai_images_edit`` route that targets a managed, loopback ``editor-serve`` binds
``openai_images_edit_probe_v4`` capability evidence for SDXL/Qwen or v5 for FLUX. This driver
produces it only from observed behavior:

* it starts the real configured ``editor-serve`` as an owned child (a Windows Job or the
  Linux subreaper guardian of ``linux_process_ownership`` holds the whole process tree, as
  in the FLUX HTTP harness), after checking that the listener port is free and, for a
  WeeLLM listener, that its base report is current; a ``service-info`` reading that names a
  serving process outside the owned tree fails the run;
* it calls ``POST /v1/images/edits`` through the pinned OpenAI SDK with the same request
  shape and extension-field projection as the correction adapter, uploading the source and
  every ordered reference as image bytes;
* it sends each operator reference as the correction pipeline would: under the binding's
  ``reference_max_pixels`` a larger reference is downscaled first, and any reference whose
  sides are not size multiples is resized to them (``reference_downscale``, decision 55
  and WP12-B2e); the report records its original and sent size and digest;
* the reference edit's prompt is the binding's position-indexed projection
  (``flux_reference_compact_v2``, or ``qwen_image_indexed_v1`` in the binding's
  ``reference_tag_style``) of a test-owned request built from the operator prompt and the
  ordered references, so the evidence names the projection it exercised (decision 54,
  R3-A1);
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

A run that does not pass writes a fixed-code failure record and no evidence. Live runs need
Windows Job ownership or Linux subreaper ownership (the same two adapters as the FLUX and
Qwen HTTP harnesses); any other platform fails closed before a process starts.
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
import logging
import math
import os
import platform
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, get_args
from urllib.parse import quote, unquote, urlsplit

import h11
import httpx
from PIL import Image, ImageChops, ImageStat

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

from .concurrency import (
    QualificationCheck,
    QualificationCheckError,
    failure_cause,
    qualification_failed_check,
)
from .config import (
    APPROVAL_DECISION_PATTERN,
    OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY,
    WARM_PROFILE_LABEL_PATTERN,
    WEELLM_EDITOR_BACKENDS,
    WEELLM_REVISION,
    WEELLM_RUNTIME_LABEL_PREFIX,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    binds_flux_global_projection,
    project_service_secret_loader,
    resolve_runtime_settings,
    validate_weellm_runtime_label,
)
from .contracts import ImageSize
from .editor_contracts import (
    MAX_TRANSPORT_PROMPT,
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
from .editor_failure import EDITOR_FAILURE_STATUS
from .editor_process import (
    EditorProcessConfig,
    _creation_flags,
    _process_tree_rss_bytes,
    project_editor_environment,
    project_editor_python,
)
from .editor_smoke import (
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
from .image_generation import GenerationSettings
from .image_headers import EncodedImageHeader, read_encoded_image_header
from .images_edit_endpoint import CANVAS_FIELD, IMAGES_EDIT_PATH
from .images_edit_served_evidence import (
    FLUX_PIPELINE_SIZE_FLOOR,
    LOOPBACK_SERVED_SECURITY_SCHEMA,
    MAX_REPORT_BYTES,
    MICRO_BATCH_IMPLEMENTATION_FILES,
    MICRO_BATCH_REPORT_SCHEMA_VERSION,
    MICRO_BATCH_REPORT_TEST,
    MIXED_REFERENCE_CASE,
    REPORT_NAME,
    ServedReportError,
    expected_reference_tensor_sizes,
    loopback_served_security_report,
    mixed_reference_case_required,
    mixed_reference_sizes,
    require_loopback_served_transport,
    require_mixed_reference_case,
    served_package_identity,
    served_runtime_identity,
    tls_report_schema_version,
)
from .images_edit_served_evidence import (
    implementation_files_sha256 as _files_sha256,
)
from .images_edit_served_evidence import (
    implementation_sha256 as _combined_sha256,
)
from .linux_process_ownership import LinuxLaunchError, LinuxOwnedProcess
from .local_editor import LocalEditorError
from .openai_images_editor import (
    OPENAI_SDK_REVISION,
    ExtensionField,
    ManagedListenerBudget,
    OpenAIImagesEditCapabilityEvidence,
    _extension_body,
    managed_listener_budget,
)
from .openai_transport_safety import reject_ambient_openai_configuration
from .outbound_tls import client_verify, resolve_ca_bundle
from .owned_service_diagnostics import CREDENTIALS_REFUSED, SETUP_REFUSED, startup_refusal
from .owned_service_events import StartupPhase
from .process_origin import child_origin_environment
from .prompt_contract import family_for_variant
from .qualification_settings import (
    QualificationCriteria,
    QualificationFixturePlan,
    qualification_from_runtime,
)
from .qwen_client import validate_base_url
from .qwen_smoke import (
    MissedSamples,
    _gpu_memory_snapshot,
    _process_rss_bytes,
    required_sample,
    sample_or_miss,
)
from .r1_cli_manifests import runtime_settings_sha256
from .reference_downscale import (
    ReferenceGeometryMismatchError,
    downscale_reference_png,
    planned_reference_size,
    require_uniform_reference_sizes,
)
from .reference_generation import (
    CANVAS_NONE,
    REFERENCE_CLIENT_CODES,
    REFERENCE_GENERATION_CAPABILITY,
)
from .reference_prompt_compiler import QWEN_IMAGE_INDEXED_V1, compile_qwen_indexed_instruction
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
from .service_cold_start import _SCOPE, _SHA256, COLD_START_BASIS
from .service_demand import DEMAND_SERVICES
from .service_signals import _REPLICA_ID, SERVICE_SIGNALS_PROTOCOL, CapacitySnapshot, StoreInterface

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
MAX_SEED = 0x7FFF_FFFF_FFFF_FFFF
MAX_CPU_SAMPLES = 100_000
# Protocol-bound probe value: a model name no served endpoint can carry.
WRONG_MODEL = "images-edit-qualification-wrong-model"
# Protocol-bound: the capped FLUX.2 Klein listener refuses these before admission with 422.
_REFERENCE_REFUSAL_STATUS = 422
# Protocol-bound: the listener shares backend failures and canvas-generation errors.
# The remaining codes come from the native/global Images Edit handler and multipart parser.
_EDITOR_REPORTED_FAILURE_CODES = frozenset(EDITOR_FAILURE_STATUS) | REFERENCE_CLIENT_CODES
_QUALIFICATION_ERROR_CODES = _EDITOR_REPORTED_FAILURE_CODES | {
    "edit_deadline_infeasible",
    "global_edit_disabled",
    "global_edit_evidence_invalid",
    "mask_encoding_mismatch",
    "mask_geometry_mismatch",
    "mask_invalid",
    "mask_required",
    "output_format_unsupported",
    "size_mismatch",
    "strength_invalid",
}
_UNRECOGNIZED_ERROR_CODE = "unrecognized_error_code"
# Protocol-bound batch outcomes in service-info. Unrecognized strings remain untrusted.
_SERVICE_BATCH_OUTCOMES = _EDITOR_REPORTED_FAILURE_CODES | {"completed", "failed"}
_UNRECOGNIZED_BATCH_OUTCOME = "unrecognized_batch_outcome"
_EXTENSION_FIELDS: tuple[ExtensionField, ...] = ("seed", "strength")
# Position-indexed projections a reference case can exercise (R3-A1).
_REFERENCE_PROJECTIONS = frozenset({FLUX_REFERENCE_PROMPT_PROJECTION, QWEN_IMAGE_INDEXED_V1})
# Served ``capabilities.backend_id`` of each listener backend (protocol-bound names).
_SERVED_BACKEND_IDS = {
    "sdxl_inpainting": "sdxl_inpaint",
    "flux2_klein_native_mask": "flux2_klein_native_mask",
    "qwen_image_2_1": "qwen_image_2_1",
}
_WEELLM_DISTRIBUTION = "weellm"


class ImagesEditQualificationError(QualificationCheckError):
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
    fixture_plan: QualificationFixturePlan
    api_key: str = field(repr=False)
    references: tuple[bytes, ...] = ()
    served_reference_limit: int = 0
    # The binding's projection of the reference edit's prompt; None without references.
    reference_prompt_projection: str | None = None
    # The Qwen binding's image tag convention (R3-A1); None for any other binding.
    reference_tag_style: str | None = None
    # A capped FLUX reference listener's per-reference cap and size multiple (decision
    # 59); None for any other listener. With them the exercise proves the listener's live
    # ``reference_too_large`` and ``reference_geometry_mismatch`` refusals (WP12-B2d)
    # and its ``reference_size_not_multiple`` refusal (WP12-B2e).
    listener_reference_cap: int | None = None
    listener_size_multiple: int | None = None
    # ``one_size`` listeners also prove the ``reference_geometry_mismatch`` refusal; a
    # ``per_reference`` listener accepts mixed sizes, so that probe does not exist for it.
    listener_reference_size_policy: str | None = None
    tls_ca_bundle: Path | None = None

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

    qualification: QualificationCriteria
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
    security_report: dict[str, Any] | None = None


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


def _service_batch_outcome(value: object) -> str | None:
    """Keep only a fixed served batch outcome; replace any other reflected or free text."""

    if value is None:
        return None
    if isinstance(value, str) and value in _SERVICE_BATCH_OUTCOMES:
        return value
    return _UNRECOGNIZED_BATCH_OUTCOME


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
                    "outcome": _service_batch_outcome(batch.get("outcome")),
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

    Normal mode qualifies keyless plaintext loopback; explicit B3 mode requires verified
    HTTPS and scoped dummy keys. Both require a PNG source-size canvas. A
    WeeLLM listener must be a named ``local_services`` route, as ``editor-serve`` needs.
    """

    test_mode = settings.loopback_test_security is not None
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
        or (not test_mode and binding.service_api_key_file is not None)
        or (not test_mode and binding.tls_ca_bundle_file is not None)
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
        or (not test_mode and api.tls.mode != "none")
        or (not test_mode and api.inbound_api_key_file is not None)
        or local.images_edit is None
    ):
        raise ImagesEditQualificationError(
            "managed listener must serve Images Edit over plaintext loopback without a key"
        )
    if test_mode:
        try:
            require_loopback_served_transport(binding, local)
        except ServedReportError as error:
            raise ImagesEditQualificationError(str(error)) from None
    # Decision 299c: a ``mask_encoding: none`` binding to the managed FLUX listener is its
    # global projection (no mask, no strength, capacity one, the global reference policy).
    global_projection = binds_flux_global_projection(binding, local)
    served_fields = set(local.images_edit.extension_fields)
    if global_projection:
        served_fields.discard("strength")
    if (
        local.images_edit.mask_encoding != binding.mask_encoding and not global_projection
    ) or not set(binding.extension_fields).issubset(served_fields):
        raise ImagesEditQualificationError("binding differs from its managed endpoint")
    if binding.max_concurrent_requests > local.max_concurrent_requests or (
        global_projection and binding.max_concurrent_requests != 1
    ):
        raise ImagesEditQualificationError("binding concurrency exceeds the managed listener")
    global_policy = local.flux_global_edit if global_projection else None
    reference_limit = (
        served_reference_limit(local)
        if global_policy is None
        else global_policy.reference_hard_limit
    )
    if binding.max_reference_images > reference_limit:
        raise ImagesEditQualificationError("binding references exceed the managed listener")
    if local.device != "cuda" or not local.gpu_ids:
        raise ImagesEditQualificationError("managed listener has no configured CUDA GPU")
    if local.backend not in _SERVED_BACKEND_IDS:
        raise ImagesEditQualificationError("managed listener backend is not qualified here")
    if local.backend in WEELLM_EDITOR_BACKENDS and local not in editor.local_services.values():
        raise ImagesEditQualificationError("a WeeLLM listener must be a named editor route")
    if local.safetensors_package is not None:
        # R2 P4a (D3) residual: the Images Edit binding's runtime label, the served runtime
        # check and the Qwen prompt contract pin the streamed WeeLLM GGUF runtime, so a
        # materialized safetensors listener is not qualified on this path yet.
        raise ImagesEditQualificationError(
            "unsupported: a safetensors listener is not qualified for served Images Edit"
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
    references: Sequence[tuple[Path, str]] = (),
    listener_mode: str = "micro_batch",
) -> ImagesEditQualificationPlan:
    """Validate every operator input and profile setting before any process starts.

    ``references`` are the ordered ``(path, sha256)`` reference PNGs under ``runs/``; the
    reference edit sends exactly the binding's ``max_reference_images``, each downscaled
    first when the binding sets ``reference_max_pixels``. ``listener_mode`` is the
    listener ``concurrency_mode`` the calling qualification exercises.
    """

    qualification = qualification_from_runtime(resolved)
    fixture_plan = qualification.fixture_plan
    binding, local = select_served_binding(resolved.settings, route_id)
    assert local.service is not None and local.images_edit is not None
    if local.concurrency_mode != listener_mode:
        raise ImagesEditQualificationError(
            "listener concurrency mode is not the one this qualification exercises"
        )
    projection = binding.prompt_projection if binding.max_reference_images else None
    if projection is not None and projection not in _REFERENCE_PROJECTIONS:
        raise ImagesEditQualificationError("the binding's reference projection is not exercised")
    paths = resolved.project_paths
    if (
        type(concurrent_rounds) is not int
        or not 1 <= concurrent_rounds <= fixture_plan.max_concurrent_rounds
    ):
        raise ImagesEditQualificationError("concurrent round count is outside its bound")
    if type(poll_milliseconds) is not int or poll_milliseconds <= 0:
        raise ImagesEditQualificationError("poll interval is outside its bound")
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ImagesEditQualificationError("seed is outside its bound")
    # The concurrent callers send ``seed + index`` (``_concurrent_round``) and the listener
    # refuses a seed above ``MAX_SEED``: the whole derived range must fit before setup.
    if seed + binding.max_concurrent_requests - 1 > MAX_SEED:
        raise ImagesEditQualificationError(
            "seed range of the concurrent callers is outside its bound"
        )
    # Decision 299c: the global projection never takes ``strength`` even when the shared
    # listener lists it for the native route, so the listener list alone cannot demand one.
    accepts_strength = "strength" in local.images_edit.extension_fields and (
        not binds_flux_global_projection(binding, local)
    )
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
    # The profile limits have no upper bound, but the listener refuses a prompt above the
    # editor wire bound (``prompt_too_large``): refuse it here, before any process starts.
    if len(prompt) > MAX_TRANSPORT_PROMPT:
        raise ImagesEditQualificationError("prompt exceeds the editor wire bound")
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
    if binding.reference_size_policy == "one_size":
        # R2 WP12-B2d: a one_size FLUX route sends only references that all share the
        # first one's size, as correction does; the pinned inpaint pipeline would crop any
        # other. A per_reference route keeps each reference's own size (decision 447).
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
        if (
            local.reference_size_policy == "one_size"
            and local.max_pixels_per_reference
            < max(w * h for w, h in fixture_plan.geometry_probe_multiples)
            * local.source_size_multiple**2
        ):
            raise ImagesEditQualificationError(
                "capped listener cannot fit the reference geometry-mismatch probe"
            )
        if mixed_reference_case_required(
            local.reference_size_policy, local, binding.max_reference_images
        ):
            # Decision 449: the mixed-size acceptance case sends two references; it must fit
            # every listener bound, or the route cannot be qualified.
            areas = [
                width * height
                for width, height in mixed_reference_sizes(local.source_size_multiple)
            ]
            if (
                max(areas) > local.max_pixels_per_reference
                or max(areas) > local.max_image_pixels
                or sum(areas) > local.max_total_reference_pixels
            ):
                raise ImagesEditQualificationError(
                    "capped per_reference listener cannot fit the mixed-size reference case"
                )
        side = reference_cap_probe_side(local.max_pixels_per_reference, local.source_size_multiple)
        mismatch_probe_references = (
            len(fixture_plan.geometry_probe_multiples)
            if local.reference_size_policy == "one_size"
            else 1
        )
        if (
            side * side > local.max_image_pixels
            or served_reference_limit(local) < mismatch_probe_references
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
    security_report = loopback_served_security_report(resolved, binding, local)
    api_key = OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY
    ca_bundle = None
    if security_report is not None:
        assert binding.service_api_key_file is not None
        api_key = project_service_secret_loader(resolved).load(binding.service_api_key_file).value
        ca_bundle = resolve_ca_bundle(
            paths,
            binding.tls_ca_bundle_file,
            forbidden_secret_root=resolved.service_credential_root,
        )
        if (
            hashlib.sha256(api_key.encode("utf-8")).hexdigest()
            != security_report["consumer"]["service_key_sha256"]
        ):
            raise ImagesEditQualificationError("test credential changed during planning")
    probe = EndpointProbe(
        fixture_plan=fixture_plan,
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
        poll_seconds=milliseconds_to_seconds(poll_milliseconds),
        max_response_bytes=binding.max_response_bytes,
        max_image_pixels=min(binding.max_output_pixels, local.max_image_pixels),
        api_key=api_key,
        tls_ca_bundle=ca_bundle,
        references=tuple(reference_bytes),
        served_reference_limit=served_reference_limit(local),
        reference_prompt_projection=projection,
        reference_tag_style=binding.reference_tag_style,
        listener_reference_cap=local.max_pixels_per_reference if capped_listener else None,
        listener_size_multiple=local.source_size_multiple if capped_listener else None,
        listener_reference_size_policy=local.reference_size_policy if capped_listener else None,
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
        security_report=security_report,
        qualification=qualification,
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


def overflow_reference(fixture_plan: QualificationFixturePlan) -> bytes:
    """Return the small generated PNG the reference-overflow refusal sends."""

    side = fixture_plan.overflow_reference_side
    return uniform_png(side, side, fill=fixture_plan.uniform_probe_fill)


def uniform_png(width: int, height: int, *, fill: tuple[int, int, int]) -> bytes:
    """Return a test-owned uniform PNG; it carries no content, only geometry."""

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), fill).save(buffer, format="PNG")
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
    if probe.listener_reference_size_policy not in ("one_size", "per_reference"):
        raise ImagesEditQualificationError("a capped listener has no reference size policy")
    side = reference_cap_probe_side(cap, multiple)
    odd = multiple - probe.fixture_plan.non_multiple_probe_shortfall_pixels
    if odd <= 0 or odd % multiple == 0:
        raise ImagesEditQualificationError(
            "configured shortfall does not produce a positive non-multiple probe"
        )
    probes: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
        ("reference_too_large", ((side, side),)),
        ("reference_size_not_multiple", ((odd, odd),)),
    )
    if probe.listener_reference_size_policy == "one_size":
        probes += (
            (
                "reference_geometry_mismatch",
                tuple(
                    (width * multiple, height * multiple)
                    for width, height in probe.fixture_plan.geometry_probe_multiples
                ),
            ),
        )
    return probes


def mixed_reference_case_fields(
    probe: EndpointProbe, references: Sequence[bytes]
) -> dict[str, Any]:
    """Return the report fields of the mixed-size case, read from the bytes actually sent.

    ``expected_reference_tensor_sizes`` is the driver's expectation (each own size floored to
    the pipeline multiple); the report loader requires it to equal the own size, and the GPU
    round checks the live tensor shape.
    """

    if probe.listener_size_multiple is None or probe.listener_reference_cap is None:
        raise ImagesEditQualificationError("the mixed-size case needs a capped listener")
    sizes = []
    for data in references:
        header = read_encoded_image_header(data, max_image_pixels=probe.max_image_pixels)
        sizes.append((header.width, header.height))
    return {
        "reference_sizes": [list(size) for size in sizes],
        "expected_reference_tensor_sizes": expected_reference_tensor_sizes(sizes),
        "size_multiple": probe.listener_size_multiple,
        "pipeline_size_floor": FLUX_PIPELINE_SIZE_FLOOR,
        "listener_reference_cap": probe.listener_reference_cap,
    }


def mixed_reference_inputs(probe: EndpointProbe) -> tuple[bytes, ...]:
    """Return the mixed-size case's uniform references (landscape, portrait), or none."""

    if (
        probe.listener_reference_size_policy != "per_reference"
        or len(probe.references) < 2
        or probe.served_reference_limit < 2
        or probe.listener_size_multiple is None
    ):
        return ()
    return tuple(
        uniform_png(width, height, fill=probe.fixture_plan.uniform_probe_fill)
        for width, height in mixed_reference_sizes(probe.listener_size_multiple)
    )


def partial_box(
    width: int, height: int, *, fixture_plan: QualificationFixturePlan
) -> tuple[int, int, int, int]:
    divisor = fixture_plan.partial_margin_divisor
    left, top = width // divisor, height // divisor
    if not (0 < left < width - left < width and 0 < top < height - top < height):
        raise ImagesEditQualificationError(
            "configured partial mask needs inside and outside pixels"
        )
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


def require_mask_locality(
    metrics: Mapping[str, float],
    *,
    qualification: QualificationCriteria,
) -> None:
    """Apply the SDXL base qualification's partial-mask bounds to a served edit.

    The edit must change the editable box, stay within the outside bound and change the
    box more than its surroundings; an inverted mask polarity fails the last check.
    """

    if not (
        metrics["inside_mae"] >= qualification.edit_region_min_mae
        and metrics["outside_mae"] <= qualification.outside_mask_max_mae
        and metrics["inside_mae"] > metrics["outside_mae"]
    ):
        raise ImagesEditQualificationError("partial-mask edit is not local to its mask")


def require_visible_edit(
    metrics: Mapping[str, float],
    *,
    qualification: QualificationCriteria,
) -> None:
    """Require an instruction-only candidate to differ from its source.

    A maskless route has no region to hold a candidate to, so the check is the base
    qualification's edit floor applied to the whole canvas.
    """

    if not metrics["overall_mae"] >= qualification.edit_region_min_mae:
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
    box = (
        (0, 0, width, height)
        if full_mask
        else partial_box(width, height, fixture_plan=probe.fixture_plan)
    )
    return difference_metrics(probe.source, candidate, box)


def require_candidate(
    probe: EndpointProbe,
    metrics: Mapping[str, float],
    *,
    full_mask: bool = False,
    qualification: QualificationCriteria,
) -> None:
    """Apply the check a candidate's route and mask call for; a full mask has no bound."""

    if not probe.native_mask:
        require_visible_edit(
            metrics,
            qualification=qualification,
        )
    elif not full_mask:
        require_mask_locality(
            metrics,
            qualification=qualification,
        )


def check_candidate(
    probe: EndpointProbe,
    candidate: bytes,
    *,
    full_mask: bool = False,
    qualification: QualificationCriteria,
) -> dict[str, float]:
    """Measure one candidate and apply the check its route and mask call for."""

    metrics = candidate_metrics(probe, candidate, full_mask=full_mask)
    require_candidate(
        probe,
        metrics,
        full_mask=full_mask,
        qualification=qualification,
    )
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


# Protocol-bound: the only response headers that reach any HTTP client library of the qualifier;
# a listener's other headers are untrusted text and are dropped at the transport.
_FORWARDED_RESPONSE_HEADERS = frozenset({"content-type", "content-length", "content-encoding"})
# Protocol-bound: the header the pinned SDK logs; it is kept only as a plain identifier.
_REQUEST_ID_HEADER = "x-request-id"
_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}")
_UNRECOGNIZED_REQUEST_ID = "unrecognized-request-id"
# Protocol-bound: grammars of the forwarded headers; any other value is a malformed response.
# A success ``Content-Type`` may name no charset or ``utf-8`` only: the HTTP clients decode text
# with the charset the endpoint names, and any other one (``utf-7``, ``unicode_escape``) could
# rebuild a credential from bytes the UTF-8 scan saw as harmless.
_CONTENT_TYPE_PATTERN = re.compile(
    r"[a-z0-9][a-z0-9.+-]{0,63}/[a-z0-9][a-z0-9.+-]{0,63}(?:; ?charset=utf-8)?",
    re.IGNORECASE,
)
_CONTENT_LENGTH_PATTERN = re.compile(r"[0-9]{1,12}")
# Protocol-bound: both qualifier clients ask for ``Accept-Encoding: identity``, so the body
# bytes the boundary scans are the bytes the client parses; no content decoder runs above it.
_ACCEPT_ENCODING = "identity"
_CONTENT_ENCODINGS = frozenset({_ACCEPT_ENCODING})
# Parser-bound: how much of an endpoint error body the boundary reads to find its fixed code.
_MAX_ERROR_BODY_BYTES = 64 * 1024
# Protocol-bound: the fixed text of the error body that replaces every endpoint error body.
_REFUSED_ERROR_MESSAGE = "The endpoint refused the request."
# Protocol-bound: fixed texts of transport refusals; none ever quotes the endpoint.
_REDIRECT_REFUSED = "the endpoint answered with a redirect, which the qualifier refuses"
_MALFORMED_RESPONSE = "the endpoint sent a malformed HTTP response"
_OVERSIZED_RESPONSE = "the endpoint's response body exceeds its bound"
_REFLECTED_RESPONSE = "the endpoint's response body carries the request credential"
_RESPONSE_TIMEOUT = "the endpoint did not answer within the request timeout"
_RECEIVE_FAILED = "the endpoint's response could not be read"
_CONNECT_TIMEOUT = "the endpoint did not accept the connection within the connect timeout"
_CONNECT_FAILED = "the endpoint could not be reached"
_TLS_VERIFICATION_FAILED = (
    "the endpoint's TLS certificate failed verification (CERTIFICATE_VERIFY_FAILED)"
)
_SEND_FAILED = "the request could not be sent to the endpoint"
_PLAINTEXT_REFUSED = "a keyed qualifier request requires HTTPS"
_TRACING_REFUSED = (
    "transport tracing is enabled: a keyed run refuses to start or send while httpcore or "
    "httpcore2 DEBUG logging is enabled (conservative operator policy)"
)
# Every fixed refusal text above; an inner transport error whose text is not one of these is
# reduced to its category's fixed text (``_transport_refusal``).
_FIXED_TRANSPORT_MESSAGES = frozenset(
    {
        _REDIRECT_REFUSED,
        _MALFORMED_RESPONSE,
        _OVERSIZED_RESPONSE,
        _REFLECTED_RESPONSE,
        _RESPONSE_TIMEOUT,
        _RECEIVE_FAILED,
        _CONNECT_TIMEOUT,
        _CONNECT_FAILED,
        _TLS_VERIFICATION_FAILED,
        _SEND_FAILED,
        _PLAINTEXT_REFUSED,
        _TRACING_REFUSED,
    }
)
# Protocol-bound: socket read size of the owned keyed transport (httpcore reads 64 KiB too).
_RECEIVE_CHUNK_BYTES = 64 * 1024
# Safety-bound: interim (1xx) responses the owned keyed transport accepts before the final head.
# A request never sends ``Expect``, so a real listener sends at most a few ``103 Early Hints``;
# an endless stream of them is a malformed response, not progress.
_MAX_INFORMATIONAL_RESPONSES = 8
# Protocol-bound: the connection-pool libraries the keyless clients use. Their DEBUG traces log
# the raw response head; keyed requests never pass through them (``_owned_https_transport``),
# and a keyed run still refuses to start or send while one of their loggers would emit DEBUG,
# as a conservative operator policy. The check only reads logging state; it never changes it.
_TRACING_LOGGER_ROOTS = ("httpcore", "httpcore2")
# Parser-bound limits of the typed service-info projection.
_MAX_INFO_INTEGER = 1 << 62
_MAX_INFO_NUMBER = 1e15
_MAX_INFO_ITEMS = 4_096
_MAX_INFO_REQUEST_IDS = 1_024
_MAX_GPU_ID = 99
# Protocol-bound: request identifiers the served listener mints (``images-edit-<uuid>``).
_SERVICE_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_INFO_INT = "int"
_INFO_NUMBER = "number"
_INFO_BOOL = "bool"
_INFO_OPTIONAL_INT = "int|null"
_INFO_OPTIONAL_NUMBER = "number|null"
_INFO_SIGNED_OPTIONAL_INT = "signed int|null"
# Protocol-bound: the typed shape of the served ``service-info`` document, from
# ``editor_service.create_editor_app`` and the snapshots it embeds. A listener that sends any
# other key or kind is refused; the qualifier persists nothing it did not type here.
_INFO_REQUIRED_KEYS = frozenset(
    {
        "schema_version",
        "request_schema_versions",
        "service",
        "status",
        "model_resident",
        "capabilities",
        "capacity",
        "active_endpoint_requests",
        "concurrency",
        "gpu_lease",
        "lifecycle",
        "images_edit",
        "recent_batches",
    }
)
_INFO_OPTIONAL_KEYS = frozenset(
    {
        "server_pid",
        "edit_source_orientation",
        "reference_max_concurrent_requests",
        # Present only when the listener declares the block / the FLUX global policy.
        "reference_generation",
        "global_edit",
        # Present when the listener has a signal front (S1/S6); typed, then dropped.
        "signals",
    }
)
# Protocol-bound: the ``signals`` block of ``SignalFront.info_block`` and its two sub-blocks.
# The capacity block is ``CapacitySnapshot`` plus the service's own extra keys; the editor
# declares none, so any other key is refused. The key sets are derived from the producers.
_INFO_SIGNALS_REQUIRED_KEYS = frozenset(
    {"protocol", "replicable", "local_stores", "capacity", "cold_start"}
)
_INFO_SIGNALS_CAPACITY_KEYS = frozenset(CapacitySnapshot.model_fields)
_INFO_SIGNALS_STORES = frozenset(get_args(StoreInterface))
_INFO_COLD_START_KEYS = frozenset(
    {
        "basis",
        "profile_sha256",
        "replica_id",
        "cold_starts_total",
        "seconds_last",
        "load_seconds_last",
        "load_scope",
    }
)
# Protocol-bound: the typed ``reference_generation`` advertisement
# (``reference_generation.reference_generation_advertisement``). The two limits are the
# listener's configured values, bounded by the protocol maxima, never a documented model limit.
_INFO_REFERENCE_GENERATION_SPEC: dict[str, Any] = {
    "capability": frozenset({REFERENCE_GENERATION_CAPABILITY}),
    "enabled": _INFO_BOOL,
    "path": frozenset({IMAGES_EDIT_PATH}),
    "max_reference_images": _INFO_INT,
    "max_total_pixels": _INFO_INT,
}
# Derived from the one ``GenerationSettings.mode`` Literal, never copied by hand.
_INFO_GENERATION_MODES = frozenset(get_args(GenerationSettings.model_fields["mode"].annotation))
_INFO_STATUSES = frozenset({"configured", "closed"})
_INFO_CAPACITY_SPEC: dict[str, Any] = {
    "max_image_bytes": _INFO_INT,
    "max_image_pixels": _INFO_INT,
    "max_request_body_bytes": _INFO_INT,
    "max_output_bytes": _INFO_INT,
    "max_queue_size": _INFO_INT,
    "max_batch_size": _INFO_INT,
    "max_concurrent_requests": _INFO_INT,
    "batch_window_seconds": _INFO_NUMBER,
    "request_deadline_seconds": _INFO_NUMBER,
    "worker_count": _INFO_INT,
    "worker_startup_timeout_seconds": _INFO_NUMBER,
    "shutdown_timeout_seconds": _INFO_NUMBER,
    "reference_evaluation_enabled": _INFO_BOOL,
    "reference_hard_limit": _INFO_INT,
    "reference_soft_limit": _INFO_INT,
    "reference_overflow_mode": frozenset({"strict", "warning"}),
    "max_total_reference_pixels": _INFO_INT,
}
_INFO_CONCURRENCY_SPEC: dict[str, Any] = dict.fromkeys(
    (
        "admitted",
        "completed",
        "rejected",
        "active_batches",
        "queue_depth",
        "worker_count",
        "max_active_batches",
        "max_batch_size",
    ),
    _INFO_INT,
)
_INFO_GPU_LEASE_SPEC: dict[str, Any] = {
    "mode": frozenset({"dedicated", "host_lease"}),
    "lease_timeout_seconds": _INFO_OPTIONAL_NUMBER,
    "waiting": _INFO_INT,
    "acquired_total": _INFO_INT,
    "timeouts_total": _INFO_INT,
    "conflicts_total": _INFO_INT,
}
_INFO_GPU_LEASE_LIST_KEYS = frozenset({"held_gpu_ids", "slot_gpu_ids"})
_INFO_WORKER_SPEC: dict[str, Any] = {
    "slot": _INFO_INT,
    "generation": _INFO_INT,
    "generations_reaped": _INFO_INT,
    "compute_child_alive": _INFO_BOOL,
    "compute_child_reaped": _INFO_BOOL,
    "cleanup_verified": _INFO_BOOL,
    "healthy": _INFO_BOOL,
    "termination_escalated": _INFO_BOOL,
    "io_worker_alive": _INFO_BOOL,
    "exit_code": _INFO_SIGNED_OPTIONAL_INT,
    "last_startup_seconds": _INFO_OPTIONAL_NUMBER,
    "last_inference_seconds": _INFO_OPTIONAL_NUMBER,
}
# The two free-text worker fields are required and typed, then dropped, never persisted.
_INFO_WORKER_DROPPED_KEYS = frozenset({"ownership", "exit_reason"})
_INFO_LIFECYCLE_KEYS = frozenset(
    {"ownership", "resource_envelope", "healthy", "cleanup_verified", "workers"}
)
_INFO_BATCH_KEYS = frozenset(
    {
        "slot",
        "request_ids",
        "started_monotonic",
        "ended_monotonic",
        "outcome",
        "admitted_monotonic",
    }
)


class ServiceInfoRefusedError(ImagesEditQualificationError, ValueError):
    """A served ``service-info`` reading was refused; the message names only the field."""


class ServiceInfoShapeError(ServiceInfoRefusedError):
    """A complete 200 document did not fit the typed projection; no retry can change that.

    A non-200 status or a truncated body stays a plain ``ServiceInfoRefusedError``: a
    listener that is still starting may answer that way, so the readiness loop retries it.
    """


def _refuse(field_name: str) -> NoReturn:
    raise ServiceInfoShapeError(f"service-info {field_name} is invalid")


def _base64_forms(raw: bytes) -> set[str]:
    """Spellings of ``raw`` in standard and URL-safe base64 at each of the three alignments."""

    forms: set[str] = set()
    for offset, lead in enumerate((0, 2, 3)):
        padded = b"\x00" * offset + raw + b"\x00\x00"
        for encoder in (base64.b64encode, base64.urlsafe_b64encode):
            encoded = encoder(padded).decode("ascii").rstrip("=")
            # The leading and trailing characters mix in the padding bytes; drop them.
            forms.add(encoded[lead:-4])
    return forms


def _credential_forms(secrets: Sequence[str]) -> tuple[str, ...]:
    """Lowercase spellings under which a reflected credential would still be recognizable."""

    forms: set[str] = set()
    for secret in secrets:
        for text in (secret, f"Bearer {secret}"):
            raw = text.encode("utf-8")
            forms.update(
                {
                    text,
                    text[::-1],
                    quote(text, safe=""),
                    raw.hex(),
                    "".join(f"%{byte:02x}" for byte in raw),
                }
            )
            forms.update(_base64_forms(raw))
    return tuple(sorted({form.lower() for form in forms if form}))


def _carries_credential(text: str, forms: Sequence[str]) -> bool:
    """Whether ``text`` holds the credential, or a percent-decoded copy of it, in any form."""

    if not forms:
        return False
    lowered, decoded = text.lower(), unquote(text).lower()
    return any(form in lowered or form in decoded for form in forms)


def _forwarded_headers(
    headers: Any,
    forms: Sequence[str],
    declared: Mapping[str, re.Pattern[str]] | None = None,
) -> list[tuple[str, str]] | None:
    """Keep the allowlisted response headers, or ``None`` when one of them is malformed.

    ``declared`` is the caller's extra allowlist (lowercase name -> full-match value
    pattern); a declared header must match its pattern and carry no credential, else the
    whole response is refused. The default (none) forwards the fixed set only.
    """

    kept: list[tuple[str, str]] = []
    for name, value in headers.multi_items():
        lowered = name.lower()
        if declared is not None and lowered in declared:
            if _carries_credential(value, forms) or declared[lowered].fullmatch(value) is None:
                return None
            kept.append((lowered, value))
        elif lowered == _REQUEST_ID_HEADER:
            usable = _REQUEST_ID_PATTERN.fullmatch(value) and not _carries_credential(value, forms)
            kept.append((lowered, value if usable else _UNRECOGNIZED_REQUEST_ID))
        elif lowered in _FORWARDED_RESPONSE_HEADERS:
            if _carries_credential(value, forms):
                return None
            if lowered == "content-type":
                valid = _CONTENT_TYPE_PATTERN.fullmatch(value) is not None
            elif lowered == "content-length":
                valid = _CONTENT_LENGTH_PATTERN.fullmatch(value) is not None
            else:
                valid = value.strip().lower() in _CONTENT_ENCODINGS
            if not valid:
                return None
            kept.append((lowered, value))
    return kept


def _transport_refusal(http: Any, error: BaseException) -> Exception:
    """A fresh fixed exception for a transport or body failure; it never holds ``error``.

    An error raised while the endpoint's head or body is parsed can quote the bytes the
    endpoint sent (``h11`` formats an illegal chunk-size line with its byte repr). Only the
    error's category survives: a fixed text of this module is kept, any other text becomes
    the category's fixed text. Callers raise the result after their handler has finished, so
    it has no cause and no context.
    """

    text = str(error) if isinstance(error, http.TransportError) else ""
    if isinstance(error, http.ConnectTimeout):
        kind: Any = http.ConnectTimeout
        fallback = _CONNECT_TIMEOUT
    elif isinstance(error, http.TimeoutException):
        kind, fallback = http.ReadTimeout, _RESPONSE_TIMEOUT
    elif isinstance(error, http.ConnectError):
        kind, fallback = http.ConnectError, _CONNECT_FAILED
    else:
        kind, fallback = http.TransportError, _MALFORMED_RESPONSE
    message = text if text in _FIXED_TRANSPORT_MESSAGES else fallback
    return kind(message)  # type: ignore[no-any-return]


def _close_quietly(stream: Any) -> None:
    try:
        stream.close()
    except Exception:  # closing an untrusted stream must not surface its error
        return


def _drain(http: Any, stream: Any, limit: int) -> tuple[bytes, Exception | None]:
    """Read the body (at most one receive chunk past ``limit``) and always close the stream.

    It never raises ``Exception``: a failure is returned as a fixed refusal
    (``_transport_refusal``) for the caller to raise, so neither this frame's partial body nor
    the original error reaches the raised exception. The stream is closed in ``finally``, so a
    cancellation (``KeyboardInterrupt`` or any other ``BaseException``) still releases it
    while it propagates.
    """

    received = bytearray()
    refusal: Exception | None = None
    try:
        try:
            for chunk in stream:
                received.extend(chunk)
                if len(received) > limit:
                    break
        except Exception as error:  # every body error is reduced to a category
            refusal = _transport_refusal(http, error)
    finally:
        try:
            stream.close()
        except Exception as error:
            refusal = refusal or _transport_refusal(http, error)
    if refusal is not None:
        return b"", refusal
    return bytes(received), None


def _json_strings(document: Any) -> Iterator[str]:
    """Every object key and string value of a document parsed with ``object_pairs_hook=list``.

    An object is a list of ``(key, value)`` tuples and an array a list, so every key of every
    object, duplicates included, is visited. The walk is iterative: depth is bounded by the
    parser alone.
    """

    pending: list[Any] = [document]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, list | tuple):
            pending.extend(item)


def _success_body_problem(body: bytes, limit: int, forms: Sequence[str]) -> str | None:
    """The fixed refusal for a success body the clients may not parse, or ``None``.

    The body must fit its bound, be strict UTF-8 without NUL (so ``json.loads`` can only
    decode it as the UTF-8 text scanned here, never as UTF-16 or UTF-32) and carry no
    spelling of the request credential. A keyed body (``forms`` not empty) must also be one
    JSON document, and every decoded key and string value is scanned too: JSON escapes
    (``\\uXXXX``, ``\\/``) rebuild text that the serialized bytes do not contain, and the
    clients parse exactly this document with the same ``json`` decoder.
    """

    if len(body) > limit:
        return _OVERSIZED_RESPONSE
    if b"\x00" in body:
        return _MALFORMED_RESPONSE
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return _MALFORMED_RESPONSE
    if _carries_credential(text, forms):
        return _REFLECTED_RESPONSE
    if not forms:
        return None
    try:
        document = loads_bounded(text, object_pairs_hook=list, max_depth=MAX_STORED_JSON_DEPTH)
    except (ValueError, RecursionError):
        return _MALFORMED_RESPONSE
    if any(_carries_credential(item, forms) for item in _json_strings(document)):
        return _REFLECTED_RESPONSE
    return None


def _qualification_error_code(value: object, forms: Sequence[str]) -> str:
    if (
        isinstance(value, str)
        and value in _QUALIFICATION_ERROR_CODES
        and not _carries_credential(value, forms)
    ):
        return value
    return _UNRECOGNIZED_ERROR_CODE


def _refused_error_body(raw: bytes, forms: Sequence[str] = ()) -> bytes:
    """Refuse excess depth; otherwise return a fixed allowlisted code or refusal sentinel."""

    try:
        document = (
            loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
            if len(raw) <= _MAX_ERROR_BODY_BYTES
            else None
        )
    except JsonDepthError:
        raise ServiceInfoRefusedError("error response nesting is invalid") from None
    except (ValueError, RecursionError):
        document = None
    error = document.get("error") if isinstance(document, dict) else None
    candidate = error.get("code") if isinstance(error, dict) else None
    code = _qualification_error_code(candidate, forms)
    return json.dumps({"error": {"code": code, "message": _REFUSED_ERROR_MESSAGE}}).encode("ascii")


def _transport_tracing_enabled() -> bool:
    """Whether any pool-library logger would emit a DEBUG trace (read-only, no mutation)."""

    names = set(_TRACING_LOGGER_ROOTS)
    names.update(
        name
        for name in tuple(logging.root.manager.loggerDict)
        if name.partition(".")[0] in _TRACING_LOGGER_ROOTS
    )
    return any(logging.getLogger(name).isEnabledFor(logging.DEBUG) for name in names)


def _boundary_transport(
    http: Any,
    inner: Any,
    secrets: Sequence[str],
    *,
    error_bodies: bool,
    max_body_bytes: int,
    declared_headers: Mapping[str, re.Pattern[str]] | None = None,
) -> Any:
    """Wrap ``inner`` so the endpoint's untrusted response is reduced before any library.

    The qualifier talks to a listener whose answer is untrusted text: it can echo the key it
    received. This transport sits between the wire transport and the client library, so the
    SDK, the HTTP client and every logger above it see only: an allowlisted header set, a
    ``x-request-id`` that is a plain identifier not carrying the credential, no reason phrase,
    and, for an error status, a fixed JSON body (``error_bodies=True``, the SDK client) or a
    fixed refusal (the service-info client). The whole body is read here, inside this call:
    a success body is forwarded only when it fits ``max_body_bytes``, is identity-encoded
    strict UTF-8 under no charset or ``utf-8``, and carries no spelling of the credential;
    a keyed body must also be one JSON document whose decoded keys and strings carry none.
    Every failure of the head or the body (redirect, malformed head, illegal chunk, truncated
    or oversized body, invalid encoding, timeout) is a fixed refusal raised outside any
    exception handler, so no credential-bearing exception is kept as a cause or context. The
    inner stream is closed on every exit, cancellation included. ``declared_headers`` is the
    caller's explicit extra response-header allowlist (lowercase name -> full-match value
    pattern, none by default); a name already in the fixed set is refused. ``http`` is
    ``httpx`` or ``httpx2``.
    """

    forms = _credential_forms(secrets)
    declared = {name.lower(): pattern for name, pattern in (declared_headers or {}).items()}
    fixed = _FORWARDED_RESPONSE_HEADERS | {_REQUEST_ID_HEADER}
    if declared.keys() & fixed:
        raise ValueError("a declared response header is already in the fixed set")

    class BoundaryTransport(http.BaseTransport):  # type: ignore[misc]
        def handle_request(self, request: Any) -> Any:
            if forms and _transport_tracing_enabled():
                raise http.TransportError(_TRACING_REFUSED)
            response: Any = None
            refusal: Exception | None = None
            try:
                response = inner.handle_request(request)
            except Exception as error:  # reduced to a fixed category below
                refusal = _transport_refusal(http, error)
            if refusal is not None:
                raise refusal
            status = response.status_code
            stream = response.stream
            headers: list[tuple[str, str]] | None = None
            if status < 300:
                try:
                    headers = _forwarded_headers(response.headers, forms, declared)
                except BaseException:
                    # Nothing owns the stream yet; release it before the error propagates.
                    _close_quietly(stream)
                    raise
            response = None
            if 300 <= status < 400:
                _close_quietly(stream)
                raise http.TransportError(_REDIRECT_REFUSED)
            if status >= 400:
                raw, refusal = _drain(http, stream, _MAX_ERROR_BODY_BYTES)
                if refusal is not None:
                    raise refusal
                if not error_bodies:
                    raise http.TransportError(f"the endpoint answered HTTP {status}")
                return http.Response(
                    status,
                    headers={"content-type": "application/json"},
                    content=_refused_error_body(raw, forms),
                )
            if headers is None:
                _close_quietly(stream)
                raise http.TransportError(_MALFORMED_RESPONSE)
            body, refusal = _drain(http, stream, max_body_bytes)
            if refusal is not None:
                raise refusal
            problem = _success_body_problem(body, max_body_bytes, forms)
            if problem is not None:
                del body
                raise http.TransportError(problem)
            # The length is the body's own; a stream (not ``content``) keeps raw iteration.
            kept = [(name, value) for name, value in headers if name != "content-length"]
            kept.append(("content-length", str(len(body))))
            return http.Response(status, headers=kept, stream=http.ByteStream(body))

        def close(self) -> None:
            inner.close()

    return BoundaryTransport()


class _TotalDeadlineError(TimeoutError):
    """The total deadline of one keyed exchange passed; it never carries endpoint data."""


def _remaining(deadline: float, phase: Any) -> float:
    """Seconds left before ``deadline``, capped by the phase timeout; raises once it passed."""

    left = deadline - time.monotonic()
    if left <= 0:
        raise _TotalDeadlineError
    return left if phase is None else min(left, float(phase))


def _open_connection(host: str, port: int, budget: Callable[[], float]) -> socket.socket:
    """Connect to the first resolved address that accepts; each attempt gets ``budget()``.

    ``socket.create_connection`` gives every resolved address the full timeout, so a name with
    several addresses could outlive the exchange's total deadline; here every attempt takes
    the remaining budget and an expired budget ends the loop. Name resolution itself is not
    bounded (an IP literal, as every loopback test endpoint, needs none). Every socket that
    does not connect is closed, also on a ``BaseException``.
    """

    timed_out = False
    for family, kind, proto, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(bounded_wait(budget()))
            sock.connect(address)
        except _TotalDeadlineError:
            sock.close()
            raise
        except OSError as error:
            sock.close()
            timed_out = isinstance(error, TimeoutError)
            continue
        except BaseException:
            sock.close()
            raise
        return sock
    if timed_out:
        raise TimeoutError("connect timed out")
    raise ConnectionError("no address accepted the connection")


def _owned_https_transport(http: Any, context: Any, *, total_timeout_seconds: float) -> Any:
    """The wire transport of keyed requests: one verified TLS connection per request.

    ``httpcore`` and ``httpcore2`` trace the raw response head to their DEBUG loggers before
    any wrapper sees it, and those loggers are process-wide state that another thread can
    enable at any moment, so no check made before a request can keep a keyed head out of
    them. Keyed requests therefore never pass through a pool library: this transport speaks
    HTTP/1.1 itself over ``socket`` and ``ssl`` with the pure ``h11`` parser, none of which
    logs. It verifies the peer with ``context`` (``client_verify``: ``CERT_REQUIRED`` and
    hostname checking), never uses a proxy and never follows anything.

    One exchange has one monotonic deadline, ``total_timeout_seconds`` after the request
    reaches this transport (the caller's configured timeout of that route). It bounds connect,
    the TLS handshake, every write, the head, at most ``_MAX_INFORMATIONAL_RESPONSES`` interim
    responses and every body read; each blocking call waits at most the lesser of the remaining
    deadline and its phase timeout from the request's ``timeout`` extension, so a listener
    that drips bytes inside each phase timeout still cannot outlive the deadline.

    The connection is owned by this call until the response stream takes it, and the stream
    closes it at the end of the body, on any error and on cancellation; every other exit of
    this call, ``BaseException`` included, closes it here. Every socket, TLS and parser failure
    becomes a fixed exception raised outside its handler. ``http`` is ``httpx`` or ``httpx2``.
    """

    if (
        not isinstance(context, ssl.SSLContext)
        or context.verify_mode != ssl.CERT_REQUIRED
        or not context.check_hostname
    ):
        raise ImagesEditQualificationError("a keyed transport needs a verifying TLS context")
    if (
        isinstance(total_timeout_seconds, bool)
        or not isinstance(total_timeout_seconds, int | float)
        or not math.isfinite(total_timeout_seconds)
        or total_timeout_seconds <= 0
    ):
        raise ImagesEditQualificationError("a keyed transport needs a finite positive deadline")
    total = float(total_timeout_seconds)

    def refusal_for(stage: str, error: BaseException) -> Exception:
        if isinstance(error, TimeoutError):
            if stage == "connect":
                return http.ConnectTimeout(_CONNECT_TIMEOUT)  # type: ignore[no-any-return]
            if stage == "send":
                return http.WriteTimeout(_RESPONSE_TIMEOUT)  # type: ignore[no-any-return]
            return http.ReadTimeout(_RESPONSE_TIMEOUT)  # type: ignore[no-any-return]
        if isinstance(error, ssl.SSLCertVerificationError):
            return http.ConnectError(_TLS_VERIFICATION_FAILED)  # type: ignore[no-any-return]
        if stage == "connect":
            return http.ConnectError(_CONNECT_FAILED)  # type: ignore[no-any-return]
        if stage == "send":
            return http.WriteError(_SEND_FAILED)  # type: ignore[no-any-return]
        if isinstance(error, OSError):
            return http.ReadError(_RECEIVE_FAILED)  # type: ignore[no-any-return]
        return http.RemoteProtocolError(_MALFORMED_RESPONSE)  # type: ignore[no-any-return]

    def next_event(sock: Any, connection: h11.Connection, deadline: float, phase: Any) -> Any:
        while True:
            # The deadline also bounds events h11 already holds in its buffer.
            _remaining(deadline, None)
            event = connection.next_event()
            if event is not h11.NEED_DATA:
                return event
            sock.settimeout(bounded_wait(_remaining(deadline, phase)))
            # An empty read is the end of the stream; h11 then decides if the body is complete.
            connection.receive_data(sock.recv(_RECEIVE_CHUNK_BYTES))

    def send(
        sock: Any, connection: h11.Connection, event: Any, deadline: float, phase: Any
    ) -> None:
        # ``SSLSocket.sendall`` restarts the timeout for every partial write, so the loop is
        # owned here and every write waits only for what is left of the deadline.
        pending = memoryview(connection.send(event) or b"")
        while len(pending):
            sock.settimeout(bounded_wait(_remaining(deadline, phase)))
            pending = pending[sock.send(pending) :]

    class OwnedResponseStream(http.SyncByteStream):  # type: ignore[misc]
        def __init__(
            self, sock: Any, connection: h11.Connection, deadline: float, phase: Any
        ) -> None:
            self._sock: Any = sock
            self._connection = connection
            self._deadline = deadline
            self._phase = phase

        def __iter__(self) -> Iterator[bytes]:
            try:
                while self._sock is not None:
                    event: Any = None
                    refusal: Exception | None = None
                    try:
                        event = next_event(
                            self._sock, self._connection, self._deadline, self._phase
                        )
                    except Exception as error:  # reduced to a fixed category
                        refusal = refusal_for("receive", error)
                    if refusal is not None:
                        raise refusal
                    if isinstance(event, h11.Data):
                        yield bytes(event.data)
                    elif isinstance(event, h11.EndOfMessage):
                        return
                    else:
                        raise http.RemoteProtocolError(_MALFORMED_RESPONSE)
            finally:
                # End of body, an error, an abandoned iteration or a cancellation.
                self.close()

        def close(self) -> None:
            sock, self._sock = self._sock, None
            if sock is not None:
                _close_quietly(sock)

    class OwnedHttpsTransport(http.BaseTransport):  # type: ignore[misc]
        def handle_request(self, request: Any) -> Any:
            deadline = time.monotonic() + total
            url = request.url
            if url.scheme != "https":
                raise http.UnsupportedProtocol(_PLAINTEXT_REFUSED)
            timeouts = request.extensions.get("timeout") or {}
            connect, write, read = (timeouts.get(name) for name in ("connect", "write", "read"))
            connection = h11.Connection(our_role=h11.CLIENT)
            sock: Any = None
            stream: Any = None
            try:
                event: Any = None
                refusal: Exception | None = None
                stage = "connect"
                try:
                    sock = _open_connection(
                        url.host, url.port or 443, lambda: _remaining(deadline, connect)
                    )
                    # The handshake waits at most the connect phase within the deadline.
                    sock.settimeout(bounded_wait(_remaining(deadline, connect)))
                    sock = context.wrap_socket(sock, server_hostname=url.host)
                    stage = "send"
                    head = h11.Request(
                        method=request.method,
                        target=url.raw_path,
                        headers=list(request.headers.raw),
                    )
                    send(sock, connection, head, deadline, write)
                    for chunk in request.stream:
                        send(sock, connection, h11.Data(data=chunk), deadline, write)
                    send(sock, connection, h11.EndOfMessage(), deadline, write)
                    stage = "receive"
                    event = next_event(sock, connection, deadline, read)
                    interim = 0
                    while isinstance(event, h11.InformationalResponse):
                        interim += 1
                        if interim > _MAX_INFORMATIONAL_RESPONSES:
                            event = None
                            break
                        event = next_event(sock, connection, deadline, read)
                except Exception as error:  # reduced to a fixed category below
                    refusal = refusal_for(stage, error)
                if refusal is None and not isinstance(event, h11.Response):
                    refusal = http.RemoteProtocolError(_MALFORMED_RESPONSE)
                if refusal is not None:
                    raise refusal
                owner = OwnedResponseStream(sock, connection, deadline, read)
                response = http.Response(
                    event.status_code,
                    headers=[(bytes(name), bytes(value)) for name, value in event.headers],
                    stream=owner,
                )
                stream = owner
                return response
            finally:
                # Until the response stream owns it, the connection is closed here on every
                # exit: a refusal, a ``KeyboardInterrupt`` or any other ``BaseException``.
                if stream is None and sock is not None:
                    _close_quietly(sock)

        def close(self) -> None:
            """Nothing is pooled: each response stream owns and closes its connection."""

    return OwnedHttpsTransport()


def _info_value(value: Any, kind: Any, field_name: str) -> Any:
    if isinstance(kind, frozenset):
        if not isinstance(value, str) or value not in kind:
            _refuse(field_name)
        return value
    if kind in {_INFO_OPTIONAL_INT, _INFO_OPTIONAL_NUMBER, _INFO_SIGNED_OPTIONAL_INT}:
        if value is None:
            return None
        kind = {
            _INFO_OPTIONAL_INT: _INFO_INT,
            _INFO_OPTIONAL_NUMBER: _INFO_NUMBER,
            _INFO_SIGNED_OPTIONAL_INT: "signed int",
        }[kind]
    if kind == _INFO_BOOL:
        if type(value) is not bool:
            _refuse(field_name)
        return value
    if kind in {_INFO_INT, "signed int"}:
        lowest = -_MAX_INFO_INTEGER if kind == "signed int" else 0
        if type(value) is not int or not lowest <= value <= _MAX_INFO_INTEGER:
            _refuse(field_name)
        return value
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not 0 <= value <= _MAX_INFO_NUMBER
    ):
        _refuse(field_name)
    return value


def _info_exact(
    value: Any, spec: Mapping[str, Any], field_name: str, *, extra: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """Return the typed fields of ``value`` after requiring its keys to be exactly the spec's."""

    if not isinstance(value, Mapping) or set(value) != set(spec) | extra:
        _refuse(field_name)
    return {key: _info_value(value[key], kind, f"{field_name}.{key}") for key, kind in spec.items()}


def _project_reference_generation(value: Any) -> dict[str, Any]:
    """Type the ``reference_generation`` advertisement; unknown keys or kinds are refused."""

    field_name = "reference_generation"
    if not isinstance(value, Mapping):
        _refuse(field_name)
    projected = _info_exact(
        value,
        _INFO_REFERENCE_GENERATION_SPEC,
        field_name,
        extra=frozenset({"declared_extension", "generation_mode"}),
    )
    if value["declared_extension"] != {CANVAS_FIELD: CANVAS_NONE}:
        _refuse(f"{field_name}.declared_extension")
    mode = value["generation_mode"]
    if mode is not None:
        mode = _info_value(mode, _INFO_GENERATION_MODES, f"{field_name}.generation_mode")
    # Decision 229 / R-235: the advertised count is the operator's validated profile value (FLUX
    # may exceed the documented four, Qwen is refused above its card at profile load), so the
    # served-info reader accepts any positive count the listener declares, as the profile did.
    if projected["max_reference_images"] < 1:
        _refuse(f"{field_name}.max_reference_images")
    if projected["max_total_pixels"] < 1:
        _refuse(f"{field_name}.max_total_pixels")
    projected["declared_extension"] = {CANVAS_FIELD: CANVAS_NONE}
    projected["generation_mode"] = mode
    return projected


def _project_global_edit(value: Any) -> dict[str, Any] | None:
    """Type the ``global_edit`` capability document: ``None`` or a validated capability model."""

    if value is None:
        return None
    try:
        capabilities = EditorCapabilities.model_validate(value)
    except ValueError:
        capabilities = None
    if capabilities is None:
        _refuse("global_edit")
    return capabilities.model_dump(mode="json")


def _info_gpu_ids(value: Any, field_name: str) -> list[int]:
    if not isinstance(value, list) or len(value) > _MAX_GPU_ID + 1:
        _refuse(field_name)
    ids = [_info_value(item, _INFO_INT, field_name) for item in value]
    if any(item > _MAX_GPU_ID for item in ids):
        _refuse(field_name)
    return ids


def _project_gpu_lease(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    projected = _info_exact(
        value, _INFO_GPU_LEASE_SPEC, "gpu_lease", extra=_INFO_GPU_LEASE_LIST_KEYS
    )
    projected["held_gpu_ids"] = _info_gpu_ids(value["held_gpu_ids"], "gpu_lease.held_gpu_ids")
    slots = value["slot_gpu_ids"]
    if not isinstance(slots, Mapping) or len(slots) > _MAX_GPU_ID + 1:
        _refuse("gpu_lease.slot_gpu_ids")
    projected["slot_gpu_ids"] = {}
    for key, ids in slots.items():
        if not isinstance(key, str) or not key.isascii() or not key.isdigit() or len(key) > 4:
            _refuse("gpu_lease.slot_gpu_ids")
        projected["slot_gpu_ids"][key] = _info_gpu_ids(ids, "gpu_lease.slot_gpu_ids")
    return projected


def _residency_approval_matches(mode: Any, approval: Any) -> bool:
    """A warm pool names its user approval; the unload-when-idle choice names none."""

    if mode != "warm_pool":
        return approval is None
    return (
        isinstance(approval, Mapping)
        and set(approval) == {"decision", "profile_label"}
        and isinstance(approval["decision"], str)
        and re.fullmatch(APPROVAL_DECISION_PATTERN, approval["decision"]) is not None
        and isinstance(approval["profile_label"], str)
        and re.fullmatch(WARM_PROFILE_LABEL_PATTERN, approval["profile_label"]) is not None
    )


def _check_residency(value: Any) -> None:
    """Validate the optional warm-pool residency block; evidence never carries it."""

    if (
        not isinstance(value, Mapping)
        or set(value) != {"mode", "approval", "warm_slots", "refusals", "evictions"}
        or value["mode"] not in ("unload_when_idle", "warm_pool")
        or not _residency_approval_matches(value["mode"], value["approval"])
        or not isinstance(value["warm_slots"], list)
        or len(value["warm_slots"]) > _MAX_INFO_ITEMS
        or not all(type(slot) is int for slot in value["warm_slots"])
    ):
        _refuse("lifecycle.residency")
    for name in ("refusals", "evictions"):
        counts = value[name]
        if (
            not isinstance(counts, Mapping)
            or len(counts) > _MAX_INFO_ITEMS
            or not all(isinstance(key, str) and type(item) is int for key, item in counts.items())
        ):
            _refuse("lifecycle.residency")


def _project_lifecycle(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) - {"residency"} != _INFO_LIFECYCLE_KEYS:
        _refuse("lifecycle")
    if "residency" in value:
        _check_residency(value["residency"])
    if value["ownership"] != "project_managed" or not (
        value["resource_envelope"] is None or isinstance(value["resource_envelope"], Mapping)
    ):
        _refuse("lifecycle")
    workers = value["workers"]
    if not isinstance(workers, list) or len(workers) > _MAX_INFO_ITEMS:
        _refuse("lifecycle.workers")
    projected_workers = []
    for item in workers:
        projected = _info_exact(
            item, _INFO_WORKER_SPEC, "lifecycle.workers", extra=_INFO_WORKER_DROPPED_KEYS
        )
        if not isinstance(item["ownership"], str) or not (
            item["exit_reason"] is None or isinstance(item["exit_reason"], str)
        ):
            _refuse("lifecycle.workers")
        projected_workers.append(projected)
    return {
        "healthy": _info_value(value["healthy"], _INFO_BOOL, "lifecycle.healthy"),
        "cleanup_verified": _info_value(
            value["cleanup_verified"], _INFO_BOOL, "lifecycle.cleanup_verified"
        ),
        "workers": projected_workers,
    }


def _project_batches(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > _MAX_INFO_ITEMS:
        _refuse("recent_batches")
    projected = []
    for batch in value:
        if not isinstance(batch, Mapping) or set(batch) != _INFO_BATCH_KEYS:
            _refuse("recent_batches")
        ids, admitted = batch["request_ids"], batch["admitted_monotonic"]
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= _MAX_INFO_REQUEST_IDS
            or not all(
                isinstance(item, str) and _SERVICE_REQUEST_ID_PATTERN.fullmatch(item)
                for item in ids
            )
            or not isinstance(admitted, list)
            or len(admitted) > _MAX_INFO_REQUEST_IDS
            or not isinstance(batch["outcome"], str)
        ):
            _refuse("recent_batches")
        projected.append(
            {
                "slot": _info_value(batch["slot"], _INFO_INT, "recent_batches.slot"),
                "request_ids": list(ids),
                "started_monotonic": _info_value(
                    batch["started_monotonic"], _INFO_NUMBER, "recent_batches.started_monotonic"
                ),
                "ended_monotonic": _info_value(
                    batch["ended_monotonic"], _INFO_NUMBER, "recent_batches.ended_monotonic"
                ),
                "outcome": _service_batch_outcome(batch["outcome"]),
                "admitted_monotonic": [
                    _info_value(item, _INFO_NUMBER, "recent_batches.admitted_monotonic")
                    for item in admitted
                ],
            }
        )
    return projected


def _project_images_edit(value: Any, capabilities: EditorCapabilities) -> dict[str, Any] | None:
    """Rebuild the advertised endpoint from its two route settings and the typed capability."""

    if value is None:
        return None
    from .images_edit_endpoint import ImagesEditEndpointConfig

    fields = value.get("extension_fields") if isinstance(value, Mapping) else None
    mask_encoding = value.get("mask_encoding") if isinstance(value, Mapping) else None
    if (
        not isinstance(fields, list)
        or len(fields) > len(_EXTENSION_FIELDS)
        or not all(isinstance(item, str) for item in fields)
        or not isinstance(mask_encoding, str)
    ):
        _refuse("images_edit")
    try:
        rebuilt: dict[str, Any] | None = ImagesEditEndpointConfig(
            mask_encoding=mask_encoding,  # type: ignore[arg-type]
            extension_fields=frozenset(fields),
        ).advertisement(capabilities)
    except ValueError:
        rebuilt = None
    if rebuilt is None or rebuilt != value:
        _refuse("images_edit")
    return rebuilt


def _project_signals_capacity(value: Any) -> None:
    """Type the ``signals.capacity`` block: exactly ``CapacitySnapshot``'s fields, strict."""

    field_name = "signals.capacity"
    if not isinstance(value, Mapping) or set(value) != _INFO_SIGNALS_CAPACITY_KEYS:
        _refuse(field_name)
    try:
        CapacitySnapshot.model_validate(dict(value))
    except ValueError:
        _refuse(field_name)
    for key, item in value.items():
        if type(item) is int:
            _info_value(item, _INFO_INT, f"{field_name}.{key}")
        elif type(item) is float:
            _info_value(item, _INFO_NUMBER, f"{field_name}.{key}")


def _project_signals_cold_start(value: Any) -> None:
    """Type the ``signals.cold_start`` reading (``ColdStartReading.wire``): exact keys."""

    field_name = "signals.cold_start"
    if not isinstance(value, Mapping) or set(value) != _INFO_COLD_START_KEYS:
        _refuse(field_name)
    digest, replica, scope = value["profile_sha256"], value["replica_id"], value["load_scope"]
    if (
        value["basis"] != COLD_START_BASIS
        or not (digest is None or (isinstance(digest, str) and _SHA256.fullmatch(digest)))
        or not (isinstance(replica, str) and _REPLICA_ID.fullmatch(replica))
        or not (scope is None or (isinstance(scope, str) and _SCOPE.fullmatch(scope)))
    ):
        _refuse(field_name)
    _info_value(value["cold_starts_total"], _INFO_INT, f"{field_name}.cold_starts_total")
    for key in ("seconds_last", "load_seconds_last"):
        _info_value(value[key], _INFO_OPTIONAL_NUMBER, f"{field_name}.{key}")


def _project_signals(value: Any) -> None:
    """Validate the ``signals`` block against its closed schema; nothing of it is kept.

    The block is typed and then dropped (the reports bind capacity, lifecycle and batches
    through their own blocks). An unknown key, kind or shape at any level is refused, so a
    producer's next wire change fails here by field name instead of passing through.
    """

    if not isinstance(value, Mapping):
        _refuse("signals")
    keys = set(value)
    if not (
        _INFO_SIGNALS_REQUIRED_KEYS <= keys <= _INFO_SIGNALS_REQUIRED_KEYS | {"demand_waiting"}
    ):
        _refuse("signals")
    stores = value["local_stores"]
    if (
        value["protocol"] != SERVICE_SIGNALS_PROTOCOL
        or type(value["replicable"]) is not bool
        or not isinstance(stores, list)
        or not all(isinstance(item, str) and item in _INFO_SIGNALS_STORES for item in stores)
        or len(set(stores)) != len(stores)
        or value["replicable"] == bool(stores)
    ):
        _refuse("signals")
    if value["capacity"] is not None:
        _project_signals_capacity(value["capacity"])
    _project_signals_cold_start(value["cold_start"])
    if "demand_waiting" in value:
        demand = value["demand_waiting"]
        if not isinstance(demand, Mapping) or not set(demand) <= set(DEMAND_SERVICES):
            _refuse("signals.demand_waiting")
        for key, count in demand.items():
            _info_value(count, _INFO_INT, f"signals.demand_waiting.{key}")


def project_service_info(info: Mapping[str, Any], *, secrets: Sequence[str] = ()) -> dict[str, Any]:
    """Project an untrusted ``service-info`` document onto the typed fields the qualifier uses.

    Every persisted value is a boolean, a bounded number, a member of a fixed set, an
    identifier of a fixed grammar or the value of a validated project model; no endpoint text
    is copied through. Unknown keys and invalid kinds are refused with a fixed message that
    names only the field. A reflected credential, in any spelling ``_credential_forms``
    knows, makes the whole document refused. The result keeps the keys the qualifier, its
    report and its evidence consumers read. The ``signals`` block, when present, is validated
    against its closed schema and not kept.
    """

    if not isinstance(info, Mapping):
        _refuse("document")
    keys = set(info)
    if (
        not keys.issuperset(_INFO_REQUIRED_KEYS)
        or not keys <= _INFO_REQUIRED_KEYS | _INFO_OPTIONAL_KEYS
    ):
        _refuse("document")
    versions = info["request_schema_versions"]
    if (
        info["schema_version"] != "0.1"
        or info["service"] != "local-editor"
        or not isinstance(versions, list)
        or not versions
        or not all(item in {"0.1", "0.2"} for item in versions)
    ):
        _refuse("schema")
    try:
        capabilities = EditorCapabilities.model_validate(info["capabilities"])
    except ValueError:
        capabilities = None
    if capabilities is None:
        _refuse("capabilities")
    projected: dict[str, Any] = {
        "status": _info_value(info["status"], _INFO_STATUSES, "status"),
        "model_resident": _info_value(info["model_resident"], _INFO_BOOL, "model_resident"),
        "capabilities": capabilities.model_dump(mode="json"),
        "capacity": _info_exact(info["capacity"], _INFO_CAPACITY_SPEC, "capacity"),
        "active_endpoint_requests": _info_value(
            info["active_endpoint_requests"], _INFO_INT, "active_endpoint_requests"
        ),
        "concurrency": _info_exact(info["concurrency"], _INFO_CONCURRENCY_SPEC, "concurrency"),
        "gpu_lease": _project_gpu_lease(info["gpu_lease"]),
        "lifecycle": _project_lifecycle(info["lifecycle"]),
        "images_edit": _project_images_edit(info["images_edit"], capabilities),
        "recent_batches": _project_batches(info["recent_batches"]),
    }
    if "server_pid" in info:
        projected["server_pid"] = _info_value(info["server_pid"], _INFO_INT, "server_pid")
    if "edit_source_orientation" in info:
        from image_correction.editor_source_media import EditSourceOrientation

        # The listener exposes its policy. The existing report schema binds configuration.
        _info_value(
            info["edit_source_orientation"],
            frozenset(get_args(EditSourceOrientation)),
            "edit_source_orientation",
        )
    if "reference_max_concurrent_requests" in info:
        projected["reference_max_concurrent_requests"] = _info_value(
            info["reference_max_concurrent_requests"],
            _INFO_INT,
            "reference_max_concurrent_requests",
        )
    if "reference_generation" in info:
        projected["reference_generation"] = _project_reference_generation(
            info["reference_generation"]
        )
    if "global_edit" in info:
        projected["global_edit"] = _project_global_edit(info["global_edit"])
    reflected = json.dumps(projected, sort_keys=True)
    if "signals" in info:
        _project_signals(info["signals"])
        # The dropped block is still scanned: a reflected credential refuses the document.
        reflected += json.dumps(info["signals"], sort_keys=True)
    if _carries_credential(reflected, _credential_forms(secrets)):
        _refuse("document")
    return projected


def _probe_secrets(probe: EndpointProbe) -> tuple[str, ...]:
    """The credential a keyed (B3) probe sends; a keyless loopback probe holds none."""

    return () if probe.tls_ca_bundle is None else (probe.api_key,)


def served_report_views(
    before: Mapping[str, Any], after: Mapping[str, Any], *, secrets: Sequence[str] = ()
) -> dict[str, Any]:
    """The service-derived fields a report may carry, re-typed from the readings it holds.

    The runner persists these and nothing else of the service's answers. Each field is
    validated again here, so a reading that carries more than ``project_service_info`` kept
    (a replaced fetch, a changed projection) fails closed instead of reaching the report.
    """

    try:
        capabilities = EditorCapabilities.model_validate(before.get("capabilities"))
    except ValueError:
        capabilities = None
    if capabilities is None:
        _refuse("capabilities")
    lifecycle: Any = after.get("lifecycle")
    persisted = _info_exact(
        lifecycle,
        {"healthy": _INFO_BOOL, "cleanup_verified": _INFO_BOOL},
        "lifecycle",
        extra=frozenset({"workers"}),
    )
    workers = lifecycle["workers"]
    if not isinstance(workers, list) or len(workers) > _MAX_INFO_ITEMS:
        _refuse("lifecycle.workers")
    persisted["workers"] = [
        _info_exact(item, _INFO_WORKER_SPEC, "lifecycle.workers") for item in workers
    ]
    views = {
        "served": {
            "capabilities": capabilities.model_dump(mode="json"),
            "capacity": _info_exact(before.get("capacity"), _INFO_CAPACITY_SPEC, "capacity"),
            "images_edit": _project_images_edit(before.get("images_edit"), capabilities),
            "gpu_lease": _project_gpu_lease(before.get("gpu_lease")),
            # Every reading that named its serving process was checked against the job.
            "server_pid_checked": "server_pid" in before,
        },
        "scheduler_after": _info_exact(
            after.get("concurrency"), _INFO_CONCURRENCY_SPEC, "concurrency"
        ),
        "lifecycle_after": persisted,
    }
    if _carries_credential(json.dumps(views, sort_keys=True), _credential_forms(secrets)):
        _refuse("document")
    return views


def _checked_json(document: Mapping[str, Any], secrets: Sequence[str]) -> bytes:
    """Serialize a record only if it carries the service credential in no known spelling."""

    encoded = _json_bytes(document)
    if _carries_credential(encoded.decode("utf-8"), _credential_forms(secrets)):
        raise ImagesEditQualificationError("a qualification record would carry the credential")
    return encoded


def fetch_service_info(
    service_base_url: str, timeout_seconds: float, *, probe: EndpointProbe | None = None
) -> dict[str, Any]:
    """Read bounded service-info and return its typed projection.

    In B3 mode the read uses the qualifier's own TLS bundle and key over the owned keyed
    transport, which never passes the listener's answer to a pool library's logger. The client
    sits on the boundary transport, so a redirect, an error status or a malformed body is a
    fixed transport refusal and no response head or body of the listener reaches an
    exception, a log record or the result.
    """

    headers = {"Accept-Encoding": _ACCEPT_ENCODING}
    bundle = None if probe is None else probe.tls_ca_bundle
    secrets: tuple[str, ...] = ()
    if bundle is not None:
        if urlsplit(service_base_url).scheme != "https":
            raise ImagesEditQualificationError("test service-info requires HTTPS")
        assert probe is not None
        # Protocol-bound: service-info uses project-editor raw-key authentication;
        # the Images Edit SDK uses Bearer authentication on its separate endpoint.
        headers["Authorization"] = probe.api_key
        secrets = (probe.api_key,)
    # A keyed read's total deadline is this read's configured timeout (the runner passes the
    # teardown budget), the same value as its per-phase timeouts.
    inner = (
        httpx.HTTPTransport(verify=client_verify(None), trust_env=False)
        if bundle is None
        else _owned_https_transport(
            httpx, client_verify(bundle), total_timeout_seconds=timeout_seconds
        )
    )
    transport = _boundary_transport(
        httpx, inner, secrets, error_bodies=False, max_body_bytes=MAX_SERVICE_INFO_BYTES
    )
    with (
        httpx.Client(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=bounded_wait(timeout_seconds),
        ) as client,
        client.stream("GET", f"{service_base_url}/service-info", headers=headers) as response,
    ):
        if response.status_code != 200:
            raise ServiceInfoRefusedError("service-info is invalid")
        payload = bytearray()
        for chunk in response.iter_raw(chunk_size=65_536):
            payload.extend(chunk)
            if len(payload) > MAX_SERVICE_INFO_BYTES:
                raise ServiceInfoRefusedError("service-info exceeded its protocol bound")
    try:
        result = loads_bounded(payload, max_depth=MAX_STORED_JSON_DEPTH)
    except JsonDepthError:
        raise ServiceInfoRefusedError("service-info is invalid") from None
    except (ValueError, RecursionError):
        result = None
    if not isinstance(result, dict):
        raise ServiceInfoRefusedError("service-info is invalid")
    return project_service_info(result, secrets=secrets)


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
                "served scheduler did not settle: " + ", ".join(failures),
                failed_check=QualificationCheck(failures[0]),
            )
        time.sleep(bounded_wait(poll_seconds))


def _openai_client(probe: EndpointProbe, *, _inner_transport: Any = None) -> Any:
    """Build the SDK client over the response boundary; ``_inner_transport`` is a test seam."""

    import httpx2
    import openai
    from openai import DefaultHttpxClient, OpenAI

    if f"openai-{openai.__version__}" != OPENAI_SDK_REVISION:
        raise ImagesEditQualificationError("installed OpenAI SDK revision is not the pinned one")
    reject_ambient_openai_configuration()
    # The verifying TLS context belongs to the inner transport: a client built over an explicit
    # transport ignores its own ``verify`` argument. A keyed probe uses the owned transport,
    # which never hands the listener's answer to a pool library's logger.
    if _inner_transport is not None:
        inner = _inner_transport
    elif probe.tls_ca_bundle is None:
        inner = httpx2.HTTPTransport(
            verify=client_verify(None),
            trust_env=False,
            limits=openai.DEFAULT_CONNECTION_LIMITS,
        )
    else:
        # A keyed edit's total deadline is the binding's ``request_timeout_seconds``, the
        # same value the client and ``_call_edit`` use as the per-phase timeout.
        inner = _owned_https_transport(
            httpx2,
            client_verify(probe.tls_ca_bundle),
            total_timeout_seconds=probe.request_timeout_seconds,
        )
    boundary = _boundary_transport(
        httpx2,
        inner,
        () if probe.tls_ca_bundle is None else (probe.api_key,),
        error_bodies=True,
        # The binding's whole-response byte budget, as the correction adapter applies it.
        max_body_bytes=probe.max_response_bytes,
    )
    return OpenAI(
        api_key=probe.api_key,
        admin_api_key="",
        organization="",
        project="",
        webhook_secret="",
        base_url=probe.base_url,
        timeout=bounded_wait(probe.request_timeout_seconds),
        max_retries=0,
        default_headers={"Accept-Encoding": _ACCEPT_ENCODING},
        default_query={},
        http_client=DefaultHttpxClient(follow_redirects=False, trust_env=False, transport=boundary),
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
        code = _qualification_error_code(error.code, _credential_forms(_probe_secrets(probe)))
        return error.status_code, code, None, time.monotonic() - started
    elapsed = time.monotonic() - started
    data = getattr(response, "data", None)
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0].b64_json, str):
        raise ImagesEditQualificationError("endpoint response is not one base64 image")
    encoded = data[0].b64_json
    if len(encoded) > probe.max_response_bytes:
        raise ImagesEditQualificationError("endpoint response exceeds the binding bound")
    # A decoder error can quote the endpoint's text (``b64decode`` of a non-ASCII string keeps a
    # ``UnicodeEncodeError`` holding it as context), so each fixed error is raised after its
    # handler has finished: no cause, no context, nothing of the endpoint's text.
    candidate: bytes | None = None
    try:
        candidate = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        candidate = None
    if candidate is None:
        raise ImagesEditQualificationError("endpoint response is not base64")
    header: EncodedImageHeader | None = None
    try:
        header = read_encoded_image_header(candidate, max_image_pixels=probe.max_image_pixels)
    except ValueError:
        header = None
    if header is None:
        raise ImagesEditQualificationError("endpoint candidate is not an image")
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
    fixture = probe.fixture_plan
    requirement, keep, region, edit = (
        f"{fixture.reference_case_id}-{name}" for name in ("requirement", "keep", "region", "edit")
    )
    source = _image_payload(
        f"{fixture.reference_case_id}-source", ImageRole.SOURCE, probe.source, width, height
    )
    references = []
    for index, data in enumerate(probe.references):
        header = read_encoded_image_header(data, max_image_pixels=probe.max_image_pixels)
        references.append(
            EditorReferenceBinding(
                reference_id=f"{fixture.reference_case_id}-reference-{index}",
                image=_image_payload(
                    f"{fixture.reference_case_id}-reference-image-{index}",
                    ImageRole.REFERENCE,
                    data,
                    header.width,
                    header.height,
                ),
                role=ReferenceRole.ILLUSTRATION,
                role_description=fixture.role_description,
                requirement_ids=(requirement,),
                edit_ids=(edit,),
                region_ids=(region,),
                allowed_transfers=fixture.allowed_transfers,
                do_not_transfer=fixture.do_not_transfer,
                subject=fixture.subject,
            )
        )
    native_mask = None
    if probe.native_mask:
        mask = wire_mask(
            "binary", width, height, partial_box(width, height, fixture_plan=probe.fixture_plan)
        )
        native_mask = NativeMaskBinding(
            image=_image_payload(
                f"{fixture.reference_case_id}-mask", ImageRole.NATIVE_MASK, mask, width, height
            ),
            region_ids=(region,),
            edit_ids=(edit,),
        )
    return EditRequest(
        schema_version="0.2",
        request_id=fixture.reference_case_id,
        plan_id=f"{fixture.reference_case_id}-plan",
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
            PreservationBinding(
                preservation_id=keep, text=fixture.preservation_text, mandatory=True
            ),
        ),
        regions=(
            RegionBinding(
                region_id=region,
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=(requirement,),
                edit_ids=(edit,),
                source_sha256=source.descriptor.sha256,
                description=fixture.region_description,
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
    if projection not in _REFERENCE_PROJECTIONS:
        raise ImagesEditQualificationError("reference prompt projection is not exercised here")
    try:
        request = reference_case_request(probe, capabilities)
        if projection == FLUX_REFERENCE_PROMPT_PROJECTION:
            return compile_flux_reference_instruction(request)
        return compile_qwen_indexed_instruction(
            request, reference_tag_style=probe.reference_tag_style
        ).text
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
            "partial": wire_mask(
                probe.mask_encoding,
                width,
                height,
                partial_box(width, height, fixture_plan=probe.fixture_plan),
            ),
            "geometry": wire_mask(
                probe.mask_encoding,
                width // probe.fixture_plan.invalid_geometry_divisor,
                height // probe.fixture_plan.invalid_geometry_divisor,
                (
                    0,
                    0,
                    width // probe.fixture_plan.invalid_geometry_divisor,
                    height // probe.fixture_plan.invalid_geometry_divisor,
                ),
            ),
        }
        edit_mask: bytes | None = masks["partial"]
    else:
        # One valid PNG mask part, only to prove an instruction-only route refuses it.
        masks = {
            "refused": wire_mask(
                "openai_alpha",
                width,
                height,
                partial_box(width, height, fixture_plan=probe.fixture_plan),
            )
        }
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
    overflow = tuple(
        overflow_reference(probe.fixture_plan) for _ in range(probe.served_reference_limit + 1)
    )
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
            {
                "mask": edit_mask,
                "size": f"{width // probe.fixture_plan.invalid_geometry_divisor}x"
                f"{height // probe.fixture_plan.invalid_geometry_divisor}",
            },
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
        references = tuple(
            uniform_png(width, height, fill=probe.fixture_plan.uniform_probe_fill)
            for width, height in sizes
        )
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
    qualification: QualificationCriteria,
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
            # R3-A1: the exact sent text and its image tag convention.
            "text": reference_prompt,
            "reference_tag_style": probe.reference_tag_style,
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
        mixed_references = mixed_reference_inputs(probe)
        if mixed_references:
            mixed_prompt = reference_case_prompt(
                replace(probe, references=mixed_references), served
            )
            edits.append(
                (
                    MIXED_REFERENCE_CASE,
                    edit_mask,
                    {"seed": probe.seed},
                    mixed_references,
                    mixed_prompt,
                )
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
                if name == MIXED_REFERENCE_CASE:
                    case.update(mixed_reference_case_fields(probe, references))
            require_candidate(
                probe,
                metrics,
                full_mask=name == "full",
                qualification=qualification,
            )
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
            require_candidate(
                probe,
                metrics,
                qualification=qualification,
            )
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
            barrier.wait(timeout=bounded_wait(probe.request_timeout_seconds))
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
        thread.join(
            timeout=bounded_wait(probe.request_timeout_seconds + probe.settle_timeout_seconds)
        )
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
        required |= {"reference_too_large", "reference_size_not_multiple"}
        if plan_binding.reference_size_policy == "one_size":
            required.add("reference_geometry_mismatch")
        elif plan_binding.reference_size_policy == "per_reference" and references >= 2:
            # Decision 449: a per_reference route must prove the mixed-size acceptance case.
            required.add(MIXED_REFERENCE_CASE)
    if not required.issubset(names):
        raise ImagesEditQualificationError("the exercise is missing a required case")
    if MIXED_REFERENCE_CASE in required:
        # The listener's geometry is the case's own record here; the report loader compares it
        # with the listener settings (``validate_served_report``).
        recorded = next(case for case in exercise.cases if case["case"] == MIXED_REFERENCE_CASE)
        try:
            require_mixed_reference_case(
                exercise.cases,
                size_multiple=recorded.get("size_multiple"),
                cap=recorded.get("listener_reference_cap"),
            )
        except ValueError as error:
            raise ImagesEditQualificationError(str(error)) from error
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
    family = family_for_variant(plan_binding.model_variant)
    if family is not None and (
        plan_binding.prompt_contract is None
        or capabilities.prompt_contract != plan_binding.prompt_contract
        or plan_binding.prompt_projection not in capabilities.prompt_projections
        or (family.reference_tags and plan_binding.reference_tag_style is None)
    ):
        raise ImagesEditQualificationError("listener prompt capability differs")
    if projection != (plan_binding.prompt_projection if references else None):
        # Decision 54: the evidence names the projection its reference edit exercised.
        raise ImagesEditQualificationError("exercised reference prompt projection differs")
    try:
        return OpenAIImagesEditCapabilityEvidence(
            reference_manifest_required=plan_binding.reference_manifest_required,
            evidence_revision=(
                "openai_images_edit_probe_v4"
                if family is None
                else family.current_evidence_revision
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
            prompt_projection=None if family is None else plan_binding.prompt_projection,
            prompt_contract=plan_binding.prompt_contract,
            reference_tag_style=plan_binding.reference_tag_style,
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
        _recompute_reported_resource_envelope(local, base.resource_envelope)
        backend = flux2_backend_config(paths.root, bundle, local)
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
        *,
        stop_timeout_seconds: float,
    ) -> None:
        self._gpu_ids = gpu_ids
        self._owned_ids = owned_ids
        self._interval = interval_seconds
        self._stop_timeout = stop_timeout_seconds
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
        self._thread.join(timeout=bounded_wait(self._stop_timeout))
        if self._thread.is_alive():
            raise ImagesEditQualificationError(
                "resource sampler exceeded its configured teardown budget"
            )

    def _run(self) -> None:
        while not self._stop.wait(bounded_wait(self._interval)):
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
        raise ImagesEditQualificationError(
            "GPU sample is unavailable", failed_check=QualificationCheck.RESOURCE_SAMPLING
        )
    return boards


def _gpu_returned(
    baseline: Sequence[Mapping[str, Any]],
    after: Sequence[Mapping[str, Any]],
    *,
    qualification: QualificationCriteria,
) -> bool:
    before = {item["index"]: item for item in baseline}
    current = {item["index"]: item for item in after}
    return before.keys() == current.keys() and all(
        current[index]["name"] == item["name"]
        and current[index]["driver_version"] == item["driver_version"]
        and current[index]["memory_used_mib"]
        <= item["memory_used_mib"] + qualification.vram_return_tolerance_mib
        for index, item in before.items()
    )


def port_is_free(port: int, timeout_seconds: float, *, host: str = "127.0.0.1") -> bool:
    """Return True only when a loopback TCP connection to ``port`` is actively refused.

    A timeout or any other error is an unknown state and counts as in use (fail closed).
    Windows reports a refused loopback connection only after about two seconds of SYN
    retries, so callers pass the teardown budget rather than a short poll interval.
    """

    return _probe_port(port, timeout_seconds, host=host) == "refused"


def _probe_port(port: int, timeout_seconds: float, *, host: str = "127.0.0.1") -> str:
    """Classify one loopback connect as ``refused``, ``accepted`` or an error class name."""

    try:
        with socket.create_connection((host, port), timeout=bounded_wait(timeout_seconds)):
            return "accepted"
    except ConnectionRefusedError:
        return "refused"
    except OSError as error:
        return type(error).__name__


def wait_for_port_release(
    port: int, timeout_seconds: float, poll_seconds: float, *, host: str = "127.0.0.1"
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
        last = _probe_port(port, max(remaining, poll_seconds), host=host)
        if last == "refused":
            return True, attempts, last
        if time.monotonic() + poll_seconds >= deadline:
            return False, attempts, last
        time.sleep(bounded_wait(poll_seconds))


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

    # The same typed views the report persists: a reading that carries more fails here.
    served_report_views(
        exercise.service_info_before,
        exercise.service_info_after,
        secrets=_probe_secrets(plan.probe),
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
        raise ImagesEditQualificationError(
            "final idle check failed: " + ", ".join(strict),
            failed_check=QualificationCheck(strict[0]),
        )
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


def _require_plan_security(
    resolved: ResolvedRuntimeSettings, plan: ImagesEditQualificationPlan
) -> dict[str, Any] | None:
    """Revalidate the actual transport against current B3 credentials before use."""

    if not isinstance(plan, ImagesEditQualificationPlan):
        raise ImagesEditQualificationError("qualification requires a validated plan")
    current = loopback_served_security_report(resolved, plan.binding, plan.local)
    if current != plan.security_report:
        raise ImagesEditQualificationError("test security identity changed since planning")
    if current is None:
        if plan.probe.tls_ca_bundle is not None:
            raise ImagesEditQualificationError("normal qualification cannot use test TLS")
        return None
    selected_binding, selected_local = select_served_binding(resolved.settings, plan.route_id)
    if selected_binding != plan.binding or selected_local != plan.local:
        raise ImagesEditQualificationError("test qualification plan differs from the profile")
    expected_bundle = resolve_ca_bundle(
        resolved.project_paths,
        plan.binding.tls_ca_bundle_file,
        forbidden_secret_root=resolved.service_credential_root,
    )
    if (
        plan.probe.tls_ca_bundle != expected_bundle
        or hashlib.sha256(plan.probe.api_key.encode("utf-8")).hexdigest()
        != current["consumer"]["service_key_sha256"]
        or plan.probe.base_url != current["consumer"]["base_url"]
        or plan.service_base_url != current["producer"]["base_url"]
    ):
        raise ImagesEditQualificationError("test qualification transport differs from its identity")
    return current


def run_images_edit_qualification(
    resolved: ResolvedRuntimeSettings,
    plan: ImagesEditQualificationPlan,
    *,
    config_path: Path,
    mode: ServedQualificationMode = MICRO_BATCH_MODE,
) -> dict[str, Any]:
    """Run the owned endpoint, publish the report and evidence, and return a summary."""

    security_report = _require_plan_security(resolved, plan)
    if security_report is not None and _transport_tracing_enabled():
        raise ImagesEditQualificationError(_TRACING_REFUSED)
    if sys.platform not in {"win32", "linux"}:
        raise ImagesEditQualificationError(
            "live Images Edit qualification needs Windows Job or Linux subreaper ownership "
            "of editor-serve"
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
    assert local.service is not None
    if not port_is_free(plan.port, plan.teardown_timeout_seconds, host=local.service.bind_host):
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
    misses = MissedSamples(plan.qualification.max_consecutive_missed_samples)
    baseline = required_sample(
        lambda: _gpu_boards(plan.gpu_ids),
        misses,
        ImagesEditQualificationError,
        poll_seconds=plan.probe.poll_seconds,
    )
    plan.output_directory.mkdir(parents=False, exist_ok=False)
    output = plan.output_directory
    job: WindowsJob | None = None
    process: WindowsOwnedProcess | LinuxOwnedProcess | None = None
    sampler: _Sampler | None = None
    # Filled case by case, so a failing run still records what it measured (QA P3-2).
    exercise = ExerciseResult()
    exercised = False
    failure: BaseException | None = None
    startup_phase: StartupPhase | None = None
    reaped = tree_reaped = endpoint_gone = False
    try:
        if sys.platform == "win32":
            job = WindowsJob()
        argv = [
            str(project_editor_python(paths.root)),
            "-m",
            "image_correction.owned_service_diagnostics",
            "--log",
            str(output / SERVER_LOG_NAME),
            *(["--require-test-security"] if security_report is not None else []),
            "editor-serve",
            "--project-root",
            str(paths.root),
            "--config",
            str(config_file),
            "--service-id",
            plan.service_id,
        ]
        child_env = {
            **project_editor_environment(process_config),
            # The diagnostics child refuses code other than this package root.
            **child_origin_environment(),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        owned_ids: Callable[[], tuple[int, ...]]
        if job is not None:
            process = job.spawn_project_python(
                project_root=paths.root,
                argv=argv,
                cwd=paths.root,
                env=child_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_creation_flags(),
                cleanup_timeout_seconds=plan.teardown_timeout_seconds,
            )
            owned_ids = job.process_ids
        else:
            # The guardian is a subreaper: it owns every descendant, also after a double
            # fork, and keeps ownership until the kernel reports ECHILD. The served editor
            # launches lease-holding compute guardians, so it runs with lease custody.
            linux_process = LinuxOwnedProcess.spawn(
                argv=argv,
                cwd=paths.root,
                env=child_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startup_timeout_seconds=plan.readiness_timeout_seconds,
                shutdown_seconds=plan.teardown_timeout_seconds / 2,
                kill_seconds=plan.teardown_timeout_seconds / 2,
                lease_custody=True,
            )
            process = linux_process
            owned_ids = linux_process.process_ids
        owned_sampler = sampler = _Sampler(
            plan.gpu_ids,
            owned_ids,
            plan.probe.poll_seconds,
            stop_timeout_seconds=plan.teardown_timeout_seconds,
        )
        sampler.start()
        owned_process = process

        def check_alive() -> None:
            nonlocal startup_phase
            if owned_process.poll() is not None:
                refusal = startup_refusal(output / SERVER_LOG_NAME)
                if refusal is not None:
                    reason, startup_phase = refusal
                    raise ImagesEditQualificationError(reason)
                raise ImagesEditQualificationError(
                    "the owned editor-serve exited",
                    failed_check=QualificationCheck.SERVER_EXITED,
                )

        def fetch() -> dict[str, Any]:
            check_alive()
            info = (
                fetch_service_info(
                    plan.service_base_url, plan.teardown_timeout_seconds, probe=plan.probe
                )
                if security_report is not None
                else fetch_service_info(plan.service_base_url, plan.teardown_timeout_seconds)
            )
            require_owned_server(info, owned_ids(), required=weellm)
            return info

        deadline = time.monotonic() + plan.readiness_timeout_seconds
        while True:
            check_alive()
            try:
                fetch()
                break
            except ServiceInfoShapeError:
                # A complete document of the wrong shape is permanent; waiting hides the field.
                raise
            except (httpx.HTTPError, ValueError) as error:
                if time.monotonic() >= deadline:
                    raise ImagesEditQualificationError(
                        "editor-serve readiness expired",
                        failed_check=QualificationCheck.SERVICE_READINESS,
                    ) from error
                time.sleep(bounded_wait(plan.probe.poll_seconds))
        mode.exercise(
            plan.probe,
            output,
            qualification=plan.qualification,
            fetch=fetch,
            check_alive=check_alive,
            case_scope=owned_sampler.case,
            result=exercise,
        )
        exercised = True
        verify_served_exercise(plan, exercise, listener_budget=listener_budget, mode=mode)
    except BaseException as error:
        failure = error
        if isinstance(error, LinuxLaunchError):
            # The failed launch's only owner must still be stopped and proven gone below.
            process = error.owner
    finally:
        if sampler is not None:
            sampler.stop()
        if process is not None and (job is not None or isinstance(process, LinuxOwnedProcess)):
            try:
                _stop_owned(process, job, plan.teardown_timeout_seconds)
                reaped = process.poll() is not None
                tree_reaped = reaped and (
                    process.cleanup_verified
                    if isinstance(process, LinuxOwnedProcess)
                    else job is not None
                    and all(_process_rss_bytes(pid) is None for pid in job.process_ids())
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
    endpoint_gone, endpoint_attempts, endpoint_last = wait_for_port_release(
        plan.port,
        plan.teardown_timeout_seconds,
        plan.probe.poll_seconds,
        host=local.service.bind_host,
    )
    after_gpu: list[dict[str, Any]] | None = None
    try:
        after_gpu = required_sample(
            lambda: _gpu_boards(plan.gpu_ids),
            misses,
            ImagesEditQualificationError,
            poll_seconds=plan.probe.poll_seconds,
        )
        return_deadline = time.monotonic() + plan.teardown_timeout_seconds
        while (
            not _gpu_returned(
                baseline,
                after_gpu,
                qualification=qualification_from_runtime(resolved),
            )
            and time.monotonic() < return_deadline
        ):
            time.sleep(bounded_wait(plan.probe.poll_seconds))
            newer = sample_or_miss(
                lambda: _gpu_boards(plan.gpu_ids), misses, ImagesEditQualificationError
            )
            after_gpu = after_gpu if newer is None else newer
    except ImagesEditQualificationError as error:
        # A silent sampler must not replace the run's own failure or cost its record.
        failure = failure or error
    returned = after_gpu is not None and _gpu_returned(
        baseline,
        after_gpu,
        qualification=qualification_from_runtime(resolved),
    )
    if (
        failure is not None
        or not (reaped and tree_reaped and endpoint_gone and returned)
        or not exercised
    ):
        _write_new(
            output / FAILURE_NAME,
            _checked_json(
                {
                    "schema_version": mode.schema_version
                    if security_report is None
                    else tls_report_schema_version(mode.schema_version),
                    "passed": False,
                    "failed_check": qualification_failed_check(failure),
                    "startup_phase": startup_phase,
                    "error_type": type(failure).__name__ if failure is not None else "teardown",
                    # Only this module's fixed messages are kept; other text may carry detail.
                    "error_reason": (
                        str(failure)[:200]
                        if isinstance(failure, ImagesEditQualificationError)
                        else None
                    ),
                    "failure_cause": failure_cause(failure),
                    "missed_gpu_samples": misses.total,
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
                },
                _probe_secrets(plan.probe),
            ),
        )
        reason = (
            str(failure)
            if (
                isinstance(failure, ImagesEditQualificationError)
                and str(failure) in {CREDENTIALS_REFUSED, SETUP_REFUSED}
            )
            else "Images Edit qualification failed"
        )
        raise ImagesEditQualificationError(reason) from failure
    assert sampler is not None
    assert local.batch_window_milliseconds is not None
    before_info = exercise.service_info_before
    capabilities = EditorCapabilities.model_validate(before_info["capabilities"])
    served_views = served_report_views(
        before_info, exercise.service_info_after, secrets=_probe_secrets(plan.probe)
    )
    gap_summary = arrival_gap_summary(exercise.rounds, local.batch_window_milliseconds)
    width, height = plan.probe.width, plan.probe.height
    report = {
        "qualification": plan.qualification.model_dump(mode="json"),
        "schema_version": (
            mode.schema_version
            if security_report is None
            else tls_report_schema_version(mode.schema_version)
        ),
        "evidence_type": "http_gpu_live",
        "test": mode.test,
        "passed": True,
        "cloud_called": False,
        "credential_loaded": security_report is not None,
        "route_id": plan.route_id,
        "listener_mode": local.concurrency_mode,
        "binding": plan.binding.model_dump(mode="json"),
        "listener": local.edit_evidence_projection(),
        # R2 P4a (D3): the editor package the listener served (None for SDXL).
        "package_identity": served_package_identity(paths, local),
        "managed_listener_budget": None
        if listener_budget is None
        else listener_budget.model_dump(mode="json"),
        "service_id": plan.service_id,
        "service_base_url": plan.service_base_url,
        **served_views,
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
        "reference_size_policy": plan.binding.reference_size_policy,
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
        "partial_box": list(partial_box(width, height, fixture_plan=plan.probe.fixture_plan))
        if plan.probe.native_mask
        else None,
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
            "missed_boundary_samples": misses.total,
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
    if _require_plan_security(resolved, plan) != security_report:
        raise ImagesEditQualificationError("test security identity changed during qualification")
    if security_report is not None:
        report["loopback_test_security"] = security_report
    encoded = _checked_json(report, _probe_secrets(plan.probe))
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
    evidence_document = evidence.model_dump(mode="json")
    if security_report is None:
        # Normal evidence keeps its historical bytes: the provenance key exists only in B3.
        del evidence_document["loopback_test_security_schema"]
    else:
        evidence_document["loopback_test_security_schema"] = LOOPBACK_SERVED_SECURITY_SCHEMA
    evidence_sha256 = _write_new(output / EVIDENCE_NAME, _json_bytes(evidence_document))
    return {
        "status": "passed",
        "report": (output / REPORT_NAME).relative_to(paths.root).as_posix(),
        "report_sha256": report_sha256,
        "evidence": (output / EVIDENCE_NAME).relative_to(paths.root).as_posix(),
        "evidence_sha256": evidence_sha256,
        "arrival_gaps": gap_summary,
    }


def _stop_owned(
    process: WindowsOwnedProcess | LinuxOwnedProcess, job: WindowsJob | None, timeout: float
) -> None:
    if isinstance(process, LinuxOwnedProcess):
        if job is not None:
            raise ImagesEditQualificationError("a Linux child must not have a Windows Job")
        # ``stop`` returns only with a verified teardown (ECHILD proof) or raises.
        process.stop(timeout=timeout)
        return
    if job is None:
        raise ImagesEditQualificationError("a Windows child needs its Windows Job")
    deadline = time.monotonic() + timeout
    job.terminate()
    try:
        process.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
    except subprocess.TimeoutExpired:
        job.terminate()
        process.wait(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))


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
