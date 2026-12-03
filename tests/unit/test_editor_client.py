from __future__ import annotations

import base64
import json
import threading
import time
from types import SimpleNamespace

import pytest
from test_local_editor import completed_result, make_request

from image_correction.editor_client import (
    EditorClientError,
    EditorExternalClient,
    EditorExternalClientConfig,
    MultipartResponse,
    editor_client_config_from_settings,
    editor_response_body_limit,
)
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN,
    EditReferencePlanMismatchError,
    PlannedEditReference,
)
from tests.config_factories import make_editor_external_client_config


class Transport:
    def __init__(self, response: MultipartResponse) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []
        self.closed = False

    def post(self, **kwargs: object) -> MultipartResponse:
        self.calls.append(kwargs)
        return self.response

    def close(self) -> None:
        self.closed = True


class OverlapTransport:
    def __init__(self) -> None:
        self._barrier = threading.Barrier(2)
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.closed = False

    def post(self, **kwargs: object) -> MultipartResponse:
        files = kwargs["files"]
        metadata = json.loads(files[0][1][1])  # type: ignore[index]
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self._barrier.wait(timeout=2)
            time.sleep(0.02)
            return MultipartResponse(
                200,
                "application/json",
                wire_result(metadata["request_id"]),
            )
        finally:
            with self._lock:
                self.active -= 1

    def close(self) -> None:
        self.closed = True


def config(**updates: object) -> EditorExternalClientConfig:
    values = {
        "base_url": "https://editor.example:443/v1",
        "authorization_value": "Bearer opaque-service-key",
        "timeout_seconds": 3.0,
        "max_image_bytes": 1_000_000,
        "max_image_pixels": 1_000_000,
        "max_request_body_bytes": 2_100_000,
        "max_candidate_bytes": 1_000_000,
        "max_response_bytes": editor_response_body_limit(1_000_000),
    }
    values.update(updates)
    return make_editor_external_client_config(**values)  # type: ignore[arg-type]


def wire_result(request_id: str = "request-1") -> bytes:
    result = completed_result(make_request(request_id))
    payload = result.model_dump(mode="python")
    assert result.candidate is not None
    payload["candidate"]["data"] = base64.b64encode(result.candidate.data).decode("ascii")
    return json.dumps(payload, separators=(",", ":")).encode()


def test_external_client_checks_the_planned_reference_roster() -> None:
    request = make_request()
    source = request.source.descriptor
    row = PlannedEditReference(
        reference_id="reference",
        automatic=False,
        requirement_ids=(),
        original_sha256=source.sha256,
        sent_sha256=source.sha256,
        sent_width=source.size.width,
        sent_height=source.size.height,
        sent_byte_count=source.byte_count,
    )
    transport = Transport(MultipartResponse(200, "application/json", wire_result()))
    client = EditorExternalClient(config(), transport=transport)
    token = EDIT_REFERENCE_PLAN.set((row,))
    try:
        with pytest.raises(EditReferencePlanMismatchError, match="edit_reference_plan_mismatch"):
            client.edit(request)
        assert transport.calls == []
    finally:
        EDIT_REFERENCE_PLAN.reset(token)
    token = EDIT_REFERENCE_PLAN.set(())
    try:
        client.edit(request)
        assert len(transport.calls) == 1
    finally:
        EDIT_REFERENCE_PLAN.reset(token)


def test_external_client_sends_exact_bounded_multipart_without_paths_or_retry() -> None:
    transport = Transport(MultipartResponse(200, "application/json", wire_result()))
    request = make_request()
    client = EditorExternalClient(config(), transport=transport)

    result = client.edit(request)

    assert result.request_id == request.request_id
    call = transport.calls[0]
    assert call["url"] == "https://editor.example:443/v1/edit"
    assert call["timeout_seconds"] == 3.0
    assert call["max_response_bytes"] > client.config.max_candidate_bytes
    assert call["headers"] == {
        "Accept": "application/json",
        "Authorization": "Bearer opaque-service-key",
        "X-Editor-Contract-Version": "0.1",
    }
    files = call["files"]
    assert [item[0] for item in files] == ["metadata", "source", "mask"]  # type: ignore[union-attr]
    metadata = json.loads(files[0][1][1])  # type: ignore[index]
    assert "data" not in metadata["source"]
    assert "data" not in metadata["native_mask"]["image"]
    assert "path" not in json.dumps(metadata).casefold()
    assert "opaque-service-key" not in repr(client.config)
    client.close()
    assert transport.closed


def test_external_client_non_default_concurrency_allows_request_overlap() -> None:
    transport = OverlapTransport()
    client = EditorExternalClient(
        config(max_concurrent_requests=2),
        transport=transport,
    )
    results: list[str] = []
    errors: list[BaseException] = []

    def run(request_id: str) -> None:
        try:
            results.append(client.edit(make_request(request_id)).request_id)
        except BaseException as error:
            errors.append(error)

    callers = [threading.Thread(target=run, args=(f"request-{index}",)) for index in (1, 2)]
    try:
        for caller in callers:
            caller.start()
        for caller in callers:
            caller.join(timeout=3)
        assert not errors
        assert sorted(results) == ["request-1", "request-2"]
        assert transport.max_active == 2
    finally:
        client.close()
    assert transport.closed


def test_external_client_non_default_prompt_bound_rejects_before_transport() -> None:
    transport = Transport(MultipartResponse(200, "application/json", wire_result()))
    client = EditorExternalClient(config(max_prompt_characters=1_024), transport=transport)
    request = make_request()
    long_edit = request.edits[0].model_copy(update={"change_instruction": "x" * 2_000})
    oversized = request.model_copy(update={"edits": (long_edit,)})

    with pytest.raises(EditorClientError, match="prompt") as caught:
        client.edit(oversized)
    assert caught.value.code == "request_too_large"
    assert not transport.calls


def test_external_client_separates_raw_candidate_and_encoded_response_bounds() -> None:
    candidate_bytes = len(
        completed_result(make_request()).candidate.data  # type: ignore[union-attr]
    )
    response_bytes = editor_response_body_limit(candidate_bytes)
    transport = Transport(MultipartResponse(200, "application/json", wire_result()))
    client = EditorExternalClient(
        config(
            max_candidate_bytes=candidate_bytes,
            max_response_bytes=response_bytes,
        ),
        transport=transport,
    )

    result = client.edit(make_request())

    assert result.candidate is not None
    assert len(result.candidate.data) == candidate_bytes
    assert transport.calls[0]["max_response_bytes"] == response_bytes
    assert response_bytes > candidate_bytes


def test_external_client_rejects_response_capacity_below_encoded_candidate_bound() -> None:
    with pytest.raises(ValueError, match="cannot hold a candidate"):
        config(max_response_bytes=editor_response_body_limit(1_000_000) - 1)


def test_external_settings_map_output_to_raw_and_derive_wire_capacity() -> None:
    max_output_bytes = 16_777_216
    local = SimpleNamespace(
        backend=None,
        deployment_mode="external",
        external_protocol="project_editor_v1",
        base_url="https://editor.example:443/v1",
        tls_ca_bundle_file=None,
        request_deadline_seconds=30.0,
        # External routes have no managed worker start: the budget is inference only.
        end_to_end_deadline_seconds=30.0,
        max_image_bytes=16_777_216,
        max_image_pixels=16_777_216,
        max_request_body_bytes=67_108_864,
        max_output_bytes=max_output_bytes,
        max_concurrent_requests=2,
        max_prompt_characters=16_384,
        reference_evaluation_enabled=False,
        reference_hard_limit=0,
        max_total_reference_pixels=1,
    )
    resolved = SimpleNamespace(settings=SimpleNamespace(editor=SimpleNamespace(local=local)))

    mapped = editor_client_config_from_settings(resolved, authorization_value="Bearer service-test")

    assert mapped.max_candidate_bytes == max_output_bytes
    assert mapped.timeout_seconds == 30.0
    assert mapped.max_response_bytes == editor_response_body_limit(max_output_bytes)
    assert mapped.max_response_bytes > mapped.max_candidate_bytes


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (MultipartResponse(302, "application/json", b"{}"), "redirect_rejected"),
        (MultipartResponse(200, "text/plain", b"{}"), "invalid_content_type"),
        (MultipartResponse(503, "application/json", b"{}"), "service_failed"),
        (MultipartResponse(200, "application/json", b'{"bad":true}'), "invalid_response"),
    ],
)
def test_external_client_rejects_redirect_error_and_malformed_responses(
    response: MultipartResponse, code: str
) -> None:
    client = EditorExternalClient(config(), transport=Transport(response))
    with pytest.raises(EditorClientError) as captured:
        client.edit(make_request())
    assert captured.value.code == code
    assert not captured.value.retryable


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (422, "invalid_image"),
        (422, "unsupported"),
        (429, "overloaded"),
        (429, "resource_limited"),
        (500, "runtime_failed"),
        (500, "flux_non_finite_transformer"),
        (503, "setup_required"),
        (504, "deadline_exceeded"),
        (504, "startup_timed_out"),
        (507, "out_of_memory"),
    ],
)
def test_external_client_maps_only_allowlisted_structured_service_errors(
    status: int, code: str
) -> None:
    body = json.dumps(
        {
            "error": {
                "code": code,
                "message": "remote-private-detail",
                "retryable": False,
            }
        }
    ).encode()
    transport = Transport(MultipartResponse(status, "application/json; charset=utf-8", body))
    client = EditorExternalClient(config(), transport=transport)

    with pytest.raises(EditorClientError) as captured:
        client.edit(make_request())

    assert captured.value.code == code
    assert "remote-private-detail" not in str(captured.value)
    assert not captured.value.retryable
    assert len(transport.calls) == 1


@pytest.mark.parametrize(
    "response",
    [
        MultipartResponse(
            503,
            "application/json",
            b'{"error":{"code":"runtime_failed","message":"x","retryable":false}}',
        ),
        MultipartResponse(
            500,
            "application/json",
            b'{"error":{"code":"unknown","message":"x","retryable":false}}',
        ),
        MultipartResponse(
            500,
            "application/json",
            b'{"error":{"code":"runtime_failed","message":"x","retryable":true}}',
        ),
        MultipartResponse(500, "text/plain", b"remote-private-detail"),
        MultipartResponse(500, "application/json", b"x" * 4_097),
    ],
)
def test_external_client_does_not_trust_unallowlisted_remote_error_payloads(
    response: MultipartResponse,
) -> None:
    client = EditorExternalClient(config(), transport=Transport(response))

    with pytest.raises(EditorClientError) as captured:
        client.edit(make_request())

    assert captured.value.code == "service_failed"
    assert "remote-private-detail" not in str(captured.value)


def test_external_client_rejects_candidate_over_raw_bound_not_wire_bound() -> None:
    client = EditorExternalClient(
        config(
            max_candidate_bytes=1,
            max_response_bytes=editor_response_body_limit(1),
        ),
        transport=Transport(MultipartResponse(200, "application/json", wire_result())),
    )

    with pytest.raises(EditorClientError) as captured:
        client.edit(make_request())

    assert captured.value.code == "invalid_response"


def test_external_client_rejects_insecure_endpoint_and_response_identity() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        config(base_url="http://editor.example:80/v1")
    transport = Transport(MultipartResponse(200, "application/json", wire_result("request-other")))
    client = EditorExternalClient(config(), transport=transport)
    with pytest.raises(EditorClientError) as captured:
        client.edit(make_request())
    assert captured.value.code == "invalid_response"
