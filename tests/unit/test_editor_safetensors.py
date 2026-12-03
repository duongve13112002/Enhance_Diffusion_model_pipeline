"""Synthetic safetensors layouts; no downloaded checkpoints or inference."""

from __future__ import annotations

import hashlib
import itertools
import json
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from safetensors.numpy import save_file

import image_correction.editor_safetensors as loaders
from image_correction.config import (
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
    QWEN21_REPOSITORY,
    QWEN21_REVISION,
    LocalEditorSettings,
    SafetensorsEditorPackageSettings,
)
from image_correction.editor_model_packages import EditorModelPackageError, QualificationStatus
from image_correction.model_artifacts import (
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
)
from tests.support.precision import precision_backends


@pytest.fixture(autouse=True)
def _offline_loader_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the loader's offline requirement hermetic instead of inherited from the shell."""
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _save(path: Path, values: dict[str, tuple[int, ...]]) -> None:
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    save_file(
        {name: np.zeros(shape, dtype=np.float32) for name, shape in values.items()}, str(path)
    )


def _manifest(root: Path, snapshot: Path, flux: bool) -> ArtifactManifest:
    entries = []
    for path in sorted(snapshot.rglob("*")):
        if path.is_file() and path.name != ".artifact-manifest.json":
            entries.append(
                ArtifactFile(
                    filename=path.relative_to(snapshot).as_posix(),
                    role=ArtifactRole.MODEL
                    if path.suffix == ".safetensors"
                    else ArtifactRole.MODEL_CONFIG,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    size_bytes=path.stat().st_size,
                )
            )
    manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=FLUX2_KLEIN_REPOSITORY if flux else QWEN21_REPOSITORY,
        revision=FLUX2_KLEIN_REVISION if flux else QWEN21_REVISION,
        destination=snapshot.relative_to(root).as_posix(),
        files=tuple(entries),
    )
    _write_json(root / "configs/package.json", manifest.as_dict())
    _write_json(snapshot / ".artifact-manifest.json", manifest.as_dict())
    return manifest


def _package(
    root: Path, backend: str, layout: str, monkeypatch: pytest.MonkeyPatch
) -> SafetensorsEditorPackageSettings:
    flux = backend == "flux2_klein_native_mask"
    snapshot = root / "models/selected"
    classes = loaders._CLASSES[backend]
    index = {
        "_class_name": classes[0],
        "transformer": ["diffusers", classes[1]],
        "vae": ["diffusers", classes[2]],
        "text_encoder": ["transformers", classes[3]],
        "scheduler": ["diffusers", "FlowMatchEulerDiscreteScheduler"],
    }
    index["tokenizer" if flux else "processor"] = [
        "transformers",
        "Qwen2TokenizerFast" if flux else "Qwen3VLProcessor",
    ]
    _write_json(snapshot / "model_index.json", index)
    for name in ("transformer", "vae", "text_encoder"):
        _write_json(
            snapshot / name / "config.json",
            {"_class_name": classes[1 if name == "transformer" else 2]},
        )
    _write_json(
        snapshot / "scheduler/scheduler_config.json",
        {"_class_name": "FlowMatchEulerDiscreteScheduler"},
    )
    tokenizer = "tokenizer" if flux else "processor"
    _write_json(snapshot / tokenizer / "tokenizer_config.json", {})
    _write_json(snapshot / tokenizer / "tokenizer.json", {})
    if not flux:
        _write_json(snapshot / "processor/preprocessor_config.json", {})
    expected = {
        "transformer": {
            "x_embedder.weight" if flux else "img_in.weight": (2, 2),
            "context_embedder.weight" if flux else "txt_in.weight": (2, 2),
        },
        "vae": {"weight": (2, 2)},
        "text_encoder": {"weight": (2, 2)},
    }
    monkeypatch.setattr(loaders, "_expected_shapes", lambda *_: expected)
    _save(snapshot / "text_encoder/model.safetensors", expected["text_encoder"])
    _save(snapshot / "vae/diffusion_pytorch_model.safetensors", expected["vae"])
    single = layout == "architecture_components"
    transformer = (
        snapshot / "selected-transformer.safetensors"
        if single
        else snapshot / "transformer/diffusion_pytorch_model.safetensors"
    )
    raw_key = "img_in.weight" if flux else "model.diffusion_model.img_in.weight"
    _save(
        transformer,
        {
            raw_key: (2, 2),
            "txt_in.weight" if flux else "model.diffusion_model.txt_in.weight": (2, 2),
        }
        if single and flux
        else expected["transformer"],
    )
    manifest = _manifest(root, snapshot, flux)
    return SafetensorsEditorPackageSettings(
        layout=layout,
        snapshot_path="models/selected",
        transformer_path=transformer.relative_to(root).as_posix() if single else None,
        manifest_path="configs/package.json",
        manifest_sha256=manifest.sha256,
        source_key_convention="bfl_flux2" if single and flux else "diffusers",
    )


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
@pytest.mark.parametrize(
    "failure,code",
    [
        (None, None),
        ("companion", "missing_companion"),
        ("convention", "key_contract_mismatch"),
        ("shape", "key_shape_mismatch"),
        ("missing", "missing_key"),
        ("extra", "extra_key"),
        ("extension", "layout_format_unsupported"),
        ("bytes", "layout_format_unsupported"),
        ("digest", "artifact_identity_mismatch"),
    ],
)
def test_layout_preflight_matrix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    layout: str,
    failure: str | None,
    code: str | None,
) -> None:
    selection = _package(tmp_path, backend, layout, monkeypatch)
    snapshot = tmp_path / selection.snapshot_path
    transformer = (
        tmp_path / selection.transformer_path
        if selection.transformer_path
        else snapshot / "transformer/diffusion_pytorch_model.safetensors"
    )
    raw = loaders._headers(transformer)
    tensors = {name: header.shape for name, header in raw.items()}
    if failure == "companion":
        (snapshot / "vae/config.json").unlink()
    elif failure == "convention":
        if layout == "complete_diffusers_snapshot":
            _save(
                transformer,
                {
                    "double_blocks.0.img_attn.qkv.weight"
                    if backend.startswith("flux")
                    else "model.diffusion_model.img_in.weight": (6, 2)
                },
            )
        else:
            _save(
                transformer,
                {
                    "x_embedder.weight"
                    if backend.startswith("flux")
                    else "model.diffusion_model.img_in.weight": (2, 2)
                },
            )
    elif failure == "shape":
        _save(transformer, dict.fromkeys(tensors, (3, 2)))
    elif failure == "missing":
        # An empty safetensors dictionary has valid bytes and lacks every required key.
        _save(transformer, dict(list(tensors.items())[1:]))
    elif failure == "extra":
        prefix = "final_layer.unknown" if backend.startswith("flux") else "unknown"
        _save(
            transformer,
            {
                **tensors,
                (prefix if layout == "architecture_components" else "unknown") + ".weight": (2, 2),
            },
        )
    elif failure == "extension":
        if selection.transformer_path:
            renamed = transformer.with_suffix(".gguf")
            transformer.rename(renamed)
            selection = selection.model_copy(
                update={"transformer_path": renamed.relative_to(tmp_path).as_posix()}
            )
        else:
            transformer.write_bytes(b"GGUF" + bytes(32))
    elif failure == "bytes":
        transformer.write_bytes(b"GGUF" + bytes(32))
    elif failure == "digest":
        selection = selection.model_copy(update={"manifest_sha256": "0" * 64})
    if code is not None:
        with pytest.raises(EditorModelPackageError) as error:
            loaders.preflight_safetensors_package(tmp_path, selection, backend, dtype="bfloat16")
        assert error.value.code == code
    else:
        proof = loaders.preflight_safetensors_package(
            tmp_path, selection, backend, dtype="bfloat16"
        )
        assert proof.descriptor.adapter.qualification == QualificationStatus.NOT_LIVE_QUALIFIED
        assert proof.descriptor.identity.variant.value in {
            "flux2_klein_4b_distilled",
            "qwen_image_2_1",
        }
        assert proof.materialized_weight_bytes == 32


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize(
    "filename_suffix",
    [
        filename_suffix
        for suffix in (".bin", ".pt", ".pth", ".ckpt", ".onnx", ".msgpack", ".gguf")
        for filename_suffix in (suffix, suffix.upper())
    ],
)
def test_package_preflight_refuses_an_unrecognized_manifest_member(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, backend: str, filename_suffix: str
) -> None:
    selection = _package(project_tmp, backend, "complete_diffusers_snapshot", monkeypatch)
    snapshot = project_tmp / selection.snapshot_path
    (snapshot / f"transformer/extra{filename_suffix}").write_bytes(b"fixture")
    manifest = _manifest(project_tmp, snapshot, backend == "flux2_klein_native_mask")
    selected = selection.model_copy(update={"manifest_sha256": manifest.sha256})
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(project_tmp, selected, backend, dtype="bfloat16")
    assert error.value.code == "extra_artifact"


def test_safetensors_header_uses_casefolded_suffix(project_tmp: Path) -> None:
    path = project_tmp / "tensor.SAFETENSORS"
    _save(path, {"weight": (2, 2)})
    assert loaders._headers(path)["weight"].shape == (2, 2)


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
def test_loader_consumes_selected_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, layout: str
) -> None:
    import torch

    selection = _package(tmp_path, backend, layout, monkeypatch)
    # Labelled native-support double: this test must never query a host GPU.
    monkeypatch.setattr(torch.cuda, "device", lambda _device: nullcontext())
    monkeypatch.setattr(
        torch.cuda, "is_bf16_supported", lambda *, including_emulation: not including_emulation
    )
    calls = []
    component = object()
    original_head = object()
    heads_at_move = []

    def move(device: str) -> None:
        # Labelled double: records which lm_head the device transfer would have moved.
        calls.append(("to", device))
        heads_at_move.append(pipeline.text_encoder.lm_head)

    pipeline = SimpleNamespace(
        to=move,
        text_encoder=SimpleNamespace(lm_head=original_head),
        vae=SimpleNamespace(
            enable_tiling=lambda: calls.append(("tiling", True)),
            disable_slicing=lambda: calls.append(("slicing", False)),
        ),
    )

    def single_file(path: str, **kwargs: object) -> object:
        calls.append(("single", path, kwargs))
        return component

    def pretrained(path: str, **kwargs: object) -> object:
        calls.append(("pipeline", path, kwargs))
        return pipeline

    names = loaders._CLASSES[backend]
    fake = SimpleNamespace(
        **{
            names[0]: SimpleNamespace(from_pretrained=pretrained),
            names[1]: SimpleNamespace(from_single_file=single_file),
        }
    )
    original = loaders.importlib.import_module

    def convert_tiny_headers(checkpoint):
        # Labelled converter double for these two synthetic keys; no runtime import/GPU.
        names = {"img_in.weight": "x_embedder.weight", "txt_in.weight": "context_embedder.weight"}
        assert set(checkpoint) <= names.keys()
        return {names[key]: value for key, value in checkpoint.items()}

    converters = SimpleNamespace(
        convert_flux2_transformer_checkpoint_to_diffusers=convert_tiny_headers
    )

    def import_double(name):
        if name == "diffusers":
            return fake
        if name == "diffusers.loaders.single_file_utils":
            return converters
        return original(name)

    monkeypatch.setattr(
        loaders,
        "importlib",
        SimpleNamespace(import_module=import_double),
    )
    monkeypatch.setattr(loaders, "verify_pinned_diffusers", lambda _: None)
    config = SimpleNamespace(
        project_root=tmp_path,
        safetensors_package_json=selection.model_dump_json(),
        ram_budget_bytes=16 << 30,
        vram_budget_bytes=5 << 30,
        vram_reserve_bytes=1 << 30,
        gpu_id=3,
        device="cuda",
        dtype="bfloat16",
        allow_tf32=False,
        enable_vae_tiling=True,
        enable_vae_slicing=False,
    )
    assert loaders.load_safetensors_pipeline(config, backend)[0] is pipeline
    pipeline_call = next(call for call in calls if call[0] == "pipeline")
    assert pipeline_call[1] == str(tmp_path / selection.snapshot_path)
    assert pipeline_call[2]["local_files_only"] is True
    if backend == "flux2_klein_native_mask":
        assert pipeline_call[2]["is_distilled"] is True
    else:
        assert "is_distilled" not in pipeline_call[2]
    assert ("to", "cuda:3") in calls
    assert len(heads_at_move) == 1
    if backend == "qwen_image_2_1":
        import torch

        assert pipeline.text_encoder.lm_head(torch.zeros(1, 2, 4)).shape == (1, 2, 0)
        # The head is discarded before the device transfer, so it is never moved.
        assert heads_at_move[0] is not original_head
        assert heads_at_move[0] is pipeline.text_encoder.lm_head
    else:
        assert heads_at_move[0] is original_head
    if selection.transformer_path:
        single = next(call for call in calls if call[0] == "single")
        assert single[1] == str(tmp_path / selection.transformer_path)
        assert single[2]["config"] == str(tmp_path / selection.snapshot_path)
        assert single[2]["subfolder"] == "transformer"
        assert pipeline_call[2]["transformer"] is component
    else:
        assert not any(call[0] == "single" for call in calls)


@pytest.mark.parametrize(
    "field,value",
    [
        ("snapshot_path", "../models/foo"),
        ("transformer_path", "outside.safetensors"),
        ("manifest_path", "models/manifest.json"),
        ("manifest_sha256", "bad"),
        ("layout", "unknown"),
        ("source_key_convention", "comfyui"),
    ],
)
def test_package_configuration_refuses_invalid(field: str, value: object) -> None:
    raw = {
        "layout": "complete_diffusers_snapshot",
        "snapshot_path": "models/nondefault",
        "transformer_path": None,
        "manifest_path": "configs/nondefault.json",
        "manifest_sha256": "1" * 64,
        "source_key_convention": "diffusers",
    }
    raw[field] = value
    with pytest.raises(ValueError):
        SafetensorsEditorPackageSettings.model_validate(raw)


def test_package_configuration_requires_every_field() -> None:
    with pytest.raises(ValueError, match="declare every"):
        SafetensorsEditorPackageSettings.model_validate({"layout": "complete_diffusers_snapshot"})


def _local_settings(project_root: Path, backend: str, layout: str) -> None:
    import yaml

    raw = yaml.safe_load(
        (project_root / "configs/flux2-klein-native-mask.example.yaml").read_text(encoding="utf-8")
    )["editor"]["local"]
    if backend == "qwen_image_2_1":
        # The shipped capacity-one example has the complete Qwen listener settings.
        raw = yaml.safe_load(
            (project_root / "configs/qwen-image-2-1.example.yaml").read_text(encoding="utf-8")
        )["editor"]["local"]
    for name in (
        "artifact_repository",
        "artifact_revision",
        "artifact_manifest_path",
        "model_snapshot_path",
        "transformer_artifact_repository",
        "transformer_artifact_revision",
        "transformer_artifact_manifest_path",
        "transformer_gguf_path",
        "text_encoder_artifact_repository",
        "text_encoder_artifact_revision",
        "text_encoder_artifact_manifest_path",
        "text_encoder_gguf_path",
    ):
        raw[name] = None
    flux = backend.startswith("flux")
    raw["backend"] = backend
    raw["safetensors_package"] = {
        "layout": layout,
        "snapshot_path": "models/nondefault-package",
        "transformer_path": "models/nondefault-package/custom.safetensors"
        if layout == "architecture_components"
        else None,
        "manifest_path": "configs/artifacts/nondefault.json",
        "manifest_sha256": "1" * 64,
        "source_key_convention": "bfl_flux2"
        if layout == "architecture_components" and flux
        else "diffusers",
    }
    raw.update(
        model_package_id=loaders.package_model_id(
            backend, SafetensorsEditorPackageSettings.model_validate(raw["safetensors_package"])
        ),
        model_family="flux2" if flux else "qwen_image",
        model_variant="flux2_klein_4b_distilled" if flux else "qwen_image_2_1",
        model_task="native_mask_edit" if flux else "reference_edit",
        model_package_layout=layout,
        model_primary_format="safetensors",
        model_quantization_profile="bfloat16",
        model_source_key_convention=raw["safetensors_package"]["source_key_convention"],
        weellm_prefetch=False,
    )
    if not flux:
        for name in raw["qwen_image"]:
            if name not in {
                "condition_resolution",
                "condition_size_policy",
                "use_kv_cache",
                "max_prompt_tokens",
            }:
                raw["qwen_image"][name] = None
    result = LocalEditorSettings.model_validate(raw)
    return raw, result


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
def test_local_configuration_nondefault_selection(
    project_root: Path, backend: str, layout: str
) -> None:
    raw, result = _local_settings(project_root, backend, layout)
    assert result.safetensors_package.snapshot_path == "models/nondefault-package"
    raw["model_primary_format"] = "gguf"
    with pytest.raises(ValueError, match="legacy"):
        LocalEditorSettings.model_validate(raw)


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
def test_service_worker_wire_and_backend_loader(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    layout: str,
) -> None:
    import image_correction.editor_process as process
    import image_correction.editor_service as service
    import image_correction.flux2_editor as flux
    import image_correction.qwen21_editor as qwen
    from image_correction.paths import ProjectPaths

    selection = _package(tmp_path, backend, layout, monkeypatch)
    raw, _ = _local_settings(project_root, backend, layout)
    raw["safetensors_package"] = selection.model_dump()
    settings = LocalEditorSettings.model_validate(raw)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(tmp_path),
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )
    resources = SimpleNamespace(
        effective_device_vram_bytes=6 << 30, per_worker_host_ram_bytes=16 << 30
    )
    registry = service._registry_factory_from_settings(resolved, resource_envelope=resources)(0)
    adapter = registry.resolve(backend)
    assert adapter.config.backend.safetensors_package_json == selection.model_dump_json()
    monkeypatch.setattr(process, "project_editor_python", lambda _: Path(process.sys.executable))
    launch = json.loads(adapter._command(7)[-1])
    wire_backend = launch["backend"]
    assert wire_backend["safetensors_package_json"] == selection.model_dump_json()
    for name in (
        "project_root",
        "component_snapshot_path",
        "official_snapshot_path",
        "transformer_gguf_path",
        "text_encoder_gguf_path",
        "text_encoder_path",
        "vae_path",
    ):
        if name in wire_backend:
            wire_backend[name] = Path(wire_backend[name])
    rebuilt = type(adapter.config.backend)(**wire_backend)
    sentinel = (object(), object())
    monkeypatch.setattr(
        loaders,
        "load_safetensors_pipeline",
        lambda config, selected: sentinel if selected == backend and config == rebuilt else None,
    )
    load = (
        flux._load_pinned_weellm_pipeline
        if backend.startswith("flux")
        else qwen._load_pinned_qwen21_pipeline
    )
    assert load(rebuilt) == sentinel
    identity = adapter._admission._runtime_identity()
    assert identity == (
        loaders.SAFETENSORS_PROVIDER_ID,
        loaders.package_model_id(backend, selection),
        loaders.SAFETENSORS_RUNTIME_REVISION,
    )
    adapter.unload()


def test_materialized_budget_refuses_before_loader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = "flux2_klein_native_mask"
    selection = _package(tmp_path, backend, "complete_diffusers_snapshot", monkeypatch)
    config = SimpleNamespace(
        dtype="bfloat16",
        allow_tf32=False,
        project_root=tmp_path,
        safetensors_package_json=selection.model_dump_json(),
        ram_budget_bytes=1,
        device="cuda",
        vram_budget_bytes=5 << 30,
        vram_reserve_bytes=1 << 30,
    )
    with pytest.raises(EditorModelPackageError) as error:
        loaders.load_safetensors_pipeline(config, backend)
    assert error.value.code == "resource_budget_exceeded"


def test_sharded_component_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    directory = tmp_path / selection.snapshot_path / "transformer"
    (directory / "diffusion_pytorch_model.safetensors").unlink()
    _save(directory / "one.safetensors", {"x_embedder.weight": (2, 2)})
    _save(directory / "two.safetensors", {"context_embedder.weight": (2, 2)})
    index = directory / "diffusion_pytorch_model.safetensors.index.json"
    _write_json(
        index,
        {
            "weight_map": {
                "x_embedder.weight": "one.safetensors",
                "context_embedder.weight": "two.safetensors",
            }
        },
    )
    manifest = _manifest(tmp_path, directory.parent, True)
    selection = selection.model_copy(update={"manifest_sha256": manifest.sha256})
    assert loaders.preflight_safetensors_package(
        tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
    )
    _write_json(
        index,
        {
            "weight_map": {
                "x_embedder.weight": "two.safetensors",
                "context_embedder.weight": "one.safetensors",
            }
        },
    )
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
    assert error.value.code == "extra_key"


def test_remapping_rejects_duplicate_targets() -> None:
    from image_correction.qwen21_artifacts import TensorHeader

    raw = {
        "double_blocks.0.img_attn.norm.query_norm.scale": TensorHeader((2,), "F32"),
        "double_blocks.0.img_attn.norm.query_norm.weight": TensorHeader((2,), "F32"),
    }
    with pytest.raises(EditorModelPackageError) as error:
        loaders._remap(raw, "flux2_klein_native_mask", "bfl_flux2")
    assert error.value.code == "extra_key"


def test_original_qwen_fused_gate_coverage() -> None:
    from image_correction.qwen21_artifacts import TensorHeader

    raw = {
        "model.diffusion_model.transformer_blocks.0.img_mlp.gate_up.weight": TensorHeader(
            (4, 2), "F32"
        )
    }
    mapped = loaders._remap(raw, "qwen_image_2_1", "comfyui")
    assert mapped == {
        "transformer_blocks.0.img_mlp.gate_layer.weight": (2, 2),
        "transformer_blocks.0.img_mlp.proj.weight": (2, 2),
    }


def _tiny_component_configs(tmp_path: Path, backend: str, *, tied: bool = False) -> None:
    flux = backend.startswith("flux")
    tr = {
        "in_channels": 4,
        "out_channels": 4,
        "num_layers": 1,
        "num_attention_heads": 2,
        "attention_head_dim": 8,
        "axes_dims_rope": [2, 2, 2, 2] if flux else [2, 2, 4],
    }
    tr.update(
        num_single_layers=1, joint_attention_dim=8, timestep_guidance_channels=8
    ) if flux else tr.update(context_in_dim=8)
    _write_json(tmp_path / "transformer/config.json", tr)
    vae = (
        {
            "block_out_channels": [32],
            "down_block_types": ["DownEncoderBlock2D"],
            "up_block_types": ["UpDecoderBlock2D"],
            "layers_per_block": 1,
            "latent_channels": 4,
        }
        if flux
        else {
            "base_dim": 32,
            "decoder_base_dim": 32,
            "z_dim": 4,
            "dim_mult": [1, 1],
            "num_res_blocks": 1,
            "temperal_downsample": [False],
            "latents_mean": [0.0] * 4,
            "latents_std": [1.0] * 4,
        }
    )
    _write_json(tmp_path / "vae/config.json", vae)
    text = {
        "model_type": "qwen3",
        "tie_word_embeddings": tied,
        "hidden_size": 16,
        "intermediate_size": 32,
        "num_hidden_layers": 1,
        "num_attention_heads": 2,
        "num_key_value_heads": 2,
        "head_dim": 8,
        "vocab_size": 32,
    }
    if not flux:
        text = {
            "model_type": "qwen3_vl",
            "text_config": {**text, "model_type": "qwen3_vl_text"},
            "vision_config": {
                "depth": 1,
                "hidden_size": 16,
                "intermediate_size": 32,
                "num_heads": 2,
                "out_hidden_size": 16,
                "deepstack_visual_indexes": [0],
            },
        }
    _write_json(tmp_path / "text_encoder/config.json", text)


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_pinned_meta_component_classes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    monkeypatch.setattr(loaders, "_verify_companion_identity", lambda *_: None)
    _tiny_component_configs(tmp_path, backend)
    shapes = loaders._expected_shapes(tmp_path, backend, tmp_path)
    assert set(shapes) == {"transformer", "vae", "text_encoder"}
    assert len(shapes["transformer"]) > 10
    assert len(shapes["text_encoder"]) > 10
    assert len(shapes["vae"]) > 10


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_immutable_companion_identity_refusal(
    tmp_path: Path, project_root: Path, backend: str
) -> None:
    from shutil import copyfile

    path = (
        loaders.FLUX2_KLEIN_COMPONENT_MANIFEST_PATH
        if backend.startswith("flux")
        else loaders.QWEN21_METADATA_MANIFEST_PATH
    )
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    copyfile(project_root / path, target)
    snapshot = tmp_path / "models/synthetic"
    snapshot.mkdir(parents=True)
    manifest = loaders.load_artifact_manifest(loaders.ProjectPaths(tmp_path), path)
    for item in manifest.files:
        if not item.filename.endswith(".safetensors"):
            dest = snapshot / item.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"changed")
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, backend)
    assert error.value.code == "artifact_identity_mismatch"


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_direct_diffusers_single_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    selection = _package(tmp_path, backend, "architecture_components", monkeypatch)
    transformer = tmp_path / selection.transformer_path
    values = {
        "x_embedder.weight" if backend.startswith("flux") else "img_in.weight": (2, 2),
        "context_embedder.weight" if backend.startswith("flux") else "txt_in.weight": (2, 2),
    }
    _save(transformer, values)
    manifest = _manifest(tmp_path, transformer.parent, backend.startswith("flux"))
    selection = SafetensorsEditorPackageSettings.model_validate(
        {
            **selection.model_dump(),
            "source_key_convention": "diffusers",
            "manifest_sha256": manifest.sha256,
        }
    )
    assert (
        loaders.preflight_safetensors_package(
            tmp_path, selection, backend, dtype="bfloat16"
        ).descriptor.identity.source_key_convention.value
        == "diffusers"
    )


def test_snapshot_mislabelled_shard_extension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    directory = tmp_path / selection.snapshot_path / "transformer"
    old = directory / "diffusion_pytorch_model.safetensors"
    old.rename(directory / "weights.gguf")
    _write_json(
        directory / "diffusion_pytorch_model.safetensors.index.json",
        {
            "weight_map": {
                "x_embedder.weight": "weights.gguf",
                "context_embedder.weight": "weights.gguf",
            }
        },
    )
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
    assert error.value.code == "layout_format_unsupported"


def test_integer_counter_buffer_and_parameter_dtype(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import numpy as np

    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    directory = tmp_path / selection.snapshot_path
    vae = directory / "vae/diffusion_pytorch_model.safetensors"
    save_file(
        {
            "weight": np.zeros((2, 2), dtype=np.float32),
            "bn.num_batches_tracked": np.array(0, dtype=np.int64),
        },
        str(vae),
    )
    expected = {
        "transformer": {"x_embedder.weight": (2, 2), "context_embedder.weight": (2, 2)},
        "vae": {"weight": (2, 2), "bn.num_batches_tracked": ()},
        "text_encoder": {"weight": (2, 2)},
    }
    monkeypatch.setattr(loaders, "_expected_shapes", lambda *_: expected)
    manifest = _manifest(tmp_path, directory, True)
    selection = selection.model_copy(update={"manifest_sha256": manifest.sha256})
    assert (
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        ).materialized_weight_bytes
        == 40
    )
    save_file(
        {"weight": np.zeros((2, 2), dtype=np.int64)},
        str(directory / "text_encoder/model.safetensors"),
    )
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
    assert error.value.code == "identity_mismatch"


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("extra_weights", "extra_artifact"),
        ("missing_transformer", "missing_artifact"),
        ("changed_file", "artifact_identity_mismatch"),
        ("outside", "artifact_identity_mismatch"),
    ],
)
def test_artifact_closure_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str, code: str
) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "architecture_components", monkeypatch
    )
    snapshot = tmp_path / selection.snapshot_path
    if mutation == "extra_weights":
        _save(snapshot / "unused.safetensors", {"weight": (2, 2)})
    elif mutation == "missing_transformer":
        (tmp_path / selection.transformer_path).unlink()
    elif mutation == "changed_file":
        _write_json(snapshot / "text_encoder/config.json", {"changed": True})
    else:
        selection = selection.model_copy(update={"snapshot_path": "../outside"})
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
    assert error.value.code == code


def test_comment_examples_validate(project_root: Path) -> None:
    import yaml

    for backend, filename in (
        ("flux2_klein_native_mask", "flux2-klein-native-mask.example.yaml"),
        ("qwen_image_2_1", "qwen-image-2-1.example.yaml"),
    ):
        text = (project_root / "configs" / filename).read_text(encoding="utf-8")
        original = yaml.safe_load(text)["editor"]["local"]
        for block in text.split("# D3 ")[1:]:
            if "override for editor.local" not in block.splitlines()[0]:
                continue
            # The override ends at the first line that is not a comment; later comment
            # blocks in the same file (for example the generation registry) are not part of it.
            body = itertools.takewhile(lambda line: line.startswith("#"), block.splitlines()[1:])
            yaml_text = "\n".join(line[2:] for line in body if line.startswith("# "))
            override = yaml.safe_load(yaml_text)
            result = LocalEditorSettings.model_validate({**original, **override})
            assert result.safetensors_package is not None
            assert result.backend == backend


def test_companion_identity_positive_and_digest_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    manifest = loaders.load_artifact_manifest(
        loaders.ProjectPaths(tmp_path), selection.manifest_path
    )
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_PATH", selection.manifest_path)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256", manifest.sha256)
    snapshot = tmp_path / selection.snapshot_path
    loaders._verify_companion_identity(tmp_path, snapshot, "flux2_klein_native_mask")
    (snapshot / "scheduler/scheduler_config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, "flux2_klein_native_mask")
    assert error.value.code == "artifact_identity_mismatch"


def test_configuration_rejects_unsupported_backend_and_streaming(project_root: Path) -> None:
    raw, _ = _local_settings(project_root, "flux2_klein_native_mask", "architecture_components")
    for field, value in (
        ("backend", "sdxl_inpainting"),
        ("weellm_prefetch", True),
        ("model_source_key_convention", "comfyui"),
        ("model_variant", "qwen_image_2_1"),
        ("transformer_gguf_path", "models/legacy.gguf"),
    ):
        with pytest.raises(ValueError):
            LocalEditorSettings.model_validate({**raw, field: value})


_NAN_BITS = {"BF16": 0x7FC0, "F16": 0x7E00, "F32": 0x7FC00000}
_WIDTHS = {"BF16": 2, "F16": 2, "F32": 4}


def _nan_bytes(dtype: str, negative: bool = False) -> bytes:
    """Little-endian bytes of one quiet NaN of the stored dtype."""
    width = _WIDTHS[dtype]
    value = _NAN_BITS[dtype] | ((1 << (8 * width - 1)) if negative else 0)
    return value.to_bytes(width, "little")


def _write_raw_safetensors(
    path: Path, entries: dict[str, tuple[str, tuple[int, ...], bytes]]
) -> None:
    """Write a contiguous safetensors file with explicit dtype names, including BF16."""
    header: dict[str, Any] = {}
    payload = b""
    for key, (dtype, shape, data) in entries.items():
        header[key] = {
            "dtype": dtype,
            "shape": list(shape),
            "data_offsets": [len(payload), len(payload) + len(data)],
        }
        payload += data
    raw = json.dumps(header).encode()
    raw += b" " * (-len(raw) % 8)
    path.write_bytes(len(raw).to_bytes(8, "little") + raw + payload)


def _tied_package(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    layout: str,
    case: str,
    dtype: str = "F32",
    nan_index: int = 0,
) -> tuple[SafetensorsEditorPackageSettings, dict[str, dict[str, tuple[int, ...]]]]:
    """Write a FLUX package whose tiny real pinned tied text encoder is serialized per case."""
    import numpy as np
    from transformers import Qwen3Config, Qwen3ForCausalLM

    original = loaders._expected_shapes
    selection = _package(tmp_path, "flux2_klein_native_mask", layout, monkeypatch)
    monkeypatch.setattr(loaders, "_expected_shapes", original)
    snapshot = tmp_path / selection.snapshot_path
    _tiny_component_configs(snapshot, "flux2_klein_native_mask", tied=case != "undeclared_tie")
    # A real tiny pinned CPU model emits the same canonical-only serialization as the
    # official tied architecture; it does not read any real checkpoint payload.
    config = Qwen3Config.from_pretrained(snapshot / "text_encoder", local_files_only=True)
    model = Qwen3ForCausalLM(config)
    model.save_pretrained(snapshot / "text_encoder")
    del model
    manifest = _manifest(tmp_path, snapshot, True)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_PATH", selection.manifest_path)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256", manifest.sha256)
    expected = original(snapshot, "flux2_klein_native_mask", tmp_path)
    _save(snapshot / "vae/diffusion_pytorch_model.safetensors", expected["vae"])
    # Preserve the scalar integer buffer's role in the real class contract.
    values = {
        key: np.zeros(shape, dtype=np.int64 if key == "bn.num_batches_tracked" else np.float32)
        for key, shape in expected["vae"].items()
    }
    save_file(values, str(snapshot / "vae/diffusion_pytorch_model.safetensors"))
    transformer = (
        tmp_path / selection.transformer_path
        if selection.transformer_path
        else snapshot / "transformer/diffusion_pytorch_model.safetensors"
    )
    _save(transformer, expected["transformer"])
    text_file = snapshot / "text_encoder/model.safetensors"
    headers = loaders._headers(text_file)
    assert "lm_head.weight" not in headers or case == "undeclared_tie"
    if case in {"nan_alias", "nan_negative", "nan_elsewhere"}:
        # Identical stored alias bytes with a NaN: torch.equal is false, so the pinned loader
        # would keep two storages. "nan_elsewhere" puts the NaN outside the tied tensor.
        width = _WIDTHS[dtype]
        entries = {}
        for key, header in headers.items():
            count = 1
            for dimension in header.shape:
                count *= dimension
            data = bytearray(count * width)
            if key in {"model.embed_tokens.weight", "lm_head.weight"} and case != "nan_elsewhere":
                position = nan_index * width
                data[position : position + width] = _nan_bytes(dtype, case == "nan_negative")
            if key == "model.layers.0.input_layernorm.weight" and case == "nan_elsewhere":
                data[:width] = _nan_bytes(dtype)
            entries[key] = (dtype, header.shape, bytes(data))
        shape = headers["model.embed_tokens.weight"].shape
        entries["lm_head.weight"] = (
            dtype,
            shape,
            entries["model.embed_tokens.weight"][2],
        )
        _write_raw_safetensors(text_file, entries)
    elif case != "canonical_only":
        tensors = {key: np.zeros(value.shape, dtype=np.float32) for key, value in headers.items()}
        if case in {
            "with_alias",
            "missing_canonical",
            "alias_shape",
            "alias_dtype",
            "alias_values",
            "alias_last_element",
        }:
            shape = headers["model.embed_tokens.weight"].shape
            alias = np.zeros(
                (1, 1) if case == "alias_shape" else shape,
                dtype=np.float16 if case == "alias_dtype" else np.float32,
            )
            if case == "alias_values":
                alias[:] = 1
            elif case == "alias_last_element":
                alias[-1, -1] = 1
            tensors["lm_head.weight"] = alias
        if case == "missing_canonical":
            del tensors["model.embed_tokens.weight"]
        if case == "undeclared_tie":
            del tensors["lm_head.weight"]
        save_file(tensors, str(text_file))
    manifest = _manifest(tmp_path, snapshot, True)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256", manifest.sha256)
    selection = selection.model_copy(
        update={"manifest_sha256": manifest.sha256, "source_key_convention": "diffusers"}
    )
    return selection, expected


def _canonical_bytes(expected: dict[str, dict[str, tuple[int, ...]]]) -> int:
    import numpy as np

    return int(
        sum(
            np.prod(shape) * (8 if key == "bn.num_batches_tracked" else 2)
            for component in expected.values()
            for key, shape in component.items()
        )
    )


@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
@pytest.mark.parametrize(
    "case,code",
    [
        ("canonical_only", None),
        ("with_alias", None),
        ("missing_canonical", "missing_key"),
        ("undeclared_tie", "missing_key"),
        ("alias_shape", "key_shape_mismatch"),
        ("alias_dtype", "key_shape_mismatch"),
        ("alias_values", "tied_alias_value_mismatch"),
        ("alias_last_element", "tied_alias_value_mismatch"),
    ],
)
def test_real_pinned_tied_serialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str, case: str, code: str | None
) -> None:
    selection, expected = _tied_package(tmp_path, monkeypatch, layout, case)
    if code:
        with pytest.raises(EditorModelPackageError) as error:
            loaders.preflight_safetensors_package(
                tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
            )
        assert error.value.code == code
    else:
        proof = loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
        # An equal stored alias shares storage with its canonical tensor: counted once.
        assert proof.materialized_weight_bytes == _canonical_bytes(expected)
        assert "lm_head.weight" not in expected["text_encoder"]


@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
@pytest.mark.parametrize("dtype", ["BF16", "F16", "F32"])
@pytest.mark.parametrize("case", ["nan_alias", "nan_negative"])
@pytest.mark.parametrize("position", ["first", "last"])
def test_identical_nan_alias_is_refused_for_every_dtype_and_layout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    layout: str,
    dtype: str,
    case: str,
    position: str,
) -> None:
    """Byte-equal NaN aliases are never untied by the pinned loader, so they are not admitted."""
    nan_index = 0 if position == "first" else 32 * 16 - 1
    selection, _ = _tied_package(tmp_path, monkeypatch, layout, case, dtype, nan_index)
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
    assert error.value.code == "tied_alias_nan_payload"


@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
@pytest.mark.parametrize("dtype", ["BF16", "F16", "F32"])
def test_nan_outside_the_tied_tensor_does_not_block_a_shared_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str, dtype: str
) -> None:
    selection, expected = _tied_package(tmp_path, monkeypatch, layout, "nan_elsewhere", dtype)
    proof = loaders.preflight_safetensors_package(
        tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
    )
    assert proof.materialized_weight_bytes == _canonical_bytes(expected)


@pytest.mark.parametrize("chunk", [1, 3, 5, 7, 8, 1 << 20])
@pytest.mark.parametrize("dtype", ["BF16", "F16", "F32"])
def test_nan_scan_finds_every_position_across_chunk_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chunk: int, dtype: str
) -> None:
    """Odd chunk sizes split elements across reads; the scan must carry the leftover bytes."""
    monkeypatch.setattr(loaders, "_IO_CHUNK_BYTES", chunk)
    width = _WIDTHS[dtype]
    count = 9
    path = tmp_path / "payload.safetensors"
    # Non-zero offset: a leading neighbour plus the header precede the scanned payload.
    for index in range(count):
        for negative in (False, True):
            data = bytearray(count * width)
            data[index * width : (index + 1) * width] = _nan_bytes(dtype, negative)
            _write_raw_safetensors(
                path,
                {"a": (dtype, (3,), bytes(3 * width)), "b": (dtype, (count,), bytes(data))},
            )
            offset = len(path.read_bytes()) - len(data)
            assert loaders._payload_has_nan(path, offset, len(data), dtype), (index, negative)


@pytest.mark.parametrize("dtype", ["BF16", "F16", "F32"])
def test_nan_scan_ignores_infinities_zero_subnormals_and_extremes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dtype: str
) -> None:
    monkeypatch.setattr(loaders, "_IO_CHUNK_BYTES", 5)
    width = _WIDTHS[dtype]
    infinity = {"BF16": 0x7F80, "F16": 0x7C00, "F32": 0x7F800000}[dtype]
    sign = 1 << (8 * width - 1)
    patterns = [
        0,
        sign,
        1,
        sign | 1,
        infinity,
        sign | infinity,
        infinity - 1,
        sign | (infinity - 1),
    ]
    data = b"".join(value.to_bytes(width, "little") for value in patterns)
    path = tmp_path / "specials.safetensors"
    _write_raw_safetensors(path, {"x": (dtype, (len(patterns),), data)})
    assert not loaders._payload_has_nan(path, len(path.read_bytes()) - len(data), len(data), dtype)
    # The smallest NaN above infinity is detected in both signs.
    for pattern in (infinity + 1, sign | (infinity + 1)):
        nan = pattern.to_bytes(width, "little")
        _write_raw_safetensors(path, {"x": (dtype, (1,), nan)})
        assert loaders._payload_has_nan(path, len(path.read_bytes()) - width, width, dtype)


def test_nan_scan_rejects_unsupported_dtype_and_truncated_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "x.safetensors"
    _write_raw_safetensors(path, {"x": ("F32", (2,), bytes(8))})
    start = len(path.read_bytes()) - 8
    with pytest.raises(EditorModelPackageError) as error:
        loaders._payload_has_nan(path, start, 8, "I64")
    assert error.value.code == "unsupported_combination"
    with monkeypatch.context() as patch:
        # Labelled double: the scan reads little-endian views, so another host order is refused.
        patch.setattr(loaders.sys, "byteorder", "big")
        with pytest.raises(EditorModelPackageError) as error:
            loaders._payload_has_nan(path, start, 8, "F32")
        assert error.value.code == "unsupported_combination"
    with pytest.raises(EditorModelPackageError) as error:
        loaders._payload_has_nan(path, start, 16, "F32")
    assert error.value.code == "layout_format_unsupported"
    with pytest.raises(EditorModelPackageError) as error:
        loaders._payload_has_nan(path, start, 7, "F32")
    assert error.value.code == "layout_format_unsupported"


class _BudgetAdmittedError(Exception):
    """Raised by a labelled double when admission passed and the loader import is reached."""


@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
@pytest.mark.parametrize("case", ["with_alias", "alias_values", "nan_alias"])
def test_tied_alias_budget_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str, case: str
) -> None:
    """A stored alias never lowers admitted bytes unless it shares storage byte for byte."""
    selection, expected = _tied_package(tmp_path, monkeypatch, layout, case)
    canonical = _canonical_bytes(expected)
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
    original = loaders.importlib.import_module
    real_preflight = loaders.preflight_safetensors_package
    preflight_done = []

    def preflight(*args: Any) -> Any:
        preflight_done.clear()
        result = real_preflight(*args)
        preflight_done.append(True)
        return result

    def loader_reached(name: str) -> object:
        # Labelled double: the proof itself imports diffusers; only the loader import after a
        # completed proof and passed budget admission raises the sentinel.
        if name == "diffusers" and preflight_done:
            raise _BudgetAdmittedError
        return original(name)

    monkeypatch.setattr(loaders, "preflight_safetensors_package", preflight)
    monkeypatch.setattr(loaders.importlib, "import_module", loader_reached)

    def config(budget_bytes: int) -> SimpleNamespace:
        return SimpleNamespace(
            dtype="bfloat16",
            allow_tf32=False,
            project_root=tmp_path,
            safetensors_package_json=selection.model_dump_json(),
            ram_budget_bytes=budget_bytes,
            device="cuda",
            vram_budget_bytes=63 << 30,
            vram_reserve_bytes=1 << 30,
        )

    if case in {"alias_values", "nan_alias"}:
        # Even at a budget between the canonical-only and canonical-plus-alias footprints, a
        # package whose alias would keep a second storage (different values, or equal NaN
        # bytes that torch.equal rejects) is refused, never admitted.
        alias_bytes = 32 * 16 * 2  # tiny vocabulary x hidden width in BF16
        for budget in (canonical, canonical + alias_bytes):
            with pytest.raises(EditorModelPackageError) as error:
                loaders.load_safetensors_pipeline(config(budget), "flux2_klein_native_mask")
            assert error.value.code == (
                "tied_alias_nan_payload" if case == "nan_alias" else "tied_alias_value_mismatch"
            )
        return
    with pytest.raises(_BudgetAdmittedError):
        loaders.load_safetensors_pipeline(config(canonical), "flux2_klein_native_mask")
    with pytest.raises(EditorModelPackageError) as error:
        loaders.load_safetensors_pipeline(config(canonical - 1), "flux2_klein_native_mask")
    assert error.value.code == "resource_budget_exceeded"


@pytest.mark.parametrize("shards", [False, True], ids=["single_file", "alias_in_other_shard"])
def test_tied_payload_comparison_reads_every_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shards: bool
) -> None:
    import numpy as np

    # Force many small reads so a prefix-only comparison cannot pass.
    monkeypatch.setattr(loaders, "_IO_CHUNK_BYTES", 7)
    base = np.arange(64, dtype=np.float32).reshape(8, 8)
    directory = tmp_path / "text_encoder"
    directory.mkdir()

    def write(alias: np.ndarray) -> None:
        # Neighbouring tensors give both payloads non-zero offsets inside their files.
        first = {"a.weight": np.ones((3,), np.float32), "model.embed_tokens.weight": base}
        second = {"lm_head.weight": alias, "z.weight": np.ones((5,), np.float32)}
        if shards:
            save_file(first, str(directory / "one.safetensors"))
            save_file(second, str(directory / "two.safetensors"))
            weight_map = dict.fromkeys(first, "one.safetensors") | dict.fromkeys(
                second, "two.safetensors"
            )
            _write_json(directory / "model.safetensors.index.json", {"weight_map": weight_map})
        else:
            save_file(first | second, str(directory / "model.safetensors"))

    def same() -> bool:
        return loaders._tied_payloads_equal(
            directory, "text_encoder", "lm_head.weight", "model.embed_tokens.weight"
        )

    write(base.copy())
    assert same()
    for position in ((0, 0), (3, 4), (7, 7)):
        changed = base.copy()
        changed[position] += 1
        write(changed)
        assert not same(), position
    # A shorter alias that is a byte prefix of the canonical tensor is not equal.
    write(base[:4].copy())
    assert not same()


@pytest.mark.parametrize(
    "ram,vram,reserve",
    # GiB; the VRAM budget excludes the reserve (B3), so these equal the former (4, 6, 1),
    # (16, 5, 1) and (16, 6, 2) cases.
    [(4, 5, 1), (16, 4, 1), (16, 4, 2)],
    ids=["ram", "vram", "nondefault_reserve"],
)
def test_independent_materialized_budgets_before_loader_or_device(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    ram: int,
    vram: int,
    reserve: int,
) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    raw, _ = _local_settings(project_root, "flux2_klein_native_mask", "complete_diffusers_snapshot")
    resources = raw["resources"]
    resources["ram_budget_bytes"] = ram << 30
    resources["gpu_vram_budget_bytes"] = dict.fromkeys(resources["gpu_ids"], vram << 30)
    resources["gpu_reserve_bytes"] = reserve << 30
    settings = LocalEditorSettings.model_validate(raw)
    assert settings.resources is not None
    proof = loaders.preflight_safetensors_package(
        tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
    )
    # Labelled footprint double: exercise valid deployment budgets without creating
    # GiB fixtures. Real tiny-header byte accounting is tested separately.
    monkeypatch.setattr(
        loaders,
        "preflight_safetensors_package",
        lambda *_: replace(proof, materialized_weight_bytes=5 << 30),
    )
    config = SimpleNamespace(
        dtype="bfloat16",
        allow_tf32=False,
        project_root=tmp_path,
        safetensors_package_json=selection.model_dump_json(),
        ram_budget_bytes=settings.resources.ram_budget_bytes,
        device="cuda",
        vram_budget_bytes=settings.vram_budget_bytes,
        vram_reserve_bytes=settings.resources.gpu_reserve_bytes,
    )
    # Fixture preflight is header-only with synthetic shapes. Owned-precision ownership
    # precedes preflight (R3-PREC fix 1), so Torch resolves to a labelled selector-only
    # double: it has no ``cuda``/``device`` attribute, so device access fails, and any
    # loader import after admission reaches the sentinel.
    calls = []
    original = loaders.importlib.import_module
    torch_double = SimpleNamespace(
        backends=precision_backends(), get_float32_matmul_precision=lambda: "highest"
    )

    def no_loader(name: str) -> object:
        if name == "torch":
            calls.append(name)
            return torch_double
        if name == "diffusers":
            calls.append(name)
            raise AssertionError("loader reached after insufficient admission")
        return original(name)

    monkeypatch.setattr(loaders.importlib, "import_module", no_loader)
    with pytest.raises(EditorModelPackageError) as error:
        loaders.load_safetensors_pipeline(config, "flux2_klein_native_mask")
    assert error.value.code == "resource_budget_exceeded"
    assert calls == ["torch"]


@pytest.mark.parametrize("kind", ["symlink", "junction"])
def test_unsafe_link_resolution_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    link = tmp_path / selection.snapshot_path / "tokenizer"
    # Labelled resolution double: host symlink privileges are unavailable. Model a
    # linked in-tree directory (including junctions) before traversal; no OS skip.
    method = "is_symlink" if kind == "symlink" else "is_junction"
    original = getattr(Path, method)
    monkeypatch.setattr(Path, method, lambda path: path == link or original(path))
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            tmp_path, selection, "flux2_klein_native_mask", dtype="bfloat16"
        )
    assert error.value.code == "artifact_identity_mismatch"


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize(
    "field,value", [("repository", "community/foreign"), ("revision", "0" * 40)]
)
def test_foreign_manifest_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, field: str, value: str
) -> None:
    selection = _package(tmp_path, backend, "architecture_components", monkeypatch)
    snapshot = tmp_path / selection.snapshot_path
    manifest = loaders.load_artifact_manifest(
        loaders.ProjectPaths(tmp_path), selection.manifest_path
    )
    manifest = replace(manifest, **{field: value})
    _write_json(tmp_path / selection.manifest_path, manifest.as_dict())
    _write_json(snapshot / ".artifact-manifest.json", manifest.as_dict())
    selection = selection.model_copy(update={"manifest_sha256": manifest.sha256})
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(tmp_path, selection, backend, dtype="bfloat16")
    assert error.value.code == "artifact_identity_mismatch"


def test_expected_shapes_checks_companion_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = tmp_path / "models/tiny"
    _tiny_component_configs(snapshot, "flux2_klein_native_mask", tied=True)
    manifest = _manifest(tmp_path, snapshot, True)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_PATH", "configs/package.json")
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256", manifest.sha256)
    loaders._expected_shapes(snapshot, "flux2_klein_native_mask", tmp_path)
    config = loaders._json(snapshot / "text_encoder/config.json")
    _write_json(snapshot / "text_encoder/config.json", {**config, "hidden_size": 24})
    with pytest.raises(EditorModelPackageError) as error:
        loaders._expected_shapes(snapshot, "flux2_klein_native_mask", tmp_path)
    assert error.value.code == "artifact_identity_mismatch"


@pytest.mark.parametrize("name", ["HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"])
@pytest.mark.parametrize("value", [None, "0"])
def test_offline_guard_before_preflight_or_import(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)
    with pytest.raises(EditorModelPackageError) as error:
        loaders.load_safetensors_pipeline(SimpleNamespace(), "flux2_klein_native_mask")
    assert error.value.code == "unsupported_runtime"
    assert "offline" in str(error.value)


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
def test_served_layout_requires_the_capability_of_its_own_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, layout: str
) -> None:
    """R2 P4a (D3): the package identity check replaces the blanket safetensors refusal."""

    import numpy as np
    from safetensors.numpy import load_file

    from image_correction.editor_package_identity import (
        PackageIdentityError,
        configured_package_identity,
    )
    from image_correction.editor_service import require_package_capability
    from image_correction.local_editor import LocalEditorError
    from image_correction.paths import ProjectPaths
    from tests.config_factories import gguf_package_identity

    selection = _package(tmp_path, backend, layout, monkeypatch)
    settings = SimpleNamespace(backend=backend, safetensors_package=selection)
    resolved = SimpleNamespace(project_paths=ProjectPaths(tmp_path))
    identity = configured_package_identity(resolved.project_paths, settings)
    assert (identity.weight_format, identity.layout) == ("safetensors", layout)
    assert identity.package_id == identity.model_id == loaders.package_model_id(backend, selection)
    assert (identity.provider_id, identity.runtime_revision) == (
        loaders.SAFETENSORS_PROVIDER_ID,
        loaders.SAFETENSORS_RUNTIME_REVISION,
    )
    assert identity.manifest_sha256s == (selection.manifest_sha256,)
    assert identity.source_key_convention == selection.source_key_convention

    def labels(source: Any) -> Any:
        return SimpleNamespace(
            backend_id=source.backend_id,
            provider_id=source.provider_id,
            model_id=source.model_id,
            model_revision=source.model_revision,
            runtime_revision=source.runtime_revision,
        )

    def refused(gate_settings: Any, capability: Any, evidence: Any) -> str:
        with pytest.raises(LocalEditorError) as error:
            require_package_capability(resolved, gate_settings, capability, evidence)
        return error.value.code

    require_package_capability(resolved, settings, labels(identity), identity)
    # R2 P4a R1: a second reviewed package of the same layout shares every label but
    # has other transformer bytes, so its evidence never qualifies this package.
    root_b = tmp_path / "b"
    selection_b = _package(root_b, backend, layout, monkeypatch)
    snapshot_b = root_b / "models/selected"
    weights_b = (
        root_b / selection_b.transformer_path
        if selection_b.transformer_path is not None
        else snapshot_b / "transformer/diffusion_pytorch_model.safetensors"
    )
    tensors_b = load_file(str(weights_b))
    save_file({name: np.ones_like(value) for name, value in tensors_b.items()}, str(weights_b))
    manifest_b = _manifest(root_b, snapshot_b, backend == "flux2_klein_native_mask")
    selection_b = selection_b.model_copy(update={"manifest_sha256": manifest_b.sha256})
    settings_b = SimpleNamespace(backend=backend, safetensors_package=selection_b)
    identity_b = configured_package_identity(ProjectPaths(root_b), settings_b)
    assert labels(identity_b) == labels(identity)
    assert identity_b.layout == identity.layout
    assert identity_b.manifest_sha256s != identity.manifest_sha256s
    assert identity_b.transformer_digest != identity.transformer_digest
    assert refused(settings, labels(identity), identity_b) == "capability_mismatch"
    assert refused(settings, labels(identity_b), identity_b) == "capability_mismatch"
    # Package B's own profile accepts its evidence and refuses package A's.
    resolved_b = SimpleNamespace(project_paths=ProjectPaths(root_b))
    require_package_capability(resolved_b, settings_b, labels(identity_b), identity_b)
    with pytest.raises(LocalEditorError) as error:
        require_package_capability(resolved_b, settings_b, labels(identity), identity)
    assert error.value.code == "capability_mismatch"
    # A capability without its evidence's package is refused.
    assert refused(settings, labels(identity), None) == "capability_mismatch"
    # The GGUF package's evidence or labels never serve this layout.
    gguf = gguf_package_identity(backend)
    assert refused(settings, labels(gguf), gguf) == "capability_mismatch"
    assert refused(settings, labels(gguf), identity) == "capability_mismatch"
    assert refused(settings, labels(identity), gguf) == "capability_mismatch"
    # SDXL carries no package, so a package identity on it is refused too.
    sdxl = SimpleNamespace(backend="sdxl_inpainting", safetensors_package=None)
    assert refused(sdxl, labels(identity), identity) == "capability_mismatch"
    require_package_capability(resolved, sdxl, labels(identity), None)
    # A manifest that differs from its reviewed digest is a setup error, never a pass.
    changed = SimpleNamespace(
        backend=backend,
        safetensors_package=selection.model_copy(update={"manifest_sha256": "1" * 64}),
    )
    with pytest.raises(PackageIdentityError, match="reviewed digest"):
        configured_package_identity(resolved.project_paths, changed)
    with pytest.raises(LocalEditorError) as error:
        require_package_capability(resolved, changed, labels(identity), identity)
    assert error.value.code == "setup_required"
    # A capability without its evidence's package is refused before any manifest read.
    assert refused(changed, labels(identity), None) == "capability_mismatch"
    if layout == "architecture_components":
        # The selected transformer must be a sized file of the reviewed closure.
        for transformer, message in (
            ("models/elsewhere/transformer.safetensors", "outside the manifest closure"),
            ("models/selected/unlisted.safetensors", "no sized transformer weights"),
        ):
            moved = SimpleNamespace(
                backend=backend,
                safetensors_package=selection.model_copy(update={"transformer_path": transformer}),
            )
            with pytest.raises(PackageIdentityError, match=message):
                configured_package_identity(resolved.project_paths, moved)


_ROUTE_FACTORIES = [
    (
        "private_flux_evaluation",
        "flux_service_from_settings",
        "load_flux_route_binding",
        "flux2_klein_native_mask",
    ),
    (
        "qwen21_qualification",
        "qwen21_service_from_settings",
        "load_qwen21_route_binding",
        "qwen_image_2_1",
    ),
    (
        "qwen21_capacity_one",
        "qwen21_capacity_one_service_from_settings",
        "load_qwen21_capacity_one_binding",
        "qwen_image_2_1",
    ),
]


@pytest.mark.parametrize("module,factory,reader,backend", _ROUTE_FACTORIES)
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
def test_route_factories_admit_a_layout_only_through_its_route_evidence(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    module: str,
    factory: str,
    reader: str,
    backend: str,
    layout: str,
) -> None:
    """R2 P4a (D3): no blanket refusal remains; the route evidence loader decides.

    Each loader refuses reports of another package (``test_private_flux_evaluation``,
    ``test_qwen21_qualification`` and ``test_qwen21_capacity_one``), so a safetensors
    layout serves only with its own requalified evidence.
    """

    import importlib

    target = importlib.import_module(f"image_correction.{module}")
    _, settings = _local_settings(project_root, backend, layout)
    editor = SimpleNamespace(local=settings, local_for_route=lambda _: settings)
    resolved = SimpleNamespace(settings=SimpleNamespace(editor=editor))

    class EvidenceReadError(Exception):
        """Labelled sentinel: the factory reached its route evidence loader."""

    def evidence_reader(*_: object) -> object:
        raise EvidenceReadError

    monkeypatch.setattr(target, reader, evidence_reader)
    with pytest.raises(EvidenceReadError):
        getattr(target, factory)(resolved, "synthetic-route")


def test_tied_payload_that_cannot_be_located_is_refused(tmp_path: Path) -> None:
    import numpy as np

    directory = tmp_path / "text_encoder"
    directory.mkdir()
    save_file({"model.embed_tokens.weight": np.zeros((2, 2), np.float32)}, str(directory / "a.st"))
    (directory / "a.safetensors").write_bytes((directory / "a.st").read_bytes())
    _write_json(
        directory / "model.safetensors.index.json",
        {"weight_map": {"model.embed_tokens.weight": "a.safetensors"}},
    )
    with pytest.raises(EditorModelPackageError) as error:
        loaders._tied_payloads_equal(
            directory, "text_encoder", "lm_head.weight", "model.embed_tokens.weight"
        )
    assert error.value.code == "layout_format_unsupported"


def _tiny_text_model(*, tied: bool) -> Any:
    import torch
    from transformers import Qwen3Config, Qwen3ForCausalLM

    config = Qwen3Config(
        hidden_size=16,
        intermediate_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
        head_dim=8,
        vocab_size=32,
        tie_word_embeddings=tied,
    )
    with torch.device("meta"):
        return Qwen3ForCausalLM(config)


def test_tied_declaration_requires_shared_parameter_identity() -> None:
    import torch

    tied = loaders._SerializedShapes(_tiny_text_model(tied=True), {"tie_word_embeddings": True})
    assert tied.aliases == {"lm_head.weight": "model.embed_tokens.weight"}
    model = _tiny_text_model(tied=True)
    assert model.all_tied_weights_keys == {"lm_head.weight": "model.embed_tokens.weight"}
    # Labelled double: after construction the alias gets its own parameter (equal shape and
    # dtype) while the library declaration still lists the tie; only identity can refuse it.
    model.lm_head.weight = torch.nn.Parameter(
        torch.empty(model.lm_head.weight.shape, device="meta")
    )
    with pytest.raises(EditorModelPackageError) as error:
        loaders._SerializedShapes(model, {"tie_word_embeddings": True})
    assert error.value.code == "identity_mismatch"


@pytest.mark.parametrize(
    "declaration",
    [
        {"lm_head.weight": "model.embed_tokens.weight"},
        {"lm_head.weight": "missing.weight"},
    ],
    ids=["distinct_parameters", "absent_canonical"],
)
def test_forged_tie_declaration_cannot_waive_storage(declaration: dict[str, str]) -> None:
    model = _tiny_text_model(tied=False)
    # Adversarial declaration double on an untied model.
    model.all_tied_weights_keys = dict(declaration)
    with pytest.raises(EditorModelPackageError) as error:
        loaders._SerializedShapes(model, {"tie_word_embeddings": True})
    assert error.value.code == "identity_mismatch"


def _synthetic_qwen_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_root: Path
) -> tuple[Path, Any]:
    """Pin a tiny synthetic metadata manifest and the real approved F32 VAE manifest."""
    from shutil import copyfile

    snapshot = tmp_path / "models/synthetic-qwen"
    (snapshot / "vae").mkdir(parents=True)
    (snapshot / "scheduler.json").write_bytes(b"{}")
    metadata = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=QWEN21_REPOSITORY,
        revision=QWEN21_REVISION,
        destination=snapshot.relative_to(tmp_path).as_posix(),
        files=(
            ArtifactFile(
                filename="scheduler.json",
                role=ArtifactRole.MODEL_CONFIG,
                sha256=hashlib.sha256(b"{}").hexdigest(),
                size_bytes=2,
            ),
        ),
    )
    _write_json(tmp_path / "configs/synthetic-qwen-metadata.json", metadata.as_dict())
    monkeypatch.setattr(
        loaders, "QWEN21_METADATA_MANIFEST_PATH", "configs/synthetic-qwen-metadata.json"
    )
    monkeypatch.setattr(loaders, "QWEN21_METADATA_MANIFEST_SHA256", metadata.sha256)
    target = tmp_path / loaders.QWEN21_VAE_MANIFEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    copyfile(project_root / loaders.QWEN21_VAE_MANIFEST_PATH, target)
    vae = loaders.load_artifact_manifest(
        loaders.ProjectPaths(tmp_path), loaders.QWEN21_VAE_MANIFEST_PATH
    )
    assert vae.sha256 == loaders.QWEN21_VAE_MANIFEST_SHA256
    assert [item.filename for item in vae.files] == ["vae/diffusion_pytorch_model.safetensors"]
    return snapshot, vae.files[0]


def test_qwen_f32_vae_is_bound_to_its_approved_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_root: Path
) -> None:
    snapshot, pinned = _synthetic_qwen_metadata(tmp_path, monkeypatch, project_root)
    vae = snapshot / pinned.filename
    # A missing official VAE, or a differently named or sharded one, is refused until P4.
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
    assert error.value.code == "missing_companion"
    (snapshot / "vae/diffusion_pytorch_model.fp16.safetensors").write_bytes(b"x")
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
    assert error.value.code == "missing_companion"
    # Changed bytes of the wrong size fail the size-plus-streaming-hash check against the
    # real approved pin (same-size content changes use a synthetic pin below).
    vae.write_bytes(b"changed")
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
    assert error.value.code == "artifact_identity_mismatch"


def test_qwen_f32_vae_pin_accepts_exactly_the_pinned_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_root: Path
) -> None:
    """Labelled double: a synthetic pin stands in for the 1.3 GB official file."""
    snapshot, _ = _synthetic_qwen_metadata(tmp_path, monkeypatch, project_root)
    payload = b"synthetic f32 vae weights"
    vae_manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=QWEN21_REPOSITORY,
        revision=QWEN21_REVISION,
        destination=snapshot.relative_to(tmp_path).as_posix(),
        files=(
            ArtifactFile(
                filename="vae/diffusion_pytorch_model.safetensors",
                role=ArtifactRole.MODEL,
                sha256=hashlib.sha256(payload).hexdigest(),
                size_bytes=len(payload),
            ),
        ),
    )
    _write_json(tmp_path / "configs/synthetic-qwen-vae.json", vae_manifest.as_dict())
    monkeypatch.setattr(loaders, "QWEN21_VAE_MANIFEST_PATH", "configs/synthetic-qwen-vae.json")
    monkeypatch.setattr(loaders, "QWEN21_VAE_MANIFEST_SHA256", vae_manifest.sha256)
    monkeypatch.setattr(loaders, "_IO_CHUNK_BYTES", 5)
    vae = snapshot / "vae/diffusion_pytorch_model.safetensors"
    vae.write_bytes(payload)
    loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
    # A synthetic changed-VAE probe: same size, one byte differs.
    vae.write_bytes(payload[:-1] + b"X")
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
    assert error.value.code == "artifact_identity_mismatch"
    for changed in (payload + b"X", payload[:-1]):
        vae.write_bytes(changed)
        with pytest.raises(EditorModelPackageError) as error:
            loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
        assert error.value.code == "artifact_identity_mismatch"
    # The pin manifest itself is bound to its approved digest.
    monkeypatch.setattr(loaders, "QWEN21_VAE_MANIFEST_SHA256", "0" * 64)
    vae.write_bytes(payload)
    with pytest.raises(EditorModelPackageError) as error:
        loaders._verify_companion_identity(tmp_path, snapshot, "qwen_image_2_1")
    assert error.value.code == "artifact_identity_mismatch"


def test_pinned_companion_weight_file_is_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection = _package(
        tmp_path, "flux2_klein_native_mask", "complete_diffusers_snapshot", monkeypatch
    )
    manifest = loaders.load_artifact_manifest(
        loaders.ProjectPaths(tmp_path), selection.manifest_path
    )
    assert any(item.filename.endswith(".safetensors") for item in manifest.files)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_PATH", selection.manifest_path)
    monkeypatch.setattr(loaders, "FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256", manifest.sha256)
    monkeypatch.setattr(loaders, "_IO_CHUNK_BYTES", 5)
    snapshot = tmp_path / selection.snapshot_path
    loaders._verify_companion_identity(tmp_path, snapshot, "flux2_klein_native_mask")
    vae = snapshot / "vae/diffusion_pytorch_model.safetensors"
    original = vae.read_bytes()
    for changed, code in (
        (original[:-1] + bytes([original[-1] ^ 1]), "artifact_identity_mismatch"),
        (original + b"\0", "artifact_identity_mismatch"),
        (original[:-1], "artifact_identity_mismatch"),
        (None, "missing_companion"),
    ):
        if changed is None:
            vae.unlink()
        else:
            vae.write_bytes(changed)
        with pytest.raises(EditorModelPackageError) as error:
            loaders._verify_companion_identity(tmp_path, snapshot, "flux2_klein_native_mask")
        assert error.value.code == code


@pytest.mark.parametrize("dtype", ["F8_E4M3", "F8_E5M2", "F64", "I32"])
def test_unsupported_dtype_precise_refusal(tmp_path: Path, dtype: str) -> None:
    import struct

    header = json.dumps({"weight": {"dtype": dtype, "shape": [1], "data_offsets": [0, 8]}}).encode()
    path = tmp_path / "unsupported.safetensors"
    path.write_bytes(struct.pack("<Q", len(header)) + header + bytes(8))
    with pytest.raises(EditorModelPackageError) as error:
        loaders._headers(path)
    assert error.value.code == "unsupported_combination"
    assert f"Unsupported safetensors dtype {dtype}" in str(error.value)


def test_qwen_community_convention_is_not_advertised(project_root: Path) -> None:
    raw, _ = _local_settings(project_root, "qwen_image_2_1", "architecture_components")
    raw["safetensors_package"]["source_key_convention"] = "comfyui"
    raw["model_source_key_convention"] = "comfyui"
    with pytest.raises(ValueError, match="provenance is unverified"):
        LocalEditorSettings.model_validate(raw)
    selection = SafetensorsEditorPackageSettings.model_validate(raw["safetensors_package"])
    with pytest.raises(EditorModelPackageError) as error:
        loaders.preflight_safetensors_package(
            project_root, selection, "qwen_image_2_1", dtype="bfloat16"
        )
    assert error.value.code == "unsupported_combination"
