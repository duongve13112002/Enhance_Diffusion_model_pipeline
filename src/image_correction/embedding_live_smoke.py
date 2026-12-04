"""Bounded live qualification for the pinned managed Qwen3 embedding service."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import math
import os
import platform
import re
import shutil
import stat
import subprocess
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext, suppress
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

from image_correction.wait_limits import bounded_wait

from .config import ResolvedRuntimeSettings
from .embedding_families import (
    MISTRAL_EMBEDDING_FAMILY,
    MISTRAL_MANIFEST_SHA256,
    QWEN3_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_FAMILY,
)
from .gpu_lease import leased_embedding_backend_factory
from .knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_embedding_service_settings,
)
from .managed_embeddings import (
    ManagedEmbeddingBackendFactory,
    ManagedEmbeddingService,
    ManagedEmbeddingSettings,
)
from .mistral_multimodal_embedding_artifacts import MISTRAL_IMPLEMENTATION_FILES
from .qwen3_vl_embedding_artifacts import (
    QWEN3_VL_EMBEDDING_MANIFEST_SHA256,
    verify_qwen3_vl_embedding_snapshot,
)
from .qwen_embedding_artifacts import (
    QWEN3_EMBEDDING_MANIFEST_SHA256,
    verify_qwen3_embedding_snapshot,
)
from .qwen_embedding_backend import TransformersQwenEmbeddingBackendFactory

EMBEDDING_LIVE_SMOKE_SCHEMA: Literal["embedding-live-smoke-v3"] = "embedding-live-smoke-v3"
_EVIDENCE_FILENAME = "embedding-live-smoke-v3.json"
_IMPLEMENTATION_FILES = (
    "qualification_settings.py",
    "embedding_families.py",
    "embedding_live_smoke.py",
    "knowledge_runtime.py",
    "managed_embeddings.py",
    "mistral_multimodal_embedding_artifacts.py",
    "mistral_multimodal_embedding_backend.py",
    "qwen3_vl_embedding_artifacts.py",
    "qwen3_vl_embedding_backend.py",
    "qwen_embedding_artifacts.py",
    "qwen_embedding_backend.py",
    "resource_envelope.py",
    "resources.py",
    "config.py",
    "json_depth.py",
)

_QUERIES = (
    "Cầu vai cấp đại tá trên quân phục mùa hè của lực lượng Công an nhân dân Việt Nam.",
    "Which Hanoi landmark is the tower on an islet in Hoan Kiem Lake?",
    "tags: bun_cha, grilled_pork, rice_noodles, Hanoi_food",
    "<requirement><object>áo lễ phục Hải quân</object><context>nghi lễ</context></requirement>",
)
_DOCUMENT_PAIRS = (
    (
        "Quân phục mùa hè của Công an nhân dân với cầu vai mang cấp hàm đại tá.",
        "Quân phục mùa đông của chiến sĩ Hải quân với cấp hiệu binh nhất.",
    ),
    (
        "Tháp Rùa is the small tower standing on an islet in Hanoi's Hoan Kiem Lake.",
        "Đền Ngọc Sơn is reached by the red The Huc Bridge beside Hoan Kiem Lake.",
    ),
    (
        "Bún chả Hà Nội gồm thịt lợn nướng, bún, rau sống và nước chấm.",
        "Bún bò Huế là món bún nước dùng cay với thịt bò và sả.",
    ),
    (
        "Lễ phục Hải quân dùng trong nghi lễ, với màu sắc và cấp hiệu theo đúng quân chủng.",
        "Quân phục dã chiến Lục quân dùng cho huấn luyện ngoài thao trường.",
    ),
)


class EmbeddingLiveSmokeError(RuntimeError):
    """Raised when live evidence cannot satisfy the bounded qualification contract."""


class SemanticPairEvidence(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    case_id: str = Field(pattern=r"^embedding-case-[1-4]$")
    positive_score: StrictFloat
    hard_negative_score: StrictFloat
    passed: StrictBool


class CudaMemoryEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    device_id: StrictInt = Field(ge=0)
    allocated_bytes: StrictInt = Field(ge=0)
    reserved_bytes: StrictInt = Field(ge=0)
    peak_allocated_bytes: StrictInt = Field(ge=0)
    peak_reserved_bytes: StrictInt = Field(ge=0)


class HostMemoryEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    total_bytes: StrictInt = Field(ge=1)
    available_bytes: StrictInt = Field(ge=0)
    process_rss_bytes: StrictInt = Field(ge=1)
    process_peak_rss_bytes: StrictInt = Field(ge=1)


class GpuEnvironmentEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    device_id: StrictInt = Field(ge=0)
    name: str = Field(min_length=1, max_length=256)
    total_bytes: StrictInt = Field(ge=1)
    compute_capability: str = Field(pattern=r"^[0-9]{1,2}\.[0-9]{1,2}$")


class RuntimeEnvironmentEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    host_os: str = Field(min_length=1, max_length=64)
    host_release: str = Field(min_length=1, max_length=128)
    python_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    torch_version: str = Field(min_length=1, max_length=128)
    torch_cuda_version: str = Field(min_length=1, max_length=64)
    nvidia_driver_version: str = Field(pattern=r"^[0-9]{3,4}\.[0-9]{1,3}$")
    gpu_devices: tuple[GpuEnvironmentEvidence, ...] = Field(min_length=1)


class EmbeddingLiveSmokeEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["embedding-live-smoke-v3"]
    passed: StrictBool
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    model: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    dimensions: StrictInt = Field(ge=1)
    device_ids: tuple[str, ...] = Field(min_length=1)
    query_count: Literal[4]
    document_count: Literal[8]
    concurrent_request_count: Literal[2]
    max_observed_batch_inputs: StrictInt = Field(ge=0)
    max_observed_batch_requests: StrictInt = Field(ge=0)
    concurrent_query_batch_requests: StrictInt = Field(ge=0)
    concurrency_passed: StrictBool
    semantic_pairs: tuple[SemanticPairEvidence, ...] = Field(min_length=4, max_length=4)
    semantic_decision_rule: Literal["positive_score_gt_hard_negative"]
    semantic_smoke_passed: StrictBool
    gpu_activity_passed: StrictBool
    workers_after_idle: StrictInt = Field(ge=0)
    service_closed: StrictBool
    baseline_cuda: tuple[CudaMemoryEvidence, ...]
    peak_cuda: tuple[CudaMemoryEvidence, ...]
    after_close_cuda: tuple[CudaMemoryEvidence, ...]
    vram_released: StrictBool
    baseline_host: HostMemoryEvidence
    peak_host: HostMemoryEvidence
    after_close_host: HostMemoryEvidence
    idle_ram_tolerance_bytes: StrictInt = Field(ge=0)
    ram_released: StrictBool
    runtime_environment: RuntimeEnvironmentEvidence
    evidence_path: str


async def run_managed_embedding_live_smoke(
    resolved: ResolvedRuntimeSettings,
    *,
    output_directory: str | Path,
    backend_factory: ManagedEmbeddingBackendFactory | None = None,
    artifact_verifier: Callable[[Any], Path] | None = None,
    cuda_memory_sampler: Callable[..., tuple[CudaMemoryEvidence, ...]] | None = None,
    host_memory_sampler: Callable[[], HostMemoryEvidence] | None = None,
    runtime_environment_sampler: (
        Callable[[tuple[str, ...], float], RuntimeEnvironmentEvidence] | None
    ) = None,
) -> EmbeddingLiveSmokeEvidence:
    """Run real managed requests and persist immutable, non-secret evidence."""

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    try:
        managed, _api = assemble_embedding_service_settings(resolved)
    except KnowledgeRuntimeConfigurationError:
        raise EmbeddingLiveSmokeError("managed embedding is not configured") from None
    environment: AbstractContextManager[None] = nullcontext()
    if managed.family == MISTRAL_EMBEDDING_FAMILY:
        from .mistral_multimodal_embedding_backend import mistral_embedding_environment

        environment = mistral_embedding_environment(managed)
    with environment:
        return await _run_embedding_smoke(
            resolved,
            managed,
            output_directory,
            backend_factory,
            artifact_verifier,
            cuda_memory_sampler,
            host_memory_sampler,
            runtime_environment_sampler,
        )


async def _run_embedding_smoke(
    resolved: ResolvedRuntimeSettings,
    managed: ManagedEmbeddingSettings,
    output_directory: str | Path,
    backend_factory: ManagedEmbeddingBackendFactory | None,
    artifact_verifier: Callable[[Any], Path] | None,
    cuda_memory_sampler: Callable[..., tuple[CudaMemoryEvidence, ...]] | None,
    host_memory_sampler: Callable[[], HostMemoryEvidence] | None,
    runtime_environment_sampler: Callable[[tuple[str, ...], float], RuntimeEnvironmentEvidence]
    | None,
) -> EmbeddingLiveSmokeEvidence:
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((managed.allow_tf32,), "embedding_live_smoke")
    verifier: Callable[[Any], Path]
    default_factory: Callable[[], ManagedEmbeddingBackendFactory]
    if managed.family == QWEN3_VL_EMBEDDING_FAMILY:
        # The text smoke of the project default (decision 560): the same semantic cases, run
        # through the Qwen3-VL text roles; the image channel has its own service probe.
        if "image" in managed.modalities:
            raise EmbeddingLiveSmokeError("the embedding live smoke qualifies the text roles only")
        verifier = artifact_verifier or verify_qwen3_vl_embedding_snapshot
        manifest_sha256 = QWEN3_VL_EMBEDDING_MANIFEST_SHA256
        default_factory = _vl_backend_factory
    elif managed.family == QWEN3_EMBEDDING_FAMILY:
        verifier = artifact_verifier or verify_qwen3_embedding_snapshot
        manifest_sha256 = QWEN3_EMBEDDING_MANIFEST_SHA256
        default_factory = TransformersQwenEmbeddingBackendFactory
    elif managed.family == MISTRAL_EMBEDDING_FAMILY:
        from .mistral_multimodal_embedding_artifacts import open_mistral_snapshot
        from .mistral_multimodal_embedding_backend import MistralMultimodalEmbeddingBackendFactory

        verifier = artifact_verifier or (lambda settings: open_mistral_snapshot(settings).path)
        manifest_sha256 = MISTRAL_MANIFEST_SHA256

        def mistral_factory() -> ManagedEmbeddingBackendFactory:
            return MistralMultimodalEmbeddingBackendFactory(managed)

        default_factory = mistral_factory
    else:
        # The embeddinggemma2 GPU comparison is R3-E3, not this smoke.
        raise EmbeddingLiveSmokeError(
            "the embedding live smoke has no implementation for this family"
        )
    try:
        snapshot = Path(verifier(managed)).resolve(strict=True)
    except Exception:
        raise EmbeddingLiveSmokeError("managed embedding artifact verification failed") from None
    if snapshot != managed.snapshot_path.resolve():
        raise EmbeddingLiveSmokeError("managed embedding artifact identity changed")

    output = resolved.project_paths.resolve(output_directory, approved_directories={"runs"})
    if _is_link_like(output):
        raise EmbeddingLiveSmokeError("embedding evidence directory is a symlink")
    output.mkdir(parents=True, exist_ok=True)
    output = resolved.project_paths.resolve(
        output,
        approved_directories={"runs"},
        require_exists=True,
    )
    evidence_path = output / _EVIDENCE_FILENAME
    if evidence_path.exists() or evidence_path.is_symlink():
        raise EmbeddingLiveSmokeError("embedding evidence path already exists")
    output_identity = _directory_identity(output)

    memory_sampler = cuda_memory_sampler or _cuda_memory
    host_sampler = host_memory_sampler or _host_memory
    environment_sampler = runtime_environment_sampler or _runtime_environment
    implementation_sha256 = _implementation_sha256()
    runtime_environment = environment_sampler(
        managed.device_ids,
        managed.resource_probe_timeout_seconds,
    )
    baseline_host = host_sampler()
    baseline_cuda = memory_sampler(managed.device_ids, reset_peak=True)
    factory = backend_factory or default_factory()
    if managed.family == MISTRAL_EMBEDDING_FAMILY and backend_factory is None:
        factory = leased_embedding_backend_factory(resolved, factory)
    service = ManagedEmbeddingService(managed, factory)
    query_results: list[Any] = []
    document_result: Any = None
    try:
        first, second = await asyncio.gather(
            service.embed(_QUERIES[:2], input_kind="query"),
            service.embed(_QUERIES[2:], input_kind="query"),
        )
        query_results.extend((first, second))
        concurrent_query_batch_requests = service.snapshot().max_observed_batch_requests
        document_result = await service.embed(
            tuple(item for pair in _DOCUMENT_PAIRS for item in pair),
            input_kind="document",
        )
        await _wait_until_idle(service, managed.backend_close_timeout_seconds)
        before_close = service.snapshot()
        peak_host = host_sampler()
        peak_cuda = memory_sampler(managed.device_ids, reset_peak=False)
    finally:
        await service.close()
    after_close = service.snapshot()
    after_close_host = host_sampler()
    after_close_cuda = memory_sampler(managed.device_ids, reset_peak=False)

    queries = tuple(vector for result in query_results for vector in result.vectors)
    documents = tuple(document_result.vectors) if document_result is not None else ()
    if len(queries) != len(_QUERIES) or len(documents) != 2 * len(_DOCUMENT_PAIRS):
        raise EmbeddingLiveSmokeError("managed embedding returned incomplete live evidence")
    pairs = tuple(
        SemanticPairEvidence(
            case_id=f"embedding-case-{index + 1}",
            positive_score=_cosine(queries[index], documents[2 * index]),
            hard_negative_score=_cosine(queries[index], documents[2 * index + 1]),
            passed=(
                _cosine(queries[index], documents[2 * index])
                > _cosine(queries[index], documents[2 * index + 1])
            ),
        )
        for index in range(len(_QUERIES))
    )
    concurrency_passed = _query_concurrency_passed(concurrent_query_batch_requests)
    semantic_passed = all(item.passed for item in pairs)
    gpu_activity_passed = _gpu_activity_observed(
        managed.device_ids,
        baseline_cuda,
        peak_cuda,
    )
    vram_released = _vram_released(baseline_cuda, after_close_cuda)
    ram_released = _ram_released(
        baseline_host,
        after_close_host,
        managed.idle_ram_tolerance_bytes,
    )
    passed = (
        concurrency_passed
        and semantic_passed
        and gpu_activity_passed
        and before_close.worker_count == 0
        and after_close.closed
        and after_close.worker_count == 0
        and vram_released
        and ram_released
    )
    evidence = EmbeddingLiveSmokeEvidence(
        schema_version=EMBEDDING_LIVE_SMOKE_SCHEMA,
        passed=passed,
        implementation_sha256=implementation_sha256,
        config_sha256=_config_sha256(resolved),
        artifact_manifest_sha256=manifest_sha256,
        model=managed.model,
        revision=managed.revision,
        dimensions=managed.dimensions,
        device_ids=managed.device_ids,
        query_count=4,
        document_count=8,
        concurrent_request_count=2,
        max_observed_batch_inputs=before_close.max_observed_batch_inputs,
        max_observed_batch_requests=before_close.max_observed_batch_requests,
        concurrent_query_batch_requests=concurrent_query_batch_requests,
        concurrency_passed=concurrency_passed,
        semantic_pairs=pairs,
        semantic_decision_rule="positive_score_gt_hard_negative",
        semantic_smoke_passed=semantic_passed,
        gpu_activity_passed=gpu_activity_passed,
        workers_after_idle=before_close.worker_count,
        service_closed=after_close.closed,
        baseline_cuda=baseline_cuda,
        peak_cuda=peak_cuda,
        after_close_cuda=after_close_cuda,
        vram_released=vram_released,
        baseline_host=baseline_host,
        peak_host=peak_host,
        after_close_host=after_close_host,
        idle_ram_tolerance_bytes=managed.idle_ram_tolerance_bytes,
        ram_released=ram_released,
        runtime_environment=runtime_environment,
        evidence_path=evidence_path.relative_to(resolved.project_paths.root).as_posix(),
    )
    if not embedding_live_implementation_is_current(evidence.implementation_sha256):
        raise EmbeddingLiveSmokeError("managed embedding implementation changed during live smoke")
    _write_new_evidence(evidence_path, evidence, output_identity=output_identity)
    return evidence


def _vl_backend_factory() -> ManagedEmbeddingBackendFactory:
    # The backend module imports torch and transformers only when a worker loads.
    from .qwen3_vl_embedding_backend import TransformersQwen3VLEmbeddingBackendFactory

    return TransformersQwen3VLEmbeddingBackendFactory()


async def _wait_until_idle(service: ManagedEmbeddingService, timeout_seconds: float) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    while service.snapshot().worker_count:
        if loop.time() >= deadline:
            raise EmbeddingLiveSmokeError("managed embedding worker did not unload")
        await asyncio.sleep(0)


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        raise EmbeddingLiveSmokeError("embedding vectors are incompatible")
    numerator = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        raise EmbeddingLiveSmokeError("embedding vector norm is invalid")
    score = numerator / (left_norm * right_norm)
    if not math.isfinite(score):
        raise EmbeddingLiveSmokeError("embedding similarity is invalid")
    return score


def _cuda_memory(
    device_ids: tuple[str, ...],
    *,
    reset_peak: bool,
) -> tuple[CudaMemoryEvidence, ...]:
    selected = tuple(
        int(item.removeprefix("CUDA")) for item in device_ids if item.startswith("CUDA")
    )
    if not selected:
        return ()
    try:
        torch = importlib.import_module("torch")
        cuda = torch.cuda
        if not cuda.is_available() or cuda.device_count() <= max(selected):
            raise ValueError
        evidence: list[CudaMemoryEvidence] = []
        for device_id in selected:
            cuda.synchronize(device_id)
            if reset_peak:
                cuda.reset_peak_memory_stats(device_id)
            evidence.append(
                CudaMemoryEvidence(
                    device_id=device_id,
                    allocated_bytes=int(cuda.memory_allocated(device_id)),
                    reserved_bytes=int(cuda.memory_reserved(device_id)),
                    peak_allocated_bytes=int(cuda.max_memory_allocated(device_id)),
                    peak_reserved_bytes=int(cuda.max_memory_reserved(device_id)),
                )
            )
        return tuple(evidence)
    except Exception:
        raise EmbeddingLiveSmokeError("CUDA memory evidence is unavailable") from None


def _host_memory() -> HostMemoryEvidence:
    try:
        psutil = importlib.import_module("psutil")
        virtual = psutil.virtual_memory()
        process = psutil.Process()
        process_memory = process.memory_info()
        peak = getattr(process_memory, "peak_wset", None)
        if peak is None:
            resource = importlib.import_module("resource")
            maximum = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
            peak = maximum if platform.system() == "Darwin" else maximum * 1024
        return HostMemoryEvidence(
            total_bytes=int(virtual.total),
            available_bytes=int(virtual.available),
            process_rss_bytes=int(process_memory.rss),
            process_peak_rss_bytes=int(peak),
        )
    except Exception:
        raise EmbeddingLiveSmokeError("host memory evidence is unavailable") from None


def _runtime_environment(
    device_ids: tuple[str, ...],
    timeout_seconds: float,
) -> RuntimeEnvironmentEvidence:
    try:
        torch = importlib.import_module("torch")
        selected = tuple(
            int(item.removeprefix("CUDA")) for item in device_ids if item.startswith("CUDA")
        )
        if not selected or len(selected) != len(device_ids):
            raise ValueError
        cuda_version = getattr(getattr(torch, "version", None), "cuda", None)
        if not isinstance(cuda_version, str) or not cuda_version:
            raise ValueError
        devices = []
        for device_id in selected:
            properties = torch.cuda.get_device_properties(device_id)
            major, minor = torch.cuda.get_device_capability(device_id)
            devices.append(
                GpuEnvironmentEvidence(
                    device_id=device_id,
                    name=str(properties.name),
                    total_bytes=int(properties.total_memory),
                    compute_capability=f"{major}.{minor}",
                )
            )
        return RuntimeEnvironmentEvidence(
            host_os=platform.system().casefold(),
            host_release=platform.release(),
            python_version=platform.python_version(),
            torch_version=str(torch.__version__),
            torch_cuda_version=cuda_version,
            nvidia_driver_version=_nvidia_driver_version(
                tuple(item.device_id for item in devices),
                timeout_seconds,
            ),
            gpu_devices=tuple(devices),
        )
    except Exception:
        raise EmbeddingLiveSmokeError("runtime environment evidence is unavailable") from None


def _nvidia_driver_version(device_ids: tuple[int, ...], timeout_seconds: float) -> str:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        raise EmbeddingLiveSmokeError("NVIDIA driver evidence is unavailable")
    completed = subprocess.run(
        (
            executable,
            "--query-gpu=index,driver_version",
            "--format=csv,noheader,nounits",
        ),
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="strict",
        shell=False,
        timeout=bounded_wait(timeout_seconds),
    )
    if completed.returncode != 0 or completed.stderr.strip():
        raise EmbeddingLiveSmokeError("NVIDIA driver evidence is unavailable")
    parsed: dict[int, str] = {}
    for line in completed.stdout.splitlines():
        fields = tuple(item.strip() for item in line.split(","))
        if len(fields) != 2 or not fields[0].isdigit():
            raise EmbeddingLiveSmokeError("NVIDIA driver evidence is invalid")
        if not re.fullmatch(r"[0-9]{3,4}\.[0-9]{1,3}", fields[1]):
            raise EmbeddingLiveSmokeError("NVIDIA driver evidence is invalid")
        parsed[int(fields[0])] = fields[1]
    selected = tuple(parsed.get(device_id) for device_id in device_ids)
    if any(value is None for value in selected) or len(set(selected)) != 1:
        raise EmbeddingLiveSmokeError("NVIDIA driver evidence is incomplete")
    version = selected[0]
    if version is None:
        raise EmbeddingLiveSmokeError("NVIDIA driver evidence is incomplete")
    return version


def _gpu_activity_observed(
    configured_device_ids: tuple[str, ...],
    baseline: tuple[CudaMemoryEvidence, ...],
    peak: tuple[CudaMemoryEvidence, ...],
) -> bool:
    selected = tuple(
        int(item.removeprefix("CUDA")) for item in configured_device_ids if item.startswith("CUDA")
    )
    if not selected or len(selected) != len(configured_device_ids):
        return False
    baseline_by_device = {item.device_id: item for item in baseline}
    peak_by_device = {item.device_id: item for item in peak}
    return set(baseline_by_device) == set(selected) == set(peak_by_device) and all(
        peak_by_device[device_id].peak_allocated_bytes
        > baseline_by_device[device_id].allocated_bytes
        and peak_by_device[device_id].peak_reserved_bytes
        > baseline_by_device[device_id].reserved_bytes
        for device_id in selected
    )


def _query_concurrency_passed(observed_batch_requests: int) -> bool:
    return observed_batch_requests >= 2


def _vram_released(
    baseline: tuple[CudaMemoryEvidence, ...],
    after: tuple[CudaMemoryEvidence, ...],
) -> bool:
    if not baseline:
        return not after
    by_device = {item.device_id: item for item in after}
    return len(by_device) == len(baseline) and all(
        item.device_id in by_device
        and by_device[item.device_id].allocated_bytes <= item.allocated_bytes
        and by_device[item.device_id].reserved_bytes <= item.reserved_bytes
        for item in baseline
    )


def _ram_released(
    baseline: HostMemoryEvidence,
    after: HostMemoryEvidence,
    tolerance_bytes: int,
) -> bool:
    return (
        type(tolerance_bytes) is int
        and tolerance_bytes >= 0
        and after.total_bytes == baseline.total_bytes
        and after.process_rss_bytes <= baseline.process_rss_bytes + tolerance_bytes
    )


def _config_sha256(resolved: ResolvedRuntimeSettings) -> str:
    from image_correction.config import runtime_settings_identity_payload

    encoded = json.dumps(
        runtime_settings_identity_payload(resolved.settings),
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _implementation_sha256() -> str:
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for name in dict.fromkeys((*_IMPLEMENTATION_FILES, *MISTRAL_IMPLEMENTATION_FILES)):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update((root / name).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def embedding_live_implementation_is_current(report_sha256: str) -> bool:
    """Return whether evidence binds the exact current managed embedding runtime."""

    return bool(re.fullmatch(r"[0-9a-f]{64}", report_sha256)) and (
        report_sha256 == _implementation_sha256()
    )


def _write_new_evidence(
    path: Path,
    evidence: EmbeddingLiveSmokeEvidence,
    *,
    output_identity: tuple[int, int],
) -> None:
    encoded = evidence.model_dump_json(indent=2).encode("utf-8") + b"\n"
    temporary = path.parent / f".{path.name}.{uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    promoted = False
    committed = False
    staged_identity: os.stat_result | None = None
    try:
        _require_directory_identity(path.parent, output_identity)
        descriptor = os.open(temporary, flags, 0o600)
        try:
            opened = os.fstat(descriptor)
            _require_directory_identity(path.parent, output_identity)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(
                opened,
                temporary.lstat(),
            ):
                raise EmbeddingLiveSmokeError("embedding evidence staging path changed")
            with os.fdopen(descriptor, "wb", closefd=False) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(descriptor)
            staged_identity = os.fstat(descriptor)
            if not os.path.samestat(opened, staged_identity) or staged_identity.st_size != len(
                encoded
            ):
                raise EmbeddingLiveSmokeError("embedding evidence staging path changed")
        finally:
            os.close(descriptor)
        _require_directory_identity(path.parent, output_identity)
        staged = temporary.lstat()
        if (
            staged_identity is None
            or _is_link_like(temporary)
            or not stat.S_ISREG(staged.st_mode)
            or not os.path.samestat(staged_identity, staged)
            or staged.st_size != len(encoded)
        ):
            raise EmbeddingLiveSmokeError("embedding evidence staging path changed")
        os.link(temporary, path, follow_symlinks=False)
        promoted = True
        _require_directory_identity(path.parent, output_identity)
        final = path.lstat()
        staged = temporary.lstat()
        if (
            _is_link_like(path)
            or not stat.S_ISREG(final.st_mode)
            or final.st_size != len(encoded)
            or staged_identity is None
            or not os.path.samestat(final, staged_identity)
            or not os.path.samestat(final, staged)
        ):
            raise EmbeddingLiveSmokeError("embedding evidence path changed")
        _verify_published_evidence(path, encoded, expected_identity=final)
        _fsync_directory(path.parent, output_identity)
        committed = True
    except FileExistsError as error:
        raise EmbeddingLiveSmokeError("embedding evidence path already exists") from error
    except OSError as error:
        raise EmbeddingLiveSmokeError("embedding evidence could not be persisted") from error
    finally:
        if promoted and not committed:
            with suppress(FileNotFoundError, OSError, EmbeddingLiveSmokeError):
                _require_directory_identity(path.parent, output_identity)
                final = path.lstat()
                current_staged = temporary.lstat()
                if (
                    staged_identity is not None and os.path.samestat(final, staged_identity)
                ) or os.path.samestat(final, current_staged):
                    path.unlink()
        with suppress(FileNotFoundError, OSError):
            staged = temporary.lstat()
            if staged_identity is not None and os.path.samestat(
                staged,
                staged_identity,
            ):
                temporary.unlink()


def _verify_published_evidence(
    path: Path,
    expected: bytes,
    *,
    expected_identity: os.stat_result,
) -> None:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or not os.path.samestat(opened, expected_identity)
            or opened.st_size != len(expected)
        ):
            raise EmbeddingLiveSmokeError("embedding evidence path changed")
        remaining = len(expected) + 1
        chunks: list[bytes] = []
        while remaining:
            chunk = os.read(descriptor, min(remaining, 1_048_576))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        finished = os.fstat(descriptor)
        final = path.lstat()
        if (
            not os.path.samestat(opened, finished)
            or finished.st_size != len(expected)
            or _is_link_like(path)
            or not os.path.samestat(opened, final)
            or b"".join(chunks) != expected
        ):
            raise EmbeddingLiveSmokeError("embedding evidence content changed")
    finally:
        os.close(descriptor)


def _directory_identity(path: Path) -> tuple[int, int]:
    if _is_link_like(path):
        raise EmbeddingLiveSmokeError("embedding evidence directory is link-like")
    try:
        opened = path.lstat()
    except OSError as error:
        raise EmbeddingLiveSmokeError("embedding evidence directory is unavailable") from error
    if not stat.S_ISDIR(opened.st_mode):
        raise EmbeddingLiveSmokeError("embedding evidence directory is invalid")
    return opened.st_dev, opened.st_ino


def _require_directory_identity(path: Path, expected: tuple[int, int]) -> None:
    if _directory_identity(path) != expected:
        raise EmbeddingLiveSmokeError("embedding evidence directory identity changed")


def _fsync_directory(path: Path, expected: tuple[int, int]) -> None:
    """Durably publish evidence on platforms that expose directory descriptors."""

    directory_flag = getattr(os, "O_DIRECTORY", None)
    if directory_flag is None:
        return
    descriptor = os.open(path, os.O_RDONLY | directory_flag)
    try:
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) != expected:
            raise EmbeddingLiveSmokeError("embedding evidence directory identity changed")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _is_link_like(path: Path) -> bool:
    if not path.exists() and not path.is_symlink():
        return False
    metadata = path.lstat()
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    attributes = getattr(metadata, "st_file_attributes", 0)
    return path.is_symlink() or bool(reparse and attributes & reparse)


__all__ = [
    "EMBEDDING_LIVE_SMOKE_SCHEMA",
    "EmbeddingLiveSmokeError",
    "EmbeddingLiveSmokeEvidence",
    "GpuEnvironmentEvidence",
    "HostMemoryEvidence",
    "RuntimeEnvironmentEvidence",
    "run_managed_embedding_live_smoke",
]
