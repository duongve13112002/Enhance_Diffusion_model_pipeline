"""CPU-only generation contracts; every inference/transport boundary uses labelled doubles."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from test_images_edit_endpoint import (
    RecordingBackend,
    _qwen_capabilities,
    _record,
    _result,
    _service,
)
from test_images_edit_endpoint import Settings as EditSettings
from test_qwen21_editor import _tokenizer_loader, fake_torch, qwen_config

from image_correction.concurrency import ServiceBusyError, ServiceDeadlineError
from image_correction.editor_service import create_editor_app
from image_correction.image_generation import (
    GENERATION_EVIDENCE,
    WIRE_FIELDS,
    GenerationError,
    GenerationResult,
    GenerationSettings,
    GenerationWorkItem,
    decode_image,
    generation_batch_payload,
    implementation_digest,
    normalize_generation,
    parse_generation_requests,
    require_generation_evidence,
    validate_normalized,
)
from image_correction.image_generation_client import (
    AsyncImageGenerationClient,
    GenerationClientSettings,
)
from image_correction.qwen21_editor import Qwen21ReferenceEditBackend
from tests.config_factories import generator_client
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes

assert (
    Path(__import__("image_correction").__file__)
    .resolve()
    .is_relative_to(Path(__file__).resolve().parents[2] / "src")
)


def settings(**updates: Any) -> GenerationSettings:
    values: dict[str, Any] = {
        "mode": "qualification",
        "size": "32x32",
        "num_inference_steps": 3,
        "true_cfg_scale": 1.0,
        "negative_prompt": None,
        "seed": 5,
        "n": 1,
        "output_format": "png",
        "precision": "bfloat16",
        "min_side": 32,
        "max_side": 64,
        "max_pixels": 4096,
        "min_steps": 1,
        "max_steps": 8,
        "min_cfg": 1.0,
        "max_cfg": 4.0,
        "max_seed": 99,
        "max_n": 2,
        "max_prompt_characters": 64,
        "max_prompt_tokens": 32,
        "output_formats": ("png", "jpeg", "webp"),
        "encoding": {
            "png_compress_level": 6,
            "jpeg_quality": 95,
            "jpeg_subsampling": 0,
            "webp_quality": 95.0,
            "webp_lossless": True,
            "webp_method": 4,
        },
        "evidence_path": None,
        "evidence_sha256": None,
    }
    values.update(updates)
    return GenerationSettings(**values)


def image_bytes(size: tuple[int, int] = (32, 32), fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (5, 6, 7)).save(buffer, format=fmt)
    return buffer.getvalue()


def generated(request: Any, identity: dict[str, str]) -> GenerationResult:
    data = image_bytes(
        request.dimensions, {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[request.output_format]
    )
    return GenerationResult(
        request_id=request.request_id,
        request_sha256=request.digest,
        identity=identity,
        images=tuple(base64.b64encode(data).decode() for _ in range(request.n)),
        image_sha256s=tuple(hashlib.sha256(data).hexdigest() for _ in range(request.n)),
        output_format=request.output_format,
        size=request.size,
    )


@pytest.mark.parametrize(
    "raw,code",
    [
        ({"image": "fake"}, "unsupported_field"),
        ({"mask": "fake"}, "unsupported_field"),
        ({"quality": "auto"}, "unsupported_field"),
        ({"guidance_scale": 3}, "unsupported_field"),
        ({"stream": False}, "unsupported_field"),
        ({"size": "33x32"}, "size_geometry_unsupported"),
        ({"size": "2048x2048"}, "size_geometry_unsupported"),
        ({"size": "??x32"}, "size_geometry_unsupported"),
        ({"size": "032x32"}, "size_geometry_unsupported"),
        ({"size": None}, "size_geometry_unsupported"),
        ({"n": True}, "inference_setting_out_of_bounds"),
        # n above max_n is split on the routes (test_generation_route_split, decision 278).
        ({"seed": None}, "inference_setting_out_of_bounds"),
        ({"seed": -1}, "inference_setting_out_of_bounds"),
        ({"seed": 99, "n": 2}, "inference_setting_out_of_bounds"),
        ({"num_inference_steps": 9}, "inference_setting_out_of_bounds"),
        ({"true_cfg_scale": float("nan")}, "inference_setting_out_of_bounds"),
        ({"true_cfg_scale": 2.0}, "guidance_negative_prompt_ineffective"),
        ({"negative_prompt": "blur"}, "guidance_negative_prompt_ineffective"),
        ({"precision": "float16"}, "unsupported_precision"),
        ({"output_format": "gif"}, "unsupported_output_format"),
        ({"response_format": "url"}, "unsupported_response_format"),
        ({"enhanced_prompt": ""}, "invalid_prompt"),
        ({"prompt": None}, "invalid_prompt"),
        ({"prompt": "x" * 65}, "invalid_prompt"),
    ],
)
def test_request_refusals(raw: dict[str, Any], code: str) -> None:
    with pytest.raises(GenerationError, match=code):
        normalize_generation({"prompt": "plain", **raw}, settings())


def test_enhanced_prompt_selected_and_bound() -> None:
    request = normalize_generation(
        {
            "prompt": "plain",
            "enhanced_prompt": "enhanced",
            "seed": 6,
            "n": 2,
            "size": "64x32",
            "num_inference_steps": 4,
            "true_cfg_scale": 2.0,
            "negative_prompt": "blur",
            "output_format": "jpeg",
        },
        settings(),
    )
    assert (
        request.prompt == "enhanced"
        and request.plain_prompt_sha256 == hashlib.sha256(b"plain").hexdigest()
    )
    assert request.enhanced_prompt_sha256 == hashlib.sha256(b"enhanced").hexdigest()
    validate_normalized(request, settings())
    assert request.seed == 6 and request.n == 2 and request.dimensions == (64, 32)
    with pytest.raises(GenerationError):
        validate_normalized(request.model_copy(update={"prompt": "changed"}), settings())


@pytest.mark.parametrize("field", list(GenerationSettings.model_fields))
def test_every_setting_is_required(field: str) -> None:
    values = settings().model_dump()
    values.pop(field)
    with pytest.raises(ValueError):
        GenerationSettings.model_validate(values)


@pytest.mark.parametrize(
    "updates",
    [
        {"min_side": 33},
        {"max_side": 16},
        {"max_pixels": 1},
        {"min_steps": 9},
        {"min_cfg": 5.0},
        {"max_seed": -1},
        {"max_n": 0},
        {"max_prompt_tokens": 0},
        {"output_formats": ("png", "png")},
        {"evidence_path": "runs/x.json"},
        {"mode": "qualified"},
        {"evidence_sha256": "bogus"},
    ],
)
def test_configuration_bounds_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        settings(**updates)


def test_configuration_overrides() -> None:
    overrides = {
        "min_side": 64,
        "size": "64x64",
        "num_inference_steps": 4,
        "true_cfg_scale": 3.0,
        "negative_prompt": "bad",
        "seed": 8,
        "n": 2,
        "output_format": "webp",
        "precision": "float32",
        "max_side": 96,
        "max_pixels": 9216,
        "min_steps": 2,
        "max_steps": 10,
        "min_cfg": 2.0,
        "max_cfg": 6.0,
        "max_seed": 100,
        "max_n": 3,
        "max_prompt_characters": 128,
        "max_prompt_tokens": 64,
        "output_formats": ("webp",),
    }
    config = settings(**overrides)
    request = normalize_generation({"prompt": "test"}, config)
    for key in (
        "size",
        "num_inference_steps",
        "true_cfg_scale",
        "negative_prompt",
        "seed",
        "n",
        "output_format",
        "precision",
    ):
        assert getattr(request, key) == overrides[key]
    assert config.policy_digest() != settings().policy_digest()


@given(st.text(max_size=12))
def test_size_grammar_property(text: str) -> None:
    import re

    valid = re.fullmatch(r"[1-9][0-9]{0,3}x[1-9][0-9]{0,3}", text)
    try:
        request = normalize_generation({"prompt": "p", "size": text}, settings())
    except GenerationError:
        return
    assert valid is not None
    assert all(32 <= side <= 64 and side % 32 == 0 for side in request.dimensions)
    assert request.dimensions[0] * request.dimensions[1] <= 4096


@given(
    st.one_of(
        st.booleans(),
        st.integers(-10, 110),
        st.floats(allow_nan=True),
        st.none(),
        st.text(max_size=4),
    )
)
def test_seed_property(value: Any) -> None:
    try:
        r = normalize_generation({"prompt": "p", "seed": value}, settings())
    except GenerationError:
        assert type(value) is not int or not 0 <= value <= 99
    else:
        assert type(value) is int and r.seed == value and 0 <= value <= 99


class GenerationBoundaryDouble(RecordingBackend):
    """Synthetic image runtime, recording admission/batch/unload; no model."""

    def __init__(self, service: Any, record: dict[str, Any]) -> None:
        super().__init__(service.capabilities.backend_id, record)
        self.identity = service.generation_identity()
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def validate_generation(self, request: Any) -> None:
        validate_normalized(request, settings())

    def generate_batch(self, items: Any) -> Any:
        self.loaded = True
        self.started.set()
        self.release.wait(2.0)
        if self.record.get("fail"):
            raise GenerationError("runtime_failed", 500)
        self.record.setdefault("gen_batches", []).append(tuple(item.request for item in items))
        return tuple(generated(item.request, self.identity) for item in items)

    def unload(self) -> None:
        self.record["unloads"] = self.record.get("unloads", 0) + 1
        super().unload()


def image_service() -> tuple[Any, Any, dict[str, Any]]:
    record = _record()
    service = _service(record, _qwen_capabilities(), references=2)
    double = GenerationBoundaryDouble(service, record)
    service._registries[0]._backends[double.backend_id] = double
    service.generation_settings = settings()
    return service, double, record


@pytest.mark.asyncio
async def test_endpoint_contract_and_shared_generation_edit_admission(tmp_path: Path) -> None:
    service, double, record = image_service()
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=settings(),
        generation_root=tmp_path,
        generation_deployment={"test": "labelled-double"},
        authorization_value="dummy-key",
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.post("/v1/images/generations", json={})).status_code == 401
            headers = {"Authorization": "Bearer dummy-key"}
            assert (
                await client.post("/v1/images/generations", content=b"image", headers=headers)
            ).status_code == 415
            bad = await client.post(
                "/v1/images/generations",
                content=b'{"prompt":"a","prompt":"b"}',
                headers={**headers, "Content-Type": "application/json"},
            )
            assert bad.json()["error"]["code"] == "invalid_json"
            payload = {
                "model": service.capabilities.model_id,
                "prompt": "plain",
                "enhanced_prompt": "enhanced",
            }
            responses = await asyncio.gather(
                *(
                    client.post("/v1/images/generations", json=payload, headers=headers)
                    for _ in range(2)
                )
            )
            assert all(r.status_code == 200 for r in responses)
            assert len(record["gen_batches"]) == 1 and len(record["gen_batches"][0]) == 2
            assert record["gen_batches"][0][0].prompt == "enhanced"
            info = await client.get("/v1/service-info", headers={"Authorization": "dummy-key"})
            assert "images_generations" not in info.json()
            generation_info = await client.get(
                "/v1/images/generations/capabilities", headers=headers
            )
            assert generation_info.json()["qualified"] is False
            assert generation_info.json()["supported_fields"] == []
            double.started.clear()
            double.release.clear()
            first = asyncio.create_task(
                client.post("/v1/images/generations", json=payload, headers=headers)
            )
            assert await asyncio.to_thread(double.started.wait, 1.0)
            source = image_bytes((4, 3))
            edit = asyncio.create_task(
                client.post(
                    "/v1/images/edits",
                    headers=headers,
                    data={"model": service.capabilities.model_id, "prompt": "edit", "seed": "1"},
                    files={"image": ("source.png", source, "image/png")},
                )
            )
            async with asyncio.timeout(1.0):
                while service.snapshot().queue_depth != 1 and not edit.done():
                    await asyncio.sleep(0.001)
            if edit.done():
                assert edit.result().status_code == 200, edit.result().text
            assert service.snapshot().queue_depth == 1
            double.release.set()
            one, two = await asyncio.gather(first, edit)
            assert one.status_code == two.status_code == 200
            assert record["batches"] and record["unloads"] >= 3
            assert not service.model_resident
    finally:
        double.release.set()
        service.close()
    assert service.snapshot().worker_count == 0


def test_generation_timeout_keeps_admission_until_cleanup() -> None:
    service, double, _ = image_service()
    double.release.clear()
    request = normalize_generation({"prompt": "p"}, settings())
    try:
        with pytest.raises(ServiceDeadlineError):
            service.generate(request, timeout_seconds=0.05)
        assert double.started.is_set()
        assert service._admission.acquire(blocking=False)
        try:
            with pytest.raises(ServiceBusyError):
                service.generate(request)
        finally:
            service._admission.release()
        double.release.set()
    finally:
        service.close()
    assert not service.model_resident


def test_runtime_failure_unloads_and_recovers() -> None:
    service, _double, record = image_service()
    record["fail"] = True
    try:
        with pytest.raises(GenerationError):
            service.generate(normalize_generation({"prompt": "p"}, settings()))
        assert not service.model_resident and record["unloads"] == 1
        record["fail"] = False
        assert service.generate(normalize_generation({"prompt": "p"}, settings())).request_id
    finally:
        service.close()


def test_backend_generation_calls_real_adapter_text_only(project_tmp: Path) -> None:
    cfg = qwen_config(project_tmp, generation_settings_json=settings().model_dump_json())
    backend = Qwen21ReferenceEditBackend(cfg, tokenizer_loader=_tokenizer_loader)
    calls = []

    class PipelineBoundaryDouble:
        def __call__(self, *, negative_prompt: Any, **kwargs: Any) -> Any:
            calls.append({"negative_prompt": negative_prompt, **kwargs})
            return SimpleNamespace(
                images=[
                    Image.new("RGB", (kwargs["width"], kwargs["height"])) for _ in kwargs["prompt"]
                ]
            )

    backend._pipeline = PipelineBoundaryDouble()
    backend._torch = fake_torch()
    request = normalize_generation({"prompt": "enhanced", "n": 2, "seed": 6}, settings())
    results = backend.generate_batch((GenerationWorkItem(request, time.monotonic() + 1),))
    assert calls[0]["image"] is None and calls[0]["prompt"] == ["enhanced", "enhanced"]
    assert [g.seed for g in calls[0]["generator"]] == [6, 7]
    assert calls[0]["num_inference_steps"] == 3
    assert len(results[0].images) == 2
    with pytest.raises(GenerationError, match="lifecycle_reuse"):
        backend.generate_batch((GenerationWorkItem(request, time.monotonic() + 1),))
    backend.unload()
    assert not backend.loaded


@pytest.mark.parametrize("text", ["<|image_pad|>", "<|im_end|>", "<|video_pad|>", "<think>"])
def test_backend_reserved_tokens_before_load(project_tmp: Path, text: str) -> None:
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp, generation_settings_json=settings().model_dump_json()),
        tokenizer_loader=_tokenizer_loader,
    )
    with pytest.raises(GenerationError, match="prompt_reserved_token"):
        backend.validate_generation(normalize_generation({"prompt": text}, settings()))
    assert not backend.loaded


def test_backend_token_overflow_before_load(project_tmp: Path) -> None:
    gen = settings(max_prompt_characters=1024, max_prompt_tokens=2)
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp, generation_settings_json=gen.model_dump_json()),
        tokenizer_loader=_tokenizer_loader,
    )
    with pytest.raises(GenerationError, match="prompt_too_long"):
        backend.validate_generation(normalize_generation({"prompt": "one two three"}, gen))
    assert not backend.loaded


def test_worker_envelope_binding_and_output_geometry() -> None:
    request = normalize_generation({"prompt": "p"}, settings())
    wire = generation_batch_payload((request,), 1)
    assert parse_generation_requests(wire, 1) == (request,)
    with pytest.raises(RuntimeError):
        parse_generation_requests(wire, 2)
    with pytest.raises(GenerationError):
        decode_image(base64.b64encode(image_bytes((64, 64))).decode(), request, max_bytes=10000)
    result = generated(request, {"test": "double"})
    result.validate_for(request, identity={"test": "double"}, max_bytes=10000)
    for changed in (
        result.model_copy(update={"request_sha256": "0" * 64}),
        result.model_copy(update={"identity": {"test": "wrong"}}),
        result.model_copy(update={"image_sha256s": ("0" * 64,)}),
    ):
        with pytest.raises(GenerationError):
            changed.validate_for(request, identity={"test": "double"}, max_bytes=10000)


def client_settings(**updates: Any) -> GenerationClientSettings:
    values: dict[str, Any] = {
        "runtime": "managed_weellm",
        "base_url": "http://127.0.0.1:1234/v1",
        "allow_remote_endpoint": False,
        "service_api_key_file": None,
        "tls_ca_bundle_file": None,
        "identity": {
            "model": "test",
            "provider_id": "test",
            "model_revision": "test",
            "runtime_revision": "test",
        },
        "server_fixed_fields": (),
        "extension_map": {
            k: k
            for k in (
                "seed",
                "num_inference_steps",
                "true_cfg_scale",
                "negative_prompt",
                "precision",
            )
        },
        "request": settings(),
        "request_timeout_seconds": 1.0,
        "max_concurrent_requests": 2,
        "max_response_bytes": 100000,
        "max_candidate_bytes": 10000,
    }
    values.update(updates)
    if values["runtime"] != "managed_weellm":
        values["request"] = values["request"].model_copy(update={"encoding": None})
    return GenerationClientSettings(**values)


@pytest.mark.parametrize(
    ("url", "remote", "key", "allowed"),
    [
        ("http://127.0.0.1:1/v1", False, None, True),
        ("http://[::1]:1/v1", False, None, True),
        ("http://localhost:1/v1", False, None, False),
        ("http://localhost:1/v1", True, ".secrets/gen.key", False),
        ("https://localhost:1/v1", False, None, False),
        ("http://[::ffff:127.0.0.1]:1/v1", False, None, False),
        ("http://[::ffff:127.0.0.1]:1/v1", True, ".secrets/gen.key", False),
        ("http://[::1%25lo]:1/v1", False, None, False),
        ("http://10.0.0.5:1/v1", False, None, False),
        ("https://10.0.0.5:1/v1", True, ".secrets/gen.key", True),
        ("https://10.0.0.5:1/v1", True, None, False),
    ],
)
def test_generation_endpoint_is_flagless_only_for_a_canonical_loopback_ip(
    url: str, remote: bool, key: str | None, allowed: bool
) -> None:
    """``localhost`` is a DNS name and mapped or scoped IPv6 is not canonical (decision 426)."""
    values = {"base_url": url, "allow_remote_endpoint": remote, "service_api_key_file": key}
    if allowed:
        client_settings(**values)
    else:
        with pytest.raises(ValueError, match="generation endpoint security invalid"):
            client_settings(**values)


def test_the_loopback_https_ca_bundle_contract_is_unchanged() -> None:
    """A loopback-name HTTPS endpoint still needs a bundle; only the admission judge moved."""
    values = {
        "base_url": "https://localhost:8443/v1",
        "allow_remote_endpoint": True,
        "service_api_key_file": ".secrets/gen.key",
    }
    with pytest.raises(ValueError, match="requires tls_ca_bundle_file"):
        client_settings(**values)


@pytest.mark.asyncio
async def test_client_enhanced_round_trip_and_quality_separation(tmp_path: Path) -> None:
    config = client_settings()

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            raw = {**kwargs, **kwargs.pop("extra_body")}
            raw.pop("extra_body", None)
            request = normalize_generation(raw, settings(), request_id="server-owned")
            return generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )

        async def close(self) -> None:
            pass

    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    ) as client:
        # R-188: without a configured caller_supplied mode the prompt is refused, not ignored.
        with pytest.raises(GenerationError, match="enhanced_prompt_refused_mode_off"):
            await client.generate("plain", enhanced_prompt="enhanced")
        result = await client.generate("plain")
        assert result["prompt_enhancement"] is None
        assert result["request"]["prompt"] == "plain" and not result["qualified"]
        assert result["quality_acceptance"] == "not_evaluated"
    with pytest.raises(GenerationError, match="client_closed"):
        await client.generate("plain")


@pytest.mark.parametrize(
    "updates",
    [
        {"base_url": "http://remote.test/v1"},
        {
            "base_url": "https://u:p@remote.test/v1",
            "allow_remote_endpoint": True,
            "service_api_key_file": ".secrets/dummy",
        },
        {"base_url": "https://remote.test/v1", "allow_remote_endpoint": True},
        {"extension_map": {"seed": "prompt"}},
        {"identity": {"model": "lookalike"}},
        {"service_api_key_file": "../private.key"},
        {"max_concurrent_requests": 0},
    ],
)
def test_client_configuration_refusals(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        client_settings(**updates)


@pytest.mark.asyncio
async def test_external_unverified_field_mapping_refused(tmp_path: Path) -> None:
    config = client_settings(runtime="sglang_diffusion", extension_map={})
    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=object()
    ) as client:
        with pytest.raises(GenerationError, match="runtime_field_unsupported"):
            await client.generate("p")


@pytest.mark.asyncio
async def test_client_timeout_cancel_close_and_safe_error(tmp_path: Path) -> None:
    config = client_settings(request_timeout_seconds=0.02)

    class TransportBoundaryDouble:
        closed = False

        async def generate(self, **kwargs: Any) -> Any:
            await asyncio.sleep(1)

        async def close(self) -> None:
            self.closed = True

    transport = TransportBoundaryDouble()
    client = AsyncImageGenerationClient(config, tmp_path, lambda: "dummy", transport=transport)
    with pytest.raises(GenerationError, match="deadline_exceeded"):
        await client.generate("p")
    task = asyncio.create_task(client.generate("p"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await client.close()
    assert transport.closed and client._active == 0


def test_evidence_identity_policy_source_deployment_and_class(tmp_path: Path) -> None:
    config = settings(mode="qualification")
    identity = {"test": "double"}
    deployment = {"test": "double"}
    report = {
        "schema": GENERATION_EVIDENCE,
        "evidence_type": "gpu_live",
        "identity": identity,
        "policy_sha256": config.policy_digest(),
        "implementation_sha256": implementation_digest(),
        "deployment": deployment,
        "supported_fields": sorted(WIRE_FIELDS),
        "passed": True,
    }
    directory = tmp_path / "runs"
    directory.mkdir()
    path = directory / "evidence.json"

    def bind(values: dict[str, Any]) -> GenerationSettings:
        data = json.dumps(values).encode()
        path.write_bytes(data)
        return settings(
            mode="qualified",
            evidence_path="runs/evidence.json",
            evidence_sha256=hashlib.sha256(data).hexdigest(),
        )

    qualified = bind(report)
    assert (
        require_generation_evidence(tmp_path, qualified, identity, deployment=deployment) == report
    )
    for field, value in (
        ("evidence_type", "cpu_double"),
        ("identity", {"test": "wrong"}),
        ("policy_sha256", "0" * 64),
        ("implementation_sha256", "0" * 64),
        ("deployment", {"test": "wrong"}),
        ("passed", False),
        ("supported_fields", ["image"]),
    ):
        bad = bind({**report, field: value})
        with pytest.raises(GenerationError, match="generation_evidence_invalid"):
            require_generation_evidence(tmp_path, bad, identity, deployment=deployment)


@pytest.mark.parametrize(
    "name",
    (
        "dev.yaml",
        "linux-h200.yaml",
        "qwen-image-2-1.example.yaml",
        "external-sglang-qwen-image-2-1.example.yaml",
    ),
)
def test_profile_generation_is_explicit_disabled_and_no_edit_field_changes(name: str) -> None:
    from image_correction.config import RuntimeSettings

    root = Path(__file__).resolve().parents[2]
    values = yaml.safe_load((root / "configs" / name).read_text(encoding="utf-8"))
    # The SGLang example now carries its explicit prompt contract, so every profile validates.
    config = RuntimeSettings.model_validate(values)
    pipeline = config.generation_pipeline
    assert pipeline is not None and pipeline.enabled is False
    # Every committed generator is off until a live qualification.
    assert not any(generator.enabled for generator in pipeline.generators.values())


@pytest.mark.asyncio
async def test_two_device_workers_overlap_edit_and_generation_without_shared_residency() -> None:
    from image_correction.editor_service import EditorManagedService
    from image_correction.local_editor import EditorBackendRegistry

    template, _, record = image_service()
    started = threading.Event()
    release = threading.Event()
    doubles = []

    class BoundaryDouble(GenerationBoundaryDouble):
        def edit_batch(self, items: Any) -> Any:
            self.loaded = True
            started.set()
            assert release.wait(2)
            return tuple(_result(item.request, "complete") for item in items)

    def factory(_: int) -> Any:
        double = BoundaryDouble(template, record)
        double.release.clear()
        doubles.append(double)
        registry = EditorBackendRegistry()
        registry.register(double)
        return registry

    service = EditorManagedService(
        replace(template.config, worker_count=2), template.capabilities, factory
    )
    service.generation_settings = settings()
    template.close()
    from image_correction.images_edit_endpoint import (
        ImagesEditEndpointConfig,
        ImagesEditUpload,
        build_images_edit_request,
    )

    edit = build_images_edit_request(
        ImagesEditUpload(
            {"model": service.capabilities.model_id, "prompt": "edit", "seed": "1"},
            (("image/png", image_bytes()),),
            None,
        ),
        capabilities=service.capabilities,
        config=ImagesEditEndpointConfig("none", frozenset({"seed"})),
        max_image_pixels=100000,
    )
    generation = normalize_generation({"prompt": "generation"}, settings())
    try:
        one = asyncio.create_task(asyncio.to_thread(service.generate, generation))
        async with asyncio.timeout(1):
            while not any(d.started.is_set() for d in doubles):
                await asyncio.sleep(0.001)
        two = asyncio.create_task(asyncio.to_thread(service.edit, edit))
        assert await asyncio.to_thread(started.wait, 1)
        assert service.snapshot().active_batches == 2
        assert sum(d.loaded for d in doubles) == 2
        release.set()
        for d in doubles:
            d.release.set()
        await asyncio.gather(one, two)
        assert not service.model_resident
    finally:
        release.set()
        for d in doubles:
            d.release.set()
        service.close()


def test_worker_text_branch_success_failure_and_unload(project_tmp: Path, monkeypatch: Any) -> None:
    import sys

    import image_correction.qwen21_editor as module
    from image_correction.editor_worker import _run_text_generation
    from image_correction.editor_worker_protocol import read_frame

    config = SimpleNamespace(
        backend=qwen_config(project_tmp, generation_settings_json=settings().model_dump_json()),
        max_batch_size=2,
        cpu_threads=1,
        request_timeout_seconds=1.0,
    )
    counts = {"loaded": 0, "unloaded": 0}
    failure = False

    class RuntimeBoundaryDouble:
        def __init__(self, _: Any) -> None:
            pass

        def validate_generation(self, r: Any) -> None:
            validate_normalized(r, settings())

        def load(self) -> None:
            counts["loaded"] += 1

        def unload(self) -> None:
            counts["unloaded"] += 1

        def generate_batch(self, items: Any) -> Any:
            if failure:
                raise GenerationError("runtime_failed")
            return tuple(generated(item.request, {"test": "double"}) for item in items)

    monkeypatch.setattr(module, "Qwen21ReferenceEditBackend", RuntimeBoundaryDouble)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            backends=fake_torch().backends,
            get_float32_matmul_precision=lambda: "highest",
            set_num_threads=lambda _: None,
            set_num_interop_threads=lambda _: None,
        ),
    )
    request = normalize_generation({"prompt": "p"}, settings())
    wire = io.BytesIO()
    assert (
        _run_text_generation(config, generation_batch_payload((request,), 1), 1, wire, 100000) == 0
    )
    wire.seek(0)
    assert read_frame(wire, 100000)["kind"] == "ready"
    assert read_frame(wire, 100000)["generation_results"][0]["request_sha256"] == request.digest
    failure = True
    with pytest.raises(GenerationError):
        _run_text_generation(
            config, generation_batch_payload((request,), 2), 2, io.BytesIO(), 100000
        )
    assert counts == {"loaded": 2, "unloaded": 2}


@pytest.mark.asyncio
async def test_sdk_json_wire_and_bounded_response(tmp_path: Path) -> None:
    import openai

    # A loaded CI runner can spend over 1 s on the first real SDK request.
    config = client_settings(runtime="vllm_omni", request_timeout_seconds=5.0)
    sent = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/images/generations"
        body = json.loads(request.content)
        sent.append(body)
        assert request.headers["authorization"] == "Bearer dummy-sdk-key"
        return httpx.Response(
            200,
            json={"created": 1, "data": [{"b64_json": base64.b64encode(image_bytes()).decode()}]},
        )

    client = AsyncImageGenerationClient(config, tmp_path, lambda: "dummy", transport=object())
    client._transport = None
    client._client = openai.AsyncOpenAI(
        api_key="dummy-sdk-key",
        base_url=config.base_url,
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    async with client:
        with pytest.raises(GenerationError, match="enhanced_prompt_refused_mode_off"):
            await client.generate("plain", enhanced_prompt="enhanced")
        assert sent == []  # Refused before admission: nothing reached the wire.
        result = await client.generate("plain")
        assert sent[0]["prompt"] == "plain" and sent[0]["num_inference_steps"] == 3
        assert result["quality_acceptance"] == "not_evaluated"


@pytest.mark.asyncio
async def test_client_error_is_fixed_and_credential_safe(tmp_path: Path) -> None:
    class RuntimeBoundaryDouble:
        async def generate(self, **_: Any) -> Any:
            raise RuntimeError("Bearer DUMMY-SECRET-REFLECTION")

        async def close(self) -> None:
            pass

    async with AsyncImageGenerationClient(
        client_settings(), tmp_path, lambda: "dummy", transport=RuntimeBoundaryDouble()
    ) as client:
        with pytest.raises(GenerationError) as caught:
            await client.generate("p")
        assert str(caught.value) == "generation_transport_failed"
        assert caught.value.__context__ is None


def test_generation_gpu_lease_conflict_releases_slot() -> None:
    from image_correction.gpu_lease import GpuLeaseConflictError

    service, _, _ = image_service()

    class LeaseBoundaryDouble:
        def acquire(self, *_: Any, **__: Any) -> Any:
            raise GpuLeaseConflictError("test-only conflict")

    service._gpu_leases = LeaseBoundaryDouble()
    try:
        with pytest.raises(GpuLeaseConflictError):
            service.generate(normalize_generation({"prompt": "p"}, settings()))
        assert service._available_slots == [0] and not service.model_resident
    finally:
        service._gpu_leases = None
        service.close()


OPTIONAL_CLIENT_FIELDS = ("reference_generation",)


@pytest.mark.parametrize(
    "field",
    [name for name in GenerationClientSettings.model_fields if name not in OPTIONAL_CLIENT_FIELDS],
)
def test_client_requires_every_field(field: str) -> None:
    values = client_settings().model_dump()
    values.pop(field)
    with pytest.raises(ValueError):
        GenerationClientSettings.model_validate(values)


def test_client_optional_fields_are_exactly_the_documented_ones() -> None:
    # R3 GEN-WIRE: the reference-generation block is optional; absent means not advertised.
    optional = {
        name
        for name, info in GenerationClientSettings.model_fields.items()
        if not info.is_required()
    }
    assert optional == set(OPTIONAL_CLIENT_FIELDS)
    assert client_settings().reference_generation is None


def test_client_nondefault_transport_overrides() -> None:
    config = client_settings(
        runtime="vllm_omni",
        base_url="https://remote.example/v1",
        allow_remote_endpoint=True,
        service_api_key_file=".secrets/dummy.key",
        tls_ca_bundle_file="configs/ca.pem",
        max_concurrent_requests=3,
        request_timeout_seconds=2.0,
        max_response_bytes=200000,
        max_candidate_bytes=20000,
        extension_map={
            "seed": "seed",
            "num_inference_steps": "steps",
            "true_cfg_scale": "guidance_scale",
            "negative_prompt": "negative_prompt",
            "precision": "precision",
        },
    )
    assert (
        config.max_concurrent_requests == 3
        and config.extension_map["num_inference_steps"] == "steps"
    )
    assert config.deployment() != client_settings().deployment()


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_side", 0),
        ("max_steps", 0),
        ("max_cfg", float("nan")),
        ("max_cfg", float("inf")),
        ("max_prompt_characters", 0),
        ("size", "64x33"),
        ("num_inference_steps", True),
        ("negative_prompt", ""),
        ("precision", "float16"),
        ("output_formats", ()),
        ("mode", "fake"),
        ("seed", True),
        ("n", True),
    ],
)
def test_more_configuration_refusals(field: str, value: Any) -> None:
    with pytest.raises(ValueError):
        settings(**{field: value})


@pytest.mark.parametrize(
    "updates",
    [
        {"max_side": 8_224},
        {"max_steps": 101},
        {"max_prompt_characters": 65_537},
        {"max_prompt_tokens": 8_193},
        {"max_side": 10**6, "max_steps": 10**6, "max_prompt_tokens": 10**9},
    ],
)
def test_geometry_step_and_prompt_bounds_have_no_source_ceiling(updates: dict[str, Any]) -> None:
    # Decision 315: the profile sets these per model and hardware; only the floors are refused.
    parsed = settings(**updates)
    assert {key: getattr(parsed, key) for key in updates} == updates


@pytest.mark.parametrize("cfg", [31.0, 1e9, 1e18])
def test_cfg_scale_range_has_no_source_ceiling(cfg: float) -> None:
    assert settings(max_cfg=cfg).max_cfg == cfg


@pytest.mark.parametrize(
    "field",
    (
        "png_compress_level",
        "jpeg_quality",
        "jpeg_subsampling",
        "webp_quality",
        "webp_lossless",
        "webp_method",
    ),
)
def test_encoder_fields_required_and_override(field: str) -> None:
    from image_correction.image_generation import GenerationEncodingSettings

    base = settings().encoding.model_dump()
    with pytest.raises(ValueError):
        GenerationEncodingSettings.model_validate(
            {key: value for key, value in base.items() if key != field}
        )
    overrides = {
        "png_compress_level": 1,
        "jpeg_quality": 80,
        "jpeg_subsampling": 2,
        "webp_quality": 80.0,
        "webp_lossless": False,
        "webp_method": 6,
    }
    config = settings(encoding=overrides)
    assert config.encoding.model_dump() == overrides
    assert config.policy_digest() != settings().policy_digest()
    expected = {
        "png": {"compress_level": 1, "optimize": False},
        "jpeg": {"quality": 80, "subsampling": 2},
        "webp": {"quality": 80.0, "lossless": False, "method": 6},
    }
    for fmt, values in expected.items():
        assert config.encoding.parameters(fmt) == values


@pytest.mark.parametrize(
    "field,value",
    [
        ("png_compress_level", 10),
        ("jpeg_quality", 0),
        ("jpeg_subsampling", True),
        ("jpeg_subsampling", 3),
        ("webp_quality", 101.0),
        ("webp_lossless", 1),
        ("webp_method", 7),
    ],
)
def test_encoder_refusals(field: str, value: Any) -> None:
    values = settings().encoding.model_dump()
    with pytest.raises(ValueError):
        settings(encoding={**values, field: value})


@pytest.mark.parametrize("fmt", ["png", "jpeg", "webp"])
def test_encoder_real_pillow_contract(fmt: str) -> None:
    config = settings()
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32)).save(
        buffer,
        format={"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[fmt],
        **config.encoding.parameters(fmt),
    )
    request = normalize_generation({"prompt": "p", "output_format": fmt}, config)
    assert decode_image(base64.b64encode(buffer.getvalue()).decode(), request, max_bytes=10000)


def test_generation_scope_equals_independent_entrypoint_closure() -> None:
    from test_evidence_hash_scopes import _closure

    from image_correction.image_generation import implementation_files

    roots = {
        "__init__",
        "image_generation",
        "image_generation_client",
        "editor_service",
        "editor_worker",
        "qwen21_editor",
        "managed_service_server",
        "external_openai_services",
    }
    assert {path.stem for path in implementation_files()} == _closure(roots)


def test_managed_profile_listener_binding_and_policy_refusals() -> None:
    from image_correction.config import RuntimeSettings

    root = Path(__file__).resolve().parents[2]
    raw = yaml.safe_load((root / "configs/qwen-image-2-1.example.yaml").read_text(encoding="utf-8"))
    client = generator_client(raw)
    client["request"]["mode"] = "qualification"
    parsed = RuntimeSettings.model_validate(raw)
    (bound,) = parsed.enabled_generation_clients()
    assert bound.base_url == parsed.editor.local.base_url
    for label in ("model", "provider_id", "model_revision", "runtime_revision"):
        original = client["identity"][label]
        client["identity"][label] = "wrong-identity"
        with pytest.raises(ValueError, match="identity differs"):
            RuntimeSettings.model_validate(raw)
        client["identity"][label] = original
    client["base_url"] = "http://127.0.0.1:8093/v1"
    with pytest.raises(ValueError, match="must bind"):
        RuntimeSettings.model_validate(raw)
    client["base_url"] = parsed.editor.local.base_url
    client["request"]["seed"] += 1
    with pytest.raises(ValueError, match="must bind"):
        RuntimeSettings.model_validate(raw)


def test_active_generation_in_loopback_destination_inventory() -> None:
    from image_correction.config import RuntimeSettings, _loopback_outbound_destinations

    root = Path(__file__).resolve().parents[2]
    raw = yaml.safe_load((root / "configs/linux-h200.yaml").read_text(encoding="utf-8"))
    parsed = RuntimeSettings.model_validate(raw)
    assert parsed.enabled_generation_clients() == []
    assert not any(
        isinstance(item, GenerationClientSettings)
        for item in _loopback_outbound_destinations(parsed)
    )
    # The vLLM-Omni Qwen runtime has no traced prompt budget (R-245): it cannot be enabled.
    generator_client(raw)["request"]["mode"] = "qualification"
    generator_client(raw)["runtime"] = "vllm_omni"
    with pytest.raises(ValueError, match="generator_prompt_budget_unsupported"):
        RuntimeSettings.model_validate(raw)
    # The profile's external SGLang Qwen service is traced: it enables and is then inventoried
    # as an outbound destination (user decision 271).
    generator_client(raw)["runtime"] = "sglang_diffusion"
    remote = RuntimeSettings.model_validate(raw)
    assert len(remote.enabled_generation_clients()) == 1
    assert any(
        isinstance(item, GenerationClientSettings)
        for item in _loopback_outbound_destinations(remote)
    )
    generator_client(raw)["request"]["mode"] = "disabled"
    generator_client(raw, "flux2-klein")["request"]["mode"] = "qualification"
    parsed = RuntimeSettings.model_validate(raw)
    (enabled,) = parsed.enabled_generation_clients()
    assert enabled in _loopback_outbound_destinations(parsed)


@pytest.mark.parametrize(
    "precision,supported,refused",
    [("bfloat16", True, False), ("bfloat16", False, True), ("float32", False, False)],
)
def test_precision_guard_uses_configured_device(
    project_tmp: Path, precision: str, supported: bool, refused: bool
) -> None:
    from contextlib import contextmanager

    from image_correction.local_editor import LocalEditorError
    from image_correction.qwen21_editor import _generation_precision_scope

    events = []

    @contextmanager
    def device(index: int) -> Any:
        events.append(("enter", index))
        try:
            yield
        finally:
            events.append(("exit", index))

    def check() -> bool:
        assert events == [("enter", 1)]
        return supported

    cfg = qwen_config(
        project_tmp,
        gpu_id=1,
        dtype=precision,
        generation_settings_json=settings(precision=precision).model_dump_json(),
    )
    torch = SimpleNamespace(cuda=SimpleNamespace(device=device, is_bf16_supported=check))
    if refused:
        with (
            pytest.raises(LocalEditorError, match="precision is unsupported"),
            _generation_precision_scope(cfg, torch),
        ):
            pytest.fail("unsupported precision entered compute")
    else:
        with _generation_precision_scope(cfg, torch):
            assert events == [("enter", 1)]
    assert events == [("enter", 1), ("exit", 1)]
    disabled = replace(
        cfg,
        generation_settings_json=settings(mode="disabled", precision=precision).model_dump_json(),
    )
    assert disabled.dtype == precision
    with _generation_precision_scope(disabled, SimpleNamespace()):
        pass
    with pytest.raises(ValueError, match="dtype"):
        replace(disabled, dtype="float16")


@pytest.mark.asyncio
@pytest.mark.parametrize("created", [None, True, -1, "0"])
async def test_client_created_schema_refused(tmp_path: Path, created: Any) -> None:
    class ResponseBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            return {
                "created": created,
                "data": [{"b64_json": base64.b64encode(image_bytes()).decode()}],
            }

    client = AsyncImageGenerationClient(
        client_settings(), tmp_path, lambda: "dummy", transport=ResponseBoundaryDouble()
    )
    try:
        with pytest.raises(GenerationError, match="invalid_output"):
            await client.generate("p")
    finally:
        await client.close()


def test_generation_factory_uses_resolved_client_boundary(monkeypatch: Any) -> None:
    from image_correction.external_openai_services import (
        create_async_openai_images_generation_client,
    )

    sentinel = object()
    monkeypatch.setattr(AsyncImageGenerationClient, "from_resolved", lambda value, **_kwargs: value)
    assert create_async_openai_images_generation_client(sentinel) is sentinel


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_smoke_artifacts_metadata_and_failure_with_labelled_client_double(
    tmp_path: Path, monkeypatch: Any, fail: bool
) -> None:
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "generation_smoke_double_test", root / "scripts/qwen21_generation_smoke.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    closed = []

    class ClientBoundaryDouble:
        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *args: Any) -> None:
            closed.append(True)

        async def generate(self, *args: Any, **kwargs: Any) -> Any:
            if fail:
                raise GenerationError("runtime_failed", 500)
            data = image_bytes()
            return {
                "images": (data,),
                "image_sha256s": (hashlib.sha256(data).hexdigest(),),
                "quality_acceptance": "not_evaluated",
            }

    config = client_settings()
    selected: list[Any] = []
    built: list[Any] = []

    def select_generator(generator_id: Any) -> Any:
        selected.append(generator_id)
        return "double-generator", SimpleNamespace(client=config)

    def from_resolved(*args: Any, **kwargs: Any) -> Any:
        built.append(kwargs.get("generator_id"))
        return ClientBoundaryDouble()

    monkeypatch.setattr(
        module,
        "load_runtime_settings",
        lambda *args: SimpleNamespace(
            settings=SimpleNamespace(
                generation_pipeline=SimpleNamespace(select_generator=select_generator)
            )
        ),
    )
    monkeypatch.setattr(module, "resolve_project_path", lambda *args, **kwargs: tmp_path / "owned")
    monkeypatch.setattr(module.AsyncImageGenerationClient, "from_resolved", from_resolved)
    preflight_gate_passes(monkeypatch, module)
    result = await module.run(
        SimpleNamespace(
            project_root=root,
            config=["labelled-double"],
            output="unused",
            prompt="p",
            enhanced_prompt=None,
            generator="named-generator",
            count=3,
            preflight_profile=DOUBLE_PROFILE,
        )
    )
    assert result == int(fail) and closed == [True]
    # The named generator reaches both the selection and the client factory (no default swap).
    assert selected == ["named-generator"] and built == ["double-generator"]
    report = json.loads(
        (tmp_path / "owned/environment-and-results.json").read_text(encoding="utf-8")
    )
    assert report["client_versions"]["openai"] == "3.13.0"
    assert len(list((tmp_path / "owned").glob("*.png"))) == (0 if fail else 3)
    if fail:
        assert report["failure_code"] == "runtime_failed"


@pytest.mark.asyncio
async def test_generation_http_cancellation_drains_owned_runtime(tmp_path: Path) -> None:
    service, double, record = image_service()
    double.release.clear()
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=settings(),
        generation_root=tmp_path,
        generation_deployment={"test": "double"},
        authorization_value="dummy-key",
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            task = asyncio.create_task(
                client.post(
                    "/v1/images/generations",
                    json={"model": service.capabilities.model_id, "prompt": "p"},
                    headers={"Authorization": "Bearer dummy-key"},
                )
            )
            deadline = time.monotonic() + 1.0
            while not double.started.is_set() and time.monotonic() < deadline:
                await asyncio.sleep(0.005)
            assert double.started.is_set()
            task.cancel()
            await asyncio.sleep(0.02)
            assert not task.done()
            double.release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not service.model_resident and record["unloads"] == 1
    finally:
        double.release.set()
        service.close()
    assert not service.model_resident


def test_minimum_character_bound_is_usable_without_hidden_validation_prompt() -> None:
    assert normalize_generation({"prompt": "x"}, settings(max_prompt_characters=1)).prompt == "x"
    with pytest.raises(GenerationError, match="invalid_prompt"):
        normalize_generation({"prompt": "xx"}, settings(max_prompt_characters=1))


@pytest.mark.asyncio
async def test_edit_info_has_no_generation_key_when_block_absent() -> None:
    service, _, _ = image_service()
    app = create_editor_app(service, images_edit=EditSettings("none", ("seed",)))
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert "images_generations" not in (await client.get("/v1/service-info")).json()
            assert (await client.post("/v1/images/generations", json={})).status_code == 404
    finally:
        service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "variant", ["success", "error", "reflected", "oversized", "redirect", "malformed", "encoding"]
)
async def test_sdk_response_boundary_bounds_errors_and_closes_every_stream(
    tmp_path: Path, variant: str
) -> None:
    import httpx2
    import openai

    from image_correction.image_generation_client import _bounded_async_transport

    key = "dummy-generation-credential-32-characters"
    config = client_settings(
        runtime="vllm_omni", max_response_bytes=10000, request_timeout_seconds=5.0
    )
    closed = []
    status = 400 if variant == "error" else 302 if variant == "redirect" else 200
    body = json.dumps(
        {"created": 1, "data": [{"b64_json": base64.b64encode(image_bytes()).decode()}]}
    ).encode()
    if variant == "error":
        body = json.dumps(
            {
                "error": {
                    "code": "unsupported_precision",
                    "param": "precision",
                    "message": "private provider detail",
                }
            }
        ).encode()
    if variant == "reflected":
        body = json.dumps({"created": 1, "echo": key}).encode()
    if variant == "oversized":
        body = b"x" * 10001
    if variant == "malformed":
        body = b"{"

    class StreamBoundaryDouble(httpx2.AsyncByteStream):
        async def __aiter__(self) -> Any:
            for offset in range(0, len(body), 1000):
                yield body[offset : offset + 1000]

        async def aclose(self) -> None:
            closed.append(True)

    async def handler(request: Any) -> Any:
        headers = {"content-type": "application/json", "x-private": key}
        if variant == "encoding":
            headers["content-encoding"] = "gzip"
        return httpx2.Response(status, headers=headers, stream=StreamBoundaryDouble())

    boundary = _bounded_async_transport(
        httpx2, httpx2.MockTransport(handler), key, config.max_response_bytes
    )
    client = AsyncImageGenerationClient(config, tmp_path, lambda: key, transport=object())
    client._transport = None
    client._client = openai.AsyncOpenAI(
        api_key=key,
        base_url=config.base_url,
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(
            transport=boundary, trust_env=False, follow_redirects=False
        ),
    )
    async with client:
        if variant == "success":
            assert (await client.generate("p"))["images"]
        else:
            with pytest.raises(GenerationError) as error:
                await client.generate("p")
            assert key not in repr(error.value) and error.value.__context__ is None
            if variant == "error":
                assert (
                    error.value.code == "unsupported_precision"
                    and error.value.param == "precision"
                    and error.value.status == 400
                )
    assert closed == [True]


@pytest.mark.asyncio
async def test_keyed_sdk_refuses_pool_debug_without_logging_credential(
    tmp_path: Path, caplog: Any
) -> None:
    import logging

    import httpx2
    import openai

    from image_correction.image_generation_client import _bounded_async_transport

    key = "dummy-generation-credential-32-characters"
    calls = []

    async def handler(request: Any) -> Any:
        calls.append(True)
        raise AssertionError("trace refusal must precede transport")

    # A loaded CI runner can spend over 1 s on the first real SDK request.
    config = client_settings(runtime="vllm_omni", request_timeout_seconds=5.0)
    client = AsyncImageGenerationClient(config, tmp_path, lambda: key, transport=object())
    client._transport = None
    client._client = openai.AsyncOpenAI(
        api_key=key,
        base_url=config.base_url,
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(
            transport=_bounded_async_transport(
                httpx2, httpx2.MockTransport(handler), key, config.max_response_bytes
            )
        ),
    )
    async with client:
        with caplog.at_level(logging.DEBUG, logger="httpcore"), pytest.raises(GenerationError):
            await client.generate("p")
    assert calls == [] and key not in caplog.text


def test_qualification_json_duplicate_keys_and_deployment_types_refused(tmp_path: Path) -> None:
    config = settings()
    identity = {"test": "double"}
    deployment = {"gpu_ids": [1]}
    report = {
        "schema": GENERATION_EVIDENCE,
        "evidence_type": "gpu_live",
        "identity": identity,
        "policy_sha256": config.policy_digest(),
        "implementation_sha256": implementation_digest(),
        "deployment": deployment,
        "supported_fields": sorted(WIRE_FIELDS),
        "passed": True,
    }
    (tmp_path / "runs").mkdir()
    path = tmp_path / "runs/evidence.json"
    duplicate = json.dumps(report)[:-1] + ',"passed":true}'
    for raw in (
        duplicate.encode(),
        json.dumps({**report, "deployment": {"gpu_ids": [True]}}).encode(),
    ):
        path.write_bytes(raw)
        qualified = settings(
            mode="qualified",
            evidence_path="runs/evidence.json",
            evidence_sha256=hashlib.sha256(raw).hexdigest(),
        )
        with pytest.raises(GenerationError, match="generation_evidence_invalid"):
            require_generation_evidence(tmp_path, qualified, identity, deployment=deployment)


@pytest.mark.asyncio
@pytest.mark.parametrize("during_request", [True, False])
async def test_cancelled_client_close_keeps_owned_cleanup(
    tmp_path: Path, during_request: bool
) -> None:
    started, release, close_started, close_release = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    calls = []

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            started.set()
            await release.wait()
            return {"created": 1, "data": [{"b64_json": base64.b64encode(image_bytes()).decode()}]}

        async def close(self) -> None:
            calls.append(True)
            close_started.set()
            await close_release.wait()

    client = AsyncImageGenerationClient(
        client_settings(runtime="vllm_omni", request_timeout_seconds=5.0),
        tmp_path,
        lambda: "dummy",
        transport=TransportBoundaryDouble(),
    )
    request = asyncio.create_task(client.generate("p"))
    try:
        await started.wait()
        if not during_request:
            release.set()
            await request
        closer = asyncio.create_task(client.close())
        if during_request:
            await asyncio.sleep(0)
        else:
            await close_started.wait()
        closer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closer
        assert client._closed and client._close_task is not None and not client._close_task.done()
        release.set()
        await request
        close_release.set()
        await client.close()
        assert calls == [True] and client._close_done and client._active == 0
    finally:
        release.set()
        close_release.set()
        await request
        await client.close()


def test_active_managed_generation_refuses_safetensors_without_changing_disabled_edit() -> None:
    from image_correction.config import RuntimeSettings

    root = Path(__file__).resolve().parents[2]
    raw = yaml.safe_load((root / "configs/qwen-image-2-1.example.yaml").read_text(encoding="utf-8"))
    local = RuntimeSettings.model_validate(raw).editor.local
    # Labelled configuration double exercises the actual cross-envelope validator.
    other = local.model_copy(update={"safetensors_package": object()})
    # Labelled ValidationInfo double: no evidence-projection context, so the full check runs.
    info = SimpleNamespace(context=None)
    assert other.validate_generation_listener(info) is other
    other = other.model_copy(
        update={
            "images_generations": local.images_generations.model_copy(
                update={"mode": "qualification"}
            )
        }
    )
    with pytest.raises(ValueError, match="package format is unsupported"):
        other.validate_generation_listener(info)


@pytest.mark.asyncio
async def test_qualified_generation_binds_current_runtime_before_advertisement_and_compute(
    tmp_path: Path, monkeypatch: Any
) -> None:
    import image_correction.images_edit_served_evidence as served
    from image_correction.images_edit_served_evidence import ServedReportError

    service, double, record = image_service()
    runtime = {"test_runtime": "labelled CPU metadata double"}
    monkeypatch.setattr(served, "served_runtime_identity", lambda: runtime.copy())
    deployment = {"test": "double", "runtime": runtime.copy()}
    report = {
        "schema": GENERATION_EVIDENCE,
        "evidence_type": "gpu_live",
        "identity": service.generation_identity(),
        "policy_sha256": settings().policy_digest(),
        "implementation_sha256": implementation_digest(),
        "deployment": deployment,
        "supported_fields": sorted(WIRE_FIELDS),
        "passed": True,
    }
    (tmp_path / "runs").mkdir()
    data = json.dumps(report).encode()
    (tmp_path / "runs/evidence.json").write_bytes(data)
    config = settings(
        mode="qualified",
        evidence_path="runs/evidence.json",
        evidence_sha256=hashlib.sha256(data).hexdigest(),
    )
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=config,
        generation_root=tmp_path,
        generation_deployment={"test": "double"},
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/v1/images/generations/capabilities")).json()[
                "qualified"
            ] is True
            runtime["test_runtime"] = "changed metadata double"
            assert (await client.get("/v1/images/generations/capabilities")).status_code == 200
            # Metadata on disk no longer substitutes for the loaded runtime snapshot.
            (tmp_path / "runs/evidence.json").write_bytes(data + b" ")
            assert (
                await client.post(
                    "/v1/images/generations",
                    json={"model": service.capabilities.model_id, "prompt": "p"},
                )
            ).status_code == 503

            def unavailable() -> Any:
                raise ServedReportError("test-owned missing provenance")

            monkeypatch.setattr(served, "served_runtime_identity", unavailable)
            assert (await client.get("/v1/images/generations/capabilities")).json()["error"][
                "code"
            ] == "generation_evidence_invalid"
            (tmp_path / "runs/evidence.json").write_bytes(data)
            with pytest.raises(GenerationError, match="unsupported_runtime"):
                create_editor_app(
                    service,
                    images_edit=EditSettings("none", ("seed",)),
                    images_generations=config,
                    generation_root=tmp_path,
                    generation_deployment={"test": "double"},
                )
            assert (await client.get("/v1/service-info")).status_code == 200
        assert not double.started.is_set() and record.get("gen_batches", []) == []
    finally:
        service.close()
