"""CPU tests of the served Images Edit qualification driver (R2 WP12-B1).

The endpoint under test is the real ``create_editor_app`` route served by uvicorn on a
loopback port, with a recording test double in place of the SDXL backend. No GPU, model or
``editor-serve`` process is used; the live run is reported separately.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import io
import json
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import uvicorn
from PIL import Image
from test_images_edit_endpoint import (
    BEARER,
    KEY,
    Settings,
    _alpha_mask,
    _form,
    _record,
    _service,
)
from test_local_editor import capabilities as sdxl_capabilities
from wp12_tls_material import free_port, loopback_server

from image_correction.config import (
    ConfigurationError,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.editor_concurrency_smoke import _service_config_sha256
from image_correction.editor_contracts import EditorCapabilities
from image_correction.editor_service import create_editor_app, editor_service_config_from_settings
from image_correction.external_openai_services import load_openai_images_capability_evidence
from image_correction.images_edit_qualification import (
    EndpointProbe,
    ExerciseResult,
    ImagesEditQualificationError,
    ImagesEditQualificationPlan,
    RoundObservation,
    _cpu_percent,
    analyze_round,
    arrival_gap_summary,
    build_capability_evidence,
    difference_metrics,
    exercise_images_edit_endpoint,
    fetch_service_info,
    implementation_files_sha256,
    implementation_sha256,
    main,
    partial_box,
    plan_images_edit_qualification,
    port_is_free,
    require_mask_locality,
    run_images_edit_qualification,
    select_served_binding,
    validate_source_geometry,
    verify_runtime_identity,
    wait_for_port_release,
    wire_mask,
)
from image_correction.local_editor import SDXL_MODEL_ID
from image_correction.openai_images_editor import OpenAIImagesEditConfig
from image_correction.paths import ProjectPaths
from image_correction.runtime_pins import DIFFUSERS_RUNTIME_LABEL

ROOT = Path(__file__).resolve().parents[2]
ROUTE = "sdxl-images-edit"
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
    image.paste(INSIDE, partial_box(WIDTH, HEIGHT))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _probe(base_url: str, **changes: Any) -> EndpointProbe:
    values: dict[str, Any] = {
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


def _served_app(record: dict[str, Any], *, window: float) -> tuple[Any, Any]:
    managed = _service(record, sdxl_capabilities(), batch_window_seconds=window)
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
        authorization_value=None,
        images_edit=Settings("openai_alpha", ("seed", "strength")),  # type: ignore[arg-type]
    )
    return app, managed


def _exercise(
    tmp_path: Path,
    *,
    window: float,
    fetch_hook: Any = None,
    **changes: Any,
) -> tuple[ExerciseResult, dict]:
    """Run the exercise against the real endpoint; ``fetch_hook(call_index, info)`` may
    rewrite a service-info reading to simulate a misbehaving service."""

    record = _record()
    app, managed = _served_app(record, window=window)
    calls = [0]
    try:
        with loopback_server(app) as base:
            probe = _probe(base, **changes)

            def fetch() -> dict[str, Any]:
                info = fetch_service_info(f"{base}/v1", 5.0)
                calls[0] += 1
                return info if fetch_hook is None else fetch_hook(calls[0], info)

            result = exercise_images_edit_endpoint(probe, tmp_path, fetch=fetch)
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
    assert result.completed_requests == 7
    for name in ("source.png", "mask-partial.png", "candidate-partial.png"):
        assert (tmp_path / name).is_file()
    assert (tmp_path / "candidate-round1-caller1.png").is_file()

    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    evidence = build_capability_evidence(binding, capabilities, result, report_sha256="a" * 64)
    assert evidence.observed_concurrent_requests == 2
    assert evidence.extension_fields_tested == frozenset({"seed", "strength"})
    assert evidence.production_qualified and evidence.qualification_kind == "live_endpoint"
    # The derived document loads with the production loader and fits the route binding.
    encoded = json.dumps(evidence.model_dump(mode="json"), sort_keys=True).encode()
    path = tmp_path / "evidence.json"
    path.write_bytes(encoded)
    import hashlib

    loaded = load_openai_images_capability_evidence(
        path, expected_sha256=hashlib.sha256(encoded).hexdigest()
    )
    OpenAIImagesEditConfig(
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
        source_size_multiple=binding.source_size_multiple,
        production_qualification=binding.production_qualification,
        output_format=binding.output_format,
        fixed_output_size=None,
        max_reference_images=binding.max_reference_images,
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
    summary = arrival_gap_summary(result.rounds, 500)
    assert summary["micro_batched_rounds"] == 2 and summary["gaps_within_window"] == 2


def test_serial_rounds_are_measured_but_never_qualify(tmp_path: Path, dev) -> None:
    """A zero window runs the concurrent callers one-by-one: gaps are recorded, no evidence."""

    result, record = _exercise(tmp_path, window=0.0, rounds=1)
    (observation,) = result.rounds
    assert [len(batch) for batch in record["batches"]][-2:] == [1, 1]
    assert not observation.micro_batched and observation.batch_sizes == (1, 1)
    assert observation.max_arrival_gap_ms >= 0
    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    with pytest.raises(ImagesEditQualificationError, match="micro-batched"):
        build_capability_evidence(binding, capabilities, result, report_sha256="a" * 64)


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
                )
    finally:
        managed.close()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"model": "another-model"}, "model differs"),
        ({"mask_encoding": "binary"}, "mask encoding differs"),
        ({"strength": None}, "extension fields differ"),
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
        if call == 2:  # the reading taken right after the three refusals
            info["concurrency"]["admitted"] = 1
        return info

    with pytest.raises(ImagesEditQualificationError, match="refused request reached"):
        _exercise(tmp_path, window=0.0, fetch_hook=admitted_refusal)
    assert (tmp_path / "source.png").is_file()
    assert not (tmp_path / "candidate-full.png").exists()


def _source_with_outside(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), color)
    image.paste(INSIDE, partial_box(WIDTH, HEIGHT))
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


def test_round_candidates_are_not_locality_checked_known_gap(tmp_path: Path, monkeypatch) -> None:
    """QA P3-1: pins a known gap of the WP12-B1 driver (recorded in the task record).

    Only the single full/partial edits are held to the mask-locality bound; the
    concurrent-round candidates are written without it. Changing the driver now would
    stale the bound HTTP evidence, so this test documents the current behavior and must
    be inverted when the driver adds the round check.
    """

    import test_images_edit_endpoint as endpoint_tests

    original_png = endpoint_tests._png
    calls = [0]

    def png(size: tuple[int, int], color: tuple[int, int, int], image_format: str = "PNG") -> bytes:
        calls[0] += 1
        # The first three candidates are the single edits; later ones are round callers.
        return original_png(size, color if calls[0] <= 3 else (240, 240, 240), image_format)

    monkeypatch.setattr(endpoint_tests, "_png", png)
    result, _ = _exercise(tmp_path, window=0.5, rounds=1)
    assert [case["case"] for case in result.cases][-3:] == ["full", "partial", "partial_strength"]
    assert result.rounds[0].micro_batched
    round_candidate = (tmp_path / "candidate-round0-caller0.png").read_bytes()
    metrics = difference_metrics(_source(), round_candidate, partial_box(WIDTH, HEIGHT))
    with pytest.raises(ImagesEditQualificationError, match="not local to its mask"):
        require_mask_locality(metrics)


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
    box = partial_box(WIDTH, HEIGHT)
    solid = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), OUTSIDE).save(solid, format="PNG")
    metrics = difference_metrics(source, solid.getvalue(), box)
    assert metrics["outside_mae"] == 0.0 and metrics["inside_mae"] > 50
    require_mask_locality(metrics)
    for bad in (
        {"inside_mae": 0.1, "outside_mae": 0.0},  # the box did not change
        {"inside_mae": 40.0, "outside_mae": 20.0},  # outside exceeds its bound
        {"inside_mae": 5.0, "outside_mae": 6.0},  # inverted polarity
    ):
        with pytest.raises(ImagesEditQualificationError, match="local"):
            require_mask_locality(bad)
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
        ({"max_reference_images": 1}, "does not exercise"),
        ({"mask_encoding": "none"}, "does not exercise"),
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


def test_binding_selection_refuses_a_keyed_or_non_sdxl_listener(dev) -> None:
    service = dev.settings.editor.local.service
    keyed = service.model_copy(update={"inbound_api_key_file": ".secrets/editor.key"})
    with pytest.raises(ImagesEditQualificationError, match="without a key"):
        select_served_binding(_with_listener(dev, service=keyed), ROUTE)
    with pytest.raises(ImagesEditQualificationError, match="sdxl_inpainting only"):
        select_served_binding(_with_listener(dev, backend="flux2_klein_native_mask"), ROUTE)
    with pytest.raises(ImagesEditQualificationError, match="CUDA"):
        select_served_binding(_with_listener(dev, device="cpu"), ROUTE)
    with pytest.raises(ImagesEditQualificationError, match="not an enabled"):
        select_served_binding(dev.settings, "sdxl")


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
        monkeypatch.setattr(sys, "platform", "linux")
        with pytest.raises(ImagesEditQualificationError, match="Windows Job"):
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
    old = "    batch_window_milliseconds: 100\n"  # the &sdxl_editor anchor (WP12-B1)
    assert text.count(old) == 1
    root = tmp_path / "project"
    (root / "configs").mkdir(parents=True)
    profile = root / "configs" / "dev.yaml"
    profile.write_text(
        text.replace(old, f"    batch_window_milliseconds: {value}\n"),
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
    assert editor.local_services["flux2-klein"].batch_window_milliseconds == 10
    assert editor_service_config_from_settings(resolved).batch_window_seconds == 0.25


@pytest.mark.parametrize(
    ("value", "cause"),
    [
        ("1001", "batch_window_milliseconds"),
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

    def timed_out(port: int, timeout_seconds: float) -> str:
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


def test_evidence_requires_every_case_and_bound_extension(dev) -> None:
    binding, _local = select_served_binding(dev.settings, ROUTE)
    capabilities = sdxl_capabilities()
    together = RoundObservation(0, 2, (2,), True, 2, (3.0,), 3.0, (1.0, 1.0), (1.0,))
    complete = ExerciseResult(
        cases=[
            {"case": name}
            for name in ("wrong_model", "empty_mask", "mask_geometry", "full", "partial")
        ],
        rounds=[together],
        extension_fields_tested={"seed"},
    )
    evidence = build_capability_evidence(binding, capabilities, complete, report_sha256="b" * 64)
    assert evidence.extension_fields_tested == frozenset({"seed"})
    missing_case = dataclasses.replace(complete, cases=complete.cases[:-1])
    no_seed = dataclasses.replace(complete, extension_fields_tested=set())
    alone = dataclasses.replace(
        complete, rounds=[dataclasses.replace(together, concurrently_admitted=1)]
    )
    for exercise, message in (
        (missing_case, "missing a required case"),
        (no_seed, "extension field"),
        (alone, "below the binding"),
    ):
        with pytest.raises(ImagesEditQualificationError, match=message):
            build_capability_evidence(binding, capabilities, exercise, report_sha256="b" * 64)
    wrong_model = capabilities.model_copy(update={"model_id": "another-model"})
    with pytest.raises(ImagesEditQualificationError, match="model identity"):
        build_capability_evidence(binding, wrong_model, complete, report_sha256="b" * 64)


def _tmp_project(dev: Any, tmp_path: Path) -> tuple[Any, str]:
    """A throwaway project root with the dev profile and a source under ``runs/``."""

    root = tmp_path / "project"
    (root / "runs").mkdir(parents=True)
    (root / "configs").mkdir()
    (root / "configs" / "dev.yaml").write_bytes((ROOT / "configs" / "dev.yaml").read_bytes())
    source = _source()
    (root / "runs" / "source.png").write_bytes(source)
    resolved = dataclasses.replace(dev, project_paths=ProjectPaths(root))
    return resolved, hashlib.sha256(source).hexdigest()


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


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"concurrent_rounds": 0}, "round count"),
        ({"concurrent_rounds": 9}, "round count"),
        ({"poll_milliseconds": 49}, "poll interval"),
        ({"poll_milliseconds": 5001}, "poll interval"),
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


_BOARD = {
    "index": 0,
    "name": "test-board",
    "driver_version": "0",
    "memory_used_mib": 0,
    "memory_total_mib": 8192,
}


def _in_process_job(port: int, *, serve: bool) -> type:
    """Test double for WindowsJob: "spawning" serves the real endpoint app in a thread.

    With ``serve=False`` the owned process is already dead, so the runner's failure path
    runs. Nothing outside this test process is started either way.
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

        def spawn_project_python(self, **kwargs: Any) -> _Process:
            _Job.spawned.append(kwargs)
            if not serve:
                return _Process(None)
            app, self._managed = _served_app(_record(), window=0.5)
            self._server = uvicorn.Server(
                uvicorn.Config(
                    app, host="127.0.0.1", port=port, log_level="warning", lifespan="off", ws="none"
                )
            )
            thread = threading.Thread(target=self._server.run, daemon=True)
            thread.start()
            return _Process(thread)

        def process_ids(self) -> tuple[int, ...]:
            return ()

        def terminate(self) -> None:
            if self._server is not None:
                self._server.should_exit = True

        def close(self) -> None:
            if self._managed is not None:
                self._managed.close()

    return _Job


def _runner_plan(dev: Any, tmp_path: Path, monkeypatch, *, serve: bool) -> tuple[Any, Any, type]:
    import image_correction.images_edit_qualification as driver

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
    job = _in_process_job(port, serve=serve)
    monkeypatch.setattr(driver, "WindowsJob", job)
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
    assert not (plan.output_directory / "images-edit-failure.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_records_a_failure_when_the_owned_server_dies(
    dev, tmp_path: Path, monkeypatch
) -> None:
    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=False)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_images_edit_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    failure = json.loads((plan.output_directory / "images-edit-failure.json").read_text("utf-8"))
    assert failure["passed"] is False
    assert failure["error_reason"] == "the owned editor-serve exited"
    assert (failure["rounds"], failure["arrival_gaps"]) == ([], None)
    assert failure["endpoint_gone"] is True and failure["resource_returned"] is True
    assert set(failure["host_cpu"]) == {"samples", "mean_percent", "max_percent", "note"}
    assert not (plan.output_directory / "images-edit-qualification.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_live_runner_refuses_to_publish_while_the_endpoint_still_accepts(
    dev, tmp_path: Path, monkeypatch
) -> None:
    """QA P2-2 (m5): a passing exercise with a listener that never goes away fails closed."""

    import image_correction.images_edit_qualification as driver

    resolved, plan, _job = _runner_plan(dev, tmp_path, monkeypatch, serve=True)
    monkeypatch.setattr(
        driver, "wait_for_port_release", lambda port, timeout, poll: (False, 3, "accepted")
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
    assert not (plan.output_directory / "images-edit-qualification.json").exists()
    assert not (plan.output_directory / "images-edit-capability.json").exists()


def test_sampler_tracks_peaks_and_summarizes_cpu(monkeypatch) -> None:
    import image_correction.images_edit_qualification as driver

    readings = iter([[dict(_BOARD, memory_used_mib=100)], [dict(_BOARD, memory_used_mib=40)]])
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: next(readings))
    monkeypatch.setattr(driver, "_process_tree_rss_bytes", lambda ids: 1234)
    sampler = driver._Sampler((0,), lambda: (1,), 0.05)
    sampler.sample_once()
    sampler.sample_once()
    assert sampler.gpu_peak_mib == {0: 100} and sampler.rss_peak_bytes == 1234
    assert sampler.samples == 2
    summary = sampler.cpu_summary()
    assert summary["samples"] == len(sampler.cpu_percent)
    assert driver._gpu_returned([_BOARD], [dict(_BOARD, memory_used_mib=0)])
    assert not driver._gpu_returned([_BOARD], [dict(_BOARD, name="other")])
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [])
    with pytest.raises(ImagesEditQualificationError, match="GPU sample"):
        driver._gpu_boards((0,))


def test_implementation_hash_covers_the_served_path() -> None:
    files = implementation_files_sha256()
    assert "editor_service.py" in files and "images_edit_endpoint.py" in files
    assert "images_edit_qualification.py" in files
    assert len(implementation_sha256()) == 64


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
