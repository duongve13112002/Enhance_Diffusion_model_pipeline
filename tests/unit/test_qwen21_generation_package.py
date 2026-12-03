"""R-261/R-267: offline generation results bind to the selected Qwen package."""

from __future__ import annotations

import json
import time
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from PIL import Image
from test_flux2_generation import policy as flux_policy
from test_image_generation import generated
from test_qwen21_editor import _tokenizer_loader, fake_torch
from test_reference_generation import COLORS, QwenPipelineDouble, item_for, limits, text_settings

from image_correction import qwen21_editor
from image_correction.config import (
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
    QWEN21_REPOSITORY,
    QWEN21_REVISION,
    SafetensorsEditorPackageSettings,
)
from image_correction.editor_package_identity import (
    safetensors_generation_identity,
    safetensors_package_identity,
)
from image_correction.editor_process import EditorProcessAdapter
from image_correction.editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SAFETENSORS_RUNTIME_REVISION,
)
from image_correction.editor_worker_protocol import envelope
from image_correction.flux2_editor import Flux2BackendConfig
from image_correction.flux2_image_backend import Flux2ImageBackend
from image_correction.image_generation import (
    GenerationError,
    GenerationWorkItem,
    normalize_generation,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError
from image_correction.model_artifacts import (
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen21_editor import (
    QWEN21_MODEL_ID,
    QWEN21_PROVIDER_ID,
    QWEN21_RUNTIME_REVISION,
    Qwen21BackendConfig,
    Qwen21ReferenceEditBackend,
)
from tests.support.tracked_configs import tracked_configs

GGUF_LABELS = {
    "provider_id": QWEN21_PROVIDER_ID,
    "model": QWEN21_MODEL_ID,
    "model_revision": QWEN21_REVISION,
    "runtime_revision": QWEN21_RUNTIME_REVISION,
}


@pytest.fixture(autouse=True)
def precision_boundary_double(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qwen21_editor, "torch_tf32_scope", lambda *_: nullcontext())


def safetensors_labels(component: bool) -> dict[str, str]:
    layout = "components" if component else "snapshot"
    return {
        **GGUF_LABELS,
        "provider_id": SAFETENSORS_PROVIDER_ID,
        "model": f"qwen-image-2.1-safetensors-{layout}-v1",
        "runtime_revision": SAFETENSORS_RUNTIME_REVISION,
    }


def selection(
    root: Path, component: bool, case: str, *, flux: bool = False
) -> SafetensorsEditorPackageSettings:
    snapshot = "models/selected"
    transformer = "transformer/diffusion_pytorch_model"
    transformer += ".SAFETENSORS" if case == "uppercase" else ".safetensors"
    weights = [transformer, "text_encoder/model.safetensors", "vae/model.safetensors"]
    if case == "mixed":
        weights.append("text_encoder/extra.gguf")
    if case.startswith(".") or case == "extensionless":
        weights.append("text_encoder/extra" + (case if case.startswith(".") else ""))
    repository = FLUX2_KLEIN_REPOSITORY if flux else QWEN21_REPOSITORY
    manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository=repository if case != "foreign" else "other/repository",
        revision=FLUX2_KLEIN_REVISION if flux else QWEN21_REVISION,
        destination=snapshot if case != "destination" else "models/other",
        files=tuple(
            ArtifactFile(filename=name, role=ArtifactRole.MODEL, sha256="1" * 64, size_bytes=16)
            for name in weights
        ),
    )
    manifest_path = "configs/selected.json"
    (root / "configs").mkdir()
    if case != "missing":
        (root / manifest_path).write_text(json.dumps(manifest.as_dict()), encoding="utf-8")
    return SafetensorsEditorPackageSettings(
        layout="architecture_components" if component else "complete_diffusers_snapshot",
        snapshot_path=snapshot,
        transformer_path=f"{snapshot}/{transformer}" if component else None,
        manifest_path=manifest_path,
        manifest_sha256="0" * 64 if case == "digest" else manifest.sha256,
        source_key_convention="diffusers",
    )


def backend(root: Path, package: SafetensorsEditorPackageSettings | None):
    # Labelled config/compute doubles. Only the reviewed manifest is on disk; model files
    # and the GPU loader play no role in this adapter and IPC result identity test.
    config = cast(
        Qwen21BackendConfig,
        SimpleNamespace(
            project_root=root,
            safetensors_package_json=None if package is None else package.model_dump_json(),
            generation_settings_json=text_settings().model_dump_json(),
            dtype="bfloat16",
            device="cpu",
            source_max_pixels=4096,
            max_output_bytes=1_000_000,
            allow_tf32=False,
            condition_size_policy="runtime_default",
            condition_resolution=256,
            use_kv_cache=False,
            max_prompt_tokens=512,
        ),
    )
    core = Qwen21ReferenceEditBackend(
        config, tokenizer_loader=_tokenizer_loader, reference_generation=limits(3)
    )
    pipe = QwenPipelineDouble()
    core._pipeline = pipe
    core._torch = fake_torch()
    return core, pipe


def receiver(core: Qwen21ReferenceEditBackend | Flux2ImageBackend) -> EditorProcessAdapter:
    adapter = object.__new__(EditorProcessAdapter)
    adapter._generation = 1
    adapter._admission = core
    adapter.config = SimpleNamespace(max_output_bytes=core.config.max_output_bytes)
    return adapter


@pytest.mark.parametrize("route", ["text", "reference"])
@pytest.mark.parametrize("layout", ["gguf", "snapshot", "components"])
def test_generation_result_package_labels(tmp_path: Path, route: str, layout: str) -> None:
    component = layout == "components"
    package = None if layout == "gguf" else selection(tmp_path, component, "valid")
    core, _ = backend(tmp_path, package)
    if route == "reference":
        item = item_for(COLORS[:2], size="32x32")
        request = item.request
        (result,) = core.reference_generate_batch((item,))
    else:
        request = normalize_generation({"prompt": "A mug."}, text_settings())
        (result,) = core.generate_batch((GenerationWorkItem(request, time.monotonic() + 5),))
    expected = GGUF_LABELS if package is None else safetensors_labels(component)
    assert result.identity == expected, "generation must label the selected package"
    frame = envelope(1, "result", generation_results=[result.model_dump(mode="json")])
    assert receiver(core)._decode_generation_result(frame, (request,)) == (result,)


@pytest.mark.parametrize(
    "case",
    [
        "digest",
        "missing",
        "foreign",
        "destination",
        "extensionless",
        *(
            filename_suffix
            for suffix in (".bin", ".pt", ".pth", ".ckpt", ".onnx", ".msgpack", ".gguf")
            for filename_suffix in (suffix, suffix.upper())
        ),
    ],
)
def test_generation_refuses_an_invalid_selected_manifest(tmp_path: Path, case: str) -> None:
    core, pipe = backend(tmp_path, selection(tmp_path, False, case))
    request = normalize_generation({"prompt": "A mug."}, text_settings())
    with pytest.raises(GenerationError, match="setup_required"):
        core.generate_batch((GenerationWorkItem(request, time.monotonic() + 5),))
    assert not pipe.calls, "an unverified package must refuse before inference"
    payload = generated(request, safetensors_labels(False)).model_dump(mode="json")
    with pytest.raises(GenerationError, match="setup_required"):
        receiver(core)._decode_generation_result(
            envelope(1, "result", generation_results=[payload]), (request,)
        )


def test_generation_package_checks_json_depth_before_model_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_parse(*_args: object) -> None:
        pytest.fail("over-depth package selection reached the model parser")

    monkeypatch.setattr(SafetensorsEditorPackageSettings, "model_validate_json", unexpected_parse)
    depth = MAX_STORED_JSON_DEPTH + 1
    payload = "[" * depth + "0" + "]" * depth
    with pytest.raises(GenerationError, match="setup_required") as failure:
        safetensors_generation_identity(tmp_path, "qwen_image_2_1", payload)
    assert isinstance(failure.value.__cause__, JsonDepthError)


@pytest.mark.parametrize("claimed", ["gguf", "components"])
def test_generation_receiver_refuses_a_different_package_label(
    tmp_path: Path, claimed: str
) -> None:
    core, _ = backend(tmp_path, selection(tmp_path, False, "valid"))
    request = normalize_generation({"prompt": "A mug."}, text_settings())
    labels = GGUF_LABELS if claimed == "gguf" else safetensors_labels(True)
    result = generated(request, labels)
    with pytest.raises(GenerationError, match="generation_binding_mismatch"):
        receiver(core)._decode_generation_result(
            envelope(1, "result", generation_results=[result.model_dump(mode="json")]), (request,)
        )


@pytest.mark.parametrize("component", [False, True])
def test_safetensors_manifest_accepts_a_casefolded_weight_suffix(tmp_path: Path, component: bool):
    selected = selection(tmp_path, component, "uppercase")
    identity = safetensors_package_identity(ProjectPaths(tmp_path), "qwen_image_2_1", selected)
    assert identity.model_id == safetensors_labels(component)["model"]


@pytest.mark.parametrize("route", ["text", "reference"])
@pytest.mark.parametrize("case", ["valid", "digest", "missing", "mixed"])
def test_flux_generation_binds_the_selected_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, case: str
) -> None:
    package = selection(tmp_path, False, case, flux=True)
    policy = flux_policy()
    # Labelled compute double; admission, output encoding and IPC label checking are real.
    config = cast(
        Flux2BackendConfig,
        SimpleNamespace(
            project_root=tmp_path,
            safetensors_package_json=package.model_dump_json(),
            generation_settings_json=policy.model_dump_json(),
            source_size_multiple=16,
            source_min_side=16,
            source_max_side=64,
            source_max_pixels=4096,
            prompt_max_tokens=policy.max_prompt_tokens,
            dtype=policy.precision,
            max_output_bytes=1_000_000,
        ),
    )
    core = Flux2ImageBackend(config, reference_generation=limits(3))
    calls = []

    def compute(_core, *, prompts, dimensions, **_kwargs):
        calls.append(dimensions)
        return tuple(Image.new("RGB", dimensions) for _ in prompts)

    monkeypatch.setattr(Flux2ImageBackend, "_regular_call", compute)
    if route == "reference":
        item = item_for(COLORS[:2], flux=True, size="32x32")
        request = item.request
        invoke = partial(core.reference_generate_batch, (item,))
    else:
        request = normalize_generation({"prompt": "A mug.", "size": "32x32"}, policy)
        work = GenerationWorkItem(request, time.monotonic() + 5)
        invoke = partial(core.generate_batch, (work,))
    labels = {
        "provider_id": SAFETENSORS_PROVIDER_ID,
        "model": "flux2-klein-4b-distilled-safetensors-snapshot-v1",
        "model_revision": FLUX2_KLEIN_REVISION,
        "runtime_revision": SAFETENSORS_RUNTIME_REVISION,
    }
    adapter = receiver(core)
    result = generated(request, labels).model_copy(
        update={"effective_seeds": tuple(request.seed + i for i in range(request.n))}
    )
    frame = envelope(1, "result", generation_results=[result.model_dump(mode="json")])
    if case == "valid":
        (produced,) = invoke()
        assert produced.identity == labels
        assert adapter._decode_generation_result(frame, (request,)) == (result,)
    else:
        with pytest.raises(GenerationError, match="setup_required"):
            invoke()
        assert not calls, "an unverified package must refuse before inference"
        with pytest.raises(GenerationError, match="setup_required"):
            adapter._decode_generation_result(frame, (request,))


@pytest.mark.parametrize(
    "backend,stem",
    [
        ("qwen_image_2_1", "external-qwen-image-2.1-diffusers"),
        ("flux2_klein_native_mask", "external-flux2-klein-4b-diffusers"),
    ],
)
def test_committed_safetensors_manifest_identity(project_root: Path, backend: str, stem: str):
    (path,) = tracked_configs(
        project_root, f"{stem}-*.json", subdir="configs/artifacts", recursive=False
    )
    relative = path.relative_to(project_root).as_posix()
    paths = ProjectPaths(project_root)
    manifest = load_artifact_manifest(paths, relative)
    selected = SafetensorsEditorPackageSettings(
        layout="complete_diffusers_snapshot",
        snapshot_path=manifest.destination,
        transformer_path=None,
        manifest_path=relative,
        manifest_sha256=manifest.sha256,
        source_key_convention="diffusers",
    )
    identity = safetensors_package_identity(paths, backend, selected)
    assert identity.manifest_sha256s == (manifest.sha256,)
