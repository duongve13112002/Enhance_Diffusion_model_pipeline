from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.local_editor import (
    SDXL_BACKEND_ID,
    SDXL_MODEL_ID,
    SDXL_RUNTIME_REVISION,
    EditorBackendRegistry,
    EditorWorkItem,
    LocalEditorError,
    SdxlBackendConfig,
    SdxlDiffusersBackend,
    SdxlRawInferenceItem,
    _request_seed,
    request_prompt_text,
    sdxl_native_prompt,
)
from tests.config_factories import make_sdxl_backend_config
from tests.support.precision import cuda_allocator_double, precision_backends


@pytest.fixture(autouse=True)
def injected_snapshot_verifier(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loader doubles exercise compute only; real manifest tests live in test_r3_precision."""
    from image_correction import editor_artifacts

    monkeypatch.setattr(
        editor_artifacts,
        "verify_sdxl_inpaint_snapshot",
        lambda _paths, *, snapshot_path, **_kwargs: snapshot_path,
    )


def fake_precision_backends() -> SimpleNamespace:
    """Labelled Torch global-state double for CPU loader/inference tests."""
    return precision_backends()


def png(width: int = 8, height: int = 6, *, color: int | tuple[int, int, int] = 255) -> bytes:
    mode = "L" if isinstance(color, int) else "RGB"
    image = Image.new(mode, (width, height), color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def image_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def image_payload(image_id: str, role: ImageRole, data: bytes) -> ImagePayload:
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def capabilities(
    *,
    backend_id: str = SDXL_BACKEND_ID,
    capability_id: str = "sdxl-cap",
    max_concurrent_requests: int = 2,
) -> EditorCapabilities:
    binding = CapabilityEvidenceBinding(
        evidence_id="sdxl-evidence",
        report_sha256="e" * 64,
        backend_id=backend_id,
        model_revision="115134f363124c53c7d878647567d04daf26e41e",
        runtime_revision=SDXL_RUNTIME_REVISION,
    )
    return EditorCapabilities(
        reference_manifest_required=False,
        capability_id=capability_id,
        backend_id=backend_id,
        provider_id="diffusers",
        model_id=SDXL_MODEL_ID,
        model_revision="115134f363124c53c7d878647567d04daf26e41e",
        runtime_revision=SDXL_RUNTIME_REVISION,
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.MICRO_BATCH,
        max_concurrent_requests=max_concurrent_requests,
        raw_candidate_output=True,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=binding,
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        concurrency_evidence=ConcurrencyEvidence(
            binding=binding,
            mode=ConcurrencyMode.MICRO_BATCH,
            observed_concurrent_requests=max_concurrent_requests,
        ),
    )


def make_request(
    request_id: str = "request-1",
    *,
    active_capabilities: EditorCapabilities | None = None,
    source_bytes: bytes | None = None,
    mask_bytes: bytes | None = None,
) -> EditRequest:
    source = image_payload(
        f"{request_id}-source", ImageRole.SOURCE, source_bytes or png(color=(1, 2, 3))
    )
    mask = image_payload(f"{request_id}-mask", ImageRole.NATIVE_MASK, mask_bytes or png(color=255))
    return EditRequest(
        request_id=request_id,
        plan_id=f"{request_id}-plan",
        plan_sha256="a" * 64,
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id=f"{request_id}-requirement",
                text="Add the approved detail.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id=f"{request_id}-preserve",
                text="Preserve unrelated content.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id=f"{request_id}-region",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=(f"{request_id}-requirement",),
                edit_ids=(f"{request_id}-edit",),
                source_sha256=source.descriptor.sha256,
                description="The approved local support.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id=f"{request_id}-edit",
                requirement_ids=(f"{request_id}-requirement",),
                region_ids=(f"{request_id}-region",),
                preservation_ids=(f"{request_id}-preserve",),
                change_instruction="Regenerate only the approved detail.",
            ),
        ),
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        native_mask=NativeMaskBinding(
            image=mask,
            region_ids=(f"{request_id}-region",),
            edit_ids=(f"{request_id}-edit",),
        ),
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=active_capabilities or capabilities(),
    )


def test_explicit_seed_overrides_deterministic_default_and_is_strictly_bounded() -> None:
    request = make_request()
    deterministic = _request_seed(request)
    explicit = EditRequest.model_validate(
        {**request.model_dump(mode="python"), "seed": 123_456_789}
    )

    assert _request_seed(explicit) == 123_456_789
    assert deterministic == _request_seed(request)
    for invalid in (True, -1, 0x8000_0000_0000_0000):
        with pytest.raises(ValueError, match="seed"):
            EditRequest.model_validate({**request.model_dump(mode="python"), "seed": invalid})


def test_non_default_sdxl_prompt_limit_rejects_before_model_load(project_tmp: Path) -> None:
    backend = SdxlDiffusersBackend(backend_config(project_tmp, max_prompt_characters=1_024))
    item = SdxlRawInferenceItem(
        prompt="x" * 1_025,
        source=Image.new("RGB", (8, 8)),
        mask=Image.new("L", (8, 8), 255),
        seed=1,
    )

    with pytest.raises(LocalEditorError, match="raw batch") as caught:
        backend.infer_raw_batch((item,))
    assert caught.value.code == "invalid_image"


def backend_config(root: Path, **updates: object) -> SdxlBackendConfig:
    snapshot = root / "models" / "editors" / "fixture"
    snapshot.mkdir(parents=True, exist_ok=True)
    values = {
        "project_root": root,
        "snapshot_path": snapshot,
        "allow_tf32": False,
        "weights_variant": "fp16",
        "artifact_manifest_path": (
            "./configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json"
        ),
        "artifact_manifest_sha256": (
            "df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"
        ),
        "device": "cuda",
        "dtype": "float16",
        "gpu_id": 0,
        "source_min_side": 1,
        "source_max_side": 32,
        "source_max_pixels": 512,
        "source_size_multiple": 1,
        "inference_steps": 4,
        "guidance_scale": 7.0,
        "strength": 0.9,
        "max_output_bytes": 1_000_000,
        "enable_model_cpu_offload": True,
        "enable_vae_tiling": True,
        "enable_vae_slicing": True,
    }
    values.update(updates)
    if values["device"] == "cuda":
        # B3: the dev profile's SDXL allocator budget and reserve (none on the CPU).
        values.setdefault("vram_budget_bytes", 7 << 30)
        values.setdefault("vram_reserve_bytes", 0)
    return make_sdxl_backend_config(**values)  # type: ignore[arg-type]


def failed_result(request: EditRequest, code: str = "future_failed") -> EditorResult:
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.FAILED,
        reason_codes=(code,),
    )


def completed_result(
    request: EditRequest, *, color: tuple[int, int, int] = (8, 9, 10)
) -> EditorResult:
    data = png(color=color)
    digest = hashlib.sha256(data).hexdigest()
    candidate = image_payload(f"{request.request_id}-candidate", ImageRole.CANDIDATE, data)
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=candidate,
        provenance=RawCandidateProvenance(
            provenance_id=f"{request.request_id}-provenance",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            raw_candidate_image_id=candidate.descriptor.image_id,
            raw_candidate_sha256=digest,
            raw_candidate_byte_count=len(data),
            raw_candidate_retained=True,
        ),
    )


def test_sdxl_uses_exact_loader_options_and_one_real_list_batch(project_tmp: Path) -> None:
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    fractions: list[tuple[float, int]] = []
    generators: list[SimpleNamespace] = []

    class Generator:
        def __init__(self, *, device: str) -> None:
            self.device = device
            self.seed = -1
            generators.append(self)  # type: ignore[arg-type]

        def manual_seed(self, seed: int) -> Generator:
            self.seed = seed
            return self

    class Vae:
        tiling = False
        slicing = False

        def enable_tiling(self) -> None:
            self.tiling = True

        def enable_slicing(self) -> None:
            self.slicing = True

    class Pipeline:
        def __init__(self) -> None:
            self.vae = Vae()
            self.offload: tuple[int | None, str] | None = None
            self.calls: list[dict[str, object]] = []

        def enable_model_cpu_offload(self, *, gpu_id: int | None, device: str) -> None:
            self.offload = (gpu_id, device)

        def __call__(self, **kwargs: object) -> object:
            self.calls.append(kwargs)
            prompts = kwargs["prompt"]
            assert isinstance(prompts, list)
            width = kwargs["width"]
            height = kwargs["height"]
            assert type(width) is int and type(height) is int
            size = (width, height)
            return SimpleNamespace(images=[Image.new("RGB", size, (9, 8, 7)) for _ in prompts])

    pipeline = Pipeline()

    def load(*args: object, **kwargs: object) -> Pipeline:
        calls.append((args, kwargs))
        return pipeline

    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        float16="torch.float16",
        Generator=Generator,
        cuda=cuda_allocator_double(fractions),
    )
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp),
        pipeline_loader=load,
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    requests = (make_request("request-1"), make_request("request-2"))

    results = backend.edit_batch(tuple(EditorWorkItem(request) for request in requests))

    assert len(results) == 2
    assert all(result.status is EditorResultStatus.COMPLETED for result in results)
    assert calls == [
        (
            (backend.config.snapshot_path,),
            {
                "variant": "fp16",
                "torch_dtype": "torch.float16",
                "local_files_only": True,
                "use_safetensors": True,
            },
        )
    ]
    assert len(pipeline.calls) == 1
    call = pipeline.calls[0]
    assert call["prompt"] == [
        "Add the approved detail. Regenerate only the approved detail.",
        "Add the approved detail. Regenerate only the approved detail.",
    ]
    assert len(call["image"]) == 2  # type: ignore[arg-type]
    assert len(call["mask_image"]) == 2  # type: ignore[arg-type]
    assert call["height"] == 6 and call["width"] == 8
    assert call["num_inference_steps"] == 4 and call["num_images_per_prompt"] == 1
    assert pipeline.offload == (0, "cuda")
    # B3: the caching allocator is capped to budget / device total before the pipeline loads.
    assert fractions == [(7 / 8, 0)]
    assert pipeline.vae.tiling and pipeline.vae.slicing
    assert [generator.device for generator in generators] == ["cuda:0", "cuda:0"]
    assert generators[0].seed != generators[1].seed


@pytest.mark.parametrize(("width", "height"), [(16, 8), (8, 16)])
def test_sdxl_source_size_preserves_landscape_and_portrait_geometry(
    project_tmp: Path, width: int, height: int
) -> None:
    calls: list[dict[str, object]] = []

    class Pipeline:
        vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)

        def enable_model_cpu_offload(self, **_kwargs: object) -> None:
            return None

        def __call__(self, **kwargs: object) -> object:
            calls.append(kwargs)
            return SimpleNamespace(images=[Image.new("RGB", (width, height), (4, 5, 6))])

    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        float16="fp16",
        Generator=lambda **_kwargs: SimpleNamespace(manual_seed=lambda _seed: object()),
        cuda=cuda_allocator_double(),
    )
    backend = SdxlDiffusersBackend(
        backend_config(
            project_tmp,
            source_min_side=8,
            source_max_side=16,
            source_max_pixels=128,
            source_size_multiple=8,
        ),
        pipeline_loader=lambda *_args, **_kwargs: Pipeline(),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    request = make_request(
        source_bytes=png(width, height, color=(1, 2, 3)),
        mask_bytes=png(width, height, color=255),
    )

    result = backend.edit_batch((EditorWorkItem(request),))[0]

    assert calls[0]["width"] == width and calls[0]["height"] == height
    assert result.candidate is not None
    assert result.candidate.descriptor.size == ImageSize(width=width, height=height)


@pytest.mark.parametrize(
    ("width", "height", "updates"),
    [
        (7, 8, {"source_min_side": 8}),
        (40, 8, {"source_max_side": 32}),
        (24, 24, {"source_max_pixels": 512}),
        (10, 8, {"source_size_multiple": 8}),
    ],
)
def test_sdxl_rejects_source_geometry_outside_trusted_envelope(
    project_tmp: Path, width: int, height: int, updates: dict[str, int]
) -> None:
    backend = SdxlDiffusersBackend(backend_config(project_tmp, **updates))
    request = make_request(
        source_bytes=png(width, height, color=(1, 2, 3)),
        mask_bytes=png(width, height, color=255),
    )

    with pytest.raises(LocalEditorError) as captured:
        backend.compatibility_key(request)

    assert captured.value.code == "invalid_image"


def test_sdxl_rejects_geometry_envelope_without_one_valid_canvas(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="geometry"):
        backend_config(
            project_tmp,
            source_min_side=9,
            source_max_side=16,
            source_max_pixels=100,
            source_size_multiple=16,
        )


def test_registry_accepts_test_only_future_backend_without_common_changes() -> None:
    future_capabilities = capabilities(backend_id="future_flux", capability_id="future-cap")
    request = make_request(active_capabilities=future_capabilities)

    class FutureBackend:
        backend_id = "future_flux"

        def compatibility_key(self, item: EditRequest) -> str:
            return item.capabilities.backend_id

        def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
            return tuple(failed_result(item.request) for item in work_items)

        def unload(self) -> None:
            return None

    registry = EditorBackendRegistry()
    registry.register(FutureBackend())

    result = registry.edit_batch((EditorWorkItem(request),))[0]

    assert result.request_id == request.request_id
    assert result.reason_codes == ("future_failed",)


def test_sdxl_rejects_decoded_mask_geometry_and_reports_oom(project_tmp: Path) -> None:
    bad_request = make_request(mask_bytes=png(7, 6, color=255))
    backend = SdxlDiffusersBackend(backend_config(project_tmp))
    with pytest.raises(LocalEditorError, match="geometry"):
        backend.compatibility_key(bad_request)

    class OomPipeline:
        vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)

        def enable_model_cpu_offload(self, **_kwargs: object) -> None:
            return None

        def __call__(self, **_kwargs: object) -> object:
            raise MemoryError("out of memory")

    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        float16="fp16",
        Generator=lambda **_kwargs: SimpleNamespace(manual_seed=lambda _seed: object()),
        cuda=cuda_allocator_double(),
    )
    oom = SdxlDiffusersBackend(
        backend_config(project_tmp),
        pipeline_loader=lambda *_args, **_kwargs: OomPipeline(),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    with pytest.raises(LocalEditorError) as captured:
        oom.edit_batch((EditorWorkItem(make_request()),))
    assert captured.value.code == "out_of_memory"


def test_sdxl_preserves_binary_mask_polarity_and_rejects_alpha_or_gray_values(
    project_tmp: Path,
) -> None:
    backend = SdxlDiffusersBackend(backend_config(project_tmp))
    partial = Image.new("L", (8, 6), 0)
    partial.putpixel((2, 3), 255)
    for mask in (png(color=0), png(color=255), image_bytes(partial)):
        _source, decoded = backend._decode_inputs(make_request(mask_bytes=mask))
        assert set(decoded.get_flattened_data()).issubset({0, 255})

    palette = Image.new("P", (8, 6), 0)
    palette.info["transparency"] = 0
    for image in (Image.new("RGBA", (8, 6), (255, 255, 255, 0)), palette):
        with pytest.raises(LocalEditorError) as captured:
            backend._decode_inputs(make_request(mask_bytes=image_bytes(image)))
        assert captured.value.code == "invalid_image"

    gray = png(color=128)
    with pytest.raises(LocalEditorError) as captured:
        backend._decode_inputs(make_request(mask_bytes=gray))
    assert captured.value.code == "invalid_mask"


def test_sdxl_native_prompt_names_targets_and_changes_but_not_preserved_content() -> None:
    request = make_request()
    protect = request.requirements[0].model_copy(
        update={
            "requirement_id": "protected",
            "text": "white ceramic mug",
            "disposition": RequirementDisposition.PROTECT,
        }
    )
    request = request.model_copy(update={"requirements": (*request.requirements, protect)})

    prompt = sdxl_native_prompt(request)

    assert prompt == "Add the approved detail. Regenerate only the approved detail."
    assert "white ceramic mug" not in prompt
    assert "Preserve" not in prompt
    assert sdxl_native_prompt(request) == prompt


def test_sdxl_rejects_a_prompt_the_text_encoder_would_truncate(project_tmp: Path) -> None:
    calls: list[object] = []

    class Tokenizer:
        model_max_length = 5

        def __call__(self, text: str, *, truncation: bool) -> dict[str, list[int]]:
            assert truncation is False
            return {"input_ids": list(range(len(text.split()) + 2))}

    class Pipeline:
        vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)
        tokenizer = Tokenizer()

        def enable_model_cpu_offload(self, **_kwargs: object) -> None:
            return None

        def __call__(self, **kwargs: object) -> object:
            calls.append(kwargs)
            raise AssertionError("inference must not run with a truncated prompt")

    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        float16="fp16",
        Generator=lambda **_kwargs: SimpleNamespace(manual_seed=lambda _seed: object()),
        cuda=cuda_allocator_double(),
    )
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp),
        pipeline_loader=lambda *_args, **_kwargs: Pipeline(),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    with pytest.raises(LocalEditorError) as captured:
        backend.edit_batch((EditorWorkItem(make_request()),))
    assert captured.value.code == "prompt_too_long"
    assert calls == []


def _cap_failure(project_tmp: Path, cuda: SimpleNamespace) -> LocalEditorError:
    loads: list[object] = []
    torch = SimpleNamespace(
        backends=fake_precision_backends(), float16="fp16", Generator=object, cuda=cuda
    )
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp),
        pipeline_loader=lambda *_args, **_kwargs: loads.append("load"),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    with pytest.raises(LocalEditorError) as captured:
        backend.edit_batch((EditorWorkItem(make_request()),))
    # The cap runs before the pipeline loader: a refused cap loads nothing.
    assert loads == []
    return captured.value


def test_sdxl_allocator_cap_failures_are_typed_editor_errors(project_tmp: Path) -> None:
    def probe_raises(_index: int) -> object:
        raise RuntimeError("CUDA error: invalid device ordinal")

    broken = cuda_allocator_double()
    broken.get_device_properties = probe_raises
    probe_failure = _cap_failure(project_tmp, broken)
    assert probe_failure.code == "setup_required"
    # The message names the failure class, never the raw error text.
    assert str(probe_failure) == "SDXL runtime setup failed (RuntimeError)."
    # The generic setup error keeps the original failure as its cause, so a log names it.
    assert isinstance(probe_failure.__cause__, RuntimeError)
    assert "invalid device ordinal" in str(probe_failure.__cause__)
    # Budget 7 GiB plus reserve 0 exceeds a 4 GiB board; a retained allocation is refused.
    assert _cap_failure(project_tmp, cuda_allocator_double(total=4 << 30)).code == (
        "resource_limited"
    )
    assert _cap_failure(project_tmp, cuda_allocator_double(allocated=1)).code == "resource_limited"


def test_sdxl_cpu_config_never_reaches_the_allocator_cap(project_tmp: Path) -> None:
    queried: list[str] = []

    def forbidden(name: str) -> Callable[..., object]:
        def call(*_args: object) -> object:
            queried.append(name)
            raise AssertionError(f"a CPU config must not call torch.cuda.{name}")

        return call

    cuda = cuda_allocator_double()
    for name in ("memory_allocated", "get_device_properties", "set_per_process_memory_fraction"):
        setattr(cuda, name, forbidden(name))
    torch = SimpleNamespace(
        backends=fake_precision_backends(), float32="fp32", Generator=object, cuda=cuda
    )
    backend = SdxlDiffusersBackend(
        backend_config(
            project_tmp,
            device="cpu",
            gpu_id=None,
            dtype="float32",
            enable_model_cpu_offload=False,
        ),
        pipeline_loader=lambda *_args, **_kwargs: SimpleNamespace(
            vae=SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None),
            to=lambda device: queried.append(f"to:{device}"),
        ),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )

    backend.load()

    assert queried == ["to:cpu"]


def test_sdxl_backend_config_and_edit_batch_propagate_glossary(project_tmp: Path) -> None:
    from image_correction.csv_glossary import compile_glossary_pairs

    glossary = compile_glossary_pairs(
        [("trường kỷ", "wooden daybed"), ("tre", "bamboo")],
        render_mode="replace",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=2,
    )
    with pytest.raises(ValueError, match="CompiledGlossary"):
        backend_config(project_tmp, glossary="invalid-glossary")

    base_request = make_request("glossary-req")
    translated_req = base_request.model_copy(
        update={
            "requirements": (
                base_request.requirements[0].model_copy(
                    update={"text": "Add a trường kỷ near the tre."}
                ),
            ),
            "edits": (
                base_request.edits[0].model_copy(
                    update={"change_instruction": "Place the trường kỷ near tre."}
                ),
            ),
        }
    )
    rendered_text = request_prompt_text(translated_req, glossary=glossary)
    assert "wooden daybed" in rendered_text
    assert "bamboo" in rendered_text
    assert "trường kỷ" not in rendered_text

    transport_req = translated_req.model_copy(update={"transport_prompt": "keep raw tre"})
    assert request_prompt_text(transport_req, glossary=glossary) == "keep raw tre"
    assert _request_seed(translated_req, glossary=glossary) != _request_seed(
        translated_req, glossary=None
    )

    generators: list[SimpleNamespace] = []

    class Generator:
        def __init__(self, *, device: str) -> None:
            self.device = device
            self.seed = -1
            generators.append(self)  # type: ignore[arg-type]

        def manual_seed(self, seed: int) -> Generator:
            self.seed = seed
            return self

    class Pipeline:
        def __init__(self) -> None:
            self.vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)
            self.calls: list[dict[str, object]] = []

        def enable_model_cpu_offload(self, *, gpu_id: int | None, device: str) -> None:
            del gpu_id, device

        def __call__(self, **kwargs: object) -> object:
            self.calls.append(kwargs)
            prompts = kwargs["prompt"]
            assert isinstance(prompts, list)
            width = kwargs["width"]
            height = kwargs["height"]
            assert type(width) is int and type(height) is int
            return SimpleNamespace(
                images=[Image.new("RGB", (width, height), (5, 6, 7)) for _ in prompts]
            )

    pipeline = Pipeline()
    torch = SimpleNamespace(
        backends=fake_precision_backends(),
        float16="torch.float16",
        Generator=Generator,
        cuda=cuda_allocator_double([]),
    )
    backend = SdxlDiffusersBackend(
        backend_config(project_tmp, glossary=glossary),
        pipeline_loader=lambda *_args, **_kwargs: pipeline,
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )

    results = backend.edit_batch((EditorWorkItem(translated_req),))
    assert len(results) == 1
    assert results[0].status is EditorResultStatus.COMPLETED
    assert pipeline.calls[0]["prompt"] == [
        "Add a wooden daybed near the bamboo. Place the wooden daybed near bamboo."
    ]
    assert generators[0].seed == _request_seed(translated_req, glossary=glossary)
