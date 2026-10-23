"""Lazy real Transformers adapter; per-device executor and verified offline load."""

from __future__ import annotations

import asyncio
import gc
import importlib
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray

from .dino_artifacts import (
    DinoError,
    DinoStagingCleanupError,
    StagedDino,
    dino_paths,
    stage_dino_snapshot,
)
from .dino_capacity import DinoCapacityError, effective_dino_capacity
from .dino_identity import approved_dino_identity
from .dino_settings import DinoSettings
from .embedding_inputs import EmbeddingImage
from .gpu_lease import (
    DINO_LEASE_LABEL,
    GpuLease,
    GpuLeaseConflictError,
    GpuLeaseTimeoutError,
    gpu_lease_manager_from_settings,
)
from .gpu_ledger import BudgetedClaim
from .qwen_embedding_backend import _release_host_working_set
from .resource_admission import AdmissionError, admit_free, allocator_fraction
from .resource_envelope import discover_resource_inventory, validate_managed_cuda_environment
from .wait_limits import bounded_int32

Float32Array = NDArray[np.float32]
_MODEL_CONSTRUCTION_LOCK = threading.Lock()


class DinoBatchRefusalError(DinoError):
    """Request-derived refusal before preprocessing, tensor allocation or compute."""


def construct_dino_model(model_class: Any, directory: str, **kwargs: Any) -> Any:
    # Serialize temporary Transformers initialization hooks. The load caller
    # always constructs in fp32 so peer preprocessing keeps its default dtype.
    with _MODEL_CONSTRUCTION_LOCK:
        return model_class.from_pretrained(directory, **kwargs)


@dataclass(frozen=True, slots=True)
class DinoFeatures:
    pooled: Float32Array
    patches: Float32Array
    grid: tuple[int, int]


def validate_geometry(height: int, width: int, patch_size: int, max_tokens: int) -> tuple[int, int]:
    if (
        type(height) is not int
        or type(width) is not int
        or min(height, width) < patch_size
        or height % patch_size
        or width % patch_size
    ):
        raise DinoError("patch_geometry_mismatch")
    grid = height // patch_size, width // patch_size
    if grid[0] * grid[1] > max_tokens:
        raise DinoError("image_too_large")
    return grid


def effective_geometry(image: EmbeddingImage, settings: DinoSettings) -> tuple[int, int]:
    if (
        image.width < 1
        or image.height < 1
        or image.width * image.height > settings.max_image_pixels
        or image.media_type not in settings.allowed_image_media_types
        or image.pixels.size != (image.width, image.height)
        or image.pixels.mode != "RGB"
    ):
        raise DinoError("image_too_large")
    geometry = (
        (224, 224) if settings.preprocessing_mode == "processor" else (image.height, image.width)
    )
    if settings.preprocessing_mode == "processor" and settings.family == "dinov2":
        # Mirror Transformers get_resize_output_image_size before its tensor resize.
        # The approved shortest-edge transform can otherwise explode a panorama.
        short, long = sorted((image.height, image.width))
        intermediate_pixels = 256 * int(256 * long / short)
        if intermediate_pixels > max(settings.max_image_pixels, 256 * 256):
            raise DinoError("image_too_large")
    identity = approved_dino_identity(settings.family, settings.model_variant)
    validate_geometry(*geometry, identity.patch_size, settings.max_patch_tokens)
    return geometry


def extract_features(
    output: Any,
    *,
    family: str,
    pooling: str,
    grid: tuple[int, int],
    dimensions: int,
    epsilon: float,
) -> tuple[DinoFeatures, ...]:
    """Preserve raw patch features; pooled vectors get explicit float32 L2 normalization."""
    states = output.last_hidden_state.detach().float().cpu().numpy()
    prefix = 5 if family == "dinov3" else 1
    patches = states[:, prefix:, :]
    if states.ndim != 3 or patches.shape[1:] != (grid[0] * grid[1], dimensions):
        raise DinoError("backend_contract_failed")
    pooled = (
        output.pooler_output.detach().float().cpu().numpy()
        if pooling == "cls"
        else patches.mean(axis=1, dtype=np.float32)
    )
    norms = np.linalg.norm(pooled, axis=1, keepdims=True)
    if (
        pooled.shape != (states.shape[0], dimensions)
        or not np.isfinite(patches).all()
        or not np.isfinite(pooled).all()
        or not np.isfinite(norms).all()
        or np.any(norms <= epsilon)
    ):
        raise DinoError("backend_contract_failed")
    return tuple(
        DinoFeatures(
            np.array(vector / norm, dtype=np.float32), np.array(tokens, dtype=np.float32), grid
        )
        for vector, norm, tokens in zip(pooled, norms, patches, strict=True)
    )


async def await_owned(task: asyncio.Future[Any]) -> Any:
    """Defer repeated cancellation until an owned executor/cleanup has really finished."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


def apply_precision(torch: Any, allow_tf32: bool) -> None:
    # New torch precision API avoids mixing the legacy allow_tf32 API with the new one.
    precision = "tf32" if allow_tf32 else "ieee"
    torch.backends.cuda.matmul.fp32_precision = precision
    torch.backends.cudnn.fp32_precision = precision
    if (
        torch.backends.cuda.matmul.fp32_precision != precision
        or torch.backends.cudnn.fp32_precision != precision
    ):
        raise DinoError("precision_unsupported")


class TransformersDinoBackend:
    """No model/torch import until load; sync work belongs to exactly one executor."""

    def __init__(
        self,
        settings: DinoSettings,
        root: Path,
        device: str,
        *,
        stage: Callable[[DinoSettings, Path], StagedDino] = stage_dino_snapshot,
        lease_budget: BudgetedClaim | None = None,
    ) -> None:
        """``lease_budget`` is the host ledger claim of a ``budgeted`` profile (required then,
        refused otherwise; ``host_service_set.budgeted_lease_claim``)."""
        if (settings.resources.share == "budgeted") != (lease_budget is not None):
            raise ValueError("a DINO ledger claim is required exactly for share=budgeted")
        self.settings, self.root, self.device = settings, root, device
        self._lease_budget = lease_budget
        self._stage = stage
        self._staged: StagedDino | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dino-worker")
        self._model: Any = None
        self._processor: Any = None
        self._torch: Any = None
        self._lease: GpuLease | None = None
        self._baseline: tuple[int, int] | None = None
        self._memory_fraction: float | None = None
        self._closed = False
        self._loaded = False
        self.peak_allocated_bytes = 0
        self.release_evidence: dict[str, Any] = {"device": device, "class": "not_run"}
        self.capacity: dict[str, Any] | None = None

    async def load(self) -> None:
        future = asyncio.get_running_loop().run_in_executor(self._executor, self._load_sync)
        await await_owned(future)

    def _load_sync(self) -> None:
        staged: StagedDino | None = None
        try:
            torch = importlib.import_module("torch")
            transformers = importlib.import_module("transformers")
            self._torch = torch
            if transformers.__version__ != "5.17.0" or not torch.__version__.startswith("2.14.0"):
                raise DinoError("runtime_incompatible")
            gpu = self.device.startswith("cuda:")
            budget = self.settings.vram_budget_bytes(self.device)
            inventory = discover_resource_inventory(
                self.settings.resource_probe_timeout_seconds, gpu
            )
            if gpu:
                validate_managed_cuda_environment()
                index = int(self.device.split(":")[1])
                if not torch.cuda.is_available() or not callable(
                    getattr(torch._C, "_cuda_clearCublasWorkspaces", None)
                ):
                    raise DinoError("device_unavailable")
                by_id = {entry.device_id: entry for entry in inventory.devices}
                effective = tuple(
                    configured
                    for configured in self.settings.device_ids
                    if int(configured.split(":")[1]) < torch.cuda.device_count()
                    and int(configured.split(":")[1]) in by_id
                )
                self.capacity = effective_dino_capacity(
                    self.settings, effective, evidence_class="GPU discovery"
                )
                # First load checks the whole declared topology, even for a single request.
                for configured in self.settings.device_ids:
                    selected_index = int(configured.split(":")[1])
                    if selected_index >= torch.cuda.device_count():
                        raise DinoError("device_unavailable")
                    with torch.cuda.device(selected_index):
                        if self.settings.dtype == "bfloat16" and not torch.cuda.is_bf16_supported(
                            including_emulation=False
                        ):
                            raise DinoError("precision_unsupported")
                sharing = self.settings.gpu_sharing
                assert sharing is not None
                directory = dino_paths(self.settings, self.root)[2]
                from .paths import ProjectPaths

                directory.mkdir(parents=True, exist_ok=True)
                # The profile's share decides the lease (time_shared: exclusive phase lock;
                # budgeted: ledger hold); the lease directory must be provably local.
                manager = gpu_lease_manager_from_settings(
                    ProjectPaths(self.root),
                    sharing,
                    label=DINO_LEASE_LABEL,
                    budget=self._lease_budget,
                )
                assert manager is not None
                self._lease = manager.acquire((index,))
                with torch.cuda.device(index):
                    if self.settings.dtype == "bfloat16" and not torch.cuda.is_bf16_supported(
                        including_emulation=False
                    ):
                        raise DinoError("precision_unsupported")
                    self._baseline = (
                        torch.cuda.memory_allocated(index),
                        torch.cuda.memory_reserved(index),
                    )
                    if self._baseline[0] != 0:
                        raise DinoError("device_unavailable")
                    self._memory_fraction = torch.cuda.get_per_process_memory_fraction(index)
                    total = torch.cuda.get_device_properties(index).total_memory
                    budget_claim = self._lease_budget
                    if (
                        budget_claim is not None
                        and budget_claim.capacity[index].vram_total_bytes > total
                    ):
                        # The host profile declares more VRAM than this device has: the
                        # ledger's arithmetic would admit bytes that do not exist.
                        raise DinoError("resource_unavailable")
                    try:
                        fraction = allocator_fraction(
                            budget,
                            self.settings.resources.gpu_reserve_bytes,
                            total,
                            device_total_bytes=total,
                        )
                    except AdmissionError:
                        raise DinoError("resource_unavailable") from None
                    torch.cuda.set_per_process_memory_fraction(fraction, index)
                    torch.cuda.reset_peak_memory_stats(index)
            else:
                self.capacity = effective_dino_capacity(
                    self.settings, ("cpu",), evidence_class="CPU discovery"
                )
            if inventory.host.available_bytes < self.settings.max_ram_bytes:
                raise DinoError("resource_unavailable")
            # Availability is checked after the lease, never used to reduce topology.
            if gpu and not admit_free(
                budget, self.settings.resources.gpu_reserve_bytes, torch.cuda.mem_get_info(index)[0]
            ):
                raise DinoError("resource_unavailable")
            torch.set_num_threads(bounded_int32(self.settings.cpu_threads))
            apply_precision(torch, self.settings.allow_tf32)
            if torch.get_default_dtype() != torch.float32:
                raise DinoError("precision_unsupported")
            _, cache, _ = dino_paths(self.settings, self.root)
            cache.mkdir(parents=True, exist_ok=True)
            staged = self._stage(self.settings, self.root)
            self._staged = staged
            weight_bytes = (staged.directory / "model.safetensors").stat().st_size
            admission_bytes = self.settings.admission_ram_bytes()
            if (
                admission_bytes + 2 * weight_bytes * self.settings.worker_count
                > self.settings.max_ram_bytes
                or (gpu and weight_bytes > budget)
            ):
                raise DinoError("resource_unavailable")
            model_class = (
                transformers.Dinov2Model
                if self.settings.family == "dinov2"
                else transformers.DINOv3ViTModel
            )
            self._model, info = construct_dino_model(
                model_class,
                str(staged.directory),
                local_files_only=True,
                cache_dir=str(cache),
                dtype=torch.float32,
                attn_implementation=self.settings.attention_implementation,
                use_safetensors=True,
                weights_only=True,
                output_loading_info=True,
            )
            loading_keys = {"missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs"}
            if not isinstance(info, dict) or set(info) != loading_keys or any(info.values()):
                raise DinoError("setup_refused")
            processor_class = (
                transformers.BitImageProcessor
                if self.settings.family == "dinov2"
                else transformers.DINOv3ViTImageProcessor
            )
            self._processor = processor_class.from_pretrained(
                str(staged.directory), local_files_only=True, cache_dir=str(cache)
            )
            if self.device == "cpu":
                # Detach safetensors mmap storage before deleting the owned closure
                # on Windows. The host admission budget includes this second copy.
                self._model.load_state_dict(
                    {key: tensor.clone() for key, tensor in self._model.state_dict().items()},
                    strict=True,
                    assign=True,
                )
            # DINOv3 initializes its non-persistent RoPE frequencies explicitly
            # in fp32. Module.to also casts buffers; retain the unrounded tensor.
            rope_inv_freq = (
                self._model.rope_embeddings.inv_freq if self.settings.family == "dinov3" else None
            )
            self._model.to(device=self.device, dtype=getattr(torch, self.settings.dtype)).eval()
            if rope_inv_freq is not None:
                self._model.rope_embeddings.inv_freq = rope_inv_freq.to(
                    device=self.device, dtype=torch.float32
                )
            self._loaded = True
        except Exception as error:
            if isinstance(error, GpuLeaseConflictError):
                raise DinoError("gpu_lease_conflict") from None
            if isinstance(error, GpuLeaseTimeoutError):
                raise DinoError("service_busy") from None
            if isinstance(error, DinoCapacityError):
                raise DinoCapacityError(error.capacity, error.message) from None
            if isinstance(error, DinoStagingCleanupError):
                self._staged = error.staged
            code = error.code if isinstance(error, DinoError) else "setup_refused"
            # Drop this traceback before caller futures receive a fixed-code error.
            raise DinoError(code) from None
        finally:
            if staged is not None:
                try:
                    staged.close()
                except OSError:
                    raise DinoError("cleanup_failed") from None
                self._staged = None

    async def encode(self, images: Sequence[EmbeddingImage]) -> tuple[DinoFeatures, ...]:
        if not self._loaded:
            await self.load()
        return cast(
            tuple[DinoFeatures, ...],
            await await_owned(
                asyncio.get_running_loop().run_in_executor(
                    self._executor, self._encode_sync, tuple(images)
                )
            ),
        )

    def _encode_sync(self, images: tuple[EmbeddingImage, ...]) -> tuple[DinoFeatures, ...]:
        if self._closed or not self._loaded:
            raise DinoError("service_closed")
        torch = self._torch
        geometries = {effective_geometry(image, self.settings) for image in images}
        if len(geometries) != 1:
            raise DinoError("patch_geometry_mismatch")
        geometry = geometries.pop()
        identity = approved_dino_identity(self.settings.family, self.settings.model_variant)
        grid = validate_geometry(*geometry, identity.patch_size, self.settings.max_patch_tokens)
        # Conservative eager attention + activation envelope, before tensor allocation.
        envelope = self.settings.activation_bytes(len(images), grid[0] * grid[1])
        budget = (
            self.settings.vram_budget_bytes(self.device)
            if self.device.startswith("cuda:")
            else self.settings.max_ram_bytes
        )
        if envelope > budget:
            raise DinoBatchRefusalError("resource_unavailable")
        if torch.get_default_dtype() != torch.float32:
            raise DinoError("precision_unsupported")
        pixel_values = output = None
        try:
            native = self.settings.preprocessing_mode == "native"
            encoded = self._processor(
                images=[image.pixels for image in images],
                return_tensors="pt",
                do_resize=not native,
                do_center_crop=(not native and self.settings.family == "dinov2"),
            )
            pixel_values = encoded["pixel_values"].to(
                device=self.device, dtype=getattr(torch, self.settings.dtype)
            )
            del encoded
            with torch.inference_mode():
                output = self._model(pixel_values=pixel_values, return_dict=True)
            result = extract_features(
                output,
                family=self.settings.family,
                pooling=self.settings.pooling_mode,
                grid=grid,
                dimensions=self.settings.dimensions,
                epsilon=self.settings.norm_epsilon,
            )
            if len(result) != len(images):
                raise DinoError("backend_contract_failed")
            if self.device.startswith("cuda:"):
                self.peak_allocated_bytes = torch.cuda.max_memory_allocated(self.device)
                if self.peak_allocated_bytes > self.settings.vram_budget_bytes(self.device):
                    raise DinoError("resource_unavailable")
            return result
        finally:
            del pixel_values, output

    async def aclose(self) -> None:
        if self._closed:
            return
        try:
            await await_owned(
                asyncio.get_running_loop().run_in_executor(self._executor, self._close_sync)
            )
        finally:
            # No work remains in this executor: caller/worker ownership is retained until join.
            self._executor.shutdown(wait=True, cancel_futures=False)
            self._closed = True

    def _close_sync(self) -> None:
        self._model = self._processor = None
        gc.collect()
        if self._staged is not None:
            self._staged.close()
            self._staged = None
        if self._torch is not None and self._baseline is not None:
            torch = self._torch
            with torch.cuda.device(self.device):
                torch.cuda.synchronize(self.device)
                self.peak_allocated_bytes = torch.cuda.max_memory_allocated(self.device)
                torch._C._cuda_clearCublasWorkspaces()
                torch.cuda.empty_cache()
                if (
                    torch.cuda.memory_allocated(self.device) != 0
                    or torch.cuda.memory_reserved(self.device) > self._baseline[1]
                ):
                    raise DinoError("cleanup_failed")
                self.release_evidence = {
                    "device": self.device,
                    "class": "GPU live",
                    "peak_allocated_bytes": self.peak_allocated_bytes,
                    "allocated_after_bytes": torch.cuda.memory_allocated(self.device),
                    "reserved_after_bytes": torch.cuda.memory_reserved(self.device),
                    "reserved_baseline_bytes": self._baseline[1],
                }
                if self._memory_fraction is not None:
                    torch.cuda.set_per_process_memory_fraction(self._memory_fraction, self.device)
        if self._torch is not None:
            _release_host_working_set()
        if self._lease is not None:
            self._lease.release()
            self._lease = None


async def load_dino_backend(
    settings: DinoSettings,
    root: Path,
    device: str,
    *,
    lease_budget: BudgetedClaim | None = None,
) -> TransformersDinoBackend:
    # Scheduler takes custody before the first load; failed loads clean up only at
    # global quiescence, so a peer's CUDA work cannot be disrupted by global cleanup.
    return TransformersDinoBackend(settings, root, device, lease_budget=lease_budget)
