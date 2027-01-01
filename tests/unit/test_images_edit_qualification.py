"""CPU tests of the served Images Edit qualification driver (R2 WP12-B1, B2 and B2b).

The endpoint under test is the real ``create_editor_app`` route served by uvicorn on a
loopback port, with a recording test double in place of the SDXL, FLUX.2 Klein or
Qwen-Image-2.1 backend. No GPU, model or ``editor-serve`` process is used; the live runs
are reported separately.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import pytest
import uvicorn
from PIL import Image
from prompt_token_fakes import fake_contract
from test_images_edit_endpoint import (
    BEARER,
    KEY,
    RecordingBackend,
    Settings,
    _alpha_mask,
    _form,
    _qwen_capabilities,
    _record,
    _service,
)
from test_local_editor import capabilities as sdxl_capabilities
from wp12_tls_material import free_port, loopback_server

from image_correction.config import (
    FLUX_REFERENCE_MAX_PIXELS,
    WEELLM_REVISION,
    ConfigurationError,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.editor_concurrency_smoke import _service_config_sha256
from image_correction.editor_contracts import EditorCapabilities, MaskTransport, ReferenceSupport
from image_correction.editor_service import (
    EditorManagedService,
    EditorServiceConfig,
    create_editor_app,
    editor_service_config_from_settings,
)
from image_correction.external_openai_services import load_openai_images_capability_evidence
from image_correction.flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_MODEL_ID,
    FLUX2_PROVIDER_ID,
    FLUX2_RUNTIME_REVISION,
)
from image_correction.images_edit_qualification import (
    IMPLEMENTATION_FILES,
    MICRO_BATCH_MODE,
    CaseTimings,
    EndpointProbe,
    ExerciseResult,
    ImagesEditQualificationError,
    ImagesEditQualificationPlan,
    RoundObservation,
    _cpu_percent,
    analyze_round,
    arrival_gap_summary,
    build_capability_evidence,
    check_candidate,
    difference_metrics,
    exercise_images_edit_endpoint,
    expected_binding_runtime_revision,
    fetch_service_info,
    implementation_files_sha256,
    implementation_sha256,
    listener_process_config,
    main,
    overflow_reference,
    partial_box,
    plan_images_edit_qualification,
    port_is_free,
    reference_cap_probe_side,
    reference_case_prompt,
    reference_case_request,
    reference_refusal_probes,
    require_mask_locality,
    require_owned_server,
    require_visible_edit,
    run_images_edit_qualification,
    select_served_binding,
    served_reference_limit,
    timing_summary,
    validate_source_geometry,
    verify_runtime_identity,
    verify_served_exercise,
    wait_for_port_release,
    wire_mask,
)
from image_correction.images_edit_served_evidence import served_runtime_identity
from image_correction.local_editor import SDXL_MODEL_ID, EditorBackendRegistry
from image_correction.openai_images_editor import OpenAIImagesEditConfig, managed_listener_budget
from image_correction.paths import ProjectPaths
from image_correction.private_flux_evaluation import FluxReferenceListenerService
from image_correction.qwen21_editor import QWEN21_MODEL_ID
from image_correction.resource_settings import ResourceSettings
from image_correction.runtime_pins import DIFFUSERS_RUNTIME_LABEL
from tests.config_factories import copy_gguf_package_manifests, make_editor_service_config
from tests.support.qualification import TEST_FIXTURE_PLAN, TEST_QUALIFICATION
from tests.support.resource_profiles import resource_block

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")

ROOT = Path(__file__).resolve().parents[2]
ROUTE = "sdxl-images-edit"
FLUX_ROUTE = "flux2-klein-images-edit"
QWEN_ROUTE = "qwen-image-images-edit"
WIDTH, HEIGHT = 96, 64  # inside the dev listener envelope (minimum side 64, multiple 8)
OUTSIDE = (9, 8, 7)  # the recording backend's candidate color
INSIDE = (200, 100, 50)


@pytest.fixture(scope="module")
def dev() -> Any:
    return load_runtime_settings(ROOT / "configs" / "dev.yaml", ROOT)


_SPAWN_ATTEMPTS: list[str] = []


class _NoProcessJob:
    """Test guard: any attempt to create the owned editor-serve fails the test.

    The live runner catches ``BaseException`` to write its failure record, so raising
    here alone could leave a test green that expected some other failure. Every attempt
    is therefore also recorded, and the autouse fixture fails the test at teardown.
    """

    def __init__(self) -> None:
        _SPAWN_ATTEMPTS.append("WindowsJob()")
        raise AssertionError("a CPU test must never start editor-serve")


@pytest.fixture(autouse=True)
def _never_spawn(monkeypatch) -> Any:
    import image_correction.images_edit_qualification as driver

    _SPAWN_ATTEMPTS.clear()
    monkeypatch.setattr(driver, "WindowsJob", _NoProcessJob)
    yield
    attempts = list(_SPAWN_ATTEMPTS)
    _SPAWN_ATTEMPTS.clear()
    if attempts:
        pytest.fail(f"a CPU test tried to start editor-serve: {attempts}", pytrace=False)


def _source() -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), OUTSIDE)
    image.paste(INSIDE, partial_box(WIDTH, HEIGHT, fixture_plan=TEST_FIXTURE_PLAN))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _probe(base_url: str, **changes: Any) -> EndpointProbe:
    values: dict[str, Any] = {
        "fixture_plan": TEST_FIXTURE_PLAN,
        "base_url": f"{base_url}/v1",
        "model": SDXL_MODEL_ID,
        "source": _source(),
        "width": WIDTH,
        "height": HEIGHT,
        "mask_encoding": "openai_alpha",
        "prompt": "Paint the mug cobalt blue.",
        "seed": 11,
        "strength": 0.6,
        "concurrency": 2,
        "rounds": 2,
        "request_timeout_seconds": 10.0,
        "settle_timeout_seconds": 5.0,
        "poll_seconds": 0.05,
        "max_response_bytes": 1_000_000,
        "max_image_pixels": 1_000_000,
        "api_key": "loopback-no-service-key",
    }
    values.update(changes)
    return EndpointProbe(**values)


def _reference_png(color: tuple[int, int, int], size: tuple[int, int] = (32, 32)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


REFERENCES = (_reference_png((10, 200, 30)), _reference_png((30, 10, 200)))


def _flux_capabilities(max_references: int = 2) -> EditorCapabilities:
    """A FLUX-like native-mask identity whose endpoint serves ordered references."""

    payload = sdxl_capabilities().model_dump(mode="python")
    for name in ("mask_execution_evidence", "concurrency_evidence"):
        payload[name]["binding"].update(
            backend_id=FLUX2_BACKEND_ID,
            model_revision="flux2-served-test-revision",
            runtime_revision=FLUX2_RUNTIME_REVISION,
        )
    payload.update(
        capability_id="flux2-references-served-test",
        backend_id=FLUX2_BACKEND_ID,
        provider_id=FLUX2_PROVIDER_ID,
        model_id=FLUX2_MODEL_ID,
        model_revision="flux2-served-test-revision",
        runtime_revision=FLUX2_RUNTIME_REVISION,
        reference_support=ReferenceSupport.MULTIPLE,
        max_reference_images=max_references,
        prompt_contract=fake_contract(),
        prompt_projections=("flux_correction_compact_v1", "flux_reference_compact_v2"),
    )
    return EditorCapabilities.model_validate(payload)


def _qwen_without_references() -> EditorCapabilities:
    payload = _qwen_capabilities().model_dump(mode="python")
    payload.update(
        capability_id="qwen21-served-test",
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
    )
    return EditorCapabilities.model_validate(payload)


def _managed_service(
    record: dict[str, Any],
    capabilities: EditorCapabilities,
    *,
    window: float,
    max_batch_size: int = 2,
    references: int = 0,
    max_pixels_per_reference: int | None = None,
    reference_size_multiple: int = 8,
    reference_size_policy: str = "one_size",
    service_config: EditorServiceConfig | None = None,
) -> EditorManagedService:
    """``test_images_edit_endpoint._service`` with a chosen identity and batch size.

    ``max_pixels_per_reference`` builds the real capped FLUX reference listener class
    (decision 59), which refuses an oversized, non-multiple (WP12-B2e) or mismatched
    reference set with 422.
    """

    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(RecordingBackend(capabilities.backend_id, record))
        return registry

    capped: dict[str, Any] = (
        {}
        if max_pixels_per_reference is None
        else {
            "max_pixels_per_reference": max_pixels_per_reference,
            "reference_size_multiple": reference_size_multiple,
            "reference_size_policy": reference_size_policy,
        }
    )
    service_class = EditorManagedService if not capped else FluxReferenceListenerService
    return service_class(
        service_config
        or make_editor_service_config(
            max_image_bytes=100_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=400_000,
            max_output_bytes=100_000,
            max_queue_size=8,
            max_batch_size=max_batch_size,
            max_concurrent_requests=2,
            batch_window_seconds=window,
            request_deadline_seconds=5.0,
            worker_startup_timeout_seconds=5.0,
            worker_count=1,
            reference_evaluation_enabled=references > 0,
            reference_hard_limit=references,
            reference_soft_limit=references,
            max_total_reference_pixels=1_000_000,
        ),
        capabilities,
        factory,
        **capped,
    )


def _served_app(
    record: dict[str, Any],
    *,
    window: float,
    capabilities: EditorCapabilities | None = None,
    images_edit: Settings | None = None,
    max_batch_size: int = 2,
    references: int = 0,
    max_pixels_per_reference: int | None = None,
    reference_size_multiple: int = 8,
    reference_size_policy: str = "one_size",
    service_config: EditorServiceConfig | None = None,
    authorization_value: str | None = None,
    gpu_leases: Any = None,
    signals: Any = None,
) -> tuple[Any, Any]:
    managed = _managed_service(
        record,
        capabilities or sdxl_capabilities(),
        window=window,
        max_batch_size=max_batch_size,
        references=references,
        max_pixels_per_reference=max_pixels_per_reference,
        reference_size_multiple=reference_size_multiple,
        reference_size_policy=reference_size_policy,
        service_config=service_config,
    )
    endpoint = images_edit or Settings("openai_alpha", ("seed", "strength"))
    if gpu_leases is not None:
        managed.attach_gpu_leases(gpu_leases)
    original = managed.lifecycle_snapshot

    def lifecycle_snapshot() -> dict[str, Any]:
        # Test double: the recording backend has no worker process, so the real
        # process-reaped predicate is replaced by "no model resident".
        snapshot = original()
        snapshot["cleanup_verified"] = not managed.model_resident
        return snapshot

    managed.lifecycle_snapshot = lifecycle_snapshot  # type: ignore[method-assign]
    app = create_editor_app(
        managed,
        authorization_value=authorization_value,
        images_edit=endpoint,  # type: ignore[arg-type]
        signals=signals,
    )
    return app, managed


def _exercise(
    tmp_path: Path,
    *,
    window: float,
    fetch_hook: Any = None,
    app: dict[str, Any] | None = None,
    **changes: Any,
) -> tuple[ExerciseResult, dict]:
    """Run the exercise against the real endpoint; ``fetch_hook(call_index, info)`` may
    rewrite a service-info reading to simulate a misbehaving service, and ``app`` holds
    the served identity (``_served_app`` keywords)."""

    record = _record()
    served, managed = _served_app(record, window=window, **(app or {}))
    calls = [0]
    try:
        with loopback_server(served) as base:
            probe = _probe(base, **changes)

            def fetch() -> dict[str, Any]:
                info = fetch_service_info(f"{base}/v1", 5.0)
                calls[0] += 1
                return info if fetch_hook is None else fetch_hook(calls[0], info)

            result = exercise_images_edit_endpoint(
                probe,
                tmp_path,
                fetch=fetch,
                qualification=TEST_QUALIFICATION,
            )
    finally:
        managed.close()
    return result, record


def test_service_info_lists_sdxl_batches_with_admission_times_and_no_pid() -> None:
    """R2 WP12-B1: every backend exposes the P2-A admission times, not only WeeLLM."""

    record = _record()
    managed = _service(record, sdxl_capabilities(), batch_window_seconds=0.5)
    app = create_editor_app(
        managed,
        authorization_value=KEY,
        images_edit=Settings("openai_alpha", ("seed", "strength")),  # type: ignore[arg-type]
    )

    async def scenario() -> dict[str, Any]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:

            async def post(seed: str) -> httpx.Response:
                data, files = _form(fields={"seed": seed}, mask=_alpha_mask())
                return await client.post("/v1/images/edits", data=data, files=files, headers=BEARER)

            responses = await asyncio.gather(post("1"), post("2"))
            assert [item.status_code for item in responses] == [200, 200]
            info = await client.get("/v1/service-info", headers={"Authorization": KEY})
            unauthorized = await client.get("/v1/service-info")
        assert unauthorized.status_code == 401
        return info.json()

    try:
        info = asyncio.run(scenario())
    finally:
        managed.close()
    assert "server_pid" not in info and "reference_max_concurrent_requests" not in info
    (batch,) = info["recent_batches"]
    assert len(batch["request_ids"]) == 2
    assert all(item.startswith("images-edit-") for item in batch["request_ids"])
    assert len(batch["admitted_monotonic"]) == 2
    assert batch["outcome"] == "completed"
    assert set(batch) == {
        "slot",
        "request_ids",
        "started_monotonic",
        "ended_monotonic",
        "outcome",
        "admitted_monotonic",
    }


def test_exercise_against_the_real_endpoint_derives_valid_evidence(tmp_path: Path, dev) -> None:
    result, record = _exercise(tmp_path, window=0.5)
    cases = {case["case"]: case for case in result.cases}
    assert cases["wrong_model"]["code"] == "model_mismatch"
    assert cases["empty_mask"]["code"] == "mask_invalid"
    assert cases["mask_geometry"]["code"] == "mask_geometry_mismatch"
    # R2 WP12-B2: a canvas other than the source's and one reference too many are refused.
    assert cases["size_mismatch"]["code"] == "size_mismatch"
    assert cases["reference_overflow"]["code"] == "reference_limit_exceeded"
    assert {name for name, case in cases.items() if case["status"] == 200} == {
        "full",
        "partial",
        "partial_strength",
    }
    assert cases["partial"]["outside_mae"] == 0.0 and cases["partial"]["inside_mae"] > 0
    assert result.extension_fields_tested == {"seed", "strength"}
    # Three single edits, then two co-batched rounds of two concurrent callers.
    assert [len(batch) for batch in record["batches"]] == [1, 1, 1, 2, 2]
    strengths = [request.strength for batch in record["batches"] for request in batch]
    assert strengths == [None, None, 0.6, None, None, None, None]
    assert all(item.micro_batched and item.concurrently_admitted == 2 for item in result.rounds)
    assert all(len(item.arrival_gaps_ms) == 1 for item in result.rounds)
    # Every round candidate is held to the partial-mask locality bound (R2 WP12-B2).
    assert [len(item.candidate_metrics) for item in result.rounds] == [2, 2]
    assert all(
        metrics["outside_mae"] == 0.0 and metrics["inside_mae"] > 0
        for item in result.rounds
        for metrics in item.candidate_metrics
    )
    assert result.completed_requests == 7 and result.observed_reference_images == 0
    for name in ("source.png", "mask-partial.png", "candidate-partial.png"):
        assert (tmp_path / name).is_file()
    assert (tmp_path / "candidate-round1-caller1.png").is_file()

    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    evidence = build_capability_evidence(
        binding, capabilities, result, report_sha256="a" * 64, listener_budget=None
    )
    assert evidence.observed_concurrent_requests == 2
    assert evidence.extension_fields_tested == frozenset({"seed", "strength"})
    assert evidence.production_qualified and evidence.qualification_kind == "live_endpoint"
    assert evidence.managed_listener_budget is None
    assert evidence.reference_support is ReferenceSupport.NONE
    _load_with_binding(tmp_path, binding, evidence)
    summary = arrival_gap_summary(result.rounds, 500)
    assert summary["micro_batched_rounds"] == 2 and summary["gaps_within_window"] == 2


def _load_with_binding(tmp_path: Path, binding: Any, evidence: Any) -> OpenAIImagesEditConfig:
    """Load derived evidence with the production loader and fit it to the route binding."""

    encoded = json.dumps(evidence.model_dump(mode="json"), sort_keys=True).encode()
    path = tmp_path / "evidence.json"
    path.write_bytes(encoded)
    loaded = load_openai_images_capability_evidence(
        path, expected_sha256=hashlib.sha256(encoded).hexdigest()
    )
    return OpenAIImagesEditConfig(
        edit_source_orientation=binding.edit_source_orientation,
        reference_transfer=binding.reference_transfer,
        protocol=binding.protocol,
        protocol_revision=binding.protocol_revision,
        endpoint_route=binding.endpoint_route,
        base_url=binding.base_url,
        data_boundary=binding.data_boundary,
        model=binding.model,
        model_variant=binding.model_variant,
        provider_id=binding.provider_id,
        runtime_id=binding.runtime_id,
        runtime_revision=binding.runtime_revision,
        mask_encoding=binding.mask_encoding,
        extension_fields=frozenset(binding.extension_fields),
        prompt_projection=binding.prompt_projection,
        prompt_contract=binding.prompt_contract,
        reference_tag_style=binding.reference_tag_style,
        source_size_multiple=binding.source_size_multiple,
        production_qualification=binding.production_qualification,
        output_format=binding.output_format,
        fixed_output_size=None,
        max_reference_images=binding.max_reference_images,
        reference_max_pixels=binding.reference_max_pixels,
        reference_max_aspect_error=binding.reference_max_aspect_error,
        reference_manifest_required=binding.reference_manifest_required,
        reference_long_side=binding.reference_long_side,
        max_raw_reference_pixels=binding.max_raw_reference_pixels,
        reference_size_policy=binding.reference_size_policy,
        max_concurrent_requests=binding.max_concurrent_requests,
        request_timeout_seconds=binding.request_timeout_seconds,
        max_input_image_bytes=binding.max_input_image_bytes,
        max_total_input_bytes=binding.max_total_input_bytes,
        max_input_pixels=binding.max_input_pixels,
        max_response_bytes=binding.max_response_bytes,
        max_candidate_bytes=binding.max_candidate_bytes,
        max_output_pixels=binding.max_output_pixels,
        max_prompt_characters=binding.max_prompt_characters,
        transport_retries=binding.transport_retries,
        backend_extension_policy=binding.backend_extension_policy,
        capability_evidence=loaded,
    )


def test_serial_rounds_are_measured_but_never_qualify(tmp_path: Path, dev) -> None:
    """A service that runs the concurrent callers one-by-one: gaps recorded, no evidence.

    R2 WP12-B2 (windows-latest run 36239810244): a zero batch window alone does not make
    the service serial, because its scheduler may still find both callers queued and
    batch them. The serial service is made deterministic with a batch size of one.
    """

    result, record = _exercise(tmp_path, window=0.0, rounds=1, app={"max_batch_size": 1})
    (observation,) = result.rounds
    assert [len(batch) for batch in record["batches"]] == [1, 1, 1, 1, 1]
    assert not observation.micro_batched and observation.batch_sizes == (1, 1)
    assert observation.max_arrival_gap_ms >= 0
    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    with pytest.raises(ImagesEditQualificationError, match="micro-batched"):
        build_capability_evidence(
            binding, capabilities, result, report_sha256="a" * 64, listener_budget=None
        )


def _qwen_binding(dev: Any, references: int) -> Any:
    return dev.settings.editor.openai_images_routes[QWEN_ROUTE].model_copy(
        update={"max_reference_images": references}
    )


def test_maskless_route_with_references_derives_weellm_evidence(tmp_path: Path, dev) -> None:
    """Qwen-Image: instruction-only refusals and edit, ordered references, listener budget."""

    result, record = _exercise(
        tmp_path,
        window=0.5,
        app={
            "capabilities": _qwen_capabilities(2),
            "images_edit": Settings("none", ("seed",)),
            "references": 2,
        },
        model=QWEN21_MODEL_ID,
        mask_encoding="none",
        strength=None,
        references=REFERENCES,
        served_reference_limit=2,
        # R3-A1: a Qwen route exercises its indexed projection; V06 has no indexed
        # reference form and refuses a request that carries references.
        reference_prompt_projection="qwen_image_indexed_v1",
        reference_tag_style="qwen_angle",
    )
    cases = {case["case"]: case for case in result.cases}
    assert [case["case"] for case in result.cases] == [
        "wrong_model",
        "mask_unsupported",
        "size_mismatch",
        "reference_overflow",
        "instruction",
        "reference",
    ]
    assert cases["mask_unsupported"]["code"] == "mask_unsupported"
    assert cases["reference_overflow"]["code"] == "reference_limit_exceeded"
    assert cases["instruction"]["overall_mae"] >= 0.5
    assert "inside_mae" not in cases["instruction"]
    assert cases["reference"]["reference_count"] == 2
    # One instruction edit, one reference edit, then two co-batched rounds.
    assert [len(batch) for batch in record["batches"]] == [1, 1, 2, 2]
    (reference_request,) = record["batches"][1]
    assert [item.image.data for item in reference_request.references] == list(REFERENCES)
    assert reference_request.native_mask is None
    assert all(not request.references for batch in record["batches"][2:] for request in batch)
    assert all(
        set(metrics) == {"overall_mae"}
        for item in result.rounds
        for metrics in item.candidate_metrics
    )
    assert (tmp_path / "reference-1.png").read_bytes() == REFERENCES[1]
    assert (tmp_path / "mask-refused.png").is_file()
    assert result.observed_reference_images == 2
    # Decision 54: the reference edit sends the route projection of a test-owned request,
    # recorded by digest and length; every other edit sends the operator prompt verbatim.
    assert result.reference_prompt is not None
    assert result.reference_prompt["projection"] == "qwen_image_indexed_v1"
    assert result.reference_prompt["reference_tag_style"] == "qwen_angle"
    sent_prompt = reference_request.transport_prompt
    assert result.reference_prompt["text"] == sent_prompt
    assert hashlib.sha256(sent_prompt.encode()).hexdigest() == result.reference_prompt["sha256"]
    assert len(sent_prompt) == result.reference_prompt["characters"]
    assert "Paint the mug cobalt blue." in sent_prompt
    # Each sent reference is named by its position tag and the bound subject noun.
    assert "Edit <image1>." in sent_prompt
    assert "<image2> shows the reference object (1)." in sent_prompt
    assert "<image3> shows the reference object (2)." in sent_prompt
    (instruction_request,) = record["batches"][0]
    assert instruction_request.transport_prompt == "Paint the mug cobalt blue."
    # QA P3-2: each edit records its own serving batch, and passed its candidate check.
    assert [item["size"] for item in cases["instruction"]["batches"]] == [1]
    assert [item["size"] for item in cases["reference"]["batches"]] == [1]
    assert all(case["candidate_check_passed"] for case in result.cases if case["status"] == 200)

    binding = _qwen_binding(dev, 2)
    budget = managed_listener_budget(dev.settings.editor.local_services["qwen-image"])
    assert budget is not None and budget.backend == "qwen_image_2_1"
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    evidence = build_capability_evidence(
        binding, capabilities, result, report_sha256="a" * 64, listener_budget=budget
    )
    assert evidence.mask_transport is MaskTransport.NONE and evidence.mask_encoding == "none"
    assert evidence.reference_support is ReferenceSupport.MULTIPLE
    assert (evidence.max_reference_images, evidence.observed_reference_images) == (2, 2)
    assert not evidence.mask_empty_full_partial_tested
    assert not evidence.mask_source_canvas_tested
    assert evidence.managed_listener_budget == budget
    assert evidence.reference_prompt_projection == "qwen_image_indexed_v1"
    assert evidence.reference_tag_style == "qwen_angle"
    assert evidence.capacity_rejection_observed is False
    config = _load_with_binding(tmp_path, binding, evidence)
    assert config.capability_evidence.managed_listener_budget == budget
    # The evidence names the projection its reference edit exercised, never another one.
    with pytest.raises(ImagesEditQualificationError, match="listener prompt capability differs"):
        build_capability_evidence(
            binding.model_copy(update={"prompt_projection": "sdxl_clip_v1"}),
            capabilities,
            result,
            report_sha256="a" * 64,
            listener_budget=budget,
        )
    # A WeeLLM label cannot publish evidence without the listener budget.
    with pytest.raises(ImagesEditQualificationError, match="does not form evidence"):
        build_capability_evidence(
            binding, capabilities, result, report_sha256="a" * 64, listener_budget=None
        )
    # A binding that advertises one reference is exercised with exactly one.
    with pytest.raises(ImagesEditQualificationError, match="reference count differs"):
        build_capability_evidence(
            _qwen_binding(dev, 1),
            capabilities,
            result,
            report_sha256="a" * 64,
            listener_budget=budget,
        )


def test_native_mask_route_sends_ordered_references_with_its_mask(tmp_path: Path, dev) -> None:
    """FLUX.2 Klein: the reference edit carries the partial mask and every reference.

    The listener is the real capped reference listener class (1,024 pixels per reference,
    size multiple 8); the exercise proves its three 422 refusals (WP12-B2d and B2e).
    """

    result, record = _exercise(
        tmp_path,
        window=0.5,
        rounds=1,
        app={
            "capabilities": _flux_capabilities(2),
            "images_edit": Settings("openai_alpha", ("seed",)),
            "references": 2,
            "max_pixels_per_reference": 1_024,
        },
        model=FLUX2_MODEL_ID,
        strength=None,
        references=REFERENCES,
        served_reference_limit=2,
        reference_prompt_projection="flux_reference_compact_v2",
        listener_reference_cap=1_024,
        listener_size_multiple=8,
        listener_reference_size_policy="one_size",
    )
    cases = {case["case"]: case for case in result.cases}
    # One 40 x 40 reference (the smallest multiple-of-8 square above 1,024 pixels), one
    # 7 x 7 reference (not a multiple of 8), then two small references of different sizes:
    # all refused before admission, with no candidate.
    assert cases["reference_too_large"] == {
        "case": "reference_too_large",
        "status": 422,
        "code": "reference_too_large",
        "elapsed_seconds": cases["reference_too_large"]["elapsed_seconds"],
        "reference_sizes": [[40, 40]],
        "listener_reference_cap": 1_024,
    }
    assert cases["reference_size_not_multiple"] == {
        "case": "reference_size_not_multiple",
        "status": 422,
        "code": "reference_size_not_multiple",
        "elapsed_seconds": cases["reference_size_not_multiple"]["elapsed_seconds"],
        "reference_sizes": [[7, 7]],
        "listener_reference_cap": 1_024,
    }
    assert cases["reference_geometry_mismatch"]["status"] == 422
    assert cases["reference_geometry_mismatch"]["code"] == "reference_geometry_mismatch"
    assert cases["reference_geometry_mismatch"]["reference_sizes"] == [[8, 8], [8, 16]]
    assert cases["reference"]["reference_count"] == 2
    assert cases["reference"]["outside_mae"] == 0.0 and cases["reference"]["inside_mae"] > 0
    assert [len(batch) for batch in record["batches"]] == [1, 1, 1, 2]
    (reference_request,) = record["batches"][2]
    assert [item.image.data for item in reference_request.references] == list(REFERENCES)
    assert reference_request.native_mask is not None
    sent_prompt = reference_request.transport_prompt
    assert result.reference_prompt is not None
    assert result.reference_prompt["projection"] == "flux_reference_compact_v2"
    assert hashlib.sha256(sent_prompt.encode()).hexdigest() == result.reference_prompt["sha256"]
    assert "The native mask marks the only area that may change." in sent_prompt
    # R3-A1: the indexed projection names each reference by its subject and position.
    assert (
        "Use the reference object (1) from image 2 and the reference object (2)"
        " from image 3." in sent_prompt
    )
    assert "Image 3 shows the reference object (2)." in sent_prompt
    assert "images-edit-reference-case" not in sent_prompt
    served = dev.settings.editor.openai_images_routes[FLUX_ROUTE]
    # A FLUX.2 Klein reference route carries its cap and raw ceiling (WP12-B2c).
    binding = served.model_copy(
        update={
            "max_reference_images": 2,
            "prompt_projection": "flux_reference_compact_v2",
            "reference_max_pixels": 262_144,
            "max_raw_reference_pixels": served.max_input_pixels,
            "reference_size_policy": "one_size",
        }
    )
    budget = managed_listener_budget(dev.settings.editor.local_services["flux2-klein"])
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    evidence = build_capability_evidence(
        binding, capabilities, result, report_sha256="a" * 64, listener_budget=budget
    )
    # A capped route's evidence needs all three live reference refusals.
    for missing in (
        "reference_too_large",
        "reference_size_not_multiple",
        "reference_geometry_mismatch",
    ):
        partial = dataclasses.replace(
            result, cases=[case for case in result.cases if case["case"] != missing]
        )
        with pytest.raises(ImagesEditQualificationError, match="missing a required case"):
            build_capability_evidence(
                binding, capabilities, partial, report_sha256="a" * 64, listener_budget=budget
            )
    assert evidence.mask_transport is MaskTransport.NATIVE_MASK
    assert evidence.reference_support is ReferenceSupport.MULTIPLE
    assert evidence.managed_listener_budget == budget and budget is not None
    assert evidence.reference_prompt_projection == "flux_reference_compact_v2"
    _load_with_binding(tmp_path, binding, evidence)
    with pytest.raises(ImagesEditQualificationError, match="prompt capability differs"):
        build_capability_evidence(
            binding.model_copy(update={"prompt_projection": "edit_instruction_v06"}),
            capabilities,
            result,
            report_sha256="a" * 64,
            listener_budget=budget,
        )


def test_instruction_candidate_that_equals_its_source_is_refused(tmp_path: Path) -> None:
    """A maskless candidate must visibly differ from the source; it is kept for review."""

    solid = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), OUTSIDE).save(solid, format="PNG")
    with pytest.raises(ImagesEditQualificationError, match="did not change the source"):
        _exercise(
            tmp_path,
            window=0.0,
            app={
                "capabilities": _qwen_without_references(),
                "images_edit": Settings("none", ("seed",)),
            },
            model=QWEN21_MODEL_ID,
            mask_encoding="none",
            strength=None,
            source=solid.getvalue(),
        )
    assert (tmp_path / "candidate-instruction.png").is_file()


def test_candidate_checks_follow_the_route_mask() -> None:
    solid = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), OUTSIDE).save(solid, format="PNG")
    maskless = _probe("http://127.0.0.1:1", mask_encoding="none")
    assert set(
        check_candidate(
            maskless,
            solid.getvalue(),
            qualification=TEST_QUALIFICATION,
        )
    ) == {"overall_mae"}
    native = _probe("http://127.0.0.1:1")
    assert (
        check_candidate(
            native,
            solid.getvalue(),
            qualification=TEST_QUALIFICATION,
        )["outside_mae"]
        == 0.0
    )
    full = check_candidate(
        native,
        solid.getvalue(),
        full_mask=True,
        qualification=TEST_QUALIFICATION,
    )
    assert full["inside_mae"] == full["overall_mae"]
    require_visible_edit(
        {"overall_mae": 0.5},
        qualification=TEST_QUALIFICATION,
    )
    with pytest.raises(ImagesEditQualificationError, match="did not change"):
        require_visible_edit(
            {"overall_mae": 0.49},
            qualification=TEST_QUALIFICATION,
        )
    with Image.open(io.BytesIO(overflow_reference(TEST_FIXTURE_PLAN))) as tiny:
        assert (tiny.format, tiny.size) == ("PNG", (16, 16))


def test_exercise_refuses_a_service_that_is_not_fresh(tmp_path: Path) -> None:
    record = _record()
    app, managed = _served_app(record, window=0.0)
    try:
        with loopback_server(app) as base:
            data, files = _form(fields={"seed": "1"}, mask=_alpha_mask())
            response = httpx.post(f"{base}/v1/images/edits", data=data, files=files)
            assert response.status_code == 200
            with pytest.raises(ImagesEditQualificationError, match="fresh"):
                exercise_images_edit_endpoint(
                    _probe(base),
                    tmp_path,
                    fetch=lambda: fetch_service_info(f"{base}/v1", 5.0),
                    qualification=TEST_QUALIFICATION,
                )
    finally:
        managed.close()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"model": "another-model"}, "model differs"),
        ({"mask_encoding": "binary"}, "mask encoding differs"),
        ({"strength": None}, "extension fields differ"),
        ({"served_reference_limit": 1}, "reference limit differs"),
    ],
)
def test_exercise_refuses_an_endpoint_that_differs_from_the_plan(
    tmp_path: Path, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ImagesEditQualificationError, match=message):
        _exercise(tmp_path, window=0.0, **changes)


def test_dead_owned_server_stops_the_exercise(tmp_path: Path) -> None:
    record = _record()
    app, managed = _served_app(record, window=0.0)

    def dead() -> None:
        raise ImagesEditQualificationError("the owned editor-serve exited")

    try:
        with (
            loopback_server(app) as base,
            pytest.raises(ImagesEditQualificationError, match="exited"),
        ):
            exercise_images_edit_endpoint(
                _probe(base),
                tmp_path,
                fetch=lambda: fetch_service_info(f"{base}/v1", 5.0),
                check_alive=dead,
                qualification=TEST_QUALIFICATION,
            )
    finally:
        managed.close()
    assert not record["batches"]


def test_exercise_refuses_a_service_that_already_reports_batches(tmp_path: Path) -> None:
    """QA P3-2 (m7): admitted 0 with a leftover batch history is not a fresh service."""

    def stale_history(call: int, info: dict[str, Any]) -> dict[str, Any]:
        if call == 1:
            info["recent_batches"] = [{"request_ids": ["earlier"], "admitted_monotonic": [0.0]}]
        return info

    with pytest.raises(ImagesEditQualificationError, match="fresh configured service"):
        _exercise(tmp_path, window=0.0, fetch_hook=stale_history)


def test_exercise_refuses_a_refusal_that_reached_the_scheduler(tmp_path: Path) -> None:
    """QA P3-2 (m4): the three refusals must be rejected before admission."""

    def admitted_refusal(call: int, info: dict[str, Any]) -> dict[str, Any]:
        if call == 2:  # the reading taken right after the refusals
            info["concurrency"]["admitted"] = 1
        return info

    with pytest.raises(ImagesEditQualificationError, match="refused request reached"):
        _exercise(tmp_path, window=0.0, fetch_hook=admitted_refusal)
    assert (tmp_path / "source.png").is_file()
    assert not (tmp_path / "candidate-full.png").exists()


def _source_with_outside(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), color)
    image.paste(INSIDE, partial_box(WIDTH, HEIGHT, fixture_plan=TEST_FIXTURE_PLAN))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_exercise_refuses_a_partial_edit_that_changes_pixels_outside_its_mask(
    tmp_path: Path,
) -> None:
    """QA P3-1 (m1): the test double repaints the whole canvas, including outside the box."""

    # The recording backend always returns a solid OUTSIDE-colored canvas; a source whose
    # outside differs makes every "edit" change pixels outside the partial box.
    source = _source_with_outside((240, 240, 240))
    with pytest.raises(ImagesEditQualificationError, match="not local to its mask"):
        _exercise(tmp_path, window=0.0, source=source)
    # The full-mask edit has no locality bound and passes; the partial one is refused.
    assert (tmp_path / "candidate-full.png").is_file()
    assert (tmp_path / "candidate-partial.png").is_file()
    assert not (tmp_path / "candidate-partial_strength.png").exists()


def test_round_candidates_are_locality_checked(tmp_path: Path, monkeypatch) -> None:
    """QA P3-1, closed in R2 WP12-B2: a round candidate that repaints outside its mask fails.

    The single edits pass. Each concurrent-round candidate is written for review and then
    held to the same partial-mask bound, so the exercise stops at the first round.
    """

    import test_images_edit_endpoint as endpoint_tests

    original_png = endpoint_tests._png
    calls = [0]

    def png(size: tuple[int, int], color: tuple[int, int, int], image_format: str = "PNG") -> bytes:
        calls[0] += 1
        # The first three candidates are the single edits; later ones are round callers.
        return original_png(size, color if calls[0] <= 3 else (240, 240, 240), image_format)

    monkeypatch.setattr(endpoint_tests, "_png", png)
    with pytest.raises(ImagesEditQualificationError, match="not local to its mask"):
        _exercise(tmp_path, window=0.5, rounds=1)
    assert (tmp_path / "candidate-partial_strength.png").is_file()
    round_candidate = (tmp_path / "candidate-round0-caller0.png").read_bytes()
    metrics = difference_metrics(
        _source(), round_candidate, partial_box(WIDTH, HEIGHT, fixture_plan=TEST_FIXTURE_PLAN)
    )
    assert metrics["outside_mae"] > 12.0


def _batch(ids: tuple[str, ...], admitted: tuple[float, ...], start: float, end: float) -> dict:
    return {
        "slot": 0,
        "request_ids": ids,
        "started_monotonic": start,
        "ended_monotonic": end,
        "outcome": "completed",
        "admitted_monotonic": admitted,
    }


def test_round_analysis_measures_gaps_overlap_and_batching() -> None:
    together = analyze_round(
        0,
        [_batch(("a", "b"), (10.0, 10.004), 10.02, 60.0)],
        expected_requests=2,
        client_elapsed_seconds=(50.1, 50.0),
    )
    assert together.micro_batched and together.concurrently_admitted == 2
    assert together.arrival_gaps_ms == (4.0,) and together.batch_sizes == (2,)
    serial = analyze_round(
        1,
        [
            _batch(("a",), (10.0,), 10.01, 60.0),
            _batch(("b",), (10.035,), 60.1, 110.0),
        ],
        expected_requests=2,
        client_elapsed_seconds=(50.0, 100.0),
    )
    assert not serial.micro_batched and serial.concurrently_admitted == 2
    assert serial.max_arrival_gap_ms == 35.0
    late = analyze_round(
        2,
        [_batch(("a",), (10.0,), 10.01, 60.0), _batch(("b",), (61.0,), 61.1, 110.0)],
        expected_requests=2,
        client_elapsed_seconds=(50.0, 50.0),
    )
    assert late.concurrently_admitted == 1
    summary = arrival_gap_summary([together, serial], 10)
    assert summary["max_gap_ms"] == 35.0 and summary["gaps_within_window"] == 1


@pytest.mark.parametrize(
    "batches",
    [
        [_batch(("a",), (1.0,), 1.1, 2.0)],
        [_batch(("a", "a"), (1.0, 1.0), 1.1, 2.0)],
        [dict(_batch(("a", "b"), (1.0, 1.0), 1.1, 2.0), outcome="failed")],
        [_batch(("a", "b"), (1.0,), 1.1, 2.0)],
    ],
)
def test_round_analysis_refuses_incomplete_batches(batches: list[dict]) -> None:
    with pytest.raises(ImagesEditQualificationError):
        analyze_round(0, batches, expected_requests=2, client_elapsed_seconds=(1.0, 1.0))


def test_mask_locality_bounds_and_metrics() -> None:
    source = _source()
    box = partial_box(WIDTH, HEIGHT, fixture_plan=TEST_FIXTURE_PLAN)
    solid = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), OUTSIDE).save(solid, format="PNG")
    metrics = difference_metrics(source, solid.getvalue(), box)
    assert metrics["outside_mae"] == 0.0 and metrics["inside_mae"] > 50
    require_mask_locality(
        metrics,
        qualification=TEST_QUALIFICATION,
    )
    for bad in (
        {"inside_mae": 0.1, "outside_mae": 0.0},  # the box did not change
        {"inside_mae": 40.0, "outside_mae": 20.0},  # outside exceeds its bound
        {"inside_mae": 5.0, "outside_mae": 6.0},  # inverted polarity
    ):
        with pytest.raises(ImagesEditQualificationError, match="local"):
            require_mask_locality(
                bad,
                qualification=TEST_QUALIFICATION,
            )
    tiny = io.BytesIO()
    Image.new("RGB", (8, 8)).save(tiny, format="PNG")
    with pytest.raises(ImagesEditQualificationError, match="geometry"):
        difference_metrics(source, tiny.getvalue(), box)


def test_wire_masks_follow_each_encoding() -> None:
    alpha = Image.open(io.BytesIO(wire_mask("openai_alpha", 8, 8, (2, 2, 4, 4))))
    assert alpha.mode == "RGBA"
    assert alpha.getpixel((2, 2))[3] == 0 and alpha.getpixel((0, 0))[3] == 255
    binary = Image.open(io.BytesIO(wire_mask("binary", 8, 8, (2, 2, 4, 4))))
    assert binary.mode == "L" and binary.getpixel((3, 3)) == 255 and binary.getpixel((5, 5)) == 0
    assert Image.open(io.BytesIO(wire_mask("binary", 8, 8, None))).getextrema() == (0, 0)
    with pytest.raises(ImagesEditQualificationError):
        wire_mask("none", 8, 8, None)


def test_dev_route_selects_its_managed_sdxl_listener(dev) -> None:
    binding, local = select_served_binding(dev.settings, ROUTE)
    assert binding.model == SDXL_MODEL_ID
    assert local.service is not None and local.service.service_id == "sdxl-editor"
    assert local.images_edit is not None
    assert expected_binding_runtime_revision(local.backend) == binding.runtime_revision
    assert managed_listener_budget(local) is None


@pytest.mark.parametrize(
    ("route", "service_id", "mask_encoding"),
    [
        (FLUX_ROUTE, "flux2-klein-editor", "openai_alpha"),
        (QWEN_ROUTE, "qwen-image-editor", "none"),
    ],
)
def test_dev_weellm_routes_select_their_named_listeners(
    dev, route: str, service_id: str, mask_encoding: str
) -> None:
    binding, local = select_served_binding(dev.settings, route)
    assert local.service is not None and local.service.service_id == service_id
    assert binding.mask_encoding == mask_encoding
    assert served_reference_limit(local) == binding.max_reference_images
    assert expected_binding_runtime_revision(local.backend) == f"weellm:{WEELLM_REVISION}"
    assert binding.runtime_revision == expected_binding_runtime_revision(local.backend)
    budget = managed_listener_budget(local)
    assert budget is not None and budget.backend == local.backend


def _with_binding(dev: Any, **changes: Any) -> Any:
    editor = dev.settings.editor
    binding = editor.openai_images_routes[ROUTE].model_copy(update=changes)
    routes = {**editor.openai_images_routes, ROUTE: binding}
    return dev.settings.model_copy(
        update={"editor": editor.model_copy(update={"openai_images_routes": routes})}
    )


def _with_listener(dev: Any, **changes: Any) -> Any:
    editor = dev.settings.editor
    local = editor.local.model_copy(update=changes)
    services = {**editor.local_services, "sdxl": local}
    return dev.settings.model_copy(
        update={"editor": editor.model_copy(update={"local": local, "local_services": services})}
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"data_boundary": "third_party"}, "keyless loopback"),
        ({"allow_remote_endpoint": True}, "keyless loopback"),
        ({"service_api_key_file": ".secrets/editor.key"}, "keyless loopback"),
        ({"max_reference_images": 1}, "references exceed the managed listener"),
        ({"mask_encoding": "none"}, "differs from its managed"),
        ({"output_format": "jpeg"}, "canvas or output format"),
        ({"fixed_output_width": 64, "fixed_output_height": 64}, "canvas or output format"),
        ({"base_url": "http://127.0.0.1:8199/v1"}, "exactly one managed listener"),
        ({"base_url": "https://editor.example:8443/v1"}, "not loopback"),
        ({"extension_fields": ("seed", "strength", "steps")}, "differs from its managed"),
        ({"max_concurrent_requests": 64}, "concurrency exceeds"),
    ],
)
def test_binding_selection_refuses_what_the_driver_cannot_qualify(
    dev, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ImagesEditQualificationError, match=message):
        select_served_binding(_with_binding(dev, **changes), ROUTE)


def test_binding_selection_refuses_a_keyed_or_unknown_listener(dev) -> None:
    service = dev.settings.editor.local.service
    keyed = service.model_copy(update={"inbound_api_key_file": ".secrets/editor.key"})
    with pytest.raises(ImagesEditQualificationError, match="without a key"):
        select_served_binding(_with_listener(dev, service=keyed), ROUTE)
    with pytest.raises(ImagesEditQualificationError, match="not qualified here"):
        select_served_binding(_with_listener(dev, backend=None), ROUTE)
    # A WeeLLM listener that is not a named route cannot be served by editor-serve.
    editor = dev.settings.editor
    unnamed = editor.model_copy(
        update={
            "local": editor.local.model_copy(update={"backend": "flux2_klein_native_mask"}),
            "local_services": {
                key: value for key, value in editor.local_services.items() if key != "sdxl"
            },
        }
    )
    with pytest.raises(ImagesEditQualificationError, match="named editor route"):
        select_served_binding(dev.settings.model_copy(update={"editor": unnamed}), ROUTE)
    with pytest.raises(ImagesEditQualificationError, match="CUDA"):
        select_served_binding(
            _with_listener(
                dev, resources=ResourceSettings.model_validate(resource_block(ram=4 << 30))
            ),
            ROUTE,
        )
    with pytest.raises(ImagesEditQualificationError, match="not an enabled"):
        select_served_binding(dev.settings, "sdxl")
    # R2 P4a (D3) residual: a materialized safetensors listener is not served here yet
    # (test double: model_copy skips the package validation).
    qwen = editor.local_services["qwen-image"].model_copy(
        update={"safetensors_package": SimpleNamespace(layout="complete_diffusers_snapshot")}
    )
    materialized = editor.model_copy(
        update={"local_services": {**editor.local_services, "qwen-image": qwen}}
    )
    with pytest.raises(ImagesEditQualificationError, match="safetensors listener"):
        select_served_binding(dev.settings.model_copy(update={"editor": materialized}), QWEN_ROUTE)


def test_source_geometry_follows_both_envelopes(dev) -> None:
    binding, local = select_served_binding(dev.settings, ROUTE)
    assert validate_source_geometry(_source(), binding=binding, local=local) == (WIDTH, HEIGHT)
    odd = io.BytesIO()
    Image.new("RGB", (60, 48)).save(odd, format="PNG")
    jpeg = io.BytesIO()
    Image.new("RGB", (64, 48)).save(jpeg, format="JPEG")
    for data in (odd.getvalue(), jpeg.getvalue(), b"not an image"):
        with pytest.raises(ImagesEditQualificationError):
            validate_source_geometry(data, binding=binding, local=local)


def _plan(dev: Any, tmp_path: Path, port: int) -> ImagesEditQualificationPlan:
    binding, local = select_served_binding(dev.settings, ROUTE)
    return ImagesEditQualificationPlan(
        route_id=ROUTE,
        binding=binding,
        local=local,
        service_id="sdxl-editor",
        service_base_url=f"http://127.0.0.1:{port}/v1",
        port=port,
        source_path=tmp_path / "source.png",
        source_sha256="0" * 64,
        output_directory=tmp_path / "out",
        readiness_timeout_seconds=1.0,
        teardown_timeout_seconds=1.0,
        gpu_ids=(0,),
        probe=_probe(f"http://127.0.0.1:{port}"),
        qualification=TEST_QUALIFICATION,
    )


def test_live_run_fails_closed_before_any_process_or_output(
    dev, tmp_path: Path, monkeypatch
) -> None:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]
    try:
        plan = _plan(dev, tmp_path, port)
        assert not port_is_free(port, 5.0)
        if sys.platform == "win32":
            with pytest.raises(ImagesEditQualificationError, match="already in use"):
                run_images_edit_qualification(dev, plan, config_path=Path("configs/dev.yaml"))
            stale = dataclasses.replace(
                plan, binding=plan.binding.model_copy(update={"runtime_revision": "diffusers:x"})
            )
            with pytest.raises(ImagesEditQualificationError, match="pinned Diffusers"):
                run_images_edit_qualification(dev, stale, config_path=Path("configs/dev.yaml"))
        # Windows Job and Linux subreaper ownership are the only supported adapters; any
        # other platform is refused before a port or process is touched.
        monkeypatch.setattr(sys, "platform", "darwin")
        with pytest.raises(ImagesEditQualificationError, match="Windows Job or Linux subreaper"):
            run_images_edit_qualification(dev, plan, config_path=Path("configs/dev.yaml"))
        # The Linux adapter is accepted: the next fail-closed gate (port in use) answers
        # before any process or output exists.
        monkeypatch.setattr(sys, "platform", "linux")
        with pytest.raises(ImagesEditQualificationError, match="already in use"):
            run_images_edit_qualification(dev, plan, config_path=Path("configs/dev.yaml"))
    finally:
        listener.close()
    assert not (tmp_path / "out").exists()
    assert port_is_free(port, 10.0)


def test_sdxl_batch_window_comes_from_the_profile_and_overrides_reach_the_service(dev) -> None:
    editor = dev.settings.editor
    # The WP12-B1 served-HTTP value; FLUX and Qwen keep their own windows.
    assert editor.local.batch_window_milliseconds == 100
    assert editor.local_services["sdxl"].batch_window_milliseconds == 100
    assert editor_service_config_from_settings(dev).batch_window_seconds == 0.1
    overridden = resolve_runtime_settings(
        dev.settings.model_copy(
            update={
                "editor": editor.model_copy(
                    update={
                        "local": editor.local.model_copy(update={"batch_window_milliseconds": 250})
                    }
                )
            }
        ),
        ROOT,
    )
    assert editor_service_config_from_settings(overridden).batch_window_seconds == 0.25
    # The service evidence hash covers the window, so bound evidence goes stale on change.
    assert _service_config_sha256(overridden) != _service_config_sha256(dev)


def _dev_with_sdxl_window(tmp_path: Path, value: str) -> tuple[Path, Path]:
    """Copy configs/dev.yaml into a throwaway root with the SDXL anchor window replaced."""

    text = (ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8")
    # The &sdxl_editor anchor (WP12-B1); the leading newline excludes the FLUX
    # listener's six-space line with the same value.
    old = "\n    batch_window_milliseconds: 100\n"
    assert text.count(old) == 1
    root = tmp_path / "project"
    (root / "configs").mkdir(parents=True)
    profile = root / "configs" / "dev.yaml"
    profile.write_text(
        text.replace(old, f"\n    batch_window_milliseconds: {value}\n"),
        encoding="utf-8",
        newline="\n",
    )
    return root, profile


def test_sdxl_batch_window_non_default_loads_through_the_yaml_loader(tmp_path: Path) -> None:
    """QA P3-3: a valid non-default value reaches both the anchor and its alias."""

    root, profile = _dev_with_sdxl_window(tmp_path, "250")
    resolved = load_runtime_settings(profile, root)
    editor = resolved.settings.editor
    assert editor.local.batch_window_milliseconds == 250
    assert editor.local_services["sdxl"].batch_window_milliseconds == 250
    assert editor.local_services["flux2-klein"].batch_window_milliseconds == 100
    assert editor_service_config_from_settings(resolved).batch_window_seconds == 0.25


def test_sdxl_batch_window_above_the_former_ceiling_is_a_profile_value(tmp_path: Path) -> None:
    root, profile = _dev_with_sdxl_window(tmp_path, "1001")
    editor = load_runtime_settings(profile, root).settings.editor
    assert editor.local_services["sdxl"].batch_window_milliseconds == 1001


@pytest.mark.parametrize(
    ("value", "cause"),
    [
        ("-1", "batch_window_milliseconds"),
        ('"100"', "batch_window_milliseconds"),
        ("100.0", "batch_window_milliseconds"),
        # A missing window trips the managed editor's required-settings check.
        ("null", "managed local editor requires local execution settings"),
    ],
)
def test_sdxl_batch_window_invalid_values_fail_through_the_yaml_loader(
    tmp_path: Path, value: str, cause: str
) -> None:
    """QA P3-3: out-of-range, string, float and missing windows are refused at load."""

    root, profile = _dev_with_sdxl_window(tmp_path, value)
    with pytest.raises(ConfigurationError, match="did not pass validation") as caught:
        load_runtime_settings(profile, root)
    # The chained validation error names this cause, not some unrelated setup problem.
    assert cause in str(caught.value.__cause__)


@pytest.mark.parametrize(
    ("service_id", "measured", "override"),
    [("flux2-klein", 100, 250), ("qwen-image", 500, 750)],
)
def test_weellm_batch_windows_load_through_the_yaml_loader(
    tmp_path: Path, service_id: str, measured: int, override: int
) -> None:
    """R2 WP12-B2: each WeeLLM listener window is its own profile value and reaches its service."""

    text = (ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8")
    # Six-space listener lines; the SDXL anchor window is indented by four.
    old = f"\n      batch_window_milliseconds: {measured}\n"
    assert text.count(old) == 1
    root = tmp_path / "project"
    (root / "configs").mkdir(parents=True)
    profile = root / "configs" / "dev.yaml"
    profile.write_text(
        text.replace(old, f"\n      batch_window_milliseconds: {override}\n"),
        encoding="utf-8",
        newline="\n",
    )
    windows = {}
    for label, resolved in (
        ("dev", load_runtime_settings(ROOT / "configs" / "dev.yaml", ROOT)),
        ("override", load_runtime_settings(profile, root)),
    ):
        editor = resolved.settings.editor
        scoped = resolve_runtime_settings(
            resolved.settings.model_copy(
                update={
                    "editor": editor.model_copy(update={"local": editor.local_services[service_id]})
                }
            ),
            resolved.project_paths.root,
        )
        windows[label] = (
            editor.local_services[service_id].batch_window_milliseconds,
            editor_service_config_from_settings(scoped).batch_window_seconds,
            editor.local.batch_window_milliseconds,
        )
    # The SDXL anchor keeps its own value in both profiles.
    assert windows == {
        "dev": (measured, measured / 1_000, 100),
        "override": (override, override / 1_000, 100),
    }


def test_host_cpu_discards_inconsistent_counter_pairs() -> None:
    assert _cpu_percent((100, 1_000), (150, 1_200)) == 75.0
    assert _cpu_percent((100, 1_000), (300, 1_200)) == 0.0
    assert _cpu_percent((100, 1_000), (80, 1_200)) is None  # idle moved backwards
    assert _cpu_percent((100, 1_000), (400, 1_200)) is None  # idle ahead of total
    assert _cpu_percent((100, 1_000), (100, 1_000)) is None  # no elapsed time


def test_a_timed_out_port_probe_fails_closed(monkeypatch) -> None:
    """QA P2-1 (m2): only an active refusal counts as free; a timeout is "in use"."""

    import image_correction.images_edit_qualification as driver

    probes: list[tuple[int, float]] = []

    def timed_out(port: int, timeout_seconds: float, *, host: str = "127.0.0.1") -> str:
        probes.append((port, timeout_seconds))
        return "TimeoutError"

    monkeypatch.setattr(driver, "_probe_port", timed_out)
    assert port_is_free(8100, 2.0) is False
    released, attempts, last = wait_for_port_release(8100, 0.3, 0.1)
    assert (released, last) == (False, "TimeoutError")
    assert attempts >= 2
    assert probes[0] == (8100, 2.0)


def test_port_release_is_polled_until_refused_and_fails_closed_on_deadline() -> None:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]
    try:
        # A listener that never goes away is reported as still accepting at the deadline.
        released, attempts, last = wait_for_port_release(port, 0.6, 0.1)
        assert (released, last) == (False, "accepted")
        assert 2 <= attempts <= 7
        # A listener that closes during the wait is released on a later attempt.
        closer = threading.Timer(0.3, listener.close)
        closer.start()
        try:
            released, attempts, last = wait_for_port_release(port, 10.0, 0.1)
        finally:
            closer.cancel()
        assert (released, last) == (True, "refused")
        assert attempts >= 2
    finally:
        listener.close()


def test_runtime_identity_binds_the_pinned_diffusers(dev) -> None:
    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = sdxl_capabilities()
    assert capabilities.runtime_revision == DIFFUSERS_RUNTIME_LABEL
    verify_runtime_identity(binding, capabilities)
    other = capabilities.model_copy(update={"runtime_revision": "diffusers-0.0.0-000000000000"})
    with pytest.raises(ImagesEditQualificationError, match="served runtime"):
        verify_runtime_identity(binding, other)
    with pytest.raises(ImagesEditQualificationError, match="binding runtime"):
        verify_runtime_identity(
            binding.model_copy(update={"runtime_revision": "diffusers:abc"}), capabilities
        )


def test_runtime_identity_binds_the_pinned_weellm(dev, monkeypatch) -> None:
    import image_correction.images_edit_qualification as driver

    installed: list[str] = []
    monkeypatch.setattr(driver, "_verify_installed_weellm", lambda: installed.append("weellm"))
    monkeypatch.setattr(
        driver, "_verify_installed_diffusers", lambda: installed.append("diffusers")
    )
    binding, _local = select_served_binding(dev.settings, FLUX_ROUTE)
    capabilities = _flux_capabilities()
    verify_runtime_identity(binding, capabilities)
    assert installed == ["weellm", "diffusers"]
    served = capabilities.model_copy(update={"runtime_revision": DIFFUSERS_RUNTIME_LABEL})
    with pytest.raises(ImagesEditQualificationError, match="served runtime revision is not") as err:
        verify_runtime_identity(binding, served)
    assert str(err.value).endswith("pinned WeeLLM")
    for label in ("weellm:" + "0" * 40, "WEELLM:" + WEELLM_REVISION, "diffusers:abc"):
        message = "binding runtime revision is not the pinned WeeLLM"
        with pytest.raises(ImagesEditQualificationError, match=message):
            verify_runtime_identity(
                binding.model_copy(update={"runtime_revision": label}), capabilities
            )
    assert installed == ["weellm", "diffusers"]


def test_installed_weellm_must_be_the_pinned_build(monkeypatch) -> None:
    import image_correction.images_edit_qualification as driver

    def missing(name: str) -> Any:
        raise driver.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(driver.importlib.metadata, "distribution", missing)
    with pytest.raises(ImagesEditQualificationError, match="installed WeeLLM"):
        driver._verify_installed_weellm()
    with pytest.raises(ImagesEditQualificationError, match="installed Diffusers"):
        driver._verify_installed_diffusers()

    class _Distribution:
        def __init__(self, version: str) -> None:
            self.version = version

        def read_text(self, name: str) -> str | None:
            return None

    for version in ("0.2.0", driver._EXPECTED_WEELLM_VERSION):
        monkeypatch.setattr(
            driver.importlib.metadata, "distribution", lambda name, v=version: _Distribution(v)
        )
        with pytest.raises(ImagesEditQualificationError, match="installed WeeLLM"):
            driver._verify_installed_weellm()


def test_served_process_must_belong_to_the_owned_job() -> None:
    require_owned_server({}, (), required=False)
    require_owned_server({"server_pid": 42}, (7, 42), required=True)
    for info, owned, required, message in (
        ({}, (42,), True, "does not name"),
        ({"server_pid": 43}, (42,), True, "not the owned server"),
        ({"server_pid": 43}, (42,), False, "not the owned server"),
        ({"server_pid": "42"}, (42,), True, "not the owned server"),
        ({"server_pid": True}, (1,), True, "not the owned server"),
    ):
        with pytest.raises(ImagesEditQualificationError, match=message):
            require_owned_server(info, owned, required=required)


def test_evidence_requires_every_case_and_bound_extension(dev) -> None:
    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = sdxl_capabilities()
    together = RoundObservation(0, 2, (2,), True, 2, (3.0,), 3.0, (1.0, 1.0), (1.0,))
    names = (
        "wrong_model",
        "empty_mask",
        "mask_geometry",
        "size_mismatch",
        "reference_overflow",
        "full",
        "partial",
    )
    complete = ExerciseResult(
        cases=[{"case": name} for name in names],
        rounds=[together],
        extension_fields_tested={"seed"},
    )

    def build(exercise: Any, *, target: Any = binding, served: Any = capabilities) -> Any:
        return build_capability_evidence(
            target, served, exercise, report_sha256="b" * 64, listener_budget=None
        )

    evidence = build(complete)
    assert evidence.extension_fields_tested == frozenset({"seed"})
    for name in names:
        without = [case for case in complete.cases if case["case"] != name]
        with pytest.raises(ImagesEditQualificationError, match="missing a required case"):
            build(dataclasses.replace(complete, cases=without))
    no_seed = dataclasses.replace(complete, extension_fields_tested=set())
    alone = dataclasses.replace(
        complete, rounds=[dataclasses.replace(together, concurrently_admitted=1)]
    )
    referenced = dataclasses.replace(complete, observed_reference_images=1)
    for exercise, message in (
        (no_seed, "extension field"),
        (alone, "below the binding"),
        (referenced, "reference count differs"),
    ):
        with pytest.raises(ImagesEditQualificationError, match=message):
            build(exercise)
    wrong_model = capabilities.model_copy(update={"model_id": "another-model"})
    with pytest.raises(ImagesEditQualificationError, match="model identity"):
        build(complete, served=wrong_model)
    with pytest.raises(ImagesEditQualificationError, match="mask transport differs"):
        build(complete, target=binding.model_copy(update={"mask_encoding": "none"}))
    with pytest.raises(ImagesEditQualificationError, match="fewer references"):
        build(complete, target=binding.model_copy(update={"max_reference_images": 2}))


def _tmp_project(
    dev: Any, tmp_path: Path, *, source: bytes | None = None, settings: Any = None
) -> tuple[Any, str]:
    """A throwaway project root with the dev profile and a source under ``runs/``."""

    root = tmp_path / "project"
    (root / "runs").mkdir(parents=True)
    (root / "configs").mkdir()
    (root / "configs" / "dev.yaml").write_bytes((ROOT / "configs" / "dev.yaml").read_bytes())
    # R2 P4a (D3): the served report records each listener's package identity.
    copy_gguf_package_manifests(root)
    data = _source() if source is None else source
    (root / "runs" / "source.png").write_bytes(data)
    resolved = dataclasses.replace(
        dev, project_paths=ProjectPaths(root), settings=settings or dev.settings
    )
    return resolved, hashlib.sha256(data).hexdigest()


def _qwen_source(side: int = 256) -> bytes:
    """A source inside the Qwen-Image listener envelope (minimum side 256, multiple 32)."""

    image = Image.new("RGB", (side, side), OUTSIDE)
    image.paste(INSIDE, partial_box(side, side, fixture_plan=TEST_FIXTURE_PLAN))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _qwen_with_references(dev: Any, references: int, **listener: Any) -> Any:
    """Dev settings whose Qwen-Image listener and route serve ``references`` references."""

    editor = dev.settings.editor
    local = editor.local_services["qwen-image"].model_copy(
        update={
            "reference_evaluation_enabled": True,
            "reference_hard_limit": references,
            "reference_soft_limit": references,
            "max_total_reference_pixels": 4_096,
            **listener,
        }
    )
    routes = {**editor.openai_images_routes, QWEN_ROUTE: _qwen_binding(dev, references)}
    services = {**editor.local_services, "qwen-image": local}
    return dev.settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={"local_services": services, "openai_images_routes": routes}
            )
        }
    )


def _qwen_instruction_only(dev: Any) -> Any:
    """Dev settings with the Qwen-Image references off (R2 P4a enabled three)."""

    editor = dev.settings.editor
    local = editor.local_services["qwen-image"].model_copy(
        update={
            "reference_evaluation_enabled": False,
            "reference_hard_limit": 0,
            "reference_soft_limit": 0,
            "max_total_reference_pixels": 1,
        }
    )
    route = editor.services["qwen-image"].model_copy(update={"reference_evaluation_enabled": False})
    return dev.settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={
                    "local_services": {**editor.local_services, "qwen-image": local},
                    "services": {**editor.services, "qwen-image": route},
                    "openai_images_routes": {
                        **editor.openai_images_routes,
                        QWEN_ROUTE: _qwen_binding(dev, 0),
                    },
                }
            )
        }
    )


def _write_references(resolved: Any, images: tuple[bytes, ...]) -> list[tuple[Path, str]]:
    inputs = []
    for index, data in enumerate(images):
        name = Path("runs") / f"reference-{index}.png"
        (resolved.project_paths.root / name).write_bytes(data)
        inputs.append((name, hashlib.sha256(data).hexdigest()))
    return inputs


def test_plan_binds_ordered_references_for_a_maskless_route(dev, tmp_path: Path) -> None:
    resolved, sha256 = _tmp_project(
        dev, tmp_path, source=_qwen_source(), settings=_qwen_with_references(dev, 2)
    )
    references = _write_references(resolved, REFERENCES)
    plan = plan_images_edit_qualification(
        resolved,
        **_plan_inputs(sha256, route_id=QWEN_ROUTE, strength=None, references=references),
    )
    assert plan.probe.references == REFERENCES
    assert plan.probe.served_reference_limit == 2 and plan.probe.mask_encoding == "none"
    assert plan.probe.strength is None and plan.service_id == "qwen-image-editor"
    assert [item.sha256 for item in plan.references] == [digest for _path, digest in references]
    assert [(item.width, item.height) for item in plan.references] == [(32, 32), (32, 32)]
    root = resolved.project_paths.root
    assert [item.path.relative_to(root).as_posix() for item in plan.references] == [
        "runs/reference-0.png",
        "runs/reference-1.png",
    ]


def test_the_dev_qwen_route_plans_exactly_its_two_references(dev, tmp_path: Path) -> None:
    """R2 P4b (user decision 114): the dev profile serves N = 2 (N = 3 exceeded the VRAM budget)."""

    resolved, sha256 = _tmp_project(dev, tmp_path, source=_qwen_source())
    three = (*REFERENCES, _reference_png((120, 30, 90)))
    references = _write_references(resolved, three)
    plan = plan_images_edit_qualification(
        resolved,
        **_plan_inputs(sha256, route_id=QWEN_ROUTE, strength=None, references=references[:2]),
    )
    assert plan.probe.served_reference_limit == 2 and plan.probe.references == REFERENCES
    # Qwen forbids a client-side reference cap: each reference is sent at its size.
    assert plan.binding.reference_max_pixels is None
    with pytest.raises(ImagesEditQualificationError, match="max_reference_images"):
        plan_images_edit_qualification(
            resolved,
            **_plan_inputs(sha256, route_id=QWEN_ROUTE, strength=None, references=references[:1]),
        )
    with pytest.raises(ImagesEditQualificationError, match="max_reference_images"):
        plan_images_edit_qualification(
            resolved,
            **_plan_inputs(sha256, route_id=QWEN_ROUTE, strength=None, references=references),
        )


def test_plan_refuses_references_the_route_cannot_carry(dev, tmp_path: Path) -> None:
    settings = _qwen_with_references(dev, 2)
    resolved, sha256 = _tmp_project(dev, tmp_path, source=_qwen_source(), settings=settings)
    good = _write_references(resolved, REFERENCES)
    jpeg = io.BytesIO()
    Image.new("RGB", (32, 32)).save(jpeg, format="JPEG")
    (resolved.project_paths.root / "runs" / "reference.jpg").write_bytes(jpeg.getvalue())
    jpeg_input = (Path("runs/reference.jpg"), hashlib.sha256(jpeg.getvalue()).hexdigest())

    def plan(target: Any, references: list[tuple[Path, str]], **changes: Any) -> Any:
        values = {"route_id": QWEN_ROUTE, "strength": None, "references": references}
        return plan_images_edit_qualification(target, **_plan_inputs(sha256, **values | changes))

    for references, message in (
        (good[:1], "reference count must equal"),
        ([good[0], (good[1][0], "0" * 64)], "reference image is invalid or its hash differs"),
        ([good[0], (good[1][0], "abc")], "reference image SHA-256 is invalid"),
        ([good[0], jpeg_input], "must be a PNG"),
    ):
        with pytest.raises(ImagesEditQualificationError, match=message):
            plan(resolved, references)
    with pytest.raises(ImagesEditQualificationError, match="does not accept strength"):
        plan(resolved, good, strength=0.6)
    tight = dataclasses.replace(
        resolved, settings=_qwen_with_references(dev, 2, max_total_reference_pixels=2_047)
    )
    with pytest.raises(ImagesEditQualificationError, match="reference pixels"):
        plan(tight, good)
    editor = settings.editor
    small = editor.openai_images_routes[QWEN_ROUTE].model_copy(
        update={"max_total_input_bytes": len(_qwen_source()) + len(REFERENCES[0])}
    )
    routes = {**editor.openai_images_routes, QWEN_ROUTE: small}
    narrow = dataclasses.replace(
        resolved,
        settings=settings.model_copy(
            update={"editor": editor.model_copy(update={"openai_images_routes": routes})}
        ),
    )
    with pytest.raises(ImagesEditQualificationError, match="exceed the binding's bytes"):
        plan(narrow, good)


def _plan_inputs(sha256: str, **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "route_id": ROUTE,
        "source_path": Path("runs/source.png"),
        "source_sha256": sha256,
        "output_directory": Path("runs/out"),
        "prompt": "Paint the mug cobalt blue.",
        "seed": 11,
        "strength": 0.6,
        "concurrent_rounds": 1,
        "poll_milliseconds": 50,
    }
    values.update(changes)
    return values


def test_plan_derives_every_bound_from_the_profile(dev, tmp_path: Path) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path)
    plan = plan_images_edit_qualification(resolved, **_plan_inputs(sha256))
    binding, local = select_served_binding(dev.settings, ROUTE)
    assert (plan.port, plan.service_id) == (local.service.port, local.service.service_id)
    assert plan.service_base_url == local.base_url
    assert plan.readiness_timeout_seconds == local.worker_startup_timeout_seconds
    assert plan.teardown_timeout_seconds == (
        local.service.graceful_shutdown_seconds
        + local.worker_shutdown_seconds
        + local.worker_kill_seconds
    )
    assert plan.gpu_ids == tuple(local.gpu_ids)
    probe = plan.probe
    assert (probe.width, probe.height, probe.rounds, probe.poll_seconds) == (WIDTH, HEIGHT, 1, 0.05)
    assert probe.concurrency == binding.max_concurrent_requests
    assert probe.request_timeout_seconds == binding.request_timeout_seconds
    assert probe.strength == 0.6 and probe.model == binding.model
    assert not (resolved.project_paths.root / "runs" / "out").exists()


def test_plan_round_budget_is_selected_by_the_profile(dev, tmp_path: Path) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path)
    fixture = TEST_FIXTURE_PLAN.model_validate(
        {**TEST_FIXTURE_PLAN.model_dump(mode="json"), "max_concurrent_rounds": 10}
    )
    criteria = TEST_QUALIFICATION.model_copy(update={"fixture_plan": fixture})
    resolved = dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"qualification": criteria})
    )
    plan = plan_images_edit_qualification(resolved, **_plan_inputs(sha256, concurrent_rounds=10))
    assert plan.probe.rounds == 10
    assert plan.qualification.fixture_plan.max_concurrent_rounds == 10
    with pytest.raises(ImagesEditQualificationError, match="round count"):
        plan_images_edit_qualification(resolved, **_plan_inputs(sha256, concurrent_rounds=11))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"concurrent_rounds": 0}, "round count"),
        ({"concurrent_rounds": 9}, "round count"),
        ({"poll_milliseconds": 0}, "poll interval"),
        ({"seed": -1}, "seed"),
        ({"strength": None}, "strength"),
        ({"strength": 1.5}, "strength"),
        ({"strength": float("nan")}, "strength"),
        ({"prompt": "   "}, "prompt is required"),
        ({"prompt": "a\x00b"}, "prompt is required"),
        ({"prompt": "x" * 20_000}, "prompt exceeds"),
        ({"source_sha256": "abc"}, "SHA-256 is invalid"),
        ({"source_sha256": "0" * 64}, "hash differs"),
        ({"source_path": Path("configs/dev.yaml")}, "outside runs"),
        ({"output_directory": Path("runs")}, "must be new"),
        ({"output_directory": Path("runs/missing/out")}, "must be new"),
    ],
)
def test_plan_refuses_invalid_inputs_before_anything_starts(
    dev, tmp_path: Path, changes: dict[str, Any], message: str
) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path)
    with pytest.raises(ImagesEditQualificationError, match=message):
        plan_images_edit_qualification(resolved, **_plan_inputs(sha256, **changes))


def test_plan_refuses_the_profile_default_strength(dev, tmp_path: Path) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path)
    _binding, local = select_served_binding(dev.settings, ROUTE)
    with pytest.raises(ImagesEditQualificationError, match="differs from the profile default"):
        plan_images_edit_qualification(resolved, **_plan_inputs(sha256, strength=local.strength))


def test_the_native_flux_route_keeps_demanding_a_non_default_strength(dev, tmp_path: Path) -> None:
    """D7 regression: only the global projection drops the strength the listener serves."""

    settings = _flux_with_references(dev, 2, 256, max_total_reference_pixels=512)
    local = settings.editor.local_services["flux2-klein"]
    assert "strength" in local.images_edit.extension_fields
    resolved, sha256 = _tmp_project(dev, tmp_path, settings=settings)
    pair = _write_references(
        resolved, (_reference_png((10, 200, 30), (16, 16)), _reference_png((30, 10, 200), (16, 16)))
    )
    for strength in (None, local.strength):
        inputs = _plan_inputs(sha256, route_id=FLUX_ROUTE, strength=strength, references=pair)
        with pytest.raises(ImagesEditQualificationError, match="strength must be a float"):
            plan_images_edit_qualification(resolved, **inputs)
    inputs = _plan_inputs(sha256, route_id=FLUX_ROUTE, strength=0.37, references=pair)
    assert plan_images_edit_qualification(resolved, **inputs).probe.strength == 0.37


_BOARD = {
    "index": 0,
    "name": "test-board",
    "driver_version": "0",
    "memory_used_mib": 0,
    "memory_total_mib": 8192,
}


def _in_process_job(
    port: int,
    *,
    serve: bool,
    app: dict[str, Any] | None = None,
    owned: tuple[int, ...] = (),
    security: Any = None,
) -> type:
    """Test double for WindowsJob: "spawning" serves the real endpoint app in a thread.

    With ``serve=False`` the owned process is already dead, so the runner's failure path
    runs. ``app`` holds the served identity and ``owned`` the job's process IDs. Nothing
    outside this test process is started either way.
    """

    class _Process:
        def __init__(self, thread: threading.Thread | None) -> None:
            self._thread = thread

        def poll(self) -> int | None:
            return None if self._thread is not None and self._thread.is_alive() else 0

        def wait(self, timeout: float) -> int:
            if self._thread is not None:
                self._thread.join(timeout)
                if self._thread.is_alive():
                    raise subprocess.TimeoutExpired("in-process", timeout)
            return 0

        def close(self) -> None:
            return None

    class _Job:
        spawned: ClassVar[list[dict[str, Any]]] = []

        def __init__(self) -> None:
            self._server: uvicorn.Server | None = None
            self._managed: Any = None
            self._terminated = False

        def spawn_project_python(self, **kwargs: Any) -> _Process:
            _Job.spawned.append(kwargs)
            if not serve:
                return _Process(None)
            options = dict(app or {})
            if security is not None:
                options["authorization_value"] = security.raw_authorization()
            served, self._managed = _served_app(_record(), window=0.5, **options)
            if security is not None:
                from image_correction.service_boundary import wrap_inbound_app

                served = wrap_inbound_app(served, security, bearer=False)
            self._server = uvicorn.Server(
                uvicorn.Config(
                    served,
                    host="127.0.0.1",
                    port=port,
                    log_level="warning",
                    lifespan="off",
                    ws="none",
                    **({} if security is None else security.uvicorn_kwargs()),
                )
            )
            thread = threading.Thread(target=self._server.run, daemon=True)
            thread.start()
            return _Process(thread)

        def process_ids(self) -> tuple[int, ...]:
            # A terminated job holds no process, so the runner's tree-reaped check passes.
            return () if self._terminated else owned

        def terminate(self) -> None:
            self._terminated = True
            if self._server is not None:
                self._server.should_exit = True

        def close(self) -> None:
            if self._managed is not None:
                self._managed.close()

    return _Job


def _runner_plan(
    dev: Any,
    tmp_path: Path,
    monkeypatch,
    *,
    serve: bool,
    qwen: bool = False,
    owned: tuple[int, ...] = (),
) -> tuple[Any, Any, type]:
    import image_correction.images_edit_qualification as driver

    app: dict[str, Any] | None = None
    if qwen:
        resolved, sha256 = _tmp_project(
            dev, tmp_path, source=_qwen_source(), settings=_qwen_instruction_only(dev)
        )
        plan = plan_images_edit_qualification(
            resolved, **_plan_inputs(sha256, route_id=QWEN_ROUTE, strength=None)
        )
        app = {
            "capabilities": _qwen_without_references(),
            "images_edit": Settings("none", ("seed",)),
        }
    else:
        resolved, sha256 = _tmp_project(dev, tmp_path)
        plan = plan_images_edit_qualification(resolved, **_plan_inputs(sha256))
    port = free_port()
    url = f"http://127.0.0.1:{port}/v1"
    plan = dataclasses.replace(
        plan,
        port=port,
        service_base_url=url,
        readiness_timeout_seconds=10.0,
        teardown_timeout_seconds=8.0,
        probe=dataclasses.replace(plan.probe, base_url=url, settle_timeout_seconds=5.0),
    )
    job = _in_process_job(port, serve=serve, app=app, owned=owned)
    monkeypatch.setattr(driver, "WindowsJob", job)
    # The WeeLLM preflight and installed-build checks need real artifacts and packages.
    monkeypatch.setattr(driver, "_weellm_process_config", lambda resolved, local: None)
    monkeypatch.setattr(driver, "_verify_installed_weellm", lambda: None)
    monkeypatch.setattr(driver, "_verify_configured_snapshot", lambda paths, local: None)
    monkeypatch.setattr(driver, "_backend_config", lambda root, snapshot, local: None)
    monkeypatch.setattr(driver, "_process_config", lambda root, backend, local: None)
    monkeypatch.setattr(driver, "project_editor_environment", lambda config: {})
    monkeypatch.setattr(driver, "project_editor_python", lambda root: Path("python"))
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [dict(_BOARD)])
    return resolved, plan, job


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_publishes_a_report_and_evidence_through_an_in_process_endpoint(
    dev, tmp_path: Path, monkeypatch
) -> None:
    resolved, plan, job = _runner_plan(dev, tmp_path, monkeypatch, serve=True)
    summary = run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    assert summary["status"] == "passed"
    assert job.spawned[0]["argv"][-4:] == [
        "--config",
        str(resolved.project_paths.root / "configs" / "dev.yaml"),
        "--service-id",
        "sdxl-editor",
    ]
    root = resolved.project_paths.root
    report = json.loads((root / summary["report"]).read_text(encoding="utf-8"))
    assert report["passed"] is True and report["route_id"] == ROUTE
    assert report["teardown"]["endpoint_gone"] is True
    assert report["teardown"]["endpoint_last_probe"] == "refused"
    assert report["arrival_gaps"]["micro_batched_rounds"] == 1
    assert report["gpu"]["peak_used_mib"] == {"0": 0}
    assert report["source"]["path"] == "runs/source.png"
    evidence_path = root / summary["evidence"]
    assert hashlib.sha256(evidence_path.read_bytes()).hexdigest() == summary["evidence_sha256"]
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["report_sha256"] == summary["report_sha256"]
    assert evidence["observed_concurrent_requests"] == 2
    # Normal evidence keeps its historical key set: the test-mode provenance key is absent.
    assert "loopback_test_security_schema" not in evidence
    assert not (plan.output_directory / "images-edit-failure.json").exists()


@pytest.mark.parametrize(
    "check",
    ["admitted", "completed", "rejected", "worker_count", "model_resident", "cleanup_verified"],
)
@pytest.mark.skipif(
    sys.platform != "win32", reason="qualification runner uses Windows Job ownership"
)
def test_served_final_predicate_is_recorded(dev, tmp_path: Path, monkeypatch, check: str) -> None:
    import copy

    import image_correction.images_edit_qualification as driver

    # Select the owned-runner branch without changing the host or invoking Win32.
    # _runner_plan supplies an in-process Job double; CPU sampling is test-owned.
    monkeypatch.setattr(driver, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(driver, "_cpu_times", lambda: None)
    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=True)
    original = driver.verify_served_exercise

    def corrupt(plan, exercise, **kwargs):
        after = copy.deepcopy(exercise.service_info_after)
        if check == "model_resident":
            after[check] = True
        elif check == "cleanup_verified":
            after["lifecycle"][check] = False
        else:
            after["concurrency"][check] = 99
        return original(plan, dataclasses.replace(exercise, service_info_after=after), **kwargs)

    monkeypatch.setattr(driver, "verify_served_exercise", corrupt)
    with pytest.raises(ImagesEditQualificationError, match="Images Edit qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_bytes())
    assert failure["failed_check"] == check
    assert not (plan.output_directory / "images-edit-capability.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_a_silent_sampler_after_the_run_keeps_the_runs_own_failure(
    dev, tmp_path: Path, monkeypatch
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=True)

    def fail(*_args: Any, **_kwargs: Any) -> None:
        monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [])
        raise ImagesEditQualificationError("the run's own failure")

    monkeypatch.setattr(driver, "verify_served_exercise", fail)
    with pytest.raises(ImagesEditQualificationError, match="Images Edit qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_bytes())
    assert failure["error_reason"] == "the run's own failure"
    assert failure["failed_check"] != "resource_sampling"


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_publishes_weellm_evidence_with_the_listener_budget(
    dev, tmp_path: Path, monkeypatch
) -> None:
    """A Qwen-Image listener: the owned server process, maskless cases and the budget."""

    resolved, plan, job = _runner_plan(
        dev, tmp_path, monkeypatch, serve=True, qwen=True, owned=(os.getpid(),)
    )
    summary = run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    assert summary["status"] == "passed"
    assert job.spawned[0]["argv"][-1] == "qwen-image-editor"
    root = resolved.project_paths.root
    report = json.loads((root / summary["report"]).read_text(encoding="utf-8"))
    assert report["schema_version"] == "images_edit_served_qualification_v9"
    assert report["test"] == "managed_images_edit_endpoint"
    assert report["listener_mode"] == "micro_batch"
    # WP12-B2e QA P3-1: the compared runtime identity and the served listener URL.
    assert {key: report["runtime"][key] for key in ("python", "os", "machine")} == {
        key: served_runtime_identity()[key] for key in ("python", "os", "machine")
    }
    assert report["runtime"]["distributions"] == served_runtime_identity()["distributions"]
    assert report["service_base_url"] == plan.service_base_url
    assert report["reference_prompt"] is None and report["reference_max_pixels"] is None
    assert report["capacity_rejection_observed"] is False
    assert report["timings"]["inference_steps"] == plan.local.inference_steps
    assert set(report["gpu"]["case_peak_used_mib"]) <= {"instruction", "round0"}
    assert set(report["implementation_files"]) == set(IMPLEMENTATION_FILES)
    assert report["served"]["server_pid_checked"] is True
    assert report["mask_encoding"] == "none" and report["partial_box"] is None
    assert report["managed_listener_budget"]["backend"] == "qwen_image_2_1"
    # R2 P4a (D3): the listener's GGUF package identity is recorded.
    assert report["package_identity"]["package_id"] == plan.local.model_package_id
    assert report["package_identity"]["weight_format"] == "gguf"
    assert report["overflow_reference_count"] == 1 and report["references"] == []
    assert [case["case"] for case in report["cases"]][-1] == "instruction"
    evidence = json.loads((root / summary["evidence"]).read_text(encoding="utf-8"))
    assert evidence["managed_listener_budget"] == report["managed_listener_budget"]
    assert evidence["mask_transport"] == MaskTransport.NONE.value
    # R3-A1: Qwen evidence is v7 (it records the image tag style).
    assert evidence["evidence_revision"] == "openai_images_edit_probe_v7"
    assert evidence["concurrency_mode"] == "request_overlap"
    assert evidence["capacity_rejection_observed"] is False
    assert evidence["reference_prompt_projection"] is None


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_refuses_a_weellm_endpoint_served_by_another_process(
    dev, tmp_path: Path, monkeypatch
) -> None:
    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=True, qwen=True)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_text("utf-8"))
    assert failure["error_reason"] == "served endpoint is not the owned server"
    assert failure["completed_cases"] == []
    assert not (plan.output_directory / "images-edit-capability.json").exists()


class _FakePaths:
    """Test double for ProjectPaths: resolves any configured path to a name under runs/."""

    root = ROOT

    def resolve(self, path: Any, **kwargs: Any) -> Path:
        assert kwargs == {"approved_directories": {"runs"}, "require_exists": True}
        return ROOT / "runs" / Path(path).name


def test_weellm_process_config_runs_the_route_preflight(dev, monkeypatch) -> None:
    """FLUX and Qwen-Image build the owned child's settings from a current base report."""

    import image_correction.flux2_artifacts as flux2_artifacts
    import image_correction.flux2_smoke as flux2_smoke
    import image_correction.qwen21_qualification as qwen21_qualification

    calls: list[tuple[str, Any]] = []
    envelope = SimpleNamespace(
        per_worker_host_ram_bytes=8 * 1024**3, effective_device_vram_bytes=4 * 1024**3
    )

    def validated(route_resolved: Any, path: Path) -> Any:
        calls.append(("report", (route_resolved.settings.editor.local.backend, path.name)))
        return SimpleNamespace(resource_envelope="reported")

    def bundle(paths: Any, **kwargs: Any) -> str:
        calls.append(("bundle", sorted(kwargs)))
        return "bundle"

    def flux_backend(root: Path, verified: Any, local: Any, **budgets: Any) -> str:
        calls.append(("backend", (verified, budgets)))
        return "backend"

    def recompute(local: Any, reported: Any) -> Any:
        assert reported == "reported"
        return envelope

    monkeypatch.setattr(flux2_smoke, "validate_flux2_qualification_report", validated)
    monkeypatch.setattr(flux2_artifacts, "verify_flux2_artifact_bundle", bundle)
    monkeypatch.setattr(flux2_smoke, "_recompute_reported_resource_envelope", recompute)
    monkeypatch.setattr(flux2_smoke, "_backend_config", flux_backend)
    monkeypatch.setattr(
        flux2_smoke, "_process_config", lambda root, backend, local: ("flux", backend)
    )
    resolved = dataclasses.replace(dev, project_paths=_FakePaths())
    flux = dev.settings.editor.local_services["flux2-klein"]
    assert listener_process_config(resolved, flux) == ("flux", "backend")
    assert calls == [
        ("report", ("flux2_klein_native_mask", Path(flux.service.capability_evidence_path).name)),
        ("bundle", ["component_snapshot_path", "text_encoder_gguf_path", "transformer_gguf_path"]),
        # B3: the backend reads the configured byte budgets; no envelope-derived GB overrides.
        ("backend", ("bundle", {})),
    ]
    calls.clear()
    monkeypatch.setattr(qwen21_qualification, "validate_qwen21_qualification_report", validated)
    monkeypatch.setattr(qwen21_qualification, "_recompute_envelope", recompute)
    monkeypatch.setattr(
        qwen21_qualification, "_backend_config", lambda root, paths, local, env: "qwen-backend"
    )
    monkeypatch.setattr(
        qwen21_qualification,
        "_process_config",
        lambda root, backend, local, env: ("qwen", backend, env is envelope),
    )
    qwen = dev.settings.editor.local_services["qwen-image"]
    assert listener_process_config(resolved, qwen) == ("qwen", "qwen-backend", True)
    assert calls == [
        ("report", ("qwen_image_2_1", Path(qwen.service.capability_evidence_path).name))
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_records_a_failure_when_the_owned_server_dies(
    dev, tmp_path: Path, monkeypatch, offline_runner_ports
) -> None:
    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=False)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_text("utf-8"))
    assert failure["passed"] is False
    assert failure["error_reason"] == "the owned editor-serve exited"
    assert failure["startup_phase"] is None
    assert (failure["rounds"], failure["arrival_gaps"]) == ([], None)
    assert failure["endpoint_gone"] is True and failure["resource_returned"] is True
    assert set(failure["host_cpu"]) == {"samples", "mean_percent", "max_percent", "note"}
    assert not (plan.output_directory / "images-edit-qualification.json").exists()


@pytest.mark.parametrize(
    ("reason", "phase"),
    [
        ("owned_child_credentials_refused", "credentials"),
        ("owned_child_setup_refused", "configuration"),
        ("owned_child_setup_refused", None),
    ],
)
@pytest.mark.parametrize("keyed", [False, True])
@pytest.mark.skipif(
    sys.platform != "win32", reason="qualification runner uses Windows Job ownership"
)
def test_owned_runner_records_fixed_credential_refusal_and_safe_spawn(
    dev,
    tmp_path: Path,
    monkeypatch,
    keyed: bool,
    offline_runner_ports,
    reason: str,
    phase: str | None,
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, plan, job = _runner_plan(dev, tmp_path, monkeypatch, serve=False)
    if keyed:
        # Labelled transport-plan double; the native ACL test loads actual generated context.
        monkeypatch.setattr(driver, "_require_plan_security", lambda *_a: {"test": True})
    original = job.spawn_project_python

    def spawn(self, **kwargs):
        argv = kwargs["argv"]
        assert argv[2] == "image_correction.owned_service_diagnostics"
        assert ("--require-test-security" in argv) is keyed
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        assert (
            Path(kwargs["env"]["PYTHONPATH"]).resolve()
            == Path(driver.__file__).resolve().parents[1]
        )
        assert kwargs["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
        log_path = Path(argv[argv.index("--log") + 1])
        events = [] if phase is None else [f"startup_phase_{phase}", "child_output_redacted"]
        log_path.write_bytes(("\n".join([*events, reason]) + "\n").encode("ascii"))
        return original(self, **kwargs)

    monkeypatch.setattr(job, "spawn_project_python", spawn)
    with pytest.raises(ImagesEditQualificationError, match="^" + reason + "$"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads(
        (plan.output_directory / "images-edit-failure.json").read_text(encoding="utf-8")
    )
    assert failure["error_reason"] == reason
    assert failure["startup_phase"] == phase
    assert failure["process_reaped"] and failure["endpoint_gone"]


@pytest.mark.parametrize(
    ("prefix", "phase"),
    [
        (b"startup_phase_identity\n", "identity"),
        (b"startup_phase_bind\n", "bind"),
        (b"startup_phase_model_load\n", "model_load"),
        (b"startup_phase_credentials\n", None),
        (b"startup_phase_private-message\n", None),
        (b"prefix startup_phase_configuration\n", None),
        (b"startup_phase_configuration\ndescendant_startup_configuration_refused\n", None),
    ],
)
def test_owned_phase_comes_only_from_a_paired_fixed_event(tmp_path, prefix, phase) -> None:
    from image_correction.owned_service_diagnostics import startup_refusal

    path = tmp_path / "editor-serve.log"
    path.write_bytes(prefix + b"owned_child_setup_refused")
    assert startup_refusal(path) is None
    with path.open("ab") as stream:
        stream.write(b"\n")
    assert startup_refusal(path) == ("owned_child_setup_refused", phase)


def test_stale_flux_binding_reports_configuration_phase(dev, monkeypatch) -> None:
    from contextlib import nullcontext

    from image_correction import config, managed_service_server, resources
    from image_correction.owned_service_events import event_sink
    from image_correction.private_flux_evaluation import FluxRouteError

    local = dev.settings.editor.local_services["flux2-klein"]
    monkeypatch.setattr(config, "resolve_runtime_settings", lambda *_: dev)
    monkeypatch.setattr(resources, "initialize_owned_torch_precision", lambda *_: None)
    monkeypatch.setattr(managed_service_server, "_inbound_security", lambda *_: None)
    monkeypatch.setattr(managed_service_server, "_validate_host_set", lambda *_: None)
    monkeypatch.setattr(
        managed_service_server, "managed_runtime_environment", lambda *_: nullcontext()
    )

    def refuse(*_args):
        raise FluxRouteError("private report path")

    monkeypatch.setattr(managed_service_server, "flux_service_from_settings", refuse)
    events = []
    with (
        event_sink(events.append),
        pytest.raises(
            managed_service_server.ManagedServiceServerError, match="FLUX route evidence is invalid"
        ),
    ):
        managed_service_server.serve_editor_service(
            dev,
            service_id=local.service.service_id,
            run_server=lambda *_a, **_kw: pytest.fail("stale evidence admitted a listener"),
        )
    assert events == ["startup_phase_configuration", "owned_child_setup_refused"]


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_refuses_to_publish_while_the_endpoint_still_accepts(
    dev, tmp_path: Path, monkeypatch
) -> None:
    """QA P2-2 (m5): a passing exercise with a listener that never goes away fails closed."""

    import image_correction.images_edit_qualification as driver

    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=True)
    monkeypatch.setattr(
        driver,
        "wait_for_port_release",
        lambda port, timeout, poll, **kwargs: (False, 3, "accepted"),
    )
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_text("utf-8"))
    assert failure["error_type"] == "teardown" and failure["error_reason"] is None
    assert failure["endpoint_gone"] is False
    assert (failure["endpoint_probe_attempts"], failure["endpoint_last_probe"]) == (3, "accepted")
    assert failure["process_reaped"] is True and failure["resource_returned"] is True
    # The exercise itself completed; its measurements are kept in the failure record.
    assert "partial" in failure["completed_cases"]
    assert failure["arrival_gaps"]["micro_batched_rounds"] == 1
    # QA P3-2: every case with its measurements and timings, and each round, are kept.
    partial = next(case for case in failure["cases"] if case["case"] == "partial")
    assert partial["candidate_check_passed"] is True and partial["outside_mae"] == 0.0
    assert [item["size"] for item in partial["batches"]] == [1]
    assert len(failure["rounds"]) == 1 and failure["rounds"][0]["micro_batched"] is True
    assert failure["schema_version"] == "images_edit_served_qualification_v9"
    assert failure["timings"]["inference_steps"] == plan.local.inference_steps
    assert failure["reference_prompt"] is None
    assert not (plan.output_directory / "images-edit-qualification.json").exists()
    assert not (plan.output_directory / "images-edit-capability.json").exists()


def test_sampler_tracks_peaks_and_summarizes_cpu(monkeypatch) -> None:
    import image_correction.images_edit_qualification as driver

    readings = iter([[dict(_BOARD, memory_used_mib=100)], [dict(_BOARD, memory_used_mib=40)]])
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: next(readings))
    monkeypatch.setattr(driver, "_process_tree_rss_bytes", lambda ids: 1234)
    sampler = driver._Sampler((0,), lambda: (1,), 0.05, stop_timeout_seconds=0.7)
    sampler.sample_once()
    sampler.sample_once()
    assert sampler.gpu_peak_mib == {0: 100} and sampler.rss_peak_bytes == 1234
    assert sampler.samples == 2
    summary = sampler.cpu_summary()
    assert summary["samples"] == len(sampler.cpu_percent)
    assert driver._gpu_returned(
        [_BOARD],
        [dict(_BOARD, memory_used_mib=0)],
        qualification=TEST_QUALIFICATION,
    )
    assert not driver._gpu_returned(
        [_BOARD],
        [dict(_BOARD, name="other")],
        qualification=TEST_QUALIFICATION,
    )
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [])
    with pytest.raises(ImagesEditQualificationError, match="GPU sample"):
        driver._gpu_boards((0,))


def test_implementation_hash_covers_the_served_path() -> None:
    files = implementation_files_sha256()
    assert "editor_service.py" in files and "images_edit_endpoint.py" in files
    assert "images_edit_qualification.py" in files
    # R2 WP12-B2b: the reference downscale and both reference-prompt projections.
    for name in (
        "reference_downscale.py",
        "deterministic_composite.py",
        "flux_reference_prompt.py",
        "edit_compiler.py",
    ):
        assert name in files
    assert len(IMPLEMENTATION_FILES) == len(set(IMPLEMENTATION_FILES))
    assert len(implementation_sha256()) == 64
    subset = implementation_sha256(IMPLEMENTATION_FILES[:-1])
    assert subset != implementation_sha256()


def test_cli_requires_one_digest_per_reference(capsys) -> None:
    code = main(
        [
            "--project-root",
            str(ROOT),
            "--config",
            "configs/dev.yaml",
            "--route-id",
            ROUTE,
            "--source",
            "runs/source.png",
            "--source-sha256",
            "0" * 64,
            "--reference",
            "runs/reference-0.png",
            "--output-dir",
            "runs/wp12b2-cpu-test-never-created",
            "--prompt",
            "Paint the mug cobalt blue.",
            "--seed",
            "1",
            "--concurrent-rounds",
            "1",
            "--poll-milliseconds",
            "200",
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "every reference needs exactly one SHA-256",
    }
    assert not (ROOT / "runs" / "wp12b2-cpu-test-never-created").exists()


def test_cli_reports_a_refused_plan_without_starting_anything(capsys, tmp_path: Path) -> None:
    code = main(
        [
            "--project-root",
            str(ROOT),
            "--config",
            "configs/dev.yaml",
            "--route-id",
            ROUTE,
            "--source",
            "runs/does-not-exist/source.png",
            "--source-sha256",
            "0" * 64,
            "--output-dir",
            "runs/wp12b1-cpu-test-never-created",
            "--prompt",
            "Paint the mug cobalt blue.",
            "--seed",
            "1",
            "--strength",
            "0.5",
            "--concurrent-rounds",
            "0",
            "--poll-milliseconds",
            "200",
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "concurrent round count is outside its bound",
    }
    assert not (ROOT / "runs" / "wp12b1-cpu-test-never-created").exists()


def _flux_with_references(
    dev: Any,
    references: int,
    cap: int | None,
    *,
    ceiling: int | None = 4_194_304,
    size_policy: str = "one_size",
    **listener: Any,
) -> Any:
    """Dev settings whose FLUX.2 Klein route sends ``references`` under ``cap`` pixels.

    ``ceiling`` is the binding's raw decode ceiling (decision 63); it is set exactly
    when the cap is.
    """

    editor = dev.settings.editor
    local = editor.local_services["flux2-klein"].model_copy(
        update={
            "reference_evaluation_enabled": True,
            "reference_hard_limit": references,
            "reference_soft_limit": references,
            "max_total_reference_pixels": 1_000_000,
            "reference_size_policy": (
                size_policy if listener.get("max_pixels_per_reference") else None
            ),
            **listener,
        }
    )
    binding = editor.openai_images_routes[FLUX_ROUTE].model_copy(
        update={
            "max_reference_images": references,
            "prompt_projection": "flux_reference_compact_v2",
            "reference_max_pixels": cap,
            "max_raw_reference_pixels": None if cap is None else ceiling,
            "reference_size_policy": None if cap is None else size_policy,
        }
    )
    routes = {**editor.openai_images_routes, FLUX_ROUTE: binding}
    services = {**editor.local_services, "flux2-klein": local}
    return dev.settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={"local_services": services, "openai_images_routes": routes}
            )
        }
    )


def test_plan_sends_references_under_the_binding_cap(dev, tmp_path: Path) -> None:
    """Decision 55: the served driver sends each reference as the correction route does."""

    large = _reference_png((10, 200, 30), (32, 32))
    small = _reference_png((30, 10, 200), (16, 16))
    # The listener's reference-pixel budget fits the sent sizes, not the originals.
    settings = _flux_with_references(dev, 2, 256, max_total_reference_pixels=512)
    resolved, sha256 = _tmp_project(dev, tmp_path, settings=settings)
    references = _write_references(resolved, (large, small))
    strength = 0.37
    assert settings.editor.local_services["flux2-klein"].strength != strength
    inputs = _plan_inputs(sha256, route_id=FLUX_ROUTE, strength=strength, references=references)
    plan = plan_images_edit_qualification(resolved, **inputs)
    first, second = plan.references
    assert (first.width, first.height, first.sent_width, first.sent_height) == (32, 32, 16, 16)
    assert first.sent_sha256 != first.sha256
    assert first.sent_sha256 == hashlib.sha256(plan.probe.references[0]).hexdigest()
    assert first.sent_byte_count == len(plan.probe.references[0])
    with Image.open(io.BytesIO(plan.probe.references[0])) as sent:
        assert (sent.format, sent.size) == ("PNG", (16, 16))
    # A reference that already fits is sent unchanged, never upscaled.
    assert plan.probe.references[1] == small
    assert (second.sent_sha256, second.sent_byte_count) == (second.sha256, second.byte_count)
    assert plan.probe.reference_prompt_projection == "flux_reference_compact_v2"
    # Non-default cap: under 1,024 pixels the references would be sent as reviewed, but
    # at two sizes, which the pinned pipeline would crop: refused (WP12-B2d, fail closed).
    wide = dataclasses.replace(resolved, settings=_flux_with_references(dev, 2, 1024))
    with pytest.raises(ImagesEditQualificationError, match="reference_geometry_mismatch"):
        plan_images_edit_qualification(wide, **inputs)
    # Decision 447: under per_reference the same two sizes are sent as they are.
    mixed = dataclasses.replace(
        resolved, settings=_flux_with_references(dev, 2, 1024, size_policy="per_reference")
    )
    mixed_plan = plan_images_edit_qualification(mixed, **inputs)
    assert [(item.sent_width, item.sent_height) for item in mixed_plan.references] == [
        (32, 32),
        (16, 16),
    ]
    # No cap: the originals are sent, and the listener budget then refuses them.
    uncapped = dataclasses.replace(
        resolved, settings=_flux_with_references(dev, 2, None, max_total_reference_pixels=512)
    )
    with pytest.raises(ImagesEditQualificationError, match="reference pixels"):
        plan_images_edit_qualification(uncapped, **inputs)
    # Decision 63: a reference between the cap and the raw ceiling is downscaled (above);
    # one above the non-default ceiling is refused, as correction refuses it at preflight.
    tight = dataclasses.replace(resolved, settings=_flux_with_references(dev, 2, 256, ceiling=512))
    with pytest.raises(ImagesEditQualificationError, match="raw ceiling"):
        plan_images_edit_qualification(tight, **inputs)
    # A reference whose short side would round to zero is refused, not skipped.
    strip = _write_references(resolved, (_reference_png((1, 2, 3), (64, 16)), small))
    with pytest.raises(ImagesEditQualificationError, match="cannot be brought under the cap"):
        plan_images_edit_qualification(
            resolved,
            **_plan_inputs(sha256, route_id=FLUX_ROUTE, strength=strength, references=strip),
        )
    # References of one size are sent unchanged under the non-default 1,024-pixel cap.
    twins = _write_references(resolved, (large, _reference_png((30, 10, 200), (32, 32))))
    matched = _plan_inputs(sha256, route_id=FLUX_ROUTE, strength=strength, references=twins)
    sent = plan_images_edit_qualification(wide, **matched).probe.references
    assert [Image.open(io.BytesIO(item)).size for item in sent] == [(32, 32), (32, 32)]
    assert sent[0] == large


@pytest.mark.parametrize(
    ("size", "sent"),
    [
        # WP12-B2e (Codex medium): under the cap but not a multiple of 16.
        ((1_000, 1_000), (992, 992)),
        # Over the 1 MP cap and not a multiple (the C01/C13 fixture reference size).
        ((1_254, 1_254), (1_024, 1_024)),
        # Already a multiple and under the cap: sent as reviewed.
        ((1_024, 992), (1_024, 992)),
    ],
)
def test_served_driver_sends_each_reference_at_the_size_multiple(
    dev, size: tuple[int, int], sent: tuple[int, int]
) -> None:
    """The served driver applies correction's decision-55 transform (WP12-B2e)."""

    from image_correction import images_edit_qualification as module

    settings = _flux_with_references(dev, 2, FLUX_REFERENCE_MAX_PIXELS)
    binding = settings.editor.openai_images_routes[FLUX_ROUTE]
    assert binding.source_size_multiple == 16
    original = _reference_png((10, 200, 30), size)
    data, width, height = module._sent_reference(binding, original, *size)
    assert (width, height) == sent
    with Image.open(io.BytesIO(data)) as decoded:
        assert decoded.size == sent
    assert (data == original) is (sent == size)
    # Non-default multiple: it is rounded to 64 only when the configured tolerance
    # admits the resulting ratio; this non-square fitting reference is refused.
    coarse = binding.model_copy(update={"source_size_multiple": 64})
    if size == (1_024, 992):
        with pytest.raises(ImagesEditQualificationError, match="under the cap"):
            module._sent_reference(coarse, original, *size)
        relaxed = coarse.model_copy(update={"reference_max_aspect_error": 0.04})
        assert module._sent_reference(relaxed, original, *size)[1:] == (1_024, 960)
    else:
        _data, *coarse_size = module._sent_reference(coarse, original, *size)
        assert all(
            side % 64 == 0 and side <= limit for side, limit in zip(coarse_size, sent, strict=True)
        )


def test_plan_probes_a_capped_listener_s_three_reference_refusals(dev, tmp_path: Path) -> None:
    """WP12-B2d and B2e: a capped FLUX listener is exercised with its 422 refusals."""

    same = _reference_png((10, 200, 30), (16, 16))
    settings = _flux_with_references(dev, 2, 512, max_pixels_per_reference=512)
    local = settings.editor.local_services["flux2-klein"]
    multiple = local.source_size_multiple
    resolved, sha256 = _tmp_project(dev, tmp_path, settings=settings)
    references = _write_references(resolved, (same, same))
    inputs = _plan_inputs(sha256, route_id=FLUX_ROUTE, strength=0.37, references=references)
    probe = plan_images_edit_qualification(resolved, **inputs).probe
    assert (probe.listener_reference_cap, probe.listener_size_multiple) == (512, multiple)
    side = reference_cap_probe_side(512, multiple)
    assert side % multiple == 0 and side * side > 512 >= (side - multiple) ** 2
    odd = multiple - 1
    # The non-multiple probe fits even the smallest valid cap (the multiple squared), so
    # the listener's cap check, which runs first, never answers it.
    assert odd % multiple and odd * odd <= multiple * multiple == 256
    assert reference_refusal_probes(probe) == (
        ("reference_too_large", ((side, side),)),
        ("reference_size_not_multiple", ((odd, odd),)),
        ("reference_geometry_mismatch", ((multiple, multiple), (multiple, 2 * multiple))),
    )
    # Decision 447: a per_reference listener accepts mixed sizes, so it has no mismatch probe
    # and needs neither two references nor room for one.
    assert reference_refusal_probes(
        dataclasses.replace(probe, listener_reference_size_policy="per_reference")
    ) == (
        ("reference_too_large", ((side, side),)),
        ("reference_size_not_multiple", ((odd, odd),)),
    )
    relaxed = _flux_with_references(
        dev, 1, 256, max_pixels_per_reference=256, size_policy="per_reference"
    )
    one_reference = _write_references(resolved, (same,))
    relaxed_probe = plan_images_edit_qualification(
        dataclasses.replace(resolved, settings=relaxed),
        **_plan_inputs(sha256, route_id=FLUX_ROUTE, strength=0.37, references=one_reference),
    ).probe
    assert relaxed_probe.listener_reference_size_policy == "per_reference"
    assert [name for name, _ in reference_refusal_probes(relaxed_probe)] == [
        "reference_too_large",
        "reference_size_not_multiple",
    ]
    # A capped listener without a known policy is refused, never probed as one_size.
    for unknown in (None, "uniform"):
        with pytest.raises(ImagesEditQualificationError, match="no reference size policy"):
            reference_refusal_probes(
                dataclasses.replace(probe, listener_reference_size_policy=unknown)
            )
    # A size multiple of one has no non-multiple side: the probe and the plan refuse it.
    with pytest.raises(ImagesEditQualificationError, match="no non-multiple probe"):
        reference_refusal_probes(dataclasses.replace(probe, listener_size_multiple=1))
    for unusable in (1, None):
        with pytest.raises(ImagesEditQualificationError, match="no usable size multiple"):
            plan_images_edit_qualification(
                dataclasses.replace(
                    resolved,
                    settings=_flux_with_references(
                        dev, 2, 512, max_pixels_per_reference=512, source_size_multiple=unusable
                    ),
                ),
                **inputs,
            )
    # Non-default cap: the probe follows the listener's own cap.
    wider = _flux_with_references(dev, 2, 512, max_pixels_per_reference=1_024)
    probe = plan_images_edit_qualification(
        dataclasses.replace(resolved, settings=wider), **inputs
    ).probe
    assert probe.listener_reference_cap == 1_024
    # An uncapped listener is not probed.
    assert reference_refusal_probes(dataclasses.replace(probe, listener_reference_cap=None)) == ()
    # The geometry probe needs two references; a one-reference listener cannot give it.
    single = _flux_with_references(dev, 1, 512, max_pixels_per_reference=512)
    one = _write_references(resolved, (same,))
    with pytest.raises(ImagesEditQualificationError, match="exceed another listener bound"):
        plan_images_edit_qualification(
            dataclasses.replace(resolved, settings=single),
            **_plan_inputs(sha256, route_id=FLUX_ROUTE, strength=0.37, references=one),
        )
    too_small = _flux_with_references(dev, 2, 256, max_pixels_per_reference=256)
    with pytest.raises(ImagesEditQualificationError, match="geometry-mismatch probe"):
        plan_images_edit_qualification(dataclasses.replace(resolved, settings=too_small), **inputs)
    for cap, size_multiple in ((0, 16), (256, 0), (True, 16)):
        with pytest.raises(ImagesEditQualificationError, match="probe geometry is invalid"):
            reference_cap_probe_side(cap, size_multiple)


def test_plan_refuses_a_listener_mode_or_projection_it_does_not_exercise(
    dev, tmp_path: Path
) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path)
    with pytest.raises(ImagesEditQualificationError, match="concurrency mode"):
        plan_images_edit_qualification(
            resolved, **_plan_inputs(sha256), listener_mode="capacity_one"
        )
    settings = _qwen_with_references(dev, 2)
    editor = settings.editor
    clip = editor.openai_images_routes[QWEN_ROUTE].model_copy(
        update={"prompt_projection": "sdxl_clip_v1"}
    )
    projected = settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={"openai_images_routes": {**editor.openai_images_routes, QWEN_ROUTE: clip}}
            )
        }
    )
    target, qwen_sha256 = _tmp_project(
        dev, tmp_path / "qwen", source=_qwen_source(), settings=projected
    )
    references = _write_references(target, REFERENCES)
    with pytest.raises(ImagesEditQualificationError, match="reference projection is not exercised"):
        plan_images_edit_qualification(
            target,
            **_plan_inputs(qwen_sha256, route_id=QWEN_ROUTE, strength=None, references=references),
        )


def test_reference_case_prompt_projects_the_test_owned_request() -> None:
    probe = _probe(
        "http://127.0.0.1:1",
        model=FLUX2_MODEL_ID,
        strength=None,
        references=REFERENCES,
        served_reference_limit=2,
        reference_prompt_projection="flux_reference_compact_v2",
    )
    capabilities = _flux_capabilities(2)
    request = reference_case_request(probe, capabilities)
    assert [item.image.data for item in request.references] == list(REFERENCES)
    assert request.native_mask is not None and request.seed == probe.seed
    assert request.edits[0].reference_ids == tuple(item.reference_id for item in request.references)
    compact = reference_case_prompt(probe, capabilities)
    # R3-A1: the two indexed projections differ only in how they name the images.
    qwen = reference_case_prompt(
        dataclasses.replace(
            probe,
            reference_prompt_projection="qwen_image_indexed_v1",
            reference_tag_style="qwen_angle",
        ),
        capabilities,
    )
    assert compact != qwen
    assert probe.prompt in compact and probe.prompt in qwen
    assert "Image 2 shows the reference object (1)." in compact
    assert "<image2> shows the reference object (1)." in qwen
    assert "<image" not in compact
    # A Qwen projection without its tag style cannot be projected.
    with pytest.raises(ImagesEditQualificationError, match="cannot be projected"):
        reference_case_prompt(
            dataclasses.replace(probe, reference_prompt_projection="qwen_image_indexed_v1"),
            capabilities,
        )
    # V06 has no indexed reference form, so it is no longer a reference projection.
    for projection in (None, "sdxl_clip_v1", "edit_instruction_v06"):
        with pytest.raises(ImagesEditQualificationError, match="not exercised here"):
            reference_case_prompt(
                dataclasses.replace(probe, reference_prompt_projection=projection), capabilities
            )


def test_exercise_refuses_references_without_an_exercised_projection(tmp_path: Path) -> None:
    with pytest.raises(ImagesEditQualificationError, match="not exercised here"):
        _exercise(
            tmp_path,
            window=0.0,
            app={
                "capabilities": _qwen_capabilities(2),
                "images_edit": Settings("none", ("seed",)),
                "references": 2,
            },
            model=QWEN21_MODEL_ID,
            mask_encoding="none",
            strength=None,
            references=REFERENCES,
            served_reference_limit=2,
        )
    # Refused before any request: only the inputs were written.
    assert (tmp_path / "source.png").is_file()
    assert not list(tmp_path.glob("candidate-*.png"))


def _worker(generation: int, **timing: Any) -> dict[str, Any]:
    return {
        "lifecycle": {
            "workers": [
                {
                    "slot": 0,
                    "generation": generation,
                    "last_startup_seconds": timing.get("startup"),
                    "last_inference_seconds": timing.get("inference"),
                }
            ]
        }
    }


def test_case_timings_report_only_new_batches_and_generations() -> None:
    timings = CaseTimings()
    assert timings.observe({"recent_batches": [], **_worker(0)}) == {
        "batches": [],
        "worker_timings": [],
    }
    first = {
        "recent_batches": [_batch(("a",), (10.0,), 10.5, 20.25)],
        **_worker(1, startup=3.2104, inference=8.0),
    }
    assert timings.observe(first) == {
        "batches": [
            {
                "size": 1,
                "outcome": "completed",
                "batch_seconds": 9.75,
                "admission_to_start_seconds": [0.5],
            }
        ],
        "worker_timings": [
            {
                "slot": 0,
                "generation": 1,
                "generations_started": 1,
                "startup_seconds": 3.21,
                "inference_seconds": 8.0,
            }
        ],
    }
    assert timings.observe(first) == {"batches": [], "worker_timings": []}
    # Two generations between readings: only the newest timings remain, and it says so.
    later = {
        "recent_batches": [
            _batch(("a",), (10.0,), 10.5, 20.25),
            _batch(("b",), (30.0,), 30.0, 31.0),
            _batch(("c",), (40.0,), 40.0, 41.0),
        ],
        **_worker(3, startup=1.0, inference=2.0),
    }
    observed = timings.observe(later)
    assert [item["size"] for item in observed["batches"]] == [1, 1]
    assert observed["worker_timings"][0]["generations_started"] == 2
    for bad in (
        {"lifecycle": {"workers": [{"slot": "0", "generation": 1}]}},
        {"lifecycle": {"workers": [{"slot": 0, "generation": True}]}},
        _worker(1, inference=float("nan")),
        _worker(1, startup=True),
        _worker(1, inference="8"),
    ):
        with pytest.raises(ImagesEditQualificationError, match="worker timing"):
            CaseTimings().observe(bad)


def test_timing_summary_divides_only_single_generation_inference() -> None:
    worker = {"slot": 0, "generation": 1, "generations_started": 1, "startup_seconds": 2.0}
    together = RoundObservation(0, 2, (2,), True, 2, (3.0,), 3.0, (1.0, 1.0), (1.0,))
    exercise = ExerciseResult(
        cases=[
            {"case": "wrong_model"},
            {"case": "reference", "worker_timings": [{**worker, "inference_seconds": 8.0}]},
            {"case": "slow", "worker_timings": [{**worker, "inference_seconds": None}]},
        ],
        rounds=[
            dataclasses.replace(
                together,
                worker_timings=(
                    {**worker, "generation": 3, "generations_started": 2, "inference_seconds": 9.0},
                ),
            )
        ],
    )
    summary = timing_summary(exercise, 4)
    assert summary["inference_steps"] == 4
    assert [(item["case"], item["seconds_per_step"]) for item in summary["entries"]] == [
        ("reference", 2.0),
        ("slow", None),
        ("round0", None),
    ]
    assert timing_summary(exercise, None)["entries"][0]["seconds_per_step"] is None


def test_sampler_attributes_peaks_to_the_running_case(monkeypatch) -> None:
    import image_correction.images_edit_qualification as driver

    readings = iter([[dict(_BOARD, memory_used_mib=value)] for value in (10, 300, 200, 50, 70)])
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: next(readings))
    monkeypatch.setattr(driver, "_process_tree_rss_bytes", lambda ids: None)
    sampler = driver._Sampler((0,), lambda: (), 0.05, stop_timeout_seconds=0.7)
    sampler.sample_once()
    with sampler.case("reference"):
        sampler.sample_once()
        sampler.sample_once()
    sampler.sample_once()
    with sampler.case("round0"):
        sampler.sample_once()
    assert sampler.case_peaks() == {"reference": {"0": 300}, "round0": {"0": 70}}
    assert sampler.gpu_peak_mib == {0: 300} and sampler.samples == 5


def test_verify_served_exercise_binds_the_listener_backend(dev, tmp_path: Path) -> None:
    """QA P3-6: a served backend other than the listener's fails, even with a valid runtime."""

    run = tmp_path / "run"
    run.mkdir()
    result, _ = _exercise(run, window=0.5, rounds=1)
    plan = _plan(dev, tmp_path, free_port())
    served = verify_served_exercise(plan, result, listener_budget=None, mode=MICRO_BATCH_MODE)
    assert served.backend_id == sdxl_capabilities().backend_id
    # Same Diffusers runtime and model, another backend: only the backend check refuses it.
    other = sdxl_capabilities().model_dump(mode="json")
    for name in ("mask_execution_evidence", "concurrency_evidence"):
        other[name]["binding"]["backend_id"] = "another_diffusers_backend"
    other["backend_id"] = "another_diffusers_backend"
    EditorCapabilities.model_validate(other)
    swapped = dataclasses.replace(
        result, service_info_before={**result.service_info_before, "capabilities": other}
    )
    with pytest.raises(ImagesEditQualificationError, match="served backend differs"):
        verify_served_exercise(plan, swapped, listener_budget=None, mode=MICRO_BATCH_MODE)
    resident = dataclasses.replace(
        result, service_info_after={**result.service_info_after, "model_resident": True}
    )
    with pytest.raises(ImagesEditQualificationError, match="idle check failed: model_resident"):
        verify_served_exercise(plan, resident, listener_budget=None, mode=MICRO_BATCH_MODE)


def test_runner_refuses_a_listener_mode_it_does_not_exercise(
    dev, tmp_path: Path, monkeypatch, offline_runner_ports
) -> None:
    from image_correction.images_edit_capacity_one_qualification import CAPACITY_ONE_MODE

    monkeypatch.setattr(sys, "platform", "win32")
    plan = _plan(dev, tmp_path, free_port())
    with pytest.raises(ImagesEditQualificationError, match="concurrency mode"):
        run_images_edit_qualification(
            dev, plan, config_path=Path("configs/dev.yaml"), mode=CAPACITY_ONE_MODE
        )
    assert not (tmp_path / "out").exists()


@pytest.fixture
def offline_runner_ports(monkeypatch):
    """Dead-child/mode-refusal cases need port observations, not real socket probes."""
    import image_correction.images_edit_qualification as driver

    monkeypatch.setattr(sys.modules[__name__], "free_port", lambda: 19443)
    monkeypatch.setattr(driver, "port_is_free", lambda *_a, **_kw: True)
    monkeypatch.setattr(driver, "wait_for_port_release", lambda *_a, **_kw: (True, 1, "refused"))

    def refuse_socket(*_args, **_kwargs):
        raise AssertionError("offline qualification control attempted a network operation")

    for name in ("bind", "connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse_socket)


# --------------------------------------------------------------------------------------
# Linux ownership of the qualified editor-serve (R3-VAST-READY a2, fix item 13).
# The Linux adapter is replaced by a labelled double; real guardian runs are Linux-only
# and reported ``not_run`` on this machine.
# --------------------------------------------------------------------------------------


def _linux_owner(job_class: type, *, fail_launch: bool = False) -> type:
    """Test double for ``LinuxOwnedProcess`` that serves the in-process endpoint."""

    class _Linux:
        spawned: ClassVar[list[dict[str, Any]]] = []
        stopped: ClassVar[list[float | None]] = []

        def __init__(self, job: Any, inner: Any) -> None:
            self._job = job
            self._inner = inner
            self.cleanup_verified = False

        @classmethod
        def spawn(cls, **kwargs: Any) -> Any:
            from image_correction.linux_process_ownership import LinuxLaunchError

            cls.spawned.append(kwargs)
            job = job_class()
            inner = job.spawn_project_python(**kwargs)
            owner = cls(job, inner)
            if fail_launch:
                raise LinuxLaunchError("guardian setup was refused", owner)
            return owner

        def process_ids(self) -> tuple[int, ...]:
            return self._job.process_ids()

        def poll(self) -> int | None:
            return self._inner.poll()

        def stop(self, *, timeout: float | None = None) -> None:
            type(self).stopped.append(timeout)
            self._job.terminate()
            self._inner.wait(timeout or 1.0)
            self.cleanup_verified = True

        def close(self) -> None:
            self._inner.close()
            self._job.close()

    return _Linux


def _as_linux(monkeypatch, driver: Any) -> None:
    monkeypatch.setattr(driver, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(driver, "_cpu_times", lambda: None)

    class _NoWindowsJob:
        def __init__(self) -> None:
            raise AssertionError("a Linux run must never create a Windows Job")

    monkeypatch.setattr(driver, "WindowsJob", _NoWindowsJob)


def test_linux_runner_owns_editor_serve_with_lease_custody_and_proves_teardown(
    dev, tmp_path: Path, monkeypatch
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, plan, job_class = _runner_plan(dev, tmp_path, monkeypatch, serve=True)
    owner_class = _linux_owner(job_class)
    _as_linux(monkeypatch, driver)
    monkeypatch.setattr(driver, "LinuxOwnedProcess", owner_class)
    summary = run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    assert summary["status"] == "passed"
    (spawned,) = owner_class.spawned
    assert spawned["lease_custody"] is True
    assert spawned["startup_timeout_seconds"] == plan.readiness_timeout_seconds
    assert (
        spawned["shutdown_seconds"] == spawned["kill_seconds"] == plan.teardown_timeout_seconds / 2
    )
    assert spawned["argv"][-2:] == ["--service-id", "sdxl-editor"]
    assert spawned["cwd"] == resolved.project_paths.root
    assert owner_class.stopped == [plan.teardown_timeout_seconds]
    report = json.loads((resolved.project_paths.root / summary["report"]).read_text("utf-8"))
    teardown = report["teardown"]
    assert teardown["process_reaped"] is True and teardown["process_tree_reaped"] is True


def test_linux_runner_records_a_failure_and_still_stops_a_dead_owner(
    dev, tmp_path: Path, monkeypatch, offline_runner_ports
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, plan, job_class = _runner_plan(dev, tmp_path, monkeypatch, serve=False)
    owner_class = _linux_owner(job_class)
    _as_linux(monkeypatch, driver)
    monkeypatch.setattr(driver, "LinuxOwnedProcess", owner_class)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_text("utf-8"))
    assert failure["error_reason"] == "the owned editor-serve exited"
    assert owner_class.stopped == [plan.teardown_timeout_seconds]
    assert not (plan.output_directory / "images-edit-capability.json").exists()


def test_linux_runner_stops_the_owner_carried_by_a_failed_launch(
    dev, tmp_path: Path, monkeypatch, offline_runner_ports
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, plan, job_class = _runner_plan(dev, tmp_path, monkeypatch, serve=False)
    owner_class = _linux_owner(job_class, fail_launch=True)
    _as_linux(monkeypatch, driver)
    monkeypatch.setattr(driver, "LinuxOwnedProcess", owner_class)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_text("utf-8"))
    assert failure["error_type"] == "LinuxLaunchError" and failure["error_reason"] is None
    assert failure["process_reaped"] is True and failure["process_tree_reaped"] is True
    assert owner_class.stopped == [plan.teardown_timeout_seconds]
    assert not (plan.output_directory / "images-edit-capability.json").exists()


def test_a_platform_without_an_ownership_adapter_is_refused_before_any_process(
    dev, tmp_path: Path, monkeypatch
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, plan, _job_class = _runner_plan(dev, tmp_path, monkeypatch, serve=True)
    monkeypatch.setattr(driver, "sys", SimpleNamespace(platform="darwin"))
    with pytest.raises(ImagesEditQualificationError, match="Windows Job or Linux subreaper"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    assert not plan.output_directory.exists()


def _per_reference_exercise(
    tmp_path: Path, multiple: int = 8, cap: int = 1_024, references: tuple[bytes, ...] = REFERENCES
) -> Any:
    return _exercise(
        tmp_path,
        window=0.5,
        rounds=1,
        app={
            "capabilities": _flux_capabilities(2),
            "images_edit": Settings("openai_alpha", ("seed",)),
            "references": 2,
            "max_pixels_per_reference": cap,
            "reference_size_multiple": multiple,
            "reference_size_policy": "per_reference",
        },
        model=FLUX2_MODEL_ID,
        strength=None,
        references=references,
        served_reference_limit=2,
        reference_prompt_projection="flux_reference_compact_v2",
        listener_reference_cap=cap,
        listener_size_multiple=multiple,
        listener_reference_size_policy="per_reference",
    )


def _per_reference_binding(dev: Any) -> Any:
    served = dev.settings.editor.openai_images_routes[FLUX_ROUTE]
    return served.model_copy(
        update={
            "max_reference_images": 2,
            "prompt_projection": "flux_reference_compact_v2",
            "reference_max_pixels": 262_144,
            "max_raw_reference_pixels": served.max_input_pixels,
            "reference_size_policy": "per_reference",
        }
    )


def test_per_reference_exercise_records_and_requires_the_mixed_size_case(
    tmp_path: Path, dev
) -> None:
    """Decision 449: a per_reference route proves a landscape plus a portrait reference."""

    result, record = _per_reference_exercise(tmp_path)
    cases = {case["case"]: case for case in result.cases}
    assert "reference_geometry_mismatch" not in cases
    mixed = cases["reference_mixed_sizes"]
    # The least common multiple of the listener multiple (8) and the pipeline floor (16) is
    # 16: a 32 x 16 landscape and a 16 x 32 portrait, each its own size, floor-16 exact.
    assert mixed["reference_sizes"] == [[32, 16], [16, 32]]
    assert mixed["expected_reference_tensor_sizes"] == [[32, 16], [16, 32]]
    assert (mixed["size_multiple"], mixed["pipeline_size_floor"]) == (8, 16)
    assert mixed["listener_reference_cap"] == 1_024 and mixed["reference_count"] == 2
    assert mixed["status"] == 200 and mixed["candidate_check_passed"] is True
    # The listener received the two sent references in order, at their own sizes.
    sent = [
        [Image.open(io.BytesIO(item.image.data)).size for item in request.references]
        for batch in record["batches"]
        for request in batch
        if request.references
    ]
    assert sent == [[(32, 32), (32, 32)], [(32, 16), (16, 32)]]
    binding = _per_reference_binding(dev)
    budget = managed_listener_budget(dev.settings.editor.local_services["flux2-klein"])
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    evidence = build_capability_evidence(
        binding, capabilities, result, report_sha256="a" * 64, listener_budget=budget
    )
    assert evidence.observed_reference_images == 2
    # Refusals: no case, a tensor size other than the own size, or a case that is not a pass.
    without = dataclasses.replace(
        result, cases=[case for case in result.cases if case["case"] != "reference_mixed_sizes"]
    )
    with pytest.raises(ImagesEditQualificationError, match="missing a required case"):
        build_capability_evidence(
            binding, capabilities, without, report_sha256="a" * 64, listener_budget=budget
        )
    for change, message in (
        ({"expected_reference_tensor_sizes": [[32, 16], [16, 16]]}, "tensor size other"),
        ({"reference_sizes": [[32, 16], [32, 16]]}, "landscape and one portrait"),
        ({"candidate_check_passed": False}, "accepted, checked request"),
    ):
        altered = dataclasses.replace(
            result,
            cases=[
                {**case, **change} if case["case"] == "reference_mixed_sizes" else case
                for case in result.cases
            ],
        )
        with pytest.raises(ImagesEditQualificationError, match=message):
            build_capability_evidence(
                binding, capabilities, altered, report_sha256="a" * 64, listener_budget=budget
            )
    # A one_size binding does not carry the case.
    one_size = binding.model_copy(update={"reference_size_policy": "one_size"})
    with pytest.raises(ImagesEditQualificationError, match="missing a required case"):
        build_capability_evidence(
            one_size, capabilities, result, report_sha256="a" * 64, listener_budget=budget
        )


def test_per_reference_mixed_case_sizes_follow_the_listener_multiple(tmp_path: Path) -> None:
    """Override: a listener multiple of 24 gives a 96 x 48 landscape (lcm with 16 is 48)."""

    wide = (
        _reference_png((10, 200, 30), (48, 48)),
        _reference_png((30, 10, 200), (48, 48)),
    )
    result, _record = _per_reference_exercise(tmp_path, multiple=24, cap=8_192, references=wide)
    mixed = {case["case"]: case for case in result.cases}["reference_mixed_sizes"]
    assert mixed["reference_sizes"] == [[96, 48], [48, 96]]
    assert mixed["expected_reference_tensor_sizes"] == mixed["reference_sizes"]


def test_plan_refuses_a_per_reference_cap_that_cannot_fit_the_mixed_case(
    dev, tmp_path: Path
) -> None:
    """Refusal: two references of the case need 2 x unit x unit pixels under the cap."""

    same = _reference_png((10, 200, 30), (16, 16))
    for cap, accepted in ((511, False), (512, True)):
        settings = _flux_with_references(
            dev, 2, 512, max_pixels_per_reference=cap, size_policy="per_reference"
        )
        resolved, sha256 = _tmp_project(dev, tmp_path / str(cap), settings=settings)
        references = _write_references(resolved, (same, same))
        inputs = _plan_inputs(sha256, route_id=FLUX_ROUTE, strength=0.37, references=references)
        if accepted:
            plan = plan_images_edit_qualification(resolved, **inputs)
            assert plan.probe.listener_reference_size_policy == "per_reference"
        else:
            with pytest.raises(ImagesEditQualificationError, match="mixed-size reference case"):
                plan_images_edit_qualification(resolved, **inputs)
    # One served reference slot: mixed sizes are impossible, so no case and no refusal.
    relaxed = _flux_with_references(
        dev, 1, 256, max_pixels_per_reference=256, size_policy="per_reference"
    )
    resolved, sha256 = _tmp_project(dev, tmp_path / "one", settings=relaxed)
    one = _write_references(resolved, (same,))
    plan = plan_images_edit_qualification(
        resolved, **_plan_inputs(sha256, route_id=FLUX_ROUTE, strength=0.37, references=one)
    )
    assert plan.probe.listener_reference_size_policy == "per_reference"
