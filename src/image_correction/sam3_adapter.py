"""Lazy Transformers SAM 3 inference on validated, source-sized requests."""

from __future__ import annotations

import base64
import gc
import hashlib
import io
import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from heapq import nsmallest
from pathlib import Path
from typing import Any, Literal, Protocol, TypeVar, cast

from PIL import Image

from .image_headers import displayed_image, require_single_frame_image
from .masking import (
    MaskValidationError,
    encode_binary_mask,
    normalized_box_to_pixels,
    validate_mask_png,
)
from .resource_admission import AdmissionError, admit_free, allocator_fraction
from .resource_envelope import HostMemory, ResourceProbeError, probe_host_memory
from .resources import tf32_environment, torch_tf32_scope, validate_device_dtype
from .sam3_contracts import (
    MAX_MASK_BYTES,
    SAM_THRESHOLDS_VERSION,
    PixelBox,
    SamCandidate,
    SamProvenance,
    SamQuery,
    SamQueryResult,
    SamRequest,
    SamResponse,
    SamThresholds,
    SamWorkItem,
)
from .sam3_worker_protocol import MAX_GENERATION, ResultPayloadBudget

T = TypeVar("T")

SAM3_REPOSITORY = "facebook/sam3"
SAM3_REVISION = "3c879f39826c281e95690f02c7821c4de09afae7"
TRANSFORMERS_VERSION = "5.17.0"
# Protocol-bound (section 10): the one segmentation backend this adapter implements.
SAM3_BACKEND = "transformers_sam3"


class Sam3AdapterError(RuntimeError):
    """A bounded, redacted failure at the model boundary."""

    def __init__(self, code: str, message: str, *, diagnostic: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        # A worker child's ``failure_diagnostic`` (class and code names), for operator logs.
        self.diagnostic = diagnostic


class Sam3RuntimeLoader(Protocol):
    """Injectable loader so ordinary imports and CPU tests never load Transformers."""

    def __call__(self, config: Sam3AdapterConfig) -> tuple[Any, Any, Any]: ...


@dataclass(frozen=True, slots=True)
class Sam3AdapterConfig:
    """Immutable local runtime identity and finite postprocessing settings."""

    snapshot_path: Path
    device: str
    dtype: str
    attention_backend: str
    allow_tf32: bool
    # Required (profile values, decision 315): no source default for a threshold or a budget.
    instance_threshold: float
    mask_threshold: float
    max_response_bytes: int
    reuse_vision_features: bool = True
    model_repository: str = SAM3_REPOSITORY
    model_revision: str = SAM3_REVISION
    transformers_version: str = TRANSFORMERS_VERSION
    local_files_only: bool = True
    use_safetensors: bool = True
    # One CUDA worker's allocator budget and reserve (``segmentation.resources``, decision
    # 366(3)); both are required on CUDA and absent on the CPU.
    vram_budget_bytes: int | None = None
    vram_reserve_bytes: int | None = None
    # One worker's host-RAM budget (``segmentation.resources.ram_budget_bytes``), admitted
    # against available host memory before the weights load. Required on every device; the
    # ``None`` default exists only for dataclass field order and is refused.
    ram_budget_bytes: int | None = None

    def __post_init__(self) -> None:
        if type(self.allow_tf32) is not bool:
            raise ValueError("SAM allow_tf32 must be a strict boolean")
        if type(self.ram_budget_bytes) is not int or self.ram_budget_bytes < 1:
            raise ValueError("SAM 3 requires a positive integer host RAM budget")
        budgets = (self.vram_budget_bytes, self.vram_reserve_bytes)
        if self.device == "cpu":
            if budgets != (None, None):
                raise ValueError("CPU SAM 3 has no GPU budget or reserve")
        elif (
            type(self.vram_budget_bytes) is not int
            or type(self.vram_reserve_bytes) is not int
            or self.vram_budget_bytes < 1
            or self.vram_reserve_bytes < 0
        ):
            raise ValueError("CUDA SAM 3 requires an integer GPU budget and reserve")
        snapshot = self.snapshot_path.resolve(strict=False)
        object.__setattr__(self, "snapshot_path", snapshot)
        if self.device != "cpu" and not self.device.startswith("cuda:"):
            raise ValueError("SAM 3 device must be cpu or an explicit cuda index")
        if self.dtype not in {"float32", "float16", "bfloat16"}:
            raise ValueError("SAM 3 dtype is unsupported")
        if self.device == "cpu" and self.dtype != "float32":
            raise ValueError("CPU SAM 3 inference requires float32")
        if self.attention_backend not in {"sdpa", "eager"}:
            raise ValueError("SAM 3 attention backend is unsupported")
        for value in (self.instance_threshold, self.mask_threshold):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("SAM 3 thresholds must be finite numbers")
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("SAM 3 thresholds must be in [0, 1]")
        if type(self.reuse_vision_features) is not bool:
            raise ValueError("SAM 3 vision-feature reuse must be a boolean")
        if self.model_repository != SAM3_REPOSITORY or self.model_revision != SAM3_REVISION:
            raise ValueError("SAM 3 adapter requires the approved immutable model")
        if self.transformers_version != TRANSFORMERS_VERSION:
            raise ValueError("SAM 3 adapter requires the verified Transformers version")
        if self.local_files_only is not True or self.use_safetensors is not True:
            raise ValueError("SAM 3 loading must be local-only and safetensors-only")
        if (
            type(self.max_response_bytes) is not int
            or not 1 <= self.max_response_bytes <= 512 * 1024 * 1024
        ):
            raise ValueError("SAM 3 response budget is invalid")


def admit_worker_ram(
    config: Sam3AdapterConfig, host_probe: Callable[[], HostMemory] = probe_host_memory
) -> None:
    """Refuse the load when available host RAM is below this worker's budget (B3).

    Admission only: the child has no RSS cap, as for SDXL (PM answer Q3).
    """

    budget = config.ram_budget_bytes
    assert budget is not None  # refused in ``__post_init__``
    try:
        available = host_probe().available_bytes
    except ResourceProbeError:
        raise Sam3AdapterError("setup_required", "The host-memory probe failed.") from None
    if available < budget:
        raise Sam3AdapterError("out_of_memory", "Available host RAM is below the SAM 3 budget.")


def cap_worker_allocator(torch_module: Any, config: Sam3AdapterConfig) -> None:
    """Bound this worker's caching allocator to its budget before any weight loads.

    Same order as the DINO worker (B2): an empty allocator, the device's own total memory as
    the fraction base (torch multiplies the fraction by it), the fraction, then free memory
    after this process's CUDA context exists must still hold budget plus reserve. The parent
    holds the GPU lease; a budget that does not fit is refused, never clamped.
    """

    budget, reserve = config.vram_budget_bytes, config.vram_reserve_bytes
    if budget is None or reserve is None:
        raise Sam3AdapterError("setup_required", "CUDA SAM 3 has no GPU budget.")
    index = int(config.device.split(":", 1)[1])
    cuda = torch_module.cuda
    # The loader runs outside the inference error mapping, so a CUDA call that fails here
    # (bad ordinal, driver error) is typed as the adapter's setup error, never a raw RuntimeError.
    try:
        allocated = cuda.memory_allocated(index)
        total = cuda.get_device_properties(index).total_memory
    except (RuntimeError, ValueError, AssertionError):
        raise Sam3AdapterError("setup_required", "The SAM 3 GPU could not be queried.") from None
    if allocated != 0:
        raise Sam3AdapterError("out_of_memory", "The SAM 3 GPU allocator is not empty.")
    try:
        fraction = allocator_fraction(budget, reserve, total, device_total_bytes=total)
    except AdmissionError:
        raise Sam3AdapterError(
            "out_of_memory", "The SAM 3 GPU budget plus reserve exceeds the device."
        ) from None
    try:
        cuda.set_per_process_memory_fraction(fraction, index)
        free = cuda.mem_get_info(index)[0]
    except (RuntimeError, ValueError, AssertionError):
        raise Sam3AdapterError(
            "setup_required", "The SAM 3 GPU cap could not be applied."
        ) from None
    if not admit_free(budget, reserve, free):
        raise Sam3AdapterError(
            "out_of_memory", "Free GPU memory is below the SAM 3 budget plus reserve."
        )


class TransformersSam3RuntimeLoader:
    """Load the verified SAM 3 classes only when the first request runs."""

    def __init__(
        self,
        *,
        processor_class: Any | None = None,
        model_class: Any | None = None,
        torch_module: Any | None = None,
        host_probe: Callable[[], HostMemory] = probe_host_memory,
    ) -> None:
        self._processor_class = processor_class
        self._model_class = model_class
        self._torch_module = torch_module
        self._host_probe = host_probe

    def __call__(self, config: Sam3AdapterConfig) -> tuple[Any, Any, Any]:
        tf32_environment(config.allow_tf32)
        torch_module = self._torch_module
        processor_class = self._processor_class
        model_class = self._model_class
        if torch_module is None:
            import torch as torch_module
        from .resources import TorchPrecisionError, require_owned_torch_precision

        try:
            require_owned_torch_precision(torch_module, config.allow_tf32)
        except TorchPrecisionError as error:
            raise Sam3AdapterError(error.code, str(error)) from error
        if processor_class is None or model_class is None:
            import transformers

            if transformers.__version__ != config.transformers_version:
                raise Sam3AdapterError(
                    "dependency_mismatch", "The installed Transformers version is unsupported."
                )
            from transformers import Sam3Model, Sam3Processor

            processor_class = processor_class or Sam3Processor
            model_class = model_class or Sam3Model
        try:
            validate_device_dtype(torch_module, config.device, config.dtype)
        except RuntimeError as error:
            raise Sam3AdapterError("unsupported_precision", str(error)) from error
        admit_worker_ram(config, self._host_probe)
        if config.device != "cpu":
            cap_worker_allocator(torch_module, config)
        dtype = getattr(torch_module, config.dtype)
        common = {
            "local_files_only": True,
            "revision": config.model_revision,
            "trust_remote_code": False,
        }
        processor_factory: Any = processor_class
        model_factory: Any = model_class
        with torch_tf32_scope(torch_module, config.allow_tf32):
            processor = processor_factory.from_pretrained(config.snapshot_path, **common)
            model = model_factory.from_pretrained(
                config.snapshot_path,
                **common,
                use_safetensors=True,
                dtype=dtype,
                attn_implementation=config.attention_backend,
            )
            model.eval()
            model.to(config.device)
            return processor, model, torch_module


class Sam3Adapter:
    """Own one lazy model/processor pair and process compatible request batches."""

    def __init__(
        self,
        config: Sam3AdapterConfig,
        *,
        runtime_loader: Sam3RuntimeLoader | None = None,
    ) -> None:
        self.config = config
        self._runtime_loader = runtime_loader or TransformersSam3RuntimeLoader()
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()
        self._processor: Any | None = None
        self._model: Any | None = None
        self._torch: Any | None = None

    @property
    def loaded(self) -> bool:
        """Return whether this adapter currently owns model resources."""

        return self._model is not None

    def load(self) -> None:
        """Load the model and processor now, so a worker can report readiness first."""

        self._ensure_loaded()

    def with_runtime(self, action: Callable[[Any, Any, Any], T]) -> T:
        """Run ``action(processor, model, torch)`` on the loaded runtime under the inference lock.

        For tools that read the raw model outputs (the count dump); the model is loaded on
        first use through the same runtime loader as ``process_batch``.
        """

        with self._inference_lock:
            processor, model, torch_module = self._ensure_loaded()
            return action(processor, model, torch_module)

    def process_batch(self, work_items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        """Run one true backend batch while computing each source vision encoding once."""

        items = tuple(work_items)
        if not items:
            return ()
        with self._inference_lock:
            processor, model, torch_module = self._ensure_loaded()
            try:
                images = tuple(self._decode_image(item) for item in items)
                return self._infer(items, images, processor, model, torch_module)
            except Sam3AdapterError:
                raise
            except (MemoryError, RuntimeError) as error:
                from .resources import TorchPrecisionError

                if isinstance(error, TorchPrecisionError):
                    raise Sam3AdapterError(error.code, str(error)) from error
                if "out of memory" in str(error).casefold():
                    raise Sam3AdapterError(
                        "out_of_memory", "SAM 3 exhausted its configured device memory."
                    ) from error
                raise Sam3AdapterError("inference_failed", "SAM 3 inference failed.") from error
            except Exception as error:
                raise Sam3AdapterError(
                    "malformed_runtime_output", "SAM 3 returned invalid data."
                ) from error

    def unload(self) -> None:
        """Drop all owned model state and release the supported allocator cache."""

        with self._inference_lock, self._load_lock:
            torch_module = self._torch
            self._model = None
            self._processor = None
            self._torch = None
            gc.collect()
            if torch_module is not None and self.config.device.startswith("cuda:"):
                cuda = getattr(torch_module, "cuda", None)
                if cuda is not None and callable(getattr(cuda, "empty_cache", None)):
                    cuda.empty_cache()

    def _ensure_loaded(self) -> tuple[Any, Any, Any]:
        with self._load_lock:
            if self._model is None:
                if not self.config.snapshot_path.is_dir():
                    raise Sam3AdapterError(
                        "setup_required", "The configured SAM 3 snapshot is unavailable."
                    )
                processor, model, torch_module = self._runtime_loader(self.config)
                self._processor = processor
                self._model = model
                self._torch = torch_module
            return self._processor, self._model, self._torch

    def _decode_image(self, item: SamWorkItem) -> Image.Image:
        if not item.image_bytes:
            raise Sam3AdapterError("invalid_image", "SAM 3 image bytes are empty.")
        digest = hashlib.sha256(item.image_bytes).hexdigest()
        if digest != item.request.image_sha256:
            raise Sam3AdapterError("invalid_image", "SAM 3 image digest does not match metadata.")
        try:
            require_single_frame_image(item.image_bytes)
            with (
                Image.open(io.BytesIO(item.image_bytes)) as opened,
                displayed_image(item.image_bytes, opened) as display,
            ):
                image = display.convert("RGB")
        except (OSError, ValueError) as error:
            raise Sam3AdapterError("invalid_image", "SAM 3 image could not be decoded.") from error
        if image.size != (item.request.image_width, item.request.image_height):
            raise Sam3AdapterError("invalid_image", "SAM 3 image dimensions do not match metadata.")
        return image

    def _infer(
        self,
        items: tuple[SamWorkItem, ...],
        images: tuple[Image.Image, ...],
        processor: Any,
        model: Any,
        torch_module: Any,
    ) -> tuple[SamResponse, ...]:
        image_inputs = processor(images=list(images), return_tensors="pt")
        if "pixel_values" not in image_inputs or "original_sizes" not in image_inputs:
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 processor omitted required image tensors."
            )
        source_sizes = _sizes_to_tuples(image_inputs["original_sizes"])
        expected_sizes = tuple(
            (item.request.image_height, item.request.image_width) for item in items
        )
        if source_sizes != expected_sizes:
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 processor changed source-size metadata."
            )
        pixel_values = _move_tensor(
            image_inputs["pixel_values"],
            self.config.device,
            getattr(torch_module, self.config.dtype),
        )
        with (
            torch_module.inference_mode(),
            torch_tf32_scope(torch_module, self.config.allow_tf32) as tf32,
        ):
            from .resources import torch_precision_ownership

            precision_owner = torch_precision_ownership(torch_module, self.config.allow_tf32)
            precision_environment = tf32_environment(self.config.allow_tf32)
            flat_queries: list[SamQuery] = []
            image_indices: list[int] = []
            target_sizes: list[tuple[int, int]] = []
            for image_index, item in enumerate(items):
                for query in item.request.queries:
                    flat_queries.append(query)
                    image_indices.append(image_index)
                    target_sizes.append(source_sizes[image_index])

            prompt_inputs = self._prepare_prompts(flat_queries, target_sizes, processor)
            model_inputs = {
                key: _move_tensor(
                    value, self.config.device, getattr(torch_module, self.config.dtype)
                )
                for key, value in prompt_inputs.items()
                if key != "original_sizes"
            }
            if self.config.reuse_vision_features:
                vision = model.get_vision_features(pixel_values=pixel_values)
                expanded_vision = _select_vision_rows(vision, image_indices, torch_module)
                outputs = model(vision_embeds=expanded_vision, **model_inputs)
            else:
                expanded_pixels = _select_tensor_rows(pixel_values, image_indices, torch_module)
                outputs = model(pixel_values=expanded_pixels, **model_inputs)
            processed = processor.post_process_instance_segmentation(
                outputs,
                threshold=self.config.instance_threshold,
                mask_threshold=self.config.mask_threshold,
                target_sizes=target_sizes,
            )
        if not isinstance(processed, Sequence) or len(processed) != len(flat_queries):
            raise Sam3AdapterError(
                "malformed_postprocess_output", "SAM 3 postprocessor returned the wrong batch size."
            )

        provenance = SamProvenance.model_validate(
            {
                "model_revision": self.config.model_revision,
                "transformers_version": self.config.transformers_version,
                "device": "cuda" if self.config.device.startswith("cuda:") else "cpu",
                "dtype": self.config.dtype,
                "tf32": tf32,
            }
        )
        # Contract 0.2 (opted into by the request) reports the thresholds applied above.
        thresholds = SamThresholds(
            instance_threshold=float(self.config.instance_threshold),
            mask_threshold=float(self.config.mask_threshold),
        )
        responses = [
            SamResponse(
                schema_version=item.request.schema_version,
                thresholds=(
                    thresholds if item.request.schema_version == SAM_THRESHOLDS_VERSION else None
                ),
                request_id=item.request.request_id,
                image_id=item.request.image_id,
                tf32_environment=cast(dict[str, Literal["0", "1"] | None], precision_environment),
                precision_owner=precision_owner,
                results=tuple(
                    SamQueryResult(query_id=query.query_id, status="resource_limited")
                    for query in item.request.queries
                ),
                provenance=provenance,
            )
            for item in items
        ]

        budget = ResultPayloadBudget(MAX_GENERATION, responses, self.config.max_response_bytes)
        flat_index = 0
        for response_index, item in enumerate(items):
            current = responses[response_index]
            results = list(current.results)
            for result_index, query in enumerate(item.request.queries):
                result = self._parse_query_result(
                    query,
                    processed[flat_index],
                    item.request,
                    can_accept=partial(budget.admit, results[result_index]),
                )
                if result.status != "resource_limited":
                    results[result_index] = result
                flat_index += 1
            responses[response_index] = current.model_copy(update={"results": tuple(results)})
        return tuple(responses)

    def _prepare_prompts(
        self,
        queries: Sequence[SamQuery],
        target_sizes: Sequence[tuple[int, int]],
        processor: Any,
    ) -> Mapping[str, Any]:
        texts: list[str | None] = []
        boxes: list[list[list[float]] | None] = []
        labels: list[list[int] | None] = []
        any_boxes = False
        for query, (height, width) in zip(queries, target_sizes, strict=True):
            texts.append(query.text)
            if query.boxes:
                any_boxes = True
                boxes.append(
                    [
                        [float(box.x0), float(box.y0), float(box.x1), float(box.y1)]
                        for box in (
                            normalized_box_to_pixels(source_box, width, height)
                            for source_box in query.boxes
                        )
                    ]
                )
                labels.append(list(query.box_labels))
            else:
                boxes.append(None)
                labels.append(None)
        kwargs: dict[str, Any] = {
            "text": texts,
            "original_sizes": [list(size) for size in target_sizes],
            "return_tensors": "pt",
        }
        if any_boxes:
            kwargs["input_boxes"] = boxes
            kwargs["input_boxes_labels"] = labels
        prompt_inputs = processor(**kwargs)
        if not isinstance(prompt_inputs, Mapping):
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 processor returned invalid prompt tensors."
            )
        if "input_ids" not in prompt_inputs:
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 processor omitted text token tensors."
            )
        return prompt_inputs

    def _parse_query_result(
        self,
        query: SamQuery,
        raw: Any,
        request: SamRequest,
        *,
        can_accept: Callable[[SamQueryResult], bool],
    ) -> SamQueryResult:
        if not isinstance(raw, Mapping) or not {"scores", "boxes", "masks"}.issubset(raw):
            raise Sam3AdapterError(
                "malformed_postprocess_output", "SAM 3 postprocessor omitted candidate fields."
            )
        scores = _collection_view(raw["scores"])
        boxes = _collection_view(raw["boxes"])
        masks = _collection_view(raw["masks"])
        if not (len(scores) == len(boxes) == len(masks)):
            raise Sam3AdapterError(
                "malformed_postprocess_output", "SAM 3 candidate collection lengths differ."
            )
        parsed: list[tuple[float, tuple[int, int, int, int], bytes, int, str, int]] = []
        raw_detection_count = len(scores)
        staged_png_bytes = 0
        # Base64 expands every retained PNG by at least four thirds. Reserving this
        # much before candidate objects exist bounds raw-PNG retention below the
        # configured response budget; exact JSON/frame admission happens below.
        staged_png_budget = self.config.max_response_bytes * 3 // 4
        width, height = request.image_width, request.image_height
        cutoff = None
        keys = []
        if raw_detection_count > query.max_candidates and _can_skip_discarded_pngs(
            width, height, query.max_candidates, staged_png_budget
        ):
            try:
                keys = [
                    _candidate_key(scores[index], boxes[index], width, height)
                    for index in range(raw_detection_count)
                ]
            except Exception:
                # Replay in processor order so an earlier malformed mask takes precedence.
                pass
            else:
                cutoff = nsmallest(query.max_candidates, keys)[-1]
        candidate_budget_exceeded = False
        for candidate_index in range(raw_detection_count):
            key = (
                _candidate_key(scores[candidate_index], boxes[candidate_index], width, height)
                if cutoff is None
                else keys[candidate_index]
            )
            # Convert only this raw mask. Calling ``tolist`` on the full N x H x W
            # tensor here would evade the candidate-byte budget.
            if cutoff is not None and key > cutoff:
                if b"\xff" not in _binary_mask_pixels(
                    _to_python(masks[candidate_index]), width, height
                ):
                    raise MaskValidationError("mask must contain at least one selected pixel")
                continue
            png = _binary_mask_png(_to_python(masks[candidate_index]), width, height)
            validated = validate_mask_png(png, width=width, height=height)
            encoded_size = _base64_size(len(png))
            candidate = (
                -key[0],
                key[1],
                png,
                validated.area_pixels,
                validated.sha256,
                encoded_size,
            )
            candidate_rank = (*key, candidate[4])
            worst_index: int | None = None
            reclaimed = 0
            if len(parsed) >= query.max_candidates:
                worst_index = max(
                    range(len(parsed)),
                    key=lambda index: (-parsed[index][0], parsed[index][1], parsed[index][4]),
                )
                worst = parsed[worst_index]
                if candidate_rank >= (-worst[0], worst[1], worst[4]):
                    continue
                reclaimed = worst[5]
            if staged_png_bytes - reclaimed + encoded_size > staged_png_budget:
                candidate_budget_exceeded = True
                continue
            if worst_index is not None:
                removed = parsed.pop(worst_index)
                staged_png_bytes -= removed[5]
            parsed.append(candidate)
            staged_png_bytes += encoded_size
        parsed.sort(key=lambda value: (-value[0], value[1], value[4]))
        candidates_truncated = raw_detection_count > query.max_candidates
        if candidate_budget_exceeded:
            return SamQueryResult(query_id=query.query_id, status="resource_limited")
        candidates: list[SamCandidate] = []
        status: Literal["detected", "review_required"] = (
            "review_required"
            if candidates_truncated or (query.selection == "one" and raw_detection_count > 1)
            else "detected"
        )
        for rank, (score, box, png, area, digest, _) in enumerate(parsed):
            candidates.append(
                SamCandidate(
                    candidate_id=f"{query.query_id}-{rank:04d}-{digest[:12]}",
                    query_id=query.query_id,
                    score=score,
                    box=PixelBox(x0=box[0], y0=box[1], x1=box[2], y1=box[3]),
                    area_pixels=area,
                    mask_png_base64=base64.b64encode(png).decode("ascii"),
                    mask_sha256=digest,
                )
            )
        result = SamQueryResult(
            query_id=query.query_id,
            status="not_detected" if not candidates else status,
            candidates=tuple(candidates),
        )
        if not can_accept(result):
            return SamQueryResult(query_id=query.query_id, status="resource_limited")
        return result


def sam3_adapter_config_from_settings(resolved: Any, *, worker_index: int = 0) -> Sam3AdapterConfig:
    """Build one device-specific adapter config from validated runtime settings."""

    settings = resolved.settings.segmentation
    if settings is None:
        raise ValueError("segmentation is not configured in this profile")
    if settings.deployment_mode != "managed_local":
        raise ValueError("external SAM 3 deployment has no local adapter")
    if settings.backend != SAM3_BACKEND:
        # Section 10: SAM 3 runs only through Transformers Sam3Model and Sam3Processor.
        raise ValueError("segmentation names a backend this adapter does not implement")
    resources = settings.resources
    budget: int | None = None
    reserve: int | None = None
    if resources.device == "cuda":
        if not 0 <= worker_index < len(resources.gpu_ids):
            raise ValueError("SAM 3 worker index has no configured GPU")
        gpu = resources.gpu_ids[worker_index]
        device = f"cuda:{gpu}"
        budget = resources.gpu_vram_budget_bytes[gpu]
        reserve = resources.gpu_reserve_bytes
    else:
        if worker_index != 0:
            raise ValueError("CPU SAM 3 supports one local worker")
        device = "cpu"
    return Sam3AdapterConfig(
        snapshot_path=resolved.component_paths["segmentation_snapshot"],
        device=device,
        dtype=settings.dtype,
        allow_tf32=settings.allow_tf32,
        attention_backend=settings.attention_backend,
        instance_threshold=settings.instance_threshold,
        mask_threshold=settings.mask_threshold,
        reuse_vision_features=settings.reuse_vision_features,
        model_repository=settings.artifact_repository,
        model_revision=settings.artifact_revision,
        max_response_bytes=settings.worker_max_response_bytes,
        vram_budget_bytes=budget,
        vram_reserve_bytes=reserve,
        ram_budget_bytes=resources.ram_budget_bytes,
    )


def _move_tensor(value: Any, device: str, float_dtype: Any) -> Any:
    """Move tensor-like values while preserving every non-floating dtype."""

    to_method = getattr(value, "to", None)
    floating_method = getattr(value, "is_floating_point", None)
    if callable(to_method) and callable(floating_method):
        if floating_method():
            return to_method(device=device, dtype=float_dtype)
        return to_method(device=device)
    return value


def _sizes_to_tuples(value: Any) -> tuple[tuple[int, int], ...]:
    raw = _to_python(value)
    if not isinstance(raw, list):
        raise Sam3AdapterError(
            "malformed_processor_output", "SAM 3 original sizes are not a batch."
        )
    sizes: list[tuple[int, int]] = []
    for item in raw:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or any(type(part) not in {int, float} for part in item)
        ):
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 original sizes are invalid."
            )
        height, width = item
        if int(height) != height or int(width) != width:
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 original sizes are invalid."
            )
        sizes.append((int(height), int(width)))
    return tuple(sizes)


def _select_vision_rows(vision: Any, indices: Sequence[int], torch_module: Any) -> Any:
    index = torch_module.tensor(
        tuple(indices), dtype=torch_module.long, device=_vision_device(vision)
    )

    def select(value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, tuple):
            return tuple(select(item) for item in value)
        index_select = getattr(value, "index_select", None)
        if callable(index_select):
            return index_select(0, index)
        return value

    if isinstance(vision, Mapping):
        values = {key: select(value) for key, value in vision.items()}
    else:
        values = {
            name: select(getattr(vision, name))
            for name in (
                "last_hidden_state",
                "pooler_output",
                "hidden_states",
                "attentions",
                "fpn_hidden_states",
                "fpn_position_encoding",
            )
            if hasattr(vision, name)
        }
    try:
        return type(vision)(**values)
    except TypeError as error:
        raise Sam3AdapterError(
            "malformed_model_output", "SAM 3 vision features have an unsupported structure."
        ) from error


def _select_tensor_rows(value: Any, indices: Sequence[int], torch_module: Any) -> Any:
    index_select = getattr(value, "index_select", None)
    if not callable(index_select):
        raise Sam3AdapterError(
            "malformed_processor_output", "SAM 3 pixel values are not batch-indexable."
        )
    index = torch_module.tensor(tuple(indices), dtype=torch_module.long, device=value.device)
    return index_select(0, index)


def _vision_device(vision: Any) -> Any:
    states = (
        vision.get("fpn_hidden_states")
        if isinstance(vision, Mapping)
        else getattr(vision, "fpn_hidden_states", None)
    )
    if not states:
        raise Sam3AdapterError(
            "malformed_model_output", "SAM 3 vision features omitted pyramid tensors."
        )
    return states[0].device


def _to_python(value: Any) -> Any:
    detach = getattr(value, "detach", None)
    if callable(detach):
        value = detach()
    cpu = getattr(value, "cpu", None)
    if callable(cpu):
        value = cpu()
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        return tolist()
    if isinstance(value, tuple):
        return [_to_python(item) for item in value]
    return value


def _collection_view(value: Any) -> Any:
    """Expose one indexable postprocessor collection without whole-tensor conversion."""

    detach = getattr(value, "detach", None)
    if callable(detach):
        value = detach()
    cpu = getattr(value, "cpu", None)
    if callable(cpu):
        value = cpu()
    if not isinstance(value, (list, tuple)) and (
        not callable(getattr(value, "__len__", None))
        or not callable(getattr(value, "__getitem__", None))
    ):
        raise Sam3AdapterError(
            "malformed_postprocess_output", "SAM 3 candidate collections are invalid."
        )
    return value


def _finite_score(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 score is invalid.")
    score = float(value)
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 score is invalid.")
    return score


def _postprocessed_box(value: Any, width: int, height: int) -> tuple[int, int, int, int]:
    if not isinstance(value, list) or len(value) != 4:
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 box is invalid.")
    if any(isinstance(part, bool) or not isinstance(part, (int, float)) for part in value):
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 box is invalid.")
    coordinates = [float(part) for part in value]
    if any(not math.isfinite(part) for part in coordinates):
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 box is invalid.")
    x0 = max(0, min(width - 1, math.floor(coordinates[0])))
    y0 = max(0, min(height - 1, math.floor(coordinates[1])))
    x1 = max(x0 + 1, min(width, math.ceil(coordinates[2])))
    y1 = max(y0 + 1, min(height, math.ceil(coordinates[3])))
    if coordinates[0] >= coordinates[2] or coordinates[1] >= coordinates[3]:
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 box is empty.")
    if (
        coordinates[2] <= 0
        or coordinates[3] <= 0
        or coordinates[0] >= width
        or coordinates[1] >= height
    ):
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 box is outside the source.")
    return x0, y0, x1, y1


def _candidate_key(
    score: Any, box: Any, width: int, height: int
) -> tuple[float, tuple[int, int, int, int]]:
    return -_finite_score(_to_python(score)), _postprocessed_box(_to_python(box), width, height)


def _base64_size(byte_count: int) -> int:
    return 4 * ((byte_count + 2) // 3)


def _can_skip_discarded_pngs(width: int, height: int, count: int, budget: int) -> bool:
    if Image.MAX_IMAGE_PIXELS is not None and width * height > Image.MAX_IMAGE_PIXELS:
        return False
    # The grayscale encoder feeds one filter byte plus width bytes per scanline into zlib.
    # Twice that stream plus 64 bytes exceeds zlib's conservative deflateBound. Budget
    # 12 bytes of framing per IDAT even if each has one data byte, plus an empty final IDAT.
    # The other 45 bytes are the PNG signature, IHDR and IEND for the fresh grayscale image.
    deflate_bound = 2 * (width + 1) * height + 64
    png_bound = 45 + 13 * deflate_bound + 12
    return png_bound <= MAX_MASK_BYTES and count * _base64_size(png_bound) <= budget


def _binary_mask_pixels(value: Any, width: int, height: int) -> bytearray:
    if not isinstance(value, list) or len(value) != height:
        raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 mask height is invalid.")
    pixels = bytearray()
    for row in value:
        if not isinstance(row, list) or len(row) != width:
            raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 mask width is invalid.")
        for part in row:
            if part is True or part == 1:
                pixels.append(255)
            elif part is False or part == 0:
                pixels.append(0)
            else:
                raise Sam3AdapterError("malformed_postprocess_output", "SAM 3 mask is not binary.")
    return pixels


def _binary_mask_png(value: Any, width: int, height: int) -> bytes:
    pixels = _binary_mask_pixels(value, width, height)
    return encode_binary_mask(Image.frombytes("L", (width, height), bytes(pixels)))


# Public names for tools that read the raw model outputs (the SAM count dump).
move_tensor = _move_tensor
select_tensor_rows = _select_tensor_rows
select_vision_rows = _select_vision_rows
sizes_to_tuples = _sizes_to_tuples
