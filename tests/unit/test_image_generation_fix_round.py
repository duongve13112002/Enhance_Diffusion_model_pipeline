"""Fix-round CPU regressions; model, runtime and transport boundaries are labelled doubles."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import time
from dataclasses import asdict, replace
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import yaml
from PIL import Image
from test_image_generation import (
    EditSettings,
    client_settings,
    generated,
    image_bytes,
    image_service,
    settings,
)
from test_qwen21_editor import _tokenizer_loader, fake_torch, qwen_config

from image_correction.config import LocalEditorSettings, RuntimeSettings
from image_correction.editor_process import EditorProcessConfig
from image_correction.editor_service import create_editor_app
from image_correction.image_generation import (
    GENERATION_EVIDENCE,
    WIRE_FIELDS,
    GenerationError,
    GenerationWorkItem,
    normalize_generation,
)
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.qwen21_editor import Qwen21ReferenceEditBackend
from image_correction.qwen21_qualification import _base_config_sha256
from tests.config_factories import generator_client
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes

ROOT = Path(__file__).resolve().parents[2]
assert Path(__import__("image_correction").__file__).resolve().is_relative_to(ROOT / "src")


def process_config(backend: Any) -> EditorProcessConfig:
    return EditorProcessConfig(
        project_root=backend.project_root,
        backend=backend,
        max_image_bytes=1000000,
        max_request_body_bytes=2000000,
        max_frame_bytes=16000000,
        max_output_bytes=backend.max_output_bytes,
        max_batch_size=2,
        startup_timeout_seconds=5.0,
        request_timeout_seconds=5.0,
        shutdown_seconds=0.1,
        kill_seconds=1.0,
        memory_poll_seconds=0.2,
        cpu_threads=1,
    )


def test_edit_base_digest_independent_of_all_generation_states(project_tmp: Path) -> None:
    states = [
        None,
        settings(mode="disabled"),
        settings(),
        settings(mode="qualified", evidence_path="runs/a.json", evidence_sha256="a" * 64),
        settings(mode="qualified", evidence_path="runs/b.json", evidence_sha256="b" * 64),
    ]
    digests = []
    for policy in states:
        backend = qwen_config(
            project_tmp,
            generation_settings_json=None if policy is None else policy.model_dump_json(),
        )
        digests.append(_base_config_sha256(backend, process_config(backend)))
    assert len(set(digests)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("nested", [True, False])
@pytest.mark.parametrize(
    "code,status,param",
    [
        ("invalid_prompt", 400, "prompt"),
        ("overloaded", 429, None),
        ("generation_disabled", 503, None),
    ],
)
async def test_error_envelope_shapes_preserve_precise_refusal(
    tmp_path: Path, nested: bool, code: str, status: int, param: str | None
) -> None:
    class SDKStatusDoubleError(Exception):
        status_code = status
        body = (
            {"error": {"code": code, "param": param}} if nested else {"code": code, "param": param}
        )

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            raise SDKStatusDoubleError("private provider details")

    async with AsyncImageGenerationClient(
        client_settings(), tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    ) as client:
        with pytest.raises(GenerationError) as error:
            await client.generate("p")
        assert (error.value.code, error.value.status, error.value.param) == (code, status, param)
        assert error.value.__context__ is None


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
@pytest.mark.parametrize("fmt", ["png", "jpeg", "webp"])
def test_pinned_vae_rgb_and_rgba_have_explicit_white_flatten(
    project_tmp: Path, mode: str, fmt: str
) -> None:
    policy = settings(output_format=fmt)
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp, generation_settings_json=policy.model_dump_json()),
        tokenizer_loader=_tokenizer_loader,
    )

    class PipelineBoundaryDouble:
        def __call__(self, *, negative_prompt: Any, **kwargs: Any) -> Any:
            return SimpleNamespace(
                images=[
                    Image.new(mode, (32, 32), (12, 34, 56) if mode == "RGB" else (12, 34, 56, 0))
                ]
            )

    backend._pipeline = PipelineBoundaryDouble()
    backend._torch = fake_torch()
    request = normalize_generation({"prompt": "p"}, policy)
    try:
        result = backend.generate_batch((GenerationWorkItem(request, time.monotonic() + 1),))[0]
        with Image.open(io.BytesIO(base64.b64decode(result.images[0]))) as image:
            assert image.mode == "RGB"
            if mode == "RGBA":
                assert image.getpixel((0, 0)) == (255, 255, 255)
    finally:
        backend.unload()


def test_disabled_generation_cannot_relax_edit_precision(project_tmp: Path) -> None:
    local = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
        "local_services"
    ]["qwen-image"]
    local["dtype"] = "float32"
    assert LocalEditorSettings.model_validate(local).dtype == "float32"
    assert (
        qwen_config(
            project_tmp,
            dtype="float32",
            generation_settings_json=settings(mode="disabled").model_dump_json(),
        ).dtype
        == "float32"
    )
    # PREC explicitly qualifies the F32 source path; generation cannot admit F16.
    local["dtype"] = "float16"
    with pytest.raises(ValueError, match="dtype"):
        LocalEditorSettings.model_validate(local)
    with pytest.raises(ValueError):
        qwen_config(
            project_tmp,
            dtype="float16",
            generation_settings_json=settings(mode="disabled").model_dump_json(),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [False, True])
async def test_smoke_distinct_seed_groups_httpx2_and_arbitrary_failure_marker(
    tmp_path: Path, monkeypatch: Any, failure: bool
) -> None:
    spec = importlib.util.spec_from_file_location(
        "generation_smoke_fix_test", ROOT / "scripts/qwen21_generation_smoke.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    seeds = []
    config = client_settings(request=settings(n=2))

    class ClientBoundaryDouble:
        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        async def generate(self, *args: Any, **kwargs: Any) -> Any:
            seeds.append(kwargs["seed"])
            if failure:
                raise ValueError("private prompt diagnostic")
            return {"images": (image_bytes(), image_bytes())}

    monkeypatch.setattr(
        module,
        "load_runtime_settings",
        lambda *args: SimpleNamespace(
            settings=SimpleNamespace(
                generation_pipeline=SimpleNamespace(
                    select_generator=lambda generator_id: (
                        "double-generator",
                        SimpleNamespace(client=config),
                    )
                )
            )
        ),
    )
    monkeypatch.setattr(module, "resolve_project_path", lambda *args, **kwargs: tmp_path / "owned")
    monkeypatch.setattr(
        module.AsyncImageGenerationClient,
        "from_resolved",
        lambda *args, **kwargs: ClientBoundaryDouble(),
    )
    preflight_gate_passes(monkeypatch, module)
    status = await module.run(
        SimpleNamespace(
            project_root=ROOT,
            config=["double"],
            output="unused",
            prompt="p",
            enhanced_prompt=None,
            generator=None,
            count=3,
            preflight_profile=DOUBLE_PROFILE,
        )
    )
    report = json.loads(
        (tmp_path / "owned/environment-and-results.json").read_text(encoding="utf-8")
    )
    assert status == int(failure)
    assert "httpx2" in report["client_versions"]
    if failure:
        assert report["failure_code"] == "smoke_failed"
        assert "private prompt" not in json.dumps(report)
    else:
        assert seeds == [5, 7, 9]


def bind_report(
    root: Path, policy: Any, identity: Any, deployment: Any, *, supported: Any = WIRE_FIELDS
) -> Any:
    report = {
        "schema": GENERATION_EVIDENCE,
        "evidence_type": "gpu_live",
        "identity": identity,
        "policy_sha256": policy.policy_digest(),
        "implementation_sha256": __import__(
            "image_correction.image_generation", fromlist=["implementation_digest"]
        ).implementation_digest(),
        "deployment": deployment,
        "supported_fields": sorted(supported),
        "passed": True,
    }
    # Synthetic attestation bytes test binding only, never live qualification.
    data = json.dumps(report).encode()
    (root / "runs").mkdir(exist_ok=True)
    (root / "runs/evidence.json").write_bytes(data)
    return policy.model_copy(
        update={
            "mode": "qualified",
            "evidence_path": "runs/evidence.json",
            "evidence_sha256": hashlib.sha256(data).hexdigest(),
        }
    )


def qualified_app(
    root: Path, monkeypatch: Any, *, supported: Any = WIRE_FIELDS
) -> tuple[Any, Any, Any]:
    import image_correction.images_edit_served_evidence as served

    runtime = {"cpu_metadata_double": "pinned"}
    monkeypatch.setattr(served, "served_runtime_identity", lambda: runtime.copy())
    service, _double, record = image_service()
    policy = bind_report(
        root,
        settings(),
        service.generation_identity(),
        {"test": "double", "runtime": runtime},
        supported=supported,
    )
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=policy,
        generation_root=root,
        generation_deployment={"test": "double"},
    )
    return app, service, record


@pytest.mark.asyncio
@pytest.mark.parametrize("omitted", ["seed", "num_inference_steps", "precision", "enhanced_prompt"])
async def test_qualified_server_refuses_each_unqualified_requested_field(
    tmp_path: Path, monkeypatch: Any, omitted: str
) -> None:
    app, service, record = qualified_app(tmp_path, monkeypatch, supported=WIRE_FIELDS - {omitted})
    values = {
        "seed": 6,
        "num_inference_steps": 4,
        "precision": "bfloat16",
        "enhanced_prompt": "enhanced",
    }
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/v1/images/generations",
                json={
                    "model": service.capabilities.model_id,
                    "prompt": "p",
                    omitted: values[omitted],
                },
            )
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "runtime_field_unsupported"
            assert response.json()["error"]["param"] == omitted
        assert record.get("gen_batches", []) == []
    finally:
        service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", ["request_sha256", "identity", "size", "image_sha256s"])
@pytest.mark.parametrize("qualified", [True, False])
async def test_managed_client_rejects_each_mismatched_receipt(
    tmp_path: Path, changed: str, qualified: bool
) -> None:
    config = client_settings()
    if qualified:
        config = config.model_copy(
            update={
                "request": bind_report(
                    tmp_path, config.request, config.identity, config.deployment()
                )
            }
        )

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            raw = {**kwargs, **kwargs.pop("extra_body")}
            raw.pop("extra_body", None)
            request = normalize_generation(raw, config.request, request_id="server-owned")
            response = generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )
            replacements = {
                "request_sha256": "0" * 64,
                "identity": {**config.identity, "model": "other"},
                "size": "64x32",
                "image_sha256s": ["0" * 64],
            }
            response["generation"][changed] = replacements[changed]
            return response

    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    ) as client:
        with pytest.raises(GenerationError, match="generation_binding_mismatch"):
            await client.generate("p", seed=6, num_inference_steps=4)


@pytest.mark.asyncio
@pytest.mark.parametrize("side", ["server", "client"])
async def test_qualified_requests_keep_heartbeat_and_cache_loaded_source_identity(
    tmp_path: Path, monkeypatch: Any, side: str
) -> None:
    import image_correction.editor_service as server_module
    import image_correction.image_generation as generation
    import image_correction.image_generation_client as client_module
    import image_correction.images_edit_served_evidence as served

    source_calls = []
    runtime_calls = []
    read_calls = []

    def source_double() -> str:
        source_calls.append(True)
        time.sleep(0.12)
        return "f" * 64

    def runtime_double() -> Any:
        runtime_calls.append(True)
        time.sleep(0.12)
        return {"cpu_metadata_double": "pinned"}

    monkeypatch.setattr(generation, "implementation_digest", source_double)
    monkeypatch.setattr(served, "served_runtime_identity", runtime_double)
    recheck = getattr(generation, "recheck_generation_evidence", None)

    def slow_read(*args: Any) -> Any:
        read_calls.append(True)
        time.sleep(0.12)
        return recheck(*args)

    if recheck is not None:
        monkeypatch.setattr(server_module, "recheck_generation_evidence", slow_read)
        monkeypatch.setattr(client_module, "recheck_generation_evidence", slow_read)
    service = None
    if side == "server":
        service, _double, _record = image_service()
        policy = bind_report(
            tmp_path,
            settings(),
            service.generation_identity(),
            {"test": "double", "runtime": {"cpu_metadata_double": "pinned"}},
        )
        app = create_editor_app(
            service,
            images_edit=EditSettings("none", ("seed",)),
            images_generations=policy,
            generation_root=tmp_path,
            generation_deployment={"test": "double"},
        )
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

        async def send() -> Any:
            response = await client.post(
                "/v1/images/generations",
                json={"model": service.capabilities.model_id, "prompt": "p"},
            )
            assert response.status_code == 200
    else:
        config = client_settings()
        # bind_report imports the real function; patch its global here for a fast synthetic report.
        config = config.model_copy(
            update={
                "request": bind_report(
                    tmp_path, config.request, config.identity, config.deployment()
                )
            }
        )

        class TransportBoundaryDouble:
            async def generate(self, **kwargs: Any) -> Any:
                raw = {**kwargs, **kwargs.pop("extra_body")}
                raw.pop("extra_body", None)
                request = normalize_generation(raw, config.request, request_id="server-owned")
                return generated(request, config.identity).response(
                    request, identity=config.identity, max_bytes=10000
                )

        client = AsyncImageGenerationClient(
            config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
        )

        async def send() -> Any:
            assert (await client.generate("p"))["qualified"]

    counts = (len(source_calls), len(runtime_calls))
    ticks = []
    running = True

    async def heartbeat() -> None:
        while running:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.005)

    pulse = asyncio.create_task(heartbeat())
    try:
        await asyncio.sleep(0)
        await asyncio.gather(send(), send())
        assert counts == (len(source_calls), len(runtime_calls))
        if recheck is not None:
            assert len(read_calls) == 2
        assert max(b - a for a, b in pairwise(ticks)) < 0.08
        # Every handoff still checks evidence bytes; replacement cannot authorize compute.
        path = tmp_path / "runs/evidence.json"
        path.write_bytes(path.read_bytes() + b" ")
        if side == "server":
            assert (await client.get("/v1/images/generations/capabilities")).status_code == 503
        else:
            with pytest.raises(GenerationError, match="generation_evidence_invalid"):
                await client.generate("p")
    finally:
        running = False
        await pulse
        await client.aclose() if side == "server" else await client.close()
        if service is not None:
            service.close()


@pytest.mark.parametrize(
    "listener,expected",
    [
        ("flux2-klein", "c34901247ab3fd94f00e1efb0d772d618470ece1d8fdce78ff6c3693a3467b05"),
        ("qwen-image", "ec2cefe5eb161c9c9e48a93ba35855455f301c3655956bb7461a013e1eaefdde"),
        ("qwen-image-2048", "5009d03a4c922c7022a797dbebee909e4b26e2f4414cb1b4f0287fd493769af9"),
        ("sdxl", "bd5db9ff9276f61dac1805c4f178399efb853d78e8e9fa03d1b1a6397965fc57"),
    ],
)
def test_removed_config_keys_leave_listener_digest_bytes_unchanged(
    listener: str, expected: str
) -> None:
    # R3-CONFIG-EFFECT-FOLLOWUP Q2: removing restating or pinned keys must not change the
    # recorded listener identity. Re-pinned once by R3-CI-FIX16: R3-SERVICE-RESOURCES B3
    # (b9f81091) moved 17 deployment keys (device, gpu_ids, gpu_count, worker counts, host RAM
    # and VRAM floors/fractions, WeeLLM byte budgets, residency, idle grace, warm-pool switch)
    # into the bound ``resources`` block and renamed ``gpu_sharing`` to ``gpu_lease``; the
    # Q2 constants are unchanged (see the next test). The values were identical on Windows
    # and Ubuntu in CI run 39000861347. Re-pinned again by n7ci1 for the FLUX and both Qwen
    # listeners (SDXL unchanged): decision 994 (commit 530e7074) binds the generic
    # ``prompt_contract`` block into the digest (FLUX renamed its ``flux_prompt_contract`` key;
    # Qwen gains the contract it did not bind before and its ``qwen_image.max_prompt_tokens``
    # moved into it). The values match CI run 49994685803 on Windows and Ubuntu.
    from image_correction.managed_service_server import generation_listener_digest

    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    local = LocalEditorSettings.model_validate(raw["editor"]["local_services"][listener])
    assert generation_listener_digest(local) == expected


def test_listener_digest_still_binds_the_removed_constants_under_their_old_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The Q2 invariant independent of the pins: every removed constant stays in the material.
    import image_correction.managed_service_server as server
    from image_correction.config import OFFLINE_ARTIFACT_LOADING

    seen: list[dict[str, Any]] = []
    original = server.json_digest
    monkeypatch.setattr(
        server, "json_digest", lambda material: (seen.append(material), original(material))[1]
    )
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    local = LocalEditorSettings.model_validate(raw["editor"]["local_services"]["sdxl"])
    server.generation_listener_digest(local)
    material = seen[0]
    assert OFFLINE_ARTIFACT_LOADING
    assert {name: material[name] for name in OFFLINE_ARTIFACT_LOADING} == dict(
        OFFLINE_ARTIFACT_LOADING
    )
    assert material["service"]["server_workers"] == server.LISTENER_SERVER_WORKERS


def test_generation_listener_digest_and_consistent_evidence_pair(project_tmp: Path) -> None:
    from image_correction.managed_service_server import generation_listener_digest

    local = LocalEditorSettings.model_validate(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
            "local_services"
        ]["qwen-image"]
    )
    original = generation_listener_digest(local)
    for field in (
        "capability_evidence_sha256",
        "concurrency_evidence_sha256",
        "capability_evidence_path",
        "concurrency_evidence_path",
    ):
        modified = local.model_copy(
            update={
                "service": local.service.model_copy(
                    update={field: "a" * 64 if field.endswith("sha256") else "runs/other.json"}
                )
            }
        )
        assert generation_listener_digest(modified) == original
    for edit_field, value in (
        ("inference_steps", 9),
        ("guidance_scale", 3.0),
        ("reference_hard_limit", 9),
        ("images_edit", None),
    ):
        assert generation_listener_digest(local.model_copy(update={edit_field: value})) == original
    changed = local.model_copy(update={"base_url": "http://127.0.0.1:8112/v1"})
    assert generation_listener_digest(changed) != original
    # No fixed point: E can be serialized first, then G, then references installed.
    backend = qwen_config(project_tmp)
    edit_data = json.dumps(
        {"config_sha256": _base_config_sha256(backend, process_config(backend))}
    ).encode()
    edit_sha = hashlib.sha256(edit_data).hexdigest()
    local = local.model_copy(
        update={
            "service": local.service.model_copy(update={"capability_evidence_sha256": edit_sha})
        }
    )
    from image_correction.image_generation import require_generation_evidence

    deployment = {"listener_sha256": generation_listener_digest(local)}
    identity = {"test_identity": "labelled CPU double"}
    qualified = bind_report(project_tmp, settings(), identity, deployment)
    report = require_generation_evidence(project_tmp, qualified, identity, deployment=deployment)
    assert report is not None and report["deployment"] == deployment
    backend = replace(backend, generation_settings_json=qualified.model_dump_json())
    assert json.loads(edit_data)["config_sha256"] == _base_config_sha256(
        backend, process_config(backend)
    )
    assert report["deployment"]["listener_sha256"] == original


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime", ["sglang_diffusion", "vllm_omni"])
@pytest.mark.parametrize("qualified", [False, True])
async def test_external_supported_request_fields_and_fixed_precision(
    tmp_path: Path, runtime: str, qualified: bool
) -> None:
    config = client_settings(
        runtime=runtime,
        server_fixed_fields=("precision",),
        extension_map={
            "seed": "seed",
            "num_inference_steps": "num_inference_steps",
            "true_cfg_scale": "true_cfg_scale",
        },
    )
    if qualified:
        config = config.model_copy(
            update={
                "request": bind_report(
                    tmp_path,
                    config.request,
                    config.identity,
                    config.deployment(),
                    supported=WIRE_FIELDS - {"precision", "negative_prompt"},
                )
            }
        )
    calls = []

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            return {"created": 1, "data": [{"b64_json": base64.b64encode(image_bytes()).decode()}]}

    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    ) as client:
        assert (await client.generate("p", seed=7))["images"]
        assert calls[0]["extra_body"] == {
            "seed": 7,
            "num_inference_steps": 3,
            "true_cfg_scale": 1.0,
        }
        with pytest.raises(GenerationError) as error:
            await client.generate("p", negative_prompt="blur", true_cfg_scale=2.0)
        assert (
            error.value.code == "runtime_field_unsupported"
            and error.value.param == "negative_prompt"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value", [("seed", 6), ("num_inference_steps", 4), ("true_cfg_scale", 2.0)]
)
async def test_external_fixed_value_override_refused_before_transport(
    tmp_path: Path, field: str, value: Any
) -> None:
    config = client_settings(
        runtime="vllm_omni",
        server_fixed_fields=(field, "precision"),
        extension_map={
            key: key
            for key in ("seed", "num_inference_steps", "true_cfg_scale", "negative_prompt")
            if key != field
        },
    )
    client = AsyncImageGenerationClient(config, tmp_path, lambda: "dummy", transport=object())
    try:
        fields = {field: value}
        if field == "true_cfg_scale":
            fields["negative_prompt"] = "blur"
        with pytest.raises(GenerationError) as error:
            await client.generate("p", **fields)
        assert error.value.code == "runtime_field_unsupported" and error.value.param == field
    finally:
        await client.close()


@pytest.mark.parametrize(
    "fixed,mapping",
    [
        (("seed", "seed"), {}),
        (("seed",), {"seed": "seed"}),
        (("unknown",), {}),
        (("precision",), None),
    ],
)
def test_fixed_field_configuration_refusals(fixed: Any, mapping: Any) -> None:
    with pytest.raises(ValueError):
        client_settings(server_fixed_fields=fixed, extension_map={} if mapping is None else mapping)


@pytest.mark.asyncio
async def test_8gb_admission_rejects_2048_resolution(tmp_path: Path) -> None:
    # Configured envelope refusal; this does not establish physical 8 GB fit.
    local = LocalEditorSettings.model_validate(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
            "local_services"
        ]["qwen-image"]
    )
    assert local.images_generations.max_side < 2048
    service, double, record = image_service()
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=local.images_generations.model_copy(update={"mode": "qualification"}),
        generation_root=tmp_path,
        generation_deployment={"test": "double"},
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/v1/images/generations",
                json={"model": service.capabilities.model_id, "prompt": "p", "size": "2048x2048"},
            )
            assert (
                response.status_code == 400
                and response.json()["error"]["code"] == "size_geometry_unsupported"
            )
        assert not double.started.is_set() and record.get("gen_batches", []) == []
    finally:
        service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [1, 3])
async def test_client_concurrency_override_changes_admission(tmp_path: Path, limit: int) -> None:
    release = asyncio.Event()
    calls = []
    config = client_settings(max_concurrent_requests=limit, request_timeout_seconds=5.0)

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            calls.append(True)
            await release.wait()
            raw = {**kwargs, **kwargs.pop("extra_body")}
            raw.pop("extra_body", None)
            request = normalize_generation(raw, config.request, request_id="server-owned")
            return generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )

    client = AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    )
    tasks = [asyncio.create_task(client.generate("p")) for _ in range(limit)]
    try:
        async with asyncio.timeout(2):
            while len(calls) < limit:
                await asyncio.sleep(0.001)
        with pytest.raises(GenerationError) as error:
            await client.generate("p")
        assert error.value.code == "overloaded" and error.value.status == 429
    finally:
        release.set()
        await asyncio.gather(*tasks)
        await client.close()


@pytest.mark.asyncio
async def test_client_candidate_limit_override_changes_decoding(tmp_path: Path) -> None:
    data = image_bytes()
    for limit in (len(data) - 1, len(data)):
        config = client_settings(max_candidate_bytes=limit)

        class TransportBoundaryDouble:
            async def generate(self, bound_config: Any = config, **kwargs: Any) -> Any:
                raw = {**kwargs, **kwargs.pop("extra_body")}
                raw.pop("extra_body", None)
                request = normalize_generation(raw, bound_config.request, request_id="server-owned")
                return generated(request, bound_config.identity).response(
                    request, identity=bound_config.identity, max_bytes=10000
                )

        async with AsyncImageGenerationClient(
            config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
        ) as client:
            if limit < len(data):
                with pytest.raises(GenerationError, match="invalid_output"):
                    await client.generate("p")
            else:
                assert (await client.generate("p"))["images"]
    with pytest.raises(ValueError):
        client_settings(max_candidate_bytes=0)


@pytest.mark.asyncio
async def test_double_cancel_cannot_leak_active_count_while_condition_is_held(
    tmp_path: Path,
) -> None:
    started = asyncio.Event()

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            started.set()
            await asyncio.Event().wait()

    client = AsyncImageGenerationClient(
        client_settings(request_timeout_seconds=5.0),
        tmp_path,
        lambda: "dummy",
        transport=TransportBoundaryDouble(),
    )
    task = asyncio.create_task(client.generate("p"))
    await started.wait()
    async with client._condition:
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client._active == 0
    async with asyncio.timeout(1):
        await client.close()


def test_managed_client_refuses_incompatible_local_listener() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    example = yaml.safe_load(
        (ROOT / "configs/qwen-image-2-1.example.yaml").read_text(encoding="utf-8")
    )
    raw["generation_pipeline"] = example["generation_pipeline"]
    generator_client(raw)["request"]["mode"] = "qualification"
    raw["editor"]["local_services"] = {}
    assert raw["editor"]["local"]["backend"] != "qwen_image_2_1"
    with pytest.raises(ValueError, match="requires a managed Qwen"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize("trace", [False, True])
async def test_logger_redacts_auth_header(tmp_path: Path, caplog: Any, trace: bool) -> None:
    import logging

    from test_image_generation import (
        test_keyed_sdk_refuses_pool_debug_without_logging_credential,
        test_sdk_response_boundary_bounds_errors_and_closes_every_stream,
    )

    key = "dummy-generation-credential-32-characters"
    if trace:
        await test_keyed_sdk_refuses_pool_debug_without_logging_credential(tmp_path, caplog)
    else:
        # Real SDK debug logger sees only the sanitized boundary; no provider header/body echo.
        with caplog.at_level(logging.DEBUG, logger="openai"):
            await test_sdk_response_boundary_bounds_errors_and_closes_every_stream(
                tmp_path, "reflected"
            )
    assert key not in caplog.text and "Bearer " + key not in caplog.text


@pytest.mark.parametrize("diagnostic", [False, True])
def test_worker_generation_failure_redacts_positive_and_negative_prompts(
    project_tmp: Path, monkeypatch: Any, diagnostic: bool
) -> None:
    import image_correction.editor_worker as worker
    from image_correction.editor_worker_protocol import encode_frame, read_frame
    from image_correction.image_generation import generation_batch_payload

    policy = settings(true_cfg_scale=2.0, negative_prompt="negative-private-text")
    request = normalize_generation({"prompt": "positive-private-text"}, policy)
    backend = qwen_config(project_tmp, generation_settings_json=policy.model_dump_json())
    config = process_config(backend)
    launch = asdict(config)
    # The adapter omits the key for a listener without the capability (never ``null``).
    assert launch.pop("reference_generation") is None
    launch["backend_id"] = "qwen_image_2_1"
    launch["qwen_diagnostic"] = diagnostic
    # Labelled environment/loader boundary doubles; no child, torch import or model load.
    monkeypatch.setattr(worker.sys, "prefix", str(project_tmp / ".venv"))
    # As launched: the parent names its package root (``process_origin``).
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    import image_correction.editor_process as process

    monkeypatch.setattr(
        process, "project_editor_python", lambda *args: Path("labelled-interpreter-double")
    )

    def failed(*args: Any) -> Any:
        raise RuntimeError("positive-private-text / negative-private-text")

    monkeypatch.setattr(worker, "_run_text_generation", failed)
    output = io.BytesIO()
    diagnostics = io.StringIO()
    result = worker._run_generation(
        json.dumps(launch, default=str),
        3,
        io.BytesIO(encode_frame(generation_batch_payload((request,), 3), 16000000)),
        output,
        diagnostics,
    )
    assert result == 1
    assert "positive-private-text" not in diagnostics.getvalue()
    assert "negative-private-text" not in diagnostics.getvalue()
    if not diagnostic:
        assert "redacted-request-text" in diagnostics.getvalue()
    else:
        assert "Edit diagnostics cannot launch text generation" in diagnostics.getvalue()
    output.seek(0)
    assert read_frame(output, 16000000)["code"] == "runtime_failed"


@pytest.mark.parametrize("mode", ["L", "CMYK"])
def test_unsupported_vae_modes_have_precise_refusal(project_tmp: Path, mode: str) -> None:
    backend = Qwen21ReferenceEditBackend(
        qwen_config(project_tmp, generation_settings_json=settings().model_dump_json()),
        tokenizer_loader=_tokenizer_loader,
    )

    class PipelineBoundaryDouble:
        def __call__(self, *, negative_prompt: Any, **kwargs: Any) -> Any:
            return SimpleNamespace(images=[Image.new(mode, (32, 32))])

    backend._pipeline = PipelineBoundaryDouble()
    backend._torch = fake_torch()
    request = normalize_generation({"prompt": "p"}, settings())
    try:
        with pytest.raises(GenerationError, match="output_mode_unsupported"):
            backend.generate_batch((GenerationWorkItem(request, time.monotonic() + 1),))
    finally:
        backend.unload()


@pytest.mark.parametrize("shape", ["nested", "unwrapped", "attribute", "bad"])
def test_edit_error_mapper_sweeps_openai_error_shapes(shape: str) -> None:
    from image_correction.openai_images_editor import _server_error_code

    payload = {"code": "prompt_too_long"}
    error = Exception("provider detail")
    if shape == "nested":
        error.body = {"error": payload}
    elif shape == "unwrapped":
        error.body = payload
    elif shape == "attribute":
        error.code = "prompt_too_long"
    else:
        error.body = {"error": {"code": "private invalid code"}}
    assert _server_error_code(error) == ("prompt_too_long" if shape != "bad" else None)


@pytest.mark.asyncio
async def test_external_fixed_negative_prompt_refuses_changed_value(tmp_path: Path) -> None:
    config = client_settings(
        runtime="sglang_diffusion",
        request=settings(true_cfg_scale=2.0, negative_prompt="blur"),
        server_fixed_fields=("negative_prompt", "precision"),
        extension_map={key: key for key in ("seed", "num_inference_steps", "true_cfg_scale")},
    )
    client = AsyncImageGenerationClient(config, tmp_path, lambda: "dummy", transport=object())
    try:
        with pytest.raises(GenerationError) as error:
            await client.generate("p", negative_prompt="grain")
        assert (
            error.value.code == "runtime_field_unsupported"
            and error.value.param == "negative_prompt"
        )
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, -1])
async def test_smoke_invalid_count_refuses_before_artifacts(tmp_path: Path, count: int) -> None:
    spec = importlib.util.spec_from_file_location(
        "generation_smoke_count_test", ROOT / "scripts/qwen21_generation_smoke.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(ValueError, match="count"):
        await module.run(SimpleNamespace(project_root=ROOT, count=count))


def test_smoke_package_metadata_absence_is_explicit(monkeypatch: Any) -> None:
    spec = importlib.util.spec_from_file_location(
        "generation_smoke_metadata_test", ROOT / "scripts/qwen21_generation_smoke.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def unavailable(name: str) -> Any:
        raise module.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(module.importlib.metadata, "version", unavailable)
    assert module._package_version("httpx2") == "unrecorded"


@pytest.mark.asyncio
async def test_qualified_evidence_read_uses_client_total_deadline(
    tmp_path: Path, monkeypatch: Any
) -> None:
    import threading

    import image_correction.image_generation_client as module

    config = client_settings(request_timeout_seconds=0.02)
    config = config.model_copy(
        update={
            "request": bind_report(tmp_path, config.request, config.identity, config.deployment())
        }
    )
    calls = []
    finished = threading.Event()
    original = module.recheck_generation_evidence

    def slow_read(*args: Any) -> Any:
        try:
            time.sleep(0.12)
            return original(*args)
        finally:
            finished.set()

    monkeypatch.setattr(module, "recheck_generation_evidence", slow_read)

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            calls.append(True)
            raw = {**kwargs, **kwargs.pop("extra_body")}
            raw.pop("extra_body", None)
            request = normalize_generation(raw, config.request, request_id="server-owned")
            return generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )

    client = AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    )
    try:
        with pytest.raises(GenerationError) as error:
            await client.generate("p")
        assert error.value.code == "deadline_exceeded" and error.value.status == 504
        assert calls == [] and client._active == 0
    finally:
        assert await asyncio.to_thread(finished.wait, 1.0)
        await client.close()


@pytest.mark.asyncio
async def test_client_deadline_checked_after_bounded_output_validation(
    tmp_path: Path, monkeypatch: Any
) -> None:
    import image_correction.image_generation_client as module

    original = module.decode_image

    def slow_decode(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.08)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "decode_image", slow_decode)
    config = client_settings(request_timeout_seconds=0.02)

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            raw = {**kwargs, **kwargs.pop("extra_body")}
            raw.pop("extra_body", None)
            request = normalize_generation(raw, config.request, request_id="server-owned")
            return generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )

    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    ) as client:
        with pytest.raises(GenerationError) as error:
            await client.generate("p")
        assert error.value.code == "deadline_exceeded" and error.value.status == 504
        assert client._active == 0


@pytest.mark.asyncio
async def test_cached_client_binding_owns_configuration_and_metadata_copies(tmp_path: Path) -> None:
    config = client_settings()
    expected_identity = dict(config.identity)
    config = config.model_copy(
        update={
            "request": bind_report(tmp_path, config.request, config.identity, config.deployment())
        }
    )
    calls = []

    class TransportBoundaryDouble:
        async def generate(self, **kwargs: Any) -> Any:
            calls.append({**kwargs, "extra_body": dict(kwargs["extra_body"])})
            raw = {**kwargs, **kwargs.pop("extra_body")}
            raw.pop("extra_body", None)
            request = normalize_generation(raw, settings(), request_id="server-owned")
            return generated(request, expected_identity).response(
                request, identity=expected_identity, max_bytes=10000
            )

    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=TransportBoundaryDouble()
    ) as client:
        result = await client.generate("p")
        result["identity"]["model"] = "mutated-result"
        config.identity["model"] = "mutated-input"
        config.extension_map["seed"] = "guidance_scale"
        view = client.settings
        view.identity["model"] = "mutated-view"
        view.extension_map["seed"] = "guidance_scale"
        assert (await client.generate("p", seed=7))["identity"] == expected_identity
        assert calls[1]["model"] == expected_identity["model"]
        assert calls[1]["extra_body"]["seed"] == 7
        assert "guidance_scale" not in calls[1]["extra_body"]
