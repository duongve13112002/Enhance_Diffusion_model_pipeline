"""Attempt-2 class regressions; pipeline/record doubles are CPU contract evidence."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import yaml
from test_editor_safetensors import _local_settings
from test_flux2_generation import (
    ROOT,
    RegularPipeline,
    backend,
    fake_torch,
    global_policy,
    global_request,
    policy,
    service,
    work,
)
from test_image_generation_fix_round import process_config
from test_images_edit_endpoint import SIZE, _png, _qwen_capabilities, _record, _service

from image_correction.config import LocalEditorSettings, RuntimeSettings, load_runtime_settings
from image_correction.editor_process import EditorProcessAdapter
from image_correction.editor_service import create_editor_app
from image_correction.editor_worker_protocol import envelope
from image_correction.flux2_operations import GLOBAL_EDIT_EVIDENCE_SCHEMA
from image_correction.image_generation import (
    FLUX_GENERATION_EVIDENCE,
    WIRE_FIELDS,
    GenerationError,
    implementation_digest,
    json_digest,
    require_generation_evidence,
)
from image_correction.images_edit_endpoint import (
    ImagesEditEndpointConfig,
    ImagesEditUpload,
    build_images_edit_request,
)
from image_correction.local_editor import EditorWorkItem, LocalEditorError, request_prompt_text
from image_correction.managed_service_server import (
    generation_listener_digest,
    global_edit_listener_projection,
)
from tests.config_factories import generator_client, generator_output_geometry_payload
from tests.support.partial_off import without_partial_results


def test_compatible_concurrent_qwen_edits_form_one_batch_of_two() -> None:
    """Tracked reviewer barrier probe, exercising real shared scheduler admission."""
    record = _record()
    cap = _qwen_capabilities(2)
    managed = _service(
        record, cap, references=2, batch_window_seconds=0.5, request_deadline_seconds=30
    )
    source = _png(SIZE, (1, 2, 3))
    requests = [
        build_images_edit_request(
            ImagesEditUpload(
                fields={"model": cap.model_id, "prompt": prompt},
                images=(("image/png", source),),
                mask=None,
            ),
            capabilities=cap,
            config=ImagesEditEndpointConfig(mask_encoding="none", extension_fields=frozenset()),
            max_image_pixels=1_000_000,
        )
        for prompt in ("first", "second")
    ]
    barrier = threading.Barrier(2)

    def submit(request):
        barrier.wait(30)
        return managed.edit(request)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(submit, request) for request in requests]
            for future in futures:
                assert future.result(30).candidate is not None
        assert [len(batch) for batch in record["batches"]] == [2]
    finally:
        managed.close(timeout_seconds=30)


@pytest.mark.parametrize(
    "layout,field,value",
    [
        (layout, field, value)
        for layout in ("complete_diffusers_snapshot", "architecture_components")
        for field, value in [
            ("snapshot_path", "models/another-package"),
            ("manifest_path", "configs/artifacts/another.json"),
            ("manifest_sha256", "2" * 64),
            *(
                [
                    ("transformer_path", "models/another-component.safetensors"),
                    ("source_key_convention", "diffusers"),
                ]
                if layout == "architecture_components"
                else []
            ),
        ]
    ],
)
def test_generation_package_changes_refuse_old_record(project_tmp: Path, layout, field, value):
    raw, _ = _local_settings(ROOT, "flux2_klein_native_mask", layout)
    raw["images_generations"]["mode"] = "qualification"
    original = LocalEditorSettings.model_validate(raw)
    identity = {"model": original.model_package_id}
    deployment = {"listener_sha256": generation_listener_digest(original)}
    report = {
        "schema": FLUX_GENERATION_EVIDENCE,
        "evidence_type": "gpu_live",
        "identity": identity,
        "policy_sha256": original.images_generations.policy_digest(),
        "implementation_sha256": implementation_digest(),
        "deployment": deployment,
        "supported_fields": sorted(WIRE_FIELDS),
        "passed": True,
    }
    target = project_tmp / "runs/synthetic-generation.json"
    target.parent.mkdir()
    data = json.dumps(report).encode()
    target.write_bytes(data)
    qualified = original.images_generations.model_copy(
        update={
            "mode": "qualified",
            "evidence_path": "runs/synthetic-generation.json",
            "evidence_sha256": hashlib.sha256(data).hexdigest(),
        }
    )
    assert (
        require_generation_evidence(project_tmp, qualified, identity, deployment=deployment)
        == report
    )
    raw["safetensors_package"][field] = value
    if field == "source_key_convention":
        raw["model_source_key_convention"] = value
    changed = LocalEditorSettings.model_validate(raw)
    assert generation_listener_digest(changed) != generation_listener_digest(original)
    with pytest.raises(GenerationError, match="generation_evidence_invalid"):
        require_generation_evidence(
            project_tmp,
            qualified,
            identity,
            deployment={"listener_sha256": generation_listener_digest(changed)},
        )
    assert target.read_bytes() == data


@pytest.mark.parametrize("field", ["images_generations", "flux_global_edit"])
@pytest.mark.parametrize("missing", [True, False])
def test_managed_flux_requires_nonnull_operation_objects(field, missing):
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
        "local_services"
    ]["flux2-klein"]
    if missing:
        raw.pop(field)
    else:
        raw[field] = None
    with pytest.raises(ValueError):
        LocalEditorSettings.model_validate(raw)


@pytest.mark.parametrize("mode", ["disabled", "qualification"])
@pytest.mark.parametrize("field", ["images_generations", "flux_global_edit"])
def test_nonflux_listener_refuses_foreign_operation_blocks(mode, field):
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
        "local_services"
    ]["qwen-image"]
    raw[field] = (
        policy(mode=mode) if field == "images_generations" else global_policy(mode=mode)
    ).model_dump()
    with pytest.raises(ValueError, match="managed FLUX listener"):
        LocalEditorSettings.model_validate(raw)


@pytest.mark.parametrize("mode", ["disabled", "qualification"])
def test_flux_refuses_legacy_qwen_generation_policy(mode):
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
        "local_services"
    ]["flux2-klein"]
    raw["images_generations"]["mode"] = mode
    for key in ("geometry_multiple", "min_seed"):
        raw["images_generations"].pop(key)
    with pytest.raises(ValueError, match="explicit FLUX generation"):
        LocalEditorSettings.model_validate(raw)


def test_global_inference_independent_of_native_projection(project_tmp: Path):
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "flux2-klein"
    ]
    original = local.edit_evidence_projection()
    raw = local.model_dump()
    raw["flux_global_edit"].update(mode="qualification", inference_steps=7)
    changed = LocalEditorSettings.model_validate(raw)
    native_bytes = json.dumps(original, sort_keys=True, separators=(",", ":")).encode()
    assert (
        json.dumps(
            changed.edit_evidence_projection(), sort_keys=True, separators=(",", ":")
        ).encode()
        == native_bytes
    )
    assert global_edit_listener_projection(changed) != global_edit_listener_projection(local)
    pipe = RegularPipeline()
    core = backend(
        project_tmp,
        pipe,
        guidance_scale=8.0,
        inference_steps=11,
        global_edit_settings_json=changed.flux_global_edit.model_dump_json(),
    )
    try:
        core.edit_batch((EditorWorkItem(global_request()),))
        assert pipe.calls[0]["guidance_scale"] == 1.0
        assert pipe.calls[0]["num_inference_steps"] == 7
    finally:
        core.unload()


@pytest.mark.parametrize(
    "field,value",
    [
        ("guidance_scale", 2.0),
        ("guidance_scale", float("nan")),
        ("inference_steps", 0),
        ("inference_steps", True),
        ("inference_steps", -1),
        ("inference_steps", None),
    ],
)
def test_global_inference_invalid_values_refused(field, value):
    with pytest.raises(ValueError):
        global_policy(**{field: value})


@pytest.mark.parametrize("steps", [101, 10**6])
def test_global_inference_steps_have_no_source_ceiling(steps):
    # Decision 315: the step count is a quality/latency choice of the profile.
    assert global_policy(inference_steps=steps).inference_steps == steps


@pytest.mark.parametrize("compiled", [False, True])
@pytest.mark.parametrize("overflow", [False, True])
@pytest.mark.parametrize("parent", [False, True])
def test_global_prompt_budget_before_load(project_tmp: Path, compiled, overflow, parent):
    request = global_request()
    if not compiled:
        request = request.model_copy(update={"transport_prompt": "x" + " " * 1024})
    length = len(request_prompt_text(request))
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe, max_prompt_characters=length - int(overflow))
    managed = service(core) if parent else None
    if managed is not None:
        managed.global_settings = global_policy()
        managed.global_capabilities = request.capabilities
    try:

        def run():
            return managed.edit(request) if managed else core.edit_batch((EditorWorkItem(request),))

        if overflow:
            with pytest.raises(LocalEditorError, match="character budget"):
                run()
            assert not core.loaded and pipe.calls == []
            if managed:
                assert managed.recent_batch_observations() == ()
        else:
            run()
            assert pipe.calls[0]["prompt"] == [request_prompt_text(request)]
    finally:
        if managed:
            managed.close(timeout_seconds=30)
        core.unload()


@pytest.mark.parametrize("receipt", [None, (999,), (17, 999)])
def test_process_generation_rejects_missing_or_wrong_seed_receipt(project_tmp: Path, receipt):
    core = backend(project_tmp, RegularPipeline())
    request = work({"prompt": "x", "seed": 17, "n": 2}).request
    try:
        result = core.generate_batch((work({"prompt": "x", "seed": 17, "n": 2}),))[0]
    finally:
        core.unload()
    adapter = EditorProcessAdapter(process_config(core.config))
    adapter._generation = 1
    payload = envelope(1, "result", generation_results=[result.model_dump(mode="json")])
    assert adapter._decode_generation_result(payload, (request,))[0] == result
    payload["generation_results"][0]["effective_seeds"] = receipt
    try:
        with pytest.raises(GenerationError, match="generation_binding_mismatch"):
            adapter._decode_generation_result(payload, (request,))
    finally:
        adapter.unload()


@pytest.mark.parametrize("tamper", ["delete", "replace"])
def test_global_record_rechecked_per_request_native_discovery_survives(
    project_tmp: Path, monkeypatch, tamper
):
    import image_correction.images_edit_served_evidence as served

    runtime = {"labelled": "CPU-double"}
    monkeypatch.setattr(served, "served_runtime_identity", lambda: runtime)
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    managed = service(core)
    target = project_tmp / "runs/global.json"
    target.parent.mkdir()
    report = {
        "schema": GLOBAL_EDIT_EVIDENCE_SCHEMA,
        "evidence_type": "gpu_live",
        "identity": managed.generation_identity(),
        "configuration_sha256": json_digest({}),
        "implementation_sha256": implementation_digest(),
        "deployment": {"runtime": runtime},
        "passed": True,
    }
    data = json.dumps(report).encode()
    target.write_bytes(data)
    qualified = global_policy(
        mode="qualified",
        evidence_path="runs/global.json",
        evidence_sha256=hashlib.sha256(data).hexdigest(),
    )
    app = create_editor_app(
        managed,
        images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
        images_generations=None,
        generation_root=project_tmp,
        generation_deployment={},
        flux_global_edit=qualified,
        global_configuration={},
    )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/v1/service-info")).json()["global_edit"] is not None
            if tamper == "delete":
                target.unlink()
            else:
                target.write_text("{}", encoding="utf-8")
            response = await client.post(
                "/v1/images/edits",
                data={"model": managed.capabilities.model_id, "prompt": "change lighting"},
                files=[("image[]", ("source.png", _png((16, 16), (1, 2, 3)), "image/png"))],
            )
            assert response.status_code == 503 and "global_edit_evidence_invalid" in response.text
            info = await client.get("/v1/service-info")
            assert info.status_code == 200
            assert info.json()["capabilities"] == managed.capabilities.model_dump(mode="json")
            assert info.json()["global_edit"] is None
            assert not core.loaded and not pipe.calls

    try:
        asyncio.run(run())
    finally:
        managed.close(timeout_seconds=30)


def test_service_info_and_edit_requests_do_not_reparse_the_source_scope(
    project_tmp: Path, monkeypatch
):
    """Decision 449: the global-edit evidence check reuses the startup-frozen scope."""

    import ast

    import image_correction.images_edit_served_evidence as served
    from image_correction import image_generation

    runtime = {"labelled": "CPU-double"}
    monkeypatch.setattr(served, "served_runtime_identity", lambda: runtime)
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    managed = service(core)
    target = project_tmp / "runs/global.json"
    target.parent.mkdir()
    parses: list[int] = []
    real_parse = ast.parse
    monkeypatch.setattr(ast, "parse", lambda *a, **k: parses.append(1) or real_parse(*a, **k))
    image_generation.reset_source_scope_for_tests()
    report = {
        "schema": GLOBAL_EDIT_EVIDENCE_SCHEMA,
        "evidence_type": "gpu_live",
        "identity": managed.generation_identity(),
        "configuration_sha256": json_digest({}),
        "implementation_sha256": implementation_digest(),
        "deployment": {"runtime": runtime},
        "passed": True,
    }
    data = json.dumps(report).encode()
    target.write_bytes(data)
    app = create_editor_app(
        managed,
        images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
        images_generations=None,
        generation_root=project_tmp,
        generation_deployment={},
        flux_global_edit=global_policy(
            mode="qualified",
            evidence_path="runs/global.json",
            evidence_sha256=hashlib.sha256(data).hexdigest(),
        ),
        global_configuration={},
    )
    parsed_by_startup = len(parses)
    assert parsed_by_startup > 0  # the startup check did walk the scope once

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for _ in range(5):
                info = await client.get("/v1/service-info")
                assert info.status_code == 200 and info.json()["global_edit"] is not None
            response = await client.post(
                "/v1/images/edits",
                data={"model": managed.capabilities.model_id, "prompt": "change lighting"},
                files=[("image[]", ("source.png", _png((16, 16), (1, 2, 3)), "image/png"))],
            )
            assert "global_edit_evidence_invalid" not in response.text

    try:
        asyncio.run(run())
    finally:
        managed.close(timeout_seconds=30)
    assert len(parses) == parsed_by_startup


@pytest.fixture
def clean_scope():
    from image_correction import image_generation

    image_generation.reset_source_scope_for_tests()
    yield image_generation
    image_generation.reset_source_scope_for_tests()


def _global_app(project_tmp: Path, managed, **updates):
    return create_editor_app(
        managed,
        images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
        images_generations=None,
        generation_root=project_tmp,
        generation_deployment={},
        flux_global_edit=global_policy(**updates),
        global_configuration={},
    )


def test_editor_app_with_global_edit_settings_freezes_the_scope_at_start(
    project_tmp: Path, clean_scope
):
    """Decision 449: the qualification mode never hashes at start, so the app does it."""

    managed = service(backend(project_tmp, RegularPipeline()))
    try:
        assert clean_scope._frozen_scope is None
        _global_app(project_tmp, managed)  # mode "qualification": no evidence digest needed
        assert clean_scope._frozen_scope is not None
    finally:
        managed.close(timeout_seconds=30)


def test_editor_app_without_generation_or_global_settings_walks_no_scope(
    project_tmp: Path, clean_scope
):
    managed = service(backend(project_tmp, RegularPipeline()))
    try:
        create_editor_app(managed)
        assert clean_scope._frozen_scope is None
    finally:
        managed.close(timeout_seconds=30)


def test_editor_app_fails_closed_when_the_scope_cannot_be_frozen(
    project_tmp: Path, clean_scope, monkeypatch
):
    def missing():
        raise GenerationError("generation_scope_missing", 503)

    monkeypatch.setattr(clean_scope, "_walk_implementation_files", missing)
    managed = service(backend(project_tmp, RegularPipeline()))
    try:
        with pytest.raises(GenerationError) as caught:
            _global_app(project_tmp, managed)
        assert caught.value.code == "generation_scope_missing"
        assert clean_scope._frozen_scope is None
    finally:
        managed.close(timeout_seconds=30)


@pytest.mark.parametrize("flux", [False, True])
def test_no_listener_generation_identity_check(flux):
    values = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    values["editor"]["local"] = None
    values["editor"]["local_services"] = {}
    values["editor"]["services"] = {}
    values["editor"]["openai_images_routes"] = {}
    values["correction"] = None
    without_partial_results(values)  # a partial result needs the correction runtime
    client = generator_client(values, "flux2-klein" if flux else "qwen-image-2.1")
    client["request"]["mode"] = "qualification"
    if flux:
        from image_correction.config import FLUX2_KLEIN_REVISION
        from image_correction.flux2_editor import (
            FLUX2_MODEL_ID,
            FLUX2_PROVIDER_ID,
            FLUX2_RUNTIME_REVISION,
        )

        client["request"] = policy().model_dump()
        # The generator's served sizes must fit its request bounds (output_geometry validator).
        generators: Any = values["generation_pipeline"]["generators"]
        generators["flux2-klein"]["output_geometry"] = generator_output_geometry_payload(client)
        # Decision 470: the output-size budget must fit the generator's request bound.
        values["generation_pipeline"]["output_size"]["pixel_budget"] = client["request"][
            "max_pixels"
        ]
        client["identity"] = {
            "model": FLUX2_MODEL_ID,
            "provider_id": FLUX2_PROVIDER_ID,
            "model_revision": FLUX2_KLEIN_REVISION,
            "runtime_revision": FLUX2_RUNTIME_REVISION,
        }
    RuntimeSettings.model_validate(values)
    client["identity"]["model"] = "unbound-model"
    with pytest.raises(ValueError, match="selected policy"):
        RuntimeSettings.model_validate(values)


@pytest.mark.parametrize("backend_id", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize("layout", ["complete_diffusers_snapshot", "architecture_components"])
@pytest.mark.parametrize(
    "device,ram,weight,admitted",
    [
        ("cpu", 16.0, 6, True),
        ("cpu", 7.0, 6, True),
        ("cpu", 5.0, 6, False),
        ("cuda", 16.0, 6, False),
        ("cuda", 4.0, 5, False),
        ("cuda", 16.0, 5, True),
    ],
)
def test_safetensors_device_budget_before_runtime_import(
    project_tmp, monkeypatch, backend_id, layout, device, ram, weight, admitted
):
    import image_correction.editor_safetensors as module
    from image_correction.editor_model_packages import EditorModelPackageError

    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
    _, local = _local_settings(ROOT, backend_id, layout)
    proof = SimpleNamespace(materialized_weight_bytes=weight * (1 << 30))
    monkeypatch.setattr(module, "preflight_safetensors_package", lambda *_: proof)

    class ReachedLoaderError(Exception):
        pass

    torch_double = fake_torch()  # Labelled owned-process selector double.

    def no_model_import(name):
        # Torch ownership precedes admission; Diffusers is the first model import after it.
        if name == "torch":
            return torch_double
        assert name == "diffusers"
        raise ReachedLoaderError("admission reached runtime boundary; no model import")

    monkeypatch.setattr(module.importlib, "import_module", no_model_import)
    # Labelled loader double with the current exact precision contract fields.
    config = SimpleNamespace(
        project_root=project_tmp,
        device=device,
        dtype="float32" if device == "cpu" else "bfloat16",
        allow_tf32=False,
        safetensors_package_json=local.safetensors_package.model_dump_json(),
        ram_budget_bytes=int(ram * (1 << 30)),
        # B3: the budget excludes the reserve (the former 6.0 GiB minus 1.0 GiB).
        vram_budget_bytes=None if device == "cpu" else 5 << 30,
        vram_reserve_bytes=0 if device == "cpu" else 1 << 30,
    )
    with pytest.raises(ReachedLoaderError if admitted else EditorModelPackageError):
        module.load_safetensors_pipeline(config, backend_id)


def test_concurrent_global_edits_are_never_batched_together(project_tmp: Path) -> None:
    """Tracked reviewer probe (R-1): each global source owns its own scheduler batch."""
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe)
    managed = service(core)
    first = global_request()
    managed.global_settings = global_policy()
    managed.global_capabilities = first.capabilities
    requests = [first, first.model_copy(update={"request_id": "other-global"})]
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def submit(request):
        barrier.wait(30)
        try:
            result = managed.edit(request)
            return f"{result.status.value}:{','.join(result.reason_codes)}"
        except LocalEditorError as error:
            return f"refused:{error.code}"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = [f.result(60) for f in [executor.submit(submit, r) for r in requests]]
        batches = [batch.request_ids for batch in managed.recent_batch_observations()]
    finally:
        managed.close(timeout_seconds=30)
        core.unload()
    assert sorted(len(ids) for ids in batches) == [1, 1], (outcomes, batches)
    assert {ids[0] for ids in batches} == {"global", "other-global"}
    # No pipeline call ever received two sources as shared conditioning.
    assert pipe.calls and all(len(call["prompt"]) == 1 for call in pipe.calls)
    assert all(len(call["image"]) == 1 for call in pipe.calls)
    assert any(outcome.startswith("completed:") for outcome in outcomes), outcomes


def test_enabled_global_edit_requires_images_edit_listener() -> None:
    """R-2: an enabled global edit on a listener without Images Edit is refused."""
    raw = (
        load_runtime_settings("configs/dev.yaml", ROOT)
        .settings.editor.local_services["flux2-klein"]
        .model_dump()
    )
    raw["flux_global_edit"]["mode"] = "qualification"
    assert LocalEditorSettings.model_validate(raw).images_edit is not None
    raw["images_edit"] = None
    with pytest.raises(ValueError, match="global edit requires the managed Images Edit listener"):
        LocalEditorSettings.model_validate(raw)
    raw["flux_global_edit"]["mode"] = "disabled"
    assert LocalEditorSettings.model_validate(raw).images_edit is None
