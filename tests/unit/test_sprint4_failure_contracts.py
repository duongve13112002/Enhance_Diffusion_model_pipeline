"""Branch-focused CPU tests for Sprint 4 trust and lifecycle boundaries."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError
from test_correction_api import (
    SOURCE,
    SOURCE_SHA256,
    no_op_pipeline,
    no_op_work,
)
from test_correction_api import (
    envelope as correction_envelope,
)
from test_correction_api import (
    multipart as correction_multipart,
)
from test_local_editor import (
    backend_config,
    capabilities,
    completed_result,
    failed_result,
    make_request,
    png,
)

from image_correction.contracts import ImageSize
from image_correction.correction_api import (
    ExecutionBinaryMetadata,
    ExecutionPayloadRole,
    ReviewedCorrectionBinding,
    ReviewedCorrectionExecutionEnvelope,
    _parse_envelope,
    _request_image,
    reviewed_editor_metadata_sha256,
)
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    PipelineTechnicalVerifier,
    TechnicalVerificationProfile,
    _expected_canvas,
    _unreachable_editor,
    _unreachable_technical_verifier,
    _unreachable_visual_verifier,
    adapt_contract_editor,
    adapt_external_sam_executor,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
)
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_client import (
    EditorClientError,
    EditorExternalClient,
    EditorExternalClientConfig,
    MultipartResponse,
    _HttpxMultipartTransport,
    _json_default,
    _parse_object,
    editor_response_body_limit,
)
from image_correction.editor_contracts import CanvasMode, CanvasRequest
from image_correction.editor_process import (
    EditorProcessAdapter,
    EditorProcessConfig,
    _creation_flags,
    project_editor_python,
)
from image_correction.editor_worker import _run_generation
from image_correction.editor_worker_protocol import (
    MAX_BATCH_ITEMS,
    MAX_FRAME_BYTES,
    EditorWorkerProtocolError,
    _decode_result_wire,
    _json_safe,
    batch_payload,
    check_envelope,
    encode_frame,
    envelope,
    minimum_result_frame_bytes,
    parse_requests,
    parse_results,
    read_frame,
    result_payload,
    validate_limit,
    write_frame,
)
from image_correction.local_editor import (
    EditorBackendRegistry,
    EditorWorkItem,
    LocalEditorError,
)
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.sam3_contracts import SamQuery, SamRequest, SamWorkItem
from tests.config_factories import (
    make_correction_api_limits,
    make_correction_app,
    make_editor_external_client_config,
    make_editor_service_config,
)


def external_config(**updates: object) -> EditorExternalClientConfig:
    values: dict[str, object] = {
        "base_url": "https://editor.example.test:443/v1/",
        "authorization_value": "Bearer opaque-test-value",
        "timeout_seconds": 30.0,
        "max_image_bytes": 1_000_000,
        "max_image_pixels": 1_000_000,
        "max_request_body_bytes": 2_100_000,
        "max_candidate_bytes": 1_000_000,
        "max_response_bytes": editor_response_body_limit(1_000_000),
    }
    values.update(updates)
    return make_editor_external_client_config(**values)  # type: ignore[arg-type]


def process_config(root: Path, **updates: object) -> EditorProcessConfig:
    values: dict[str, object] = {
        "project_root": root,
        "backend": backend_config(root, max_output_bytes=1_000),
        "max_image_bytes": 10_000,
        "max_request_body_bytes": 20_000,
        "max_frame_bytes": 1_000_000,
        "max_output_bytes": 1_000,
        "max_batch_size": 2,
        "startup_timeout_seconds": 1.0,
        "request_timeout_seconds": 1.0,
        "memory_poll_seconds": 0.2,
        "shutdown_seconds": 1.0,
        "kill_seconds": 1.0,
        "cpu_threads": 1,
        "max_process_rss_bytes": None,
    }
    values.update(updates)
    return EditorProcessConfig(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"max_candidate_bytes": True}, "byte bound"),
        ({"max_candidate_bytes": 0}, "byte bound"),
        ({"max_image_pixels": True}, "pixel bound"),
        ({"max_image_pixels": 0}, "pixel bound"),
        ({"max_outside_support_change_ratio": math.nan}, "change-ratio"),
        ({"max_outside_support_change_ratio": True}, "change-ratio"),
        ({"max_protected_change_ratio": 1.1}, "change-ratio"),
        ({"pixel_change_threshold": True}, "pixel-change"),
        ({"pixel_change_threshold": 256}, "pixel-change"),
        ({"fixed_canvas_width": 4}, "configured together"),
        ({"fixed_canvas_width": 0, "fixed_canvas_height": 4}, "dimensions"),
        (
            {"fixed_canvas_width": 20, "fixed_canvas_height": 20, "max_image_pixels": 10},
            "dimensions",
        ),
        ({"protected_mask_png": bytearray(b"x")}, "immutable bytes"),
    ],
)
def test_technical_profile_rejects_unsafe_limits(updates: dict[str, object], message: str) -> None:
    values: dict[str, object] = {
        "preservation_metric": None,
        "fixed_canvas_width": None,
        "fixed_canvas_height": None,
        "max_outside_support_change_ratio": 0.0,
        "max_protected_change_ratio": 0.0,
        "pixel_change_threshold": 0,
        "outside_support_mode": "gate",
        "max_candidate_bytes": 1_000,
        "max_image_pixels": 1_000,
        "preservation": NATIVE_ONLY_PRESERVATION,
    }
    values.update(updates)
    with pytest.raises(ValueError, match=message):
        TechnicalVerificationProfile(**values)  # type: ignore[arg-type]


def test_composition_adapters_preserve_identity_and_deadline() -> None:
    request = make_request()
    expected_result = failed_result(request)
    adapter = adapt_contract_editor(
        lambda item: expected_result if item is request else None  # type: ignore[return-value]
    )
    instruction = compile_edit_instruction(request)
    assert adapter(request, instruction) is expected_result
    changed = replace(instruction, sha256="f" * 64)
    with pytest.raises(ValueError, match="identity changed"):
        adapter(request, changed)
    with pytest.raises(TypeError, match="callable"):
        adapt_contract_editor(None)  # type: ignore[arg-type]

    sam_request = SamRequest(
        request_id="sam-request",
        image_id="source",
        image_sha256=hashlib.sha256(b"image").hexdigest(),
        image_width=1,
        image_height=1,
        queries=(
            SamQuery(
                query_id="query",
                text="object",
                max_candidates=32,
            ),
        ),
        timeout_seconds=20.0,
    )
    seen: list[SamWorkItem] = []
    executor = adapt_external_sam_executor(lambda item: seen.append(item) or object())
    work = SamWorkItem(sam_request, b"image", 123.0)
    assert executor.segment(work, timeout_seconds=3.5) is not None
    assert seen[0].request.timeout_seconds == 3.5
    assert seen[0].image_bytes == b"image" and seen[0].deadline_monotonic == 123.0
    with pytest.raises(TypeError, match="callable"):
        adapt_external_sam_executor(None)  # type: ignore[arg-type]


def test_composition_route_and_canvas_fail_closed() -> None:
    request = make_request()
    profile = TechnicalVerificationProfile(
        preservation_metric=None,
        fixed_canvas_width=None,
        fixed_canvas_height=None,
        max_outside_support_change_ratio=0.0,
        max_protected_change_ratio=0.0,
        pixel_change_threshold=0,
        outside_support_mode="gate",
        max_candidate_bytes=1_000,
        max_image_pixels=1_000,
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    verifier = PipelineTechnicalVerifier(profile)
    with pytest.raises(ValueError, match="completed raw candidate"):
        verifier(request, failed_result(request))
    with pytest.raises(TypeError, match="TechnicalVerificationProfile"):
        PipelineTechnicalVerifier(object())  # type: ignore[arg-type]

    valid = {
        "capabilities": capabilities(),
        "verify_with_diagnostic_support": False,
        "editor": lambda *_: failed_result(request),
        "technical_profile": profile,
        "visual_verifier": lambda *_: None,
        "cancel_and_cleanup": lambda: None,
    }
    for name, value, message in (
        ("capabilities", object(), "capabilities"),
        ("editor", None, "editor"),
        ("technical_profile", object(), "technical profile"),
        ("visual_verifier", None, "visual verifier"),
        ("cancel_and_cleanup", None, "cleanup"),
    ):
        broken = {**valid, name: value}
        with pytest.raises(TypeError, match=message):
            CorrectionEditorRoute(**broken)  # type: ignore[arg-type]

    assert _expected_canvas(request, profile) == (8, 6)
    explicit = request.model_copy(
        update={
            "canvas": CanvasRequest(
                mode=CanvasMode.EXPLICIT_SIZE,
                size=ImageSize(width=7, height=5),
            )
        }
    )
    assert _expected_canvas(explicit, profile) == (7, 5)
    malformed = explicit.model_copy(
        update={"canvas": explicit.canvas.model_copy(update={"size": None})}
    )
    with pytest.raises(ValueError, match="missing dimensions"):
        _expected_canvas(malformed, profile)
    fixed = request.model_copy(update={"canvas": CanvasRequest(mode=CanvasMode.FIXED_SIZE)})
    with pytest.raises(ValueError, match="configured expected"):
        _expected_canvas(fixed, profile)
    fixed_profile = replace(profile, fixed_canvas_width=9, fixed_canvas_height=10)
    assert _expected_canvas(fixed, fixed_profile) == (9, 10)

    instruction = compile_edit_instruction(request)
    with pytest.raises(RuntimeError, match="terminal pre-editor route"):
        _unreachable_editor(request, instruction)
    with pytest.raises(RuntimeError, match="terminal pre-editor route"):
        _unreachable_technical_verifier(request, failed_result(request))
    with pytest.raises(RuntimeError, match="terminal pre-editor route"):
        _unreachable_visual_verifier(
            request,
            failed_result(request),
            object(),  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"base_url": "http://editor.example.test:80"}, "HTTPS"),
        ({"authorization_value": ""}, "authorization"),
        ({"authorization_value": "Bearer x\nInjected: yes"}, "authorization"),
        ({"timeout_seconds": True}, "timeout"),
        ({"timeout_seconds": math.inf}, "timeout"),
        ({"timeout_seconds": 0}, "timeout"),
        ({"max_image_bytes": True}, "byte bound"),
        ({"max_image_bytes": 0}, "byte bound"),
        ({"max_image_pixels": True}, "pixel bound"),
        ({"max_image_pixels": 0}, "pixel bound"),
        ({"max_request_body_bytes": 1_999_999}, "body bound"),
        ({"max_candidate_bytes": 70_000_000}, "response bound"),
        ({"max_response_bytes": 1}, "response bound"),
    ],
)
def test_external_client_config_rejects_unsafe_values(
    updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        external_config(**updates)


def test_external_client_helpers_are_strict_and_lifecycle_is_explicit() -> None:
    config = external_config()
    assert config.base_url == "https://editor.example.test:443/v1"
    assert "opaque-test-value" not in repr(config)
    with pytest.raises(ValueError, match="candidate bound"):
        editor_response_body_limit(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="candidate bound"):
        editor_response_body_limit(0)
    assert editor_response_body_limit(70_000_000) > 70_000_000
    for body in (b"[]", b'{"a":1,"a":2}', b'{"a":NaN}', b"\xff"):
        with pytest.raises(ValueError, match="JSON"):
            _parse_object(body)
    assert sorted(_json_default(frozenset({"b", "a"}))) == ["a", "b"]
    with pytest.raises(TypeError, match="unsupported"):
        _json_default(object())

    class Transport:
        def __init__(self) -> None:
            self.closed = 0

        def close(self) -> None:
            self.closed += 1

    transport = Transport()
    client = EditorExternalClient(config, transport=transport)  # type: ignore[arg-type]
    with client as entered:
        assert entered is client
    assert transport.closed == 1


def test_httpx_transport_streams_with_a_hard_body_bound_and_no_retry() -> None:
    class Response:
        status_code = 200

        def __init__(self, chunks: tuple[bytes, ...], failure: bool = False) -> None:
            self._chunks = chunks
            self._failure = failure
            self.headers = {"content-type": "application/json"}

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def iter_bytes(self) -> object:
            if self._failure:
                raise RuntimeError("private transport detail")
            return iter(self._chunks)

    class Client:
        def __init__(self) -> None:
            self.response = Response((b"ab", b"cd"))
            self.closed = False

        def stream(self, *_: object, **__: object) -> Response:
            return self.response

        def close(self) -> None:
            self.closed = True

    raw = _HttpxMultipartTransport.__new__(_HttpxMultipartTransport)
    client = Client()
    raw._client = client  # type: ignore[attr-defined]
    response = raw.post(
        url="https://editor.example.test:443/edit",
        headers={},
        files=(),
        timeout_seconds=1,
        max_response_bytes=4,
    )
    assert response == MultipartResponse(200, "application/json", b"abcd")
    client.response = Response((b"abc", b"de"))
    with pytest.raises(EditorClientError) as oversized:
        raw.post(
            url="https://editor.example.test:443/edit",
            headers={},
            files=(),
            timeout_seconds=1,
            max_response_bytes=4,
        )
    assert oversized.value.code == "response_too_large"
    client.response = Response((), failure=True)
    with pytest.raises(EditorClientError) as failed:
        raw.post(
            url="https://editor.example.test:443/edit",
            headers={},
            files=(),
            timeout_seconds=1,
            max_response_bytes=4,
        )
    assert failed.value.code == "transport_failed"
    raw.close()
    assert client.closed


class StaticTransport:
    def __init__(self, response: MultipartResponse) -> None:
        self.response = response

    def post(self, **_: object) -> MultipartResponse:
        return self.response

    def close(self) -> None:
        return None


def test_external_client_rejects_request_and_candidate_image_tampering() -> None:
    request = make_request()
    native_mask = request.native_mask
    assert native_mask is not None
    failures = (
        (request.model_copy(update={"native_mask": None}), "unsupported"),
        (
            request.model_copy(
                update={
                    "native_mask": native_mask.model_copy(
                        update={
                            "image": native_mask.image.model_copy(
                                update={
                                    "descriptor": (
                                        native_mask.image.descriptor.model_copy(
                                            update={"size": ImageSize(width=7, height=6)}
                                        )
                                    )
                                }
                            )
                        }
                    )
                }
            ),
            "invalid_image",
        ),
        (
            request.model_copy(
                update={"source": request.source.model_copy(update={"data": b"changed"})}
            ),
            "invalid_image",
        ),
    )
    for changed, code in failures:
        client = EditorExternalClient(
            external_config(),
            transport=StaticTransport(MultipartResponse(500, "", b"")),
        )
        with pytest.raises(EditorClientError) as error:
            client.edit(changed)
        assert error.value.code == code

    tiny = external_config(
        max_image_bytes=1_000,
        max_request_body_bytes=2_000,
        max_candidate_bytes=1_000,
        max_response_bytes=editor_response_body_limit(1_000),
    )
    with pytest.raises(EditorClientError) as body:
        EditorExternalClient(
            tiny,
            transport=StaticTransport(MultipartResponse(500, "", b"")),
        ).edit(request)
    assert body.value.code == "request_too_large"

    empty_candidate = completed_result(request).model_dump(mode="python")
    empty_candidate["candidate"]["data"] = ""
    response = MultipartResponse(
        200,
        "application/json",
        json.dumps(empty_candidate).encode(),
    )
    with pytest.raises(EditorClientError) as empty:
        EditorExternalClient(external_config(), transport=StaticTransport(response)).edit(request)
    assert empty.value.code == "invalid_response"

    tampered = completed_result(request).model_dump(mode="python")
    tampered["candidate"]["data"] = base64.b64encode(b"not an image").decode()
    tampered["candidate"]["descriptor"]["sha256"] = hashlib.sha256(b"not an image").hexdigest()
    tampered["candidate"]["descriptor"]["byte_count"] = len(b"not an image")
    response = MultipartResponse(200, "application/json", json.dumps(tampered).encode())
    with pytest.raises(EditorClientError) as invalid:
        EditorExternalClient(external_config(), transport=StaticTransport(response)).edit(request)
    assert invalid.value.code == "invalid_response"


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"max_image_bytes": True}, "positive"),
        ({"max_queue_size": 0}, "positive"),
        ({"max_request_body_bytes": 1_999}, "source and mask"),
        ({"max_batch_size": 5}, "batch size"),
        ({"worker_count": 5}, "worker count"),
        ({"batch_window_seconds": -0.1}, "batch window"),
        ({"request_deadline_seconds": 0}, "deadline"),
        ({"worker_startup_timeout_seconds": 0.0}, "startup deadline"),
        ({"worker_startup_timeout_seconds": float("nan")}, "startup deadline"),
        ({"worker_startup_timeout_seconds": True}, "startup deadline"),
    ],
)
def test_editor_service_config_rejects_incoherent_capacity(
    updates: dict[str, object], message: str
) -> None:
    values: dict[str, object] = {
        "max_image_bytes": 1_000,
        "max_image_pixels": 10_000,
        "max_request_body_bytes": 2_000,
        "max_output_bytes": 1_000,
        "max_queue_size": 4,
        "max_batch_size": 2,
        "max_concurrent_requests": 4,
        "batch_window_seconds": 0,
        "request_deadline_seconds": 1,
        "worker_count": 2,
        "worker_startup_timeout_seconds": 1.0,
    }
    values.update(updates)
    with pytest.raises(ValueError, match=message):
        make_editor_service_config(**values)  # type: ignore[arg-type]


def test_editor_service_config_has_no_source_ceiling_on_window_deadline_or_startup() -> None:
    config = make_editor_service_config(
        max_image_bytes=1_000,
        max_image_pixels=10_000,
        max_request_body_bytes=2_000,
        max_output_bytes=1_000,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=4,
        worker_count=2,
        batch_window_seconds=1.1,
        request_deadline_seconds=3_601,
        worker_startup_timeout_seconds=7_200.0,
    )
    assert (
        config.batch_window_seconds,
        config.request_deadline_seconds,
        config.worker_startup_timeout_seconds,
    ) == (1.1, 3_601, 7_200.0)


class FakeBackend:
    backend_id = "sdxl_inpaint"

    def __init__(self, *, key: object = "same", result_count: int = 1, unload_error: bool = False):
        self.key = key
        self.result_count = result_count
        self.unload_error = unload_error

    def compatibility_key(self, request: object) -> object:
        return self.key

    def edit_batch(self, work_items: object) -> tuple[object, ...]:
        return tuple(object() for _ in range(self.result_count))

    def unload(self) -> None:
        if self.unload_error:
            raise RuntimeError("private cleanup detail")


def test_registry_and_work_items_reject_unsafe_backend_behavior() -> None:
    with pytest.raises(ValueError, match="request is invalid"):
        EditorWorkItem(object())  # type: ignore[arg-type]
    for deadline in (True, math.nan, "later"):
        with pytest.raises(ValueError, match="deadline"):
            EditorWorkItem(make_request(), deadline)  # type: ignore[arg-type]

    registry = EditorBackendRegistry()
    with pytest.raises(ValueError, match="identity"):
        registry.register(object())  # type: ignore[arg-type]
    backend = FakeBackend()
    registry.register(backend)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="already registered"):
        registry.register(backend)  # type: ignore[arg-type]
    with pytest.raises(LocalEditorError) as unknown:
        registry.resolve("unknown")
    assert unknown.value.code == "unsupported_backend"
    with pytest.raises(ValueError, match="must not be empty"):
        registry.edit_batch(())

    wrong_backend = make_request().model_copy(
        update={"capabilities": capabilities(backend_id="other", capability_id="other-cap")}
    )
    with pytest.raises(LocalEditorError) as mixed:
        registry.edit_batch((EditorWorkItem(make_request()), EditorWorkItem(wrong_backend)))
    assert mixed.value.code == "incompatible_batch"

    wrong_count = EditorBackendRegistry()
    wrong_count.register(FakeBackend(result_count=0))  # type: ignore[arg-type]
    with pytest.raises(LocalEditorError) as count:
        wrong_count.edit_batch((EditorWorkItem(make_request()),))
    assert count.value.code == "runtime_failed"

    cleanup = EditorBackendRegistry()
    cleanup.register(FakeBackend(unload_error=True))  # type: ignore[arg-type]
    with pytest.raises(LocalEditorError) as failed:
        cleanup.unload()
    assert failed.value.code == "cleanup_failed"


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"device": "metal"}, "device or dtype"),
        ({"dtype": "int8"}, "device or dtype"),
        ({"device": "cpu", "gpu_id": 0, "enable_model_cpu_offload": False}, "CPU SDXL"),
        ({"device": "cuda", "gpu_id": None}, "CUDA SDXL"),
        ({"device": "cuda", "gpu_id": True}, "CUDA SDXL"),
        ({"source_min_side": 0}, "positive"),
        ({"inference_steps": True}, "positive"),
        ({"source_min_side": 33}, "geometry"),
        ({"source_size_multiple": 129}, "geometry"),
        ({"guidance_scale": math.nan}, "finite"),
        ({"strength": True}, "finite"),
        ({"strength": 1}, "outside"),
        ({"max_output_bytes": True}, "output byte"),
        ({"max_output_bytes": 0}, "output byte"),
        ({"enable_vae_tiling": 1}, "boolean"),
    ],
)
def test_sdxl_config_rejects_unsupported_runtime_values(
    project_tmp: Path, updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        backend_config(project_tmp, **updates)


def test_sdxl_config_has_no_source_ceiling_on_steps_or_guidance(project_tmp: Path) -> None:
    config = backend_config(project_tmp, inference_steps=101, guidance_scale=31)
    assert (config.inference_steps, config.guidance_scale) == (101, 31)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"max_image_bytes": True}, "positive"),
        ({"cpu_threads": 0}, "positive"),
        ({"max_request_body_bytes": 100, "max_image_bytes": 101}, "image limit"),
        ({"max_batch_size": MAX_BATCH_ITEMS + 1}, "batch size"),
        ({"max_frame_bytes": 1}, "result batch"),
        ({"max_output_bytes": 2_000}, "output bounds"),
        ({"request_timeout_seconds": True}, "time limits"),
        ({"shutdown_seconds": math.inf}, "time limits"),
        ({"kill_seconds": 0}, "time limits"),
    ],
)
def test_process_config_rejects_incoherent_limits(
    project_tmp: Path, updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        process_config(project_tmp, **updates)


def test_process_config_cpu_threads_have_no_source_ceiling(project_tmp: Path) -> None:
    assert process_config(project_tmp, cpu_threads=257).cpu_threads == 257


def test_process_config_rejects_backend_from_another_root(project_tmp: Path) -> None:
    other = project_tmp / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="roots differ"):
        process_config(project_tmp, backend=backend_config(other, max_output_bytes=1_000))


def test_worker_protocol_limit_envelope_and_pipe_failures() -> None:
    for limit in (True, 0, MAX_FRAME_BYTES + 1):
        with pytest.raises(ValueError, match="frame limit"):
            validate_limit(limit)  # type: ignore[arg-type]
    for values in (
        {"max_output_bytes": True, "max_batch_size": 1},
        {"max_output_bytes": 0, "max_batch_size": 1},
        {"max_output_bytes": 1, "max_batch_size": True},
        {"max_output_bytes": 1, "max_batch_size": MAX_BATCH_ITEMS + 1},
    ):
        with pytest.raises(ValueError, match="result bounds"):
            minimum_result_frame_bytes(**values)  # type: ignore[arg-type]
    for generation in (True, 0, 2**63):
        with pytest.raises(EditorWorkerProtocolError, match="generation"):
            envelope(generation, "run")  # type: ignore[arg-type]

    valid = envelope(1, "run", requests=[])
    mutations = (
        {**valid, "version": "wrong"},
        {**valid, "generation": True},
        {**valid, "generation": 2},
        {**valid, "kind": "result"},
        {**valid, "extra": 1},
    )
    for payload in mutations:
        with pytest.raises(EditorWorkerProtocolError, match="identity mismatch"):
            check_envelope(payload, 1, "run", {"requests"})

    with pytest.raises(EditorWorkerProtocolError, match="bounded JSON"):
        encode_frame({"bad": object()}, 100)

    class ClosedPipe:
        def write(self, _: object) -> int:
            return 0

    with pytest.raises(EditorWorkerProtocolError, match="pipe closed"):
        write_frame(ClosedPipe(), {"ok": True}, 100)  # type: ignore[arg-type]
    with pytest.raises(EditorWorkerProtocolError, match="frame exceeds"):
        read_frame(io.BytesIO(b"\x00\x00\x00\x00"), 100)


def test_worker_protocol_rejects_malformed_request_and_result_shapes() -> None:
    request = make_request()
    payload = batch_payload((request,), 1)
    for requests in (None, [], [None]):
        malformed = {**payload, "requests": requests}
        with pytest.raises(EditorWorkerProtocolError, match=r"batch size|request is invalid"):
            parse_requests(
                malformed,
                1,
                max_image_bytes=1_000_000,
                max_request_body_bytes=2_000_000,
            )

    duplicated = batch_payload((make_request("first"), make_request("second")), 1)
    duplicated["requests"][1]["request_id"] = "first"
    duplicated["requests"][1]["source"]["descriptor"]["image_id"] = "first-source"
    with pytest.raises(EditorWorkerProtocolError, match=r"duplicated|invalid"):
        parse_requests(
            duplicated,
            1,
            max_image_bytes=1_000_000,
            max_request_body_bytes=4_000_000,
        )

    valid_result = result_payload((failed_result(request),), 1)
    for results in (None, [], [None]):
        malformed = {**valid_result, "results": results}
        with pytest.raises(
            EditorWorkerProtocolError,
            match=r"count mismatch|result is invalid",
        ):
            parse_results(malformed, 1, (request,), max_output_bytes=1_000_000)
    changed = result_payload((failed_result(request),), 1)
    changed["results"][0]["request_id"] = "changed"
    with pytest.raises(EditorWorkerProtocolError, match="identity mismatch"):
        parse_results(changed, 1, (request,), max_output_bytes=1_000_000)

    assert _decode_result_wire(None, 100) is None
    assert _decode_result_wire({}, 100) == {}
    with pytest.raises(EditorWorkerProtocolError, match="candidate is invalid"):
        _decode_result_wire({"candidate": []}, 100)
    with pytest.raises(EditorWorkerProtocolError, match="candidate exceeds"):
        _decode_result_wire({"candidate": {"data": "A" * 140}}, 100)
    with pytest.raises(binascii.Error):
        _decode_result_wire({"candidate": {"data": "not-base64"}}, 100)
    assert _json_safe({1: ({"x"},)}) == {"1": [["x"]]}


def test_platform_creation_flags_fail_closed_when_windows_flag_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.editor_process as module

    monkeypatch.setattr(module.sys, "platform", "linux")
    assert _creation_flags() == 0
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.delattr(module.subprocess, "CREATE_NO_WINDOW", raising=False)
    with pytest.raises(Exception, match="hidden-child launch"):
        _creation_flags()


def fake_project_venv(root: Path) -> Path:
    executable = (
        root / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    )
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_bytes(b"test executable placeholder")
    (root / ".venv" / "pyvenv.cfg").write_text(
        "include-system-site-packages = false\n",
        encoding="utf-8",
    )
    return executable


def test_process_command_and_batch_preflight_are_bounded(project_tmp: Path) -> None:
    executable = fake_project_venv(project_tmp)
    config = process_config(project_tmp)
    adapter = EditorProcessAdapter(config)
    request = make_request()
    command = adapter._command(7)
    assert command[:3] == [str(executable), "-m", "image_correction.editor_worker"]
    launch = json.loads(command[-1])
    assert launch["project_root"] == str(project_tmp.resolve())
    assert launch["backend"]["snapshot_path"].startswith(str(project_tmp.resolve()))
    assert project_editor_python(project_tmp) == executable
    assert adapter.compatibility_key(request).width == 8
    assert not adapter.loaded
    assert adapter._owned_process_ids() == ()

    with pytest.raises(EditorWorkerProtocolError, match="batch size"):
        adapter._validate_batch(())
    items = tuple(EditorWorkItem(make_request(f"item-{index}")) for index in range(3))
    with pytest.raises(EditorWorkerProtocolError, match="batch size"):
        adapter._validate_batch(items)
    duplicated = EditorWorkItem(request)
    with pytest.raises(EditorWorkerProtocolError, match="duplicated"):
        adapter._validate_batch((duplicated, duplicated))
    # Each request is individually admissible; only their geometries differ.
    different = make_request(
        "different",
        source_bytes=png(7, 6, color=(1, 2, 3)),
        mask_bytes=png(7, 6, color=255),
    )
    with pytest.raises(LocalEditorError) as incompatible:
        adapter._validate_batch((EditorWorkItem(request), EditorWorkItem(different)))
    assert incompatible.value.code == "incompatible_batch"
    with pytest.raises(LocalEditorError) as unsupported:
        adapter._validate_batch((EditorWorkItem(request.model_copy(update={"native_mask": None})),))
    assert unsupported.value.code == "unsupported"
    assert request.native_mask is not None
    oversized = request.model_copy(
        update={"source": request.source.model_copy(update={"data": b"x" * 10_001})}
    )
    with pytest.raises(LocalEditorError) as too_large:
        adapter._validate_batch((EditorWorkItem(oversized),))
    assert too_large.value.code == "request_too_large"

    constrained = EditorProcessAdapter(process_config(project_tmp, max_request_body_bytes=10_000))
    body_large = request.model_copy(
        update={
            "source": request.source.model_copy(update={"data": b"x" * 6_000}),
            "native_mask": request.native_mask.model_copy(
                update={
                    "image": request.native_mask.image.model_copy(update={"data": b"y" * 6_000})
                }
            ),
        }
    )
    with pytest.raises(LocalEditorError) as body_error:
        constrained._validate_batch((EditorWorkItem(body_large),))
    assert body_error.value.code == "request_too_large"


def test_project_interpreter_rejects_system_site_inheritance(project_tmp: Path) -> None:
    fake_project_venv(project_tmp)
    (project_tmp / ".venv" / "pyvenv.cfg").write_text(
        "include-system-site-packages = true\n",
        encoding="utf-8",
    )
    with pytest.raises(LocalEditorError) as error:
        project_editor_python(project_tmp)
    assert error.value.code == "setup_required"


def test_worker_generation_success_and_oom_are_framed_and_cleanup_bound(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import torch

    import image_correction.editor_worker as worker_module
    import image_correction.local_editor as local_module

    fake_project_venv(project_tmp)
    backend = backend_config(project_tmp, max_output_bytes=1_000)
    launch = {
        "project_root": str(project_tmp),
        "backend_id": "sdxl_inpaint",
        "backend": {
            "allow_tf32": False,
            "weights_variant": "fp16",
            "artifact_manifest_path": (
                "./configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json"
            ),
            "artifact_manifest_sha256": (
                "df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"
            ),
            "project_root": str(project_tmp),
            "snapshot_path": str(backend.snapshot_path),
            "device": backend.device,
            "dtype": backend.dtype,
            "gpu_id": backend.gpu_id,
            "vram_budget_bytes": backend.vram_budget_bytes,
            "vram_reserve_bytes": backend.vram_reserve_bytes,
            "source_min_side": backend.source_min_side,
            "source_max_side": backend.source_max_side,
            "source_max_pixels": backend.source_max_pixels,
            "source_size_multiple": backend.source_size_multiple,
            "inference_steps": backend.inference_steps,
            "guidance_scale": backend.guidance_scale,
            "strength": backend.strength,
            "max_output_bytes": backend.max_output_bytes,
            "enable_model_cpu_offload": backend.enable_model_cpu_offload,
            "enable_vae_tiling": backend.enable_vae_tiling,
            "enable_vae_slicing": backend.enable_vae_slicing,
            "max_prompt_characters": backend.max_prompt_characters,
            "max_negative_prompt_characters": backend.max_negative_prompt_characters,
        },
        "max_image_bytes": 1_000_000,
        "max_request_body_bytes": 2_000_000,
        "max_frame_bytes": 1_000_000,
        "max_output_bytes": 1_000,
        "max_batch_size": 2,
        "startup_timeout_seconds": 1.0,
        "request_timeout_seconds": 1.0,
        "memory_poll_seconds": 0.2,
        "shutdown_seconds": 1.0,
        "kill_seconds": 1.0,
        "cpu_threads": 1,
        "max_process_rss_bytes": None,
        "persistent": False,
    }
    state = {"oom": False, "unloads": 0, "registers": 0, "loads": 0}

    class FakeBackend:
        def load(self) -> None:
            state["loads"] += 1

    class FakeRegistry:
        def register(self, _: object) -> None:
            state["registers"] += 1

        def edit_batch(self, items: object) -> tuple[object, ...]:
            if state["oom"]:
                raise MemoryError
            return tuple(failed_result(item.request) for item in items)  # type: ignore[union-attr]

        def unload(self) -> None:
            state["unloads"] += 1

    # As launched: the parent names its package root (``process_origin``).
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    monkeypatch.setattr(worker_module.sys, "prefix", str(project_tmp / ".venv"))
    monkeypatch.setattr(worker_module.sys, "base_prefix", str(project_tmp / "base"))
    monkeypatch.setattr(local_module, "EditorBackendRegistry", FakeRegistry)
    monkeypatch.setattr(local_module, "SdxlDiffusersBackend", lambda _: FakeBackend())
    monkeypatch.setattr(torch, "set_num_threads", lambda _: None)
    monkeypatch.setattr(torch, "set_num_interop_threads", lambda _: None)

    request = make_request()
    source = io.BytesIO(encode_frame(batch_payload((request,), 5), 1_000_000))
    output = io.BytesIO()
    assert _run_generation(json.dumps(launch), 5, source, output) == 0
    output.seek(0)
    # Readiness is framed after the backend load and before the batch result.
    assert read_frame(output, 1_000_000) == {
        "version": "editor-worker-1",
        "generation": 5,
        "kind": "ready",
    }
    result = parse_results(read_frame(output, 1_000_000), 5, (request,), max_output_bytes=1_000)
    assert result[0].status.value == "failed"

    state["oom"] = True
    source = io.BytesIO(encode_frame(batch_payload((request,), 6), 1_000_000))
    output = io.BytesIO()
    assert _run_generation(json.dumps(launch), 6, source, output) == 1
    output.seek(0)
    assert read_frame(output, 1_000_000)["kind"] == "ready"
    assert read_frame(output, 1_000_000)["code"] == "out_of_memory"
    assert state == {"oom": True, "unloads": 2, "registers": 2, "loads": 2}


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"max_metadata_bytes": True}, "positive integers"),
        ({"max_image_bytes": 0}, "positive integers"),
        ({"max_total_body_bytes": 0}, "positive integers"),
        ({"max_image_pixels": 0}, "positive integers"),
        ({"max_parts": 0}, "positive integers"),
        ({"max_total_body_bytes": 2, "max_metadata_bytes": 1, "max_image_bytes": 2}, "body limit"),
        ({"max_deadline_seconds": 0}, "deadline limit"),
        ({"cleanup_timeout_seconds": 0}, "cleanup timeout"),
    ],
)
def test_correction_api_limits_reject_unbounded_requests(
    updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        make_correction_api_limits(**updates)  # type: ignore[arg-type]


def test_correction_api_limits_have_no_source_ceiling_on_deadline_or_cleanup() -> None:
    limits = make_correction_api_limits(max_deadline_seconds=86_400.1, cleanup_timeout_seconds=31)
    assert (limits.max_deadline_seconds, limits.cleanup_timeout_seconds) == (86_400.1, 31)


def binary_metadata(
    part_name: str,
    role: ExecutionPayloadRole,
    *,
    image_id: str | None = None,
    digest: str = SOURCE_SHA256,
) -> ExecutionBinaryMetadata:
    return ExecutionBinaryMetadata(
        part_name=part_name,
        image_id=image_id or f"{part_name}-image",
        role=role,
        sha256=digest,
        media_type="image/png",
        size=ImageSize(width=4, height=3),
        byte_count=len(SOURCE),
    )


def test_execution_binary_metadata_binds_canonical_part_roles() -> None:
    with pytest.raises(ValidationError, match="part name"):
        binary_metadata("metadata", ExecutionPayloadRole.SOURCE)
    with pytest.raises(ValidationError, match="part name"):
        binary_metadata("../source", ExecutionPayloadRole.SOURCE)
    with pytest.raises(ValidationError, match="does not match"):
        binary_metadata("source", ExecutionPayloadRole.NATIVE_MASK)
    with pytest.raises(ValidationError, match="does not match"):
        binary_metadata("reference-0", ExecutionPayloadRole.NATIVE_MASK)


def test_execution_envelope_rejects_noncanonical_payload_manifests() -> None:
    work = no_op_work("manifest-job")
    base = correction_envelope("manifest-execution", work).model_dump(mode="python")
    source = binary_metadata(
        "source",
        ExecutionPayloadRole.SOURCE,
        image_id="source-image",
    )
    reference = binary_metadata("reference-0", ExecutionPayloadRole.REFERENCE)
    guide = binary_metadata("guide", ExecutionPayloadRole.REGION_GUIDE)
    mask = binary_metadata("mask", ExecutionPayloadRole.NATIVE_MASK)

    variants = (
        [source, source.model_copy(update={"image_id": "other-source"})],
        [reference, source],
        [source, guide, reference],
        [source, binary_metadata("reference-1", ExecutionPayloadRole.REFERENCE)],
    )
    for payloads in variants:
        with pytest.raises(ValidationError):
            ReviewedCorrectionExecutionEnvelope.model_validate({**base, "payloads": payloads})
    with pytest.raises(ValidationError, match="hash"):
        ReviewedCorrectionExecutionEnvelope.model_validate(
            {
                **base,
                "source_sha256": "f" * 64,
                "payloads": [source],
            }
        )
    with pytest.raises(ValidationError, match="supplied together"):
        ReviewedCorrectionExecutionEnvelope.model_validate(
            {**base, "payloads": [source], "capability_id": "capability"}
        )
    valid = ReviewedCorrectionExecutionEnvelope.model_validate(
        {
            **base,
            "payloads": [source, reference, guide, mask],
            "capability_id": "capability",
            "editor_metadata_sha256": "e" * 64,
        }
    )
    assert [item.role for item in valid.payloads] == [
        ExecutionPayloadRole.SOURCE,
        ExecutionPayloadRole.REFERENCE,
        ExecutionPayloadRole.REGION_GUIDE,
        ExecutionPayloadRole.NATIVE_MASK,
    ]


def test_reviewed_binding_and_metadata_helpers_reject_wrong_types() -> None:
    work = no_op_work("binding-job")
    pipeline = no_op_pipeline([])
    with pytest.raises(ValueError, match="execution ID"):
        ReviewedCorrectionBinding("", work, pipeline.run)
    with pytest.raises(TypeError, match="CorrectionPipelineInput"):
        ReviewedCorrectionBinding("execution", object(), pipeline.run)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="runner"):
        ReviewedCorrectionBinding("execution", work, object())  # type: ignore[arg-type]
    binding = ReviewedCorrectionBinding("execution", work, pipeline.run)
    assert binding.available
    binding.mark_unavailable()
    assert not binding.available
    with pytest.raises(TypeError, match="EditRequest"):
        reviewed_editor_metadata_sha256(object())  # type: ignore[arg-type]
    request = make_request()
    assert reviewed_editor_metadata_sha256(request) == reviewed_editor_metadata_sha256(request)
    with pytest.raises(ValueError, match="image binding"):
        _request_image(request, "unknown")


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b'{"x":1,"x":2}',
        b'{"timeout_seconds":NaN}',
        b"[]",
    ],
)
def test_correction_envelope_parser_rejects_ambiguous_json(payload: bytes) -> None:
    with pytest.raises((ValueError, ValidationError)):
        _parse_envelope(payload)


@pytest.mark.asyncio
async def test_correction_api_maps_registry_runner_and_deadline_failures() -> None:
    work = no_op_work("api-failure-job")
    item = correction_envelope("api-failure", work)

    def broken_registry(_: str) -> ReviewedCorrectionBinding | None:
        raise RuntimeError("private registry error")

    apps = (
        (
            make_correction_app(resolver=broken_registry),
            500,
            "reviewed_execution_registry_failed",
        ),
        (
            make_correction_app(
                resolver=lambda _: ReviewedCorrectionBinding(
                    "api-failure",
                    work,
                    lambda _: object(),  # type: ignore[arg-type,return-value]
                )
            ),
            500,
            "correction_execution_failed",
        ),
        (
            make_correction_app(
                resolver=lambda _: ReviewedCorrectionBinding(
                    "api-failure",
                    work,
                    lambda _: (_ for _ in ()).throw(RuntimeError("private runner error")),
                )
            ),
            500,
            "correction_execution_failed",
        ),
    )
    for app, status, code in apps:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/v1/reviewed-corrections/execute",
                files=correction_multipart(item),
            )
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
        assert "private" not in response.text

    expired = work.model_copy(update={"deadline_monotonic": 0.0})
    binding = ReviewedCorrectionBinding("api-failure", expired, no_op_pipeline([]).run)
    app = make_correction_app(resolver=lambda _: binding)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/v1/reviewed-corrections/execute",
            files=correction_multipart(correction_envelope("api-failure", expired)),
        )
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "correction_deadline_exceeded"


@pytest.mark.asyncio
async def test_correction_api_rejects_multipart_transport_ambiguity() -> None:
    app = make_correction_app(resolver=lambda _: None)
    requests = (
        ({}, b"not multipart"),
        ({"content-type": "application/json"}, b"{}"),
        ({"content-type": "multipart/form-data; boundary=bad boundary"}, b""),
        ({"content-type": "multipart/form-data; boundary=abc; extra=x"}, b""),
        ({"content-type": "multipart/form-data; boundary=abc"}, b"--abc--"),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        responses = [
            await client.post(
                "/v1/reviewed-corrections/execute",
                headers=headers,
                content=body,
            )
            for headers, body in requests
        ]
    assert all(response.status_code == 422 for response in responses)
    assert all(
        response.json()["error"]["code"] == "reviewed_execution_invalid" for response in responses
    )
