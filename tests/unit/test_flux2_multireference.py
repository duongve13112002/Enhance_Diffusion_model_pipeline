"""CPU contracts for evidence-bound FLUX ordered-reference routing."""

from __future__ import annotations

import base64
import hashlib
import inspect
import io
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError
from test_flux2_editor import (
    FakeFiniteResult,
    FakeGenerator,
    FakeScheduler,
    FakeTensor,
    NativePipeline,
    _PinnedLoaderFixture,
    backend_config,
    flux_capabilities,
)
from test_local_editor import (
    backend_config as sdxl_backend_config,
)
from test_local_editor import (
    capabilities as sdxl_capabilities,
)
from test_local_editor import (
    completed_result,
    image_payload,
    make_request,
    png,
)
from test_private_flux_evaluation import _stubbed_reports

from image_correction.concurrency import ServiceBusyError
from image_correction.config import (
    EditorServiceSelectionSettings,
    LocalEditorSettings,
    load_runtime_settings,
)
from image_correction.correction_pipeline import (
    _editor_result_problem,
)
from image_correction.correction_production import (
    CorrectionProductionError,
    _load_route_capabilities,
)
from image_correction.editor_client import (
    EditorClientError,
    EditorExternalClient,
    MultipartResponse,
    _request_metadata,
    editor_response_body_limit,
)
from image_correction.editor_contracts import (
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResult,
    EditRequest,
    ImageRole,
    ReferenceSupport,
    reference_input_manifest,
)
from image_correction.editor_process import read_generation_frames
from image_correction.editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SAFETENSORS_RUNTIME_REVISION,
)
from image_correction.editor_service import (
    EditorManagedService,
    _restore_request,
    _result_wire,
    create_editor_app,
)
from image_correction.editor_worker_protocol import (
    batch_payload,
    encode_frame,
    envelope,
    parse_report,
    parse_results,
    read_frame,
)
from image_correction.flux2_editor import (
    FLUX2_RUNTIME_REVISION,
    Flux2KleinNativeMaskBackend,
    Flux2RawInferenceItem,
)
from image_correction.local_editor import (
    EditorBackendRegistry,
    EditorWorkItem,
    LocalEditorError,
    SdxlDiffusersBackend,
)
from image_correction.private_flux_evaluation import (
    FluxRouteError,
    load_flux_route_binding,
)
from image_correction.reference_generation import REFERENCE_RUN_KIND
from image_correction.references import ReferenceRole
from image_correction.sam3_worker_protocol import WorkerResidencyReport
from tests.config_factories import make_editor_external_client_config, make_editor_service_config


def _experimental_capabilities(count: int = 3) -> EditorCapabilities:
    payload = flux_capabilities().model_dump(mode="python")
    payload["capability_id"] = "flux2-references-test"
    payload["provider_id"] = "weellm_diffusers"
    payload["runtime_revision"] = FLUX2_RUNTIME_REVISION
    payload["reference_support"] = (
        ReferenceSupport.MULTIPLE if count > 1 else ReferenceSupport.SINGLE
    )
    payload["max_reference_images"] = count
    for name in ("mask_execution_evidence", "concurrency_evidence"):
        payload[name]["binding"]["runtime_revision"] = FLUX2_RUNTIME_REVISION
    return EditorCapabilities.model_validate(payload)


def _reference_request(count: int, *, side: int = 16) -> EditRequest:
    request = make_request(
        "reference-experiment",
        active_capabilities=_experimental_capabilities(),
        source_bytes=png(side, side, color=(1, 2, 3)),
        mask_bytes=png(side, side, color=255),
    )
    requirement_id = request.requirements[0].requirement_id
    edit_id = request.edits[0].edit_id
    region_id = request.regions[0].region_id
    references = tuple(
        EditorReferenceBinding(
            reference_id=f"reference-{index}",
            image=image_payload(
                f"reference-image-{index}",
                ImageRole.REFERENCE,
                png(16, 16, color=(index + 10, index + 20, index + 30)),
            ),
            role=ReferenceRole.COMPONENT_EVIDENCE,
            role_description=f"Approved design {index}.",
            requirement_ids=(requirement_id,),
            edit_ids=(edit_id,),
            region_ids=(region_id,),
            allowed_transfers=(f"design-{index}",),
            do_not_transfer=("identity",),
        )
        for index in range(count)
    )
    edit = request.edits[0].model_copy(
        update={"reference_ids": tuple(ref.reference_id for ref in references)}
    )
    return EditRequest.model_validate(
        request.model_copy(
            update={"schema_version": "0.2", "references": references, "edits": (edit,)}
        ).model_dump(mode="python")
    )


def _completed_with_reference_manifest(request: EditRequest) -> EditorResult:
    result = completed_result(request)
    assert result.provenance is not None
    return EditorResult.model_validate(
        result.model_copy(
            update={
                "provenance": result.provenance.model_copy(
                    update={"reference_inputs": reference_input_manifest(request)}
                )
            }
        ).model_dump(mode="python")
    )


class ReferencePipeline(NativePipeline):
    def __init__(self) -> None:
        super().__init__()
        original = inspect.signature(NativePipeline.__call__)
        parameters = list(original.parameters.values())[1:]
        parameters.insert(
            3,
            inspect.Parameter("image_reference", inspect.Parameter.KEYWORD_ONLY, default=None),
        )
        self.__signature__ = original.replace(parameters=parameters)
        self.references: list[Image.Image] | None = None

    def __call__(self, **kwargs: object) -> object:
        self.references = kwargs.pop("image_reference")  # type: ignore[assignment]
        return super().__call__(**kwargs)


def _torch() -> SimpleNamespace:
    from tests.support.precision import precision_backends

    return SimpleNamespace(
        backends=precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )


class FlowMatchEulerDiscreteScheduler(FakeScheduler):
    """Synthetic pinned-scheduler stand-in used only in the parity test."""


class WarmReferencePipeline(ReferencePipeline):
    def __init__(self) -> None:
        super().__init__()
        self.transformer.is_cache_enabled = False
        self.scheduler = FlowMatchEulerDiscreteScheduler()
        self.evict_encoder = False
        self.discard_components = False
        self.embedding_resident = True

    def __call__(self, **kwargs: object) -> object:
        assert self.embedding_resident, "the streamed layer hooks cannot restore the embedding"
        inputs = dict(kwargs)
        refs = inputs["image_reference"]
        generators = inputs["generator"]
        masks = inputs["mask_image"]
        prompts = inputs["prompt"]
        assert isinstance(refs, list) and isinstance(generators, list) and isinstance(masks, list)
        assert isinstance(prompts, list) and isinstance(prompts[0], str)
        # Give both binding order and per-request inputs a visible effect on the bytes.
        color = (
            refs[0].getpixel((0, 0))[0],
            generators[0].seed,
            hashlib.sha256(prompts[0].encode()).digest()[0] ^ masks[0].getpixel((0, 0)),
        )
        self.result_images = [Image.new("RGB", masks[0].size, color)]
        result = super().__call__(**kwargs)
        if self.evict_encoder:
            self.embedding_resident = False
        if self.discard_components:
            self.tokenizer = None
        return result


@pytest.mark.parametrize(
    ("materialized", "cache_to_ram"),
    [(True, False), (False, False), (False, True)],
    ids=["safetensors", "gguf-disk", "gguf-ram"],
)
def test_flux_child_keeps_exact_cold_warm_parity(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, materialized: bool, cache_to_ram: bool
) -> None:
    import image_correction.editor_process as process
    import image_correction.editor_worker as worker
    import image_correction.flux2_editor as flux

    base = backend_config(project_tmp)
    config = replace(
        base,
        cache_to_ram=cache_to_ram,
        reference_evaluation_enabled=True,
        reference_size_policy="one_size",
        reference_hard_limit=3,
        reference_soft_limit=1,
        reference_overflow_mode="warning",
        max_total_reference_pixels=16 * 16 * 3,
    )
    caps = _experimental_capabilities().model_dump(mode="python")
    if materialized:
        snapshot = base.component_snapshot_path
        (snapshot / "transformer").mkdir()
        (snapshot / "text_encoder").mkdir()
        config = replace(
            config,
            transformer_gguf_path=snapshot / "transformer",
            text_encoder_gguf_path=snapshot / "text_encoder",
            prefetch=False,
            safetensors_package_json=json.dumps(
                {
                    "layout": "complete_diffusers_snapshot",
                    "snapshot_path": snapshot.relative_to(project_tmp).as_posix(),
                    "transformer_path": None,
                    "manifest_path": "configs/artifacts/fixture.json",
                    "manifest_sha256": "a" * 64,
                    "source_key_convention": "diffusers",
                }
            ),
        )
        caps.update(
            provider_id=SAFETENSORS_PROVIDER_ID,
            model_id="flux2-klein-4b-distilled-safetensors-snapshot-v1",
            runtime_revision=SAFETENSORS_RUNTIME_REVISION,
        )
        for name in ("mask_execution_evidence", "concurrency_evidence"):
            caps[name]["binding"]["runtime_revision"] = SAFETENSORS_RUNTIME_REVISION
    first = _reference_request(2).model_copy(
        update={"capabilities": EditorCapabilities.model_validate(caps), "seed": 11}
    )
    alternate = _reference_request(2, side=32)
    assert alternate.native_mask is not None
    second = alternate.model_copy(
        update={
            "request_id": "different-edit",
            "capabilities": first.capabilities,
            "seed": 17,
            "transport_prompt": "Change only the approved masked region.",
            "references": tuple(reversed(alternate.references)),
            "native_mask": alternate.native_mask.model_copy(
                update={
                    "image": image_payload(
                        "alternate-mask", ImageRole.NATIVE_MASK, png(32, 32, color=0)
                    )
                }
            ),
        }
    )
    third = first.model_copy(update={"request_id": "repeat-edit"})
    pipelines: list[WarmReferencePipeline] = []

    def load_safetensors(_config: object, _backend: str) -> tuple[WarmReferencePipeline, object]:
        pipeline = WarmReferencePipeline()
        pipelines.append(pipeline)
        return pipeline, torch

    torch = _torch()
    torch.get_float32_matmul_precision = lambda: "highest"
    torch.set_num_threads = lambda _count: None
    torch.set_num_interop_threads = lambda _count: None
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(sys, "prefix", str(project_tmp / ".venv"))
    monkeypatch.setattr(process, "project_editor_python", lambda _root: Path(sys.executable))
    monkeypatch.setattr(worker, "require_parent_origin", lambda: None)
    allocator_caps = []
    monkeypatch.setattr(
        worker, "_cap_warm_flux_allocator", lambda *args: allocator_caps.append(args)
    )

    class Flux2KleinInpaintPipeline(WarmReferencePipeline):
        __signature__ = inspect.signature(ReferencePipeline())

    class PinnedWeeImageToImagePipeline:
        """CPU double for the pinned optimizer's destructive component transitions."""

        @classmethod
        def from_pretrained(cls, _path, **kwargs):
            assert kwargs["cache_to_ram"] is cache_to_ram
            assert kwargs["prefetch"] is config.prefetch
            assert kwargs["vram_budget_gb"] == flux.weellm_budget_gb(config.vram_budget_bytes)
            assert kwargs["ram_budget_gb"] == flux.weellm_budget_gb(config.ram_budget_bytes)
            pipeline = Flux2KleinInpaintPipeline()
            pipeline.vae = SimpleNamespace(
                enable_tiling=lambda: None,
                enable_slicing=lambda: None,
            )
            cls._apply_optimizations(
                pipeline,
                kwargs["device"],
                kwargs["cache_to_ram"],
                {"text_encoder": object()},
                "transformer",
                256,
            )
            pipelines.append(pipeline)
            return SimpleNamespace(_pipeline=pipeline)

        @staticmethod
        def _apply_optimizations(pipeline, _device, ram_cache, text_encoders, _key, _tile):
            pipeline.evict_encoder = bool(text_encoders)
            pipeline.discard_components = ram_cache

    if materialized:
        monkeypatch.setattr(
            "image_correction.editor_safetensors.load_safetensors_pipeline", load_safetensors
        )
    else:
        fixture = _PinnedLoaderFixture()
        torch.bfloat16 = object()
        fixture.torch = torch
        fixture.weellm.WeeImageToImagePipeline = PinnedWeeImageToImagePipeline
        fixture.diffusers.Flux2KleinInpaintPipeline = Flux2KleinInpaintPipeline
        fixture.install(monkeypatch, diffusers_ok=True)
        monkeypatch.setattr(flux, "_verify_flux2_klein_gguf_coverage", lambda *_args: None)
    report = WorkerResidencyReport(4096, 1024, 512, 128)
    monkeypatch.setattr(worker, "_measure_residency", lambda *_args: report)

    limit = 4_194_304

    def launch(persistent: bool) -> str:
        return json.dumps(
            {
                "project_root": str(project_tmp),
                "backend_id": config_id,
                "backend": asdict(config),
                "max_image_bytes": 1_000_000,
                "max_request_body_bytes": 2_000_000,
                "max_frame_bytes": limit,
                "max_output_bytes": config.max_output_bytes,
                "max_batch_size": 1,
                "startup_timeout_seconds": 2.0,
                "request_timeout_seconds": 2.0,
                "memory_poll_seconds": 0.1,
                "shutdown_seconds": 1.0,
                "kill_seconds": 1.0,
                "cpu_threads": 1,
                "max_process_rss_bytes": config.ram_budget_bytes,
                "persistent": persistent,
            },
            default=str,
        )

    def run(requests: tuple[EditRequest, ...], *, persistent: bool) -> tuple[EditorResult, ...]:
        source = io.BytesIO(
            b"".join(encode_frame(batch_payload((req,), 1), limit) for req in requests)
        )
        wire, diagnostics = io.BytesIO(), io.StringIO()
        assert worker._run_generation(launch(persistent), 1, source, wire, diagnostics) == 0, (
            diagnostics.getvalue()
        )
        wire.seek(0)
        results = []
        for index, req in enumerate(requests):
            payload = read_generation_frames(
                wire,
                generation=1,
                limit=limit,
                on_ready=lambda: None,
                on_progress=lambda *_args: None,
                resident=index > 0,
            )
            results.extend(
                parse_results(payload, 1, (req,), max_output_bytes=config.max_output_bytes)
            )
            if persistent:
                assert parse_report(read_frame(wire, limit), 1) == report
        assert wire.read() == b""
        return tuple(results)

    config_id = first.capabilities.backend_id
    requests = (first, second, third)
    cold = tuple(run((request,), persistent=False)[0] for request in requests)
    warm = run(requests, persistent=True)
    assert [len(pipeline.calls) for pipeline in pipelines] == [1, 1, 1, 3]
    assert [pipeline.embedding_resident for pipeline in pipelines] == [materialized] * 3 + [True]
    assert [pipeline.tokenizer is None for pipeline in pipelines] == [cache_to_ram] * 3 + [False]
    assert len(allocator_caps) == int(materialized)
    assert warm == cold
    assert all(pipeline.transformer.handle.removed for pipeline in pipelines)
    first_result, second_result, third_result = warm
    assert first_result.candidate and second_result.candidate and third_result.candidate
    assert first_result.candidate.data == third_result.candidate.data
    assert first_result.candidate.data != second_result.candidate.data
    for request, result, control in zip(requests, warm, cold, strict=True):
        assert result.provenance is not None and result.candidate is not None
        assert control.candidate is not None
        with (
            Image.open(io.BytesIO(result.candidate.data)) as warm_image,
            Image.open(io.BytesIO(control.candidate.data)) as cold_image,
        ):
            assert warm_image.tobytes() == cold_image.tobytes()
        assert (
            hashlib.sha256(result.candidate.data).hexdigest()
            == result.provenance.raw_candidate_sha256
        )
        assert result.provenance.reference_inputs == reference_input_manifest(request)

    for kind in ("run_generation", REFERENCE_RUN_KIND):
        input_frame = encode_frame(envelope(1, kind, requests=[]), limit)
        output, diagnostics = io.BytesIO(), io.StringIO()
        assert (
            worker._run_generation(launch(True), 1, io.BytesIO(input_frame), output, diagnostics)
            == 1
        )
        output.seek(0)
        assert read_frame(output, limit)["kind"] == "error"
        assert "Persistent editor workers cannot launch text generation" in diagnostics.getvalue()
    assert len(pipelines) == 4


def test_reference_order_and_warning_reach_exact_native_call(project_tmp: Path) -> None:
    request = _reference_request(2)
    pipeline = ReferencePipeline()
    backend = Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy="one_size",
            reference_hard_limit=3,
            reference_soft_limit=1,
            reference_overflow_mode="warning",
            max_total_reference_pixels=16 * 16 * 3,
        ),
        pipeline_loader=lambda _config: (pipeline, _torch()),
    )

    result = backend.edit_batch((EditorWorkItem(request),))[0]

    assert result.reason_codes == ("reference_soft_limit_exceeded",)
    assert result.provenance is not None
    assert result.provenance.reference_inputs == reference_input_manifest(request)
    assert pipeline.references is not None
    assert [image.getpixel((0, 0)) for image in pipeline.references] == [
        (10, 20, 30),
        (11, 21, 31),
    ]
    assert len(pipeline.calls) == 1
    assert pipeline.calls[0]["image"][0].size == pipeline.calls[0]["mask_image"][0].size


def test_strict_hard_pixel_and_runtime_signature_stop_before_inference(project_tmp: Path) -> None:
    request = _reference_request(2)
    base = backend_config(project_tmp)
    policy = {
        "reference_evaluation_enabled": True,
        "reference_size_policy": "one_size",
        "reference_hard_limit": 3,
        "reference_soft_limit": 1,
        "max_total_reference_pixels": 16 * 16 * 3,
    }
    strict = Flux2KleinNativeMaskBackend(replace(base, **policy))
    with pytest.raises(LocalEditorError, match="soft limit") as caught:
        strict.compatibility_key(request)
    assert caught.value.code == "unsupported"

    hard = Flux2KleinNativeMaskBackend(
        replace(base, **{**policy, "reference_hard_limit": 1, "reference_soft_limit": 1})
    )
    with pytest.raises(LocalEditorError) as caught:
        hard.compatibility_key(request)
    assert caught.value.code == "unsupported"

    pixels = Flux2KleinNativeMaskBackend(
        replace(
            base,
            **{**policy, "reference_overflow_mode": "warning", "max_total_reference_pixels": 1},
        )
    )
    with pytest.raises(LocalEditorError) as caught:
        pixels.compatibility_key(request)
    assert caught.value.code == "resource_limited"

    old_pipeline = NativePipeline()
    signature = Flux2KleinNativeMaskBackend(
        replace(base, **{**policy, "reference_overflow_mode": "warning"}),
        pipeline_loader=lambda _config: (old_pipeline, _torch()),
    )
    with pytest.raises(LocalEditorError) as caught:
        signature.edit_batch((EditorWorkItem(request),))
    assert caught.value.code == "unsupported_runtime"
    assert old_pipeline.calls == []


@pytest.mark.parametrize("count", [1, 2, 3])
def test_reference_batch_count_hazards_fail_before_model_load(
    project_tmp: Path, count: int
) -> None:
    backend = Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy="one_size",
            reference_hard_limit=3,
            reference_soft_limit=3,
            max_total_reference_pixels=16 * 16 * 3,
        )
    )
    item = Flux2RawInferenceItem(
        "change approved detail",
        Image.new("RGB", (16, 16)),
        Image.new("L", (16, 16), 255),
        1,
        tuple(Image.new("RGB", (16, 16), (index, 0, 0)) for index in range(count)),
    )
    with pytest.raises(LocalEditorError) as caught:
        backend.infer_raw_batch((item,) * (count if count > 1 else 2))
    assert caught.value.code == "incompatible_batch"
    assert not backend.loaded


def test_versioned_metadata_binds_reference_order_hash_and_role() -> None:
    request = _reference_request(2)
    assert request.native_mask is not None
    metadata = _request_metadata(request)
    assert b'"data"' not in metadata
    restored = _restore_request(
        metadata,
        request.source.data,
        request.native_mask.image.data,
        tuple(ref.image.data for ref in request.references),
    )
    assert tuple(ref.reference_id for ref in restored.references) == ("reference-0", "reference-1")
    with pytest.raises(ValidationError):
        _restore_request(
            metadata,
            request.source.data,
            request.native_mask.image.data,
            tuple(ref.image.data for ref in reversed(request.references)),
        )
    with pytest.raises(ValueError, match="differ"):
        _restore_request(metadata, request.source.data, request.native_mask.image.data, ())
    v1 = json.loads(metadata)
    v1["schema_version"] = "0.1"
    with pytest.raises(ValueError, match=r"schema 0\.2"):
        _restore_request(
            json.dumps(v1).encode(),
            request.source.data,
            request.native_mask.image.data,
            tuple(ref.image.data for ref in request.references),
        )


def test_v02_client_sends_every_ordered_reference_and_v01_rejects() -> None:
    request = _reference_request(2)
    result = _completed_with_reference_manifest(request)
    payload = result.model_dump(mode="python")
    assert result.candidate is not None
    payload["candidate"]["data"] = base64.b64encode(result.candidate.data).decode("ascii")

    class Transport:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def post(self, **kwargs: object) -> MultipartResponse:
            self.calls.append(kwargs)
            return MultipartResponse(200, "application/json", json.dumps(payload).encode())

        def close(self) -> None:
            pass

    transport = Transport()
    settings = {
        "base_url": "https://editor.example:443/v1",
        "authorization_value": "Bearer test-value",
        "timeout_seconds": 3.0,
        "max_image_bytes": 1_000_000,
        "max_image_pixels": 1_000_000,
        "max_request_body_bytes": 2_000_000,
        "max_candidate_bytes": 1_000_000,
        "max_response_bytes": editor_response_body_limit(1_000_000),
        "reference_contract_version": "0.2",
        "reference_hard_limit": 3,
        "max_total_reference_pixels": 16 * 16 * 3,
    }
    client = EditorExternalClient(
        make_editor_external_client_config(**settings), transport=transport
    )
    assert client.edit(request).request_id == request.request_id
    sent = transport.calls[0]
    assert sent["headers"]["X-Editor-Contract-Version"] == "0.2"
    files = sent["files"]
    assert [part[0] for part in files] == [
        "metadata",
        "source",
        "mask",
        "reference-0",
        "reference-1",
    ]
    assert [part[1][1] for part in files[3:]] == [
        reference.image.data for reference in request.references
    ]
    older = EditorExternalClient(
        make_editor_external_client_config(
            **{**settings, "reference_contract_version": "0.1", "reference_hard_limit": 0}
        ),
        transport=transport,
    )
    with pytest.raises(EditorClientError, match="contract"):
        older.edit(request)
    assert len(transport.calls) == 1
    tiny_pixel_budget = EditorExternalClient(
        make_editor_external_client_config(**{**settings, "max_total_reference_pixels": 1}),
        transport=transport,
    )
    with pytest.raises(EditorClientError, match="pixels"):
        tiny_pixel_budget.edit(request)
    tiny_body_budget = EditorExternalClient(
        make_editor_external_client_config(
            **{
                **settings,
                "max_image_bytes": 100,
                "max_request_body_bytes": 201,
            }
        ),
        transport=transport,
    )
    with pytest.raises(EditorClientError, match="bound"):
        tiny_body_budget.edit(request)
    assert len(transport.calls) == 1
    payload["provenance"]["reference_inputs"][0]["sha256"] = "0" * 64
    with pytest.raises(EditorClientError, match="provenance"):
        client.edit(request)


def test_reference_manifest_serialization_and_replay_detects_order_tampering() -> None:
    request = _reference_request(2)
    result = _completed_with_reference_manifest(request)
    serialized = json.dumps(_result_wire(result, max_candidate_bytes=1_000_000))
    payload = json.loads(serialized)
    payload["candidate"]["data"] = base64.b64decode(payload["candidate"]["data"])
    replayed = EditorResult.model_validate(payload)
    assert replayed.provenance is not None
    assert replayed.provenance.reference_inputs == reference_input_manifest(request)
    assert _editor_result_problem(request, replayed) is None
    tampered = replayed.model_dump(mode="python")
    first, second = tampered["provenance"]["reference_inputs"]
    first["sha256"], second["sha256"] = second["sha256"], first["sha256"]
    changed = EditorResult.model_validate(tampered)
    assert _editor_result_problem(request, changed) == "editor_result_reference_manifest_mismatch"
    tampered["provenance"]["reference_inputs"] = list(
        reversed(tampered["provenance"]["reference_inputs"])
    )
    with pytest.raises(ValidationError, match="order"):
        EditorResult.model_validate(tampered)


def test_reference_manifest_requirement_follows_the_declared_capability() -> None:
    base = _reference_request(2)
    request = base.model_copy(
        update={
            "capabilities": base.capabilities.model_copy(
                update={"reference_manifest_required": True}
            )
        }
    )
    assert request.capabilities.reference_manifest_required is True
    without_manifest = completed_result(request)
    assert without_manifest.provenance is not None
    assert without_manifest.provenance.reference_inputs == ()
    assert (
        _editor_result_problem(request, without_manifest)
        == "editor_result_reference_manifest_mismatch"
    )

    gemini_request = request.model_copy(
        update={
            "capabilities": request.capabilities.model_copy(
                update={"reference_manifest_required": False}
            )
        }
    )
    assert _editor_result_problem(gemini_request, without_manifest) is None
    tampered = _completed_with_reference_manifest(request)
    assert tampered.provenance is not None
    wrong = tampered.provenance.reference_inputs[::-1]
    emitted = tampered.model_copy(
        update={"provenance": tampered.provenance.model_copy(update={"reference_inputs": wrong})}
    )
    assert (
        _editor_result_problem(gemini_request, emitted)
        == "editor_result_reference_manifest_mismatch"
    )


def test_reference_mode_requires_exact_route_and_validated_profile(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    route = resolved.settings.editor.services["flux2-klein"]
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    assert route.reference_evaluation_enabled
    assert route.evaluation_only and not route.production_eligible
    assert (local.reference_soft_limit, local.reference_hard_limit) == (1, 3)
    # R2 WP12-B2 (decision 4): three ordered references at 1536x1024.
    assert local.max_total_reference_pixels == 3 * 1536 * 1024
    with pytest.raises(CorrectionProductionError, match="only through a served Images Edit"):
        _load_route_capabilities(resolved, "flux2-klein")
    _stubbed_reports(monkeypatch, resolved)
    binding = load_flux_route_binding(resolved, "flux2-klein")
    assert binding.capabilities.capability_id.startswith("flux2-references-")
    assert binding.capabilities.max_reference_images == 3
    assert binding.capabilities.reference_support is ReferenceSupport.MULTIPLE
    mismatched_route = route.model_copy(update={"reference_evaluation_enabled": False})
    mismatched_settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={
                    "services": {
                        **resolved.settings.editor.services,
                        "flux2-klein": mismatched_route,
                    }
                }
            )
        }
    )
    mismatched = replace(resolved, settings=mismatched_settings)
    with pytest.raises(FluxRouteError, match="policy"):
        load_flux_route_binding(mismatched, "flux2-klein")
    payload = local.model_dump(mode="python")
    with pytest.raises(ValueError, match="soft limit"):
        LocalEditorSettings.model_validate(
            {**payload, "reference_soft_limit": 3, "reference_hard_limit": 2}
        )
    assert (
        LocalEditorSettings.model_validate(
            {**payload, "reference_overflow_mode": "strict", "reference_soft_limit": 2}
        ).reference_soft_limit
        == 2
    )
    # 1e8bff52: the FLUX.2 Klein input ceiling is four (artifact-bound, BFL documents four
    # references, N086 E2); the operator may choose up to it, never above it.
    assert LocalEditorSettings.model_validate({**payload, "reference_hard_limit": 4})
    for update, message in (
        ({"reference_hard_limit": 5}, "FLUX.2 Klein input ceiling"),
        ({"reference_overflow_mode": "ignore"}, "reference_overflow_mode"),
        ({"max_total_reference_pixels": 0}, "max_total_reference_pixels"),
        ({"worker_max_frame_bytes": 134_217_728}, "reference input batch"),
        ({"reference_evaluation_enabled": False}, "require reference_evaluation_enabled"),
    ):
        with pytest.raises(ValueError, match=message):
            LocalEditorSettings.model_validate({**payload, **update})
    with pytest.raises(ValueError, match="managed FLUX"):
        LocalEditorSettings.model_validate(
            {
                **payload,
                "backend": "sdxl_inpainting",
                "flux_prompt_contract": None,
                "flux_prompt_projections": (),
            }
        )
    with pytest.raises(ValueError, match="HTTP qualification"):
        EditorServiceSelectionSettings.model_validate(
            {**route.model_dump(mode="python"), "http_qualification": None}
        )
    normal = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    normal_route = normal.settings.editor.services["flux2-klein"]
    normal_local = normal.settings.editor.local_for_route("flux2-klein")
    assert normal_local is not None and normal_local.reference_hard_limit == 0
    assert not normal_route.reference_evaluation_enabled
    with pytest.raises(ValueError, match="HTTP qualification"):
        EditorServiceSelectionSettings.model_validate(
            {**normal_route.model_dump(mode="python"), "http_qualification": None}
        )


def test_reference_without_editor_role_is_rejected() -> None:
    reference = _reference_request(1).references[0]
    with pytest.raises(ValueError, match="verification-only"):
        EditorReferenceBinding.model_validate(
            {**reference.model_dump(mode="python"), "role": ReferenceRole.VERIFICATION_ONLY}
        )


@pytest.mark.parametrize(
    "update",
    [
        {"role": ReferenceRole.CONTEXT_REFERENCE},
        {"role": ReferenceRole.NEGATIVE_EXAMPLE},
    ],
)
def test_direct_flux_service_and_backend_reject_non_editor_reference_role(
    project_tmp: Path, update: dict[str, object]
) -> None:
    original = _reference_request(1)
    changed_reference = original.references[0].model_copy(update=update)
    request = EditRequest.model_validate(
        original.model_copy(update={"references": (changed_reference,)}).model_dump(mode="python")
    )
    service = _wire_service()
    try:
        with pytest.raises(LocalEditorError, match="transfer is not approved") as caught:
            service.edit(request)
        assert caught.value.code == "unsupported"
        assert service.snapshot().admitted == 0
    finally:
        service.close()
    backend = Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy="one_size",
            reference_hard_limit=3,
            reference_soft_limit=1,
            max_total_reference_pixels=16 * 16 * 3,
        )
    )
    with pytest.raises(LocalEditorError, match="transfer is not approved"):
        backend.compatibility_key(request)


def test_empty_property_copy_scope_is_valid_for_operator_evaluation(
    project_tmp: Path,
) -> None:
    original = _reference_request(1)
    reference = original.references[0].model_copy(update={"allowed_transfers": ()})
    request = EditRequest.model_validate(
        original.model_copy(update={"references": (reference,)}).model_dump(mode="python")
    )
    service = _wire_service()
    try:
        assert service.edit(request).request_id == request.request_id
    finally:
        service.close()
    backend = Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy="one_size",
            reference_hard_limit=3,
            reference_soft_limit=1,
            max_total_reference_pixels=16 * 16 * 3,
        )
    )
    assert backend.compatibility_key(request).reference_identity


def test_sdxl_still_rejects_positive_reference_capability(project_tmp: Path) -> None:
    original = _reference_request(1)
    capability_payload = sdxl_capabilities().model_dump(mode="python")
    capability_payload.update(reference_support=ReferenceSupport.SINGLE, max_reference_images=1)
    sdxl = EditorCapabilities.model_validate(capability_payload)
    request = EditRequest.model_validate(
        original.model_copy(update={"capabilities": sdxl}).model_dump(mode="python")
    )
    backend = SdxlDiffusersBackend(sdxl_backend_config(project_tmp))
    with pytest.raises(LocalEditorError) as caught:
        backend.compatibility_key(request)
    assert caught.value.code == "unsupported"


class WireBackend:
    backend_id = "flux2_klein_native_mask"
    loaded = False

    def compatibility_key(self, request: EditRequest) -> tuple[str, ...]:
        return tuple(ref.image.descriptor.sha256 for ref in request.references)

    def edit_batch(self, items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
        return tuple(_completed_with_reference_manifest(item.request) for item in items)

    def unload(self) -> None:
        self.loaded = False


def _wire_service(
    backend_type: type[WireBackend] = WireBackend, *, worker_count: int = 1
) -> EditorManagedService:
    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(backend_type())
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=1_000_000,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0,
            request_deadline_seconds=3,
            worker_startup_timeout_seconds=2.0,
            worker_count=worker_count,
            reference_evaluation_enabled=True,
            reference_hard_limit=3,
            reference_soft_limit=1,
            reference_overflow_mode="warning",
            max_total_reference_pixels=16 * 16 * 3,
        ),
        _experimental_capabilities(),
        factory,
    )


@pytest.mark.asyncio
async def test_v02_asgi_rejects_old_header_old_schema_and_swapped_parts() -> None:
    service = _wire_service()
    request = _reference_request(2)
    assert request.native_mask is not None
    metadata = _request_metadata(request)

    def parts(reference_data: tuple[bytes, ...]) -> tuple[tuple[str, tuple[str, bytes, str]], ...]:
        return (
            ("metadata", ("request.json", metadata, "application/json")),
            ("source", ("source.png", request.source.data, "image/png")),
            ("mask", ("mask.png", request.native_mask.image.data, "image/png")),
            *(
                (f"reference-{index}", (f"reference-{index}.png", data, "image/png"))
                for index, data in enumerate(reference_data)
            ),
        )

    transport = httpx.ASGITransport(app=create_editor_app(service))
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            info = await client.get("/v1/service-info")
            assert info.status_code == 200
            assert info.json()["request_schema_versions"] == ["0.1", "0.2"]
            assert info.json()["reference_max_concurrent_requests"] == 1
            correct = await client.post(
                "/v1/edit",
                headers={"X-Editor-Contract-Version": "0.2"},
                files=parts(tuple(ref.image.data for ref in request.references)),
            )
            assert correct.status_code == 200, correct.text
            above_hard = await client.post(
                "/v1/edit",
                headers={"X-Editor-Contract-Version": "0.2"},
                files=(
                    *parts(tuple(ref.image.data for ref in request.references)),
                    (
                        "reference-2",
                        ("reference-2.png", request.references[0].image.data, "image/png"),
                    ),
                    (
                        "reference-3",
                        ("reference-3.png", request.references[1].image.data, "image/png"),
                    ),
                ),
            )
            assert above_hard.status_code == 422
            assert above_hard.json()["error"]["code"] == "unsupported"
            old_header = await client.post(
                "/v1/edit",
                headers={"X-Editor-Contract-Version": "0.1"},
                files=parts(tuple(ref.image.data for ref in request.references)),
            )
            assert old_header.status_code == 422
            swapped = await client.post(
                "/v1/edit",
                headers={"X-Editor-Contract-Version": "0.2"},
                files=parts(tuple(ref.image.data for ref in reversed(request.references))),
            )
            assert swapped.status_code == 422
            old_metadata = json.loads(metadata)
            old_metadata["schema_version"] = "0.1"
            old_parts = list(parts(tuple(ref.image.data for ref in request.references)))
            old_parts[0] = (
                "metadata",
                ("request.json", json.dumps(old_metadata).encode(), "application/json"),
            )
            old = await client.post("/v1/edit", files=old_parts)
            assert old.status_code == 422
    finally:
        service.close()


def test_reference_capacity_rejects_second_caller_without_queueing() -> None:
    started = threading.Event()
    release = threading.Event()

    class BlockingBackend(WireBackend):
        def edit_batch(self, items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
            started.set()
            assert release.wait(2)
            return super().edit_batch(items)

    service = _wire_service(BlockingBackend)
    request = _reference_request(1)
    outcomes: list[object] = []
    thread = threading.Thread(target=lambda: outcomes.append(service.edit(request)))
    try:
        thread.start()
        assert started.wait(2)
        with pytest.raises(ServiceBusyError, match="editor reference capacity"):
            service.edit(_reference_request(2))
        assert service.snapshot().queue_depth == 0
    finally:
        release.set()
        thread.join(2)
        service.close()


def test_reference_service_rejects_non_flux_capability() -> None:
    service = _wire_service()
    try:
        with pytest.raises(ValueError, match="exact evidence-bound capability"):
            EditorManagedService(
                service.config,
                sdxl_capabilities(),
                lambda _slot: EditorBackendRegistry(),
            )
    finally:
        service.close()


def test_two_workers_run_independent_reference_calls_without_a_shared_batch() -> None:
    all_started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    state: dict[str, int] = {"started": 0, "max_batch": 0}

    class BlockingBackend(WireBackend):
        def edit_batch(self, items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
            with lock:
                state["started"] += 1
                state["max_batch"] = max(state["max_batch"], len(items))
                if state["started"] == 2:
                    all_started.set()
            assert release.wait(2)
            return super().edit_batch(items)

    service = _wire_service(BlockingBackend, worker_count=2)
    request = _reference_request(2)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(service.edit, request)
            second = pool.submit(service.edit, request)
            assert all_started.wait(2)
            release.set()
            assert first.result(2).request_id == request.request_id
            assert second.result(2).request_id == request.request_id
        assert state == {"started": 2, "max_batch": 1}
    finally:
        release.set()
        service.close()
