"""CPU contract tests for the explicit managed embedding live-smoke runner."""

from __future__ import annotations

import asyncio
import subprocess
import threading
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

import pytest

import image_correction.embedding_live_smoke as smoke_module
from image_correction import mistral_multimodal_embedding_backend as mistral_backend
from image_correction.config import (
    RuntimeSettings,
    load_profile_yaml,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.embedding_live_smoke import (
    CudaMemoryEvidence,
    EmbeddingLiveSmokeError,
    GpuEnvironmentEvidence,
    HostMemoryEvidence,
    RuntimeEnvironmentEvidence,
    run_managed_embedding_live_smoke,
)
from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseManager, GpuLeasePolicy
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingError,
    ManagedEmbeddingSettings,
)
from image_correction.qwen3_vl_embedding_artifacts import QWEN3_VL_EMBEDDING_MANIFEST_SHA256
from tests.support.embedding_service_profile import (
    QWEN3_VL_TEXT_ENGINE,
    embedding_service_resolved,
)


def _basis(index: int, dimensions: int) -> tuple[float, ...]:
    return tuple(1.0 if position == index else 0.0 for position in range(dimensions))


class FakeEmbeddingBackend:
    def __init__(self, dimensions: int, closed: list[int]) -> None:
        self._dimensions = dimensions
        self._closed = closed

    async def encode(
        self,
        input_texts: tuple[str, ...],
        *,
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        query_index = {text: index for index, text in enumerate(smoke_module._QUERIES)}
        document_index = {
            text: (index if offset == 0 else (index + 1) % 4)
            for index, pair in enumerate(smoke_module._DOCUMENT_PAIRS)
            for offset, text in enumerate(pair)
        }
        selected = query_index if instruction is not None else document_index
        return ManagedEmbeddingBackendResult(
            vectors=tuple(_basis(selected[text], self._dimensions) for text in input_texts),
            token_counts=tuple(1 for _ in input_texts),
        )

    async def aclose(self) -> None:
        self._closed.append(1)


class FakeEmbeddingFactory:
    def __init__(self) -> None:
        self.closed: list[int] = []

    async def __call__(
        self,
        settings: ManagedEmbeddingSettings,
        *,
        device_id: str,
    ) -> FakeEmbeddingBackend:
        assert device_id in settings.device_ids
        return FakeEmbeddingBackend(settings.dimensions, self.closed)


def _cuda_sample(
    _device_ids: tuple[str, ...],
    *,
    reset_peak: bool,
) -> tuple[CudaMemoryEvidence, ...]:
    if reset_peak:
        return (
            CudaMemoryEvidence(
                device_id=0,
                allocated_bytes=0,
                reserved_bytes=0,
                peak_allocated_bytes=0,
                peak_reserved_bytes=0,
            ),
        )
    return (
        CudaMemoryEvidence(
            device_id=0,
            allocated_bytes=0,
            reserved_bytes=0,
            peak_allocated_bytes=1024,
            peak_reserved_bytes=2048,
        ),
    )


def _host_sample() -> HostMemoryEvidence:
    return HostMemoryEvidence(
        total_bytes=32_000_000_000,
        available_bytes=24_000_000_000,
        process_rss_bytes=500_000_000,
        process_peak_rss_bytes=1_800_000_000,
    )


def _runtime_sample(
    _device_ids: tuple[str, ...],
    _timeout_seconds: float,
) -> RuntimeEnvironmentEvidence:
    return RuntimeEnvironmentEvidence(
        host_os="windows",
        host_release="11",
        python_version="3.12.10",
        torch_version="2.14.0+cu130",
        torch_cuda_version="13.0",
        nvidia_driver_version="616.92",
        gpu_devices=(
            GpuEnvironmentEvidence(
                device_id=0,
                name="Test GPU",
                total_bytes=8_000_000_000,
                compute_capability="12.0",
            ),
        ),
    )


class FakeRoleBackend:
    """A role-aware double of the Qwen3-VL backend: ``encode_role`` instead of ``encode``."""

    def __init__(self, dimensions: int, closed: list[int]) -> None:
        self._dimensions = dimensions
        self._closed = closed

    async def encode_role(
        self,
        inputs: Sequence[object],
        *,
        role: str,
    ) -> ManagedEmbeddingBackendResult:
        query_index = {text: index for index, text in enumerate(smoke_module._QUERIES)}
        document_index = {
            text: (index if offset == 0 else (index + 1) % 4)
            for index, pair in enumerate(smoke_module._DOCUMENT_PAIRS)
            for offset, text in enumerate(pair)
        }
        selected = query_index if role == "query" else document_index
        return ManagedEmbeddingBackendResult(
            vectors=tuple(_basis(selected[str(text)], self._dimensions) for text in inputs),
            token_counts=tuple(1 for _ in inputs),
        )

    async def aclose(self) -> None:
        self._closed.append(1)


class FakeRoleFactory:
    def __init__(self) -> None:
        self.closed: list[int] = []

    async def __call__(
        self, settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> FakeRoleBackend:
        assert device_id in settings.device_ids
        return FakeRoleBackend(settings.dimensions, self.closed)


@pytest.mark.asyncio
async def test_mistral_live_smoke_default_factory_holds_profile_lease(
    project_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = project_root / "configs/services/embedding-mistral-multimodal.example.yaml"
    payload = load_profile_yaml(profile.read_text(encoding="utf-8"))
    payload["embedding"]["engine"]["gpu_lease"]["lease_timeout_seconds"] = 0.1
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), tmp_path)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)
    peer = GpuLeaseManager(GpuLeasePolicy("dedicated", tmp_path / ".tmp/gpu-leases", None))
    closed: list[int] = []
    observations: list[str] = []

    def observe(operation: str) -> None:
        try:
            peer.acquire((0,)).release()
        except GpuLeaseConflictError:
            observations.append(operation)

    class LeaseCheckingBackend(FakeRoleBackend):
        async def aclose(self) -> None:
            observe("close")
            await super().aclose()

    async def load(settings: ManagedEmbeddingSettings, *, device_id: str) -> LeaseCheckingBackend:
        assert device_id == "CUDA0"
        observe("load")
        return LeaseCheckingBackend(settings.dimensions, closed)

    monkeypatch.setattr(mistral_backend, "MistralMultimodalEmbeddingBackendFactory", lambda _: load)
    monkeypatch.setattr(mistral_backend, "mistral_embedding_environment", lambda _: nullcontext())

    async def smoke() -> smoke_module.EmbeddingLiveSmokeEvidence:
        return await run_managed_embedding_live_smoke(
            resolved,
            output_directory="runs/mistral-smoke",
            artifact_verifier=lambda _: snapshot,
            cuda_memory_sampler=_cuda_sample,
            host_memory_sampler=_host_sample,
            runtime_environment_sampler=_runtime_sample,
        )

    held = peer.acquire((0,))
    try:
        with pytest.raises(ManagedEmbeddingError) as failure:
            await smoke()
        assert failure.value.cause == "gpu_lease_timeout"
        assert not closed and not observations
    finally:
        held.release()
    evidence = await smoke()
    assert evidence.passed and closed
    assert observations == ["load", "close"] * len(closed)
    peer.acquire((0,)).release()


@pytest.mark.asyncio
async def test_live_smoke_qualifies_the_qwen3_vl_default_with_its_own_manifest(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp, engine=QWEN3_VL_TEXT_ENGINE)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)
    verified: list[object] = []

    def verifier(settings: object) -> Path:
        verified.append(settings)
        return snapshot

    # The default verifier is the VL one, never the 0.6B verifier.
    monkeypatch.setattr(smoke_module, "verify_qwen3_vl_embedding_snapshot", verifier)
    monkeypatch.setattr(
        smoke_module,
        "verify_qwen3_embedding_snapshot",
        lambda _settings: pytest.fail("the 0.6B verifier must not run for the VL family"),
    )
    factory = FakeRoleFactory()

    evidence = await run_managed_embedding_live_smoke(
        resolved,
        output_directory=Path("runs") / f"embedding-live-{uuid4().hex}",
        backend_factory=factory,
        cuda_memory_sampler=_cuda_sample,
        host_memory_sampler=_host_sample,
        runtime_environment_sampler=_runtime_sample,
    )

    assert len(verified) == 1
    assert evidence.passed
    assert evidence.model == "Qwen/Qwen3-VL-Embedding-2B"
    assert evidence.revision == "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda"
    assert evidence.artifact_manifest_sha256 == QWEN3_VL_EMBEDDING_MANIFEST_SHA256
    assert evidence.dimensions == 1024
    assert evidence.semantic_smoke_passed and evidence.concurrent_query_batch_requests == 2


@pytest.mark.asyncio
async def test_live_smoke_text_roles_refuse_an_image_capable_vl_profile(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = embedding_service_resolved(
        project_root,
        project_tmp,
        engine={
            **QWEN3_VL_TEXT_ENGINE,
            "modalities": ["text", "image"],
            "image_max_soft_tokens": 1280,
            "max_images_per_input": 1,
            "max_image_bytes": 16777216,
            "max_image_pixels": 16777216,
            "allowed_image_media_types": ["image/png", "image/jpeg", "image/webp"],
        },
        api={"max_request_bytes": 33554432},
    )

    with pytest.raises(EmbeddingLiveSmokeError, match="text roles only"):
        await run_managed_embedding_live_smoke(
            resolved,
            output_directory=Path("runs") / f"embedding-live-{uuid4().hex}",
            artifact_verifier=lambda _settings: pytest.fail("refusal must precede verification"),
        )


def test_the_live_smoke_implementation_hash_binds_the_vl_modules() -> None:
    assert {"qwen3_vl_embedding_backend.py", "qwen3_vl_embedding_artifacts.py"} <= set(
        smoke_module._IMPLEMENTATION_FILES
    )


def test_concurrency_gate_counts_requests_not_single_request_inputs() -> None:
    assert not smoke_module._query_concurrency_passed(1)
    assert smoke_module._query_concurrency_passed(2)


@pytest.mark.parametrize(("allocated_peak", "reserved_peak"), [(0, 2048), (1024, 0)])
def test_gpu_activity_gate_requires_allocated_and_reserved_growth(
    allocated_peak: int,
    reserved_peak: int,
) -> None:
    baseline = (
        CudaMemoryEvidence(
            device_id=0,
            allocated_bytes=0,
            reserved_bytes=0,
            peak_allocated_bytes=0,
            peak_reserved_bytes=0,
        ),
    )
    peak = (
        CudaMemoryEvidence(
            device_id=0,
            allocated_bytes=0,
            reserved_bytes=0,
            peak_allocated_bytes=allocated_peak,
            peak_reserved_bytes=reserved_peak,
        ),
    )

    assert not smoke_module._gpu_activity_observed(("CUDA0",), baseline, peak)


def test_ram_release_gate_uses_the_configured_tolerance() -> None:
    baseline = _host_sample()
    within = baseline.model_copy(
        update={"process_rss_bytes": baseline.process_rss_bytes + 64_000_000}
    )
    outside = baseline.model_copy(
        update={"process_rss_bytes": baseline.process_rss_bytes + 64_000_001}
    )

    assert smoke_module._ram_released(baseline, within, 64_000_000)
    assert not smoke_module._ram_released(baseline, outside, 64_000_000)


@pytest.mark.asyncio
async def test_live_smoke_proves_microbatch_quality_and_idle_unload(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)
    output = Path("runs") / f"embedding-live-{uuid4().hex}"
    factory = FakeEmbeddingFactory()

    evidence = await run_managed_embedding_live_smoke(
        resolved,
        output_directory=output,
        backend_factory=factory,
        artifact_verifier=lambda _settings: snapshot,
        cuda_memory_sampler=_cuda_sample,
        host_memory_sampler=_host_sample,
        runtime_environment_sampler=_runtime_sample,
    )

    assert evidence.passed
    assert smoke_module.embedding_live_implementation_is_current(evidence.implementation_sha256)
    assert not smoke_module.embedding_live_implementation_is_current("0" * 64)
    assert evidence.concurrent_request_count == 2
    assert evidence.max_observed_batch_inputs >= 2
    assert evidence.max_observed_batch_requests == 2
    assert evidence.concurrent_query_batch_requests == 2
    assert evidence.semantic_smoke_passed
    assert evidence.semantic_decision_rule == "positive_score_gt_hard_negative"
    assert evidence.gpu_activity_passed
    assert evidence.workers_after_idle == 0
    assert evidence.service_closed
    assert evidence.vram_released
    assert evidence.ram_released
    assert evidence.peak_host.process_peak_rss_bytes == 1_800_000_000
    assert evidence.runtime_environment.gpu_devices[0].name == "Test GPU"
    assert len(factory.closed) >= 2
    assert (project_tmp / evidence.evidence_path).is_file()


@pytest.mark.asyncio
async def test_live_smoke_fails_when_configured_gpu_has_no_observed_activity(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)

    zero = (
        CudaMemoryEvidence(
            device_id=0,
            allocated_bytes=0,
            reserved_bytes=0,
            peak_allocated_bytes=0,
            peak_reserved_bytes=0,
        ),
    )
    evidence = await run_managed_embedding_live_smoke(
        resolved,
        output_directory=Path("runs") / f"embedding-no-gpu-{uuid4().hex}",
        backend_factory=FakeEmbeddingFactory(),
        artifact_verifier=lambda _settings: snapshot,
        cuda_memory_sampler=lambda *_args, **_kwargs: zero,
        host_memory_sampler=_host_sample,
        runtime_environment_sampler=_runtime_sample,
    )

    assert not evidence.gpu_activity_passed
    assert not evidence.passed


@pytest.mark.asyncio
async def test_live_smoke_rejects_external_embedding_profile(
    project_root: Path,
    project_tmp: Path,
) -> None:
    base = load_runtime_settings("configs/external-knowledge.example.yaml", project_root)
    resolved = resolve_runtime_settings(base.settings, project_tmp)

    with pytest.raises(Exception, match="managed embedding"):
        await run_managed_embedding_live_smoke(
            resolved,
            output_directory="runs/external-rejected",
            artifact_verifier=lambda _settings: project_tmp,
            cuda_memory_sampler=lambda *_args, **_kwargs: (),
            host_memory_sampler=_host_sample,
            runtime_environment_sampler=_runtime_sample,
        )


@pytest.mark.asyncio
async def test_evidence_replace_failure_leaves_no_final_or_staging_file(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)
    relative_output = Path("runs") / f"embedding-write-failure-{uuid4().hex}"
    output = project_tmp / relative_output

    def fail_link(
        _source: Path,
        _destination: Path,
        *,
        follow_symlinks: bool,
    ) -> None:
        assert not follow_symlinks
        raise OSError("synthetic link failure")

    monkeypatch.setattr(smoke_module.os, "link", fail_link)

    with pytest.raises(EmbeddingLiveSmokeError, match="could not be persisted"):
        await run_managed_embedding_live_smoke(
            resolved,
            output_directory=relative_output,
            backend_factory=FakeEmbeddingFactory(),
            artifact_verifier=lambda _settings: snapshot,
            cuda_memory_sampler=_cuda_sample,
            host_memory_sampler=_host_sample,
            runtime_environment_sampler=_runtime_sample,
        )

    assert not (output / "embedding-live-smoke-v3.json").exists()
    assert not tuple(output.glob("*.tmp"))
    assert not tuple(output.glob(".*.tmp"))


@pytest.mark.asyncio
async def test_two_evidence_writers_never_overwrite_existing_qualification(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)
    relative_output = Path("runs") / f"embedding-write-race-{uuid4().hex}"
    evidence = await run_managed_embedding_live_smoke(
        resolved,
        output_directory=relative_output,
        backend_factory=FakeEmbeddingFactory(),
        artifact_verifier=lambda _settings: snapshot,
        cuda_memory_sampler=_cuda_sample,
        host_memory_sampler=_host_sample,
        runtime_environment_sampler=_runtime_sample,
    )
    output = project_tmp / relative_output
    path = output / "embedding-live-smoke-v3.json"
    path.unlink()
    output_identity = smoke_module._directory_identity(output)
    original_link = smoke_module.os.link
    barrier = threading.Barrier(2)

    def synchronized_link(
        source: Path,
        destination: Path,
        *,
        follow_symlinks: bool,
    ) -> None:
        barrier.wait(timeout=1.0)
        original_link(source, destination, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(smoke_module.os, "link", synchronized_link)
    results = await asyncio.gather(
        asyncio.to_thread(
            smoke_module._write_new_evidence,
            path,
            evidence,
            output_identity=output_identity,
        ),
        asyncio.to_thread(
            smoke_module._write_new_evidence,
            path,
            evidence,
            output_identity=output_identity,
        ),
        return_exceptions=True,
    )

    assert sum(result is None for result in results) == 1
    failures = tuple(result for result in results if isinstance(result, Exception))
    assert len(failures) == 1
    assert isinstance(failures[0], EmbeddingLiveSmokeError)
    assert path.read_text(encoding="utf-8") == evidence.model_dump_json(indent=2) + "\n"
    assert not tuple(output.glob(".*.tmp"))


@pytest.mark.asyncio
async def test_evidence_writer_rejects_staging_replacement_after_close(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp)
    snapshot = resolved.component_paths["embedding_snapshot"]
    snapshot.mkdir(parents=True)
    relative_output = Path("runs") / f"embedding-stage-race-{uuid4().hex}"
    evidence = await run_managed_embedding_live_smoke(
        resolved,
        output_directory=relative_output,
        backend_factory=FakeEmbeddingFactory(),
        artifact_verifier=lambda _settings: snapshot,
        cuda_memory_sampler=_cuda_sample,
        host_memory_sampler=_host_sample,
        runtime_environment_sampler=_runtime_sample,
    )
    output = project_tmp / relative_output
    path = output / "embedding-live-smoke-v3.json"
    path.unlink()
    output_identity = smoke_module._directory_identity(output)
    original_link = smoke_module.os.link
    replaced: list[Path] = []

    def replace_before_link(
        source: Path,
        destination: Path,
        *,
        follow_symlinks: bool,
    ) -> None:
        size = source.stat().st_size
        source.unlink()
        source.write_bytes(b"X" * size)
        assert source.read_bytes() == b"X" * size
        replaced.append(source)
        original_link(source, destination, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(smoke_module.os, "link", replace_before_link)

    with pytest.raises(
        EmbeddingLiveSmokeError,
        match=r"embedding evidence (?:path|content) changed",
    ):
        smoke_module._write_new_evidence(
            path,
            evidence,
            output_identity=output_identity,
        )

    assert not path.exists()
    assert len(replaced) == 1
    if replaced[0].exists():
        assert replaced[0].read_bytes().startswith(b"X")
        replaced[0].unlink()


def test_nvidia_driver_probe_requires_selected_device_and_bounded_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke_module.shutil, "which", lambda _name: "nvidia-smi")
    monkeypatch.setattr(
        smoke_module.subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=("nvidia-smi",),
            returncode=0,
            stdout="0, 616.92\n",
            stderr="",
        ),
    )

    assert smoke_module._nvidia_driver_version((0,), 0.25) == "616.92"
    with pytest.raises(EmbeddingLiveSmokeError, match="incomplete"):
        smoke_module._nvidia_driver_version((1,), 0.25)
