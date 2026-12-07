"""Strict FLUX.2 Klein native-mask backend over a pinned WeeLLM driver."""

from __future__ import annotations

import gc
import hashlib
import importlib
import importlib.metadata
import inspect
import io
import json
import math
import os
import struct
import time
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

from PIL import Image

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .config import (
    FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
    FLUX2_KLEIN_REVISION,
    WEELLM_REVISION,
    ReferenceSizePolicy,
)
from .contracts import ImageSize
from .editor_contracts import (
    CanvasMode,
    DenoiseSchedule,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    RawCandidateProvenance,
    ReferenceSupport,
    TorchExecutionPrecision,
    reference_input_manifest,
)
from .editor_model_packages import FLUX2_TRANSFORMER_TENSOR_COUNT
from .editor_progress import EditPhase, pipeline_step_total, report_denoise_step, report_edit_phase
from .local_editor import (
    BackendCompatibilityKey,
    EditorWorkItem,
    LocalEditorError,
    _decode_image,
    _is_out_of_memory,
    _request_seed,
    batch_strength,
    request_prompt_text,
)
from .paths import resolve_project_path, resolve_project_root
from .references import EDITOR_INPUT_ROLES
from .resources import (
    WeeLLMRamCacheLinkError,
    editor_compute_bytes,
    exact_weellm_dtype,
    tf32_environment,
    torch_tf32_scope,
    validate_weellm_budget_bytes,
    weellm_budget_gb,
    weellm_ram_cache_fits,
)
from .runtime_pins import (
    DIFFUSERS_DISTRIBUTION,
    DIFFUSERS_REFERENCE_HOOK_FILES,
    RuntimePinError,
    module_is_from_distribution,
    normalized_source_url,
    verify_pinned_diffusers,
    verify_pinned_diffusers_files,
)

FLUX2_BACKEND_ID = "flux2_klein_native_mask"
FLUX2_MODEL_ID = "flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m"
# Wire identity of the managed WeeLLM/Diffusers provider (protocol-bound).
FLUX2_PROVIDER_ID = "weellm_diffusers"
# Artifact-bound runtime label: WeeLLM 0.1.0 at config.WEELLM_REVISION[:12] plus
# runtime_pins.DIFFUSERS_RUNTIME_LABEL. The full commits are enforced at load time.
FLUX2_RUNTIME_REVISION = "weellm-0.1.0-f9330d1edf9c-diffusers-0.41.0.dev0-e0118ade2f60"
# Report-schema type for the runtime label; it must name the same exact string.
Flux2RuntimeRevision = Literal["weellm-0.1.0-f9330d1edf9c-diffusers-0.41.0.dev0-e0118ade2f60"]
_EXPECTED_WEELLM_VERSION = "0.1.0"
_EXPECTED_WEELLM_URL = "https://github.com/Jit-Roy/WeeLLM"
# Artifact-bound: the user accepted WeeLLM under the MIT license its package metadata
# declares (R2 decision 2, 2026-09-24); the repository ships no LICENSE text file.
_ACCEPTED_WEELLM_LICENSE = "MIT"
_ACCEPTED_WEELLM_LICENSE_CLASSIFIER = "License :: OSI Approved :: MIT License"
# Artifact-bound: the reviewed pinned WeeLLM key map for the BFL FLUX.2 Klein GGUF.
_FLUX2_KLEIN_GGUF_KEYMAP = "Flux2KeyMap"
_REQUIRED_CALL_PARAMETERS = frozenset(
    {
        "prompt",
        "image",
        "mask_image",
        "height",
        "width",
        "strength",
        "num_inference_steps",
        "guidance_scale",
        "generator",
        "num_images_per_prompt",
        "output_type",
        "return_dict",
        "callback_on_step_end",
        "callback_on_step_end_tensor_inputs",
        "max_sequence_length",
    }
)
# The currently qualified project ceiling matches the pinned Klein inpaint pipeline's
# ``max_sequence_length`` default. The pipeline truncates at its supplied value, so
# this adapter counts every chat-templated prompt before compute. A higher ceiling
# requires separate GPU qualification; no architectural 512 cap is established.

_FINITE_STAGE_CODES = {
    "prompt": "flux_non_finite_prompt",
    "latent_init": "flux_non_finite_latent_init",
    "conditioning": "flux_non_finite_conditioning",
    "transformer": "flux_non_finite_transformer",
    "scheduler_step": "flux_non_finite_scheduler_step",
    "scheduler_scale_noise": "flux_non_finite_scheduler_scale_noise",
    "mask_blend": "flux_non_finite_mask_blend",
    "decode": "flux_non_finite_decode",
}
FLUX2_FINITE_FAILURE_CODES = frozenset(_FINITE_STAGE_CODES.values())


@dataclass(frozen=True, slots=True)
class Flux2BackendConfig:
    """Trusted settings for the exact streamed native-inpaint runtime."""

    project_root: Path
    component_snapshot_path: Path
    transformer_gguf_path: Path
    text_encoder_gguf_path: Path
    device: str
    dtype: str
    gpu_id: int | None
    source_min_side: int
    source_max_side: int
    source_max_pixels: int
    source_size_multiple: int
    inference_steps: int
    guidance_scale: float
    strength: float
    max_output_bytes: int
    enable_vae_tiling: bool
    enable_vae_slicing: bool
    prefetch: bool
    cache_to_ram: bool
    # Integer bytes (B3): the streaming VRAM budget excludes the reserve (None on the CPU).
    vram_budget_bytes: int | None
    vram_reserve_bytes: int
    ram_budget_bytes: int
    prompt_max_tokens: int
    allow_tf32: bool
    max_prompt_characters: int
    reference_evaluation_enabled: bool
    reference_hard_limit: int
    reference_soft_limit: int
    reference_overflow_mode: str
    max_total_reference_pixels: int
    # Decision 447: required; null exactly when references are off. ``one_size`` refuses a
    # reference set whose sizes differ; ``per_reference`` installs the pinned-file-bound
    # per-reference preprocessing on the native inpaint pipeline.
    reference_size_policy: ReferenceSizePolicy | None

    safetensors_package_json: str | None = None
    generation_settings_json: str | None = None
    global_edit_settings_json: str | None = None

    def __post_init__(self) -> None:
        root = resolve_project_root(self.project_root)
        object.__setattr__(self, "project_root", root)
        for field_name in (
            "component_snapshot_path",
            "transformer_gguf_path",
            "text_encoder_gguf_path",
        ):
            resolved = resolve_project_path(
                root,
                getattr(self, field_name),
                approved_directories={"models"},
                require_exists=True,
            )
            object.__setattr__(self, field_name, resolved)
        if self.safetensors_package_json is None:
            if not self.component_snapshot_path.is_dir():
                raise ValueError("FLUX component snapshot must be a directory")
            for path in (self.transformer_gguf_path, self.text_encoder_gguf_path):
                if not path.is_file() or path.suffix.casefold() != ".gguf":
                    raise ValueError("FLUX GGUF artifact path is invalid")
        else:
            from .editor_safetensors import validate_backend_package_paths

            validate_backend_package_paths(self, "flux2_klein_native_mask")
        if type(self.allow_tf32) is not bool:
            raise ValueError("FLUX allow_tf32 must be a strict boolean")
        editor_compute_bytes(self.dtype)
        generation_float32 = False
        if self.generation_settings_json is not None:
            from .image_generation import parse_generation_settings

            generation_policy = parse_generation_settings(self.generation_settings_json)
            generation_float32 = (
                generation_policy.mode != "disabled" and generation_policy.precision == "float32"
            )
        if self.global_edit_settings_json is not None:
            from .flux2_operations import parse_global_edit_settings

            generation_float32 |= (
                parse_global_edit_settings(self.global_edit_settings_json).mode != "disabled"
                and self.dtype == "float32"
            )
        if (
            self.device not in {"cpu", "cuda"}
            or self.dtype not in {"bfloat16", "float32"}
            or (self.device == "cpu" and not (generation_float32 and self.dtype == "float32"))
        ):
            raise ValueError("FLUX device or dtype is invalid")
        if self.device == "cuda" and (type(self.gpu_id) is not int or self.gpu_id < 0):
            raise ValueError("CUDA FLUX requires a non-negative GPU ID")
        if self.device == "cpu" and self.gpu_id is not None:
            raise ValueError("CPU FLUX cannot select a GPU ID")
        for value in (
            self.source_min_side,
            self.source_max_side,
            self.source_max_pixels,
            self.source_size_multiple,
            self.inference_steps,
            self.max_output_bytes,
            self.max_prompt_characters,
            self.prompt_max_tokens,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("FLUX integer settings must be positive")
        smallest = (
            (self.source_min_side + self.source_size_multiple - 1)
            // self.source_size_multiple
            * self.source_size_multiple
        )
        if (
            self.source_size_multiple != 16
            or self.source_min_side > self.source_max_side
            or smallest > self.source_max_side
            or self.source_max_pixels < smallest**2
            or self.max_prompt_characters < 1_024
        ):
            raise ValueError("FLUX geometry, step, or output bounds are invalid")
        for numeric_value in (self.guidance_scale, self.strength):
            if (
                isinstance(numeric_value, bool)
                or not isinstance(numeric_value, (int, float))
                or not math.isfinite(numeric_value)
            ):
                raise ValueError("FLUX numeric setting must be finite")
        if not 0 < self.strength < 1 or not self.guidance_scale >= 0:
            raise ValueError("FLUX strength or guidance is invalid")
        validate_weellm_budget_bytes(
            self.device, self.vram_budget_bytes, self.vram_reserve_bytes, self.ram_budget_bytes
        )
        if any(
            type(value) is not bool
            for value in (
                self.enable_vae_tiling,
                self.enable_vae_slicing,
                self.prefetch,
                self.cache_to_ram,
                self.reference_evaluation_enabled,
            )
        ):
            raise ValueError("FLUX runtime booleans or cache policy are invalid")
        if (
            type(self.reference_hard_limit) is not int
            # The operator's lower ceiling is enforced at profile load (``config``).
            or not 0 <= self.reference_hard_limit <= FLUX2_KLEIN_MAX_REFERENCE_IMAGES
            or type(self.reference_soft_limit) is not int
            or not 0 <= self.reference_soft_limit <= self.reference_hard_limit
            or type(self.max_total_reference_pixels) is not int
            or self.max_total_reference_pixels < 1
            or self.reference_overflow_mode not in {"strict", "warning"}
            or (self.reference_evaluation_enabled and self.reference_hard_limit == 0)
            or (not self.reference_evaluation_enabled and self.reference_hard_limit != 0)
        ):
            raise ValueError("FLUX reference evaluation policy is invalid")
        if (
            self.reference_size_policy not in (None, "one_size", "per_reference")
            or (self.reference_size_policy is None) == self.reference_evaluation_enabled
        ):
            raise ValueError("FLUX reference size policy is invalid")


@dataclass(frozen=True, slots=True)
class Flux2RawInferenceItem:
    prompt: str
    source: Image.Image
    mask: Image.Image
    seed: int
    references: tuple[Image.Image, ...] = ()
    # None uses the configured strength; one native call admits one strength.
    strength: float | None = None


FluxPipelineLoader = Callable[[Flux2BackendConfig], tuple[Any, ModuleType]]


@dataclass(slots=True)
class Flux2KleinNativeMaskBackend:
    """Native pipeline with an optional process-owned lifetime across edits."""

    config: Flux2BackendConfig
    pipeline_loader: FluxPipelineLoader | None = field(default=None, repr=False)
    persistent_edits: bool = field(default=False, kw_only=True)
    backend_id: str = field(default=FLUX2_BACKEND_ID, init=False)
    _pipeline: Any | None = field(default=None, init=False, repr=False)
    _torch: ModuleType | None = field(default=None, init=False, repr=False)
    _precision: dict[str, bool] | None = field(default=None, init=False, repr=False)
    _precision_owner: dict[str, object] | None = field(default=None, init=False, repr=False)
    _precision_environment: dict[str, str | None] | None = field(
        default=None, init=False, repr=False
    )
    _denoise_schedule: DenoiseSchedule | None = field(default=None, init=False, repr=False)
    _inference_consumed: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        if type(self.persistent_edits) is not bool:
            raise ValueError("persistent FLUX edits flag must be a strict boolean")
        if self.persistent_edits and self.config.device != "cuda":
            raise ValueError("persistent FLUX edit requires CUDA")

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def load(self) -> None:
        """Load the pipeline now, so a worker can report readiness before inference."""

        self._load()

    def compatibility_key(self, request: EditRequest) -> Hashable:
        self._validate_request(request)
        size = request.source.descriptor.size
        return BackendCompatibilityKey(
            self.backend_id,
            request.capabilities.capability_id,
            size.width,
            size.height,
            request.selected_mask_transport,
            request.prompt_revision,
            tuple(
                (ref.reference_id, ref.role.value, ref.image.descriptor.sha256)
                for ref in request.references
            ),
            strength=request.strength,
        )

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        items = tuple(work_items)
        if not items:
            raise LocalEditorError("invalid_request", "FLUX edit batch is empty.")
        if len({self.compatibility_key(item.request) for item in items}) != 1:
            raise LocalEditorError("incompatible_batch", "FLUX edit batch is incompatible.")
        now = time.monotonic()
        raw_items: list[Flux2RawInferenceItem] = []
        for item in items:
            if item.deadline_monotonic is not None and item.deadline_monotonic <= now:
                raise LocalEditorError("deadline_exceeded", "FLUX edit batch expired.")
            source, mask, references = self._decode_inputs(item.request)
            raw_items.append(
                Flux2RawInferenceItem(
                    prompt=request_prompt_text(item.request),
                    source=source,
                    mask=mask,
                    seed=_request_seed(item.request),
                    references=references,
                    strength=item.request.strength,
                )
            )
        images = self.infer_raw_batch(raw_items)
        report_edit_phase(EditPhase.ENCODE)
        return tuple(
            self._result(item.request, image) for item, image in zip(items, images, strict=True)
        )

    def infer_raw_batch(
        self, raw_items: Sequence[Flux2RawInferenceItem]
    ) -> tuple[Image.Image, ...]:
        items = tuple(raw_items)
        if not items:
            raise LocalEditorError("invalid_request", "FLUX raw batch is empty.")
        first_size = items[0].source.size
        for item in items:
            if (
                not item.prompt
                or len(item.prompt) > self.config.max_prompt_characters
                or type(item.seed) is not int
                or not 0 <= item.seed <= 0x7FFF_FFFF_FFFF_FFFF
                or item.source.mode != "RGB"
                or item.mask.mode != "L"
                or item.source.size != first_size
                or item.mask.size != first_size
                or set(item.mask.get_flattened_data()) - {0, 255}
                or len(item.references) > self.config.reference_hard_limit
                or (item.references and not self.config.reference_evaluation_enabled)
                or sum(ref.width * ref.height for ref in item.references)
                > self.config.max_total_reference_pixels
                or any(ref.mode != "RGB" for ref in item.references)
            ):
                raise LocalEditorError("invalid_image", "FLUX raw batch input is invalid.")
        if len(items) > 1 and any(item.references for item in items):
            raise LocalEditorError(
                "incompatible_batch",
                "FLUX reference conditioning is limited to one request per inference call.",
            )
        self._validate_geometry(*first_size)
        self._validate_reference_sizes(items[0].references)
        strength = batch_strength(tuple(item.strength for item in items), self.config.strength)
        pipeline, torch = self._load()
        generators = [
            torch.Generator(device=self._generator_device()).manual_seed(item.seed)
            for item in items
        ]
        width, height = first_size
        kwargs = {
            "prompt": [item.prompt for item in items],
            "image": [item.source for item in items],
            "mask_image": [item.mask for item in items],
            "height": height,
            "width": width,
            "strength": strength,
            "num_inference_steps": self.config.inference_steps,
            "guidance_scale": self.config.guidance_scale,
            "generator": generators,
            "num_images_per_prompt": 1,
            "output_type": "pil",
            "return_dict": True,
            "callback_on_step_end": _finite_denoise_callback(torch),
            "callback_on_step_end_tensor_inputs": ["latents"],
            "max_sequence_length": self.config.prompt_max_tokens,
        }
        if items[0].references:
            kwargs["image_reference"] = list(items[0].references)
        _validate_native_inpaint_call(pipeline, require_references=bool(items[0].references))
        # Refuse before the single-use core is consumed: a rejected prompt is an input
        # rejection, not a spent inference.
        require_prompts_within_encoder_limit(
            pipeline, [item.prompt for item in items], limit=self.config.prompt_max_tokens
        )
        if self._inference_consumed:
            raise LocalEditorError(
                "lifecycle_reuse_unsupported",
                "FLUX compute core is single-use; start a fresh transient child.",
            )
        self._inference_consumed = True
        self._denoise_schedule = DenoiseSchedule.for_request(strength, self.config.inference_steps)
        try:
            with torch_tf32_scope(torch, self.config.allow_tf32) as tf32:
                from .resources import torch_precision_ownership

                self._precision_owner = torch_precision_ownership(torch, self.config.allow_tf32)
                self._precision = dict(tf32)
                self._precision_environment = tf32_environment(self.config.allow_tf32)
                output = pipeline(**kwargs)
        except LocalEditorError:
            raise
        except Exception as error:
            from .resources import TorchPrecisionError

            if isinstance(error, TorchPrecisionError):
                raise LocalEditorError(error.code, str(error)) from error
            code = "out_of_memory" if _is_out_of_memory(error, torch) else "runtime_failed"
            raise LocalEditorError(code, "FLUX native-mask inference failed.") from error
        images = getattr(output, "images", None)
        if not isinstance(images, list) or len(images) != len(items):
            raise LocalEditorError("runtime_failed", "FLUX returned an invalid image batch.")
        if any(not isinstance(image, Image.Image) or image.size != first_size for image in images):
            raise LocalEditorError("invalid_output", "FLUX returned invalid image geometry.")
        if self.persistent_edits:
            # The pinned inpaint call rebuilds timesteps (including scheduler indices),
            # latent inputs and callback state on entry. Keep the guarded scheduler.
            self._inference_consumed = False
        return tuple(images)

    def unload(self) -> None:
        pipeline = self._pipeline
        self._pipeline = None
        if pipeline is not None:
            _remove_finite_hooks(pipeline)
            for name in ("transformer", "text_encoder", "vae"):
                component = getattr(pipeline, name, None)
                streamer = getattr(component, "_weellm_streamer", None)
                _shutdown_streamer(streamer)
        gc.collect()
        if self._torch is not None:
            cuda = getattr(self._torch, "cuda", None)
            if cuda is not None and callable(getattr(cuda, "empty_cache", None)):
                cuda.empty_cache()
        self._torch = None

    def _load(self) -> tuple[Any, ModuleType]:
        if self._pipeline is not None and self._torch is not None:
            return self._pipeline, self._torch
        try:
            if self.pipeline_loader is not None:
                pipeline, torch = self.pipeline_loader(self.config)
            elif self.persistent_edits and self.config.safetensors_package_json is None:
                pipeline, torch = _load_pinned_weellm_pipeline(self.config, persistent_edits=True)
            else:
                pipeline, torch = _load_pinned_weellm_pipeline(self.config)
            self._pipeline, self._torch = pipeline, torch
            _validate_native_inpaint_call(
                pipeline, require_references=self.config.reference_evaluation_enabled
            )
            if self.config.reference_size_policy == "per_reference":
                install_per_reference_hook(pipeline, multiple=self.config.source_size_multiple)
            if self.persistent_edits and (
                getattr(pipeline.transformer, "is_cache_enabled", None) is not False
                or pipeline.scheduler.__class__.__name__ != "FlowMatchEulerDiscreteScheduler"
            ):
                raise LocalEditorError(
                    "lifecycle_reuse_unsupported",
                    "FLUX warm edit requires the uncached pinned scheduler.",
                )
            _install_finite_guards(pipeline, torch)
            self._pipeline = pipeline
            self._torch = torch
            return pipeline, torch
        except LocalEditorError:
            self.unload()
            raise
        except Exception as error:
            from .resources import TorchPrecisionError

            self.unload()
            if isinstance(error, TorchPrecisionError):
                raise LocalEditorError(error.code, str(error)) from error
            raise LocalEditorError("setup_required", "FLUX/WeeLLM runtime setup failed.") from error

    def _runtime_identity(self) -> tuple[str, str, str]:
        if self.config.safetensors_package_json is None:
            return FLUX2_PROVIDER_ID, FLUX2_MODEL_ID, FLUX2_RUNTIME_REVISION
        from .config import SafetensorsEditorPackageSettings
        from .editor_safetensors import (
            SAFETENSORS_PROVIDER_ID,
            SAFETENSORS_RUNTIME_REVISION,
            package_model_id,
        )

        selection = validate_json_bounded(
            SafetensorsEditorPackageSettings,
            self.config.safetensors_package_json,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        return (
            SAFETENSORS_PROVIDER_ID,
            package_model_id(self.backend_id, selection),
            SAFETENSORS_RUNTIME_REVISION,
        )

    def _validate_request(self, request: EditRequest) -> None:
        capabilities = request.capabilities
        if (
            capabilities.backend_id != self.backend_id
            or capabilities.provider_id != self._runtime_identity()[0]
            or capabilities.model_id != self._runtime_identity()[1]
            or capabilities.model_revision != FLUX2_KLEIN_REVISION
            or capabilities.runtime_revision != self._runtime_identity()[2]
            or capabilities.mask_transport is not MaskTransport.NATIVE_MASK
            or (
                not self.config.reference_evaluation_enabled
                and capabilities.reference_support is not ReferenceSupport.NONE
            )
            or capabilities.supports_pixel_exact
            or request.selected_mask_transport is not MaskTransport.NATIVE_MASK
            or request.native_mask is None
            or request.native_mask.image.descriptor.media_type is not ImageMediaType.PNG
            or len(request.references) > self.config.reference_hard_limit
            or (
                request.references
                and (
                    not self.config.reference_evaluation_enabled
                    or request.schema_version != "0.2"
                    or capabilities.max_reference_images != self.config.reference_hard_limit
                )
            )
            or request.canvas.mode is not CanvasMode.SOURCE_SIZE
        ):
            raise LocalEditorError("unsupported", "FLUX request exceeds backend capabilities.")
        size = request.source.descriptor.size
        if request.native_mask.image.descriptor.size != size:
            raise LocalEditorError("invalid_image", "FLUX source and mask geometry differs.")
        self._validate_geometry(size.width, size.height)
        if (
            len(request.references) > self.config.reference_soft_limit
            and self.config.reference_overflow_mode == "strict"
        ):
            raise LocalEditorError("unsupported", "FLUX reference soft limit exceeded.")
        if any(reference.role not in EDITOR_INPUT_ROLES for reference in request.references):
            raise LocalEditorError("unsupported", "FLUX reference transfer is not approved.")
        if (
            sum(
                ref.image.descriptor.size.width * ref.image.descriptor.size.height
                for ref in request.references
            )
            > self.config.max_total_reference_pixels
        ):
            raise LocalEditorError("resource_limited", "FLUX reference pixels exceed budget.")

    def _validate_reference_sizes(self, references: Sequence[Image.Image]) -> None:
        """Honour ``reference_size_policy`` before compute (decision 447).

        ``one_size``: the pinned pipeline would centre-crop and black-pad every later
        reference to the first one's size, so a differing size is refused. ``per_reference``:
        the hook floors nothing, so a side that is not a size multiple is refused instead
        of being cropped.
        """

        if not references:
            return
        policy = self.config.reference_size_policy
        if policy == "one_size" and any(ref.size != references[0].size for ref in references[1:]):
            raise LocalEditorError(
                "reference_geometry_mismatch",
                "FLUX references must all have the first reference's size.",
            )
        multiple = self.config.source_size_multiple
        if policy == "per_reference" and any(
            side % multiple for ref in references for side in ref.size
        ):
            raise LocalEditorError(
                "reference_size_not_multiple",
                "FLUX reference sides must be multiples of the size multiple.",
            )

    def _validate_geometry(self, width: int, height: int) -> None:
        if (
            min(width, height) < self.config.source_min_side
            or max(width, height) > self.config.source_max_side
            or width * height > self.config.source_max_pixels
            or width % self.config.source_size_multiple != 0
            or height % self.config.source_size_multiple != 0
        ):
            raise LocalEditorError("invalid_image", "FLUX source geometry is invalid.")

    def _decode_inputs(
        self, request: EditRequest
    ) -> tuple[Image.Image, Image.Image, tuple[Image.Image, ...]]:
        assert request.native_mask is not None
        try:
            source = _decode_image(request.source, "RGB")
            mask = _decode_image(request.native_mask.image, "L")
            references = tuple(_decode_image(ref.image, "RGB") for ref in request.references)
        except (OSError, ValueError) as error:
            raise LocalEditorError("invalid_image", "FLUX source or mask is invalid.") from error
        if set(mask.get_flattened_data()) - {0, 255}:
            raise LocalEditorError("invalid_mask", "FLUX native mask must be binary.")
        return source, mask, references

    def _result(self, request: EditRequest, image: Image.Image) -> EditorResult:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=False)
        data = buffer.getvalue()
        if not 0 < len(data) <= self.config.max_output_bytes:
            raise LocalEditorError("output_too_large", "FLUX output exceeded its byte bound.")
        digest = hashlib.sha256(data).hexdigest()
        suffix = hashlib.sha256(f"{request.request_id}:{digest}".encode()).hexdigest()[:24]
        image_id = f"candidate-{suffix}"
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            reason_codes=(
                ("reference_soft_limit_exceeded",)
                if len(request.references) > self.config.reference_soft_limit
                else ()
            ),
            candidate=ImagePayload(
                descriptor=ImageDescriptor(
                    image_id=image_id,
                    role=ImageRole.CANDIDATE,
                    sha256=digest,
                    media_type=ImageMediaType.PNG,
                    size=ImageSize(width=image.width, height=image.height),
                    byte_count=len(data),
                ),
                data=data,
            ),
            provenance=RawCandidateProvenance(
                execution_precision=TorchExecutionPrecision.model_validate(
                    {
                        "compute_dtype": self.config.dtype,
                        "weights_variant": None,
                        "weight_quantization": (
                            "bfloat16"
                            if self.config.safetensors_package_json is not None
                            else "transformer-q4-k-m-text-encoder-q5-k-m"
                        ),
                        "stored_dtypes": getattr(
                            self._pipeline, "_image_correction_stored_dtypes", None
                        ),
                        "weights_cast": None
                        if not getattr(self._pipeline, "_image_correction_stored_dtypes", None)
                        else any(
                            dtype != self.config.dtype
                            for dtype in getattr(
                                self._pipeline, "_image_correction_stored_dtypes", ()
                            )
                        ),
                        "tf32": self._precision,
                        "tf32_environment": self._precision_environment,
                        "precision_owner": self._precision_owner,
                    }
                ),
                provenance_id=f"provenance-{suffix}",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id=image_id,
                raw_candidate_sha256=digest,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
                client_postprocessing="none",
                denoise_schedule=self._denoise_schedule,
                reference_inputs=reference_input_manifest(request),
            ),
        )

    def _generator_device(self) -> str:
        return f"cuda:{self.config.gpu_id}" if self.config.device == "cuda" else "cpu"


def require_prompts_within_encoder_limit(
    pipeline: Any, prompts: Sequence[str], *, limit: int
) -> None:
    """Fail instead of letting the Qwen3 text encoder silently truncate an edit prompt.

    Each prompt is chat-templated exactly as the pinned pipeline does it and counted
    with the pipeline's own tokenizer, without truncation.
    """

    if type(limit) is not int or limit < 1:
        raise LocalEditorError("setup_required", "FLUX prompt token budget is invalid.")
    tokenizer = getattr(pipeline, "tokenizer", None)
    template = getattr(tokenizer, "apply_chat_template", None)
    if not callable(tokenizer) or not callable(template):
        raise LocalEditorError("setup_required", "FLUX tokenizer is unavailable.")
    for prompt in prompts:
        try:
            text = template(
                [{"role": "user", "content": prompt}],
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=False,
            )
            if type(text) is not str:
                raise TypeError("chat template did not return text")
            count = len(tokenizer(text, truncation=False)["input_ids"])
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise LocalEditorError(
                "setup_required", "FLUX prompt tokens could not be counted."
            ) from error
        if count > limit:
            raise LocalEditorError(
                "prompt_too_long", "FLUX prompt exceeds the text encoder token limit."
            )


def _validate_native_inpaint_call(pipeline: object, *, require_references: bool = False) -> None:
    if not callable(pipeline):
        raise LocalEditorError("unsupported_runtime", "FLUX pipeline is not callable.")
    parameters = inspect.signature(pipeline).parameters
    missing = _REQUIRED_CALL_PARAMETERS - parameters.keys()
    if missing:
        raise LocalEditorError(
            "unsupported_runtime", "FLUX pipeline lacks native mask or strength controls."
        )
    if require_references and "image_reference" not in parameters:
        raise LocalEditorError(
            "unsupported_runtime", "FLUX pipeline lacks native reference conditioning."
        )


class _ReferenceSet(list[Any]):
    """Per-reference preprocessed tensors, flattened into one latent entry each."""


# Protocol-bound: the call shape the pinned inpaint pipeline uses for its reference
# preprocessing (``pipeline_flux2_klein_inpaint.py:1051-1056``): two positional sizes and
# ``resize_mode="crop"``. Any other shape in crop mode is refused, never guessed.
_REFERENCE_CROP_ARGUMENT_COUNT = 2


def verify_per_reference_hook_points(pipeline: Any) -> None:
    """Refuse unless the hook's pinned Diffusers code is exactly the reviewed code.

    Decision 447: the hook replaces the reference preprocessing of the upstream inpaint
    pipeline from outside, so it binds the class identity and the SHA-256 of the three
    source files it depends on (``runtime_pins.DIFFUSERS_REFERENCE_HOOK_FILES``). A
    Diffusers re-pin changes a digest and fails here until the hook is re-reviewed.
    """

    allowed = {
        "diffusers.pipelines.flux2.pipeline_flux2_klein_inpaint": (
            "diffusers/pipelines/flux2/pipeline_flux2_klein_inpaint.py"
        ),
        "diffusers.pipelines.flux2.image_processor": "diffusers/pipelines/flux2/image_processor.py",
        "diffusers.image_processor": "diffusers/image_processor.py",
    }
    processor = getattr(pipeline, "image_processor", None)
    try:
        distribution = importlib.metadata.distribution(DIFFUSERS_DISTRIBUTION)
        if (
            type(pipeline).__name__ != "Flux2KleinInpaintPipeline"
            or type(pipeline).__module__ != "diffusers.pipelines.flux2.pipeline_flux2_klein_inpaint"
            or type(processor).__name__ != "Flux2ImageProcessor"
            or type(processor).__module__ != "diffusers.pipelines.flux2.image_processor"
            or not callable(getattr(processor, "preprocess", None))
            or not callable(getattr(pipeline, "prepare_image_latents", None))
        ):
            raise RuntimePinError("FLUX per-reference hook points are not the pinned classes.")
        classes = (
            type(pipeline),
            type(processor),
            *(cls for cls in type(processor).__mro__ if cls.__name__ == "VaeImageProcessor"),
        )
        for cls in classes:
            relative = allowed.get(cls.__module__)
            # The class is already imported, so its module is loaded; a dynamic import or a
            # sys.modules lookup here would be an unprovable capability for the closed parser
            # inventory.
            module = inspect.getmodule(cls)
            if (
                relative is None
                or module is None
                or not module_is_from_distribution(module, distribution, relative)
            ):
                raise RuntimePinError("FLUX per-reference hook class is not from the pin.")
        verify_pinned_diffusers_files(DIFFUSERS_REFERENCE_HOOK_FILES, distribution=distribution)
    except (RuntimePinError, importlib.metadata.PackageNotFoundError, ImportError) as error:
        raise LocalEditorError(
            "unsupported_runtime", "FLUX per-reference hook does not match the pinned Diffusers."
        ) from error


def install_per_reference_hook(pipeline: Any, *, multiple: int) -> None:
    """Make the native inpaint pipeline encode each reference at its own size.

    The upstream pipeline sizes the whole reference list from the first reference and
    centre-crops (black-pads) the rest. The hook intercepts only the reference call
    (``resize_mode="crop"`` on a list of PIL images), preprocesses every reference at its
    own size, and flattens the result into one latent entry per reference, which the
    pipeline's own ``prepare_image_latents`` already encodes with a distinct time
    coordinate and its own height and width. Source preprocessing is untouched.
    """

    if getattr(pipeline, "_image_correction_per_reference", False):
        return
    verify_per_reference_hook_points(pipeline)
    processor = pipeline.image_processor
    original_preprocess = processor.preprocess
    original_prepare = pipeline.prepare_image_latents

    def preprocess(image: Any, *args: Any, **kwargs: Any) -> Any:
        if kwargs.get("resize_mode") != "crop":
            return original_preprocess(image, *args, **kwargs)
        if (
            not isinstance(image, list)
            or not image
            or any(not isinstance(item, Image.Image) for item in image)
            or len(args) != _REFERENCE_CROP_ARGUMENT_COUNT
            or set(kwargs) != {"resize_mode"}
        ):
            raise LocalEditorError(
                "unsupported_runtime", "FLUX reference preprocessing call shape changed."
            )
        if any(side % multiple for item in image for side in item.size):
            raise LocalEditorError(
                "reference_size_not_multiple",
                "FLUX reference sides must be multiples of the size multiple.",
            )
        return _ReferenceSet(
            original_preprocess(item, item.height, item.width, resize_mode="crop") for item in image
        )

    def prepare_image_latents(images: Any, *args: Any, **kwargs: Any) -> Any:
        flat: list[Any] = []
        for entry in images:
            if isinstance(entry, _ReferenceSet):
                flat.extend(entry)
            else:
                flat.append(entry)
        return original_prepare(flat, *args, **kwargs)

    processor.preprocess = preprocess
    pipeline.prepare_image_latents = prepare_image_latents
    pipeline._image_correction_per_reference = True


def _finite_denoise_callback(
    torch: ModuleType,
) -> Callable[[Any, int, Any, dict[str, Any]], dict[str, Any]]:
    def callback(
        pipeline: Any, step: int, _timestep: Any, callback_kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        if "latents" not in callback_kwargs:
            raise LocalEditorError(
                "flux_non_finite_mask_blend", "FLUX mask-blend instrumentation is unavailable."
            )
        _require_finite(callback_kwargs.get("latents"), torch, "mask_blend")
        # After the finite check, so a reported step is a step whose latents passed it.
        report_denoise_step(step + 1, pipeline_step_total(pipeline))
        return callback_kwargs

    return callback


def _install_finite_guards(pipeline: Any, torch: ModuleType) -> None:
    """Reject non-finite tensors before Diffusers converts them into image bytes."""

    if getattr(pipeline, "_image_correction_finite_guards", False):
        return
    transformer = getattr(pipeline, "transformer", None)
    register_forward_hook = getattr(transformer, "register_forward_hook", None)
    if not callable(register_forward_hook):
        raise LocalEditorError(
            "unsupported_runtime", "FLUX transformer finite-value hook is unavailable."
        )
    scheduler = getattr(pipeline, "scheduler", None)
    if any(not callable(getattr(scheduler, name, None)) for name in ("step", "scale_noise")):
        raise LocalEditorError(
            "unsupported_runtime", "FLUX scheduler finite-value hooks are unavailable."
        )

    def transformer_output_guard(_module: Any, _inputs: Any, output: Any) -> None:
        _require_finite(output, torch, "transformer")

    hook = register_forward_hook(transformer_output_guard)
    if not callable(getattr(hook, "remove", None)):
        raise LocalEditorError(
            "unsupported_runtime", "FLUX transformer finite-value hook is invalid."
        )
    pipeline._image_correction_finite_hook_handles = [hook]
    register_pre_hook = getattr(transformer, "register_forward_pre_hook", None)
    if callable(register_pre_hook):
        pipeline._image_correction_finite_hook_handles.append(
            register_pre_hook(lambda _module, _inputs: report_edit_phase(EditPhase.DENOISE))
        )
    for owner, name, stage in (
        (pipeline, "encode_prompt", "prompt"),
        (pipeline, "prepare_latents", "latent_init"),
        (pipeline, "prepare_image_latents", "conditioning"),
        (scheduler, "step", "scheduler_step"),
        (
            scheduler,
            "scale_noise",
            "scheduler_scale_noise",
        ),
        (getattr(pipeline, "vae", None), "decode", "decode"),
    ):
        original = getattr(owner, name, None)
        if owner is None or not callable(original):
            continue

        def guarded(
            *args: Any,
            _original: Callable[..., Any] = original,
            _stage: str = stage,
            **kwargs: Any,
        ) -> Any:
            if _stage == "decode":
                report_edit_phase(EditPhase.DECODE)
            _require_finite((args, kwargs), torch, _stage)
            value = _original(*args, **kwargs)
            _require_finite(value, torch, _stage)
            return value

        setattr(owner, name, guarded)
    pipeline._image_correction_finite_guards = True


def _remove_finite_hooks(pipeline: Any) -> None:
    handles = getattr(pipeline, "_image_correction_finite_hook_handles", None)
    if not isinstance(handles, list):
        return
    for handle in tuple(handles):
        remove = getattr(handle, "remove", None)
        if callable(remove):
            remove()
    handles.clear()


def _require_finite(value: Any, torch: ModuleType, stage: str) -> None:
    if stage not in _FINITE_STAGE_CODES:
        raise RuntimeError("unknown FLUX finite-value stage")
    for tensor in _bounded_tensors(value, torch):
        try:
            finite = bool(torch.isfinite(tensor).all().item())
        except (AttributeError, RuntimeError, TypeError, ValueError) as error:
            raise LocalEditorError(
                _FINITE_STAGE_CODES[stage], "FLUX finite-value validation failed."
            ) from error
        if not finite:
            raise LocalEditorError(
                _FINITE_STAGE_CODES[stage], "FLUX produced non-finite intermediate values."
            )


def _bounded_tensors(value: Any, torch: ModuleType) -> tuple[Any, ...]:
    """Find tensors in bounded, shallow Diffusers argument and return containers."""

    tensor_type = getattr(torch, "Tensor", ())
    tensors: list[Any] = []
    pending: list[tuple[Any, int]] = [(value, 0)]
    inspected = 0
    while pending and inspected < 64:
        candidate, depth = pending.pop()
        inspected += 1
        if isinstance(candidate, tensor_type):
            tensors.append(candidate)
        elif isinstance(candidate, _ReferenceSet):
            # The per-reference hook's set sits below (args, kwargs) and the image list, one
            # level past the shallow bound; its tensors are the references, so it is always
            # entered, within the same entry and inspection limits.
            pending.extend((item, depth + 1) for item in list(candidate)[:16])
        elif depth < 3 and isinstance(candidate, dict):
            pending.extend((item, depth + 1) for item in list(candidate.values())[:16])
        elif depth < 3 and isinstance(candidate, (list, tuple)):
            pending.extend((item, depth + 1) for item in list(candidate)[:16])
        elif depth < 3:
            sample = getattr(candidate, "sample", None)
            if sample is not None:
                pending.append((sample, depth + 1))
    return tuple(tensors)


def _load_pinned_weellm_pipeline(
    config: Flux2BackendConfig,
    *,
    pipeline_name: str = "Flux2KleinInpaintPipeline",
    persistent_edits: bool = False,
) -> tuple[Any, ModuleType]:
    """Build the source-verified inpaint class with WeeLLM-streamed GGUF components."""

    if persistent_edits and (
        pipeline_name != "Flux2KleinInpaintPipeline" or config.device != "cuda"
    ):
        raise LocalEditorError(
            "lifecycle_reuse_unsupported", "Persistent FLUX requires CUDA native-mask edit."
        )
    tf32_environment(config.allow_tf32)
    if config.safetensors_package_json is not None:
        from .editor_safetensors import load_safetensors_pipeline

        if pipeline_name == "Flux2KleinInpaintPipeline":
            return load_safetensors_pipeline(config, "flux2_klein_native_mask")
        return load_safetensors_pipeline(
            config, "flux2_klein_native_mask", pipeline_name=pipeline_name
        )

    if any(
        os.environ.get(name) != "1"
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE")
    ):
        raise LocalEditorError("unsupported_runtime", "FLUX runtime must be fully offline.")
    _verify_local_component_policy(config.component_snapshot_path)
    from .editor_safetensors import admit_float32_streaming

    admit_float32_streaming(config, "flux2_klein_native_mask")
    try:
        distribution = importlib.metadata.distribution("weellm")
        torch = importlib.import_module("torch")
        from .resources import require_owned_torch_precision

        require_owned_torch_precision(torch, config.allow_tf32)
        weellm = importlib.import_module("weellm")
        diffusers = importlib.import_module("diffusers")
    except (ImportError, importlib.metadata.PackageNotFoundError) as error:
        raise LocalEditorError("setup_required", "Pinned WeeLLM is not installed.") from error
    if getattr(weellm, "__version__", None) != _EXPECTED_WEELLM_VERSION:
        raise LocalEditorError("unsupported_runtime", "FLUX runtime versions are not pinned.")
    try:
        verify_pinned_diffusers(diffusers)
    except RuntimePinError as error:
        raise LocalEditorError(
            "unsupported_runtime", "FLUX runtime versions are not pinned."
        ) from error
    _verify_weellm_provenance(distribution)
    if not module_is_from_distribution(weellm, distribution, "weellm/__init__.py"):
        raise LocalEditorError(
            "unsupported_runtime", "Imported WeeLLM is not the verified distribution."
        )
    pipeline_class = getattr(diffusers, pipeline_name, None)
    if pipeline_class is None:
        raise LocalEditorError("unsupported_runtime", "Native FLUX inpaint class is unavailable.")
    if pipeline_name == "Flux2KleinInpaintPipeline":
        _validate_native_inpaint_call(
            pipeline_class.__new__(pipeline_class),
            require_references=config.reference_evaluation_enabled,
        )
    elif pipeline_name != "Flux2KleinPipeline":
        raise LocalEditorError("unsupported_runtime", "FLUX pipeline is unsupported.")
    base = getattr(weellm, "WeeImageToImagePipeline", None)
    if not isinstance(base, type):
        raise LocalEditorError("unsupported_runtime", "WeeLLM image pipeline is unavailable.")

    class NativeInpaintBuilder(base):  # type: ignore[misc, valid-type]
        @staticmethod
        def _resolve_dtype(device: str, torch_dtype: Any) -> Any:
            try:
                return exact_weellm_dtype(base, device, torch_dtype, torch)
            except RuntimeError as error:
                raise LocalEditorError("unsupported_runtime", str(error)) from error

        @classmethod
        def _get_diffusers_pipeline_class(cls, _index: dict[str, object]) -> str:
            return pipeline_name

        @classmethod
        def _apply_optimizations(
            cls,
            pipeline: Any,
            device: str,
            cache_to_ram: bool,
            te_streamers: dict[str, Any],
            transformer_key: str,
            vae_tile_size: int,
        ) -> None:
            # The pinned optimizer evicts the whole encoder, including resident
            # weights that its layer hooks cannot reload. Its RAM-cache branch
            # also drops pipeline components. Keep the per-layer streaming and
            # transformer offload, and skip these two one-shot actions for warm edits.
            super()._apply_optimizations(
                pipeline,
                device,
                cache_to_ram and not persistent_edits,
                {} if persistent_edits else te_streamers,
                transformer_key,
                vae_tile_size,
            )

    device = f"cuda:{config.gpu_id}" if config.device == "cuda" else "cpu"
    try:
        cache_fits = not config.cache_to_ram or weellm_ram_cache_fits(
            (
                config.component_snapshot_path,
                config.transformer_gguf_path,
                config.text_encoder_gguf_path,
            ),
            config.ram_budget_bytes,
        )
    except WeeLLMRamCacheLinkError as error:
        raise LocalEditorError(
            "setup_required", "WeeLLM cache_to_ram refuses a linked artifact path."
        ) from error
    if not cache_fits:
        raise LocalEditorError(
            "resource_limited", "WeeLLM RAM cache exceeds resources.ram_budget_bytes."
        )
    with torch_tf32_scope(torch, config.allow_tf32):
        wrapper = NativeInpaintBuilder.from_pretrained(
            config.component_snapshot_path,
            device=device,
            torch_dtype=getattr(torch, config.dtype),
            prefetch=config.prefetch,
            cache_to_ram=config.cache_to_ram,
            transformer_path=config.transformer_gguf_path,
            text_encoder_path=config.text_encoder_gguf_path,
            vram_budget_gb=weellm_budget_gb(config.vram_budget_bytes),
            ram_budget_gb=weellm_budget_gb(config.ram_budget_bytes),
            is_distilled=True,
        )
        pipeline = getattr(wrapper, "_pipeline", None)
        try:
            if pipeline is None or pipeline.__class__.__name__ != pipeline_name:
                raise LocalEditorError(
                    "unsupported_runtime", "WeeLLM did not construct native inpainting."
                )
            _verify_flux2_klein_gguf_coverage(pipeline, config.transformer_gguf_path)
            if pipeline_name == "Flux2KleinInpaintPipeline":
                _validate_native_inpaint_call(
                    pipeline, require_references=config.reference_evaluation_enabled
                )
            vae = getattr(pipeline, "vae", None)
            for enabled, enable_name, disable_name in (
                (config.enable_vae_tiling, "enable_tiling", "disable_tiling"),
                (config.enable_vae_slicing, "enable_slicing", "disable_slicing"),
            ):
                method = getattr(vae, enable_name if enabled else disable_name, None)
                if not callable(method):
                    raise LocalEditorError(
                        "unsupported_runtime", "FLUX VAE controls are unavailable."
                    )
                method()
            return pipeline, torch
        except BaseException:
            owner = Flux2KleinNativeMaskBackend(config)
            owner._pipeline, owner._torch = pipeline, torch
            owner.unload()
            raise


def _verify_flux2_klein_gguf_coverage(pipeline: Any, gguf_path: Path) -> None:
    """Prove that the pinned WeeLLM key map covers the Diffusers transformer exactly.

    The pinned WeeLLM (``config.WEELLM_REVISION``) selects ``Flux2KeyMap`` for the BFL
    FLUX.2 Klein GGUF. ``keymaps/transformers/flux2.py`` is byte-identical from
    ``df785ea5ed87`` to ``f9330d1edf9c``, and the ``f9330d1edf9c`` registry still lists
    ``Flux2KeyMap`` before ``LongCatKeyMap`` and ``FluxKeyMap``, which also detect this
    file (N031 decision-158 addendum). It maps ``time_in`` directly to
    ``time_guidance_embed``, so the project-side alias bridge used with ``0a60b4d``
    is retired (N031, R2 WP3). Before any inference this
    check requires, from metadata only: the reviewed key-map class, exactly the
    contracted number of transformer tensors, one mapped entry per expected
    state-dict key with the same shape (fused tensors divided along dimension 0),
    and every raw GGUF tensor consumed by complete split groups. Any gap, duplicate
    or shape drift fails closed with ``unsupported_runtime`` before tensor data is read.
    """

    transformer = getattr(pipeline, "transformer", None)
    streamer = getattr(transformer, "_weellm_streamer", None)
    seeker = getattr(streamer, "seeker", None)
    weight_map = getattr(seeker, "weight_map", None)
    tensor_meta = getattr(seeker, "_tensor_meta", None)
    keymap = getattr(seeker, "keymap_cls", None)
    state_dict = getattr(transformer, "state_dict", None)
    if (
        not isinstance(weight_map, dict)
        or not isinstance(tensor_meta, dict)
        or not callable(state_dict)
    ):
        raise LocalEditorError(
            "unsupported_runtime", "Pinned WeeLLM FLUX tensor metadata is unavailable."
        )
    if getattr(keymap, "__name__", None) != _FLUX2_KLEIN_GGUF_KEYMAP:
        raise LocalEditorError(
            "unsupported_runtime", "Pinned WeeLLM selected an unreviewed FLUX key map."
        )
    try:
        expected = {
            str(name): tuple(int(value) for value in tensor.shape)
            for name, tensor in state_dict().items()
        }
        observed, consumed = _flux2_gguf_mapped_shapes(tensor_meta)
    except (AttributeError, TypeError, ValueError) as error:
        raise LocalEditorError(
            "unsupported_runtime", "FLUX GGUF tensors do not exactly cover the model."
        ) from error
    if (
        len(expected) != FLUX2_TRANSFORMER_TENSOR_COUNT
        or set(weight_map) != set(tensor_meta)
        or observed != expected
        or consumed != _gguf_tensor_names(gguf_path)
    ):
        raise LocalEditorError(
            "unsupported_runtime", "FLUX GGUF tensors do not exactly cover the model."
        )


def _flux2_gguf_mapped_shapes(
    tensor_meta: dict[Any, Any],
) -> tuple[dict[str, tuple[int, ...]], frozenset[str]]:
    """Return mapped shapes and the raw names consumed by complete split groups."""

    shapes: dict[str, tuple[int, ...]] = {}
    groups: dict[str, set[tuple[int, int] | None]] = {}
    # Every (raw tensor, slice) pair may be consumed exactly once: a duplicated split
    # index, or one raw tensor mapped to two model keys, is not an exact cover.
    pairs: set[tuple[str, tuple[int, int] | None]] = set()
    for name, meta in tensor_meta.items():
        _qtype, shape, _offset, _size, slice_info, original = meta
        dims = [int(value) for value in shape]
        if slice_info is not None:
            index, total = (int(value) for value in slice_info)
            if not dims or total < 2 or not 0 <= index < total or dims[0] % total:
                raise ValueError("invalid fused tensor split")
            dims[0] //= total
            slice_info = (index, total)
        shapes[str(name)] = tuple(dims)
        pair = (str(original), slice_info)
        if pair in pairs:
            raise ValueError("raw GGUF tensor slice is mapped more than once")
        pairs.add(pair)
        groups.setdefault(str(original), set()).add(slice_info)
    for parts in groups.values():
        if parts == {None}:
            continue
        splits = {part for part in parts if part is not None}
        totals = {total for _index, total in splits}
        if (
            None in parts
            or len(totals) != 1
            or {index for index, _total in splits} != set(range(next(iter(totals))))
        ):
            raise ValueError("incomplete fused tensor split")
    return shapes, frozenset(groups)


def _gguf_tensor_names(path: Path) -> frozenset[str]:
    """Read raw GGUF tensor names from the header without touching tensor data."""

    try:
        reader = importlib.import_module("gguf").GGUFReader(str(path))
        names = [str(tensor.name) for tensor in reader.tensors]
    except (
        ImportError,
        AttributeError,
        OSError,
        ValueError,
        IndexError,
        KeyError,
        struct.error,
        NotImplementedError,
    ) as error:
        # A truncated or corrupt header surfaces as any of these from the gguf reader.
        raise LocalEditorError(
            "unsupported_runtime", "FLUX GGUF header could not be inspected."
        ) from error
    finally:
        reader = None
    if len(names) != len(set(names)):
        raise LocalEditorError("unsupported_runtime", "FLUX GGUF tensor names are not unique.")
    return frozenset(names)


def _verify_weellm_provenance(distribution: importlib.metadata.Distribution) -> None:
    try:
        data = loads_bounded(
            distribution.read_text("direct_url.json") or "", max_depth=MAX_STORED_JSON_DEPTH
        )
        vcs = data["vcs_info"]
        url = str(data["url"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise LocalEditorError(
            "unsupported_runtime", "WeeLLM provenance is unavailable."
        ) from error
    if (
        not isinstance(vcs, dict)
        or normalized_source_url(url) != normalized_source_url(_EXPECTED_WEELLM_URL)
        or vcs.get("vcs") != "git"
        or vcs.get("commit_id") != WEELLM_REVISION
        or vcs.get("requested_revision") not in {None, WEELLM_REVISION}
    ):
        raise LocalEditorError("unsupported_runtime", "WeeLLM revision is not approved.")
    metadata = distribution.metadata
    declared = str(metadata.get("License") or "").strip()
    classifiers = [str(item).strip() for item in metadata.get_all("Classifier") or []]
    license_classifiers = {item for item in classifiers if item.startswith("License ::")}
    # A declared License field or license classifier that names anything other than
    # MIT conflicts with the accepted license, even when an MIT classifier is present.
    if (
        (declared and declared != _ACCEPTED_WEELLM_LICENSE)
        or license_classifiers - {_ACCEPTED_WEELLM_LICENSE_CLASSIFIER}
        or (
            declared != _ACCEPTED_WEELLM_LICENSE
            and _ACCEPTED_WEELLM_LICENSE_CLASSIFIER not in license_classifiers
        )
    ):
        raise LocalEditorError(
            "unsupported_runtime", "WeeLLM package metadata does not declare the accepted license."
        )


def _verify_local_component_policy(snapshot: Path) -> None:
    for path in snapshot.rglob("*"):
        if path.is_file() and path.suffix.casefold() == ".py":
            raise LocalEditorError("unsupported_runtime", "Remote model code is prohibited.")
        if path.is_file() and path.suffix.casefold() == ".json":
            try:
                value = loads_bounded(
                    path.read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH
                )
            except (OSError, UnicodeError, ValueError) as error:
                raise LocalEditorError(
                    "setup_required", "FLUX component JSON is invalid."
                ) from error
            if isinstance(value, dict) and "auto_map" in value:
                raise LocalEditorError("unsupported_runtime", "Remote model code is prohibited.")


def _shutdown_streamer(streamer: object) -> None:
    if streamer is None:
        return
    futures = getattr(streamer, "_prefetch_futures", None)
    if isinstance(futures, dict):
        for future in tuple(futures.values()):
            cancel = getattr(future, "cancel", None)
            if callable(cancel):
                cancel()
        futures.clear()
    executor = getattr(streamer, "_executor", None)
    shutdown = getattr(executor, "shutdown", None)
    if callable(shutdown):
        shutdown(wait=True, cancel_futures=True)
    handles = getattr(streamer, "_hook_handles", None)
    if isinstance(handles, list):
        for handle in tuple(handles):
            remove = getattr(handle, "remove", None)
            if callable(remove):
                remove()
        handles.clear()
    release = getattr(streamer, "release_cached_blocks", None)
    if callable(release):
        release()
