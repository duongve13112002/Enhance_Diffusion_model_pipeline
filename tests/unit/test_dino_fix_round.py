"""Fix-round regressions: CPU processors/random models and labelled loader/API doubles."""

from __future__ import annotations

import importlib
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import numpy as np
import pytest
import yaml
from PIL import Image
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_service_settings
from image_correction.dino_artifacts import DinoError, StagedDino, stage_dino_snapshot
from image_correction.dino_backend import TransformersDinoBackend
from image_correction.dino_capacity import DinoCapacityError
from image_correction.dino_server import create_dino_app
from image_correction.dino_service import DinoService
from image_correction.dino_settings import DinoSettings
from tests.unit.test_dino_artifacts_backend import closure, synthetic_snapshot, variant_settings
from tests.unit.test_dino_service import ROOT, LabelledBackend, image, profile

GATE_TIMEOUT = 30.0  # Test-only hang protection, not a production deadline.


@pytest.mark.parametrize("family", ["dinov2", "dinov3"])
@pytest.mark.parametrize("dtype", ["bfloat16", "float16"])
def test_peer_build_never_changes_preprocessing_dtype(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, family: str, dtype: str
) -> None:
    """Actual load path + real dtype context/processors; loader uses tiny random weights."""
    import torch
    import transformers
    from transformers.modeling_utils import local_torch_dtype

    import image_correction.dino_backend as module

    if family == "dinov3":
        # Transformers' DINOv3 image processor is torchvision-only; the CI CPU profile has none.
        pytest.importorskip(
            "torchvision", reason="DINOv3 processor needs the optional vision runtime"
        )
    variant = "small" if family == "dinov2" else "vits16"
    # Test-only CPU construction probe; production CPU profiles require fp32.
    settings = variant_settings(family, variant).model_copy(update={"dtype": dtype})
    config, processor_config = closure(family, variant)
    folder = tmp_path / ".tmp/staged"
    folder.mkdir(parents=True)
    (folder / "model.safetensors").write_bytes(b"labelled dummy; never loaded")
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (folder / "preprocessor_config.json").write_text(json.dumps(processor_config), encoding="utf-8")
    config_class: Any = (
        transformers.Dinov2Config if family == "dinov2" else transformers.DINOv3ViTConfig
    )
    model_class: Any = (
        transformers.Dinov2Model if family == "dinov2" else transformers.DINOv3ViTModel
    )
    processor_class = (
        transformers.BitImageProcessor
        if family == "dinov2"
        else transformers.DINOv3ViTImageProcessor
    )
    model = model_class(config_class(hidden_size=24, num_hidden_layers=1, num_attention_heads=3))
    rope_reference = model.rope_embeddings.inv_freq.clone() if family == "dinov3" else None
    entered, release = threading.Event(), threading.Event()
    calls: list[Any] = []

    class Loader:
        @staticmethod
        def from_pretrained(path: str, **kwargs: Any) -> Any:
            calls.append(kwargs["dtype"])
            with local_torch_dtype(kwargs["dtype"]):
                entered.set()
                assert release.wait(GATE_TIMEOUT)
            return model, {
                "missing_keys": [],
                "unexpected_keys": [],
                "mismatched_keys": [],
                "error_msgs": [],
            }

    libraries = SimpleNamespace(
        __version__="5.17.0",
        Dinov2Model=Loader,
        DINOv3ViTModel=Loader,
        BitImageProcessor=processor_class,
        DINOv3ViTImageProcessor=processor_class,
    )
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: libraries if name == "transformers" else real_import(name),
    )
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *_: SimpleNamespace(host=SimpleNamespace(available_bytes=1 << 40)),
    )
    monkeypatch.setattr(module, "apply_precision", lambda *_: None)
    pixels = Image.fromarray(
        np.random.default_rng(179).integers(0, 256, (300, 400, 3), dtype=np.uint8)
    )
    isolated = processor_class(**processor_config)(images=[pixels], return_tensors="pt")[
        "pixel_values"
    ]
    peer = processor_class(**processor_config)
    backend = TransformersDinoBackend(
        settings, tmp_path, "cpu", stage=lambda *_: StagedDino(folder, config, processor_config)
    )
    future = backend._executor.submit(backend._load_sync)
    try:
        assert entered.wait(GATE_TIMEOUT)
        during = peer(images=[pixels], return_tensors="pt")["pixel_values"]
        assert torch.get_default_dtype() is torch.float32
        assert during.dtype is torch.float32
        torch.testing.assert_close(during, isolated, rtol=0, atol=0)
    finally:
        release.set()
        try:
            future.result(timeout=GATE_TIMEOUT)
            backend._close_sync()
        finally:
            backend._executor.shutdown(wait=True)
    after = peer(images=[pixels], return_tensors="pt")["pixel_values"]
    torch.testing.assert_close(after, isolated, rtol=0, atol=0)
    assert calls == [torch.float32]
    assert next(model.parameters()).dtype is getattr(torch, dtype)
    if rope_reference is not None:
        assert model.rope_embeddings.inv_freq.dtype is torch.float32
        torch.testing.assert_close(model.rope_embeddings.inv_freq, rope_reference, rtol=0, atol=0)


@pytest.mark.parametrize("family,variant", [("dinov2", "small"), ("dinov3", "vits16")])
@pytest.mark.parametrize("device", ["cpu", "cuda:0"])
def test_activation_budget_rejects_worst_case_batch(family: str, variant: str, device: str) -> None:
    settings = variant_settings(family, variant)
    raw = settings.model_dump()
    if device != "cpu":
        raw.update(
            device_ids=[device],
            gpu_sharing={
                "mode": "host_lease",
                "lease_directory": ".tmp/leases",
                "lease_timeout_seconds": 1.0,
                "host_service_set": None,
            },
        )
    # Admission is bounded separately; activation envelope is the stricter refusal.
    raw.update(
        max_batch_size=64,
        max_queue_depth=2,
        max_image_pixels=224 * 224,
        max_images_per_request=1,
        preprocessing_mode="native",
        max_patch_tokens=4096,
        max_ram_bytes=8 << 30,
        max_vram_bytes_per_worker=0 if device == "cpu" else 1 << 30,
    )
    with pytest.raises(ValidationError, match=r"max_batch_size.*activation.*budget"):
        DinoSettings.model_validate(raw)
    raw["max_batch_size"] = 2
    if device != "cpu":
        raw["max_vram_bytes_per_worker"] = 8 << 30
    assert DinoSettings.model_validate(raw).max_batch_size == 2


@pytest.mark.asyncio
async def test_precompute_refusal_does_not_fault_service(tmp_path: Path) -> None:
    """Real activation guard/processor/tiny forward; test-only reduced backend budget."""
    import torch
    from transformers import BitImageProcessor, Dinov2Config, Dinov2Model

    settings = profile(max_image_pixels=896 * 896, max_patch_tokens=4096)
    reduced = settings.model_copy(update={"max_ram_bytes": 1 << 30})
    owners: list[TransformersDinoBackend] = []

    class RandomBackend(TransformersDinoBackend):
        async def load(self) -> None:
            self._torch = torch
            self._processor = BitImageProcessor(**closure()[1])
            self._model = cast(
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
            self._loaded = True

    async def factory(*_: Any) -> TransformersDinoBackend:
        backend = RandomBackend(reduced, tmp_path, "cpu")
        owners.append(backend)
        return backend

    service = DinoService(settings, tmp_path, factory)
    try:
        with pytest.raises(DinoError, match="resource_unavailable"):
            await service.embed(tuple(image(896) for _ in range(4)))
        assert service.snapshot()["cleanup_error_code"] is None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_dino_app(service)), base_url="http://test"
        ) as client:
            assert (await client.get("/health")).status_code == 200
        result = await service.embed((image(),))
        assert result[0].patches.shape == (4, 384)
    finally:
        try:
            await service.close()
        finally:
            for backend in owners:
                await backend.aclose()
    assert all(owner._closed for owner in owners)


@pytest.mark.parametrize("allow_tf32,cpu_threads", [(False, 3), (True, 7)])
def test_load_consumes_precision_and_thread_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, allow_tf32: bool, cpu_threads: int
) -> None:
    """API double, no CUDA calls or artifacts; assert values at the load consumer."""
    import image_correction.dino_backend as module

    settings = profile(cpu_threads=cpu_threads).model_copy(update={"allow_tf32": allow_tf32})
    threads: list[int] = []
    torch = SimpleNamespace(
        __version__="2.14.0",
        set_num_threads=threads.append,
        get_default_dtype=lambda: "float32",
        float32="float32",
        backends=SimpleNamespace(
            cuda=SimpleNamespace(matmul=SimpleNamespace(fp32_precision="unset")),
            cudnn=SimpleNamespace(fp32_precision="unset"),
        ),
    )
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: torch if name == "torch" else SimpleNamespace(__version__="5.17.0"),
    )
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *_: SimpleNamespace(host=SimpleNamespace(available_bytes=1 << 40)),
    )

    def stage(*_: Any) -> StagedDino:
        assert threads == [cpu_threads]
        expected = "tf32" if allow_tf32 else "ieee"
        assert torch.backends.cuda.matmul.fp32_precision == expected
        assert torch.backends.cudnn.fp32_precision == expected
        raise DinoError("fp16_unqualified")  # End the probe before file/model loading.

    backend = TransformersDinoBackend(settings, tmp_path, "cpu", stage=stage)
    try:
        with pytest.raises(DinoError, match="fp16_unqualified"):
            backend._load_sync()
    finally:
        backend._executor.shutdown(wait=True)


@pytest.mark.asyncio
async def test_missing_discovered_gpu_refused_with_microbatching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Torch lists both IDs, inventory lists one: never ignore a configured GPU."""
    import image_correction.dino_backend as module

    settings = profile(
        device_ids=["cuda:0", "cuda:1"],
        worker_count=2,
        max_batch_size=2,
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
        cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 2),
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: None),
    )
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: torch if name == "torch" else SimpleNamespace(__version__="5.17.0"),
    )
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *_: SimpleNamespace(
            host=SimpleNamespace(available_bytes=1 << 40), devices=(SimpleNamespace(device_id=0),)
        ),
    )
    monkeypatch.setattr(module, "validate_managed_cuda_environment", lambda: None)
    backend = TransformersDinoBackend(
        settings, tmp_path, "cuda:0", stage=lambda *_: pytest.fail("artifact reads must not occur")
    )
    try:
        with pytest.raises(DinoCapacityError) as failure:
            await backend.load()
        assert failure.value.capacity["effective_device_ids"] == ["cuda:0"]
        assert failure.value.capacity["status"] == "refused"
        assert "configured devices cannot be ignored" in failure.value.message
        assert backend._lease is None
    finally:
        await backend.aclose()


@pytest.mark.asyncio
async def test_compute_resource_failure_still_latches(tmp_path: Path) -> None:
    class ComputeFailure(LabelledBackend):
        async def encode(self, images: Any) -> Any:
            raise DinoError("resource_unavailable")

    async def factory(settings: DinoSettings, *_: Any) -> ComputeFailure:
        return ComputeFailure(settings)

    service = DinoService(profile(), tmp_path, factory)
    with pytest.raises(DinoError, match="resource_unavailable"):
        await service.embed((image(),))
    assert service.snapshot()["cleanup_error_code"] == "resource_unavailable"
    with pytest.raises(DinoError, match="resource_unavailable"):
        await service.close()


def test_correction_profiles_have_no_dino_binding() -> None:
    for name in ("configs/dev.yaml", "configs/linux-h200.yaml"):
        raw = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
        assert "dino" not in raw
        assert RuntimeSettings.model_validate(raw).dino is None


@pytest.mark.parametrize("code", ["fp16_unqualified", "resource_unavailable", "unexpected"])
@pytest.mark.parametrize("after_copy", [False, True])
def test_staging_preserves_refusal_codes_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str, after_copy: bool
) -> None:
    import image_correction.dino_artifacts as module

    settings, _ = synthetic_snapshot(tmp_path)

    def refuse(*_: Any) -> None:
        if code == "unexpected":
            raise ValueError("private upstream detail")
        raise DinoError(code)

    monkeypatch.setattr(
        module, "validate_closure" if after_copy else "verify_fp16_evidence", refuse
    )
    with pytest.raises(DinoError) as failure:
        stage_dino_snapshot(settings, tmp_path)
    assert failure.value.code == ("setup_refused" if code == "unexpected" else code)
    assert not list((tmp_path / settings.temp_path).glob("dino-*"))


def test_dino_diagnostic_selects_own_listener() -> None:
    from image_correction.owned_service_diagnostics import select_listener

    resolved = load_service_settings(ROOT / "configs/services/dino.example.yaml", ROOT, "dino")
    assert resolved.settings.dino is not None
    assert select_listener(resolved, "dino", None) is resolved.settings.dino.api


def test_dino_diagnostic_invokes_module_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import cli
    from image_correction import dino_diagnostics as module

    calls: list[Any] = []
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "diagnostic",
            "--log",
            str(tmp_path / "log"),
            "--project-root",
            str(ROOT),
            "--config",
            "configs/services/dino.example.yaml",
        ],
    )
    monkeypatch.setattr(
        module,
        "run_with_diagnostics",
        lambda root, config, kind, service_id, log, invoke, **kwargs: invoke(),
    )

    def launch(argv: list[str]) -> int:
        calls.append(argv)
        return 0

    monkeypatch.setattr(module, "serve_main", launch)
    monkeypatch.setattr(
        cli, "main", lambda *_: pytest.fail("DINO must use its own module launcher")
    )
    assert module.main() == 0
    assert calls == [
        ["--project-root", str(ROOT), "--config", str(Path("configs/services/dino.example.yaml"))]
    ]


@pytest.mark.parametrize("bad", ["plaintext", "remote", "proxy", "no-key"])
def test_loopback_test_security_checks_dino_listener(bad: str) -> None:
    raw = yaml.safe_load((ROOT / "configs/services/dino.example.yaml").read_text(encoding="utf-8"))
    raw["loopback_test_security"] = {
        "mode": "temporary_credentials_v1",
        "credential_project_root": ".tmp/dino-test",
    }
    api = raw["dino"]["api"]
    api.update(
        bind_host="127.0.0.1",
        allow_remote_bind=False,
        proxy_headers_enabled=False,
        inbound_api_key_file=".secrets/test-only.key",
        tls={
            "mode": "service",
            "certificate_file": ".secrets/test-only.crt",
            "private_key_file": ".secrets/test-only.pem",
            "trusted_proxy_addresses": [],
        },
    )
    assert RuntimeSettings.model_validate(raw).dino is not None
    if bad == "plaintext":
        api["tls"] = {
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        }
    elif bad == "remote":
        api.update(bind_host="0.0.0.0", allow_remote_bind=True)
    elif bad == "proxy":
        api["tls"] = {
            "mode": "proxy",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": ["127.0.0.1"],
        }
        api["proxy_headers_enabled"] = True
    else:
        api["inbound_api_key_file"] = None
    with pytest.raises(ValidationError, match="loopback test listeners"):
        RuntimeSettings.model_validate(raw)
