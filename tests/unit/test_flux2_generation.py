"""CPU contracts: real FLUX policy/adapters/scheduler, labelled pipeline-call doubles."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
from pydantic import ValidationError
from test_flux2_editor import (
    FakeFiniteResult,
    FakeGenerator,
    FakeTensor,
    NativePipeline,
    backend_config,
    flux_capabilities,
)
from test_flux2_multireference import _reference_request
from test_image_generation import settings as qwen_settings
from test_local_editor import make_request, png

from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.editor_contracts import EditRequest
from image_correction.editor_service import (
    EditorManagedService,
    create_editor_app,
)
from image_correction.flux2_image_backend import Flux2ImageBackend
from image_correction.flux2_operations import (
    FluxGlobalEditSettings,
    global_edit_capability,
    require_global_edit_evidence,
)
from image_correction.image_generation import (
    FluxGenerationSettings,
    GenerationEncodingSettings,
    GenerationError,
    GenerationWorkItem,
    normalize_generation,
    parse_generation_settings,
)
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem, LocalEditorError
from image_correction.managed_service_server import (
    generation_listener_digest,
    global_edit_listener_projection,
)
from tests.config_factories import make_editor_service_config
from tests.support.precision import precision_backends
from tests.support.resource_profiles import gpu_resource_overrides

ROOT = Path(__file__).resolve().parents[2]
assert Path(__import__("image_correction").__file__).resolve().is_relative_to(ROOT / "src")


def policy(**updates: Any) -> FluxGenerationSettings:
    values = qwen_settings().model_dump()
    values.update(
        geometry_multiple=16,
        min_cfg=1.0,
        max_cfg=1.0,
        min_side=16,
        max_side=64,
        size="32x32",
    )
    values.update(updates)
    values.setdefault("min_seed", 0)
    return FluxGenerationSettings.model_validate(values)


def global_policy(**updates: Any) -> FluxGlobalEditSettings:
    values = {
        "mode": "qualification",
        "guidance_scale": 1.0,
        "inference_steps": 4,
        "evidence_path": None,
        "evidence_sha256": None,
        "reference_hard_limit": 0,
        "reference_soft_limit": 0,
        "reference_overflow_mode": "strict",
        "max_total_reference_pixels": 1,
    }
    values.update(updates)
    return FluxGlobalEditSettings.model_validate(values)


class RegularPipeline(NativePipeline):
    """Labelled CPU double for the exact regular Klein call and finite-value hooks."""

    def __init__(self) -> None:
        super().__init__()
        self.vae_scale_factor = 8
        self.config = SimpleNamespace(is_distilled=True)
        self.transformer.dtype = "bf16"
        self.text_encoder = SimpleNamespace(dtype="bf16")
        self.entered: threading.Event | None = None
        self.release: threading.Event | None = None

    def __call__(
        self,
        *,
        prompt,
        image,
        height,
        width,
        num_inference_steps,
        guidance_scale,
        generator,
        num_images_per_prompt,
        output_type,
        return_dict,
        callback_on_step_end,
        callback_on_step_end_tensor_inputs,
        max_sequence_length,
    ):
        if self.entered is not None:
            self.entered.set()
        if self.release is not None:
            assert self.release.wait(30)
        if self.raise_error is not None:
            raise self.raise_error
        self.transformer.emit()
        callback_on_step_end(self, 0, 0, {"latents": FakeTensor(finite=self.mask_blend_finite)})
        self.calls.append(
            {
                "prompt": prompt,
                "image": image,
                "height": height,
                "width": width,
                "num_inference_steps": num_inference_steps,
                "guidance_scale": guidance_scale,
                "generator": generator,
                "num_images_per_prompt": num_images_per_prompt,
                "output_type": output_type,
                "return_dict": return_dict,
                "max_sequence_length": max_sequence_length,
            }
        )
        images = [Image.new("RGB", (width, height), (3, 4, 5)) for _ in prompt]
        return SimpleNamespace(
            images=images if self.result_images == "default" else self.result_images
        )


def fake_torch() -> Any:
    # Labelled selector double: the regular call runs inside the owned PREC scope.
    return SimpleNamespace(
        bfloat16="bf16",
        float32="f32",
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
        backends=precision_backends(),
        get_float32_matmul_precision=lambda: "highest",
    )


def backend(
    root: Path, pipeline: RegularPipeline, *, torch_double: Any = None, **changes: Any
) -> Flux2ImageBackend:
    config = replace(
        backend_config(root),
        guidance_scale=1.0,
        generation_settings_json=policy().model_dump_json(),
        global_edit_settings_json=global_policy(
            reference_hard_limit=changes.get("reference_hard_limit", 0),
            reference_soft_limit=changes.get("reference_soft_limit", 0),
            max_total_reference_pixels=changes.get("max_total_reference_pixels", 1),
        ).model_dump_json(),
    )
    config = replace(config, **changes)
    torch = fake_torch() if torch_double is None else torch_double
    return Flux2ImageBackend(config, pipeline_loader=lambda _: (pipeline, torch))


def work(raw: dict[str, Any], request_id: str = "gen") -> GenerationWorkItem:
    return GenerationWorkItem(
        normalize_generation(raw, policy(), request_id=request_id), time.monotonic() + 30
    )


def test_generation_exact_arguments_count_seed_precision_and_output(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    request = work(
        {
            "prompt": "plain",
            "enhanced_prompt": "enhanced",
            "size": "48x32",
            "num_inference_steps": 7,
            "n": 2,
            "seed": 17,
        }
    )
    try:
        (result,) = core.generate_batch((request,))
        call = pipe.calls[0]
        assert call["prompt"] == ["enhanced", "enhanced"] and call["image"] is None
        assert call["height"] == 32 and call["width"] == 48 and call["num_inference_steps"] == 7
        assert call["guidance_scale"] == 1.0 and call["num_images_per_prompt"] == 1
        assert [generator.seed for generator in call["generator"]] == [17, 18]
        assert call["max_sequence_length"] == policy().max_prompt_tokens
        assert (
            len(
                result.validate_for(
                    request.request, identity=core.generation_identity(), max_bytes=1_000_000
                )
            )
            == 2
        )
        with pytest.raises(LocalEditorError, match="single-use"):
            core.generate_batch((request,))
    finally:
        core.unload()
    assert not core.loaded and pipe.transformer.handle.removed


@given(
    width=st.integers(1, 90),
    height=st.integers(1, 90),
    seed=st.integers(-5, 105),
    n=st.integers(0, 4),
)
def test_request_policy_property(width: int, height: int, seed: int, n: int) -> None:
    expected = (
        width % 16 == 0
        and height % 16 == 0
        and 16 <= width <= 64
        and 16 <= height <= 64
        and width * height <= 4096
        and 1 <= n <= 2
        and 0 <= seed <= 99
        and seed + n - 1 <= 99
    )
    raw = {"prompt": "a mug", "size": f"{width}x{height}", "seed": seed, "n": n}
    if expected:
        result = normalize_generation(raw, policy())
        assert result.dimensions == (width, height) and result.seed == seed and result.n == n
    else:
        with pytest.raises(GenerationError):
            normalize_generation(raw, policy())


@pytest.mark.parametrize(
    "raw",
    [
        {"negative_prompt": "bad"},
        {"true_cfg_scale": 2.0},
        {"precision": "float32"},
        {"n": True},
        {"seed": True},
        {"size": "\uff13\uff12x32"},
        {"size": "032x32"},
        {"unknown": 1},
    ],
)
def test_ineffective_or_malformed_fields_refused(raw: dict[str, Any]) -> None:
    with pytest.raises(GenerationError):
        normalize_generation({"prompt": "x", **raw}, policy())


@pytest.mark.parametrize("key", list(policy().model_dump()))
def test_generation_missing_key_refusal(key: str) -> None:
    values = policy().model_dump()
    values.pop(key)
    # Additive generic compatibility fields retain Qwen defaults; FLUX listener enforces them.
    if key == "geometry_multiple":
        local = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
            "local_services"
        ]["flux2-klein"]
        local["images_generations"] = {**values, "mode": "qualification"}
        with pytest.raises((ValueError, ValidationError)):
            LocalEditorSettings.model_validate(local)
    else:
        with pytest.raises((ValueError, ValidationError)):
            FluxGenerationSettings.model_validate(values)


def test_guidance_is_artifact_bound_and_the_policy_digest_keeps_its_bytes() -> None:
    # Decision 369 (Q4): the retired ``guidance_mode`` key is refused, the distilled policy
    # is a source constant and the digest equals the one computed with the old key.
    with pytest.raises(ValidationError):
        FluxGenerationSettings.model_validate(
            {**policy().model_dump(), "guidance_mode": "distilled"}
        )
    assert policy().guidance_policy() == "distilled"
    old_values = policy().model_dump(
        mode="json", exclude={"mode", "evidence_path", "evidence_sha256"}
    )
    old_values["guidance_mode"] = "distilled"
    old_digest = hashlib.sha256(
        json.dumps(old_values, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    assert policy().policy_digest() == old_digest
    assert parse_generation_settings(policy().model_dump_json()) == policy()


def global_request(count: int = 0) -> EditRequest:
    base = (
        _reference_request(count)
        if count
        else make_request(
            "global",
            active_capabilities=flux_capabilities(),
            source_bytes=png(16, 16, color=(1, 2, 3)),
            mask_bytes=png(16, 16, color=255),
        )
    )
    values = base.model_dump()
    values.update(
        capabilities=global_edit_capability(base.capabilities).model_dump(),
        selected_mask_transport="none",
        native_mask=None,
        preservation_mode="semantic",
    )
    return EditRequest.model_validate(values)


def test_global_source_and_ordered_references_have_no_mask(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    core = backend(
        project_tmp,
        pipe,
        reference_evaluation_enabled=True,
        reference_size_policy="one_size",
        reference_hard_limit=3,
        reference_soft_limit=3,
        max_total_reference_pixels=4096,
    )
    request = global_request(3)
    try:
        (result,) = core.edit_batch((EditorWorkItem(request),))
        assert result.provenance is not None and len(result.provenance.reference_inputs) == 3
        images = pipe.calls[0]["image"]
        assert [image.getpixel((0, 0)) for image in images] == [
            (1, 2, 3),
            (10, 20, 30),
            (11, 21, 31),
            (12, 22, 32),
        ]
        assert "mask_image" not in pipe.calls[0] and not request.capabilities.supports_pixel_exact
    finally:
        core.unload()


def test_global_refuses_mask_strength_pixel_exact_and_overflow(project_tmp: Path) -> None:
    core = backend(project_tmp, RegularPipeline())
    request = global_request()
    for update in (
        {"preservation_mode": "pixel_exact"},
        {"native_mask": make_request("mask", active_capabilities=flux_capabilities()).native_mask},
        {"strength": 0.5},
    ):
        with pytest.raises(LocalEditorError):
            core.compatibility_key(request.model_copy(update=update))
    with pytest.raises(LocalEditorError):
        core.compatibility_key(global_request(1))
    assert not core.loaded


def test_global_cannot_batch_distinct_sources_or_mix_operations(project_tmp: Path) -> None:
    core = backend(project_tmp, RegularPipeline())
    request = global_request()
    with pytest.raises(LocalEditorError, match="cannot share"):
        core.edit_batch(
            (
                EditorWorkItem(request),
                EditorWorkItem(request.model_copy(update={"request_id": "other"})),
            )
        )
    with pytest.raises(LocalEditorError, match="batch differs"):
        core.prepare_edit(
            (request, make_request("native", active_capabilities=flux_capabilities()))
        )
    assert not core.loaded


@pytest.mark.parametrize(
    "failure", ["nonfinite", "geometry", "count", "oom", "variant", "vae", "precision"]
)
def test_regular_failure_and_cleanup(project_tmp: Path, failure: str) -> None:
    pipe = RegularPipeline()
    if failure == "nonfinite":
        pipe.mask_blend_finite = False
    elif failure == "geometry":
        pipe.result_images = [Image.new("RGB", (16, 16))]
    elif failure == "count":
        pipe.result_images = []
    elif failure == "oom":
        pipe.raise_error = RuntimeError("out of memory")
    elif failure == "variant":
        pipe.config.is_distilled = False
    elif failure == "vae":
        pipe.vae_scale_factor = 16
    else:
        pipe.transformer.dtype = "f32"
    core = backend(project_tmp, pipe)
    try:
        with pytest.raises(LocalEditorError):
            core.generate_batch((work({"prompt": "x"}),))
    finally:
        core.unload()
    assert not core.loaded


def test_generation_prompt_deadline_policy_and_identity_refuse(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    request = work({"prompt": "x"})
    with pytest.raises(GenerationError):
        core.generate_batch((replace(request, deadline_monotonic=time.monotonic() - 1),))
    with pytest.raises(GenerationError):
        core.validate_generation(request.request.model_copy(update={"policy_sha256": "0" * 64}))
    core.config = replace(
        core.config, generation_settings_json=policy(max_prompt_tokens=1).model_dump_json()
    )
    try:
        with pytest.raises(LocalEditorError, match="prompt"):
            core.generate_batch(
                (
                    GenerationWorkItem(
                        normalize_generation(
                            {"prompt": "too many words"}, policy(max_prompt_tokens=1)
                        ),
                        time.monotonic() + 30,
                    ),
                )
            )
    finally:
        core.unload()
    assert pipe.calls == []


def service(core: Flux2ImageBackend, *, workers: int = 1) -> EditorManagedService:
    def factory(_: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(core)
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=100_000,
            max_image_pixels=4096,
            max_request_body_bytes=400_000,
            max_output_bytes=1_000_000,
            max_queue_size=8,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.1,
            request_deadline_seconds=30,
            worker_startup_timeout_seconds=30,
            worker_count=workers,
        ),
        flux_capabilities(),
        factory,
    )


def test_compatible_generation_admission_microbatch_and_cleanup(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    managed = service(core)
    managed.generation_settings = policy()
    barrier = threading.Barrier(2)

    def run(name: str):
        barrier.wait(30)
        return managed.generate(work({"prompt": name}, name).request)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(run, "first")
            second = executor.submit(run, "second")
            assert (
                first.result(30).request_id == "first" and second.result(30).request_id == "second"
            )
        assert len(pipe.calls) == 1 and len(pipe.calls[0]["prompt"]) == 2
        assert len(managed.recent_batch_observations()[0].request_ids) == 2 and not core.loaded
    finally:
        managed.close(timeout_seconds=30)


def test_same_listener_generations_and_unmasked_edit_routes(project_tmp: Path) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        core = backend(project_tmp, pipe)
        managed = service(core)
        app = create_editor_app(
            managed,
            images_edit=SimpleNamespace(
                mask_encoding="openai_alpha", extension_fields=("seed", "strength")
            ),
            images_generations=policy(),
            generation_root=project_tmp,
            generation_deployment={},
            flux_global_edit=global_policy(),
            global_configuration={},
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                wrong = await client.post(
                    "/v1/images/generations", json={"model": "wrong", "prompt": "x"}
                )
                assert wrong.status_code == 400
                response = await client.post(
                    "/v1/images/edits",
                    data={"model": managed.capabilities.model_id, "prompt": "change lighting"},
                    files=[("image[]", ("source.png", png(16, 16, color=(1, 2, 3)), "image/png"))],
                )
                assert response.status_code == 200, response.text
                assert pipe.calls[0]["image"][0].size == (16, 16)
                info = (await client.get("/v1/service-info")).json()
                assert info["global_edit"] is None
                advertised = (await client.get("/v1/images/generations/capabilities")).json()
                assert not advertised["qualified"] and advertised["supported_fields"] == []
        finally:
            managed.close(timeout_seconds=30)

    asyncio.run(run())


@given(mode=st.sampled_from(["disabled", "qualification", "qualified"]), has_record=st.booleans())
def test_capability_without_qualification_never_advertised(mode: str, has_record: bool) -> None:
    values = {
        "mode": mode,
        "evidence_path": "runs/missing.json" if has_record else None,
        "evidence_sha256": "0" * 64 if has_record else None,
    }
    if mode == "qualified" and not has_record:
        with pytest.raises(ValidationError):
            global_policy(**values)
        return
    setting = global_policy(**values)
    if mode == "qualified":
        with pytest.raises(ValueError):
            require_global_edit_evidence(
                ROOT, setting, identity={}, configuration={}, deployment={}
            )
    else:
        assert (
            require_global_edit_evidence(
                ROOT, setting, identity={}, configuration={}, deployment={}
            )
            is None
        )
        # Exercise actual discovery as well as the evidence loader for every mode/record pair.
        from tempfile import TemporaryDirectory

        owned = ROOT / ".tmp" / "flux2-gen" / "property"
        owned.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=owned) as directory:
            core = backend(Path(directory), RegularPipeline())
            managed = service(core)
            app = create_editor_app(
                managed,
                images_edit=SimpleNamespace(
                    mask_encoding="openai_alpha", extension_fields=("seed",)
                ),
                images_generations=policy(**values),
                generation_root=Path(directory),
                generation_deployment={},
                flux_global_edit=setting,
                global_configuration={},
            )

            async def discovery() -> None:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client:
                    assert (await client.get("/v1/service-info")).json()["global_edit"] is None
                    capability = (await client.get("/v1/images/generations/capabilities")).json()
                    assert not capability["qualified"] and capability["supported_fields"] == []

            try:
                asyncio.run(discovery())
            finally:
                managed.close(timeout_seconds=30)


def test_profiles_explicit_modes_missing_keys_and_h200_topology() -> None:
    for name in ("dev.yaml", "flux2-klein-native-mask.example.yaml", "linux-h200.yaml"):
        resolved = load_runtime_settings("configs/" + name, ROOT)
        local = resolved.settings.editor.local_services["flux2-klein"]
        assert local.images_generations.mode == local.flux_global_edit.mode == "disabled"
        for key in ("flux_global_edit", "images_generations"):
            values = local.model_dump()
            values.pop(key)
            with pytest.raises(ValidationError):
                LocalEditorSettings.model_validate(values)
        assert len(generation_listener_digest(local)) == 64
        original = global_edit_listener_projection(local)
        for key, value in (("inference_steps", 7), ("guidance_scale", 1.0)):
            assert (
                global_edit_listener_projection(local.model_copy(update={key: value})) == original
            )
        for key, value in (("request_deadline_seconds", 200.0),):
            assert (
                global_edit_listener_projection(local.model_copy(update={key: value})) != original
            )
    # The H200 profile selects one GPU everywhere (single-host subset rule, R3-H200-PROFILE).
    assert resolved.settings.editor.local_services["flux2-klein"].gpu_ids == (0,)


def test_global_reference_cap_above_legacy_native_limit_through_http(project_tmp: Path) -> None:
    async def run() -> None:
        pipe = RegularPipeline()
        configured = global_policy(
            reference_hard_limit=4, reference_soft_limit=4, max_total_reference_pixels=4096
        )
        core = backend(project_tmp, pipe, global_edit_settings_json=configured.model_dump_json())
        managed = service(core)
        app = create_editor_app(
            managed,
            images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
            images_generations=policy(),
            generation_root=project_tmp,
            generation_deployment={},
            flux_global_edit=configured,
            global_configuration={},
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                parts = [
                    ("image[]", (f"{i}.png", png(16, 16, color=(i, 2, 3)), "image/png"))
                    for i in range(5)
                ]
                response = await client.post(
                    "/v1/images/edits",
                    data={"model": managed.capabilities.model_id, "prompt": "use all designs"},
                    files=parts,
                )
                assert response.status_code == 200, response.text
                assert [image.getpixel((0, 0))[0] for image in pipe.calls[0]["image"]] == list(
                    range(5)
                )
                refused = await client.post(
                    "/v1/images/edits",
                    data={"model": managed.capabilities.model_id, "prompt": "x"},
                    files=[*parts, parts[0]],
                )
                assert refused.status_code == 400
        finally:
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_generic_generation_client_can_target_flux_listener(project_tmp: Path) -> None:
    import openai
    from test_image_generation import client_settings

    from image_correction.image_generation_client import (
        AsyncImageGenerationClient,
        GenerationClientSettings,
    )

    async def run() -> None:
        pipe = RegularPipeline()
        core = backend(project_tmp, pipe)
        managed = service(core)
        app = create_editor_app(
            managed,
            images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
            images_generations=policy(),
            generation_root=project_tmp,
            generation_deployment={},
        )
        values = client_settings().model_dump()
        values.update(
            identity=core.generation_identity(),
            request=policy().model_dump(),
            base_url="http://127.0.0.1:8101/v1",
            request_timeout_seconds=30.0,
        )
        config = GenerationClientSettings.model_validate(values)
        client = AsyncImageGenerationClient(
            config, project_tmp, lambda: "dummy", transport=object()
        )
        client._transport = None
        client._client = openai.AsyncOpenAI(
            api_key="dummy",
            base_url=config.base_url,
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app)),
        )
        try:
            async with client:
                result = await client.generate("a mug")
                assert result["identity"] == core.generation_identity()
                assert pipe.calls[0]["image"] is None
        finally:
            managed.close(timeout_seconds=30)

    asyncio.run(run())


def test_independent_devices_dispatch_both_operations_and_release_leases(project_tmp: Path) -> None:
    entered = [threading.Event(), threading.Event()]
    release = threading.Event()
    pipes = [RegularPipeline(), RegularPipeline()]
    # Both in-process workers share one labelled Torch double: one simulated owned process.
    shared_torch = fake_torch()
    base = backend(project_tmp, pipes[0], torch_double=shared_torch)
    cores = [
        base,
        Flux2ImageBackend(
            replace(base.config, gpu_id=1), pipeline_loader=lambda _: (pipes[1], shared_torch)
        ),
    ]
    for i, pipe in enumerate(pipes):
        pipe.entered, pipe.release = entered[i], release

    def factory(slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(cores[slot])
        return registry

    one = service(base)
    config = replace(one.config, worker_count=2)
    one.close(timeout_seconds=30)
    managed = EditorManagedService(config, flux_capabilities(), factory)
    managed.generation_settings = policy()
    managed.global_settings = global_policy()
    managed.global_capabilities = global_edit_capability(flux_capabilities(), reference_cap=0)
    active: set[int] = set()
    released: list[int] = []

    class Lease:
        def __init__(self, slot):
            self.slot = slot

        def inheritable_descriptors(self):
            return ()

        def release(self):
            assert not cores[self.slot].loaded
            active.remove(self.slot)
            released.append(self.slot)

    class Leases:
        def acquire(self, slot, *, deadline):
            assert slot not in active and deadline > time.monotonic()
            active.add(slot)
            return Lease(slot)

    managed.attach_gpu_leases(Leases())
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            generation = executor.submit(managed.generate, work({"prompt": "a mug"}).request)
            assert entered[0].wait(30)
            edit = executor.submit(managed.edit, global_request())
            assert entered[1].wait(30)
            assert active == {0, 1}
            release.set()
            assert generation.result(30).request_id == "gen"
            assert edit.result(30).candidate is not None
        assert sorted(released) == [0, 1] and not active
        assert [pipe.calls[0]["generator"][0].device for pipe in pipes] == ["cuda:0", "cuda:1"]
    finally:
        release.set()
        managed.close(timeout_seconds=30)


@pytest.mark.parametrize("key", list(global_policy().model_dump()))
def test_global_policy_every_key_required(key: str) -> None:
    values = global_policy().model_dump()
    values.pop(key)
    with pytest.raises(ValidationError):
        FluxGlobalEditSettings.model_validate(values)


def test_seed_floor_and_geometry_count_boundary_overrides() -> None:
    selected = policy(min_seed=10, max_seed=12, max_n=3, n=1, seed=10)
    assert normalize_generation({"prompt": "x", "n": 3}, selected).seed == 10
    for values in ({"seed": 9}, {"seed": 11, "n": 3}, {"n": 4}):
        with pytest.raises(GenerationError):
            normalize_generation({"prompt": "x", **values}, selected)


def test_managed_flux_generation_configuration_binding_and_unsupported_variant() -> None:
    from image_correction.config import RuntimeSettings

    values = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    local = values["editor"]["local_services"]["flux2-klein"]
    local["images_generations"]["mode"] = "qualification"
    generation = values["generation_pipeline"]["generators"]["flux2-klein"]["client"]
    from image_correction.config import FLUX2_KLEIN_REVISION
    from image_correction.flux2_editor import (
        FLUX2_MODEL_ID,
        FLUX2_PROVIDER_ID,
        FLUX2_RUNTIME_REVISION,
    )

    generation.update(
        runtime="managed_weellm",
        base_url=local["base_url"],
        request=local["images_generations"],
        identity={
            "model": FLUX2_MODEL_ID,
            "provider_id": FLUX2_PROVIDER_ID,
            "model_revision": FLUX2_KLEIN_REVISION,
            "runtime_revision": FLUX2_RUNTIME_REVISION,
        },
    )
    result = RuntimeSettings.model_validate(values)
    (enabled,) = result.enabled_generation_clients()
    assert isinstance(enabled.request, FluxGenerationSettings)
    generation["identity"]["model"] = "other"
    with pytest.raises(ValidationError, match="identity differs"):
        RuntimeSettings.model_validate(values)
    selected = {**local, "model_variant": "flux2_klein_9b_distilled"}
    with pytest.raises(ValidationError, match="variant is unsupported"):
        LocalEditorSettings.model_validate(selected)


def test_worker_generation_and_result_binding_use_flux_identity(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import sys

    from test_image_generation_fix_round import process_config

    from image_correction.editor_process import EditorProcessAdapter
    from image_correction.editor_worker import _run_text_generation
    from image_correction.editor_worker_protocol import read_frame
    from image_correction.image_generation import generation_batch_payload

    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    config = process_config(core.config)
    torch = fake_torch()
    torch.set_num_threads = lambda _: None
    torch.set_num_interop_threads = lambda _: None
    monkeypatch.setitem(sys.modules, "torch", torch)
    import image_correction.flux2_image_backend as module

    monkeypatch.setattr(module, "_load_pinned_weellm_pipeline", lambda cfg, **kw: (pipe, torch))
    request = work({"prompt": "a mug"}).request
    wire = io.BytesIO()
    assert (
        _run_text_generation(
            config, generation_batch_payload((request,), 1), 1, wire, config.max_frame_bytes
        )
        == 0
    )
    wire.seek(0)
    assert read_frame(wire, config.max_frame_bytes)["kind"] == "ready"
    assert read_frame(wire, config.max_frame_bytes)["kind"] == "progress"
    result = read_frame(wire, config.max_frame_bytes)
    assert result["kind"] == "result"
    adapter = EditorProcessAdapter(config)
    adapter._generation = 1
    try:
        decoded = adapter._decode_generation_result(result, (request,))
        assert decoded[0].identity == core.generation_identity()
        result["generation_results"][0]["identity"]["model"] = "other"
        with pytest.raises(GenerationError, match="binding_mismatch"):
            adapter._decode_generation_result(result, (request,))
    finally:
        adapter.unload()
    assert pipe.transformer.handle.removed


def test_float32_precision_policy_reaches_verified_pipeline(project_tmp: Path) -> None:
    pipe = RegularPipeline()
    pipe.transformer.dtype = pipe.text_encoder.dtype = "f32"
    selected = policy(precision="float32")
    core = backend(
        project_tmp, pipe, dtype="float32", generation_settings_json=selected.model_dump_json()
    )
    request = normalize_generation({"prompt": "x"}, selected)
    try:
        (result,) = core.generate_batch((GenerationWorkItem(request, time.monotonic() + 30),))
        assert result.effective_seeds == (request.seed,)
        assert result.validate_for(
            request, identity=core.generation_identity(), max_bytes=1_000_000
        )
    finally:
        core.unload()


@pytest.mark.parametrize("fmt", ["png", "jpeg", "webp"])
def test_flux_output_format_and_encoder_policy(project_tmp: Path, fmt: str) -> None:
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    request = work({"prompt": "x", "output_format": fmt})
    try:
        (result,) = core.generate_batch((request,))
        (data,) = result.validate_for(
            request.request, identity=core.generation_identity(), max_bytes=1_000_000
        )
        import io

        with Image.open(io.BytesIO(data)) as image:
            assert image.format.lower() == {"jpeg": "jpeg", "png": "png", "webp": "webp"}[fmt]
    finally:
        core.unload()


@pytest.mark.parametrize(
    "change",
    [
        {"reference_hard_limit": -1},
        {"reference_soft_limit": 1},
        {"reference_hard_limit": True},
        {"max_total_reference_pixels": 0},
        {"reference_overflow_mode": "drop"},
        {"evidence_path": "runs/x.json"},
        {"evidence_sha256": "bad"},
    ],
)
def test_global_policy_invalid_values_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        global_policy(**change)


def test_native_evidence_independent_but_global_reference_policy_bound(project_tmp: Path) -> None:
    from image_correction.flux2_smoke import _config_sha256

    config = backend_config(project_tmp)
    baseline = _config_sha256(config)
    for mode in ("disabled", "qualification"):
        changed = replace(
            config,
            generation_settings_json=policy(mode=mode).model_dump_json(),
            global_edit_settings_json=global_policy(mode=mode).model_dump_json(),
        )
        assert _config_sha256(changed) == baseline
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "flux2-klein"
    ]
    before = global_edit_listener_projection(local)
    changed = local.model_copy(
        update={
            "flux_global_edit": global_policy(
                reference_hard_limit=4, reference_soft_limit=4, max_total_reference_pixels=4096
            )
        }
    )
    assert global_edit_listener_projection(changed) != before
    assert local.edit_evidence_projection() == changed.edit_evidence_projection()


def test_global_warning_override_and_pixel_budget_are_effective(project_tmp: Path) -> None:
    configured = global_policy(
        reference_hard_limit=1,
        reference_soft_limit=0,
        reference_overflow_mode="warning",
        max_total_reference_pixels=256,
    )
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe, global_edit_settings_json=configured.model_dump_json())
    request = global_request(1).model_copy(
        update={"capabilities": global_edit_capability(flux_capabilities(), reference_cap=1)}
    )
    try:
        (result,) = core.edit_batch((EditorWorkItem(request),))
        assert result.reason_codes == ("reference_soft_limit_exceeded",)
        assert len(pipe.calls[0]["image"]) == 2
    finally:
        core.unload()
    for update in (
        {"reference_overflow_mode": "strict"},
        {"max_total_reference_pixels": 255},
    ):
        changed = configured.model_copy(update=update)
        core = Flux2ImageBackend(
            replace(core.config, global_edit_settings_json=changed.model_dump_json()),
            pipeline_loader=lambda _: (RegularPipeline(), fake_torch()),
        )
        with pytest.raises(LocalEditorError):
            core.compatibility_key(request)
        assert not core.loaded


def test_global_qualification_record_binds_every_material_field(project_tmp: Path) -> None:
    """Synthetic qualification record tests the loader; no live GPU evidence is created."""
    import hashlib
    import json

    from image_correction.flux2_operations import GLOBAL_EDIT_EVIDENCE_SCHEMA
    from image_correction.image_generation import implementation_digest, json_digest

    identity = {"model": "test-model"}
    configuration = {"references": 4, "pixels": 4096}
    deployment = {"device_ids": [0, 1]}
    expected = {
        "schema": GLOBAL_EDIT_EVIDENCE_SCHEMA,
        "evidence_type": "gpu_live",
        "identity": identity,
        "configuration_sha256": json_digest(configuration),
        "implementation_sha256": implementation_digest(),
        "deployment": deployment,
        "passed": True,
    }
    target = project_tmp / "runs" / "synthetic-global.json"
    target.parent.mkdir()

    def setting(record: dict[str, Any]) -> FluxGlobalEditSettings:
        data = json.dumps(record).encode()
        target.write_bytes(data)
        return global_policy(
            mode="qualified",
            evidence_path="runs/synthetic-global.json",
            evidence_sha256=hashlib.sha256(data).hexdigest(),
        )

    qualified = setting(expected)
    assert (
        require_global_edit_evidence(
            project_tmp,
            qualified,
            identity=identity,
            configuration=configuration,
            deployment=deployment,
        )
        == expected
    )
    for field, bad in (
        ("schema", "qwen-schema"),
        ("evidence_type", "cpu_contract"),
        ("identity", {}),
        ("configuration_sha256", "0" * 64),
        ("implementation_sha256", "0" * 64),
        ("deployment", {}),
        ("passed", False),
        ("passed", 1),
    ):
        with pytest.raises(ValueError, match="evidence invalid"):
            require_global_edit_evidence(
                project_tmp,
                setting({**expected, field: bad}),
                identity=identity,
                configuration=configuration,
                deployment=deployment,
            )
    qualified = setting(expected)
    with pytest.raises(ValueError, match="evidence invalid"):
        require_global_edit_evidence(
            project_tmp,
            qualified,
            identity=identity,
            configuration={**configuration, "references": 3},
            deployment=deployment,
        )
    target.write_bytes(b"{}")
    with pytest.raises(ValueError, match="evidence invalid"):
        require_global_edit_evidence(
            project_tmp,
            qualified,
            identity=identity,
            configuration=configuration,
            deployment=deployment,
        )


@pytest.mark.parametrize("key", list(GenerationEncodingSettings.model_fields))
def test_generation_encoder_missing_key_refused(key: str) -> None:
    values = policy().model_dump()
    values["encoding"].pop(key)
    with pytest.raises(ValidationError):
        FluxGenerationSettings.model_validate(values)


def test_generation_encoder_overrides_reach_real_encoder(project_tmp: Path, monkeypatch) -> None:
    configured = policy(
        encoding={
            "png_compress_level": 2,
            "jpeg_quality": 81,
            "jpeg_subsampling": 2,
            "webp_quality": 82.0,
            "webp_lossless": False,
            "webp_method": 1,
        }
    )
    captured: list[dict[str, Any]] = []
    original = Image.Image.save

    def save(image, *args, **kwargs):
        captured.append(kwargs.copy())
        return original(image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", save)
    config = backend(project_tmp, RegularPipeline()).config
    # One labelled Torch double: the sequential cores share one simulated owned process.
    shared_torch = fake_torch()
    for fmt in ("png", "jpeg", "webp"):
        core = Flux2ImageBackend(
            replace(config, generation_settings_json=configured.model_dump_json()),
            pipeline_loader=lambda _: (RegularPipeline(), shared_torch),
        )
        request = normalize_generation({"prompt": "x", "output_format": fmt}, configured)
        try:
            core.generate_batch((GenerationWorkItem(request, time.monotonic() + 30),))
            assert captured[-1] == {
                "format": {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[fmt],
                **configured.encoding.parameters(fmt),
            }
        finally:
            core.unload()


_H200_FLUX_BUDGET = 64424509440  # configs/linux-h200.yaml flux2-klein (60 GiB, B3).


@pytest.mark.parametrize(
    ("change", "resource_change"),
    [
        (
            {},
            {"gpu_ids": [1, 2], "gpu_vram_budget_bytes": dict.fromkeys((1, 2), _H200_FLUX_BUDGET)},
        ),
        ({}, {"gpu_ids": [0], "gpu_vram_budget_bytes": {0: _H200_FLUX_BUDGET}}),
        ({"max_batch_size": 3, "images_generations": policy(mode="disabled")}, {}),
        ({"max_concurrent_requests": 8}, {}),
        ({}, {"gpu_vram_budget_bytes": dict.fromkeys((0, 1), 32 << 30)}),
        ({}, {"gpu_vram_budget_bytes": dict.fromkeys((0, 1), 100 << 30)}),
        ({}, {"gpu_reserve_bytes": 5 << 30}),
        ({}, {"ram_budget_bytes": 32 << 30}),
        ({}, {"ram_budget_bytes": 256 << 30}),
        ({"request_deadline_seconds": 700.0}, {}),
        ({"worker_startup_timeout_seconds": 200.0}, {}),
        ({}, {"cpu_threads": 6}),
        (
            {
                "source_max_side": 1536,
                "source_max_pixels": 2359296,
                "images_generations": policy(mode="disabled"),
            },
            {},
        ),
    ],
)
def test_h200_topology_budget_overrides_and_missing_keys(
    change: dict[str, Any], resource_change: dict[str, Any]
) -> None:
    local = load_runtime_settings("configs/linux-h200.yaml", ROOT).settings.editor.local_services[
        "flux2-klein"
    ]
    values = local.model_dump()
    # The profile selects one GPU; a two-GPU listener is the fixture for the worker rule.
    values["resources"].update(
        gpu_ids=[0, 1], gpu_vram_budget_bytes=dict.fromkeys((0, 1), _H200_FLUX_BUDGET)
    )
    values.update(change)
    values["resources"].update(resource_change)
    changed = LocalEditorSettings.model_validate(values)
    for key, value in change.items():
        assert getattr(changed, key) == value
        missing = copy.deepcopy(values)
        missing.pop(key)
        with pytest.raises(ValidationError):
            LocalEditorSettings.model_validate(missing)
    assert changed.resources is not None
    for key, value in resource_change.items():
        observed = getattr(changed.resources, key)
        assert (list(observed) if key == "gpu_ids" else observed) == value
        missing = copy.deepcopy(values)
        missing["resources"].pop(key)
        with pytest.raises(ValidationError):
            LocalEditorSettings.model_validate(missing)
    inconsistent = copy.deepcopy(values)
    inconsistent["resources"]["workers_per_gpu"] = 2
    with pytest.raises(ValidationError, match="one worker for every selected GPU"):
        LocalEditorSettings.model_validate(inconsistent)
    # The kept WeeLLM floors, refused by name (B3: no ceiling, the floors are today's).
    for key, value in (
        ("gpu_vram_budget_bytes", dict.fromkeys(values["resources"]["gpu_ids"], (1 << 30) - 1)),
        ("gpu_reserve_bytes", 0),
        ("ram_budget_bytes", (4 << 30) - 1),
    ):
        floored = copy.deepcopy(values)
        floored["resources"][key] = value
        with pytest.raises(ValidationError, match="WeeLLM editor"):
            LocalEditorSettings.model_validate(floored)


def test_cpu_float32_selection_reaches_pipeline_device(project_tmp: Path, monkeypatch) -> None:
    selected = policy(precision="float32")
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "flux2-klein"
    ]
    values = local.model_dump()
    values.update(
        dtype="float32",
        images_generations=selected.model_dump(),
        source_min_side=16,
        source_max_side=64,
        source_max_pixels=4096,
        **gpu_resource_overrides(ram=16 << 30, cpu_threads=2),
    )
    LocalEditorSettings.model_validate(values)
    pipe = RegularPipeline()
    pipe.transformer.dtype = pipe.text_encoder.dtype = "f32"
    config = backend(project_tmp, pipe).config
    # One labelled Torch double: both sequential cores share one simulated owned process.
    shared_torch = fake_torch()
    core = Flux2ImageBackend(
        replace(
            config,
            device="cpu",
            gpu_id=None,
            dtype="float32",
            generation_settings_json=selected.model_dump_json(),
            # B3: the CPU child carries no VRAM budget and a zero reserve.
            vram_budget_bytes=None,
            vram_reserve_bytes=0,
        ),
        pipeline_loader=lambda _: (pipe, shared_torch),
    )
    try:
        request = normalize_generation({"prompt": "x"}, selected)
        core.generate_batch((GenerationWorkItem(request, time.monotonic() + 30),))
        assert core._generator_device() == "cpu"
        assert pipe.calls[0]["generator"][0].device == "cpu"
    finally:
        core.unload()

    # Real resource admission and registry construction, with only artifact proof doubled.
    import image_correction.editor_service as editor_service
    from image_correction.paths import ProjectPaths
    from image_correction.resource_envelope import GIB_BYTES, HostMemory, ResourceInventory

    # B3: two CPU workers are ``resources.workers_per_gpu: 2`` on the CPU block.
    values["resources"]["workers_per_gpu"] = 2
    local = LocalEditorSettings.model_validate(values)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
        project_paths=ProjectPaths(project_tmp),
    )
    envelope = editor_service.editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=lambda *args: ResourceInventory(
            HostMemory(64 * GIB_BYTES, 64 * GIB_BYTES), ()
        ),
    )
    assert envelope.effective_device_vram_bytes is None
    monkeypatch.setattr(
        editor_service,
        "verify_flux2_artifact_bundle",
        lambda *args, **kwargs: SimpleNamespace(
            component_snapshot=core.config.component_snapshot_path,
            transformer_gguf=core.config.transformer_gguf_path,
            text_encoder_gguf=core.config.text_encoder_gguf_path,
        ),
    )
    factory = editor_service._registry_factory_from_settings(resolved, resource_envelope=envelope)
    assert factory(0) is not factory(1)
    values.update(
        images_generations=policy(mode="disabled").model_dump(),
        flux_global_edit=global_policy().model_dump(),
        guidance_scale=1.0,
    )
    LocalEditorSettings.model_validate(values)
    core = Flux2ImageBackend(
        replace(
            core.config,
            generation_settings_json=policy(mode="disabled").model_dump_json(),
            global_edit_settings_json=global_policy().model_dump_json(),
        ),
        pipeline_loader=lambda _: (pipe, shared_torch),
    )
    try:
        core.edit_batch((EditorWorkItem(global_request()),))
        assert pipe.calls[-1]["generator"][0].device == "cpu"
    finally:
        core.unload()
