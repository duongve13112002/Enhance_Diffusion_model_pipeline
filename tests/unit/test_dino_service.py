"""CPU contract doubles; these tests never load production weights or touch CUDA."""

from __future__ import annotations

import asyncio
import base64
import io
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import numpy as np
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import dino_service as dino_service_module
from image_correction.config import (
    DinoApiSettings,
    RuntimeSettings,
)
from image_correction.dino_artifacts import DinoError
from image_correction.dino_backend import DinoFeatures, effective_geometry, validate_geometry
from image_correction.dino_capacity import effective_dino_capacity
from image_correction.dino_identity import approved_dino_identity
from image_correction.dino_server import DinoRequest, create_dino_app
from image_correction.dino_service import DinoService
from image_correction.dino_settings import DinoSettings, load_dino_service_settings
from image_correction.embedding_inputs import EmbeddingImage
from image_correction.service_drain import DrainController
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from tests.config_factories import make_runtime_settings, verification_settings
from tests.support.drain_checks import assert_draining_refusal, drain_finished
from tests.support.module_view import ModuleView
from tests.support.resource_profiles import gpu_resource_overrides, lease_block, resource_block
from tests.support.signal_doubles import signal_settings

ROOT = Path(__file__).resolve().parents[2]


def profile(**overrides: Any) -> DinoSettings:
    raw = yaml.safe_load((ROOT / "configs/services/dino.example.yaml").read_text(encoding="utf-8"))[
        "dino"
    ]
    raw.update(
        gpu_resource_overrides(ram=8589934592, cpu_threads=2),
        dtype="float32",
        preprocessing_mode="native",
        batch_window_seconds=0.0,
        request_timeout_seconds=30.0,
    )
    raw["api"]["cleanup_timeout_seconds"] = 1.0
    raw.update(overrides)
    return DinoSettings.model_validate(raw)


def image(side: int = 28, height: int | None = None) -> EmbeddingImage:
    pixels = Image.new("RGB", (side, height or side), (120, 23, 98))
    return EmbeddingImage("image/png", "a" * 64, side, height or side, pixels)


def uri(side: int = 28) -> str:
    buffer = io.BytesIO()
    image(side).pixels.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


class LabelledBackend:
    def __init__(
        self, settings: DinoSettings, *, gate: asyncio.Event | None = None, fail: str | None = None
    ) -> None:
        self.settings, self.gate, self.fail = settings, gate, fail
        self.started = asyncio.Event()
        self.closed = False
        self.calls: list[tuple[tuple[int, int], ...]] = []

    async def load(self) -> None:
        self.capacity = effective_dino_capacity(
            self.settings, self.settings.device_ids, evidence_class="CPU contract double"
        )

    async def encode(self, images: Sequence[EmbeddingImage]) -> tuple[DinoFeatures, ...]:
        self.calls.append(tuple((im.height, im.width) for im in images))
        self.started.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("test-only payload must not escape")
        patch = approved_dino_identity(self.settings.family, self.settings.model_variant).patch_size
        output = []
        for im in images:
            height, width = (
                (224, 224)
                if self.settings.preprocessing_mode == "processor"
                else (im.height, im.width)
            )
            grid = height // patch, width // patch
            vector = np.zeros(self.settings.dimensions, dtype=np.float32)
            vector[0] = 1
            output.append(
                DinoFeatures(
                    vector,
                    np.ones((grid[0] * grid[1], self.settings.dimensions), dtype=np.float32),
                    grid,
                )
            )
        return tuple(output)

    async def aclose(self) -> None:
        assert self.gate is None or self.gate.is_set(), "cleanup cannot overlap owned compute"
        self.closed = True


def service_with(
    settings: DinoSettings, root: Path, **kw: Any
) -> tuple[DinoService, list[LabelledBackend]]:
    backends: list[LabelledBackend] = []

    async def factory(settings: DinoSettings, root: Path, device: str) -> LabelledBackend:
        backend = LabelledBackend(settings, **kw)
        backends.append(backend)
        return backend

    return DinoService(settings, root, factory), backends


def test_source_origin() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().parent == ROOT / "src/image_correction"


@pytest.mark.parametrize(
    "name",
    [
        "configs/services/dino-dev-8gb.example.yaml",
        "configs/services/dino-h200.example.yaml",
        "configs/services/dino.example.yaml",
    ],
)
def test_profiles_load(name: str) -> None:
    settings = load_dino_service_settings(name, ROOT).settings
    assert settings.dino is not None
    assert settings.dino.worker_count == len(settings.dino.device_ids)


def test_absent_block_preserves_old_serialization() -> None:
    raw = yaml.safe_load((ROOT / "configs/services/dino.example.yaml").read_text(encoding="utf-8"))
    assert RuntimeSettings.model_validate(raw).service_profile == "dino"
    raw["dino"] = None
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)
    # Decision 194a/196 made the verification block required for every profile, decision
    # 315 (R-255) the execution block for a full single-host profile.
    old = make_runtime_settings(profile="test", verification=verification_settings("trust_all"))
    assert "dino" not in old.model_dump()


@pytest.mark.parametrize("field", list(DinoSettings.model_fields))
def test_every_setting_required(field: str) -> None:
    raw = profile().model_dump()
    del raw[field]
    with pytest.raises(ValidationError):
        DinoSettings.model_validate(raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("family", "DINOv3"),
        ("model_variant", "vits16"),
        ("model", "untrusted/model"),
        ("revision", "0" * 40),
        ("dimensions", 768),
        ("manifest_sha256", "0" * 64),
        ("dtype", "float16"),
        ("fp16_evidence_path", "runs/drift.json"),
        ("fp16_evidence_sha256", "0" * 64),
        ("allow_tf32", True),
        ("attention_implementation", "flash_attention_2"),
        ("pooling_mode", "fallback"),
        ("norm_epsilon", 0.0),
        ("output_format", "all"),
        ("preprocessing_mode", "pad"),
        ("rgb_mean", [0.485, 0.456, 0.4059]),
        ("rgb_std", [0.229, 0.224, 0.2251]),
        ("resources", resource_block(workers_per_gpu=2)),
        ("resources", resource_block(cpu_threads=0)),
        ("resources", {**resource_block(), "gpu_vram_budget_bytes": {0: 1}}),
        ("gpu_lease", lease_block()),
        ("max_batch_size", 1),
        ("batch_window_seconds", float("nan")),
        ("max_queue_depth", 1),
        ("max_images_per_request", 0),
        ("request_timeout_seconds", 0.0),
        ("close_timeout_seconds", float("inf")),
        ("resources", resource_block(ram=0)),
        ("max_staging_bytes_per_worker", 0),
        ("resource_probe_timeout_seconds", 0.0),
        ("max_image_pixels", 0),
        ("max_patch_tokens", 0),
        ("max_image_bytes", 0),
        ("allowed_image_media_types", []),
        ("snapshot_path", "models/../escape"),
        ("cache_path", "C:/outside"),
        ("temp_path", "../temp"),
        ("api", {}),
    ],
)
def test_config_refusals(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        profile(**{field: value})


# B2 (decision 315): the six bounds classified `defect` (old ceilings 64, 1.0 s, 4096, 64,
# 3600 s, 3600 s) are deployment choices: required, validated, no source ceiling.
DINO_UNCAPPED = {
    "max_batch_size": (65, (0, -1, 1.5, None)),
    "batch_window_seconds": (1.5, (-0.1, float("inf"), float("nan"), None)),
    "max_queue_depth": (4097, (1, 0, -1, None)),
    "max_images_per_request": (65, (0, -1, None)),
    "request_timeout_seconds": (7200.0, (0.0, -1.0, float("inf"), None)),
    "close_timeout_seconds": (7200.0, (0.0, -1.0, float("inf"), None)),
}
# A host budget large enough that only the field under test can refuse.
LARGE_HOST = gpu_resource_overrides(ram=1 << 40, cpu_threads=2)


@pytest.mark.parametrize("field", sorted(DINO_UNCAPPED))
def test_dino_bounds_above_the_removed_ceilings_are_accepted(field: str) -> None:
    value = DINO_UNCAPPED[field][0]
    settings = profile(**LARGE_HOST, **{field: value})
    assert getattr(settings, field) == value


@pytest.mark.parametrize(
    "field,value",
    [(field, bad) for field, (_, refusals) in sorted(DINO_UNCAPPED.items()) for bad in refusals],
)
def test_dino_bounds_refuse_invalid_values(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        profile(**LARGE_HOST, **{field: value})


@pytest.mark.parametrize("field", sorted(DINO_UNCAPPED))
def test_dino_bounds_are_required(field: str) -> None:
    raw = profile().model_dump()
    del raw[field]
    with pytest.raises(ValidationError, match=field):
        DinoSettings.model_validate(raw)


@pytest.mark.parametrize(
    "resource,message",
    [
        ({"workers_per_gpu": 2}, "exactly one worker per device slot"),
        ({"share": "exclusive"}, "does not support share=exclusive"),
        ({"cap": "none"}, "does not support cap=none"),
        ({"cap": "library_budget"}, "does not support cap=library_budget"),
        ({"release_proof": "process_exit"}, "does not support release_proof=process_exit"),
        (
            {"unload": "warm", "idle_timeout_seconds": 5.0},
            "does not support unload=warm",
        ),
        # B2: budgeted is enabled, but only with a host profile (PM answer Q2).
        ({"share": "budgeted"}, "budgeted GPU sharing requires a declared host profile"),
    ],
)
def test_cuda_capability_refusals(resource: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        profile(**gpu_resource_overrides([0, 1], **resource))


def test_budgeted_share_loads_with_a_host_profile_and_maps_to_the_ledger_mode() -> None:
    lease = lease_block(host_service_set="./configs/hosts/dev-8gb.example.yaml")
    settings = profile(**gpu_resource_overrides([0, 1], lease=lease, share="budgeted"))
    assert settings.gpu_sharing is not None and settings.gpu_sharing.mode == "budgeted"


def test_cuda_block_requires_a_lease_and_cpu_refuses_one() -> None:
    with pytest.raises(ValidationError, match="requires an explicit gpu_lease"):
        profile(resources=resource_block([0]), gpu_lease=None)
    with pytest.raises(ValidationError, match="cannot configure a gpu_lease"):
        profile(resources=resource_block(), gpu_lease=lease_block())
    with pytest.raises(ValidationError, match="lease timeout must be shorter than its deadline"):
        profile(**gpu_resource_overrides([0], lease=lease_block(timeout_seconds=30.0)))
    with pytest.raises(ValidationError, match="gpu_ids must be unique ascending"):
        profile(**gpu_resource_overrides([1, 0]))


@pytest.mark.parametrize(
    "field,value",
    [
        ("device_ids", ["cpu"]),
        ("worker_count", 1),
        ("cpu_threads", 2),
        ("max_ram_bytes", 8589934592),
        ("max_vram_bytes_per_worker", 0),
        ("gpu_sharing", None),
    ],
)
def test_pre_resources_keys_are_refused_by_name(field: str, value: Any) -> None:
    # No fallback: the old resource keys moved into ``resources``/``gpu_lease`` (B1).
    with pytest.raises(ValidationError, match=rf"DINO no longer accepts .*{field}"):
        profile(**{field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("modalities", ["image"]),
        ("fp16_proven_safe", False),
        ("idle_timeout_seconds", 0.0),
        ("unload_when_idle", True),
    ],
)
def test_removed_restating_keys_are_refused(field: str, value: Any) -> None:
    # Image-only (artifact-bound), float16 admitted by drift evidence, always unload when the
    # queue drains (safety-bound): a profile still carrying the old key is refused.
    with pytest.raises(ValidationError, match="Extra inputs"):
        profile(**{field: value})


def test_override_all_operational_settings() -> None:
    identity = approved_dino_identity("dinov3", "vits16")
    settings = profile(
        family="dinov3",
        model_variant="vits16",
        model=identity.repository,
        revision=identity.revision,
        manifest_sha256=identity.manifest_sha256,
        dimensions=384,
        snapshot_path="models/n4/custom",
        **gpu_resource_overrides(
            [2, 3],
            cpu_threads=3,
            ram=2147483648,
            vram=123456789,
            reserve=4096,
            lease=lease_block(directory=".tmp/custom-leases", timeout_seconds=2.0),
        ),
        dtype="bfloat16",
        allow_tf32=True,
        attention_implementation="eager",
        pooling_mode="mean",
        norm_epsilon=1e-8,
        output_format="patch_tokens",
        preprocessing_mode="processor",
        max_batch_size=3,
        batch_window_seconds=0.1,
        max_queue_depth=6,
        max_images_per_request=2,
        request_timeout_seconds=31.0,
        close_timeout_seconds=32.0,
        max_staging_bytes_per_worker=123456789,
        resource_probe_timeout_seconds=3.0,
        max_image_pixels=1024,
        max_patch_tokens=400,
        max_image_bytes=1024,
        allowed_image_media_types=["image/png"],
        cache_path=".cache/custom",
        temp_path=".tmp/custom",
    )
    assert settings.device_ids == ("cuda:2", "cuda:3")
    assert settings.worker_count == 2 and settings.cpu_threads == 3
    assert settings.max_ram_bytes == 2147483648
    assert settings.vram_budget_bytes("cuda:3") == 123456789
    assert settings.resources.gpu_reserve_bytes == 4096
    assert settings.gpu_sharing is not None
    assert settings.gpu_sharing.lease_directory == ".tmp/custom-leases"
    assert settings.gpu_sharing.lease_timeout_seconds == 2.0
    assert settings.pooling_mode == "mean" and settings.dtype == "bfloat16"
    assert settings.max_queue_depth == 6 and settings.max_patch_tokens == 400


def test_ram_refuses_unadmitted_decoders_and_processor_scratch() -> None:
    # The older queue+wire estimate admits 2.1 GB; overlapping decoded requests
    # and worker preprocessing make it insufficient even before model loading.
    with pytest.raises(ValidationError, match="RAM budget"):
        profile(**gpu_resource_overrides(ram=2_100_000_000))
    assert (
        profile(
            **gpu_resource_overrides(ram=2_100_000_000), max_images_per_request=1
        ).max_images_per_request
        == 1
    )
    assert profile().admission_ram_bytes() <= profile().max_ram_bytes


@pytest.mark.asyncio
async def test_processor_panorama_refused_before_backend(tmp_path: Path) -> None:
    service, backends = service_with(profile(preprocessing_mode="processor"), tmp_path)
    try:
        with pytest.raises(DinoError, match="image_too_large"):
            await service.embed((image(4096, 1),))
        assert not backends
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_batch_one_requires_peer_load_before_inference(tmp_path: Path) -> None:
    settings = profile(
        **gpu_resource_overrides([0, 1], vram=8 << 30),
        max_batch_size=1,
    )
    gate, peer_started = asyncio.Event(), asyncio.Event()
    backends = []

    class Peer(LabelledBackend):
        async def load(self) -> None:
            peer_started.set()
            await gate.wait()
            await super().load()

    async def factory(settings: DinoSettings, root: Path, device: str) -> LabelledBackend:
        backend = Peer(settings) if device == "cuda:1" else LabelledBackend(settings)
        backends.append(backend)
        return backend

    service = DinoService(settings, tmp_path, factory)
    request = asyncio.create_task(service.embed((image(),)))
    try:
        await peer_started.wait()
        assert not request.done() and not any(backend.calls for backend in backends)
        gate.set()
        await request
    finally:
        gate.set()
        await service.close()
    assert all(backend.closed for backend in backends)


@pytest.mark.asyncio
async def test_batch_one_peer_refusal_never_runs_single_worker(tmp_path: Path) -> None:
    settings = profile(
        **gpu_resource_overrides([0, 1], vram=8 << 30),
        max_batch_size=1,
    )
    backends = []

    class BusyPeer(LabelledBackend):
        async def load(self) -> None:
            raise DinoError("service_busy")

    async def factory(settings: DinoSettings, root: Path, device: str) -> LabelledBackend:
        backend = BusyPeer(settings) if device == "cuda:1" else LabelledBackend(settings)
        backends.append(backend)
        return backend

    service = DinoService(settings, tmp_path, factory)
    try:
        with pytest.raises(DinoError, match="service_busy"):
            await service.embed((image(),))
        assert not any(backend.calls for backend in backends)
    finally:
        await service.close()
    assert all(backend.closed for backend in backends)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["gpu_lease_conflict", "service_busy"])
async def test_lease_contention_recovers_after_drain(tmp_path: Path, code: str) -> None:
    remaining = [1]
    backends = []

    class Contended(LabelledBackend):
        async def load(self) -> None:
            if remaining[0]:
                remaining[0] -= 1
                raise DinoError(code)
            await super().load()

    async def factory(settings: DinoSettings, root: Path, device: str) -> LabelledBackend:
        backend = Contended(settings)
        backends.append(backend)
        return backend

    service = DinoService(profile(), tmp_path, factory)
    try:
        with pytest.raises(DinoError, match=code):
            await service.embed((image(),))
        while service._dispatcher is not None:
            await asyncio.sleep(0)
        assert service.snapshot()["cleanup_error_code"] is None
        assert (await service.embed((image(),)))[0].pooled[0] == 1
    finally:
        await service.close()
    assert all(backend.closed for backend in backends)


@given(st.integers(1, 4096), st.integers(1, 4096))
def test_processor_intermediate_geometry_property(height: int, width: int) -> None:
    # Metadata-only double: property hunting allocates no image/tensor buffers.
    item = SimpleNamespace(
        height=height,
        width=width,
        media_type="image/png",
        pixels=SimpleNamespace(size=(width, height), mode="RGB"),
    )
    settings = profile(preprocessing_mode="processor")
    short, long = sorted((height, width))
    permitted = 256 * (256 * long // short) <= settings.max_image_pixels
    if permitted:
        assert effective_geometry(cast(Any, item), settings) == (224, 224)
    else:
        with pytest.raises(DinoError, match="image_too_large"):
            effective_geometry(cast(Any, item), settings)


@pytest.mark.parametrize("field", list(DinoApiSettings.model_fields))
def test_api_required(field: str) -> None:
    raw = profile().model_dump()
    del raw["api"][field]
    with pytest.raises(ValidationError):
        DinoSettings.model_validate(raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("bind_host", ""),
        ("port", 0),
        ("allow_remote_bind", "true"),
        ("inbound_api_key_file", "../outside.key"),
        ("tls", {}),
        ("max_request_bytes", 0),
        ("max_response_bytes", 0),
        ("max_concurrent_requests", 1),
        ("cleanup_timeout_seconds", float("nan")),
        ("server_backlog", 1),
        ("keep_alive_timeout_seconds", 0),
        ("server_graceful_shutdown_seconds", 0),
        ("access_log_enabled", "false"),
        ("proxy_headers_enabled", True),
        ("server_header_enabled", 1),
    ],
)
def test_api_value_refusals(field: str, value: Any) -> None:
    raw = profile().model_dump()
    raw["api"][field] = value
    with pytest.raises(ValidationError):
        DinoSettings.model_validate(raw)


def test_remote_listener_refuses_plaintext() -> None:
    raw = profile().model_dump()
    raw["api"].update(bind_host="0.0.0.0", allow_remote_bind=True)
    with pytest.raises(ValidationError, match="requires service TLS"):
        DinoSettings.model_validate(raw)


@pytest.mark.asyncio
async def test_microbatch_and_resolution_buckets(tmp_path: Path) -> None:
    service, backends = service_with(profile(max_batch_size=4, max_images_per_request=4), tmp_path)
    try:
        result = await asyncio.gather(*(service.embed((image(side),)) for side in [28, 42, 28, 42]))
        assert len(result) == 4
        await service.close()
        assert service.max_observed_batch == 2
        assert all(len(set(batch)) == 1 for backend in backends for batch in backend.calls)
        assert all(backend.closed for backend in backends)
        assert service.snapshot()["outstanding_images"] == 0
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("sides", [[28, 42, 28, 42], [28, 28, 28, 28]])
@pytest.mark.parametrize("batch_size", [1, 2])
async def test_multiworker_overlap_and_global_drain(
    tmp_path: Path, sides: list[int], batch_size: int
) -> None:
    settings = profile(
        **gpu_resource_overrides([0, 1], vram=8 << 30),
        dtype="bfloat16",
        max_batch_size=batch_size,
    )
    gate = asyncio.Event()
    service, backends = service_with(settings, tmp_path, gate=gate)
    calls = [asyncio.create_task(service.embed((image(side),))) for side in sides]
    try:
        async with asyncio.timeout(30):
            while len(backends) != 2:
                await asyncio.sleep(0)
            await asyncio.gather(*(backend.started.wait() for backend in backends))
        assert service.max_active_workers == 2
        assert service.snapshot()["capacity"]["effective_worker_count"] == 2
        assert service.snapshot()["capacity"]["max_batch_size"] == batch_size
        assert not any(backend.closed for backend in backends)
        gate.set()
        await asyncio.gather(*calls)
        await service.close()
        assert len(backends) == 2 and all(backend.closed for backend in backends)
    finally:
        gate.set()
        await asyncio.gather(*calls, return_exceptions=True)
        await service.close()


@pytest.mark.asyncio
async def test_cancellation_detaches_one_of_four(tmp_path: Path) -> None:
    gate = asyncio.Event()
    service, backends = service_with(profile(), tmp_path, gate=gate)
    calls = [asyncio.create_task(service.embed((image(),))) for _ in range(4)]
    try:
        async with asyncio.timeout(30):
            while not backends:
                await asyncio.sleep(0)
            await backends[0].started.wait()
        calls[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await calls[0]
        assert not backends[0].closed
        gate.set()
        assert len(await asyncio.gather(*calls[1:])) == 3
        await service.close()
        assert backends[0].closed
    finally:
        gate.set()
        await asyncio.gather(*calls, return_exceptions=True)
        await service.close()


@pytest.mark.asyncio
async def test_close_cancellation_keeps_compute_owned(tmp_path: Path) -> None:
    gate = asyncio.Event()
    service, backends = service_with(profile(), tmp_path, gate=gate)
    call = asyncio.create_task(service.embed((image(),)))
    async with asyncio.timeout(30):
        while not backends:
            await asyncio.sleep(0)
        await backends[0].started.wait()
    close = asyncio.create_task(service.close())
    await asyncio.sleep(0)
    close.cancel()
    await asyncio.sleep(0)
    assert not close.done() and not backends[0].closed
    gate.set()
    await call
    with pytest.raises(asyncio.CancelledError):
        await close
    assert backends[0].closed


@pytest.mark.asyncio
async def test_failure_unloads_and_redacts(tmp_path: Path) -> None:
    service, backends = service_with(profile(), tmp_path, fail="yes")
    with pytest.raises(DinoError, match=r"^backend_failed$"):
        await service.embed((image(),))
    with pytest.raises(DinoError, match="backend_failed"):
        await service.close()
    assert backends[0].closed
    with pytest.raises(DinoError):
        await service.embed((image(),))


@pytest.mark.asyncio
async def test_backpressure_counts_cancelled_active_compute(tmp_path: Path) -> None:
    gate = asyncio.Event()
    service, backends = service_with(profile(max_queue_depth=2), tmp_path, gate=gate)
    call = asyncio.create_task(service.embed((image(), image())))
    async with asyncio.timeout(30):
        while not backends:
            await asyncio.sleep(0)
        await backends[0].started.wait()
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    with pytest.raises(DinoError, match="service_busy"):
        await service.embed((image(),))
    gate.set()
    await service.close()


@pytest.mark.asyncio
async def test_contract_and_base64_patch_wire(tmp_path: Path) -> None:
    service, backends = service_with(profile(), tmp_path)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_dino_app(service)), base_url="http://test"
        ) as client:
            pooled = await client.post(
                "/v1/embeddings", json={"model": service.settings.model, "input": uri()}
            )
            assert pooled.status_code == 200
            assert len(pooled.json()["data"][0]["embedding"]) == 384
            patches = await client.post(
                "/v1/embeddings",
                json={
                    "model": service.settings.model,
                    "input": uri(),
                    "output_format": "patch_tokens",
                },
            )
            assert patches.status_code == 200
            entry = patches.json()["data"][0]
            decoded = np.frombuffer(base64.b64decode(entry["embedding"]), dtype="<f4").reshape(
                entry["shape"]
            )
            assert decoded.shape == (4, 384) and np.all(decoded == 1)
            assert entry["dtype"] == "float32" and entry["byte_order"] == "little"
            messages = await client.post(
                "/v1/embeddings",
                json={
                    "model": service.settings.model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [{"type": "image_url", "image_url": {"url": uri()}}],
                        }
                    ],
                },
            )
            assert messages.status_code == 200
            info = await client.get("/v1/service-info")
            assert info.json()["live_qualified"] is False
    finally:
        await service.close()
    assert all(backend.closed for backend in backends)


@pytest.mark.asyncio
async def test_close_timeout_retains_work_until_gate_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = profile(close_timeout_seconds=0.02)
    gate, timed_out = asyncio.Event(), asyncio.Event()
    service, backends = service_with(settings, tmp_path, gate=gate)
    real_wait_for = asyncio.wait_for

    async def observed_wait_for(awaitable: Any, timeout: float) -> Any:
        try:
            return await real_wait_for(awaitable, timeout)
        except TimeoutError:
            if timeout == settings.close_timeout_seconds:
                timed_out.set()
            raise

    monkeypatch.setattr(
        dino_service_module, "asyncio", ModuleView(asyncio, wait_for=observed_wait_for)
    )
    request = asyncio.create_task(service.embed((image(),)))
    while not backends:
        await asyncio.sleep(0)
    await backends[0].started.wait()
    closing = asyncio.create_task(service.close())
    await real_wait_for(timed_out.wait(), 1.0)
    assert not closing.done() and not backends[0].closed
    gate.set()
    await request
    with pytest.raises(DinoError, match="close_timeout"):
        await closing
    assert backends[0].closed


@pytest.mark.asyncio
async def test_cancel_during_load_skips_inference(tmp_path: Path) -> None:
    gate, started = asyncio.Event(), asyncio.Event()

    class SlowLoad(LabelledBackend):
        async def load(self) -> None:
            started.set()
            await gate.wait()
            await super().load()

    backend = SlowLoad(profile())

    async def factory(*_: Any) -> SlowLoad:
        return backend

    service = DinoService(backend.settings, tmp_path, factory)
    request = asyncio.create_task(service.embed((image(),)))
    await started.wait()
    request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request
    assert not backend.closed
    gate.set()
    await service.close()
    assert backend.closed and not backend.calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload,expected,code",
    [
        ({"input": "text"}, 400, "modality_not_supported"),
        ({"input": "data:image/png;base64,invalid"}, 400, "image_invalid"),
        ({"input": []}, 400, "invalid_request"),
        ({"input": "text", "dimensions": True}, 400, "invalid_request"),
        ({"input": "text", "messages": []}, 400, "invalid_request"),
        ({"input": "text", "model": "wrong"}, 400, "invalid_request"),
        ({"input": "text", "encoding_format": "base64"}, 400, "invalid_request"),
    ],
)
async def test_http_refusals(
    tmp_path: Path, payload: dict[str, Any], expected: int, code: str
) -> None:
    service, backends = service_with(profile(), tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_dino_app(service)), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/embeddings", json={"model": service.settings.model, **payload}
        )
        assert response.status_code == expected and response.json()["error"]["code"] == code
    await service.close()
    assert not backends


@pytest.mark.asyncio
async def test_body_limit_and_json_depth(tmp_path: Path) -> None:
    raw = profile().model_dump()
    raw["api"]["max_request_bytes"] = 2048
    service, backends = service_with(DinoSettings.model_validate(raw), tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_dino_app(service)), base_url="http://test"
    ) as client:
        large = await client.post("/v1/embeddings", content=b"x" * 2049)
        assert large.status_code == 413
        from image_correction.dino_server import MAX_DINO_REQUEST_JSON_DEPTH

        depth = MAX_DINO_REQUEST_JSON_DEPTH + 1
        deep = await client.post("/v1/embeddings", content=b"[" * depth + b"0" + b"]" * depth)
        assert deep.status_code == 422
    await service.close()
    assert not backends


@pytest.mark.asyncio
async def test_inbound_key_and_response_size_refusals(tmp_path: Path) -> None:
    from image_correction.secrets import LoadedSecret
    from image_correction.service_boundary import InboundSecurity, wrap_inbound_app

    raw = profile().model_dump()
    raw["api"]["max_response_bytes"] = 10
    service, backends = service_with(DinoSettings.model_validate(raw), tmp_path)
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret("TEST_ONLY_" * 8))
    assert security.api_key is not None
    app = wrap_inbound_app(create_dino_app(service), security, bearer=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (
            await client.post(
                "/v1/embeddings", json={"model": service.settings.model, "input": uri()}
            )
        ).status_code == 401
        response = await client.post(
            "/v1/embeddings",
            json={"model": service.settings.model, "input": uri()},
            headers={"Authorization": "Bearer " + security.api_key.value},
        )
        assert response.status_code == 502
    await service.close()
    assert not backends


@pytest.mark.parametrize(
    "field,value",
    [
        ("bind_host", "::1"),
        ("port", 8093),
        ("max_request_bytes", 4096),
        ("max_response_bytes", 4096),
        ("max_concurrent_requests", 3),
        ("cleanup_timeout_seconds", 2.0),
        ("server_backlog", 256),
        ("keep_alive_timeout_seconds", 7),
        ("server_graceful_shutdown_seconds", 180),
        ("access_log_enabled", True),
        ("server_header_enabled", True),
    ],
)
def test_api_overrides(field: str, value: Any) -> None:
    raw = profile().model_dump()
    raw["api"][field] = value
    settings = DinoSettings.model_validate(raw)
    assert getattr(settings.api, field) == value


def test_api_remote_tls_and_key_override() -> None:
    raw = profile().model_dump()
    raw["api"].update(
        bind_host="0.0.0.0",
        allow_remote_bind=True,
        inbound_api_key_file=".secrets/test-only-dino.key",
        tls={
            "mode": "service",
            "certificate_file": ".secrets/test-only-dino.crt",
            "private_key_file": ".secrets/test-only-dino.pem",
            "trusted_proxy_addresses": [],
        },
    )
    assert DinoSettings.model_validate(raw).api.tls.mode == "service"
    raw["api"].update(
        bind_host="127.0.0.1",
        allow_remote_bind=False,
        proxy_headers_enabled=True,
        tls={
            "mode": "proxy",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": ["127.0.0.1"],
        },
    )
    assert DinoSettings.model_validate(raw).api.proxy_headers_enabled is True


def test_composition_preserves_credential_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import dino_server
    from image_correction.service_boundary import InboundSecurity

    # Labelled double; the shared loader performs actual context validation. Its ``settings``
    # carry the profile values the composition reads for ``service-signals/1``.
    context = SimpleNamespace(settings=signal_settings())
    seen: list[Any] = []

    def loader(paths: Any, **kwargs: Any) -> InboundSecurity:
        seen.append(kwargs["credential_context"])
        return InboundSecurity(tls_mode="none")

    def claim(resolved: Any, kind: str) -> None:
        seen.append((resolved, kind))

    monkeypatch.setattr(dino_server, "load_inbound_security", loader)
    monkeypatch.setattr(dino_server, "budgeted_lease_claim", claim)
    dino_server.compose_dino(profile(), tmp_path, credential_context=cast(Any, context))
    # The same loaded context also validates the declared host set (B2).
    assert seen == [context, (context, "dino")]


@pytest.mark.asyncio
@pytest.mark.parametrize("ready_public", [False, True])
async def test_the_composed_dino_app_opens_ready_only_when_its_profile_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ready_public: bool
) -> None:
    """S1 fix round 1 (F2): the key middleware's public set comes from the composed policy."""

    from image_correction import dino_server
    from image_correction.secrets import LoadedSecret
    from image_correction.service_boundary import InboundSecurity
    from tests.support.signal_doubles import signals_block

    key = "TEST_ONLY_" * 8
    monkeypatch.setattr(
        dino_server,
        "load_inbound_security",
        lambda paths, **kwargs: InboundSecurity(tls_mode="none", api_key=LoadedSecret(key)),
    )
    monkeypatch.setattr(dino_server, "budgeted_lease_claim", lambda resolved, kind: None)
    context = SimpleNamespace(
        settings=SimpleNamespace(
            signals=signals_block(ready_public=ready_public),
            replication=lambda: Replication(True, ()),
            # S2: the composed front builds its drain controller from this deadline.
            scaling=SimpleNamespace(drain_deadline_seconds=30),
        )
    )
    backends: list[LabelledBackend] = []

    async def factory(settings: DinoSettings, root: Path, device: str) -> LabelledBackend:
        backends.append(LabelledBackend(settings))
        return backends[-1]

    app, service, _ = dino_server.compose_dino(
        profile(), tmp_path, factory, credential_context=cast(Any, context)
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/health")).status_code == 200
        anonymous = await client.get("/ready")
        assert anonymous.status_code == (200 if ready_public else 401)
        if ready_public:
            assert anonymous.json() == {"ready": True}
        assert (await client.get("/v1/service-info")).status_code == 401
        keyed = await client.get("/ready", headers={"Authorization": "Bearer " + key})
        assert keyed.status_code == 200
        # The keyed body is the capacity block, unless the profile made readiness public.
        assert ("requests_limit" in keyed.json()) is not ready_public
        wrong = await client.get("/ready", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == (200 if ready_public else 401)
    await service.close()


@pytest.mark.asyncio
async def test_deadline_detaches_and_later_request_survives(tmp_path: Path) -> None:
    raw = profile().model_dump()
    raw.update(request_timeout_seconds=0.1)
    raw["api"]["cleanup_timeout_seconds"] = 0.01
    gate = asyncio.Event()
    service, backends = service_with(DinoSettings.model_validate(raw), tmp_path, gate=gate)
    first = asyncio.create_task(service.embed((image(),)))
    with pytest.raises(DinoError, match="request_timeout"):
        await first
    assert backends and not backends[0].closed
    next_request = asyncio.create_task(service.embed((image(),)))
    gate.set()
    await next_request
    await service.close()
    assert all(backend.closed for backend in backends)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["threshold_digest", "evaluation_labels", "dataset_split"])
async def test_evaluation_control_fields_refused(tmp_path: Path, field: str) -> None:
    """EV service boundary: no evaluator, split authority or thresholds are inferred."""
    service, backends = service_with(profile(), tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_dino_app(service)), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/embeddings",
            json={"model": service.settings.model, "input": uri(), field: "test-only"},
        )
        assert response.status_code == 400
    await service.close()
    assert not backends


@given(
    st.integers(min_value=-10, max_value=1024),
    st.integers(min_value=-10, max_value=1024),
    st.sampled_from([14, 16]),
)
def test_geometry_property(height: int, width: int, patch: int) -> None:
    valid = (
        min(height, width) >= patch
        and height % patch == 0
        and width % patch == 0
        and (height // patch) * (width // patch) <= 4096
    )
    if valid:
        grid = validate_geometry(height, width, patch, 4096)
        assert grid == (height // patch, width // patch)
    else:
        with pytest.raises(DinoError):
            validate_geometry(height, width, patch, 4096)


@given(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(),
        st.text(max_size=16),
        st.lists(st.integers(), max_size=4),
    )
)
def test_dimensions_property(value: Any) -> None:
    # The request echoes ``DinoSettings.dimensions`` (checked against it at the route), which has
    # no source ceiling (decision 315): any integer from 1 is well formed.
    valid = (type(value) is int and value >= 1) or value is None
    if valid:
        assert (
            DinoRequest.model_validate(
                {"model": "test", "input": "test", "dimensions": value}
            ).dimensions
            == value
        )
    else:
        with pytest.raises(ValidationError):
            DinoRequest.model_validate({"model": "test", "input": "test", "dimensions": value})


def _signals(drain: DrainController | None = None, **changes: Any) -> SignalContext:
    return SignalContext(
        SignalPolicy(
            **{
                "retry_after_seconds": 11,
                "metrics_enabled": False,
                "ready_public": False,
                **changes,
            }
        ),
        Replication(True, ()),
        drain,
    )


@pytest.mark.asyncio
async def test_a_drained_dino_service_finishes_held_work_then_closes_proven(
    tmp_path: Path,
) -> None:
    """S2: new work is refused with Retry-After, the held request ends, the close is proven."""
    gate = asyncio.Event()
    service, _backends = service_with(profile(), tmp_path, gate=gate)
    drain = DrainController(deadline_seconds=30)
    app = create_dino_app(service, signals=_signals(drain))
    body = {"model": service.settings.model, "input": uri()}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        held = asyncio.create_task(client.post("/v1/embeddings", json=body))
        deadline = asyncio.get_running_loop().time() + 10
        while (await client.get("/ready")).json()["requests_active"] < 1:
            assert asyncio.get_running_loop().time() < deadline, "held request not admitted"
            await asyncio.sleep(0.01)
        assert (await client.post("/v1/drain")).status_code == 202
        assert_draining_refusal(await client.post("/v1/embeddings", json=body), 11)
        assert (await client.get("/ready")).json()["reason"] == "service_draining"
        assert (await client.get("/health")).status_code == 200
        gate.set()
        assert (await held).status_code == 200
        await drain_finished(drain)
        assert (await client.get("/health")).status_code == 503
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_signal_routes_answer_outside_the_cap_and_the_cap_refuses_with_retry_after(
    tmp_path: Path,
) -> None:
    """S1 (class 8/20): the cap is the application's; /ready and /health never count."""

    gate = asyncio.Event()
    service, _backends = service_with(profile(), tmp_path, gate=gate)
    cap = service.settings.api.max_concurrent_requests
    app = create_dino_app(service, signals=_signals(ready_public=False))
    body = {"model": service.settings.model, "input": uri()}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        held = [asyncio.create_task(client.post("/v1/embeddings", json=body)) for _ in range(cap)]
        deadline = asyncio.get_running_loop().time() + 10
        while (await client.get("/ready")).json()["requests_active"] < cap:
            assert asyncio.get_running_loop().time() < deadline, "held requests not admitted"
            await asyncio.sleep(0.01)
        refused = await client.post("/v1/embeddings", json=body)
        ready = await client.get("/ready")
        health = await client.get("/health")
        info = await client.get("/v1/service-info")
        gate.set()
        results = await asyncio.gather(*held)
    await service.close()
    assert refused.status_code == 503 and refused.json()["error"]["code"] == "service_busy"
    assert refused.headers["retry-after"] == "11"
    assert [item.status_code for item in results] == [200] * cap
    assert ready.status_code == 200 and ready.json()["saturated"] is True
    assert ready.json()["unit"] == "images" and ready.json()["requests_free"] == 0
    assert health.status_code == 200
    assert info.json()["signals"]["capacity"]["requests_limit"] == cap
    assert info.json()["signals"]["replicable"] is True


@pytest.mark.asyncio
async def test_a_closed_dino_service_is_not_ready_and_not_live(tmp_path: Path) -> None:
    service, _backends = service_with(profile(), tmp_path)
    app = create_dino_app(service, signals=_signals())
    await service.close()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ready = await client.get("/ready")
        health = await client.get("/health")
    assert ready.status_code == 503 and ready.json()["reason"] == "service_closed"
    # A closed service needs a restart: no advice to wait.
    assert "retry-after" not in ready.headers
    assert health.status_code == 503


@pytest.mark.asyncio
async def test_the_dino_metrics_route_exists_only_when_enabled(tmp_path: Path) -> None:
    service, _backends = service_with(profile(), tmp_path)
    plain = create_dino_app(service, signals=_signals())
    metered = create_dino_app(service, signals=_signals(metrics_enabled=True))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=plain), base_url="http://test"
    ) as client:
        assert (await client.get("/metrics")).status_code == 404
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=metered), base_url="http://test"
    ) as client:
        assert (await client.get("/metrics")).status_code == 200
    await service.close()
