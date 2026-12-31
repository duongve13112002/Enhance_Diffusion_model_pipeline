"""Generic local-editor registry and the real Diffusers SDXL inpainting backend."""

from __future__ import annotations

import gc
import hashlib
import importlib
import io
import math
import time
import unicodedata
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

from PIL import Image

from image_correction.auto_reference_access import AutomaticReferenceImage

from .config import SDXL_INPAINT_REVISION
from .contracts import ImageSize
from .csv_glossary import (
    CompiledGlossary,
    render_glossary_text,
    require_optional_compiled_glossary,
)
from .edit_compiler import CompiledEditorInstruction, compile_edit_instruction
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
    request_item_parts,
    request_user_sentence,
    requirement_is_positive_repair,
)
from .editor_progress import pipeline_step_total, report_denoise_step
from .image_headers import displayed_image, read_image_orientation, require_single_frame_image
from .paths import resolve_project_path, resolve_project_root
from .reference_prompt_compiler import (
    SDXL_CLIP_PROMPT_ID,
    ReferencePromptError,
    compiled_instruction_for_text,
)
from .resources import tf32_environment, torch_tf32_scope, validate_device_dtype
from .runtime_pins import verify_pinned_diffusers

SDXL_BACKEND_ID = "sdxl_inpaint"
SDXL_MODEL_ID = "sdxl-inpaint-0.1"
# Artifact-bound runtime label; equals runtime_pins.DIFFUSERS_RUNTIME_LABEL.
SDXL_RUNTIME_REVISION = "diffusers-0.41.0.dev0-e0118ade2f60"


def sdxl_stored_dtypes(config: SdxlBackendConfig) -> tuple[str, ...] | None:
    """Read verified selected files, never infer stored dtype from the variant name."""
    from .editor_safetensors import _headers
    from .model_artifacts import ArtifactRole, load_artifact_manifest
    from .paths import ProjectPaths

    try:
        manifest = load_artifact_manifest(
            ProjectPaths(config.project_root), config.artifact_manifest_path
        )
        headers = [
            header
            for item in manifest.files
            if item.role is ArtifactRole.MODEL
            for header in _headers(config.snapshot_path / item.filename).values()
        ]
    except (OSError, ValueError, RuntimeError):
        return None
    kinds = {header.dtype for header in headers if header.dtype != "I64"}
    names = {"F16": "float16", "BF16": "bfloat16", "F32": "float32"}
    return tuple(sorted(names[kind] for kind in kinds)) if kinds else None


class LocalEditorError(RuntimeError):
    """A bounded backend failure without provider or payload details."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = False


@dataclass(frozen=True, slots=True)
class BackendCompatibilityKey:
    """Fields that must match before requests may share one native model call."""

    backend_id: str
    capability_id: str
    width: int
    height: int
    mask_transport: MaskTransport
    prompt_revision: str
    reference_identity: tuple[tuple[str, str, str], ...] = ()
    # Per-request strength override (served Images Edit only); one native call takes one
    # strength, so requests with different overrides never share a batch.
    strength: float | None = None
    condition_size_policy: str | None = None
    effective_condition_resolution: int | None = None
    sizing_plan_digest: str | None = None


@dataclass(frozen=True, slots=True)
class EditorWorkItem:
    """One validated request plus its application-owned monotonic deadline."""

    request: EditRequest
    deadline_monotonic: float | None = None
    # When the managed service admitted this caller (R2 P2-A evidence for sizing the
    # batch window from measured arrival gaps); None outside a managed service.
    admitted_monotonic: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.request, EditRequest):
            raise ValueError("editor work item request is invalid")
        for value in (self.deadline_monotonic, self.admitted_monotonic):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError("editor work item deadline or admission time is invalid")


class EditorBackend(Protocol):
    """Provider-neutral batch interface implemented by model-specific adapters."""

    backend_id: str

    def compatibility_key(self, request: EditRequest) -> Hashable: ...

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]: ...

    def unload(self) -> None: ...


class EditorBackendRegistry:
    """Explicit backend registry; unknown or duplicate providers fail closed."""

    def __init__(self) -> None:
        self._backends: dict[str, EditorBackend] = {}

    def register(self, backend: EditorBackend) -> None:
        backend_id = getattr(backend, "backend_id", None)
        if not isinstance(backend_id, str) or not backend_id:
            raise ValueError("editor backend identity is invalid")
        if backend_id in self._backends:
            raise ValueError("editor backend identity is already registered")
        self._backends[backend_id] = backend

    def resolve(self, backend_id: str) -> EditorBackend:
        try:
            return self._backends[backend_id]
        except KeyError:
            raise LocalEditorError(
                "unsupported_backend", "Local editor backend is unavailable."
            ) from None

    def compatibility_key(self, request: EditRequest) -> Hashable:
        return self.resolve(request.capabilities.backend_id).compatibility_key(request)

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        items = tuple(work_items)
        if not items:
            raise ValueError("editor batch must not be empty")
        backend_ids = {item.request.capabilities.backend_id for item in items}
        if len(backend_ids) != 1:
            raise LocalEditorError("incompatible_batch", "Local editor batch is incompatible.")
        backend = self.resolve(next(iter(backend_ids)))
        keys = {backend.compatibility_key(item.request) for item in items}
        if len(keys) != 1:
            raise LocalEditorError("incompatible_batch", "Local editor batch is incompatible.")
        results = tuple(backend.edit_batch(items))
        if len(results) != len(items):
            raise LocalEditorError(
                "runtime_failed", "Local editor returned the wrong result count."
            )
        return results

    def unload(self) -> None:
        errors: list[BaseException] = []
        for backend in self._backends.values():
            try:
                backend.unload()
            except BaseException as error:
                errors.append(error)
        if errors:
            raise LocalEditorError("cleanup_failed", "Local editor cleanup failed.") from errors[0]


@dataclass(frozen=True, slots=True)
class SdxlRawInferenceItem:
    """Capability-free input used by the shared SDXL inference core."""

    prompt: str
    source: Image.Image
    mask: Image.Image
    seed: int
    # None uses the configured strength; one native call admits one strength.
    strength: float | None = None


@dataclass(frozen=True, slots=True)
class SdxlBackendConfig:
    """Trusted SDXL runtime settings that inference requests cannot override."""

    project_root: Path
    snapshot_path: Path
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
    enable_model_cpu_offload: bool
    enable_vae_tiling: bool
    enable_vae_slicing: bool
    allow_tf32: bool
    weights_variant: str
    artifact_manifest_path: str
    artifact_manifest_sha256: str
    max_prompt_characters: int
    max_negative_prompt_characters: int
    # R3-A1: the listener's optional negative prompt; None sends no negative prompt.
    negative_prompt: str | None = None
    # B3 (decision 366(3)): this CUDA worker's allocator budget and reserve, set as its
    # ``set_per_process_memory_fraction`` before the pipeline loads; both None on the CPU.
    vram_budget_bytes: int | None = None
    vram_reserve_bytes: int | None = None
    glossary: CompiledGlossary | None = None

    def __post_init__(self) -> None:
        require_optional_compiled_glossary(self.glossary)
        if self.weights_variant not in {"fp16", "none"} or type(self.allow_tf32) is not bool:
            raise ValueError("SDXL weights_variant or allow_tf32 is invalid")
        if self.device == "cuda":
            if (
                type(self.vram_budget_bytes) is not int
                or type(self.vram_reserve_bytes) is not int
                or self.vram_budget_bytes < 1
                or self.vram_reserve_bytes < 0
            ):
                raise ValueError("CUDA SDXL requires an integer GPU budget and reserve")
        elif (self.vram_budget_bytes, self.vram_reserve_bytes) != (None, None):
            raise ValueError("CPU SDXL has no GPU budget or reserve")
        if self.device == "cpu" and self.dtype != "float32":
            raise ValueError("CPU SDXL requires float32; no implicit substitution")
        root = resolve_project_root(self.project_root)
        snapshot = resolve_project_path(
            root,
            self.snapshot_path,
            approved_directories={"models"},
            require_exists=True,
        )
        object.__setattr__(self, "project_root", root)
        object.__setattr__(self, "snapshot_path", snapshot)
        if self.device not in {"cpu", "cuda"} or self.dtype not in {
            "float16",
            "bfloat16",
            "float32",
        }:
            raise ValueError("SDXL device or dtype is invalid")
        if self.device == "cpu" and (self.gpu_id is not None or self.enable_model_cpu_offload):
            raise ValueError("CPU SDXL cannot own CUDA offload settings")
        if self.device == "cuda" and (type(self.gpu_id) is not int or self.gpu_id < 0):
            raise ValueError("CUDA SDXL requires a non-negative GPU ID")
        for integer_value in (
            self.source_min_side,
            self.source_max_side,
            self.source_max_pixels,
            self.source_size_multiple,
            self.inference_steps,
            self.max_prompt_characters,
        ):
            if type(integer_value) is not int or integer_value < 1:
                raise ValueError("SDXL integer settings must be positive")
        smallest_valid_side = (
            (self.source_min_side + self.source_size_multiple - 1)
            // self.source_size_multiple
            * self.source_size_multiple
        )
        if (
            self.source_min_side > self.source_max_side
            or smallest_valid_side > self.source_max_side
            or self.source_max_pixels < smallest_valid_side**2
            or self.max_prompt_characters < 1_024
        ):
            raise ValueError("SDXL geometry or step count exceeds its bound")
        for numeric_value in (self.guidance_scale, self.strength):
            if (
                isinstance(numeric_value, bool)
                or not isinstance(numeric_value, (int, float))
                or not math.isfinite(numeric_value)
            ):
                raise ValueError("SDXL numeric settings must be finite")
        if not 0 < self.strength < 1 or not self.guidance_scale >= 0:
            raise ValueError("SDXL guidance or strength is outside the supported bound")
        if type(self.max_output_bytes) is not int or self.max_output_bytes < 1:
            raise ValueError("SDXL output byte bound is invalid")
        if any(
            type(value) is not bool
            for value in (
                self.enable_model_cpu_offload,
                self.enable_vae_tiling,
                self.enable_vae_slicing,
            )
        ):
            raise ValueError("SDXL lifecycle settings must be boolean")
        negative = self.negative_prompt
        if type(self.max_negative_prompt_characters) is not int or (
            self.max_negative_prompt_characters < 1
        ):
            raise ValueError("SDXL negative prompt character limit must be positive")
        if negative is not None and (
            not isinstance(negative, str)
            or not negative.strip()
            or len(negative) > self.max_negative_prompt_characters
            or any(unicodedata.category(char) == "Cc" for char in negative)
        ):
            raise ValueError("SDXL negative prompt must be bounded printable text")


@dataclass(slots=True)
class SdxlDiffusersBackend:
    """One lazy SDXL pipeline; compatible requests execute as one list batch."""

    config: SdxlBackendConfig
    pipeline_loader: Callable[..., Any] | None = field(default=None, repr=False)
    torch_loader: Callable[[], ModuleType] = field(
        default=lambda: importlib.import_module("torch"), repr=False
    )
    backend_id: str = field(default=SDXL_BACKEND_ID, init=False)
    _pipeline: Any | None = field(default=None, init=False, repr=False)
    _torch: ModuleType | None = field(default=None, init=False, repr=False)
    _precision: dict[str, bool] | None = field(default=None, init=False, repr=False)
    _precision_owner: dict[str, object] | None = field(default=None, init=False, repr=False)
    _precision_environment: dict[str, str | None] | None = field(
        default=None, init=False, repr=False
    )
    _stored_dtypes: tuple[str, ...] | None = field(default=None, init=False, repr=False)

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def load(self) -> None:
        """Load the pipeline now, so a worker can report readiness before inference."""

        self._load()

    def compatibility_key(self, request: EditRequest) -> BackendCompatibilityKey:
        self._validate_request(request)
        return BackendCompatibilityKey(
            backend_id=self.backend_id,
            capability_id=request.capabilities.capability_id,
            width=request.source.descriptor.size.width,
            height=request.source.descriptor.size.height,
            mask_transport=request.selected_mask_transport,
            prompt_revision=request.prompt_revision,
            strength=request.strength,
        )

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        items = tuple(work_items)
        if not items:
            raise LocalEditorError("invalid_request", "SDXL edit batch is empty.")
        keys = {self.compatibility_key(item.request) for item in items}
        if len(keys) != 1:
            raise LocalEditorError("incompatible_batch", "SDXL edit batch is incompatible.")
        sources: list[Image.Image] = []
        masks: list[Image.Image] = []
        prompts: list[str] = []
        now = time.monotonic()
        for item in items:
            if item.deadline_monotonic is not None and item.deadline_monotonic <= now:
                raise LocalEditorError("deadline_exceeded", "SDXL edit batch expired.")
            request = item.request
            source, mask = self._decode_inputs(request)
            sources.append(source)
            masks.append(mask)
            # The compiled V06 instruction stays the bound provenance record; SDXL is
            # not instruction-tuned and reads only 77 CLIP tokens, so it receives a
            # deterministic projection of the same validated request. A served Images
            # Edit request carries the caller's already projected prompt verbatim.
            glossary = self.config.glossary
            compile_edit_instruction(request, glossary=glossary)
            prompts.append(
                request.transport_prompt
                if request.transport_prompt is not None
                else sdxl_native_prompt(request, glossary=glossary)
            )
        raw_items = tuple(
            SdxlRawInferenceItem(
                prompt=prompt,
                source=source,
                mask=mask,
                seed=_request_seed(item.request, glossary=self.config.glossary),
                strength=item.request.strength,
            )
            for item, prompt, source, mask in zip(items, prompts, sources, masks, strict=True)
        )
        images = self.infer_raw_batch(raw_items)
        return tuple(
            self._result(item.request, image) for item, image in zip(items, images, strict=True)
        )

    def infer_raw_batch(self, raw_items: Sequence[SdxlRawInferenceItem]) -> tuple[Image.Image, ...]:
        """Execute one native list call without requiring capability claims.

        This is the common inference boundary used by both normal requests and
        pre-capability live qualification. Callers remain responsible for
        retaining raw outputs and attaching any higher-level contract identity.
        """

        items = tuple(raw_items)
        if not items:
            raise LocalEditorError("invalid_request", "SDXL raw batch is empty.")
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
            ):
                raise LocalEditorError("invalid_image", "SDXL raw batch input is invalid.")
        width, height = first_size
        if (
            min(width, height) < self.config.source_min_side
            or max(width, height) > self.config.source_max_side
            or width * height > self.config.source_max_pixels
            or width % self.config.source_size_multiple != 0
            or height % self.config.source_size_multiple != 0
        ):
            raise LocalEditorError("invalid_image", "SDXL raw batch geometry is invalid.")
        strength = batch_strength(tuple(item.strength for item in items), self.config.strength)
        pipeline, torch = self._load()
        for item in items:
            _require_prompt_within_encoder_limits(pipeline, item.prompt)
        generators = [
            torch.Generator(device=self._generator_device()).manual_seed(item.seed)
            for item in items
        ]
        # An unset negative prompt passes no argument: the pipeline then keeps zero
        # negative embeddings, while an empty string would be encoded as text.
        negative: dict[str, Any] = (
            {}
            if self.config.negative_prompt is None
            else {"negative_prompt": [self.config.negative_prompt] * len(items)}
        )
        try:
            with torch_tf32_scope(torch, self.config.allow_tf32) as tf32:
                from .resources import torch_precision_ownership

                self._precision_owner = torch_precision_ownership(torch, self.config.allow_tf32)
                self._precision = dict(tf32)
                self._precision_environment = tf32_environment(self.config.allow_tf32)
                output = pipeline(
                    prompt=[item.prompt for item in items],
                    **negative,
                    image=[item.source for item in items],
                    mask_image=[item.mask for item in items],
                    height=height,
                    width=width,
                    strength=strength,
                    num_inference_steps=self.config.inference_steps,
                    guidance_scale=self.config.guidance_scale,
                    generator=generators,
                    num_images_per_prompt=1,
                    output_type="pil",
                    return_dict=True,
                    callback_on_step_end=_report_sdxl_step,
                    callback_on_step_end_tensor_inputs=["latents"],
                )
        except Exception as error:
            from .resources import TorchPrecisionError

            if isinstance(error, TorchPrecisionError):
                raise LocalEditorError(error.code, str(error)) from error
            code = "out_of_memory" if _is_out_of_memory(error, torch) else "runtime_failed"
            raise LocalEditorError(code, "SDXL inference failed.") from error
        images = getattr(output, "images", None)
        if not isinstance(images, list) or len(images) != len(items):
            raise LocalEditorError("runtime_failed", "SDXL returned an invalid image batch.")
        if any(not isinstance(image, Image.Image) or image.size != first_size for image in images):
            raise LocalEditorError("invalid_output", "SDXL returned invalid image geometry.")
        return tuple(images)

    def unload(self) -> None:
        self._pipeline = None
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
            tf32_environment(self.config.allow_tf32)
            torch = self.torch_loader()
            from .resources import require_owned_torch_precision

            require_owned_torch_precision(torch, self.config.allow_tf32)
            from .editor_artifacts import verify_sdxl_inpaint_snapshot
            from .paths import ProjectPaths

            verify_sdxl_inpaint_snapshot(
                ProjectPaths(self.config.project_root),
                snapshot_path=self.config.snapshot_path,
                weights_variant=self.config.weights_variant,
                manifest_path=self.config.artifact_manifest_path,
                manifest_sha256=self.config.artifact_manifest_sha256,
            )
            try:
                validate_device_dtype(torch, self._generator_device(), self.config.dtype)
            except RuntimeError as error:
                raise LocalEditorError("unsupported_precision", str(error)) from error
            if self.config.device == "cuda":
                self._cap_allocator(torch)
            self._stored_dtypes = sdxl_stored_dtypes(self.config)
            dtype = getattr(torch, self.config.dtype)
            loader = self.pipeline_loader
            if loader is None:
                diffusers = importlib.import_module("diffusers")
                verify_pinned_diffusers(diffusers)
                loader = diffusers.AutoPipelineForInpainting.from_pretrained
            with torch_tf32_scope(torch, self.config.allow_tf32):
                pipeline = loader(
                    self.config.snapshot_path,
                    variant=None
                    if self.config.weights_variant == "none"
                    else self.config.weights_variant,
                    torch_dtype=dtype,
                    local_files_only=True,
                    use_safetensors=True,
                )
                # Checked before any device placement: the pipeline truncates a long
                # negative prompt silently, so an over-long one is a setup error.
                if not _negative_prompt_fits(pipeline, self.config.negative_prompt):
                    del pipeline
                    self.unload()
                    raise LocalEditorError(
                        "setup_required",
                        "SDXL negative prompt exceeds the text encoder token limit.",
                    )
                if self.config.enable_model_cpu_offload:
                    pipeline.enable_model_cpu_offload(gpu_id=self.config.gpu_id, device="cuda")
                else:
                    pipeline.to(self._generator_device())
                vae = pipeline.vae
                if self.config.enable_vae_tiling:
                    vae.enable_tiling()
                if self.config.enable_vae_slicing:
                    vae.enable_slicing()
                self._pipeline = pipeline
                self._torch = torch
                return pipeline, torch
        except LocalEditorError:
            raise
        except Exception as error:
            from .resources import TorchPrecisionError

            self.unload()
            if isinstance(error, TorchPrecisionError):
                raise LocalEditorError(error.code, str(error)) from error
            raise LocalEditorError(
                "setup_required", f"SDXL runtime setup failed ({type(error).__name__})."
            ) from error

    def _cap_allocator(self, torch: Any) -> None:
        """Bound this worker's caching allocator before the pipeline loads (366(3)).

        The parent admitted ``budget + reserve`` free before spawning this child; here the
        device's own total is the fraction base (torch multiplies by it). There is no second
        free check: this process's CUDA context has already taken part of the reserve.
        """

        from .resource_admission import AdmissionError, allocator_fraction

        budget, reserve = self.config.vram_budget_bytes, self.config.vram_reserve_bytes
        assert budget is not None and reserve is not None and self.config.gpu_id is not None
        index = self.config.gpu_id
        cuda = torch.cuda
        if cuda.memory_allocated(index) != 0:
            raise LocalEditorError("resource_limited", "The SDXL GPU allocator is not empty.")
        total = cuda.get_device_properties(index).total_memory
        try:
            fraction = allocator_fraction(budget, reserve, total, device_total_bytes=total)
        except AdmissionError:
            raise LocalEditorError(
                "resource_limited", "The SDXL GPU budget plus reserve exceeds the device."
            ) from None
        cuda.set_per_process_memory_fraction(fraction, index)

    def _generator_device(self) -> str:
        if self.config.device == "cuda":
            return f"cuda:{self.config.gpu_id}"
        return "cpu"

    def _validate_request(self, request: EditRequest) -> None:
        capabilities = request.capabilities
        if (
            capabilities.backend_id != self.backend_id
            or capabilities.provider_id != "diffusers"
            or capabilities.model_id != SDXL_MODEL_ID
            or capabilities.model_revision != SDXL_INPAINT_REVISION
            or capabilities.runtime_revision != SDXL_RUNTIME_REVISION
            or capabilities.mask_transport is not MaskTransport.NATIVE_MASK
            or capabilities.reference_support is not ReferenceSupport.NONE
            or request.selected_mask_transport is not MaskTransport.NATIVE_MASK
            or request.native_mask is None
            or request.native_mask.image.descriptor.media_type is not ImageMediaType.PNG
            or request.references
            or request.canvas.mode is not CanvasMode.SOURCE_SIZE
        ):
            raise LocalEditorError("unsupported", "SDXL request exceeds backend capabilities.")
        size = request.source.descriptor.size
        if (
            min(size.width, size.height) < self.config.source_min_side
            or max(size.width, size.height) > self.config.source_max_side
            or size.width * size.height > self.config.source_max_pixels
            or size.width % self.config.source_size_multiple != 0
            or size.height % self.config.source_size_multiple != 0
            or request.native_mask.image.descriptor.size != size
        ):
            raise LocalEditorError("invalid_image", "SDXL source and mask geometry is invalid.")

    def _decode_inputs(self, request: EditRequest) -> tuple[Image.Image, Image.Image]:
        assert request.native_mask is not None
        try:
            source = _decode_image(request.source, "RGB")
            mask = _decode_image(request.native_mask.image, "L")
        except (OSError, ValueError) as error:
            raise LocalEditorError(
                "invalid_image", "SDXL source or mask could not be decoded."
            ) from error
        expected = (
            request.source.descriptor.size.width,
            request.source.descriptor.size.height,
        )
        if source.size != expected or mask.size != expected:
            raise LocalEditorError("invalid_image", "SDXL source and mask geometry is invalid.")
        if set(mask.get_flattened_data()) - {0, 255}:
            raise LocalEditorError("invalid_mask", "SDXL native mask must be binary.")
        return source, mask

    def _result(self, request: EditRequest, image: object) -> EditorResult:
        if not isinstance(image, Image.Image) or image.size != (
            request.source.descriptor.size.width,
            request.source.descriptor.size.height,
        ):
            raise LocalEditorError("invalid_output", "SDXL returned invalid image geometry.")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=False)
        data = buffer.getvalue()
        if not 0 < len(data) <= self.config.max_output_bytes:
            raise LocalEditorError("output_too_large", "SDXL output exceeded its byte bound.")
        digest = hashlib.sha256(data).hexdigest()
        suffix = hashlib.sha256(f"{request.request_id}:{digest}".encode()).hexdigest()[:24]
        image_id = f"candidate-{suffix}"
        payload = ImagePayload(
            descriptor=ImageDescriptor(
                image_id=image_id,
                role=ImageRole.CANDIDATE,
                sha256=digest,
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=image.width, height=image.height),
                byte_count=len(data),
            ),
            data=data,
        )
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=payload,
            provenance=RawCandidateProvenance(
                execution_precision=TorchExecutionPrecision.model_validate(
                    {
                        "compute_dtype": self.config.dtype,
                        "weights_variant": self.config.weights_variant,
                        "weight_quantization": "none",
                        "stored_dtypes": self._stored_dtypes,
                        "weights_cast": None
                        if self._stored_dtypes is None
                        else any(dtype != self.config.dtype for dtype in self._stored_dtypes),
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
            ),
        )


def _decode_image(payload: ImagePayload | AutomaticReferenceImage, mode: str) -> Image.Image:
    if isinstance(payload, AutomaticReferenceImage):
        # In-process editors are not release-gate consumers; the carrier has no bytes.
        raise ValueError("automatic reference material is not available to in-process editors")
    # An animated or multi-frame input is refused, never silently read as frame 0.
    require_single_frame_image(payload.data)
    with Image.open(io.BytesIO(payload.data)) as loaded:
        expected_size = payload.descriptor.size.width, payload.descriptor.size.height
        if mode == "L":
            if "A" in loaded.getbands() or "transparency" in loaded.info:
                raise ValueError("native mask must not carry transparency")
            if read_image_orientation(payload.data, loaded) != 1:
                raise ValueError("native mask orientation must be identity")
            if loaded.size != expected_size:
                raise ValueError("decoded image geometry does not match its descriptor")
            return loaded.convert(mode)
        with displayed_image(payload.data, loaded) as display:
            if display.size != expected_size:
                raise ValueError("decoded image geometry does not match its descriptor")
            return display.convert(mode)


def batch_strength(overrides: Sequence[float | None], configured: float) -> float:
    """Return the one strength of a native call; mixed per-request overrides are refused."""

    effective = {configured if value is None else value for value in overrides}
    if len(effective) != 1:
        raise LocalEditorError("incompatible_batch", "Editor batch mixes strength overrides.")
    strength = next(iter(effective))
    if (
        isinstance(strength, bool)
        or not isinstance(strength, (int, float))
        or not math.isfinite(strength)
        or not 0 < strength < 1
    ):
        raise LocalEditorError("invalid_request", "Editor strength override is invalid.")
    return float(strength)


def request_prompt_text(request: EditRequest, *, glossary: CompiledGlossary | None = None) -> str:
    """Return the backend prompt: a served transport prompt verbatim, else the V06 text."""

    if request.transport_prompt is not None:
        return request.transport_prompt
    return compile_edit_instruction(request, glossary=glossary).text


def _request_seed(request: EditRequest, *, glossary: CompiledGlossary | None = None) -> int:
    if request.seed is not None:
        return request.seed
    instruction = compile_edit_instruction(request, glossary=glossary)
    material = f"{request.request_id}:{request.plan_sha256}:{instruction.sha256}".encode()
    return int.from_bytes(hashlib.sha256(material).digest()[:8], "big") & 0x7FFF_FFFF_FFFF_FFFF


def sdxl_native_prompt(request: EditRequest, *, glossary: CompiledGlossary | None = None) -> str:
    """Project a validated request onto a short prompt for a CLIP-conditioned inpainter.

    Target states of the repaired requirements come first, then the reviewed change
    instructions. Preserved content is omitted: naming it in the prompt
    pulls the masked region toward the content that must change (for example a
    "white ceramic mug" keeps a handle white). Order and text are deterministic, so
    the projection is reproducible from the same request.
    """

    targets = ", ".join(
        dict.fromkeys(
            " ".join(render_glossary_text(item.text, glossary).split())
            for item in request.requirements
            if requirement_is_positive_repair(item)
        )
    )
    parts = [targets] if targets else []
    parts.extend(
        " ".join(render_glossary_text(edit.change_instruction, glossary).split())
        for edit in request.edits
    )
    return ". ".join(dict.fromkeys(part.rstrip(". ") for part in parts if part.strip())) + "."


# Protocol-bound description of the ``sdxl_clip_v1`` projection hashed as its template.
SDXL_CLIP_TEMPLATE_V1 = (
    "SDXL_CLIP_V1\nwhitespace-collapsed repair requirement texts joined by ', ', then each "
    "change instruction; unique parts joined by '. ' and ended with '.'"
)


def compile_sdxl_clip_instruction(
    request: EditRequest, *, glossary: CompiledGlossary | None = None
) -> CompiledEditorInstruction:
    """Bind the exact ``sdxl_clip_v1`` text an SDXL route sends (R3-A1).

    SDXL has no reference or region-guide input, so a request with either is refused.
    """

    if request.references or request.region_guide is not None:
        raise ReferencePromptError(
            "prompt_reference_form_unavailable", "the SDXL CLIP projection has no reference form"
        )
    if request_item_parts(request):
        raise ReferencePromptError(
            "prompt_item_parts_unsupported", "the SDXL CLIP projection has no item description form"
        )
    if request.rewritten_intent is not None:
        # The 77-token CLIP string omits preservation text; a rewrite section cannot be added.
        raise ReferencePromptError(
            "route_has_no_rewrite_form", "the SDXL CLIP projection has no rewrite form"
        )
    if request_user_sentence(request) is not None:
        raise ReferencePromptError(
            "prompt_direct_form_unavailable", "the SDXL CLIP projection has no direct form"
        )
    return compiled_instruction_for_text(
        request,
        prompt_id=SDXL_CLIP_PROMPT_ID,
        text=sdxl_native_prompt(request, glossary=glossary),
        template_source=SDXL_CLIP_TEMPLATE_V1,
    )


def _require_prompt_within_encoder_limits(pipeline: Any, prompt: str) -> None:
    """Fail instead of letting a text encoder silently truncate the edit request."""

    for name in ("tokenizer", "tokenizer_2"):
        tokenizer = getattr(pipeline, name, None)
        if tokenizer is None:
            continue
        limit = getattr(tokenizer, "model_max_length", None)
        if type(limit) is not int or limit <= 0:
            raise LocalEditorError("setup_required", "SDXL tokenizer limit is unavailable.")
        count = len(tokenizer(prompt, truncation=False)["input_ids"])
        if count > limit:
            raise LocalEditorError(
                "prompt_too_long",
                "SDXL prompt exceeds the text encoder token limit.",
            )


def _negative_prompt_fits(pipeline: Any, negative_prompt: str | None) -> bool:
    """Return whether the configured negative prompt fits every text encoder."""

    if negative_prompt is None:
        return True
    try:
        _require_prompt_within_encoder_limits(pipeline, negative_prompt)
    except LocalEditorError:
        return False
    return True


def _is_out_of_memory(error: BaseException, torch: ModuleType) -> bool:
    """Recognize host allocation errors as well as backend-specific memory exhaustion."""

    if isinstance(error, MemoryError):
        return True
    out_of_memory = getattr(getattr(torch, "cuda", None), "OutOfMemoryError", ())
    return isinstance(error, out_of_memory) or "out of memory" in str(error).casefold()


def _report_sdxl_step(
    pipeline: Any, step: int, _timestep: Any, callback_kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Diffusers step-end callback: report progress and return the tensors unchanged."""

    report_denoise_step(step + 1, pipeline_step_total(pipeline))
    return callback_kwargs
