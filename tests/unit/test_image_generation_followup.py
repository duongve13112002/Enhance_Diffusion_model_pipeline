"""N1?N4 CPU regressions; synthetic evidence and in-memory process/HTTP doubles only."""

from __future__ import annotations

import ast
import io
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from test_image_generation import client_settings, settings
from test_image_generation_fix_round import process_config
from test_qwen21_editor import qwen_config

from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.image_generation import (
    GenerationError,
    GenerationWorkItem,
    normalize_generation,
)
from image_correction.image_generation_client import SERVER_ERROR_CODES, AsyncImageGenerationClient

ROOT = Path(__file__).resolve().parents[2]
assert Path(__import__("image_correction").__file__).resolve().is_relative_to(ROOT / "src")
STATES = (
    None,
    settings(mode="disabled"),
    settings(),
    settings(mode="qualified", evidence_path="runs/a.json", evidence_sha256="a" * 64),
    settings(mode="qualified", evidence_path="runs/b.json", evidence_sha256="b" * 64),
)


def local_settings() -> LocalEditorSettings:
    return LocalEditorSettings.model_validate(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["editor"][
            "local_services"
        ]["qwen-image"]
    )


def test_edit_http_digest_generation_invariance(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as flux
    import image_correction.qwen21_qualification as q

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    local = local_settings()
    assert local is not None
    editor = SimpleNamespace(
        services=resolved.settings.editor.services, local_for_route=lambda _: current
    )
    view = SimpleNamespace(
        settings=SimpleNamespace(editor=editor), managed_paths=resolved.managed_paths
    )
    binding = SimpleNamespace(
        route_id="qwen-image-images-edit",
        base_report_sha256="a" * 64,
        service_report_sha256="b" * 64,
    )
    for module in (q, flux):
        monkeypatch.setattr(module, "loopback_test_security_identity", lambda _: None)
        digest = q.http_configuration_sha256 if module is q else flux.configuration_sha256
        digests = []
        for policy in STATES:
            current = local.model_copy(update={"images_generations": policy})
            digests.append(digest(view, binding))
        assert len(set(digests)) == 1
        current = local.model_copy(update={"inference_steps": local.inference_steps + 1})
        assert digest(view, binding) != digests[0]


@pytest.mark.parametrize(
    "recorded_policy", STATES, ids=["absent", "disabled", "qualification", "sha-a", "sha-b"]
)
@pytest.mark.usefixtures("stub_served_runtime_metadata")
def test_edit_served_listener_generation_invariance(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, recorded_policy: Any
) -> None:
    import test_images_edit_served_evidence as helper

    from image_correction.images_edit_served_evidence import (
        CAPACITY_ONE_REPORT_KIND,
        ServedReportError,
    )

    editor = load_runtime_settings("configs/dev.yaml", project_root).settings.editor
    route = helper.CAPACITY_ONE_ROUTE
    binding, local = helper._route(editor, route)
    evidence = helper._evidence_payload(binding, local)
    report = helper._report(
        editor, evidence, project_root=project_root, route_id=route, kind=CAPACITY_ONE_REPORT_KIND
    )
    report["listener"] = local.model_copy(
        update={"images_generations": recorded_policy}
    ).model_dump(mode="json")
    path, bound = helper._bind(project_tmp, report, evidence)
    for policy in STATES:
        current = local.model_copy(update={"images_generations": policy})
        assert helper._validate(
            project_root, editor, path, bound, route_id=route, listener=current
        )["passed"]
    current = local.model_copy(update={"inference_steps": local.inference_steps + 1})
    with pytest.raises(ServedReportError, match="other listener settings"):
        helper._validate(project_root, editor, path, bound, route_id=route, listener=current)


def test_edit_report_producers_use_edit_projection() -> None:
    # Freeze the producer sites as well as testing the projection/consumer dynamically.
    for filename, key in (
        ("images_edit_qualification.py", "listener"),
        ("wp8_live_process.py", "listener"),
    ):
        tree = ast.parse((ROOT / "src/image_correction" / filename).read_text(encoding="utf-8"))
        calls = [
            value
            for node in ast.walk(tree)
            if isinstance(node, ast.Dict)
            for k, value in zip(node.keys, node.values, strict=True)
            if isinstance(k, ast.Constant) and k.value == key
        ]
        assert calls
        assert all(
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "edit_evidence_projection"
            for value in calls
        )


def test_edit_projection_preserves_all_shared_and_edit_fields() -> None:
    local = local_settings()
    expected = local.model_dump(mode="json")
    expected.pop("images_generations", None)
    # R3 GEN-WIRE: the reference_generation listener block is generation-side, like the policy.
    expected.pop("reference_generation", None)
    for policy in STATES:
        assert (
            local.model_copy(update={"images_generations": policy}).edit_evidence_projection()
            == expected
        )


SERVER_CODE_STATUSES = (
    ("condition_geometry_exceeded", 422),
    ("condition_output_size_mismatch", 400),
    ("missing_geometry_observations", 422),
    ("no_exact_condition_scalar", 422),
    ("observed_condition_mismatch", 422),
    ("reference_generation_disabled", 503),
    ("reference_geometry_exceeded", 422),
    ("reference_limit_exceeded", 400),
    ("reference_pixel_budget_exceeded", 422),
    ("cleanup_failed", 500),
    ("deadline_exceeded", 504),
    ("generation_batch_capacity", 429),
    ("generation_binding_mismatch", 400),
    ("generation_binding_mismatch", 502),
    ("generation_disabled", 503),
    ("generation_deadline_infeasible", 504),
    ("generation_encoder_not_configured", 503),
    ("generation_evidence_invalid", 503),
    ("generation_scope_missing", 503),
    ("gpu_lease_conflict", 409),
    ("guidance_negative_prompt_ineffective", 400),
    ("incompatible_batch", 400),
    ("inference_setting_out_of_bounds", 400),
    ("invalid_generation_batch", 400),
    ("invalid_generation_work_item", 400),
    ("invalid_json", 400),
    ("invalid_output", 500),
    ("invalid_output", 502),
    ("invalid_prompt", 400),
    ("invalid_request", 400),
    ("json_required", 415),
    ("lifecycle_reuse_unsupported", 503),
    ("model_mismatch", 400),
    ("out_of_memory", 507),
    ("output_mode_unsupported", 502),
    ("overloaded", 429),
    ("prompt_reserved_token", 400),
    ("prompt_too_long", 400),
    ("qwen_non_finite_decode", 500),
    ("qwen_non_finite_denoise", 500),
    ("qwen_non_finite_latent_init", 500),
    ("qwen_non_finite_prompt", 500),
    ("qwen_non_finite_scheduler_step", 500),
    ("qwen_non_finite_transformer", 500),
    ("request_too_large", 413),
    ("resource_limited", 429),
    ("runtime_failed", 500),
    ("runtime_field_unsupported", 400),
    ("setup_required", 503),
    ("size_geometry_unsupported", 400),
    ("startup_timed_out", 504),
    ("unauthorized", 401),
    ("unsupported_field", 400),
    ("unsupported_output_format", 400),
    ("unsupported_precision", 400),
    ("unsupported_response_format", 400),
    ("unsupported_runtime", 503),
)


@pytest.mark.asyncio
@pytest.mark.parametrize("code,status", SERVER_CODE_STATUSES)
async def test_server_codes_preserve_exact_status(tmp_path: Path, code: str, status: int) -> None:
    import httpx2
    import openai

    from image_correction.image_generation_client import _bounded_async_transport

    async def handler(request: Any) -> Any:
        return httpx2.Response(
            status,
            headers={"content-type": "application/json"},
            stream=httpx2.ByteStream(
                json.dumps(
                    {"error": {"code": code, "message": "private", "type": "server_error"}}
                ).encode()
            ),
        )

    # A loaded CI runner can spend over 1 s on the first real SDK request.
    config = client_settings(runtime="vllm_omni", request_timeout_seconds=5.0)
    client = AsyncImageGenerationClient(config, tmp_path, lambda: "dummy", transport=object())
    client._transport = None
    client._client = openai.AsyncOpenAI(
        api_key="dummy",
        base_url=config.base_url,
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(
            transport=_bounded_async_transport(
                httpx2, httpx2.MockTransport(handler), "dummy", config.max_response_bytes
            )
        ),
    )
    async with client:
        with pytest.raises(GenerationError) as caught:
            await client.generate("p")
    assert (caught.value.code, caught.value.status) == (code, status)


def test_server_vocabulary_single_source_and_complete() -> None:
    from image_correction import editor_service as server
    from image_correction import image_generation as protocol

    assert SERVER_ERROR_CODES is protocol.SERVER_ERROR_CODES
    assert server.SERVER_ERROR_CODES is protocol.SERVER_ERROR_CODES
    emitted = set()
    for filename in (
        "image_generation.py",
        "editor_service.py",
        "qwen21_editor.py",
        "editor_process.py",
        "editor_worker.py",
    ):
        tree = ast.parse((ROOT / "src/image_correction" / filename).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "GenerationError"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                emitted.add(node.args[0].value)
    assert emitted <= SERVER_ERROR_CODES
    from image_correction.qwen21_editor import QWEN21_FINITE_FAILURE_CODES

    assert QWEN21_FINITE_FAILURE_CODES <= SERVER_ERROR_CODES
    assert {code for code, _ in SERVER_CODE_STATUSES} == SERVER_ERROR_CODES


def test_parent_preserves_output_mode_error_frame(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.editor_process import EditorProcessAdapter
    from image_correction.editor_worker_protocol import encode_frame, envelope
    from image_correction.local_editor import LocalEditorError

    adapter = EditorProcessAdapter(process_config(qwen_config(project_tmp)))
    adapter._generation = 1
    process = SimpleNamespace(
        stdin=io.BytesIO(),
        stdout=io.BytesIO(
            encode_frame(
                envelope(adapter._generation, "error", code="output_mode_unsupported"),
                adapter.config.max_frame_bytes,
            )
        ),
    )
    monkeypatch.setattr(adapter, "_start", lambda **_: process)
    monkeypatch.setattr(adapter, "_validate_batch", lambda _: None)
    monkeypatch.setattr(adapter, "_enforce_process_memory", lambda: None)

    def stop(*args: Any, **kwargs: Any) -> None:
        if adapter._io_thread is not None:
            adapter._io_thread.join(2)
            assert not adapter._io_thread.is_alive()

    monkeypatch.setattr(adapter, "_stop", stop)
    request = normalize_generation({"prompt": "p", "model": "test"}, settings(), request_id="test")
    with pytest.raises(LocalEditorError) as caught:
        adapter._execute_batch((GenerationWorkItem(request, time.monotonic() + 5),))
    assert caught.value.code == "output_mode_unsupported"


LISTENER_FIELDS = (
    "allow_remote_endpoint",
    "allow_warm_pool",
    "warm_pool",
    "artifact_manifest_path",
    "artifact_repository",
    "artifact_revision",
    "backend",
    "base_url",
    "batch_window_milliseconds",
    "concurrency_mode",
    "deployment_mode",
    "device",
    "dtype",
    "enable_vae_slicing",
    "enable_vae_tiling",
    "gpu_count",
    "gpu_ids",
    "gpu_sharing",
    "idle_grace_seconds",
    "local_files_only",
    "max_batch_size",
    "max_concurrent_requests",
    "max_cpu_workers",
    "max_gpu_workers",
    "max_output_bytes",
    "max_queue_depth",
    "max_request_body_bytes",
    "maximum_ram_fraction",
    "maximum_vram_fraction",
    "minimum_device_vram_gb",
    "minimum_host_ram_gb",
    "model_family",
    "model_package_id",
    "model_package_layout",
    "model_package_support_status",
    "model_primary_format",
    "model_quantization_profile",
    "model_snapshot_path",
    "model_source_key_convention",
    "model_task",
    "model_variant",
    "offline_only_startup",
    "request_deadline_seconds",
    "resource_probe_timeout_seconds",
    "resource_residency",
    "service_api_key_file",
    "source_max_pixels",
    "source_max_side",
    "source_min_side",
    "source_size_multiple",
    "tls_ca_bundle_file",
    "transformer_artifact_manifest_path",
    "transformer_artifact_repository",
    "transformer_artifact_revision",
    "transformer_gguf_path",
    "weellm_cache_to_ram",
    "weellm_prefetch",
    "weellm_ram_budget_gb",
    "weellm_revision",
    "weellm_vram_budget_gb",
    "weellm_vram_reserve_gb",
    "worker_cpu_threads",
    "worker_kill_seconds",
    "worker_max_frame_bytes",
    "worker_shutdown_seconds",
    "worker_startup_timeout_seconds",
)


def changed(value: Any) -> Any:
    if hasattr(value, "model_copy"):
        name = next(iter(type(value).model_fields))
        return value.model_copy(update={name: changed(getattr(value, name))})
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value + 1
    if isinstance(value, tuple):
        return (*value, 99)
    if isinstance(value, list):
        return [*value, 99]
    if value is None:
        return "test-only-non-null"
    if isinstance(value, dict):
        return {**value, "test-only-marker": True}
    return str(value) + "-test-only-change"


@pytest.mark.parametrize("field", LISTENER_FIELDS)
def test_every_generation_listener_field_bound(field: str) -> None:
    from image_correction.managed_service_server import generation_listener_digest

    local = local_settings()
    other = local.model_copy(update={field: changed(getattr(local, field))})
    # Isolate hash binding: this test-only copied DTO bypasses configuration validators.
    assert generation_listener_digest(local) != generation_listener_digest(other)


@pytest.mark.parametrize(
    "child,field",
    [
        ("qwen_image", "text_encoder_artifact_repository"),
        ("qwen_image", "text_encoder_artifact_revision"),
        ("qwen_image", "text_encoder_artifact_manifest_path"),
        ("qwen_image", "text_encoder_directory"),
        ("qwen_image", "vae_artifact_repository"),
        ("qwen_image", "vae_artifact_revision"),
        ("qwen_image", "vae_artifact_manifest_path"),
        ("qwen_image", "vae_directory"),
        ("qwen_image", "use_kv_cache"),
        ("qwen_image", "max_prompt_tokens"),
        ("service", "service_id"),
        ("service", "bind_host"),
        ("service", "port"),
        ("service", "allow_remote_bind"),
        ("service", "inbound_api_key_file"),
        ("service", "tls"),
        ("service", "server_workers"),
        ("service", "server_backlog"),
        ("service", "keep_alive_timeout_seconds"),
        ("service", "graceful_shutdown_seconds"),
        ("service", "access_log_enabled"),
        ("service", "proxy_headers_enabled"),
        ("service", "server_header_enabled"),
    ],
)
def test_generation_listener_child_field_bound(child: str, field: str) -> None:
    from image_correction.managed_service_server import generation_listener_digest

    local = local_settings()
    value = getattr(local, child)
    assert field in type(value).model_fields
    other = local.model_copy(
        update={child: value.model_copy(update={field: changed(getattr(value, field))})}
    )
    assert generation_listener_digest(local) != generation_listener_digest(other)


@pytest.mark.parametrize(
    "code,status",
    [
        ("setup_required", 503),
        ("output_mode_unsupported", 502),
        *(
            ("qwen_non_finite_" + stage, 500)
            for stage in (
                "prompt",
                "latent_init",
                "transformer",
                "scheduler_step",
                "denoise",
                "decode",
            )
        ),
    ],
)
def test_generation_service_worker_status(code: str, status: int) -> None:
    from image_correction.editor_service import _service_failure
    from image_correction.local_editor import LocalEditorError

    assert _service_failure(LocalEditorError(code, "test double"), invalid_status=400) == (
        status,
        code,
    )


@pytest.mark.asyncio
async def test_generation_server_refuses_unknown_error_vocabulary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    from test_image_generation import EditSettings, image_service

    from image_correction.editor_service import create_editor_app
    from image_correction.local_editor import LocalEditorError

    service, _, _ = image_service()

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise LocalEditorError("test-only-unknown-code", "private prompt")

    monkeypatch.setattr(service, "generate", fail)
    app = create_editor_app(
        service,
        images_edit=EditSettings("none", ("seed",)),
        images_generations=settings(),
        generation_root=tmp_path,
        generation_deployment={"test": "labelled-double"},
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/v1/images/generations",
                json={"model": service.capabilities.model_id, "prompt": "p"},
            )
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "runtime_failed"
        assert "private prompt" not in response.text
    finally:
        service.close()
