"""R3-PREC: CPU contracts and tiny artifact fixtures; no model loading or GPU work."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import torch
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import editor_artifacts, editor_safetensors
from image_correction.config import (
    KnowledgeEmbeddingSettings,
    LocalEditorSettings,
    SegmentationSettings,
)
from image_correction.editor_contracts import TorchExecutionPrecision
from image_correction.editor_model_packages import Quantization
from image_correction.embedding_families import EmbeddingRunIdentity, qwen3_prompt_identity
from image_correction.local_editor import SdxlDiffusersBackend
from image_correction.model_artifacts import ArtifactFile, ArtifactManifest, ArtifactSource
from image_correction.paths import ProjectPaths
from image_correction.resources import (
    configured_tf32,
    editor_compute_bytes,
    read_tf32,
    torch_tf32_scope,
)
from tests.support.precision import configured_cudnn, cuda_allocator_double, precision_backends
from tests.support.resource_profiles import gpu_resource_overrides
from tests.unit.test_editor_safetensors import _package
from tests.unit.test_local_editor import backend_config

ROOT = Path(__file__).resolve().parents[2]


def local_payload(family: str = "sdxl") -> dict[str, Any]:
    name = {
        "sdxl": "services/editor-sdxl.example.yaml",
        "flux": "flux2-klein-native-mask.example.yaml",
        "qwen": "qwen-image-2-1.example.yaml",
    }[family]
    return yaml.safe_load((ROOT / "configs" / name).read_text(encoding="utf-8"))["editor"]["local"]


@pytest.mark.parametrize("family", ["flux", "qwen"])
@pytest.mark.parametrize("dtype", ["bfloat16", "float32"])
def test_family_nondefault_dtype_and_tf32(family: str, dtype: str) -> None:
    payload = local_payload(family)
    payload.update(dtype=dtype, allow_tf32=True)
    value = LocalEditorSettings.model_validate(payload)
    assert value.dtype == dtype and value.allow_tf32 is True


@pytest.mark.parametrize("family", ["sdxl", "flux", "qwen"])
@pytest.mark.parametrize("bad", ["bf16", "fp16", "half", "FLOAT32", "BFloat16", "bfloat16 ", None])
def test_dtype_alias_case_and_missing_fail_closed(family: str, bad: object) -> None:
    payload = local_payload(family)
    payload["dtype"] = bad
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(payload)


@pytest.mark.parametrize("family", ["flux", "qwen"])
def test_unqualified_float16_is_refused_precisely(family: str) -> None:
    payload = local_payload(family)
    payload["dtype"] = "float16"
    with pytest.raises(ValidationError, match="not source-qualified"):
        LocalEditorSettings.model_validate(payload)


@given(st.one_of(st.text(), st.none(), st.integers(), st.booleans()))
@settings(max_examples=75)
def test_dtype_allowlist_property(value: object) -> None:
    # Oracle is the source-qualified family contract, independent of implementation.
    if type(value) is str and value in ("bfloat16", "float32"):
        assert editor_compute_bytes(value) in (2, 4)
    else:
        with pytest.raises(ValueError):
            editor_compute_bytes(value)  # type: ignore[arg-type]


@given(st.one_of(st.text(), st.none(), st.integers(), st.booleans()))
@settings(max_examples=75)
def test_variant_allowlist_property(value: object) -> None:
    payload = local_payload()
    payload["weights_variant"] = value
    if type(value) is str and value in ("fp16", "none"):
        assert LocalEditorSettings.model_validate(payload).weights_variant == value
    else:
        with pytest.raises(ValidationError):
            LocalEditorSettings.model_validate(payload)


@pytest.mark.parametrize(
    "missing", ["dtype", "weights_variant", "allow_tf32", "artifact_manifest_sha256"]
)
def test_managed_sdxl_precision_keys_must_be_explicit(missing: str) -> None:
    payload = local_payload()
    payload.pop(missing)
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(payload)


@pytest.mark.parametrize("setting", ["allow_tf32", "weights_variant", "artifact_manifest_sha256"])
@pytest.mark.parametrize("bad", [1, "TRUE", [], {}])
def test_precision_settings_refuse_malformed_values(setting: str, bad: object) -> None:
    payload = local_payload()
    payload[setting] = bad
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(payload)


def test_cpu_precision_remains_explicit_float32(tmp_path: Path) -> None:
    config = backend_config(
        tmp_path,
        device="cpu",
        gpu_id=None,
        enable_model_cpu_offload=False,
        dtype="float32",
    )
    assert config.dtype == "float32"
    with pytest.raises(ValueError, match="requires float32"):
        replace(config, dtype="bfloat16")
    payload = yaml.safe_load(
        (ROOT / "configs/services/sam3.example.yaml").read_text(encoding="utf-8")
    )["segmentation"]
    # B3: the device is ``resources.device``; the CPU block carries no lease.
    payload.update(gpu_resource_overrides(ram=4 << 30, cpu_threads=1), dtype="float32")
    SegmentationSettings.model_validate(payload)
    with pytest.raises(ValueError, match="CPU"):
        SegmentationSettings.model_validate(payload | {"dtype": "bfloat16"})


def fixture_snapshot(root: Path, variant: str) -> tuple[ArtifactManifest, Path]:
    """Tiny, explicit identity fixture; bytes are not model weights."""
    base = editor_artifacts._SDXL_DIFFUSERS_FP16_FILES
    directory = root / "models/sdxl"
    files = []
    for role, old_name in sorted(base, key=lambda item: item[1]):
        name = old_name if variant == "fp16" else old_name.replace(".fp16.", ".")
        if name.endswith(".safetensors"):
            import struct

            dtype = "F16" if variant == "fp16" else "F32"
            width = 2 if dtype == "F16" else 4
            header = json.dumps(
                {"test_weight": {"dtype": dtype, "shape": [1], "data_offsets": [0, width]}}
            ).encode()
            data = struct.pack("<Q", len(header)) + header + bytes(width)
        else:
            data = ("test-only:" + name).encode()
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        files.append(ArtifactFile(role, name, hashlib.sha256(data).hexdigest(), len(data)))
    manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=editor_artifacts.SDXL_INPAINT_REPOSITORY,
        revision=editor_artifacts.SDXL_INPAINT_REVISION,
        destination="models/sdxl",
        files=tuple(files),
        weights_variant=variant,
    )
    manifest_path = root / "configs/manifest.json"
    manifest_path.parent.mkdir()
    manifest_path.write_text(json.dumps(manifest.as_dict()), encoding="utf-8")
    (directory / ".artifact-manifest.json").write_text(
        json.dumps(manifest.as_dict()), encoding="utf-8"
    )
    return manifest, directory


@pytest.mark.parametrize("variant", ["fp16", "none"])
def test_sdxl_exact_manifest_variant_and_disk_closure(tmp_path: Path, variant: str) -> None:
    manifest, directory = fixture_snapshot(tmp_path, variant)
    assert (
        editor_artifacts.verify_sdxl_inpaint_snapshot(
            ProjectPaths(tmp_path),
            snapshot_path=directory,
            weights_variant=variant,
            manifest_path="configs/manifest.json",
            manifest_sha256=manifest.sha256,
        )
        == directory
    )
    with pytest.raises(editor_artifacts.SdxlArtifactError):
        editor_artifacts.verify_sdxl_inpaint_snapshot(
            ProjectPaths(tmp_path),
            snapshot_path=directory,
            weights_variant="none" if variant == "fp16" else "fp16",
            manifest_path="configs/manifest.json",
            manifest_sha256=manifest.sha256,
        )


@pytest.mark.parametrize("failure", ["case", "hash", "extra", "missing", "pin"])
def test_sdxl_variant_never_falls_back(tmp_path: Path, failure: str) -> None:
    manifest, directory = fixture_snapshot(tmp_path, "fp16")
    target = directory / "unet/diffusion_pytorch_model.fp16.safetensors"
    digest = manifest.sha256
    if failure == "case":
        target.rename(target.with_name("diffusion_pytorch_model.FP16.safetensors"))
    elif failure == "hash":
        target.write_bytes(b"test-only-tamper")
    elif failure == "extra":
        target.with_name("diffusion_pytorch_model.safetensors").write_bytes(b"test-only-extra")
    elif failure == "missing":
        target.unlink()
    else:
        digest = "0" * 64
    with pytest.raises(editor_artifacts.SdxlArtifactError):
        editor_artifacts.verify_sdxl_inpaint_snapshot(
            ProjectPaths(tmp_path),
            snapshot_path=directory,
            weights_variant="fp16",
            manifest_path="configs/manifest.json",
            manifest_sha256=digest,
        )


@pytest.mark.parametrize("variant", ["fp16", "none"])
@pytest.mark.parametrize("dtype", ["float16", "bfloat16", "float32"])
def test_strict_sdxl_loader_separates_dtype_variant_and_applies_flags(
    tmp_path: Path,
    variant: str,
    dtype: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with configured_cudnn(torch, True):
        from contextlib import nullcontext

        monkeypatch.setattr(torch.cuda, "device", lambda _device: nullcontext())
        monkeypatch.setattr(
            torch.cuda, "is_bf16_supported", lambda *, including_emulation: not including_emulation
        )
        # The B3 allocator cap queries and sets the real CUDA allocator; a CPU-only Torch
        # raises there and a GPU host would get a real cap. Labelled double, no device touched.
        fractions: list[tuple[float, int]] = []
        allocator = cuda_allocator_double(fractions)
        for name in (
            "memory_allocated",
            "get_device_properties",
            "set_per_process_memory_fraction",
        ):
            monkeypatch.setattr(torch.cuda, name, getattr(allocator, name))
        manifest, directory = fixture_snapshot(tmp_path, variant)
        pipeline = SimpleNamespace(
            vae=SimpleNamespace(),
            to=lambda _device: None,
        )

        def loader(
            path: Path,
            *,
            variant: str | None,
            torch_dtype: Any,
            local_files_only: bool,
            use_safetensors: bool,
        ) -> Any:
            assert path == directory
            assert torch_dtype is getattr(torch, dtype)
            assert variant == (None if manifest.weights_variant == "none" else "fp16")
            assert local_files_only is True and use_safetensors is True
            assert read_tf32(torch) == (True, True)
            return pipeline

        config = backend_config(
            tmp_path,
            snapshot_path=directory,
            dtype=dtype,
            weights_variant=variant,
            artifact_manifest_path="configs/manifest.json",
            artifact_manifest_sha256=manifest.sha256,
            allow_tf32=True,
            enable_model_cpu_offload=False,
            enable_vae_tiling=False,
            enable_vae_slicing=False,
        )
        before = read_tf32(torch)
        backend = SdxlDiffusersBackend(config, pipeline_loader=loader, torch_loader=lambda: torch)
        backend.load()
        assert read_tf32(torch) == before
        # backend_config gives a CUDA config the 7 GiB budget and no reserve on an 8 GiB double.
        assert fractions == [((7 << 30) / (8 << 30), 0)]
        backend._torch = None  # This CPU loader double owns no CUDA allocation.
        backend.unload()


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("failure", [False, True])
def test_tf32_applies_both_flags_and_restores_on_every_exit(enabled: bool, failure: bool) -> None:
    with configured_cudnn(torch, enabled):
        before = read_tf32(torch)
        try:
            with torch_tf32_scope(torch, enabled) as evidence:
                assert read_tf32(torch) == (enabled, enabled)
                assert evidence == configured_tf32(enabled)
                if failure:
                    raise KeyboardInterrupt("test-only cancellation")
        except KeyboardInterrupt:
            assert failure
        assert read_tf32(torch) == before


def test_tf32_concurrent_same_policy_overlaps_conflicting_policy_refuses() -> None:
    with configured_cudnn(torch, False):
        before = read_tf32(torch)
        entered = threading.Event()
        leave = threading.Event()

        def operation() -> None:
            with torch_tf32_scope(torch, False):
                entered.set()
                assert leave.wait(30)

        worker = threading.Thread(target=operation)
        worker.start()
        try:
            assert entered.wait(30)
            with torch_tf32_scope(torch, False):
                assert read_tf32(torch) == (False, False)
            with (
                pytest.raises(RuntimeError, match="same TF32 policy"),
                torch_tf32_scope(torch, True),
            ):
                pytest.fail("conflicting policy was admitted")
        finally:
            leave.set()
            worker.join(30)
        assert not worker.is_alive()
        assert read_tf32(torch) == before


def test_tf32_readback_failure_restores_partial_application() -> None:
    class IgnoredSetter:
        allow_tf32 = False

        @property
        def fp32_precision(self) -> str:
            return "none"

        @fp32_precision.setter
        def fp32_precision(self, value: str) -> None:
            pass  # Labelled fault injection: backend ignores requested setting.

    fake = SimpleNamespace(backends=precision_backends(True))
    fake.backends.cuda.matmul = IgnoredSetter()
    with pytest.raises(RuntimeError, match="did not apply"), torch_tf32_scope(fake, True):
        pytest.fail("ignored policy was admitted")
    assert read_tf32(fake) == (False, True)


@pytest.mark.parametrize("enabled", [False, True])
def test_child_process_applies_and_reports_verified_tf32(enabled: bool) -> None:
    code = (
        "import json,pathlib,image_correction,torch;"
        "from image_correction.resources import read_tf32,torch_tf32_scope;"
        "assert pathlib.Path(image_correction.__file__).resolve().parent=="
        f"pathlib.Path({str(ROOT / 'src/image_correction')!r});"
        "from image_correction.resources import initialize_owned_torch_precision;"
        f"initialize_owned_torch_precision(({enabled!r},),'cli',torch=torch);"
        "baseline=read_tf32(torch);"
        f"scope=torch_tf32_scope(torch,{enabled!r});"
        "evidence=scope.__enter__();"
        "print(json.dumps({'tf32':evidence,'active':read_tf32(torch)}));"
        "scope.__exit__(None,None,None);"
        "assert read_tf32(torch)==baseline"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-s", "-X", "faulthandler", "-c", code],
        cwd=ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    observed = json.loads(result.stdout)
    assert observed["active"] == [enabled, enabled]
    assert observed["tf32"]["requested_allow_tf32"] is enabled


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_safetensors_proof_float32_scales_and_keeps_stored_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    selection = _package(tmp_path, backend, "complete_diffusers_snapshot", monkeypatch)
    bf = editor_safetensors.preflight_safetensors_package(tmp_path, selection, backend, "bfloat16")
    fp = editor_safetensors.preflight_safetensors_package(tmp_path, selection, backend, "float32")
    assert fp.materialized_weight_bytes == bf.materialized_weight_bytes * 2
    assert fp.descriptor.identity.compute_dtype is Quantization.FLOAT32
    assert fp.descriptor.identity.quantization_profile == "bfloat16"
    assert fp.descriptor.artifacts[0].quantization is Quantization.BFLOAT16


def test_embedding_run_digest_binds_tf32_and_gemma_refusal_stays() -> None:
    base = qwen3_prompt_identity(
        allow_tf32=False,
        instruction="Retrieve applicable evidence.",
        dtype="float32",
        max_length_tokens=512,
        dimensions=1024,
    ).as_dict()
    identity = EmbeddingRunIdentity.model_validate(base)
    enabled = EmbeddingRunIdentity.model_validate({**base, "allow_tf32": True})
    assert identity.sha256() != enabled.sha256()
    for dtype in ("bfloat16", "float32"):
        payload = yaml.safe_load(
            (ROOT / "configs/services/embedding.example.yaml").read_text(encoding="utf-8")
        )
        value = payload["embedding"]["engine"]
        value.update(dtype=dtype, allow_tf32=True)
        assert KnowledgeEmbeddingSettings.model_validate(value).dtype == dtype
    gemma = yaml.safe_load(
        (ROOT / "configs/services/embedding-gemma2.example.yaml").read_text(encoding="utf-8")
    )
    gemma["embedding"]["engine"]["dtype"] = "float16"
    with pytest.raises(ValidationError, match="float16"):
        KnowledgeEmbeddingSettings.model_validate(gemma["embedding"]["engine"])


def test_execution_precision_refuses_unverified_flags_and_records_cast() -> None:
    value = TorchExecutionPrecision(
        compute_dtype="bfloat16",
        weights_variant="fp16",
        weight_quantization="none",
        weights_cast=True,
        stored_dtypes=("float16",),
        tf32={
            "requested_allow_tf32": False,
            "cuda_matmul_allow_tf32": False,
            "cudnn_allow_tf32": False,
            "cuda_matmul_fp32_tf32": False,
            "cpu_mkldnn_untouched": True,
        },
    )
    assert value.model_dump()["weights_cast"] is True
    with pytest.raises(ValidationError, match="differs"):
        TorchExecutionPrecision.model_validate(
            {
                **value.model_dump(),
                "tf32": {
                    "requested_allow_tf32": False,
                    "cuda_matmul_allow_tf32": False,
                    "cudnn_allow_tf32": True,
                    "cuda_matmul_fp32_tf32": True,
                    "cpu_mkldnn_untouched": True,
                },
            }
        )
    with pytest.raises(ValidationError, match="requires"):
        TorchExecutionPrecision.model_validate({**value.model_dump(), "tf32": {}})


def test_installed_pipeline_keeps_documented_vae_alignment_and_upcast() -> None:
    """Static source evidence only: no VAE computation or quality claim."""
    import importlib.metadata

    distribution = importlib.metadata.distribution("diffusers")
    sdxl = Path(
        distribution.locate_file(
            "diffusers/pipelines/stable_diffusion_xl/pipeline_stable_diffusion_xl_inpaint.py"
        )
    ).read_text(encoding="utf-8")
    qwen = Path(
        distribution.locate_file("diffusers/pipelines/qwenimage21/pipeline_qwenimage21.py")
    ).read_text(encoding="utf-8")
    ast.parse(sdxl)
    ast.parse(qwen)
    assert "self.vae.dtype == torch.float16 and self.vae.config.force_upcast" in sdxl
    assert "self.upcast_vae()" in sdxl
    assert "latents = latents.to(self.vae.dtype)" in qwen


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_float32_budget_refuses_before_pipeline_loader(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    selection = _package(tmp_path, backend, "complete_diffusers_snapshot", monkeypatch)
    bf = editor_safetensors.preflight_safetensors_package(tmp_path, selection, backend, "bfloat16")
    # The same budget fits BF16 exactly and must refuse F32 before loader import.
    config = SimpleNamespace(
        project_root=tmp_path,
        safetensors_package_json=selection.model_dump_json(),
        dtype="float32",
        device="cuda",
        allow_tf32=False,
        ram_budget_bytes=bf.materialized_weight_bytes,
        vram_budget_bytes=63 << 30,
        vram_reserve_bytes=1 << 30,
    )
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
    with pytest.raises(editor_safetensors.EditorModelPackageError) as refusal:
        editor_safetensors.load_safetensors_pipeline(config, backend)
    assert refusal.value.code == "resource_budget_exceeded"


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_float32_streaming_budget_counts_expanded_tensors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    backend: str,
) -> None:
    from image_correction import qwen21_artifacts
    from image_correction.qwen21_artifacts import TensorHeader

    # Labelled metadata doubles: each component has 2 elements, irrespective of stored format.
    monkeypatch.setattr(
        qwen21_artifacts, "read_gguf_header", lambda _: {"weight": TensorHeader((2,), "Q4_K")}
    )
    monkeypatch.setattr(
        editor_safetensors, "_headers", lambda _: {"weight": TensorHeader((2,), "BF16")}
    )
    snapshot = tmp_path / "models"
    snapshot.mkdir()
    (snapshot / "test-only.safetensors").write_bytes(b"test-only")
    config = SimpleNamespace(
        dtype="float32",
        # CUDA keeps the joint RAM/VRAM bound; CPU cases are in test_r3_stage_fix.py.
        device="cuda",
        component_snapshot_path=snapshot,
        transformer_gguf_path=tmp_path / "t",
        text_encoder_gguf_path=tmp_path / "te",
        text_encoder_path=tmp_path / "te",
        vae_path=tmp_path / "v",
        ram_budget_bytes=24,
        vram_budget_bytes=24,
        vram_reserve_bytes=1 << 30,
    )
    editor_safetensors.admit_float32_streaming(config, backend)
    config.ram_budget_bytes = 23
    with pytest.raises(editor_safetensors.EditorModelPackageError) as refusal:
        editor_safetensors.admit_float32_streaming(config, backend)
    assert refusal.value.code == "resource_budget_exceeded"


def test_precision_config_changes_stale_backend_qualification(tmp_path: Path) -> None:
    from image_correction.editor_smoke import _config_sha256

    base = backend_config(tmp_path)
    original = _config_sha256(base)
    for changed in (
        replace(base, dtype="bfloat16"),
        replace(base, allow_tf32=True),
        replace(base, weights_variant="none"),
        replace(base, artifact_manifest_sha256="a" * 64),
    ):
        assert _config_sha256(changed) != original


def test_sdxl_candidate_records_observed_flags_and_cast(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with configured_cudnn(torch, True):
        from PIL import Image

        from image_correction.local_editor import EditorWorkItem
        from tests.unit.test_local_editor import make_request

        monkeypatch.setenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "1")
        monkeypatch.delenv("NVIDIA_TF32_OVERRIDE", raising=False)

        manifest, directory = fixture_snapshot(tmp_path, "fp16")
        config = backend_config(
            tmp_path,
            snapshot_path=directory,
            device="cpu",
            gpu_id=None,
            dtype="float32",
            weights_variant="fp16",
            artifact_manifest_path="configs/manifest.json",
            artifact_manifest_sha256=manifest.sha256,
            allow_tf32=True,
            enable_model_cpu_offload=False,
            enable_vae_tiling=False,
            enable_vae_slicing=False,
        )

        class Pipeline:
            vae = SimpleNamespace()

            def to(self, device: str) -> None:
                assert device == "cpu"

            def __call__(self, **kwargs: Any) -> Any:
                assert read_tf32(torch) == (True, True)
                return SimpleNamespace(
                    images=[
                        Image.new("RGB", (kwargs["width"], kwargs["height"]))
                        for _ in kwargs["prompt"]
                    ]
                )

        backend = SdxlDiffusersBackend(
            config, pipeline_loader=lambda _path, **_kwargs: Pipeline(), torch_loader=lambda: torch
        )
        before = read_tf32(torch)
        try:
            result = backend.edit_batch((EditorWorkItem(make_request()),))[0]
            assert result.provenance is not None
            precision = result.provenance.execution_precision
            assert precision is not None
            assert precision.compute_dtype == "float32"
            assert precision.weights_variant == "fp16" and precision.weights_cast
            assert precision.tf32["cudnn_allow_tf32"] is True
            assert precision.tf32_environment == {
                "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": "1",
                "NVIDIA_TF32_OVERRIDE": None,
            }
            assert read_tf32(torch) == before
        finally:
            backend._torch = None
            backend.unload()


def test_worker_launch_serializes_explicit_precision(tmp_path: Path) -> None:
    from dataclasses import asdict

    config = backend_config(tmp_path, dtype="bfloat16", allow_tf32=True, weights_variant="none")
    encoded = json.loads(json.dumps(asdict(config), default=str))
    assert encoded["allow_tf32"] is True
    assert encoded["dtype"] == "bfloat16" and encoded["weights_variant"] == "none"
    from image_correction.sam3_adapter import Sam3AdapterConfig

    sam = Sam3AdapterConfig(
        snapshot_path=tmp_path,
        device="cpu",
        dtype="float32",
        attention_backend="sdpa",
        allow_tf32=True,
        instance_threshold=0.5,
        mask_threshold=0.5,
        max_response_bytes=128 * 1024 * 1024,
        ram_budget_bytes=4 << 30,
    )
    assert json.loads(json.dumps(asdict(sam), default=str))["allow_tf32"] is True


@pytest.mark.parametrize("setting", ["allow_tf32"])
@pytest.mark.parametrize("bad", ["true", 1, None])
def test_sam_and_embedding_tf32_strict_refusal(setting: str, bad: object) -> None:
    for file, section, model in (
        ("sam3.example.yaml", "segmentation", SegmentationSettings),
        ("embedding.example.yaml", "embedding", KnowledgeEmbeddingSettings),
    ):
        payload = yaml.safe_load((ROOT / "configs/services" / file).read_text(encoding="utf-8"))[
            section
        ]
        if section == "embedding":
            payload = payload["engine"]
        payload[setting] = bad
        with pytest.raises(ValidationError):
            model.model_validate(payload)


def test_sam_tf32_nondefault_override_reaches_adapter() -> None:
    from image_correction.sam3_adapter import sam3_adapter_config_from_settings

    payload = yaml.safe_load(
        (ROOT / "configs/services/sam3.example.yaml").read_text(encoding="utf-8")
    )["segmentation"]
    payload["allow_tf32"] = True
    settings_value = SegmentationSettings.model_validate(payload)
    resolved = SimpleNamespace(
        paths=ProjectPaths(ROOT),
        settings=SimpleNamespace(segmentation=settings_value),
        component_paths={"segmentation_snapshot": ROOT / "models/sam3"},
    )
    config = sam3_adapter_config_from_settings(resolved, worker_index=0)
    assert config.allow_tf32 is True


def test_embedding_identity_never_assumes_missing_tf32_is_false() -> None:
    value = qwen3_prompt_identity(
        allow_tf32=False,
        instruction="Retrieve evidence.",
        dtype="bfloat16",
        max_length_tokens=512,
        dimensions=1024,
    ).as_dict()
    value.pop("allow_tf32")
    with pytest.raises(ValidationError, match="allow_tf32"):
        EmbeddingRunIdentity.model_validate(value)


def test_images_edit_discloses_observed_precision_in_response() -> None:
    from image_correction.images_edit_endpoint import images_edit_response
    from tests.unit.test_local_editor import completed_result, make_request

    request = make_request()
    result = completed_result(request)
    assert result.provenance is not None
    precision = TorchExecutionPrecision(
        compute_dtype="bfloat16",
        weights_variant="fp16",
        weight_quantization="none",
        weights_cast=True,
        stored_dtypes=("float16",),
        tf32={
            "requested_allow_tf32": False,
            "cuda_matmul_allow_tf32": False,
            "cudnn_allow_tf32": False,
            "cuda_matmul_fp32_tf32": False,
            "cpu_mkldnn_untouched": True,
        },
    )
    result = result.model_copy(
        update={
            "provenance": result.provenance.model_copy(update={"execution_precision": precision})
        }
    )
    body = images_edit_response(result, request, max_output_bytes=1_000_000)
    assert body["x_torch_execution_precision"] == precision.model_dump(mode="json")


def test_weellm_hardware_dtype_substitution_is_refused_before_loading() -> None:
    from contextlib import contextmanager

    from image_correction.resources import exact_weellm_dtype

    requested = object()
    events: list[str] = []

    @contextmanager
    def selected_device(device: str) -> Any:
        assert device == "cuda:3"
        events.append("enter")
        try:
            yield
        finally:
            events.append("exit")

    fake = SimpleNamespace(bfloat16=object(), cuda=SimpleNamespace(device=selected_device))
    unchanged = SimpleNamespace(_resolve_dtype=lambda _device, dtype: dtype)
    assert exact_weellm_dtype(unchanged, "cuda:3", requested, fake) is requested
    changed = SimpleNamespace(_resolve_dtype=lambda _device, _dtype: object())
    with pytest.raises(RuntimeError, match="substitution is refused"):
        exact_weellm_dtype(changed, "cuda:3", requested, fake)
    assert events == ["enter", "exit", "enter", "exit"]
    with pytest.raises(RuntimeError, match="unavailable"):
        exact_weellm_dtype(SimpleNamespace(), "cuda:3", requested, fake)
