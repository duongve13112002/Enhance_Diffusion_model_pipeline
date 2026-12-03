"""Instruction-and-reference Qwen-Image-2.1 backend over the pinned WeeLLM driver.

The pinned ``QwenImage21Pipeline`` has no mask and no strength: it generates the
whole target from noise, conditioned on an ordered set of images read both by the
Qwen3-VL text encoder and by the VAE. This adapter therefore advertises
``mask_transport=none`` and never claims pixel preservation. The source image is
always condition image 1 and ordered references follow it.
"""

from __future__ import annotations

import gc
import hashlib
import importlib
import importlib.metadata
import inspect
import io
import os
import threading
import time
from collections.abc import Callable, Hashable, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

from PIL import Image

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .config import (
    MAX_CONFIG_BYTES,
    QWEN21_MAX_REFERENCE_IMAGES,
    QWEN21_REVISION,
    QWEN21_ROPE_POSITION_LIMIT,
)
from .contracts import ImageSize
from .editor_contracts import (
    CanvasMode,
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
from .editor_progress import pipeline_step_total, report_denoise_step
from .flux2_editor import (
    FLUX2_PROVIDER_ID,
    FLUX2_RUNTIME_REVISION,
    _bounded_tensors,
    _flux2_gguf_mapped_shapes,
    _gguf_tensor_names,
    _shutdown_streamer,
    _verify_local_component_policy,
    _verify_weellm_provenance,
)
from .local_editor import (
    BackendCompatibilityKey,
    EditorWorkItem,
    LocalEditorError,
    _decode_image,
    _is_out_of_memory,
    _request_seed,
    request_prompt_text,
)
from .paths import resolve_project_path, resolve_project_root
from .qwen21_artifacts import read_safetensors_header
from .qwen21_component_mapping import QWEN21_GGUF_KEYMAP, TRANSFORMER_RAW_TENSOR_COUNT
from .qwen_condition_size import (
    OBSERVATION_REVISION,
    ConditionSizePolicy,
    QwenGeometryObservation,
    QwenSizingError,
    QwenSizingPlan,
    build_sizing_plan,
    observe_condition_geometry,
)
from .qwen_prompt_tokens import (
    condition_dimensions as _shared_condition_dimensions,
)
from .qwen_prompt_tokens import (
    prompt_position_budget as _shared_prompt_position_budget,
)
from .qwen_prompt_tokens import (
    reserved_tokens as _shared_reserved_tokens,
)
from .reference_generation import (
    ReferenceGenerationLimits,
    ReferenceGenerationRequest,
    ReferenceGenerationWorkItem,
    build_generation_result,
)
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
from .runtime_pins import RuntimePinError, module_is_from_distribution, verify_pinned_diffusers

QWEN21_BACKEND_ID = "qwen_image_2_1"
# Artifact-bound model identity: the Q4_K_M transformer, the int8 ConvRot Qwen3-VL-8B
# text encoder and the official F32 VAE of Qwen-Image-2.1 (package ``QWEN21_PACKAGE_ID``).
QWEN21_MODEL_ID = "qwen-image-2.1-q4-k-m-qwen3vl-8b-int8-convrot-vae-f32"
# The managed provider and runtime are the same pinned WeeLLM and Diffusers commits
# used by the FLUX route (protocol-bound and artifact-bound respectively).
QWEN21_PROVIDER_ID = FLUX2_PROVIDER_ID
QWEN21_RUNTIME_REVISION = FLUX2_RUNTIME_REVISION
_EXPECTED_WEELLM_VERSION = "0.1.0"
_PIPELINE_CLASS = "QwenImage21Pipeline"
_VAE_CLASS = "AutoencoderKLQwenImage21"
# Pinned pipeline constants (Diffusers e0118ade ``pipeline_qwenimage21.py``): the VAE
# compresses 16x and output geometry is floored to multiples of 32.
_VAE_SCALE = 16
_GEOMETRY_MULTIPLE = 32
_REQUIRED_CALL_PARAMETERS = frozenset(
    {
        "prompt",
        "image",
        "true_cfg_scale",
        "height",
        "width",
        "num_inference_steps",
        "generator",
        "num_images_per_prompt",
        "output_type",
        "return_dict",
        "callback_on_step_end",
        "callback_on_step_end_tensor_inputs",
        "output_resolution",
        "use_kv_cache",
    }
)
_FINITE_STAGE_CODES = {
    "prompt": "qwen_non_finite_prompt",
    "latent_init": "qwen_non_finite_latent_init",
    "transformer": "qwen_non_finite_transformer",
    "scheduler_step": "qwen_non_finite_scheduler_step",
    "denoise": "qwen_non_finite_denoise",
    "decode": "qwen_non_finite_decode",
}
QWEN21_FINITE_FAILURE_CODES = frozenset(_FINITE_STAGE_CODES.values())
# Deterministic request rejection raised before compute (protocol-bound code).
QWEN21_PROMPT_TOO_LONG = "prompt_too_long"
# Deterministic input rejection (R2 P3-A): the instruction text contains a control token
# of the pinned chat template. The tokenizer would parse it as a real special token and
# change the image-placeholder count or the template structure (protocol-bound code).
QWEN21_PROMPT_RESERVED_TOKEN = "prompt_reserved_token"
# The reserved strings are every added token of the pinned processor ``tokenizer.json``
# (artifact-bound, WP12-A2 QA P3-1): the tokenizer parses each as one atomic token, so
# user text containing any of them could change the template structure or the
# image-placeholder count. They are read from the artifact, never hand-listed.


@dataclass(frozen=True, slots=True)
class Qwen21BackendConfig:
    """Trusted settings for the exact streamed Qwen-Image-2.1 runtime."""

    project_root: Path
    official_snapshot_path: Path
    transformer_gguf_path: Path
    text_encoder_path: Path
    vae_path: Path
    device: str
    dtype: str
    gpu_id: int | None
    source_min_side: int
    source_max_side: int
    source_max_pixels: int
    source_size_multiple: int
    inference_steps: int
    condition_resolution: int
    use_kv_cache: bool
    max_prompt_tokens: int
    max_output_bytes: int
    enable_vae_tiling: bool
    enable_vae_slicing: bool
    prefetch: bool
    cache_to_ram: bool
    # Integer bytes (B3): the streaming VRAM budget excludes the reserve.
    vram_budget_bytes: int | None
    vram_reserve_bytes: int
    ram_budget_bytes: int
    max_prompt_characters: int
    reference_evaluation_enabled: bool
    reference_hard_limit: int
    reference_soft_limit: int
    reference_overflow_mode: str
    max_total_reference_pixels: int

    allow_tf32: bool
    # Required (decision 315): the route's profile states it; the worker launch frame carries it.
    condition_size_policy: ConditionSizePolicy
    safetensors_package_json: str | None = None
    generation_settings_json: str | None = None

    def __post_init__(self) -> None:
        if self.condition_size_policy not in ("runtime_default", "match_output", "match_condition"):
            raise ValueError("Qwen condition size policy is invalid")
        root = resolve_project_root(self.project_root)
        object.__setattr__(self, "project_root", root)
        for field_name in (
            "official_snapshot_path",
            "transformer_gguf_path",
            "text_encoder_path",
            "vae_path",
        ):
            resolved = resolve_project_path(
                root,
                getattr(self, field_name),
                approved_directories={"models"},
                require_exists=True,
            )
            object.__setattr__(self, field_name, resolved)
        if self.safetensors_package_json is None:
            if not self.official_snapshot_path.is_dir():
                raise ValueError("Qwen official snapshot must be a directory")
            if (
                not self.transformer_gguf_path.is_file()
                or self.transformer_gguf_path.suffix.casefold() != ".gguf"
            ):
                raise ValueError("Qwen transformer GGUF path is invalid")
            for path in (self.text_encoder_path, self.vae_path):
                if not path.is_file() or path.suffix.casefold() != ".safetensors":
                    raise ValueError("Qwen safetensors component path is invalid")
        else:
            from .editor_safetensors import validate_backend_package_paths

            validate_backend_package_paths(self, "qwen_image_2_1")
        if self.generation_settings_json is not None:
            loads_bounded(
                _generation_policy_json(self.generation_settings_json),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        if type(self.allow_tf32) is not bool:
            raise ValueError("Qwen allow_tf32 must be a strict boolean")
        editor_compute_bytes(self.dtype)
        if self.device != "cuda":
            raise ValueError("Qwen device or dtype is invalid")
        if type(self.gpu_id) is not int or self.gpu_id < 0:
            raise ValueError("CUDA Qwen requires a non-negative GPU ID")
        integers = (
            self.source_min_side,
            self.source_max_side,
            self.source_max_pixels,
            self.source_size_multiple,
            self.inference_steps,
            self.condition_resolution,
            self.max_prompt_tokens,
            self.max_output_bytes,
            self.max_prompt_characters,
        )
        if any(type(value) is not int or value < 1 for value in integers):
            raise ValueError("Qwen integer settings must be positive")
        smallest = (
            (self.source_min_side + self.source_size_multiple - 1)
            // self.source_size_multiple
            * self.source_size_multiple
        )
        if (
            self.source_size_multiple != _GEOMETRY_MULTIPLE
            or self.source_min_side > self.source_max_side
            or smallest > self.source_max_side
            or self.source_max_pixels < smallest**2
            or self.condition_resolution < 256
            or self.condition_resolution % _GEOMETRY_MULTIPLE
            or not 64 <= self.max_prompt_tokens <= QWEN21_ROPE_POSITION_LIMIT
            or self.max_prompt_characters < 1_024
        ):
            raise ValueError("Qwen geometry, step, token or output bounds are invalid")
        try:
            validate_weellm_budget_bytes(
                self.device, self.vram_budget_bytes, self.vram_reserve_bytes, self.ram_budget_bytes
            )
        except ValueError:
            raise ValueError("Qwen memory budget is invalid") from None
        booleans = (
            self.use_kv_cache,
            self.enable_vae_tiling,
            self.enable_vae_slicing,
            self.prefetch,
            self.cache_to_ram,
            self.reference_evaluation_enabled,
        )
        if any(type(value) is not bool for value in booleans):
            raise ValueError("Qwen runtime booleans or cache policy are invalid")
        if (
            type(self.reference_hard_limit) is not int
            or not 0 <= self.reference_hard_limit <= QWEN21_MAX_REFERENCE_IMAGES
            or type(self.reference_soft_limit) is not int
            or not 0 <= self.reference_soft_limit <= self.reference_hard_limit
            or type(self.max_total_reference_pixels) is not int
            or self.max_total_reference_pixels < 1
            or self.reference_overflow_mode not in {"strict", "warning"}
            or (self.reference_evaluation_enabled and self.reference_hard_limit == 0)
            or (not self.reference_evaluation_enabled and self.reference_hard_limit != 0)
        ):
            raise ValueError("Qwen reference evaluation policy is invalid")


@dataclass(frozen=True, slots=True)
class Qwen21RawInferenceItem:
    prompt: str
    source: Image.Image
    seed: int
    references: tuple[Image.Image, ...] = ()


@dataclass(frozen=True, slots=True)
class Qwen21PositionBudget:
    """RoPE frame budget of one prompt with its actual condition geometry."""

    prompt_tokens: int
    text_tokens: int
    condition_frames: int
    target_frame: int

    @property
    def within_limit(self) -> bool:
        return self.target_frame < QWEN21_ROPE_POSITION_LIMIT


def condition_dimensions(resolution: int, width: int, height: int) -> tuple[int, int]:
    """Mirror the pinned ``calculate_dimensions`` for one condition image."""
    return _shared_condition_dimensions(resolution, width, height)


def condition_frames(resolution: int, sizes: Sequence[tuple[int, int]]) -> int:
    """Return the pinned RoPE frames that ordered condition images (source first) advance.

    Evidence validators recompute a recorded budget with this independent copy of the
    per-condition ``max(latent_width, latent_height)`` rule.
    """

    total = 0
    for width, height in sizes:
        condition_width, condition_height = condition_dimensions(resolution, width, height)
        total += max(condition_width // _VAE_SCALE, condition_height // _VAE_SCALE)
    return total


def prompt_position_budget(
    tokenizer: Any,
    prompt: str,
    *,
    condition_sizes: Sequence[tuple[int, int]],
    target_size: tuple[int, int],
    resolution: int,
    drop_tokens: int,
) -> Qwen21PositionBudget:
    """Compute the frame index the target image block reaches in the pinned RoPE.

    Every non-image text token advances the shared frame position by one and every
    image block advances it by ``max(latent_height, latent_width)`` (pinned
    ``QwenImage21Rope.forward``). The target block is appended after all text, so
    its frame index is the largest one used; indexes of 8192 and above would alias
    into the negative table, so they are rejected before compute.
    """

    shared = _shared_prompt_position_budget(
        tokenizer,
        prompt,
        condition_sizes=condition_sizes,
        target_size=target_size,
        resolution=resolution,
        drop_tokens=drop_tokens,
    )
    return Qwen21PositionBudget(
        shared.prompt_tokens, shared.text_tokens, shared.condition_frames, shared.target_frame
    )


QwenPipelineLoader = Callable[[Qwen21BackendConfig], tuple[Any, ModuleType]]
QwenTokenizerLoader = Callable[[Qwen21BackendConfig], tuple[Any, int]]


@dataclass(slots=True)
class Qwen21ReferenceEditBackend:
    """One-shot streamed Qwen-Image-2.1 pipeline called only with its audited API."""

    config: Qwen21BackendConfig
    pipeline_loader: QwenPipelineLoader | None = field(default=None, repr=False)
    tokenizer_loader: QwenTokenizerLoader | None = field(default=None, repr=False)
    # R3 GEN-WIRE: the listener's reference-generation limits; ``None`` means the capability
    # is not enabled. Held outside ``config`` so no edit or text-generation digest sees it.
    reference_generation: ReferenceGenerationLimits | None = field(
        default=None, repr=False, kw_only=True
    )
    backend_id: str = field(default=QWEN21_BACKEND_ID, init=False)
    _pipeline: Any | None = field(default=None, init=False, repr=False)
    _torch: ModuleType | None = field(default=None, init=False, repr=False)
    _precision: dict[str, bool] | None = field(default=None, init=False, repr=False)
    _precision_owner: dict[str, object] | None = field(default=None, init=False, repr=False)
    _precision_environment: dict[str, str | None] | None = field(
        default=None, init=False, repr=False
    )
    _tokenizer: Any | None = field(default=None, init=False, repr=False)
    _drop_tokens: int = field(default=0, init=False, repr=False)
    _tokenizer_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False, compare=False
    )
    _inference_consumed: bool = field(default=False, init=False, repr=False)

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def load(self) -> None:
        """Load and verify everything needed before the first denoising step."""

        self._load()

    def compatibility_key(self, request: EditRequest) -> Hashable:
        self._validate_request(request)
        plan = self.sizing_plan(request)
        size = request.source.descriptor.size
        # One pipeline call shares one ordered condition-image set across all prompts,
        # so only requests with the same source and references can share a batch.
        return BackendCompatibilityKey(
            self.backend_id,
            request.capabilities.capability_id,
            size.width,
            size.height,
            request.selected_mask_transport,
            request.prompt_revision,
            (
                ("source", ImageRole.SOURCE.value, request.source.descriptor.sha256),
                *(
                    (ref.reference_id, ref.role.value, ref.image.descriptor.sha256)
                    for ref in request.references
                ),
            ),
            condition_size_policy=plan.condition_size_policy,
            effective_condition_resolution=plan.effective_condition_resolution,
            sizing_plan_digest=plan.digest,
        )

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        items = tuple(work_items)
        if not items:
            raise LocalEditorError("invalid_request", "Qwen edit batch is empty.")
        if len({self.compatibility_key(item.request) for item in items}) != 1:
            raise LocalEditorError("incompatible_batch", "Qwen edit batch is incompatible.")
        now = time.monotonic()
        raw_items: list[Qwen21RawInferenceItem] = []
        for item in items:
            if item.deadline_monotonic is not None and item.deadline_monotonic <= now:
                raise LocalEditorError("deadline_exceeded", "Qwen edit batch expired.")
            source, references = self._decode_inputs(item.request)
            raw_items.append(
                Qwen21RawInferenceItem(
                    prompt=request_prompt_text(item.request),
                    source=source,
                    seed=_request_seed(item.request),
                    references=references,
                )
            )
        images, observation = self.infer_raw_observed(raw_items)
        return tuple(
            self._result(item.request, image, observation)
            for item, image in zip(items, images, strict=True)
        )

    def generation_settings(self) -> Any:
        from .image_generation import GenerationError, GenerationSettings

        if self.config.generation_settings_json is None:
            raise GenerationError("generation_disabled", 503)
        return validate_json_bounded(
            GenerationSettings,
            _generation_policy_json(self.config.generation_settings_json),
            max_depth=MAX_STORED_JSON_DEPTH,
        )

    def validate_generation(self, request: Any) -> None:
        from .image_generation import GenerationError, validate_normalized

        settings = self.generation_settings()
        if settings.mode == "disabled":
            raise GenerationError("generation_disabled", 503)
        validate_normalized(request, settings)
        if request.precision != self.config.dtype:
            raise GenerationError("unsupported_precision")
        tokenizer, drop = self._tokenizer_and_drop()
        for text in (request.prompt, request.negative_prompt):
            if text is None:
                continue
            if any(token in text for token in _reserved_tokens(tokenizer)):
                raise GenerationError("prompt_reserved_token")
            template = (
                "<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n"
                + "<|im_start|>user\n"
                + text
                + "<|im_end|>\n<|im_start|>assistant\n"
            )
            count = len(tokenizer(text, add_special_tokens=False)["input_ids"])
            frame = len(tokenizer(template, add_special_tokens=False)["input_ids"]) - drop
            if count > settings.max_prompt_tokens or not 0 < frame < QWEN21_ROPE_POSITION_LIMIT:
                raise GenerationError("prompt_too_long")

    def generate_batch(self, work_items: Any) -> Any:
        import base64

        from .image_generation import GenerationError, GenerationResult

        items = tuple(work_items)
        if not items or len({item.request.compatibility_key() for item in items}) != 1:
            raise GenerationError("incompatible_batch")
        for item in items:
            self.validate_generation(item.request)
            if item.deadline_monotonic <= time.monotonic():
                raise GenerationError("deadline_exceeded", 504)
        identity = self.generation_identity()
        requests = tuple(item.request for item in items)
        first = requests[0]
        prompts = [request.prompt for request in requests for _ in range(request.n)]
        negatives = [request.negative_prompt for request in requests for _ in range(request.n)]
        pipeline, torch = self._load()
        if self._inference_consumed:
            raise GenerationError("lifecycle_reuse_unsupported", 503)
        # Pinned Qwen21 accepts these exact fields; no wrapper filters kwargs.
        parameters = inspect.signature(pipeline.__call__).parameters
        if "negative_prompt" not in parameters:
            raise GenerationError("unsupported_runtime", 503)
        generators = [
            torch.Generator(device=self._generator_device()).manual_seed(request.seed + offset)
            for request in requests
            for offset in range(request.n)
        ]
        width, height = first.dimensions
        self._inference_consumed = True
        try:
            with torch_tf32_scope(torch, self.config.allow_tf32):
                output = pipeline(
                    prompt=prompts,
                    image=None,
                    negative_prompt=negatives if first.negative_prompt is not None else None,
                    true_cfg_scale=first.true_cfg_scale,
                    height=height,
                    width=width,
                    num_inference_steps=first.num_inference_steps,
                    generator=generators,
                    num_images_per_prompt=1,
                    output_type="pil",
                    return_dict=True,
                    callback_on_step_end=_finite_denoise_callback(torch),
                    callback_on_step_end_tensor_inputs=["latents"],
                    output_resolution=self.config.condition_resolution,
                    use_kv_cache=self.config.use_kv_cache,
                )
        except LocalEditorError:
            raise
        except Exception as error:
            code = "out_of_memory" if _is_out_of_memory(error, torch) else "runtime_failed"
            raise GenerationError(code, 500) from error
        images = getattr(output, "images", None)
        if not isinstance(images, list) or len(images) != len(prompts):
            raise GenerationError("invalid_output", 500)
        settings = self.generation_settings()
        if settings.encoding is None:
            raise GenerationError("generation_encoder_not_configured", 503)
        results = []
        offset = 0
        for request in requests:
            encoded = []
            for image in images[offset : offset + request.n]:
                if not isinstance(image, Image.Image) or image.size != request.dimensions:
                    raise GenerationError("invalid_output", 500)
                if image.mode not in {"RGB", "RGBA"}:
                    raise GenerationError("output_mode_unsupported", 502)
                # The pinned four-channel VAE uses the existing explicit white composite.
                image = flatten_rgba_over_white(image)
                buffer = io.BytesIO()
                image.save(
                    buffer,
                    format={"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[request.output_format],
                    **settings.encoding.parameters(request.output_format),
                )
                data = buffer.getvalue()
                if not 0 < len(data) <= self.config.max_output_bytes:
                    raise GenerationError("invalid_output", 500)
                encoded.append(data)
            results.append(
                GenerationResult(
                    request_id=request.request_id,
                    request_sha256=request.digest,
                    identity=identity,
                    images=tuple(base64.b64encode(data).decode("ascii") for data in encoded),
                    image_sha256s=tuple(hashlib.sha256(data).hexdigest() for data in encoded),
                    output_format=request.output_format,
                    size=request.size,
                )
            )
            offset += request.n
        return tuple(results)

    def validate_reference_generation(self, request: ReferenceGenerationRequest) -> None:
        """Admit 1..N ordered references and no source (``canvas=none``)."""

        from .image_generation import GenerationError

        limits = self.reference_generation
        if limits is None:
            raise GenerationError("reference_generation_disabled", 503)
        # The configured count is already bounded by the Qwen artifact ceiling (ten, no SOURCE):
        # ``REFERENCE_WIRE_MAX_IMAGES`` is that constant and bounds every limits object.
        limits.require(request.references)
        if self.config.condition_size_policy != "runtime_default":
            # The size-matching policies derive the output from a source that has no role here.
            raise GenerationError("unsupported_runtime", 503)
        self.validate_generation(request.text_request())
        if any(
            binding.width * binding.height > self.config.source_max_pixels
            for binding in request.references
        ):
            raise GenerationError("reference_pixel_budget_exceeded")
        try:
            # Every ordered condition image advances the RoPE frame before the target.
            self._check_prompt(
                request.prompt,
                [_SizedImage(binding.width, binding.height) for binding in request.references],
                request.dimensions,
                None,
            )
        except LocalEditorError as error:
            if error.code in {QWEN21_PROMPT_TOO_LONG, QWEN21_PROMPT_RESERVED_TOKEN}:
                raise GenerationError(error.code) from error
            raise GenerationError("runtime_failed", 500) from error

    def reference_generate_batch(
        self, work_items: Sequence[ReferenceGenerationWorkItem]
    ) -> tuple[Any, ...]:
        """Run one request with its ordered reference list as the pipeline ``image=`` list.

        The pinned pipeline shares one flat condition list across the whole call (Diffusers
        ``pipeline_qwenimage21.py:598-627``), so a second request is refused rather than
        given another request's references. Explicit height and width win over the geometry
        otherwise taken from ``image[-1]``.
        """

        from .image_generation import GenerationError

        items = tuple(work_items)
        if len(items) != 1 or not isinstance(items[0], ReferenceGenerationWorkItem):
            raise GenerationError("incompatible_batch")
        item = items[0]
        request = item.request
        self.validate_reference_generation(request)
        if item.deadline_monotonic <= time.monotonic():
            raise GenerationError("deadline_exceeded", 504)
        identity = self.generation_identity()
        settings = self.generation_settings()
        if settings.encoding is None:
            raise GenerationError("generation_encoder_not_configured", 503)
        references = [_decode_image(payload, "RGB") for payload in item.references]
        pipeline, torch = self._load()
        if self._inference_consumed:
            raise GenerationError("lifecycle_reuse_unsupported", 503)
        parameters = inspect.signature(pipeline.__call__).parameters
        if "negative_prompt" not in parameters:
            raise GenerationError("unsupported_runtime", 503)
        generators = [
            torch.Generator(device=self._generator_device()).manual_seed(request.seed + offset)
            for offset in range(request.n)
        ]
        width, height = request.dimensions
        self._inference_consumed = True
        try:
            with torch_tf32_scope(torch, self.config.allow_tf32):
                output = pipeline(
                    prompt=[request.prompt] * request.n,
                    image=references,
                    negative_prompt=(
                        [request.negative_prompt] * request.n
                        if request.negative_prompt is not None
                        else None
                    ),
                    true_cfg_scale=request.true_cfg_scale,
                    height=height,
                    width=width,
                    num_inference_steps=request.num_inference_steps,
                    generator=generators,
                    num_images_per_prompt=1,
                    output_type="pil",
                    return_dict=True,
                    callback_on_step_end=_finite_denoise_callback(torch),
                    callback_on_step_end_tensor_inputs=["latents"],
                    output_resolution=self.config.condition_resolution,
                    use_kv_cache=self.config.use_kv_cache,
                )
        except LocalEditorError:
            raise
        except Exception as error:
            code = "out_of_memory" if _is_out_of_memory(error, torch) else "runtime_failed"
            raise GenerationError(code, 500) from error
        images = getattr(output, "images", None)
        if not isinstance(images, list) or len(images) != request.n:
            raise GenerationError("invalid_output", 500)
        flattened: list[Image.Image] = []
        for image in images:
            if not isinstance(image, Image.Image) or image.size != request.dimensions:
                raise GenerationError("invalid_output", 500)
            if image.mode not in {"RGB", "RGBA"}:
                raise GenerationError("output_mode_unsupported", 502)
            # The pinned four-channel VAE uses the existing explicit white composite.
            flattened.append(flatten_rgba_over_white(image))
        return (
            build_generation_result(
                request,
                flattened,
                policy=settings,
                identity=identity,
                max_output_bytes=self.config.max_output_bytes,
                effective_seeds=False,
            ),
        )

    def infer_raw_batch(
        self, raw_items: Sequence[Qwen21RawInferenceItem]
    ) -> tuple[Image.Image, ...]:
        return self.infer_raw_observed(raw_items)[0]

    def infer_raw_observed(
        self, raw_items: Sequence[Qwen21RawInferenceItem], *, diagnostic: bool = False
    ) -> tuple[tuple[Image.Image, ...], QwenGeometryObservation | None]:
        items = tuple(raw_items)
        if not items:
            raise LocalEditorError("invalid_request", "Qwen raw batch is empty.")
        first = items[0]
        first_size = first.source.size
        for item in items:
            if (
                not item.prompt
                or len(item.prompt) > self.config.max_prompt_characters
                or type(item.seed) is not int
                or not 0 <= item.seed <= 0x7FFF_FFFF_FFFF_FFFF
                or item.source.mode != "RGB"
                or item.source.size != first_size
                or len(item.references) > self.config.reference_hard_limit
                or (item.references and not self.config.reference_evaluation_enabled)
                or sum(ref.width * ref.height for ref in item.references)
                > self.config.max_total_reference_pixels
                or any(ref.mode != "RGB" for ref in item.references)
            ):
                raise LocalEditorError("invalid_image", "Qwen raw batch input is invalid.")
            if not _same_images((item.source, *item.references), (first.source, *first.references)):
                raise LocalEditorError(
                    "incompatible_batch",
                    "Qwen batch items must share one source and one ordered reference set.",
                )
        self._validate_geometry(*first_size)
        condition_images = [first.source, *first.references]
        plan = self._sizing_plan([image.size for image in condition_images], diagnostic=diagnostic)
        for item in items:
            self._check_prompt(item.prompt, condition_images, plan.requested_output_size, plan)
        pipeline, torch = self._load()
        generators = [
            torch.Generator(device=self._generator_device()).manual_seed(item.seed)
            for item in items
        ]
        width, height = plan.requested_output_size
        kwargs = {
            "prompt": [item.prompt for item in items],
            "image": condition_images,
            # Qwen-Image-2.1 is sampled without classifier-free guidance (pinned default).
            "true_cfg_scale": 1.0,
            "height": height,
            "width": width,
            "num_inference_steps": self.config.inference_steps,
            "generator": generators,
            "num_images_per_prompt": 1,
            "output_type": "pil",
            "return_dict": True,
            "callback_on_step_end": _finite_denoise_callback(torch),
            "callback_on_step_end_tensor_inputs": ["latents"],
            "output_resolution": plan.effective_condition_resolution,
            "use_kv_cache": self.config.use_kv_cache,
        }
        _validate_call(pipeline)
        if self._inference_consumed:
            raise LocalEditorError(
                "lifecycle_reuse_unsupported",
                "Qwen compute core is single-use; start a fresh transient child.",
            )
        self._inference_consumed = True
        try:
            context: AbstractContextManager[dict[str, tuple[tuple[int, int], ...]]] = (
                observe_condition_geometry(pipeline, plan)
                if plan.condition_size_policy != "runtime_default"
                else nullcontext({})
            )
            with context as observed, torch_tf32_scope(torch, self.config.allow_tf32) as tf32:
                from .resources import torch_precision_ownership

                self._precision_owner = torch_precision_ownership(torch, self.config.allow_tf32)
                self._precision = dict(tf32)
                self._precision_environment = tf32_environment(self.config.allow_tf32)
                output = pipeline(**kwargs)
        except QwenSizingError as error:
            raise LocalEditorError(error.code, "Qwen condition observation failed.") from error
        except LocalEditorError:
            raise
        except Exception as error:
            from .resources import TorchPrecisionError

            if isinstance(error, TorchPrecisionError):
                raise LocalEditorError(error.code, str(error)) from error
            code = "out_of_memory" if _is_out_of_memory(error, torch) else "runtime_failed"
            raise LocalEditorError(code, "Qwen reference-edit inference failed.") from error
        images = getattr(output, "images", None)
        if not isinstance(images, list) or len(images) != len(items):
            raise LocalEditorError("runtime_failed", "Qwen returned an invalid image batch.")
        if any(
            not isinstance(image, Image.Image) or image.size != plan.requested_output_size
            for image in images
        ):
            raise LocalEditorError("invalid_output", "Qwen returned invalid image geometry.")
        observation = None
        if plan.condition_size_policy != "runtime_default":
            observation = QwenGeometryObservation(
                observation_revision=OBSERVATION_REVISION,
                plan=plan,
                plan_digest=plan.digest,
                condition_vlm_sizes=observed["condition_vlm_sizes"],
                condition_vae_sizes=observed["condition_vae_sizes"],
                actual_output_size=images[0].size,
                size_mismatch_action="none",
            )
        return tuple(flatten_rgba_over_white(image) for image in images), observation

    def unload(self) -> None:
        pipeline = self._pipeline
        self._pipeline = None
        if pipeline is not None:
            _remove_finite_hooks(pipeline)
            for name in ("transformer", "text_encoder", "vae"):
                component = getattr(pipeline, name, None)
                _shutdown_streamer(getattr(component, "_weellm_streamer", None))
            _shutdown_streamer(getattr(pipeline, "vae_streamer", None))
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
            loader = self.pipeline_loader or _load_pinned_qwen21_pipeline
            pipeline, torch = loader(self.config)
            _validate_call(pipeline)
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
            raise LocalEditorError("setup_required", "Qwen/WeeLLM runtime setup failed.") from error

    def prepare_admission(self) -> None:
        """Load the CPU-only tokenizer that request admission needs; no model is loaded.

        Admission counts prompt tokens in the parent. Loading the tokenizer lazily in the
        first request would delay that caller by seconds, so concurrent first callers
        would miss the batch window and never share a micro-batch.
        """

        self._tokenizer_and_drop()

    def _tokenizer_and_drop(self) -> tuple[Any, int]:
        # Concurrent admission threads share one tokenizer and load it at most once.
        with self._tokenizer_lock:
            if self._tokenizer is None:
                loader = self.tokenizer_loader or _load_pinned_tokenizer
                try:
                    self._tokenizer, self._drop_tokens = loader(self.config)
                except LocalEditorError:
                    raise
                except Exception as error:
                    raise LocalEditorError(
                        "setup_required", "Qwen tokenizer setup failed."
                    ) from error
            return self._tokenizer, self._drop_tokens

    def _check_prompt(
        self,
        prompt: str,
        condition_images: Sequence[_HasSize],
        target_size: tuple[int, int],
        plan: QwenSizingPlan | None = None,
    ) -> Qwen21PositionBudget:
        tokenizer, drop_tokens = self._tokenizer_and_drop()
        if any(token in prompt for token in _reserved_tokens(tokenizer)):
            raise LocalEditorError(
                QWEN21_PROMPT_RESERVED_TOKEN,
                "Qwen instruction contains a reserved chat-template control token.",
            )
        try:
            budget = prompt_position_budget(
                tokenizer,
                prompt,
                condition_sizes=[image.size for image in condition_images],
                target_size=target_size,
                resolution=(
                    plan.effective_condition_resolution
                    if plan
                    else self.config.condition_resolution
                ),
                drop_tokens=drop_tokens,
            )
        except (TypeError, ValueError, KeyError) as error:
            raise LocalEditorError(
                "unsupported_runtime", "Qwen prompt budget could not be computed."
            ) from error
        if budget.prompt_tokens > self.config.max_prompt_tokens or not budget.within_limit:
            raise LocalEditorError(
                QWEN21_PROMPT_TOO_LONG,
                "Qwen instruction and condition images exceed the position budget.",
            )
        return budget

    def generation_identity(self) -> dict[str, str]:
        """Labels for this generation worker's selected and manifest-bound package."""

        package_json = self.config.safetensors_package_json
        if package_json is None:
            return {
                "provider_id": QWEN21_PROVIDER_ID,
                "model": QWEN21_MODEL_ID,
                "model_revision": QWEN21_REVISION,
                "runtime_revision": QWEN21_RUNTIME_REVISION,
            }
        from .config import SafetensorsEditorPackageSettings
        from .editor_package_identity import safetensors_package_identity
        from .image_generation import GenerationError
        from .paths import ProjectPaths

        try:
            selection = validate_json_bounded(
                SafetensorsEditorPackageSettings, package_json, max_depth=MAX_STORED_JSON_DEPTH
            )
            identity = safetensors_package_identity(
                ProjectPaths(self.config.project_root), self.backend_id, selection
            )
        except (ValueError, OSError) as error:
            raise GenerationError("setup_required", 503) from error
        return {
            "provider_id": identity.provider_id,
            "model": identity.model_id,
            "model_revision": identity.model_revision,
            "runtime_revision": identity.runtime_revision,
        }

    def _runtime_identity(self) -> tuple[str, str, str]:
        if self.config.safetensors_package_json is None:
            return QWEN21_PROVIDER_ID, QWEN21_MODEL_ID, QWEN21_RUNTIME_REVISION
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

    def position_budget(self, request: EditRequest) -> Qwen21PositionBudget:
        """Validate ``request`` and return its counted RoPE budget (CPU tokenizer only).

        Qualification records this budget so the report shows that every ordered
        reference condition advanced the frame index before the target block.
        """

        return self._validate_request(request)

    def _sizing_plan(
        self, sizes: Sequence[tuple[int, int]], *, diagnostic: bool = False
    ) -> QwenSizingPlan:
        try:
            return build_sizing_plan(
                self.config.condition_size_policy,
                self.config.condition_resolution,
                sizes,
                max_side=self.config.source_max_side,
                max_pixels=self.config.source_max_pixels,
                max_reference_pixels=self.config.max_total_reference_pixels,
                diagnostic=diagnostic,
            )
        except QwenSizingError as error:
            raise LocalEditorError(
                error.code, f"Qwen sizing refused for ordered geometry {tuple(sizes)}."
            ) from error

    def sizing_plan(self, request: EditRequest, *, diagnostic: bool = False) -> QwenSizingPlan:
        return self._sizing_plan(
            [
                (request.source.descriptor.size.width, request.source.descriptor.size.height),
                *(
                    (ref.image.descriptor.size.width, ref.image.descriptor.size.height)
                    for ref in request.references
                ),
            ],
            diagnostic=diagnostic,
        )

    def _validate_request(
        self, request: EditRequest, *, diagnostic: bool = False
    ) -> Qwen21PositionBudget:
        capabilities = request.capabilities
        if (
            capabilities.backend_id != self.backend_id
            or capabilities.provider_id != self._runtime_identity()[0]
            or capabilities.model_id != self._runtime_identity()[1]
            or capabilities.model_revision != QWEN21_REVISION
            or capabilities.runtime_revision != self._runtime_identity()[2]
            or capabilities.mask_transport is not MaskTransport.NONE
            or capabilities.mask_execution_evidence is not None
            or capabilities.supports_pixel_exact
            or (
                not self.config.reference_evaluation_enabled
                and capabilities.reference_support is not ReferenceSupport.NONE
            )
            or request.selected_mask_transport is not MaskTransport.NONE
            or request.native_mask is not None
            or request.region_guide is not None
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
            raise LocalEditorError("unsupported", "Qwen request exceeds backend capabilities.")
        size = request.source.descriptor.size
        self._validate_geometry(size.width, size.height)
        plan = self.sizing_plan(request, diagnostic=diagnostic)
        contract = capabilities.qwen_prompt_contract
        if contract is not None and (
            contract.condition_size_policy != self.config.condition_size_policy
            or contract.condition_resolution != self.config.condition_resolution
            or contract.max_prompt_tokens != self.config.max_prompt_tokens
        ):
            raise LocalEditorError("capability_mismatch", "Qwen sizing contract differs.")
        if self.config.condition_size_policy != "runtime_default" and contract is None:
            raise LocalEditorError("capability_mismatch", "Qwen sizing contract is required.")
        if (
            len(request.references) > self.config.reference_soft_limit
            and self.config.reference_overflow_mode == "strict"
        ):
            raise LocalEditorError("unsupported", "Qwen reference soft limit exceeded.")
        if any(reference.role not in EDITOR_INPUT_ROLES for reference in request.references):
            raise LocalEditorError("unsupported", "Qwen reference transfer is not approved.")
        if (
            sum(
                ref.image.descriptor.size.width * ref.image.descriptor.size.height
                for ref in request.references
            )
            > self.config.max_total_reference_pixels
        ):
            raise LocalEditorError("resource_limited", "Qwen reference pixels exceed budget.")
        if request.strength is not None:
            raise LocalEditorError("unsupported", "Qwen-Image-2.1 has no strength control.")
        prompt = request_prompt_text(request)
        if len(prompt) > self.config.max_prompt_characters:
            raise LocalEditorError(QWEN21_PROMPT_TOO_LONG, "Qwen instruction is too long.")
        return self._check_prompt(
            prompt,
            [
                _SizedImage(size.width, size.height),
                *(
                    _SizedImage(ref.image.descriptor.size.width, ref.image.descriptor.size.height)
                    for ref in request.references
                ),
            ],
            plan.requested_output_size,
            plan,
        )

    def _validate_geometry(self, width: int, height: int) -> None:
        if (
            min(width, height) < self.config.source_min_side
            or max(width, height) > self.config.source_max_side
            or width * height > self.config.source_max_pixels
            or width % self.config.source_size_multiple != 0
            or height % self.config.source_size_multiple != 0
        ):
            raise LocalEditorError("invalid_image", "Qwen source geometry is invalid.")

    def _decode_inputs(self, request: EditRequest) -> tuple[Image.Image, tuple[Image.Image, ...]]:
        try:
            source = _decode_image(request.source, "RGB")
            references = tuple(_decode_image(ref.image, "RGB") for ref in request.references)
        except (OSError, ValueError) as error:
            raise LocalEditorError(
                "invalid_image", "Qwen source or reference is invalid."
            ) from error
        return source, references

    def _result(
        self,
        request: EditRequest,
        image: Image.Image,
        observation: QwenGeometryObservation | None = None,
    ) -> EditorResult:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=False)
        data = buffer.getvalue()
        if not 0 < len(data) <= self.config.max_output_bytes:
            raise LocalEditorError("output_too_large", "Qwen output exceeded its byte bound.")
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
                            else "transformer-q4-k-m-text-encoder-int8-convrot-vae-f32"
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
                qwen_geometry=observation,
                source_sha256=request.source.descriptor.sha256 if observation is not None else None,
                reference_inputs=reference_input_manifest(request),
            ),
        )

    def _generator_device(self) -> str:
        return f"cuda:{self.config.gpu_id}" if self.config.device == "cuda" else "cpu"


class _HasSize(Protocol):
    @property
    def size(self) -> tuple[int, int]: ...


@dataclass(frozen=True, slots=True)
class _SizedImage:
    """Geometry-only stand-in used by admission before any image is decoded."""

    width: int
    height: int

    @property
    def size(self) -> tuple[int, int]:
        return (self.width, self.height)


def flatten_rgba_over_white(image: Image.Image) -> Image.Image:
    """Return RGB output; the pinned VAE decodes four channels (RGBA).

    Alpha is composited over white, the convention the pinned pipeline itself uses
    when it hands an RGBA condition image to the vision encoder.
    """

    if image.mode == "RGB":
        return image
    if image.mode != "RGBA":
        raise LocalEditorError("invalid_output", "Qwen returned an unexpected image mode.")
    flattened = Image.new("RGB", image.size, (255, 255, 255))
    flattened.paste(image, mask=image.getchannel("A"))
    return flattened


def _same_images(left: Sequence[Image.Image], right: Sequence[Image.Image]) -> bool:
    if len(left) != len(right):
        return False
    return all(
        a is b or (a.size == b.size and a.mode == b.mode and a.tobytes() == b.tobytes())
        for a, b in zip(left, right, strict=True)
    )


def _validate_call(pipeline: object) -> None:
    if not callable(pipeline):
        raise LocalEditorError("unsupported_runtime", "Qwen pipeline is not callable.")
    parameters = inspect.signature(pipeline).parameters
    if _REQUIRED_CALL_PARAMETERS - parameters.keys():
        raise LocalEditorError(
            "unsupported_runtime", "Qwen pipeline lacks the audited reference-edit controls."
        )
    if {"mask_image", "strength"} & parameters.keys():
        raise LocalEditorError(
            "unsupported_runtime", "Qwen pipeline API differs from the audited revision."
        )


def _finite_denoise_callback(
    torch: ModuleType,
) -> Callable[[Any, int, Any, dict[str, Any]], dict[str, Any]]:
    def callback(
        pipeline: Any, step: int, _timestep: Any, callback_kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        if "latents" not in callback_kwargs:
            raise LocalEditorError(
                _FINITE_STAGE_CODES["denoise"], "Qwen denoise instrumentation is unavailable."
            )
        _require_finite(callback_kwargs.get("latents"), torch, "denoise")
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
    scheduler = getattr(pipeline, "scheduler", None)
    if not callable(register_forward_hook) or not callable(getattr(scheduler, "step", None)):
        raise LocalEditorError("unsupported_runtime", "Qwen finite-value hooks are unavailable.")

    def transformer_output_guard(_module: Any, _inputs: Any, output: Any) -> None:
        _require_finite(output, torch, "transformer")

    hook = register_forward_hook(transformer_output_guard)
    if not callable(getattr(hook, "remove", None)):
        raise LocalEditorError("unsupported_runtime", "Qwen transformer hook is invalid.")
    pipeline._image_correction_finite_hook_handles = [hook]
    for owner, name, stage in (
        (pipeline, "encode_prompt", "prompt"),
        (pipeline, "prepare_latents", "latent_init"),
        (scheduler, "step", "scheduler_step"),
        (getattr(pipeline, "vae", None), "decode", "decode"),
    ):
        original = getattr(owner, name, None)
        if owner is None or not callable(original):
            raise LocalEditorError("unsupported_runtime", "Qwen finite-value stage is unavailable.")

        def guarded(
            *args: Any,
            _original: Callable[..., Any] = original,
            _stage: str = stage,
            **kwargs: Any,
        ) -> Any:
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
    code = _FINITE_STAGE_CODES.get(stage)
    if code is None:
        raise RuntimeError("unknown Qwen finite-value stage")
    for tensor in _bounded_tensors(value, torch):
        if not tensor.is_floating_point():
            continue
        try:
            finite = bool(torch.isfinite(tensor).all().item())
        except (AttributeError, RuntimeError, TypeError, ValueError) as error:
            raise LocalEditorError(code, "Qwen finite-value validation failed.") from error
        if not finite:
            raise LocalEditorError(code, "Qwen produced non-finite intermediate values.")


class _DiscardedLogits:
    """Factory for the zero-width replacement of the unused text-encoder ``lm_head``."""

    @staticmethod
    def build(torch: ModuleType) -> Any:
        class ZeroWidthHead(torch.nn.Module):  # type: ignore[misc, name-defined]
            """The pinned pipeline reads hidden states only; logits are never used.

            The pinned WeeLLM streamer leaves ``lm_head`` on the meta device (it is not
            tied and not streamed), and transformers 5.17 computes full-vocabulary
            logits in ``forward``. A zero-width view keeps the call valid at no cost.
            """

            def forward(self, hidden_states: Any) -> Any:
                return hidden_states[..., :0]

        return ZeroWidthHead()


class _PinnedPromptTokenizer:
    """The two tokenizer calls admission needs, over the pinned ``tokenizer.json``.

    The parent service keeps this object for its whole lifetime, so it uses only the
    Rust ``tokenizers`` library: ``transformers.AutoTokenizer`` would import torch and
    transformers into the parent (about 0.7 GB RSS and seconds of startup, R2 WP4 QA).
    Token-for-token parity with the pinned ``AutoTokenizer`` is a checked test.
    """

    __slots__ = ("_tokenizer",)

    def __init__(self, tokenizer: Any) -> None:
        self._tokenizer = tokenizer

    def __call__(self, text: str, add_special_tokens: bool = False) -> dict[str, list[int]]:
        if add_special_tokens:
            raise ValueError("Qwen admission never adds special tokens")
        encoding = self._tokenizer.encode(text, add_special_tokens=False)
        return {"input_ids": [int(token) for token in encoding.ids]}

    def reserved_tokens(self) -> tuple[str, ...]:
        """Every added token of the pinned ``tokenizer.json``, in id order."""

        decoder = self._tokenizer.get_added_tokens_decoder()
        return tuple(str(decoder[token_id].content) for token_id in sorted(decoder))

    def convert_tokens_to_ids(self, token: str) -> int:
        token_id = self._tokenizer.token_to_id(token)
        if type(token_id) is not int:
            raise KeyError("Qwen tokenizer lacks a required special token")
        return token_id


def _reserved_tokens(tokenizer: Any) -> tuple[str, ...]:
    """Return the pinned tokenizer's added tokens; refuse if they cannot be read."""
    try:
        return _shared_reserved_tokens(tokenizer)
    except ValueError as error:
        raise LocalEditorError("setup_required", "Qwen reserved tokens are unreadable.") from error


def _load_pinned_tokenizer(config: Qwen21BackendConfig) -> tuple[Any, int]:
    """Load the pinned processor ``tokenizer.json`` offline and derive the system-token drop."""

    _verify_local_component_policy(config.official_snapshot_path)
    tokenizers = importlib.import_module("tokenizers")
    tokenizer_file = config.official_snapshot_path / "processor" / "tokenizer.json"
    tokenizer = _PinnedPromptTokenizer(tokenizers.Tokenizer.from_file(str(tokenizer_file)))
    system = "<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n"
    drop = len(tokenizer(system, add_special_tokens=False)["input_ids"])
    return tokenizer, drop


def _generation_policy_json(value: str) -> str:
    """Apply the configuration-family byte ceiling before any stored policy parse."""
    if not isinstance(value, str) or len(value.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ValueError("generation settings exceed the configuration byte limit")
    return value


@contextmanager
def _generation_precision_scope(config: Qwen21BackendConfig, torch: Any) -> Any:
    enabled = (
        config.generation_settings_json is not None
        and loads_bounded(
            _generation_policy_json(config.generation_settings_json),
            max_depth=MAX_STORED_JSON_DEPTH,
        )["mode"]
        != "disabled"
    )
    # The selected runtime resolves dtype using the current CUDA device.
    with torch.cuda.device(config.gpu_id) if enabled else nullcontext():
        if enabled and config.dtype == "bfloat16" and not torch.cuda.is_bf16_supported():
            raise LocalEditorError(
                "unsupported_runtime",
                "Configured generation precision is unsupported on this device.",
            )
        yield


def _load_pinned_qwen21_pipeline(config: Qwen21BackendConfig) -> tuple[Any, ModuleType]:
    """Build the source-verified Qwen-Image-2.1 class with WeeLLM-streamed components."""

    tf32_environment(config.allow_tf32)
    if config.safetensors_package_json is not None:
        from .editor_safetensors import load_safetensors_pipeline

        return load_safetensors_pipeline(config, "qwen_image_2_1")

    if any(
        os.environ.get(name) != "1"
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE")
    ):
        raise LocalEditorError("unsupported_runtime", "Qwen runtime must be fully offline.")
    # The pinned WeeLLM Qwen3-VL streamer reads the text-encoder config with
    # ``trust_remote_code=True``; this policy check keeps any code out of the snapshot.
    _verify_local_component_policy(config.official_snapshot_path)
    from .editor_safetensors import admit_float32_streaming

    admit_float32_streaming(config, "qwen_image_2_1")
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
        raise LocalEditorError("unsupported_runtime", "Qwen runtime versions are not pinned.")
    try:
        verify_pinned_diffusers(diffusers)
    except RuntimePinError as error:
        raise LocalEditorError(
            "unsupported_runtime", "Qwen runtime versions are not pinned."
        ) from error
    _verify_weellm_provenance(distribution)
    if not module_is_from_distribution(weellm, distribution, "weellm/__init__.py"):
        raise LocalEditorError(
            "unsupported_runtime", "Imported WeeLLM is not the verified distribution."
        )
    pipeline_class = getattr(diffusers, _PIPELINE_CLASS, None)
    if pipeline_class is None:
        raise LocalEditorError("unsupported_runtime", "Qwen-Image-2.1 class is unavailable.")
    _validate_call(pipeline_class.__new__(pipeline_class))
    base = getattr(weellm, "WeeImageToImagePipeline", None)
    if not isinstance(base, type):
        raise LocalEditorError("unsupported_runtime", "WeeLLM image pipeline is unavailable.")

    base_text_encoder_loader: Any = getattr(base, "_load_text_encoders", None)
    if not callable(base_text_encoder_loader):
        raise LocalEditorError("unsupported_runtime", "WeeLLM text-encoder loader is unavailable.")

    class QwenImage21Builder(base):  # type: ignore[misc, valid-type]
        @staticmethod
        def _resolve_dtype(device: str, torch_dtype: Any) -> Any:
            try:
                return exact_weellm_dtype(base, device, torch_dtype, torch)
            except RuntimeError as error:
                raise LocalEditorError("unsupported_runtime", str(error)) from error

        _is_edit_model = True

        @classmethod
        def _get_diffusers_pipeline_class(cls, _index: dict[str, object]) -> str:
            return _PIPELINE_CLASS

        @staticmethod
        def _load_text_encoders(*args: Any, **kwargs: Any) -> dict[str, Any]:
            # Pinned WeeLLM keeps text-encoder streamers only in hook closures; attach
            # each one to its module so the adapter can verify the file it reads.
            streamers: dict[str, Any] = base_text_encoder_loader(*args, **kwargs)
            components = kwargs.get("out", args[6] if len(args) > 6 else None)
            if not isinstance(components, dict):
                raise LocalEditorError(
                    "unsupported_runtime", "WeeLLM text-encoder loader signature changed."
                )
            for key, streamer in streamers.items():
                module = components.get(key)
                if module is None:
                    raise LocalEditorError(
                        "unsupported_runtime", "WeeLLM did not build the text encoder."
                    )
                module._weellm_streamer = streamer
            return streamers

    device = f"cuda:{config.gpu_id}"
    try:
        cache_fits = not config.cache_to_ram or weellm_ram_cache_fits(
            (
                config.official_snapshot_path,
                config.transformer_gguf_path,
                config.text_encoder_path,
                config.vae_path,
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
    with _generation_precision_scope(config, torch), torch_tf32_scope(torch, config.allow_tf32):
        wrapper = QwenImage21Builder.from_pretrained(
            config.official_snapshot_path,
            device=device,
            torch_dtype=getattr(torch, config.dtype),
            prefetch=config.prefetch,
            cache_to_ram=config.cache_to_ram,
            transformer_path=config.transformer_gguf_path,
            text_encoder_path=config.text_encoder_path,
            vae_path=config.vae_path,
            vram_budget_gb=weellm_budget_gb(config.vram_budget_bytes),
            ram_budget_gb=weellm_budget_gb(config.ram_budget_bytes),
        )
        pipeline = getattr(wrapper, "_pipeline", None)
        if pipeline is None or pipeline.__class__.__name__ != _PIPELINE_CLASS:
            raise LocalEditorError(
                "unsupported_runtime", "WeeLLM did not construct Qwen-Image-2.1."
            )
        verify_qwen21_runtime_components(pipeline, config)
        text_encoder = pipeline.text_encoder
        text_encoder.lm_head = _DiscardedLogits.build(torch)
        vae = pipeline.vae
        for enabled, enable_name, disable_name in (
            (config.enable_vae_tiling, "enable_tiling", "disable_tiling"),
            (config.enable_vae_slicing, "enable_slicing", "disable_slicing"),
        ):
            method = getattr(vae, enable_name if enabled else disable_name, None)
            if not callable(method):
                raise LocalEditorError("unsupported_runtime", "Qwen VAE controls are unavailable.")
            method()
        return pipeline, torch


def verify_qwen21_runtime_components(pipeline: Any, config: Qwen21BackendConfig) -> None:
    """Fail closed when WeeLLM swallowed a component error or bound other weights.

    WeeLLM logs VAE, processor and tokenizer failures as warnings, so this checks
    that every component exists and reads exactly the configured files: the
    transformer through the reviewed GGUF key map with exact shape coverage, the
    text encoder and VAE through seekers whose tensor sets equal the file headers.
    """

    for name in ("processor", "scheduler", "text_encoder", "transformer", "vae"):
        if getattr(pipeline, name, None) is None:
            raise LocalEditorError("unsupported_runtime", f"Qwen component {name} is missing.")
    vae_streamer = getattr(pipeline, "vae_streamer", None)
    vae = pipeline.vae
    if vae_streamer is None or not any(cls.__name__ == _VAE_CLASS for cls in type(vae).__mro__):
        raise LocalEditorError("unsupported_runtime", "Qwen VAE was not streamed as audited.")
    _verify_transformer_coverage(pipeline.transformer, config.transformer_gguf_path)
    text_streamer = getattr(pipeline.text_encoder, "_weellm_streamer", None)
    for streamer, path, label in (
        (text_streamer, config.text_encoder_path, "text encoder"),
        (vae_streamer, config.vae_path, "VAE"),
    ):
        seeker = getattr(streamer, "_seeker", None) or getattr(streamer, "seeker", None)
        weight_map = getattr(seeker, "weight_map", None)
        if not isinstance(weight_map, dict) or set(weight_map) != set(
            read_safetensors_header(path)
        ):
            raise LocalEditorError(
                "unsupported_runtime", f"Qwen {label} does not read the configured file."
            )


def _verify_transformer_coverage(transformer: Any, gguf_path: Path) -> None:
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
            "unsupported_runtime", "Pinned WeeLLM Qwen tensor metadata is unavailable."
        )
    if getattr(keymap, "__name__", None) != QWEN21_GGUF_KEYMAP:
        raise LocalEditorError(
            "unsupported_runtime", "Pinned WeeLLM selected an unreviewed Qwen key map."
        )
    try:
        expected = {
            str(name): tuple(int(value) for value in tensor.shape)
            for name, tensor in state_dict().items()
        }
        observed, consumed = _flux2_gguf_mapped_shapes(tensor_meta)
    except (AttributeError, TypeError, ValueError) as error:
        raise LocalEditorError(
            "unsupported_runtime", "Qwen GGUF tensors do not exactly cover the model."
        ) from error
    if (
        len(expected) != TRANSFORMER_RAW_TENSOR_COUNT
        or set(weight_map) != set(tensor_meta)
        or observed != expected
        or consumed != _gguf_tensor_names(gguf_path)
    ):
        raise LocalEditorError(
            "unsupported_runtime", "Qwen GGUF tensors do not exactly cover the model."
        )
