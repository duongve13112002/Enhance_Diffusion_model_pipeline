"""R3-A1 prompt settings: the Qwen ``reference_tag_style`` and the SDXL ``negative_prompt``.

Each value is validated configuration with a tracked profile entry, a non-default
override and failure tests; the SDXL negative prompt is also followed from settings to
the worker launch, the qualification digest and the pipeline call.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from PIL import Image
from test_editor_service_failure_contracts import _ample_resource_probe
from test_local_editor import backend_config, make_request

from image_correction.config import (
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
    LocalEditorSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.local_editor import (
    EditorWorkItem,
    LocalEditorError,
    SdxlDiffusersBackend,
)
from image_correction.paths import ProjectPaths
from tests.config_factories import make_sdxl_backend_config
from tests.support.precision import cuda_allocator_double, precision_backends

ROOT = Path(__file__).resolve().parents[2]
QWEN_ROUTES = (
    "qwen-image-images-edit",
    "qwen-image-base-images-edit",
    "qwen-image-2048-images-edit",
)
NEGATIVE = "blurry, low quality, watermark"


def _dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_tracked_profiles_declare_the_tag_style_and_keep_the_negative_prompt_off() -> None:
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    routes = dev.editor.openai_images_routes
    assert {name for name, route in routes.items() if route.model_variant == "qwen-image-2.1"} == (
        set(QWEN_ROUTES)
    )
    for name, route in routes.items():
        expected = "qwen_angle" if name in QWEN_ROUTES else None
        assert route.reference_tag_style == expected
    h200 = load_runtime_settings("configs/linux-h200.yaml", ROOT).settings
    for settings in (dev, h200):
        assert settings.editor.local is not None
        assert settings.editor.local.backend == "sdxl_inpainting"
        assert settings.editor.local.negative_prompt is None
    # The SGLang example refuses profile validation (decision P3), so its text is read.
    example = yaml.safe_load(
        (ROOT / "configs/external-sglang-qwen-image-2-1.example.yaml").read_text(encoding="utf-8")
    )
    assert example["editor"]["openai_images"]["reference_tag_style"] == "picture_n"
    for path in (
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/services/editor-sdxl.example.yaml",
        "configs/services/editor-sdxl-b3.example.yaml",
    ):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "negative_prompt: null" in text, path


def test_unset_optional_keys_leave_the_settings_dump_unchanged() -> None:
    payload = _dev_payload()
    routes = payload["editor"]["openai_images_routes"]

    assert "reference_tag_style" not in routes["flux2-klein-images-edit"]
    assert "reference_tag_style" not in routes["sdxl-images-edit"]
    assert routes["qwen-image-images-edit"]["reference_tag_style"] == "qwen_angle"
    # cd343b60 made the key required: every profile states it, so the dump always carries it.
    assert payload["editor"]["local"]["negative_prompt"] is None


def test_qwen_route_accepts_the_picture_n_override() -> None:
    payload = _dev_payload()
    payload["editor"]["openai_images_routes"][QWEN_ROUTES[0]]["reference_tag_style"] = "picture_n"

    settings = RuntimeSettings.model_validate(payload)

    routes = settings.editor.openai_images_routes
    assert routes[QWEN_ROUTES[0]].reference_tag_style == "picture_n"
    assert routes[QWEN_ROUTES[1]].reference_tag_style == "qwen_angle"


@pytest.mark.parametrize(
    ("route", "value", "message"),
    [
        (QWEN_ROUTES[0], None, "only valid for, a family that indexes its references"),
        (QWEN_ROUTES[0], "image_n", "reference_tag_style"),
        (QWEN_ROUTES[0], "QWEN_ANGLE", "reference_tag_style"),
        ("flux2-klein-images-edit", "qwen_angle", "only valid for, a family that indexes"),
        ("sdxl-images-edit", "picture_n", "only valid for, a family that indexes"),
    ],
)
def test_reference_tag_style_is_explicit_and_only_valid_on_qwen(
    route: str, value: str | None, message: str
) -> None:
    payload = _dev_payload()
    payload["editor"]["openai_images_routes"][route]["reference_tag_style"] = value
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_a_qwen_route_without_a_tag_style_key_is_refused() -> None:
    payload = _dev_payload()
    del payload["editor"]["openai_images_routes"][QWEN_ROUTES[0]]["reference_tag_style"]
    with pytest.raises(ValueError, match="prompt projection and reference tag style"):
        RuntimeSettings.model_validate(payload)


def test_sdxl_negative_prompt_override_and_its_bounds() -> None:
    payload = _dev_payload()
    # dev's managed SDXL listener is one YAML anchor used by ``editor.local`` and
    # ``editor.local_services.sdxl``; a dumped payload holds two copies that must agree.
    mirrors = (payload["editor"]["local"], payload["editor"]["local_services"]["sdxl"])

    def put(value: object) -> None:
        for mirror in mirrors:
            mirror["negative_prompt"] = value

    put(NEGATIVE)
    settings = RuntimeSettings.model_validate(payload)
    assert settings.editor.local is not None
    assert settings.editor.local.negative_prompt == NEGATIVE
    assert settings.editor.local.model_dump(mode="python")["negative_prompt"] == NEGATIVE

    profile_max_chars = mirrors[0]["max_negative_prompt_characters"]
    put("x" * profile_max_chars)
    assert RuntimeSettings.model_validate(payload).editor.local is not None

    put("")
    empty = RuntimeSettings.model_validate(payload).editor.local
    assert empty is not None and empty.negative_prompt is None

    for invalid, message in (
        ("   ", "non-blank printable"),
        ("blurry\x07", "non-blank printable"),
        ("blurry\nlow quality", "non-blank printable"),
        ("x" * (profile_max_chars + 1), "negative_prompt exceeds"),
        (5, "valid string"),
    ):
        put(invalid)
        with pytest.raises(ValueError, match=message):
            RuntimeSettings.model_validate(payload)


def test_negative_prompt_differing_between_listener_mirrors_is_refused() -> None:
    # The value is part of the listener identity: one URL cannot carry two prompts.
    payload = _dev_payload()
    payload["editor"]["local"]["negative_prompt"] = NEGATIVE
    with pytest.raises(ValueError, match="share one listener URL"):
        RuntimeSettings.model_validate(payload)


def test_negative_prompt_applies_only_to_a_managed_sdxl_listener() -> None:
    payload = _dev_payload()
    payload["editor"]["local_services"]["flux2-klein"]["negative_prompt"] = NEGATIVE
    with pytest.raises(ValueError, match="applies only to a managed SDXL listener"):
        RuntimeSettings.model_validate(payload)


def _sdxl_local_settings(**updates: Any) -> LocalEditorSettings:
    """The dev SDXL listener, pinned to the approved snapshot identity (as in B3 tests)."""

    configured = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    payload.update(
        backend="sdxl_inpainting",
        artifact_repository=SDXL_INPAINT_REPOSITORY,
        artifact_revision=SDXL_INPAINT_REVISION,
        artifact_manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
        model_snapshot_path=SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
        **updates,
    )
    return LocalEditorSettings.model_validate(payload)


@pytest.mark.parametrize("negative", [NEGATIVE, None])
def test_managed_service_passes_the_negative_prompt_to_the_worker_launch(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, negative: str | None
) -> None:
    import image_correction.editor_process as process
    import image_correction.editor_service as service_module

    snapshot = project_tmp / "models" / "editors" / "snapshot"
    snapshot.mkdir(parents=True)
    settings = _sdxl_local_settings(negative_prompt=negative)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(project_tmp),
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )
    monkeypatch.setattr(
        service_module, "verify_sdxl_inpaint_snapshot", lambda _, **_precision: snapshot
    )
    envelope = service_module.editor_resource_envelope_from_settings(
        resolved, resource_inventory_probe=_ample_resource_probe
    )
    registry = service_module._registry_factory_from_settings(resolved, resource_envelope=envelope)(
        0
    )
    try:
        adapter = registry.resolve("sdxl_inpaint")
        assert adapter.config.backend.negative_prompt == negative  # type: ignore[union-attr]
        monkeypatch.setattr(
            process, "project_editor_python", lambda _: Path(process.sys.executable)
        )
        launch = json.loads(adapter._command(7)[-1])  # type: ignore[attr-defined]
        assert launch["backend"]["negative_prompt"] == negative
    finally:
        registry.unload()


def test_live_smoke_backend_and_digest_follow_the_negative_prompt(project_tmp: Path) -> None:
    from image_correction import editor_smoke

    snapshot = project_tmp / "models" / "editors" / "snapshot"
    snapshot.mkdir(parents=True)
    unset = editor_smoke._backend_config(project_tmp, snapshot, _sdxl_local_settings())
    configured = editor_smoke._backend_config(
        project_tmp, snapshot, _sdxl_local_settings(negative_prompt=NEGATIVE)
    )
    overridden = editor_smoke._backend_config(
        project_tmp, snapshot, _sdxl_local_settings(max_negative_prompt_characters=2_048)
    )

    assert unset.negative_prompt is None
    assert configured.negative_prompt == NEGATIVE
    # The digest of an unset negative prompt is the pre-R3-A1 digest (no key at all).
    earlier = asdict(unset)
    assert earlier.pop("max_negative_prompt_characters") == 1_024
    del earlier["negative_prompt"]
    earlier["project_root"] = "."
    earlier["snapshot_path"] = unset.snapshot_path.relative_to(unset.project_root).as_posix()
    earlier["artifact_manifest_sha256"] = SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256
    encoded = json.dumps(earlier, sort_keys=True, separators=(",", ":")).encode()
    assert editor_smoke._config_sha256(unset) == hashlib.sha256(encoded).hexdigest()
    earlier["negative_prompt"] = NEGATIVE
    encoded = json.dumps(earlier, sort_keys=True, separators=(",", ":")).encode()
    assert editor_smoke._config_sha256(configured) == hashlib.sha256(encoded).hexdigest()
    assert editor_smoke._config_sha256(configured) != editor_smoke._config_sha256(unset)
    assert overridden.max_negative_prompt_characters == 2_048
    assert editor_smoke._config_sha256(overridden) != editor_smoke._config_sha256(unset)


@pytest.mark.parametrize(
    "invalid",
    ["", "   ", "blurry\x00", "x" * 33, 5],
)
def test_sdxl_backend_config_refuses_an_invalid_negative_prompt(
    project_tmp: Path, invalid: object
) -> None:
    with pytest.raises(ValueError, match="negative prompt must be bounded printable text"):
        backend_config(project_tmp, negative_prompt=invalid, max_negative_prompt_characters=32)


class _Tokenizer:
    def __init__(self, limit: int) -> None:
        self.model_max_length = limit

    def __call__(self, text: str, *, truncation: bool) -> dict[str, list[int]]:
        assert truncation is False
        return {"input_ids": list(range(len(text.split()) + 2))}


class _Pipeline:
    def __init__(self, limit: int = 77) -> None:
        self.vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)
        self.tokenizer = _Tokenizer(limit)
        self.tokenizer_2 = _Tokenizer(limit)
        self.calls: list[dict[str, object]] = []
        self.offloaded = False

    def enable_model_cpu_offload(self, **_kwargs: object) -> None:
        self.offloaded = True

    def __call__(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        prompts = kwargs["prompt"]
        assert isinstance(prompts, list)
        return SimpleNamespace(images=[Image.new("RGB", (8, 6), (9, 8, 7)) for _ in prompts])


@pytest.fixture(autouse=True)
def injected_precision_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prompt-only loader doubles use test-owned, already-selected snapshot paths."""
    from image_correction import editor_artifacts

    monkeypatch.setattr(
        editor_artifacts,
        "verify_sdxl_inpaint_snapshot",
        lambda _paths, *, snapshot_path, **_precision: snapshot_path,
    )


def _torch() -> Any:
    return SimpleNamespace(
        backends=precision_backends(),
        get_float32_matmul_precision=lambda: "highest",
        float16="fp16",
        Generator=lambda **_kwargs: SimpleNamespace(manual_seed=lambda _seed: object()),
        cuda=cuda_allocator_double(),
    )


@pytest.mark.parametrize("negative", [None, NEGATIVE])
def test_sdxl_sends_the_negative_prompt_only_when_configured(
    project_tmp: Path, negative: str | None
) -> None:
    pipeline = _Pipeline()
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp, negative_prompt=negative),
        pipeline_loader=lambda *_args, **_kwargs: pipeline,
        torch_loader=_torch,
    )
    requests = (make_request("request-1"), make_request("request-2"))

    backend.edit_batch(tuple(EditorWorkItem(request) for request in requests))

    assert len(pipeline.calls) == 1
    call = pipeline.calls[0]
    if negative is None:
        # No argument at all: the pipeline then keeps zero negative embeddings.
        assert "negative_prompt" not in call
    else:
        assert call["negative_prompt"] == [negative, negative]
    backend.unload()


def test_sdxl_refuses_and_unloads_a_negative_prompt_the_encoder_would_truncate(
    project_tmp: Path,
) -> None:
    # One torch double: the labelled owned process is bound to the first torch it sees.
    torch = _torch()
    pipeline = _Pipeline(limit=4)
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp, negative_prompt=NEGATIVE),
        pipeline_loader=lambda *_args, **_kwargs: pipeline,
        torch_loader=lambda: torch,
    )

    with pytest.raises(LocalEditorError, match="negative prompt exceeds") as caught:
        backend.edit_batch((EditorWorkItem(make_request()),))

    assert caught.value.code == "setup_required"
    assert pipeline.calls == [] and not pipeline.offloaded
    assert backend._pipeline is None and backend._torch is None
    fitting = SdxlDiffusersBackend(
        replace(backend.config, negative_prompt="blurry"),
        pipeline_loader=lambda *_args, **_kwargs: _Pipeline(limit=4),
        torch_loader=lambda: torch,
    )
    assert fitting._load()[0].offloaded
    fitting.unload()


def test_worker_launch_reconstructs_the_negative_prompt(project_tmp: Path) -> None:
    config = backend_config(project_tmp, negative_prompt=NEGATIVE)
    wire = json.loads(json.dumps({**asdict(config), "project_root": str(project_tmp)}, default=str))
    wire["project_root"] = Path(wire["project_root"])
    wire["snapshot_path"] = Path(wire["snapshot_path"])
    assert make_sdxl_backend_config(**wire).negative_prompt == NEGATIVE


def test_a_reference_route_requires_a_position_indexed_projection() -> None:
    # An editor that receives references must be told which input image is which; the
    # SDXL CLIP projection has no indexed form, so references on that route are refused.
    payload = _dev_payload()
    payload["editor"]["openai_images_routes"]["sdxl-images-edit"]["max_reference_images"] = 1
    with pytest.raises(ValueError, match="position-indexed prompt projection"):
        RuntimeSettings.model_validate(payload)
