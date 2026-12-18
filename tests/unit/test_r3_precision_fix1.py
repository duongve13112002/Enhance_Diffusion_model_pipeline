"""Fix-round replays: CPU flags and labelled loaders, never selected model/GPU calls."""

from __future__ import annotations

import json
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import torch
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import cli, editor_safetensors
from image_correction.config import (
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    ConfigurationError,
    SegmentationSettings,
    UniqueKeySafeLoader,
    load_runtime_settings,
)
from image_correction.embedding_families import qwen3_prompt_identity
from image_correction.local_editor import LocalEditorError, SdxlDiffusersBackend
from image_correction.paths import ProjectPaths
from image_correction.resource_envelope import HostMemory
from image_correction.resources import (
    configured_tf32,
    read_tf32,
    tf32_environment,
    torch_tf32_scope,
    validate_device_dtype,
)
from image_correction.reviewed_placement import _configured_sam_provenance
from image_correction.sam3_adapter import (
    Sam3AdapterConfig,
    Sam3AdapterError,
    TransformersSam3RuntimeLoader,
)
from image_correction.sam3_contracts import SamProvenance
from tests.support.precision import (
    configured_cudnn,
    precision_backends,
    preserved_real_torch_precision,
)
from tests.support.source_root import source_environment, source_root
from tests.support.tracked_configs import tracked_configs
from tests.unit import test_knowledge_auto_bundle_service as fixture
from tests.unit.test_local_editor import backend_config, make_request
from tests.unit.test_r3_precision import ROOT, fixture_snapshot


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("mismatch", [False, True])
def test_managed_sam_review_replay_matches_only_configured_policy(
    enabled: bool,
    mismatch: bool,
) -> None:
    from tests.unit.test_support_assembly import (
        NATIVE_ONLY_PRESERVATION,
        SamExecutor,
        _approved,
        _mask,
        _request,
        assemble_correction_pipeline_input,
    )

    segmentation = SimpleNamespace(
        artifact_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        device="cpu",
        dtype="float32",
        allow_tf32=enabled,
    )
    expected = _configured_sam_provenance(segmentation)
    assert expected is not None and expected.tf32 == configured_tf32(enabled)

    class Executor(SamExecutor):
        def response_for(self, work_item: Any) -> Any:
            response = super().response_for(work_item)
            actual = expected.model_copy(
                update={"tf32": configured_tf32(not enabled if mismatch else enabled)}
            )
            return response.model_copy(update={"provenance": actual})

    executor = Executor((_mask((1, 1, 5, 6)),))
    request = replace(_request(editor_seed=1), expected_sam_provenance=expected)
    request = _approved(request, executor)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status == ("needs_review" if mismatch else "ready")
    assert work.support_reason_code == ("sam_provenance_mismatch" if mismatch else None)


def test_precision_identity_omission_refuses_at_construction() -> None:
    with pytest.raises(TypeError, match="allow_tf32"):
        qwen3_prompt_identity(
            instruction="test", dtype="float32", max_length_tokens=512, dimensions=3
        )  # type: ignore[call-arg]
    payload = yaml.safe_load(
        (ROOT / "configs/services/sam3.example.yaml").read_text(encoding="utf-8")
    )["segmentation"]
    # Offline loading is safety-bound in source, not a profile key; a setting may not be omitted.
    with pytest.raises(ValidationError, match="Extra inputs"):
        SegmentationSettings.model_validate(payload | {"local_files_only": True})
    payload.pop("allow_tf32")
    with pytest.raises(ValidationError, match="allow_tf32"):
        SegmentationSettings.model_validate(payload)
    provenance = SamProvenance(
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cpu",
        dtype="float32",
        tf32=configured_tf32(False),
    ).model_dump()
    provenance.pop("tf32")
    with pytest.raises(ValidationError, match="tf32"):
        SamProvenance.model_validate(provenance)
    provenance["tf32"] = {"cuda_matmul_allow_tf32": False, "cudnn_allow_tf32": False}
    with pytest.raises(ValidationError, match="TF32"):
        SamProvenance.model_validate(provenance)


async def test_true_tf32_index_build_and_auto_bundle_freeze_agree(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    original = fixture._runtime

    def runtime(*args: Any, **kwargs: Any) -> Any:
        value = original(*args, **kwargs)
        managed = value.managed_embedding
        assert managed is not None
        return replace(value, managed_embedding=managed.model_copy(update={"allow_tf32": True}))

    monkeypatch.setattr(fixture, "_runtime", runtime)

    class Embedding(fixture._KeywordEmbedding):
        async def service_info(self) -> Any:
            identity = await super().service_info()
            return identity.model_copy(update={"allow_tf32": True})

    async with fixture._service(project_root, project_tmp, embedding=Embedding()) as env:
        identity = await env.service._require_embedding_identity()
        assert identity.allow_tf32 is True
        # _service ran the real index build and activation with a labelled embedding double.
        bundle = await env.service.freeze_auto_bundle(
            fixture._request(),
            principal_id=fixture.SERVICE_PRINCIPAL_ID,
        )
        assert bundle.status == "ready"
        assert bundle.threshold_set.embedding_identity == identity
        assert (await env.service.get_index_status()).active_revision == bundle.snapshot_id


def native_torch(supported: bool, events: list[str]) -> Any:
    @contextmanager
    def selected(device: str) -> Any:
        assert device == "cuda:3"
        events.append("select:3")
        try:
            yield
        finally:
            events.append("restore-device")

    def native(*, including_emulation: bool) -> bool:
        assert including_emulation is False
        events.append("native-probe")
        return supported

    return SimpleNamespace(
        bfloat16=torch.bfloat16,
        float32=torch.float32,
        float16=torch.float16,
        nn=torch.nn,
        cuda=SimpleNamespace(
            device=selected,
            is_bf16_supported=native,
            is_available=lambda: True,
            device_count=lambda: 4,
            # B3 allocator cap (SDXL and SAM 3): an empty 8 GiB device with 7.5 GiB free.
            memory_allocated=lambda _index: 0,
            get_device_properties=lambda _index: SimpleNamespace(total_memory=8 << 30),
            set_per_process_memory_fraction=lambda _fraction, _index: events.append("fraction"),
            mem_get_info=lambda _index: (15 << 29, 8 << 30),
        ),
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: None),
        backends=precision_backends(),
    )


@pytest.mark.parametrize(
    "route", ["sdxl", "sam", "flux", "qwen", "embedding-qwen", "embedding-gemma", "weellm"]
)
@pytest.mark.parametrize("supported", [False, True])
def test_native_bf16_admission_all_loader_routes_before_load(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    supported: bool,
) -> None:
    events: list[str] = []
    fake = native_torch(supported, events)

    def pipeline_loader(*_args: Any, **_kwargs: Any) -> Any:
        events.append("load")
        return SimpleNamespace(
            vae=SimpleNamespace(disable_tiling=lambda: None, disable_slicing=lambda: None),
            text_encoder=SimpleNamespace(lm_head=None),
            to=lambda _device: None,
            eval=lambda: None,
        )

    if route == "sdxl":
        manifest, directory = fixture_snapshot(tmp_path, "fp16")
        config = backend_config(
            tmp_path,
            snapshot_path=directory,
            dtype="bfloat16",
            gpu_id=3,
            artifact_manifest_path="configs/manifest.json",
            artifact_manifest_sha256=manifest.sha256,
            enable_model_cpu_offload=False,
            enable_vae_tiling=False,
            enable_vae_slicing=False,
        )
        backend = SdxlDiffusersBackend(
            config, pipeline_loader=pipeline_loader, torch_loader=lambda: fake
        )
        call = backend.load
    elif route == "sam":
        config_sam = Sam3AdapterConfig(
            snapshot_path=tmp_path,
            device="cuda:3",
            dtype="bfloat16",
            attention_backend="sdpa",
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            max_response_bytes=128 * 1024 * 1024,
            vram_budget_bytes=3 << 30,
            vram_reserve_bytes=1 << 30,
            ram_budget_bytes=4 << 30,
        )
        factory = SimpleNamespace(from_pretrained=pipeline_loader)

        def call() -> Any:
            return TransformersSam3RuntimeLoader(
                processor_class=factory,
                model_class=factory,
                torch_module=fake,
                host_probe=lambda: HostMemory(16 << 30, 8 << 30),
            )(config_sam)
    elif route in ("flux", "qwen"):
        from tests.unit.test_editor_safetensors import _package

        backend_id = "flux2_klein_native_mask" if route == "flux" else "qwen_image_2_1"
        selection = _package(tmp_path, backend_id, "complete_diffusers_snapshot", monkeypatch)
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
            monkeypatch.setenv(name, "1")
        diffusers = SimpleNamespace(
            **{
                name: SimpleNamespace(from_pretrained=pipeline_loader)
                for name in ("Flux2KleinInpaintPipeline", "QwenImage21Pipeline")
            }
        )
        import_module = editor_safetensors.importlib.import_module
        monkeypatch.setattr(
            editor_safetensors.importlib,
            "import_module",
            lambda name: (
                fake
                if name == "torch"
                else diffusers
                if name == "diffusers"
                else import_module(name)
            ),
        )
        monkeypatch.setattr(editor_safetensors, "verify_pinned_diffusers", lambda _module: None)
        config_package = SimpleNamespace(
            project_root=tmp_path,
            safetensors_package_json=selection.model_dump_json(),
            dtype="bfloat16",
            device="cuda",
            gpu_id=3,
            allow_tf32=False,
            ram_budget_bytes=100 << 30,
            vram_budget_bytes=100 << 30,
            vram_reserve_bytes=0,
            enable_vae_tiling=False,
            enable_vae_slicing=False,
        )

        def call() -> Any:
            return editor_safetensors.load_safetensors_pipeline(config_package, backend_id)
    elif route.startswith("embedding"):
        from image_correction import (
            embedding_gemma2_backend as gemma,
        )
        from image_correction import (
            qwen_embedding_backend as qwen,
        )

        module = gemma if route.endswith("gemma") else qwen
        settings_value = SimpleNamespace(
            dtype="bfloat16",
            dimensions=768 if module is gemma else 1024,
            max_length_tokens=512,
            modalities=("text",),
            attention_implementation="sdpa",
        )
        libraries = SimpleNamespace(
            torch=fake,
            transformers_version=module.EMBEDDINGGEMMA2_TRANSFORMERS_VERSION
            if module is gemma
            else module.QWEN3_EMBEDDING_TRANSFORMERS_VERSION,
            torch_version=module.EMBEDDINGGEMMA2_TORCH_VERSION_PREFIX
            if module is gemma
            else module.QWEN3_EMBEDDING_TORCH_VERSION_PREFIX,
        )

        def call() -> Any:
            return module._validate_libraries(
                libraries, settings_value, SimpleNamespace(torch_device="cuda:3", inventory_id=3)
            )
    else:
        from image_correction.resources import exact_weellm_dtype

        def resolver(_device: str, dtype: Any) -> Any:
            events.append("resolver")
            return dtype

        def call() -> Any:
            return exact_weellm_dtype(
                SimpleNamespace(_resolve_dtype=resolver), "cuda:3", fake.bfloat16, fake
            )

    if supported:
        call()
        assert "native-probe" in events
        if route in ("sdxl", "sam", "flux", "qwen"):
            assert events.index("native-probe") < events.index("load")
        if route in ("sdxl", "sam"):
            # B3 (decision 366(3)): the allocator fraction is set before any weight loads.
            assert events.index("fraction") < events.index("load")
    else:
        with pytest.raises(
            (RuntimeError, LocalEditorError, Sam3AdapterError), match="native bfloat16"
        ):
            call()
        assert "load" not in events and "resolver" not in events
    assert events.count("select:3") == events.count("restore-device")


@given(
    st.booleans(),
    st.one_of(
        st.none(),
        st.text(alphabet=st.characters(blacklist_characters="\x00", blacklist_categories=("Cs",))),
    ),
    st.one_of(
        st.none(),
        st.text(alphabet=st.characters(blacklist_characters="\x00", blacklist_categories=("Cs",))),
    ),
)
@settings(max_examples=60)
def test_tf32_override_validator_property(
    enabled: bool, torch_override: str | None, nvidia_override: str | None
) -> None:
    valid = (
        torch_override in (None, "0", "1")
        and nvidia_override in (None, "0", "1")
        and (enabled or "1" not in (torch_override, nvidia_override))
        and (not enabled or nvidia_override != "0")
    )
    with pytest.MonkeyPatch.context() as patch:
        for name, value in (
            ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", torch_override),
            ("NVIDIA_TF32_OVERRIDE", nvidia_override),
        ):
            patch.delenv(name, raising=False) if value is None else patch.setenv(name, value)
        if valid:
            assert tf32_environment(enabled) == {
                "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": torch_override,
                "NVIDIA_TF32_OVERRIDE": nvidia_override,
            }
        else:
            with pytest.raises(RuntimeError):
                tf32_environment(enabled)


@pytest.mark.parametrize(
    "enabled,torch_override,nvidia_override,admitted",
    [
        (False, None, None, True),
        (True, None, None, True),
        (False, "1", None, False),
        (False, None, "1", False),
        (True, None, "0", False),
        (True, "1", "1", True),
        (False, "0", "0", True),
        (True, "1", "0", False),
    ],
)
def test_fresh_process_tf32_overrides_are_refused_or_recorded(
    enabled: bool,
    torch_override: str | None,
    nvidia_override: str | None,
    admitted: bool,
) -> None:
    # Fresh CPU Torch flags only; inherited override is checked before Torch import.
    code = f"""
import pathlib, json, logging, image_correction
expected = pathlib.Path({str(source_root())!r}) / 'image_correction'
assert pathlib.Path(image_correction.__file__).resolve().parent == expected
from image_correction.resources import tf32_environment, torch_tf32_scope
try:
    environment = tf32_environment({enabled!r})
except RuntimeError:
    print(json.dumps({{"admitted": False}}))
else:
    import torch
    from image_correction.resources import initialize_owned_torch_precision
    initialize_owned_torch_precision(({enabled!r},), "cli", torch=torch)
    class Capture(logging.Handler):
        def emit(self, record):
            if hasattr(record, 'tf32_environment'):
                print(json.dumps({{"admitted": True,
                    "environment": record.tf32_environment, "tf32": record.tf32}}))
    logger = logging.getLogger('image_correction.resources')
    logger.setLevel(logging.INFO)
    logger.addHandler(Capture())
    with torch_tf32_scope(torch, {enabled!r}): pass
"""
    environment = source_environment()
    for name, value in (
        ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", torch_override),
        ("NVIDIA_TF32_OVERRIDE", nvidia_override),
    ):
        environment.pop(name, None)
        if value is not None:
            environment[name] = value
    result = subprocess.run(
        [sys.executable, "-B", "-s", "-X", "faulthandler", "-c", code],
        env=environment,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    observed = json.loads(result.stdout)
    assert observed["admitted"] is admitted
    if admitted:
        assert observed["environment"] == {
            "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": torch_override,
            "NVIDIA_TF32_OVERRIDE": nvidia_override,
        }
        assert observed["tf32"] == configured_tf32(enabled)


@pytest.fixture
def restored_real_selectors():
    # The boolean allow_tf32 and legacy matmul setters cannot put back an "ieee" or "none"
    # selector exactly; the process-wide selectors outlive the test in the same worker and
    # every later owned-precision baseline check would see them.
    with preserved_real_torch_precision():
        yield


@pytest.mark.usefixtures("restored_real_selectors")
@pytest.mark.parametrize("baseline", ["highest", "high", "medium"])
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("failure", [False, True])
def test_real_cpu_scope_restores_exact_matmul_mode_and_cudnn(
    baseline: str, enabled: bool, failure: bool
) -> None:
    original = torch.get_float32_matmul_precision(), read_tf32(torch)[1]
    try:
        torch.set_float32_matmul_precision(baseline)
        torch.backends.cudnn.allow_tf32 = enabled  # Explicit test-owned baseline.
        with (
            pytest.raises(KeyboardInterrupt) if failure else nullcontext(),
            torch_tf32_scope(torch, enabled),
        ):
            from image_correction.resources import TorchPrecisionError, _legacy_matmul_observation

            if _legacy_matmul_observation(torch)[0] == "value":
                with torch_tf32_scope(torch, enabled):
                    assert read_tf32(torch) == (enabled, enabled)
            else:
                with (
                    pytest.raises(TorchPrecisionError, match="overlapping"),
                    torch_tf32_scope(torch, enabled),
                ):
                    pytest.fail("unobservable joining baseline admitted")
            if failure:
                raise KeyboardInterrupt("test-only cancellation")
        assert torch.get_float32_matmul_precision() == baseline
        assert read_tf32(torch)[1] is enabled
    finally:
        torch.set_float32_matmul_precision(original[0])
        torch.backends.cudnn.allow_tf32 = original[1]


@pytest.mark.parametrize("failure", ["variant", "digest", "disk"])
def test_sdxl_load_rechecks_selected_manifest_before_pipeline(tmp_path: Path, failure: str) -> None:
    manifest, directory = fixture_snapshot(tmp_path, "fp16")
    calls: list[Any] = []
    if failure == "disk":
        (directory / "unet/diffusion_pytorch_model.fp16.safetensors").write_bytes(b"tampered")
    config = backend_config(
        tmp_path,
        snapshot_path=directory,
        weights_variant="none" if failure == "variant" else "fp16",
        artifact_manifest_path="configs/manifest.json",
        artifact_manifest_sha256="a" * 64 if failure == "digest" else manifest.sha256,
        device="cpu",
        gpu_id=None,
        dtype="float32",
        enable_model_cpu_offload=False,
    )
    backend = SdxlDiffusersBackend(
        config,
        pipeline_loader=lambda *args, **kwargs: calls.append(args),
        torch_loader=lambda: torch,
    )
    with pytest.raises(LocalEditorError, match="setup"):
        backend.load()
    assert calls == []


@pytest.mark.parametrize("variant", ["fp16", "none"])
@pytest.mark.parametrize("stored", ["float16", "bfloat16", "float32", "mixed"])
@pytest.mark.parametrize("compute", ["float16", "bfloat16", "float32"])
def test_sdxl_cast_evidence_uses_header_not_variant_suffix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    variant: str,
    stored: str,
    compute: str,
) -> None:
    from safetensors.torch import save_file

    from image_correction.model_artifacts import load_artifact_manifest

    manifest, directory = fixture_snapshot(tmp_path, variant)
    files = []
    for item in manifest.files:
        target = directory / item.filename
        if item.filename.endswith(".safetensors"):
            selected_dtype = (
                ("float32" if item.filename.startswith("vae/") else "float16")
                if stored == "mixed"
                else stored
            )
            save_file(
                {"test_weight": torch.zeros(1, dtype=getattr(torch, selected_dtype))}, str(target)
            )
        import hashlib

        data = target.read_bytes()
        files.append(replace(item, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data)))
    manifest = replace(manifest, files=tuple(files))
    (tmp_path / "configs/manifest.json").write_text(
        json.dumps(manifest.as_dict()), encoding="utf-8"
    )
    (directory / ".artifact-manifest.json").write_text(
        json.dumps(manifest.as_dict()), encoding="utf-8"
    )
    assert (
        load_artifact_manifest(ProjectPaths(tmp_path), "configs/manifest.json").sha256
        == manifest.sha256
    )
    fake = native_torch(True, [])
    # The admission double targets cuda:3; placement is a labelled no-op.
    backend = SdxlDiffusersBackend(
        backend_config(
            tmp_path,
            snapshot_path=directory,
            gpu_id=3,
            dtype=compute,
            weights_variant=variant,
            artifact_manifest_path="configs/manifest.json",
            artifact_manifest_sha256=manifest.sha256,
            enable_model_cpu_offload=False,
            enable_vae_tiling=False,
            enable_vae_slicing=False,
        ),
        pipeline_loader=lambda *args, **kwargs: SimpleNamespace(
            vae=SimpleNamespace(), to=lambda device: None
        ),
        torch_loader=lambda: fake,
    )
    backend.load()
    backend._precision = configured_tf32(False)
    result = backend._result(make_request(), Image.new("RGB", (8, 6)))
    precision = result.provenance.execution_precision
    assert precision.compute_dtype == compute
    expected_stored = ("float16", "float32") if stored == "mixed" else (stored,)
    assert precision.stored_dtypes == expected_stored
    assert precision.weights_cast is any(dtype != compute for dtype in expected_stored)


def test_unknown_stored_dtype_is_explicit_unknown(tmp_path: Path) -> None:
    backend = SdxlDiffusersBackend(backend_config(tmp_path))
    backend._precision = configured_tf32(False)
    result = backend._result(make_request(), Image.new("RGB", (8, 6)))
    assert result.provenance.execution_precision.stored_dtypes is None
    assert result.provenance.execution_precision.weights_cast is None


@given(
    st.sampled_from(["allow_tf32", "dtype", "weights_variant", "artifact_manifest_sha256"]),
    st.booleans(),
)
def test_yaml_duplicates_are_rejected_before_validation_property(
    key: str, conflicting: bool
) -> None:
    text = (
        f"local: &selected\n  {key}: false\n"
        f"  {key}: {'true' if conflicting else 'false'}\n"
        "local_services:\n  editor: *selected\n"
    )
    with pytest.raises(yaml.YAMLError, match="duplicate"):
        yaml.load(text, Loader=UniqueKeySafeLoader)


def test_yaml_duplicate_replay_at_actual_loader(tmp_path: Path) -> None:
    path = tmp_path / "configs/duplicate.yaml"
    path.parent.mkdir()
    text = (ROOT / "configs/dev.yaml").read_text(encoding="utf-8")
    text = text.replace("    allow_tf32: false", "    allow_tf32: true\n    allow_tf32: false", 1)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigurationError) as error:
        load_runtime_settings(path, tmp_path)
    assert isinstance(error.value.__cause__, yaml.YAMLError)


def test_all_changed_profiles_have_one_precision_source() -> None:
    profiles = [
        "dev.yaml",
        "external-editor.example.yaml",
        "flux2-klein-native-mask.example.yaml",
        "qwen-image-2-1.example.yaml",
        "r1-c06-three-route-evaluation.example.yaml",
        "r1-private-flux-evaluation.example.yaml",
    ]
    for profile in profiles:
        text = (ROOT / "configs" / profile).read_text(encoding="utf-8")
        payload = yaml.load(text, Loader=UniqueKeySafeLoader)
        assert payload["editor"]["local"]["allow_tf32"] is False
        changed = yaml.load(
            text.replace("    allow_tf32: false", "    allow_tf32: true", 1),
            Loader=UniqueKeySafeLoader,
        )
        assert changed["editor"]["local"]["allow_tf32"] is True
    # Sweep all tracked profiles and examples, including the attempt-1 additions.
    for path in tracked_configs(ROOT, "*.yaml"):
        if not path.name.endswith(".local.yaml"):
            yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader)


@pytest.mark.parametrize("snapshot", [SDXL_INPAINT_MODEL_SNAPSHOT_PATH, "./models/editors/custom"])
def test_cli_bootstrap_review_replay_propagates_selected_artifact(
    monkeypatch: pytest.MonkeyPatch,
    snapshot: str,
) -> None:
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpainting",
        weights_variant="none",
        artifact_manifest_path="./configs/custom-none.json",
        artifact_manifest_sha256="a" * 64,
        model_snapshot_path=snapshot,
    )
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(ROOT),
        settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
    )
    monkeypatch.setattr(cli, "_require_project_environment", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *args, **kwargs: resolved)
    calls = []

    def verify(
        paths: Any,
        *,
        snapshot_path: str,
        weights_variant: str,
        manifest_path: str,
        manifest_sha256: str,
    ) -> Path:
        calls.append((snapshot_path, weights_variant, manifest_path, manifest_sha256))
        return ROOT / snapshot_path

    monkeypatch.setattr(cli, "verify_sdxl_inpaint_snapshot", verify)
    assert (
        cli._editor_bootstrap(
            SimpleNamespace(
                config="configs/dev.yaml",
                project_root=str(ROOT),
                download=False,
                use_hf_token=False,
            )
        )
        == 0
    )
    assert calls == [(snapshot, "none", "./configs/custom-none.json", "a" * 64)]


@pytest.mark.parametrize("enabled", [False, True])
def test_sam_service_advertised_identity_agrees_with_preview_factory(
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    from image_correction import sam3_service

    payload = yaml.safe_load(
        (ROOT / "configs/services/sam3.example.yaml").read_text(encoding="utf-8")
    )["segmentation"]
    payload["allow_tf32"] = enabled
    segmentation = SegmentationSettings.model_validate(payload)
    resolved = SimpleNamespace(settings=SimpleNamespace(segmentation=segmentation))
    monkeypatch.setattr(
        sam3_service, "verify_sam3_snapshot", lambda _resolved: ROOT / "models/test-sam"
    )
    # Capture construction only; no worker, scheduler, or process is started.
    monkeypatch.setattr(
        sam3_service,
        "Sam3ManagedService",
        lambda config, factory, *, provenance, counts_worker_loads: provenance,
    )
    assert sam3_service.sam3_service_from_settings(resolved) == _configured_sam_provenance(
        segmentation
    )


def test_concurrency_qualifier_binds_nondefault_selected_artifact(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.unit import test_editor_concurrency_smoke as fixture

    base_fixture = sys.modules[fixture._successful_run.__module__]
    original_resolved = base_fixture._resolved

    def configured(path: Path) -> Any:
        resolved, snapshot = original_resolved(path)
        local = resolved.settings.editor.local
        resolved.settings.editor.local = local.model_copy(
            update={
                "weights_variant": "none",
                "artifact_manifest_path": "./configs/custom-none.json",
                "artifact_manifest_sha256": "a" * 64,
            }
        )
        return resolved, snapshot

    monkeypatch.setattr(base_fixture, "_resolved", configured)
    original_run = fixture.run_sdxl_editor_service_concurrency_smoke
    calls: list[Any] = []

    def run(resolved: Any, *args: Any, **kwargs: Any) -> Any:
        local = resolved.settings.editor.local

        def verify(
            paths: Any,
            *,
            snapshot_path: str,
            weights_variant: str,
            manifest_path: str,
            manifest_sha256: str,
        ) -> Path:
            calls.append((snapshot_path, weights_variant, manifest_path, manifest_sha256))
            return project_tmp / "models/editors/snapshot"

        monkeypatch.setattr(fixture.concurrency_smoke, "verify_sdxl_inpaint_snapshot", verify)
        result = original_run(resolved, *args, **kwargs)
        assert calls == [
            (local.model_snapshot_path, "none", "./configs/custom-none.json", "a" * 64)
        ]
        return result

    monkeypatch.setattr(fixture, "run_sdxl_editor_service_concurrency_smoke", run)
    fixture._run_fake_gate(project_tmp, monkeypatch)


def test_canonical_downloader_refuses_alternate_selected_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpainting",
        weights_variant="none",
        artifact_manifest_path="./configs/custom-none.json",
        artifact_manifest_sha256="a" * 64,
        model_snapshot_path="./models/editors/custom",
    )
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(ROOT),
        settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
    )
    monkeypatch.setattr(cli, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *args: resolved)
    resolved.settings.require_model_setup = lambda: SimpleNamespace(
        download_missing=True, allow_network=True
    )
    monkeypatch.setattr(
        cli,
        "bootstrap_sdxl_inpaint_snapshot",
        lambda *args, **kwargs: pytest.fail("wrong identity must refuse before downloader"),
    )
    assert (
        cli._editor_bootstrap(
            SimpleNamespace(
                config="configs/dev.yaml", project_root=str(ROOT), download=True, use_hf_token=False
            )
        )
        == 2
    )


@given(
    st.sampled_from(["float16", "bfloat16", "float32"]),
    st.sets(st.sampled_from(["float16", "bfloat16", "float32"]), min_size=1),
    st.booleans(),
)
def test_weight_cast_evidence_validator_property(
    compute: str, stored: set[str], reported: bool
) -> None:
    from image_correction.editor_contracts import TorchExecutionPrecision

    payload = {
        "compute_dtype": compute,
        "stored_dtypes": tuple(sorted(stored)),
        "weights_cast": reported,
        "tf32": configured_tf32(False),
    }
    if reported is any(dtype != compute for dtype in stored):
        assert TorchExecutionPrecision.model_validate(payload).weights_cast is reported
    else:
        with pytest.raises(ValidationError, match="weights_cast"):
            TorchExecutionPrecision.model_validate(payload)


def test_precision_merge_conflict_refuses_and_unrelated_merge_override_stays() -> None:
    with pytest.raises(yaml.YAMLError, match="conflicting"):
        yaml.load(
            "base: &b {allow_tf32: false}\nlocal: {<<: *b, allow_tf32: true}",
            Loader=UniqueKeySafeLoader,
        )
    payload = yaml.load(
        "base: &b {allow_cloud: false}\nlocal: {<<: *b, allow_cloud: true}",
        Loader=UniqueKeySafeLoader,
    )
    assert payload["local"]["allow_cloud"] is True


@given(st.one_of(st.booleans(), st.none(), st.integers(), st.text()), st.sampled_from([0, 3]))
def test_native_bf16_validator_requires_strict_selected_device_proof(
    proof: object,
    gpu: int,
) -> None:
    selected: list[str] = []

    def device(value: str) -> Any:
        selected.append(value)
        return nullcontext()

    def native(*, including_emulation: bool) -> object:
        assert including_emulation is False
        return proof

    fake = SimpleNamespace(cuda=SimpleNamespace(device=device, is_bf16_supported=native))
    if proof is True:
        validate_device_dtype(fake, f"cuda:{gpu}", "bfloat16")
    else:
        with pytest.raises(RuntimeError, match="native bfloat16"):
            validate_device_dtype(fake, f"cuda:{gpu}", "bfloat16")
    assert selected == [f"cuda:{gpu}"]


def test_candidate_and_sam_environment_observations_refuse_contradictions() -> None:
    from image_correction.editor_contracts import TorchExecutionPrecision
    from image_correction.sam3_contracts import SamResponse

    environment = {"TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": "1", "NVIDIA_TF32_OVERRIDE": None}
    with pytest.raises(ValidationError, match="environment"):
        TorchExecutionPrecision(
            compute_dtype="float32",
            stored_dtypes=None,
            weights_cast=None,
            tf32=configured_tf32(False),
            tf32_environment=environment,
        )
    provenance = SamProvenance(
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cpu",
        dtype="float32",
        tf32=configured_tf32(False),
    )
    with pytest.raises(ValidationError, match="environment"):
        SamResponse(
            request_id="request",
            image_id="image",
            results=(),
            provenance=provenance,
            tf32_environment=environment,
        )
    assert (
        TorchExecutionPrecision(
            compute_dtype="float32",
            stored_dtypes=None,
            weights_cast=None,
            tf32=configured_tf32(True),
            tf32_environment=environment,
            precision_owner={
                "schema_version": "torch-owned-cudnn-v1",
                "process_id": 1,
                "policy": True,
                "owner_id": "0" * 32,
                "entrypoint": "cli",
            },
        ).tf32_environment
        == environment
    )


def test_conflicting_environment_refuses_before_torch_or_model_loader(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "1")
    backend = SdxlDiffusersBackend(
        backend_config(tmp_path, allow_tf32=False),
        torch_loader=lambda: pytest.fail("Torch initialization must not run"),
    )
    with pytest.raises(LocalEditorError):
        backend.load()
    config = Sam3AdapterConfig(
        snapshot_path=tmp_path,
        device="cpu",
        dtype="float32",
        attention_backend="sdpa",
        allow_tf32=False,
        instance_threshold=0.5,
        mask_threshold=0.5,
        max_response_bytes=128 * 1024 * 1024,
        ram_budget_bytes=4 << 30,
    )
    loader = TransformersSam3RuntimeLoader(
        processor_class=SimpleNamespace(), model_class=SimpleNamespace()
    )
    with pytest.raises(RuntimeError, match="override"):
        loader(config)


@pytest.mark.parametrize("digest", [None, False, "", "A" * 64, "a" * 63])
def test_sdxl_verifier_refuses_missing_or_malformed_selected_digest_before_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    digest: Any,
) -> None:
    from image_correction import editor_artifacts

    monkeypatch.setattr(
        editor_artifacts,
        "load_artifact_manifest",
        lambda *args: pytest.fail("invalid digest must refuse before artifact reads"),
    )
    with pytest.raises(editor_artifacts.SdxlArtifactError):
        editor_artifacts.verify_sdxl_inpaint_snapshot(
            ProjectPaths(tmp_path),
            weights_variant="fp16",
            manifest_path="configs/manifest.json",
            manifest_sha256=digest,
        )


def test_environment_change_cannot_publish_stale_precision_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", raising=False)
    monkeypatch.delenv("NVIDIA_TF32_OVERRIDE", raising=False)
    with configured_cudnn(torch, False):
        baseline = torch.get_float32_matmul_precision(), read_tf32(torch)
        with (
            pytest.raises(RuntimeError, match="environment changed"),
            torch_tf32_scope(torch, False),
        ):
            # Still compatible with false, but different from the recorded entry observation.
            monkeypatch.setenv("NVIDIA_TF32_OVERRIDE", "0")
        assert (torch.get_float32_matmul_precision(), read_tf32(torch)) == baseline
