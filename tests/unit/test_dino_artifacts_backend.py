"""Synthetic closures and tiny random real models; no production weights or CUDA."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from pydantic import ValidationError

from image_correction.dino_artifacts import (
    DinoError,
    StagedDino,
    stage_dino_snapshot,
    validate_closure,
    verify_fp16_evidence,
)
from image_correction.dino_backend import TransformersDinoBackend, apply_precision, extract_features
from image_correction.dino_capacity import DinoCapacityError
from image_correction.dino_environment import dino_environment
from image_correction.dino_identity import approved_dino_identity
from image_correction.dino_service import DinoService
from image_correction.dino_settings import DinoSettings
from tests.support.precision import preserved_real_torch_precision
from tests.unit.test_dino_service import LabelledBackend, image, profile


def test_constructor_excludes_overlapping_global_dtype_contexts() -> None:
    """Labelled loader double: no weights; actual wrapper and real dtype context."""
    import torch
    from transformers.modeling_utils import local_torch_dtype

    from image_correction.dino_backend import construct_dino_model

    entered, release, second_entered, attempting = (threading.Event() for _ in range(4))
    calls = []
    original = torch.get_default_dtype()

    class Loader:
        @staticmethod
        def from_pretrained(directory: str, **kwargs: Any) -> torch.dtype:
            with local_torch_dtype(torch.bfloat16):
                calls.append(directory)
                if directory == "first":
                    entered.set()
                    assert release.wait(2.0), "test-owned construction gate hung"
                else:
                    second_entered.set()
                return torch.get_default_dtype()

    def second() -> Any:
        attempting.set()
        return construct_dino_model(Loader, "second")

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(construct_dino_model, Loader, "first")
        try:
            assert entered.wait(2.0)
            other = executor.submit(second)
            assert attempting.wait(2.0)
            assert not second_entered.wait(0.1)
        finally:
            release.set()
        assert first.result(timeout=2.0) == torch.bfloat16
        assert other.result(timeout=2.0) == torch.bfloat16
    assert calls == ["first", "second"]
    assert torch.get_default_dtype() == original


def closure(
    family: str = "dinov2", variant: str = "small"
) -> tuple[dict[str, Any], dict[str, Any]]:
    identity = approved_dino_identity(family, variant)
    config: dict[str, Any] = {
        "model_type": "dinov3_vit" if family == "dinov3" else "dinov2",
        "architectures": ["DINOv3ViTModel" if family == "dinov3" else "Dinov2Model"],
        "hidden_size": identity.dimensions,
        "num_hidden_layers": identity.layers,
        "num_attention_heads": identity.heads,
        "patch_size": identity.patch_size,
        "num_channels": 3,
        "image_size": 224,
        "layerscale_value": 1.0,
        "hidden_act": "silu" if variant == "vits16plus" else "gelu",
    }
    if family == "dinov3":
        config.update(
            num_register_tokens=4,
            rope_theta=100.0,
            use_gated_mlp=identity.gated,
            intermediate_size=4 * identity.dimensions,
        )
    else:
        config.update(use_swiglu_ffn=identity.gated, mlp_ratio=4)
    processor = {
        "image_mean": [0.485, 0.456, 0.406],
        "image_std": [0.229, 0.224, 0.225],
        "do_normalize": True,
        "do_rescale": True,
        "do_resize": True,
        "rescale_factor": 1 / 255,
        "resample": 2 if family == "dinov3" else 3,
        "size": {"height": 224, "width": 224} if family == "dinov3" else {"shortest_edge": 256},
        "do_center_crop": family != "dinov3",
        "crop_size": {"height": 224, "width": 224},
    }
    return config, processor


def variant_settings(family: str, variant: str, **kwargs: Any) -> DinoSettings:
    identity = approved_dino_identity(family, variant)
    return profile(
        family=family,
        model_variant=variant,
        model=identity.repository,
        revision=identity.revision,
        dimensions=identity.dimensions,
        manifest_sha256=identity.manifest_sha256,
        **kwargs,
    )


def synthetic_snapshot(root: Path) -> tuple[DinoSettings, Path]:
    settings = profile(
        snapshot_path="models/n4/test-only",
        temp_path=".tmp/test-only",
        max_staging_bytes_per_worker=10000,
    )
    snapshot = root / settings.snapshot_path
    snapshot.mkdir(parents=True)
    config, processor = closure()
    content = {
        "config.json": json.dumps(config).encode(),
        "preprocessor_config.json": json.dumps(processor).encode(),
        "model.safetensors": b"labelled synthetic bytes, never loaded",
    }
    files = []
    for filename, raw in content.items():
        (snapshot / filename).write_bytes(raw)
        files.append(
            {
                "filename": filename,
                "role": {
                    "config.json": "model_config",
                    "preprocessor_config.json": "processor",
                    "model.safetensors": "model",
                }[filename],
                "sha256": hashlib.sha256(raw).hexdigest(),
                "size_bytes": len(raw),
            }
        )
    manifest = {
        "schema_version": 1,
        "source": "hugging_face",
        "repository": settings.model,
        "revision": settings.revision,
        "destination": settings.snapshot_path,
        "platform": None,
        "archives": [],
        "files": files,
    }
    raw = json.dumps(manifest).encode()
    (snapshot / ".artifact-manifest.json").write_bytes(raw)
    # Test-only authority injection for synthetic bytes; production validates immutable pins.
    return settings.model_copy(
        update={"manifest_sha256": hashlib.sha256(raw).hexdigest()}
    ), snapshot


def test_catalog_pins_and_licences() -> None:
    catalog = json.loads(
        (
            Path(__file__).resolve().parents[2] / "configs/artifacts/dino-service-catalog.json"
        ).read_text(encoding="utf-8")
    )
    assert len(catalog["models"]) == 8
    for selection, record in catalog["models"].items():
        family, variant = selection.split("/")
        identity = approved_dino_identity(family, variant)
        assert identity.revision == record["manifest"]["revision"]
        assert identity.manifest_sha256 == record["manifest_sha256"]
        assert record["licence_name"] == identity.licence_name
        assert record["manifest"]["platform"] is None


@pytest.mark.parametrize(
    "family,variant",
    [
        ("dinov2", "small"),
        ("dinov2", "base"),
        ("dinov2", "large"),
        ("dinov2", "giant"),
        ("dinov3", "vits16"),
        ("dinov3", "vits16plus"),
        ("dinov3", "vitb16"),
        ("dinov3", "vitl16"),
    ],
)
def test_all_variant_closures(family: str, variant: str) -> None:
    config, processor = closure(family, variant)
    validate_closure(config, processor, variant_settings(family, variant))


@pytest.mark.parametrize(
    "field,value",
    [
        ("model_type", "dinov2"),
        ("hidden_size", 768),
        ("num_register_tokens", 0),
        ("rope_theta", None),
        ("layerscale_value", None),
        ("use_gated_mlp", True),
    ],
)
def test_identity_closure_refusals(field: str, value: Any) -> None:
    config, processor = closure("dinov3", "vits16")
    config[field] = value
    with pytest.raises(DinoError, match="setup_refused"):
        validate_closure(config, processor, variant_settings("dinov3", "vits16"))


def test_processor_drift_refused() -> None:
    config, processor = closure()
    processor["image_std"][0] += 1e-4
    with pytest.raises(DinoError):
        validate_closure(config, processor, profile())


def test_hash_verified_staging_and_owned_cleanup(tmp_path: Path) -> None:
    settings, snapshot = synthetic_snapshot(tmp_path)
    staged = stage_dino_snapshot(settings, tmp_path)
    before = (staged.directory / "model.safetensors").read_bytes()
    (snapshot / "model.safetensors").write_bytes(b"replaced after staging")
    assert (staged.directory / "model.safetensors").read_bytes() == before
    staged.close()
    assert not staged.directory.exists()


def test_manifest_digest_refuses_semantic_equivalent_tampering(tmp_path: Path) -> None:
    settings, snapshot = synthetic_snapshot(tmp_path)
    path = snapshot / ".artifact-manifest.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(DinoError, match="setup_refused"):
        stage_dino_snapshot(settings, tmp_path)


@pytest.mark.parametrize(
    "target",
    ["config.json", "preprocessor_config.json", "model.safetensors", ".artifact-manifest.json"],
)
def test_corrupt_file_refused(tmp_path: Path, target: str) -> None:
    settings, snapshot = synthetic_snapshot(tmp_path)
    path = snapshot / target
    raw = path.read_bytes()
    path.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
    with pytest.raises(DinoError):
        stage_dino_snapshot(settings, tmp_path)
    assert not list((tmp_path / ".tmp/test-only").glob("dino-*"))


def test_staging_budget_refused(tmp_path: Path) -> None:
    settings, _ = synthetic_snapshot(tmp_path)
    with pytest.raises(DinoError):
        stage_dino_snapshot(
            settings.model_copy(update={"max_staging_bytes_per_worker": 1}), tmp_path
        )


def evidence(settings: DinoSettings) -> dict[str, Any]:
    return {
        "schema": "dino-fp16-drift-v1",
        "family": settings.family,
        "variant": settings.model_variant,
        "revision": settings.revision,
        "manifest_sha256": settings.manifest_sha256,
        "reference_dtype": "float32",
        "reference_allow_tf32": False,
        "dtype": "float16",
        "attention_implementation": settings.attention_implementation,
        "allow_tf32": settings.allow_tf32,
        "preprocessing_mode": settings.preprocessing_mode,
        "label_set_sha256": "f" * 64,
        "sample_count": 36,
        "max_cosine_drift": 0.001,
    }


@pytest.mark.parametrize("change", [None, "drift", "family", "reference", "digest", "nan", "bool"])
def test_fp16_requires_recorded_variant_drift(tmp_path: Path, change: str | None) -> None:
    settings = profile(
        device_ids=["cuda:0"],
        dtype="float16",
        fp16_proven_safe=True,
        fp16_evidence_path="runs/drift.json",
        fp16_evidence_sha256="0" * 64,
        max_vram_bytes_per_worker=8 << 30,
        gpu_sharing={
            "mode": "host_lease",
            "lease_directory": ".tmp/leases",
            "lease_timeout_seconds": 1.0,
            "host_service_set": None,
        },
    )
    record = evidence(settings)
    if change == "drift":
        record["max_cosine_drift"] = 0.00101
    if change == "family":
        record["family"] = "dinov3"
    if change == "reference":
        record["reference_allow_tf32"] = True
    if change == "nan":
        record["max_cosine_drift"] = float("nan")
    if change == "bool":
        record["sample_count"] = True
    path = tmp_path / "runs/drift.json"
    path.parent.mkdir()
    raw = json.dumps(record).encode()
    path.write_bytes(raw)
    settings = settings.model_copy(
        update={
            "fp16_evidence_sha256": hashlib.sha256(raw).hexdigest()
            if change != "digest"
            else "0" * 64
        }
    )
    if change is None:
        verify_fp16_evidence(settings, tmp_path)
    else:
        with pytest.raises(DinoError):
            verify_fp16_evidence(settings, tmp_path)


@pytest.mark.parametrize("family", ["dinov2", "dinov3"])
@pytest.mark.parametrize("attention", ["eager", "sdpa"])
def test_tiny_random_real_models_registers_cls_and_mean(family: str, attention: str) -> None:
    import torch
    from transformers import Dinov2Config, Dinov2Model, DINOv3ViTConfig, DINOv3ViTModel

    torch.manual_seed(41)
    torch.set_num_threads(1)
    v3 = family == "dinov3"
    patch = 16 if v3 else 14
    config_cls: Any = DINOv3ViTConfig if v3 else Dinov2Config
    model_cls: Any = DINOv3ViTModel if v3 else Dinov2Model
    kw: dict[str, Any] = {
        "hidden_size": 24,
        "num_hidden_layers": 1,
        "num_attention_heads": 3,
        "patch_size": patch,
        "image_size": patch * 2,
        "attn_implementation": attention,
    }
    if v3:
        kw.update(num_register_tokens=4, intermediate_size=48)
    model = model_cls(config_cls(**kw)).eval()
    pixels = torch.rand(2, 3, patch * 2, patch * 3)
    with torch.inference_mode():
        output = model(pixel_values=pixels, return_dict=True)
    assert output.last_hidden_state.shape == (2, 6 + (5 if v3 else 1), 24)
    cls = extract_features(
        output, family=family, pooling="cls", grid=(2, 3), dimensions=24, epsilon=1e-12
    )
    mean = extract_features(
        output, family=family, pooling="mean", grid=(2, 3), dimensions=24, epsilon=1e-12
    )
    expected = output.last_hidden_state[:, 5 if v3 else 1 :, :].numpy()
    assert np.array_equal(cls[0].patches, expected[0])
    assert np.isclose(np.linalg.norm(cls[0].pooled), 1)
    assert not np.allclose(cls[0].pooled, mean[0].pooled)
    with pytest.raises(DinoError):
        extract_features(
            output,
            family="dinov2" if v3 else "dinov3",
            pooling="cls",
            grid=(2, 3),
            dimensions=24,
            epsilon=1e-12,
        )


def test_tf32_readback_toggle_with_labelled_api_double() -> None:
    torch = SimpleNamespace(
        backends=SimpleNamespace(
            cuda=SimpleNamespace(matmul=SimpleNamespace(fp32_precision="ieee")),
            cudnn=SimpleNamespace(fp32_precision="ieee"),
        )
    )
    apply_precision(torch, True)
    assert torch.backends.cuda.matmul.fp32_precision == "tf32"
    apply_precision(torch, False)
    assert torch.backends.cudnn.fp32_precision == "ieee"
    assert profile().model_dump()["allow_tf32"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [False, True])
async def test_real_backend_with_tiny_random_loader_and_real_processor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    """Real CPU forward/processor/release; loader returns random weights, never reads them."""
    import torch
    import transformers

    pytest.importorskip(
        "torchvision", reason="DINO real processor needs the optional vision runtime"
    )
    from transformers import BitImageProcessor, Dinov2Config, Dinov2Model

    settings = profile(cpu_threads=1)
    config, processor = closure()
    folder = tmp_path / ".tmp/staged"
    folder.mkdir(parents=True)
    (folder / "model.safetensors").write_bytes(b"test-only not a weight file")
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (folder / "preprocessor_config.json").write_text(json.dumps(processor), encoding="utf-8")
    model = cast(
        Any,
        Dinov2Model(
            Dinov2Config(
                hidden_size=384,
                num_hidden_layers=1,
                num_attention_heads=6,
                image_size=28,
                patch_size=14,
            )
        ),
    ).eval()
    calls = []

    class RandomLoader:
        @staticmethod
        def from_pretrained(path: str, **kwargs: Any) -> Any:
            calls.append(kwargs)
            return model, {
                "missing_keys": ["test-only-missing-key"] if missing else [],
                "unexpected_keys": [],
                "mismatched_keys": [],
                "error_msgs": [],
            }

    libraries = SimpleNamespace(
        __version__="5.17.0", Dinov2Model=RandomLoader, BitImageProcessor=BitImageProcessor
    )
    import image_correction.dino_backend as module

    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: libraries if name == "transformers" else real_import(name),
    )
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *args: SimpleNamespace(host=SimpleNamespace(available_bytes=1 << 40)),
    )
    monkeypatch.setattr(module, "apply_precision", lambda *args: None)
    backend = TransformersDinoBackend(
        settings, tmp_path, "cpu", stage=lambda *_: StagedDino(folder, config, processor)
    )
    try:
        if missing:
            with pytest.raises(DinoError, match="setup_refused"):
                await backend.encode((image(), image()))
        else:
            features = await backend.encode((image(), image()))
            assert features[0].patches.shape == (4, 384)
        assert calls[0]["local_files_only"] is True
        assert calls[0]["dtype"] is torch.float32 and calls[0]["use_safetensors"] is True
        assert calls[0]["output_loading_info"] is True
        assert transformers.__version__ == "5.17.0"
    finally:
        await backend.aclose()
    assert backend._model is None and backend._closed
    assert not folder.exists()


@pytest.mark.asyncio
async def test_cleanup_failure_latches_and_keeps_owner(tmp_path: Path) -> None:
    owners = []

    class BadCleanup(LabelledBackend):
        async def aclose(self) -> None:
            raise RuntimeError("labelled cleanup failure")

    async def factory(settings: DinoSettings, root: Path, device: str) -> BadCleanup:
        backend = BadCleanup(settings)
        owners.append(backend)
        return backend

    service = DinoService(profile(), tmp_path, factory)
    await service.embed((image(),))
    with pytest.raises(DinoError, match="cleanup_failed"):
        await service.close()
    assert service.snapshot()["resident_workers"] == 1
    with pytest.raises(DinoError, match="cleanup_failed"):
        await service.embed((image(),))


def test_v3_140_geometry_refused_before_loading(tmp_path: Path) -> None:
    from image_correction.dino_backend import effective_geometry

    with pytest.raises(DinoError, match="patch_geometry_mismatch"):
        effective_geometry(image(140), variant_settings("dinov3", "vits16"))


def test_missing_pooling_is_refusal() -> None:
    raw = profile().model_dump()
    del raw["pooling_mode"]
    with pytest.raises(ValidationError):
        DinoSettings.model_validate(raw)


def test_one_worker_batch_one_names_both_fields() -> None:
    with pytest.raises(ValidationError, match=r"max_batch_size=1 requires worker_count"):
        profile(max_batch_size=1)


@pytest.mark.asyncio
async def test_discovery_reduces_two_workers_to_one_refuses_batch_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.dino_backend as module

    settings = profile(
        device_ids=["cuda:0", "cuda:1"],
        worker_count=2,
        max_batch_size=1,
        dtype="bfloat16",
        max_vram_bytes_per_worker=8 << 30,
        gpu_sharing={
            "mode": "host_lease",
            "lease_directory": ".tmp/leases",
            "lease_timeout_seconds": 1.0,
            "host_service_set": None,
        },
    )
    torch = SimpleNamespace(
        __version__="2.14.0",
        cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 1),
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: None),
    )
    libraries = SimpleNamespace(__version__="5.17.0")
    monkeypatch.setattr(
        importlib, "import_module", lambda name: torch if name == "torch" else libraries
    )
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *_: SimpleNamespace(
            host=SimpleNamespace(available_bytes=1 << 40),
            devices=(SimpleNamespace(device_id=0, available_bytes=2000000),),
        ),
    )
    monkeypatch.setattr(module, "_release_host_working_set", lambda: None)
    backend = TransformersDinoBackend(
        settings,
        tmp_path,
        "cuda:0",
        stage=lambda *_: pytest.fail("must refuse before artifact reads"),
    )
    try:
        with pytest.raises(DinoCapacityError, match="capacity_unsupported") as failure:
            await backend.load()
        assert "max_batch_size" in failure.value.message and "worker_count" in failure.value.message
        assert failure.value.capacity["effective_worker_count"] == 1
        assert failure.value.capacity["status"] == "refused"
        assert backend._lease is None
    finally:
        await backend.aclose()


@pytest.mark.parametrize("retained", [False, True])
def test_cuda_release_sequence_with_labelled_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, retained: bool
) -> None:
    import image_correction.dino_backend as module

    events: list[str] = []
    cuda = SimpleNamespace(
        device=lambda *_: nullcontext(),
        synchronize=lambda *_: events.append("synchronize"),
        empty_cache=lambda: events.append("empty_cache"),
        memory_allocated=lambda *_: 1 if retained else 0,
        memory_reserved=lambda *_: 0,
        max_memory_allocated=lambda *_: 123,
        set_per_process_memory_fraction=lambda *_: events.append("restore_fraction"),
    )
    torch = SimpleNamespace(
        cuda=cuda,
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: events.append("clear_cublas")),
    )
    monkeypatch.setattr(module, "_release_host_working_set", lambda: events.append("trim_host"))
    backend = TransformersDinoBackend(profile(), tmp_path, "cuda:0")
    backend._torch = torch
    backend._baseline = (0, 0)
    backend._memory_fraction = 1.0
    backend._lease = cast(Any, SimpleNamespace(release=lambda: events.append("release_lease")))
    try:
        if retained:
            with pytest.raises(DinoError, match="cleanup_failed"):
                backend._close_sync()
            assert "release_lease" not in events and backend._lease is not None
        else:
            backend._close_sync()
            assert events == [
                "synchronize",
                "clear_cublas",
                "empty_cache",
                "restore_fraction",
                "trim_host",
                "release_lease",
            ]
            assert backend.release_evidence["allocated_after_bytes"] == 0
    finally:
        backend._executor.shutdown(wait=True)


@pytest.mark.asyncio
async def test_missing_cleanup_symbol_refused_before_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PP-03 prerequisite double; no real CUDA discovery or model load."""
    import image_correction.dino_backend as module

    settings = profile(
        device_ids=["cuda:0", "cuda:1"],
        worker_count=2,
        max_ram_bytes=8_589_934_592,
        max_vram_bytes_per_worker=8 << 30,
        gpu_sharing={
            "mode": "host_lease",
            "lease_directory": ".tmp/leases",
            "lease_timeout_seconds": 1.0,
            "host_service_set": None,
        },
    )
    torch = SimpleNamespace(
        __version__="2.14.0",
        cuda=SimpleNamespace(is_available=lambda: True),
        _C=SimpleNamespace(),
    )
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: torch if name == "torch" else SimpleNamespace(__version__="5.17.0"),
    )
    monkeypatch.setattr(module, "discover_resource_inventory", lambda *_: object())
    monkeypatch.setattr(module, "_release_host_working_set", lambda: None)
    backend = TransformersDinoBackend(
        settings, tmp_path, "cuda:0", stage=lambda *_: pytest.fail("artifact access forbidden")
    )
    try:
        with pytest.raises(DinoError, match="device_unavailable"):
            await backend.load()
        assert backend._lease is None and not backend._loaded
    finally:
        await backend.aclose()


def test_cache_and_temp_environment_override(tmp_path: Path) -> None:
    settings = profile(cache_path=".cache/selected", temp_path=".tmp/selected")
    previous = os.environ.get("HF_HOME")
    with dino_environment(settings, tmp_path):
        assert os.environ["HF_HOME"] == str(tmp_path / ".cache/selected/huggingface")
        assert os.environ["TORCHINDUCTOR_CACHE_DIR"] == str(tmp_path / ".cache/selected/inductor")
        assert os.environ["HF_HUB_OFFLINE"] == "1"
        assert Path(tempfile.gettempdir()) == tmp_path / ".tmp/selected"
    assert os.environ.get("HF_HOME") == previous


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind,code", [("conflict", "gpu_lease_conflict"), ("timeout", "service_busy")]
)
async def test_backend_preserves_lease_error_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, code: str
) -> None:
    """CPU stage injection of the real exception classes; no GPU/weights/OS lease."""
    import image_correction.dino_backend as module
    from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseTimeoutError

    error_type = GpuLeaseConflictError if kind == "conflict" else GpuLeaseTimeoutError

    def stage(*_: Any) -> Any:
        raise error_type("labelled CPU exception injection")

    monkeypatch.setattr(module, "_release_host_working_set", lambda: None)
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *_: SimpleNamespace(host=SimpleNamespace(available_bytes=1 << 40), devices=()),
    )
    backend = TransformersDinoBackend(profile(), tmp_path, "cpu", stage=stage)
    # load() writes the real Torch precision selectors before it stages; restore them.
    with preserved_real_torch_precision():
        try:
            with pytest.raises(DinoError, match=code):
                await backend.load()
        finally:
            await backend.aclose()
