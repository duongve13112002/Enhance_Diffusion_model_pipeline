from __future__ import annotations

import ast
import importlib.metadata
import json
import time
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import get_args

import pytest
from PIL import Image
from test_local_editor import capabilities as sdxl_capabilities
from test_local_editor import make_request, png

import image_correction.flux2_editor as flux2_editor_module
from image_correction.config import FLUX2_KLEIN_REVISION, WEELLM_REVISION
from image_correction.editor_contracts import (
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    MaskExecutionEvidence,
)
from image_correction.flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_MODEL_ID,
    FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION,
    FLUX2_RUNTIME_REVISION,
    Flux2BackendConfig,
    Flux2KleinNativeMaskBackend,
    Flux2PrivateEvaluationRuntimeRevision,
    Flux2RawInferenceItem,
    _finite_denoise_callback,
    _install_finite_guards,
    _load_flux2_klein_gguf_aliases,
    _load_pinned_weellm_pipeline,
    _remove_finite_hooks,
    _require_finite,
    _shutdown_streamer,
    _validate_native_inpaint_call,
    _verify_local_component_policy,
    _verify_weellm_provenance,
)
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.runtime_pins import (
    DIFFUSERS_COMMIT,
    DIFFUSERS_RUNTIME_LABEL,
    DIFFUSERS_SOURCE_URL,
    DIFFUSERS_VERSION,
    RuntimePinError,
    verify_vcs_distribution,
)


def test_installed_diffusers_source_exposes_exact_native_inpaint_api() -> None:
    try:
        distribution = importlib.metadata.distribution("diffusers")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("optional Diffusers editor runtime is not installed")
    verify_vcs_distribution(
        distribution,
        version=DIFFUSERS_VERSION,
        source_url=DIFFUSERS_SOURCE_URL,
        commit=DIFFUSERS_COMMIT,
    )
    source_path = Path(
        distribution.locate_file("diffusers/pipelines/flux2/pipeline_flux2_klein_inpaint.py")
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    class_node = next(
        node
        for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "Flux2KleinInpaintPipeline"
    )
    call = next(
        node
        for node in class_node.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "__call__"
    )
    parameters = {argument.arg for argument in (*call.args.posonlyargs, *call.args.args)}
    documentation = ast.get_docstring(call) or ""

    assert {"image", "mask_image", "image_reference", "strength"} <= parameters
    assert "White pixels in the mask" in documentation
    assert "black pixels are preserved" in documentation


def test_non_default_flux_prompt_limit_rejects_before_model_load(project_tmp: Path) -> None:
    backend = Flux2KleinNativeMaskBackend(
        replace(backend_config(project_tmp), max_prompt_characters=1_024)
    )
    item = Flux2RawInferenceItem(
        prompt="x" * 1_025,
        source=Image.new("RGB", (16, 16)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError, match="raw batch") as caught:
        backend.infer_raw_batch((item,))
    assert caught.value.code == "invalid_image"


class FakeDistribution:
    def __init__(
        self,
        *,
        license_present: bool = True,
        commit: str = WEELLM_REVISION,
        url: str = "https://github.com/Jit-Roy/WeeLLM.git",
    ) -> None:
        self.files = ["weellm-0.1.0.dist-info/LICENSE"] if license_present else []
        self.commit = commit
        self.url = url
        self.root = Path("fake-site-packages")

    def locate_file(self, relative: str) -> Path:
        return self.root / relative

    def read_text(self, name: str) -> str | None:
        assert name == "direct_url.json"
        return json.dumps(
            {
                "url": self.url,
                "vcs_info": {
                    "vcs": "git",
                    "commit_id": self.commit,
                    "requested_revision": self.commit,
                },
            }
        )


def test_weellm_provenance_requires_exact_commit_and_license_text() -> None:
    _verify_weellm_provenance(FakeDistribution())  # type: ignore[arg-type]
    with pytest.raises(LocalEditorError, match="license text"):
        _verify_weellm_provenance(  # type: ignore[arg-type]
            FakeDistribution(license_present=False)
        )
    _verify_weellm_provenance(  # type: ignore[arg-type]
        FakeDistribution(license_present=False),
        allow_missing_license_for_private_evaluation=True,
    )


def test_weellm_provenance_rejects_the_superseded_pre_r2_commit() -> None:
    assert WEELLM_REVISION == "df785ea5ed87b6bc3ef070e528ce1442157b9e35"
    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(  # type: ignore[arg-type]
            FakeDistribution(commit="0a60b4d1335d4d79f11bc56d6c17d36be068dc5a")
        )
    assert caught.value.code == "unsupported_runtime"


def test_flux_runtime_labels_bind_the_pinned_weellm_and_diffusers_commits() -> None:
    expected = f"weellm-0.1.0-{WEELLM_REVISION[:12]}-{DIFFUSERS_RUNTIME_LABEL}"
    assert expected == FLUX2_RUNTIME_REVISION
    assert f"{expected}-private-evaluation" == FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION
    assert get_args(Flux2PrivateEvaluationRuntimeRevision) == (
        FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION,
    )


class _PinnedLoaderFixture:
    """Offline fakes for the pinned-runtime gates in ``_load_pinned_weellm_pipeline``."""

    def __init__(self, *, weellm_version: str = "0.1.0", weellm_commit: str = WEELLM_REVISION):
        self.weellm = ModuleType("weellm")
        self.weellm.__version__ = weellm_version  # type: ignore[attr-defined]
        self.diffusers = ModuleType("diffusers")
        self.torch = ModuleType("torch")
        self.distribution = FakeDistribution(commit=weellm_commit)
        self.weellm.__file__ = str(self.distribution.locate_file("weellm/__init__.py"))
        self.diffusers_checks: list[ModuleType] = []

    def install(self, monkeypatch: pytest.MonkeyPatch, *, diffusers_ok: bool) -> None:
        modules = {"weellm": self.weellm, "diffusers": self.diffusers, "torch": self.torch}

        def verify(module: ModuleType) -> None:
            self.diffusers_checks.append(module)
            if not diffusers_ok:
                raise RuntimePinError("Installed runtime source commit is not approved.")

        fake_importlib = SimpleNamespace(
            import_module=lambda name: modules[name],
            metadata=SimpleNamespace(
                distribution=lambda name: self.distribution,
                PackageNotFoundError=importlib.metadata.PackageNotFoundError,
            ),
        )
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
            monkeypatch.setenv(name, "1")
        monkeypatch.setattr(flux2_editor_module, "importlib", fake_importlib)
        monkeypatch.setattr(flux2_editor_module, "verify_pinned_diffusers", verify)


def test_flux_loader_rejects_diffusers_that_is_not_the_pinned_commit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _PinnedLoaderFixture()
    fixture.install(monkeypatch, diffusers_ok=False)

    with pytest.raises(LocalEditorError, match="not pinned") as caught:
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert caught.value.code == "unsupported_runtime"
    assert fixture.diffusers_checks == [fixture.diffusers]


@pytest.mark.parametrize(
    ("weellm_version", "weellm_commit", "diffusers_checked", "message"),
    [
        ("0.2.0", WEELLM_REVISION, False, "not pinned"),
        ("0.1.0", "0a60b4d1335d4d79f11bc56d6c17d36be068dc5a", True, "not approved"),
    ],
)
def test_flux_loader_rejects_unpinned_weellm_before_model_construction(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    weellm_version: str,
    weellm_commit: str,
    diffusers_checked: bool,
    message: str,
) -> None:
    fixture = _PinnedLoaderFixture(weellm_version=weellm_version, weellm_commit=weellm_commit)
    fixture.install(monkeypatch, diffusers_ok=True)

    with pytest.raises(LocalEditorError, match=message) as caught:
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert caught.value.code == "unsupported_runtime"
    assert bool(fixture.diffusers_checks) is diffusers_checked


def test_flux_loader_reaches_class_checks_only_after_all_pins_pass(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _PinnedLoaderFixture()
    fixture.install(monkeypatch, diffusers_ok=True)

    with pytest.raises(LocalEditorError, match="inpaint class is unavailable"):
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert fixture.diffusers_checks == [fixture.diffusers]


def test_flux_loader_rejects_weellm_imported_from_outside_its_distribution(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _PinnedLoaderFixture()
    fixture.weellm.__file__ = str(Path("elsewhere") / "weellm" / "__init__.py")
    fixture.install(monkeypatch, diffusers_ok=True)

    with pytest.raises(LocalEditorError, match="verified distribution") as caught:
        _load_pinned_weellm_pipeline(backend_config(project_tmp))

    assert caught.value.code == "unsupported_runtime"


@pytest.mark.parametrize(
    "url",
    (
        "https://evil.example/github.com/jit-roy/weellm",
        "https://github.com/Jit-Roy/WeeLLM-x.git",
        "https://github.com/fork/WeeLLM.git",
        "ssh://git@github.com/Jit-Roy/WeeLLM.git",
    ),
)
def test_weellm_provenance_requires_the_exact_source_url(url: str) -> None:
    with pytest.raises(LocalEditorError, match="not approved") as caught:
        _verify_weellm_provenance(FakeDistribution(url=url))  # type: ignore[arg-type]
    assert caught.value.code == "unsupported_runtime"


def test_flux2_gguf_alias_bridge_fails_closed_when_weellm_emits_target_names() -> None:
    """WeeLLM df785ea5 already emits ``time_guidance_embed``; the bridge must refuse (N031)."""

    target_names = (
        "time_guidance_embed.timestep_embedder.linear_1.weight",
        "time_guidance_embed.timestep_embedder.linear_2.weight",
    )
    calls: list[str] = []
    seeker = SimpleNamespace(
        weight_map=dict.fromkeys((*target_names, "proj_out.weight"), "fixture.gguf"),
        get_tensors=lambda *_args, **_kwargs: calls.append("get_tensors") or {},
    )
    streamer = SimpleNamespace(
        seeker=seeker,
        apply_state_dict=lambda _values: calls.append("apply_state_dict"),
    )
    transformer = SimpleNamespace(
        _weellm_streamer=streamer,
        state_dict=lambda: {name: object() for name in (*target_names, "proj_out.weight")},
    )

    with pytest.raises(LocalEditorError, match="exactly cover") as caught:
        _load_flux2_klein_gguf_aliases(
            SimpleNamespace(transformer=transformer), SimpleNamespace(), "cuda:0", "bfloat16"
        )

    assert caught.value.code == "unsupported_runtime"
    assert calls == []


def test_flux2_gguf_timestep_aliases_restore_exact_model_coverage() -> None:
    source_names = (
        "time_text_embed.timestep_embedder.linear_1.weight",
        "time_text_embed.timestep_embedder.linear_2.weight",
    )
    target_names = (
        "time_guidance_embed.timestep_embedder.linear_1.weight",
        "time_guidance_embed.timestep_embedder.linear_2.weight",
    )
    loaded = {name: FakeTensor(finite=True) for name in source_names}
    applied: list[dict[str, FakeTensor]] = []
    seeker = SimpleNamespace(
        weight_map=dict.fromkeys((*source_names, "proj_out.weight"), "fixture.gguf"),
        get_tensors=lambda names, **_kwargs: {name: loaded[name] for name in names},
    )
    streamer = SimpleNamespace(
        seeker=seeker,
        apply_state_dict=lambda values: applied.append(values),
    )
    transformer = SimpleNamespace(
        _weellm_streamer=streamer,
        state_dict=lambda: {name: object() for name in (*target_names, "proj_out.weight")},
    )
    torch = SimpleNamespace(
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
    )

    _load_flux2_klein_gguf_aliases(
        SimpleNamespace(transformer=transformer), torch, "cuda:0", "bfloat16"
    )

    assert len(applied) == 1
    assert tuple(applied[0]) == target_names


def test_flux2_gguf_alias_bridge_rejects_incomplete_coverage() -> None:
    seeker = SimpleNamespace(
        weight_map={"time_text_embed.timestep_embedder.linear_1.weight": "fixture.gguf"},
        get_tensors=lambda *_args, **_kwargs: {},
    )
    transformer = SimpleNamespace(
        _weellm_streamer=SimpleNamespace(seeker=seeker, apply_state_dict=lambda _: None),
        state_dict=lambda: {
            "time_guidance_embed.timestep_embedder.linear_1.weight": object(),
            "time_guidance_embed.timestep_embedder.linear_2.weight": object(),
        },
    )

    with pytest.raises(LocalEditorError, match="exactly cover") as caught:
        _load_flux2_klein_gguf_aliases(
            SimpleNamespace(transformer=transformer), SimpleNamespace(), "cuda:0", "bfloat16"
        )

    assert caught.value.code == "unsupported_runtime"


class FakeGenerator:
    def __init__(self, *, device: str) -> None:
        self.device = device
        self.seed: int | None = None

    def manual_seed(self, seed: int) -> FakeGenerator:
        self.seed = seed
        return self


class NativePipeline:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.transformer = FakeTransformer()
        self.scheduler = FakeScheduler()
        self.mask_blend_finite = True
        self.raise_error: BaseException | None = None
        self.result_images: object = "default"

    def __call__(
        self,
        *,
        prompt,
        image,
        mask_image,
        height,
        width,
        strength,
        num_inference_steps,
        guidance_scale,
        generator,
        num_images_per_prompt,
        output_type,
        return_dict,
        callback_on_step_end,
        callback_on_step_end_tensor_inputs,
    ):
        if self.raise_error is not None:
            raise self.raise_error
        encode_prompt = getattr(self, "encode_prompt", None)
        if callable(encode_prompt):
            encode_prompt()
        self.transformer.emit()
        self.scheduler.step(FakeTensor(finite=self.scheduler.step_finite))
        self.scheduler.scale_noise(FakeTensor(finite=self.scheduler.scale_noise_finite))
        callback_on_step_end(self, 0, 0, {"latents": FakeTensor(finite=self.mask_blend_finite)})
        self.calls.append(
            {
                "prompt": prompt,
                "image": image,
                "mask_image": mask_image,
                "height": height,
                "width": width,
                "strength": strength,
                "num_inference_steps": num_inference_steps,
                "guidance_scale": guidance_scale,
                "generator": generator,
                "num_images_per_prompt": num_images_per_prompt,
                "output_type": output_type,
                "return_dict": return_dict,
                "callback_on_step_end": callback_on_step_end,
                "callback_on_step_end_tensor_inputs": callback_on_step_end_tensor_inputs,
            }
        )
        images = (
            [Image.new("RGB", (width, height), (7, 8, 9)) for _ in prompt]
            if self.result_images == "default"
            else self.result_images
        )
        return SimpleNamespace(images=images)


class MissingStrengthPipeline:
    def __init__(self) -> None:
        self.called = False

    def __call__(self, *, prompt, image, mask_image):
        self.called = True


class FakeTensor:
    def __init__(self, *, finite: bool) -> None:
        self.finite = finite


class FakeFiniteResult:
    def __init__(self, value: bool) -> None:
        self.value = value

    def all(self) -> FakeFiniteResult:
        return self

    def item(self) -> bool:
        return self.value


class FakeHookHandle:
    def __init__(self) -> None:
        self.removed = False

    def remove(self) -> None:
        self.removed = True


class FakeTransformer:
    def __init__(self) -> None:
        self.output_finite = True
        self.hook = None
        self.handle = FakeHookHandle()

    def register_forward_hook(self, hook) -> FakeHookHandle:
        self.hook = hook
        return self.handle

    def emit(self) -> None:
        assert self.hook is not None
        self.hook(self, (), (FakeTensor(finite=self.output_finite),))


class FakeScheduler:
    def __init__(self) -> None:
        self.step_finite = True
        self.scale_noise_finite = True

    def step(self, value):
        return (value,)

    def scale_noise(self, value):
        return value


class NonFinitePromptPipeline(NativePipeline):
    def encode_prompt(self) -> FakeTensor:
        return FakeTensor(finite=False)


def flux_capabilities() -> EditorCapabilities:
    base = sdxl_capabilities().model_dump(mode="python")
    binding = CapabilityEvidenceBinding(
        evidence_id="flux-evidence",
        report_sha256="f" * 64,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=FLUX2_KLEIN_REVISION,
        runtime_revision=FLUX2_RUNTIME_REVISION,
    )
    base.update(
        capability_id="flux-capability",
        backend_id=FLUX2_BACKEND_ID,
        provider_id="weellm_diffusers",
        model_id=FLUX2_MODEL_ID,
        model_revision=FLUX2_KLEIN_REVISION,
        runtime_revision=FLUX2_RUNTIME_REVISION,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=binding,
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        concurrency_mode=ConcurrencyMode.MICRO_BATCH,
        max_concurrent_requests=2,
        concurrency_evidence=ConcurrencyEvidence(
            binding=binding,
            mode=ConcurrencyMode.MICRO_BATCH,
            observed_concurrent_requests=2,
        ),
        pixel_exact_evidence=None,
    )
    return EditorCapabilities.model_validate(base)


def backend_config(root: Path) -> Flux2BackendConfig:
    base = root / "models" / "editors" / "flux-fixture"
    components = base / "components"
    transformer = base / "transformer" / "flux.gguf"
    text_encoder = base / "text-encoder" / "qwen.gguf"
    components.mkdir(parents=True)
    transformer.parent.mkdir(parents=True)
    text_encoder.parent.mkdir(parents=True)
    transformer.write_bytes(b"fixture")
    text_encoder.write_bytes(b"fixture")
    return Flux2BackendConfig(
        project_root=root,
        component_snapshot_path=components,
        transformer_gguf_path=transformer,
        text_encoder_gguf_path=text_encoder,
        device="cuda",
        dtype="bfloat16",
        gpu_id=0,
        source_min_side=16,
        source_max_side=64,
        source_max_pixels=4096,
        source_size_multiple=16,
        inference_steps=4,
        guidance_scale=8.0,
        strength=0.8,
        max_output_bytes=1_000_000,
        enable_vae_tiling=True,
        enable_vae_slicing=True,
        prefetch=True,
        cache_to_ram=False,
        vram_budget_gb=1.5,
        vram_reserve_gb=0.25,
        ram_budget_gb=4.0,
    )


def test_native_pipeline_receives_exact_mask_strength_and_batch(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    requests = (
        make_request(
            "flux-1",
            active_capabilities=flux_capabilities(),
            source_bytes=png(16, 16, color=(1, 2, 3)),
            mask_bytes=png(16, 16, color=255),
        ),
        make_request(
            "flux-2",
            active_capabilities=flux_capabilities(),
            source_bytes=png(16, 16, color=(4, 5, 6)),
            mask_bytes=png(16, 16, color=0),
        ),
    )

    results = backend.edit_batch(tuple(EditorWorkItem(request) for request in requests))

    assert len(pipeline.calls) == 1
    call = pipeline.calls[0]
    assert call["strength"] == 0.8
    assert call["callback_on_step_end_tensor_inputs"] == ["latents"]
    assert [mask.getpixel((0, 0)) for mask in call["mask_image"]] == [255, 0]
    assert all(result.provenance.client_postprocessing == "none" for result in results)
    assert all(result.provenance.raw_candidate_retained for result in results)


def test_backend_rejects_second_call_before_reusing_weellm_pipeline(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    backend.infer_raw_batch((item,))
    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "lifecycle_reuse_unsupported"
    assert len(pipeline.calls) == 1
    handle = pipeline.transformer.handle
    backend.unload()
    assert handle.removed


def test_non_finite_prompt_is_rejected_with_redacted_stage_code(project_tmp: Path) -> None:
    pipeline = NonFinitePromptPipeline()
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "flux_non_finite_prompt"
    assert "non-finite" in str(caught.value)


def test_non_finite_mask_blend_is_rejected_before_image_postprocessing(
    project_tmp: Path,
) -> None:
    pipeline = NativePipeline()
    pipeline.mask_blend_finite = False
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "flux_non_finite_mask_blend"
    assert not pipeline.calls


@pytest.mark.parametrize(
    ("component", "finite_attribute", "expected_code"),
    [
        (
            "transformer",
            "output_finite",
            "flux_non_finite_transformer",
        ),
        (
            "scheduler",
            "step_finite",
            "flux_non_finite_scheduler_step",
        ),
        (
            "scheduler",
            "scale_noise_finite",
            "flux_non_finite_scheduler_scale_noise",
        ),
    ],
)
def test_non_finite_compute_stage_is_reported_before_mask_blend(
    project_tmp: Path,
    component: str,
    finite_attribute: str,
    expected_code: str,
) -> None:
    pipeline = NativePipeline()
    setattr(getattr(pipeline, component), finite_attribute, False)
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        prompt="change the masked region",
        source=Image.new("RGB", (16, 16), (1, 2, 3)),
        mask=Image.new("L", (16, 16), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == expected_code
    assert not pipeline.calls


def test_missing_strength_is_rejected_before_compute(project_tmp: Path) -> None:
    pipeline = MissingStrengthPipeline()
    torch = SimpleNamespace(Generator=FakeGenerator, cuda=SimpleNamespace(empty_cache=lambda: None))
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    request = make_request(
        "flux-unsupported",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )

    with pytest.raises(LocalEditorError, match="lacks native mask or strength") as caught:
        backend.edit_batch((EditorWorkItem(request),))

    assert caught.value.code == "unsupported_runtime"
    assert not pipeline.called


def test_nonbinary_mask_and_implicit_resize_geometry_fail_closed(project_tmp: Path) -> None:
    pipeline = NativePipeline()
    torch = SimpleNamespace(Generator=FakeGenerator, cuda=SimpleNamespace(empty_cache=lambda: None))
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    nonbinary = make_request(
        "flux-nonbinary",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=127),
    )
    bad_geometry = make_request(
        "flux-resize",
        active_capabilities=flux_capabilities(),
        source_bytes=png(24, 16, color=(1, 2, 3)),
        mask_bytes=png(24, 16, color=255),
    )

    with pytest.raises(LocalEditorError) as nonbinary_error:
        backend.edit_batch((EditorWorkItem(nonbinary),))
    with pytest.raises(LocalEditorError) as geometry_error:
        backend.edit_batch((EditorWorkItem(bad_geometry),))

    assert nonbinary_error.value.code == "invalid_mask"
    assert geometry_error.value.code == "invalid_image"
    assert not pipeline.calls


def test_pixel_exact_capability_is_rejected(project_tmp: Path) -> None:
    capabilities = flux_capabilities()
    fake_pixel_exact = sdxl_capabilities().pixel_exact_evidence
    assert fake_pixel_exact is None
    request = make_request(
        "flux-pixel-exact",
        active_capabilities=capabilities,
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (NativePipeline(), object())
    )
    assert request.capabilities.supports_pixel_exact is False
    assert backend.compatibility_key(request).backend_id == FLUX2_BACKEND_ID


def test_private_evaluation_requires_distinct_non_release_capability_identity(
    project_tmp: Path,
) -> None:
    evaluation_config = replace(backend_config(project_tmp), private_evaluation_only=True)
    backend = Flux2KleinNativeMaskBackend(
        evaluation_config, pipeline_loader=lambda _config: (NativePipeline(), object())
    )
    production_request = make_request(
        "flux-production-identity",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )
    with pytest.raises(LocalEditorError, match="exceeds backend capabilities"):
        backend.compatibility_key(production_request)

    payload = flux_capabilities().model_dump(mode="python")
    payload["provider_id"] = "weellm_diffusers_private_evaluation"
    payload["runtime_revision"] = FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION
    for evidence_name in ("mask_execution_evidence", "concurrency_evidence"):
        payload[evidence_name]["binding"][  # type: ignore[index]
            "runtime_revision"
        ] = FLUX2_PRIVATE_EVALUATION_RUNTIME_REVISION
    evaluation_capabilities = EditorCapabilities.model_validate(payload)
    evaluation_request = production_request.model_copy(
        update={"capabilities": evaluation_capabilities}
    )

    assert backend.compatibility_key(evaluation_request).capability_id == (
        evaluation_capabilities.capability_id
    )


def test_config_rejects_cache_to_ram_and_external_artifact_escape(project_tmp: Path) -> None:
    config = backend_config(project_tmp)
    with pytest.raises(ValueError, match="cache policy"):
        replace(config, cache_to_ram=True)
    outside = project_tmp.parent / "outside.gguf"
    outside.write_bytes(b"outside")
    with pytest.raises(ValueError):
        replace(config, transformer_gguf_path=outside)


def test_unload_closes_weellm_prefetch_state_and_releases_cached_blocks(
    project_tmp: Path,
) -> None:
    events: list[str] = []
    future = SimpleNamespace(cancel=lambda: events.append("cancel"))
    executor = SimpleNamespace(shutdown=lambda **kwargs: events.append(f"shutdown:{kwargs}"))
    handle = SimpleNamespace(remove=lambda: events.append("remove"))
    streamer = SimpleNamespace(
        _prefetch_futures={0: future},
        _executor=executor,
        _hook_handles=[handle],
        release_cached_blocks=lambda: events.append("release"),
    )
    pipeline = NativePipeline()
    pipeline.transformer = SimpleNamespace(_weellm_streamer=streamer)
    torch = SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda: events.append("empty")))
    backend = Flux2KleinNativeMaskBackend(backend_config(project_tmp))
    backend._pipeline = pipeline
    backend._torch = torch

    backend.unload()

    assert events == [
        "cancel",
        "shutdown:{'wait': True, 'cancel_futures': True}",
        "remove",
        "release",
        "empty",
    ]
    assert not backend.loaded


@pytest.mark.parametrize(
    ("field_name", "value", "message"),
    [
        ("device", "cpu", "device or dtype"),
        ("dtype", "float16", "device or dtype"),
        ("gpu_id", -1, "GPU ID"),
        ("inference_steps", 0, "integer settings"),
        ("source_size_multiple", 8, "geometry"),
        ("guidance_scale", float("nan"), "finite"),
        ("strength", 1.0, "strength"),
        ("enable_vae_tiling", 1, "booleans"),
    ],
)
def test_flux_config_rejects_invalid_compute_and_geometry_values(
    project_tmp: Path,
    field_name: str,
    value: object,
    message: str,
) -> None:
    config = backend_config(project_tmp)

    with pytest.raises(ValueError, match=message):
        replace(config, **{field_name: value})


def test_flux_config_rejects_non_directory_components_and_non_gguf_weights(
    project_tmp: Path,
) -> None:
    config = backend_config(project_tmp)
    component_file = config.component_snapshot_path.parent / "component-file"
    component_file.write_bytes(b"fixture")
    wrong_extension = config.transformer_gguf_path.with_suffix(".bin")
    wrong_extension.write_bytes(b"fixture")

    with pytest.raises(ValueError, match="must be a directory"):
        replace(config, component_snapshot_path=component_file)
    with pytest.raises(ValueError, match="GGUF artifact"):
        replace(config, transformer_gguf_path=wrong_extension)


def test_empty_incompatible_and_expired_batches_fail_before_compute(project_tmp: Path) -> None:
    backend = Flux2KleinNativeMaskBackend(backend_config(project_tmp))
    with pytest.raises(LocalEditorError) as empty_edit:
        backend.edit_batch(())
    with pytest.raises(LocalEditorError) as empty_raw:
        backend.infer_raw_batch(())
    assert empty_edit.value.code == empty_raw.value.code == "invalid_request"

    first = make_request(
        "flux-first",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16),
        mask_bytes=png(16, 16, color=255),
    )
    second = make_request(
        "flux-second",
        active_capabilities=flux_capabilities(),
        source_bytes=png(32, 16),
        mask_bytes=png(32, 16, color=255),
    )
    with pytest.raises(LocalEditorError) as incompatible:
        backend.edit_batch((EditorWorkItem(first), EditorWorkItem(second)))
    with pytest.raises(LocalEditorError) as expired:
        backend.edit_batch((EditorWorkItem(first, time.monotonic() - 1),))
    assert incompatible.value.code == "incompatible_batch"
    assert expired.value.code == "deadline_exceeded"


@pytest.mark.parametrize(
    "item",
    [
        Flux2RawInferenceItem("", Image.new("RGB", (16, 16)), Image.new("L", (16, 16)), 1),
        Flux2RawInferenceItem("x", Image.new("L", (16, 16)), Image.new("L", (16, 16)), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("RGB", (16, 16)), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("L", (8, 8)), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("L", (16, 16), 1), 1),
        Flux2RawInferenceItem("x", Image.new("RGB", (16, 16)), Image.new("L", (16, 16)), -1),
    ],
)
def test_raw_item_validation_rejects_invalid_prompt_image_mask_and_seed(
    project_tmp: Path,
    item: Flux2RawInferenceItem,
) -> None:
    backend = Flux2KleinNativeMaskBackend(backend_config(project_tmp))

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == "invalid_image"


@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (RuntimeError("private"), "runtime_failed"),
        (MemoryError("out of memory"), "out_of_memory"),
    ],
)
def test_pipeline_runtime_failures_are_redacted(
    project_tmp: Path,
    failure: BaseException,
    expected_code: str,
) -> None:
    pipeline = NativePipeline()
    pipeline.raise_error = failure
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None, OutOfMemoryError=MemoryError),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        "change",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == expected_code
    assert "private" not in str(caught.value)


@pytest.mark.parametrize(
    ("images", "expected_code"),
    [
        (None, "runtime_failed"),
        ([], "runtime_failed"),
        ([Image.new("RGB", (32, 16))], "invalid_output"),
        ([object()], "invalid_output"),
    ],
)
def test_pipeline_output_batch_and_geometry_are_validated(
    project_tmp: Path,
    images: object,
    expected_code: str,
) -> None:
    pipeline = NativePipeline()
    pipeline.result_images = images
    torch = SimpleNamespace(
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        backend_config(project_tmp), pipeline_loader=lambda _config: (pipeline, torch)
    )
    item = Flux2RawInferenceItem(
        "change",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
    )

    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,))

    assert caught.value.code == expected_code


def test_loader_exception_decode_failure_and_output_limit_fail_closed(project_tmp: Path) -> None:
    config = backend_config(project_tmp)

    def fail_loader(_config):
        raise RuntimeError("private")

    backend = Flux2KleinNativeMaskBackend(config, pipeline_loader=fail_loader)
    item = Flux2RawInferenceItem(
        "change",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
    )
    with pytest.raises(LocalEditorError) as setup:
        backend.infer_raw_batch((item,))
    assert setup.value.code == "setup_required"
    assert "private" not in str(setup.value)

    request = make_request(
        "bad-source",
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16),
        mask_bytes=png(16, 16, color=255),
    )
    corrupted_source = request.source.model_copy(update={"data": b"not-an-image"})
    request = request.model_copy(update={"source": corrupted_source})
    with pytest.raises(LocalEditorError) as decode:
        Flux2KleinNativeMaskBackend(config).edit_batch((EditorWorkItem(request),))
    assert decode.value.code == "invalid_image"

    tiny_output = Flux2KleinNativeMaskBackend(replace(config, max_output_bytes=1))
    with pytest.raises(LocalEditorError) as output:
        tiny_output._result(request, Image.new("RGB", (16, 16)))
    assert output.value.code == "output_too_large"


def test_native_signature_and_finite_instrumentation_missing_hooks_fail_closed() -> None:
    with pytest.raises(LocalEditorError) as not_callable:
        _validate_native_inpaint_call(object())
    assert not_callable.value.code == "unsupported_runtime"

    callback = _finite_denoise_callback(SimpleNamespace())
    with pytest.raises(LocalEditorError) as missing_latents:
        callback(None, 0, None, {})
    assert missing_latents.value.code == "flux_non_finite_mask_blend"

    with pytest.raises(LocalEditorError, match="transformer"):
        _install_finite_guards(SimpleNamespace(transformer=object()), SimpleNamespace())
    pipeline = NativePipeline()
    pipeline.scheduler = object()
    with pytest.raises(LocalEditorError, match="scheduler"):
        _install_finite_guards(pipeline, SimpleNamespace())
    pipeline = NativePipeline()
    pipeline.transformer.register_forward_hook = lambda _hook: object()
    with pytest.raises(LocalEditorError, match="hook is invalid"):
        _install_finite_guards(pipeline, SimpleNamespace())


def test_finite_validation_and_hook_cleanup_handle_invalid_optional_objects() -> None:
    torch = SimpleNamespace(
        Tensor=FakeTensor,
        isfinite=lambda _tensor: (_ for _ in ()).throw(TypeError("private")),
    )
    with pytest.raises(LocalEditorError) as caught:
        _require_finite(FakeTensor(finite=True), torch, "prompt")
    assert caught.value.code == "flux_non_finite_prompt"
    with pytest.raises(RuntimeError, match="unknown"):
        _require_finite(None, torch, "unknown")
    with pytest.raises(LocalEditorError) as nested:
        _require_finite(
            SimpleNamespace(sample=FakeTensor(finite=False)),
            SimpleNamespace(
                Tensor=FakeTensor,
                isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
            ),
            "decode",
        )
    assert nested.value.code == "flux_non_finite_decode"
    _remove_finite_hooks(SimpleNamespace())
    _remove_finite_hooks(SimpleNamespace(_image_correction_finite_hook_handles=[object()]))
    _shutdown_streamer(None)


def test_weellm_alias_metadata_loading_apply_and_provenance_failures_are_redacted() -> None:
    with pytest.raises(LocalEditorError, match="metadata"):
        _load_flux2_klein_gguf_aliases(
            SimpleNamespace(transformer=object()), SimpleNamespace(), "cuda:0", "bfloat16"
        )

    source_names = (
        "time_text_embed.timestep_embedder.linear_1.weight",
        "time_text_embed.timestep_embedder.linear_2.weight",
    )
    target_names = (
        "time_guidance_embed.timestep_embedder.linear_1.weight",
        "time_guidance_embed.timestep_embedder.linear_2.weight",
    )
    transformer = SimpleNamespace(
        state_dict=lambda: {name: object() for name in target_names},
    )
    seeker = SimpleNamespace(
        weight_map=dict.fromkeys(source_names, "fixture.gguf"),
        get_tensors=lambda *_args, **_kwargs: {},
    )
    streamer = SimpleNamespace(seeker=seeker, apply_state_dict=lambda _values: None)
    transformer._weellm_streamer = streamer
    with pytest.raises(LocalEditorError, match="could not be loaded"):
        _load_flux2_klein_gguf_aliases(
            SimpleNamespace(transformer=transformer), SimpleNamespace(), "cuda:0", "bfloat16"
        )

    seeker.get_tensors = lambda names, **_kwargs: {name: FakeTensor(finite=True) for name in names}
    streamer.apply_state_dict = lambda _values: (_ for _ in ()).throw(ValueError("private"))
    torch = SimpleNamespace(
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
    )
    with pytest.raises(LocalEditorError, match="incompatible"):
        _load_flux2_klein_gguf_aliases(
            SimpleNamespace(transformer=transformer), torch, "cuda:0", "bfloat16"
        )

    malformed = SimpleNamespace(read_text=lambda _name: "not-json", files=())
    with pytest.raises(LocalEditorError, match="provenance"):
        _verify_weellm_provenance(malformed)
    wrong_revision = FakeDistribution()
    wrong_revision.read_text = lambda _name: json.dumps(
        {"url": "https://github.com/Jit-Roy/WeeLLM.git", "vcs_info": {"vcs": "git"}}
    )
    with pytest.raises(LocalEditorError, match="revision"):
        _verify_weellm_provenance(wrong_revision)  # type: ignore[arg-type]


def test_local_component_policy_rejects_code_invalid_json_and_remote_auto_map(
    project_tmp: Path,
) -> None:
    snapshot = project_tmp / "snapshot"
    snapshot.mkdir()
    (snapshot / "remote.py").write_text("pass", encoding="utf-8")
    with pytest.raises(LocalEditorError, match="Remote model code"):
        _verify_local_component_policy(snapshot)
    (snapshot / "remote.py").unlink()
    (snapshot / "config.json").write_text("{", encoding="utf-8")
    with pytest.raises(LocalEditorError) as invalid_json:
        _verify_local_component_policy(snapshot)
    assert invalid_json.value.code == "setup_required"
    (snapshot / "config.json").write_text('{"auto_map": {}}', encoding="utf-8")
    with pytest.raises(LocalEditorError, match="Remote model code"):
        _verify_local_component_policy(snapshot)
