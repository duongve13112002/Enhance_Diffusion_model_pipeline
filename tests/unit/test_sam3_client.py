"""CPU tests for the provider-neutral external SAM 3 multipart client."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw, ImageFile

from image_correction.config import load_runtime_settings
from image_correction.masking import encode_binary_mask
from image_correction.sam3_client import (
    MultipartPart,
    MultipartResponse,
    Sam3ClientError,
    Sam3ExternalClient,
    Sam3ExternalClientConfig,
    _HttpxMultipartTransport,
    _image_media,
    _parse_json_object,
    sam3_client_config_from_settings,
    validate_sam_response,
)
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamProvenance,
    SamQuery,
    SamQueryResult,
    SamRequest,
    SamResponse,
    SamWorkItem,
)
from tests.config_factories import make_sam3_external_client_config


def work_item() -> SamWorkItem:
    image = Image.new("RGB", (4, 3), "white")
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        data = output.getvalue()
    return SamWorkItem(
        request=SamRequest(
            request_id="request-1",
            image_id="image-1",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=4,
            image_height=3,
            queries=(
                SamQuery(
                    query_id="query-1",
                    text="cup",
                    max_candidates=32,
                ),
            ),
            timeout_seconds=30.0,
        ),
        image_bytes=data,
    )


def response(item: SamWorkItem, *, digest_override: str | None = None) -> SamResponse:
    mask = Image.new("L", (4, 3), 0)
    ImageDraw.Draw(mask).rectangle((1, 1, 2, 2), fill=255)
    png = encode_binary_mask(mask)
    digest = hashlib.sha256(png).hexdigest()
    return SamResponse(
        request_id=item.request.request_id,
        image_id=item.request.image_id,
        results=(
            SamQueryResult(
                query_id="query-1",
                status="detected",
                candidates=(
                    SamCandidate(
                        candidate_id="query-1-0000-mask",
                        query_id="query-1",
                        score=0.8,
                        box=PixelBox(x0=1, y0=1, x1=3, y1=3),
                        area_pixels=4,
                        mask_png_base64=base64.b64encode(png).decode("ascii"),
                        mask_sha256=digest_override or digest,
                    ),
                ),
            ),
        ),
        provenance=SamProvenance(
            tf32={
                "requested_allow_tf32": False,
                "cuda_matmul_allow_tf32": False,
                "cudnn_allow_tf32": False,
                "cuda_matmul_fp32_tf32": False,
                "cpu_mkldnn_untouched": True,
            },
            model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
            transformers_version="5.17.0",
            device="cuda",
            dtype="bfloat16",
        ),
    )


class FakeTransport:
    def __init__(self, result: MultipartResponse) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        self.calls.append(
            {
                "url": url,
                "headers": headers,
                "files": files,
                "timeout_seconds": timeout_seconds,
                "max_response_bytes": max_response_bytes,
            }
        )
        return self.result

    def close(self) -> None:
        self.closed = True


def config() -> Sam3ExternalClientConfig:
    return make_sam3_external_client_config(
        base_url="https://sam.example:443/v1",
        authorization_value="opaque-test-authorization",
        max_response_bytes=1_000_000,
    )


def test_external_client_sends_versioned_binary_multipart_without_paths() -> None:
    item = work_item()
    transport = FakeTransport(
        MultipartResponse(
            status_code=200,
            content_type="application/json; charset=utf-8",
            body=response(item).model_dump_json().encode("utf-8"),
        )
    )
    client = Sam3ExternalClient(config(), transport=transport)

    result = client.segment(item)

    assert result.request_id == "request-1"
    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert call["url"] == "https://sam.example:443/v1/segment"
    assert call["headers"]["Authorization"] == "opaque-test-authorization"
    assert call["headers"]["X-SAM3-Contract-Version"] == "0.1"
    metadata_part, image_part = call["files"]
    assert metadata_part[0] == "metadata"
    assert metadata_part[1][0] == "request.json"
    assert json.loads(metadata_part[1][1]) == item.request.model_dump(mode="json")
    assert image_part == ("image", ("source.png", item.image_bytes, "image/png"))
    assert "opaque-test-authorization" not in repr(config())
    client.close()
    assert transport.closed


@pytest.mark.parametrize(
    "url",
    [
        "http://sam.example:80/v1",
        "https://user:password@sam.example:443/v1",
        "https://sam.example:443/v1?redirect=1",
    ],
)
def test_external_client_rejects_insecure_or_ambiguous_endpoints(url: str) -> None:
    with pytest.raises(ValueError):
        make_sam3_external_client_config(
            base_url=url,
            authorization_value="opaque-test-authorization",
        )


def test_redirect_is_rejected_without_retry() -> None:
    transport = FakeTransport(
        MultipartResponse(status_code=307, content_type="text/plain", body=b"redirect")
    )
    client = Sam3ExternalClient(config(), transport=transport)
    with pytest.raises(Sam3ClientError) as captured:
        client.segment(work_item())
    assert captured.value.code == "redirect_rejected"
    assert captured.value.retryable is False
    assert len(transport.calls) == 1


def test_malformed_mask_digest_is_rejected() -> None:
    item = work_item()
    transport = FakeTransport(
        MultipartResponse(
            status_code=200,
            content_type="application/json",
            body=response(item, digest_override="0" * 64).model_dump_json().encode("utf-8"),
        )
    )
    client = Sam3ExternalClient(config(), transport=transport)
    with pytest.raises(Sam3ClientError, match="digest") as captured:
        client.segment(item)
    assert captured.value.code == "invalid_response"


def test_duplicate_json_keys_are_rejected() -> None:
    item = work_item()
    transport = FakeTransport(
        MultipartResponse(
            status_code=200,
            content_type="application/json",
            body=b'{"schema_version":"0.1","schema_version":"0.1"}',
        )
    )
    client = Sam3ExternalClient(config(), transport=transport)
    with pytest.raises(Sam3ClientError) as captured:
        client.segment(item)
    assert captured.value.code == "invalid_response"


@pytest.mark.parametrize(
    "override",
    [
        {"authorization_value": ""},
        {"authorization_value": "line\nbreak"},
        {"timeout_seconds": 0},
        {"timeout_seconds": float("inf")},
        {"max_image_bytes": True},
        {"max_image_pixels": True},
        {"max_image_bytes": 10, "max_request_body_bytes": 9},
    ],
)
def test_external_client_config_rejects_invalid_or_unbounded_values(
    override: dict[str, object],
) -> None:
    values = {field: getattr(config(), field) for field in config().__dataclass_fields__}
    with pytest.raises(ValueError):
        make_sam3_external_client_config(**(values | override))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "transport_response, expected_code",
    [
        (MultipartResponse(500, "application/json", b"{}"), "service_failed"),
        (MultipartResponse(200, "text/plain", b"{}"), "invalid_content_type"),
        (MultipartResponse(200, "application/json", b""), "response_too_large"),
    ],
)
def test_external_client_rejects_service_status_content_type_and_empty_body(
    transport_response: MultipartResponse, expected_code: str
) -> None:
    with pytest.raises(Sam3ClientError) as captured:
        Sam3ExternalClient(config(), transport=FakeTransport(transport_response)).segment(
            work_item()
        )
    assert captured.value.code == expected_code


def _structured_error(status: int, code: object, *, retryable: object = False) -> MultipartResponse:
    body = json.dumps(
        {"error": {"code": code, "message": "remote-private-detail", "retryable": retryable}}
    ).encode()
    return MultipartResponse(status, "application/json; charset=utf-8", body)


@pytest.mark.parametrize(
    ("response", "expected_code"),
    [
        (_structured_error(504, "startup_timed_out"), "startup_timed_out"),
        (_structured_error(504, "deadline_exceeded"), "deadline_exceeded"),
        # Anything outside the allowlist, or malformed, stays the generic failure.
        (_structured_error(500, "startup_timed_out"), "service_failed"),
        (_structured_error(504, "private_code"), "service_failed"),
        (_structured_error(504, 7), "service_failed"),
        (_structured_error(504, "startup_timed_out", retryable=True), "service_failed"),
        (MultipartResponse(504, "text/plain", b"startup_timed_out"), "service_failed"),
        (MultipartResponse(504, "application/json", b"x" * 5_000), "service_failed"),
    ],
)
def test_external_client_reports_only_allowlisted_deadline_codes(
    response: MultipartResponse, expected_code: str
) -> None:
    with pytest.raises(Sam3ClientError) as captured:
        Sam3ExternalClient(config(), transport=FakeTransport(response)).segment(work_item())
    assert captured.value.code == expected_code
    assert "remote-private-detail" not in str(captured.value)


def test_external_client_rejects_oversized_response_before_json_parsing() -> None:
    bounded = make_sam3_external_client_config(
        base_url="https://sam.example:443/v1",
        authorization_value="opaque",
        max_response_bytes=4,
    )
    with pytest.raises(Sam3ClientError) as captured:
        Sam3ExternalClient(
            bounded,
            transport=FakeTransport(MultipartResponse(200, "application/json", b"{}{}{}")),
        ).segment(work_item())
    assert captured.value.code == "response_too_large"


def test_source_validation_rejects_digest_decode_and_dimension_mismatches() -> None:
    item = work_item()
    client = Sam3ExternalClient(config(), transport=FakeTransport(MultipartResponse(200, "", b"")))
    with pytest.raises(Sam3ClientError, match="digest"):
        client.segment(replace(item, image_bytes=b"different"))
    undecodable = b"not-an-image"
    undecodable_item = SamWorkItem(
        request=item.request.model_copy(
            update={"image_sha256": hashlib.sha256(undecodable).hexdigest()}
        ),
        image_bytes=undecodable,
    )
    with pytest.raises(Sam3ClientError, match="decoded"):
        client.segment(undecodable_item)
    wrong_size = SamWorkItem(
        request=item.request.model_copy(update={"image_width": 9}), image_bytes=item.image_bytes
    )
    with pytest.raises(Sam3ClientError, match="dimensions"):
        client.segment(wrong_size)


def test_external_client_rejects_pixel_cap_before_transport() -> None:
    item = work_item()
    transport = FakeTransport(MultipartResponse(500, "application/json", b"{}"))
    client = Sam3ExternalClient(
        replace(config(), max_image_pixels=11),
        transport=transport,
    )
    with pytest.raises(Sam3ClientError, match="pixel count"):
        client.segment(item)
    assert not transport.calls


def test_external_client_preserves_exif_orientation_without_loading_pixels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exif = Image.Exif()
    exif[274] = 6
    with io.BytesIO() as output:
        Image.new("RGB", (4, 3), "white").save(output, format="JPEG", exif=exif)
        data = output.getvalue()
    item = SamWorkItem(
        request=SamRequest(
            request_id="request-oriented",
            image_id="image-oriented",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=3,
            image_height=4,
            queries=(
                SamQuery(
                    query_id="query-oriented",
                    text="cup",
                    max_candidates=32,
                ),
            ),
            timeout_seconds=30.0,
        ),
        image_bytes=data,
    )
    result = SamResponse(
        request_id=item.request.request_id,
        image_id=item.request.image_id,
        results=(SamQueryResult(query_id="query-oriented", status="not_detected"),),
        provenance=SamProvenance(
            tf32={
                "requested_allow_tf32": False,
                "cuda_matmul_allow_tf32": False,
                "cudnn_allow_tf32": False,
                "cuda_matmul_fp32_tf32": False,
                "cpu_mkldnn_untouched": True,
            },
            model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
            transformers_version="5.17.0",
            device="cuda",
            dtype="bfloat16",
        ),
    )
    transport = FakeTransport(
        MultipartResponse(200, "application/json", result.model_dump_json().encode("utf-8"))
    )

    def reject_pixels(*_: object, **__: object) -> object:
        raise AssertionError("external client attempted to load or copy pixels")

    monkeypatch.setattr(Image.Image, "load", reject_pixels)
    monkeypatch.setattr(Image.Image, "copy", reject_pixels)
    monkeypatch.setattr(Image.Image, "transpose", reject_pixels)
    monkeypatch.setattr(ImageFile.ImageFile, "load", reject_pixels)
    response_value = Sam3ExternalClient(config(), transport=transport).segment(item)
    assert response_value.request_id == "request-oriented"
    assert transport.calls[0]["files"][1][1][2] == "image/jpeg"


def test_external_client_factory_threads_configured_pixel_cap(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/external-sam3.example.yaml", project_root)
    client_config = sam3_client_config_from_settings(
        resolved,
        authorization_value="opaque-test-authorization",
    )
    assert client_config.max_image_pixels == resolved.settings.segmentation.max_image_pixels


def test_media_sniffing_and_json_parser_reject_unsupported_ambiguous_payloads() -> None:
    assert _image_media(b"\xff\xd8\xffrest") == ("image/jpeg", "source.jpg")
    assert _image_media(b"RIFFxxxxWEBPrest") == ("image/webp", "source.webp")
    with pytest.raises(Sam3ClientError, match="unsupported"):
        _image_media(b"GIF89a")
    assert _parse_json_object(b'{"ok":true}') == {"ok": True}
    for payload in (b"[1]", b'{"x":NaN}', b'{"x":1,"x":2}', b"\xff"):
        with pytest.raises(Sam3ClientError, match="invalid JSON"):
            _parse_json_object(payload)


def test_response_validation_rejects_identity_order_box_and_area_violations() -> None:
    item = work_item()
    result = response(item)
    with pytest.raises(Sam3ClientError, match="identity"):
        validate_sam_response(result.model_copy(update={"image_id": "other"}), item.request)
    with pytest.raises(Sam3ClientError, match="order"):
        validate_sam_response(
            result.model_copy(
                update={"results": (result.results[0].model_copy(update={"query_id": "other"}),)}
            ),
            item.request,
        )
    candidate = result.results[0].candidates[0]
    oversized = candidate.model_copy(update={"box": PixelBox(x0=0, y0=0, x1=5, y1=3)})
    with pytest.raises(Sam3ClientError, match="exceeds"):
        validate_sam_response(
            result.model_copy(
                update={
                    "results": (result.results[0].model_copy(update={"candidates": (oversized,)}),)
                }
            ),
            item.request,
        )
    wrong_area = candidate.model_copy(update={"area_pixels": 3})
    with pytest.raises(Sam3ClientError, match="area"):
        validate_sam_response(
            result.model_copy(
                update={
                    "results": (result.results[0].model_copy(update={"candidates": (wrong_area,)}),)
                }
            ),
            item.request,
        )


class _StreamingResponse:
    def __init__(self, chunks: list[bytes]) -> None:
        self.status_code = 200
        self.headers = {"content-type": "application/json"}
        self._chunks = chunks

    def __enter__(self) -> _StreamingResponse:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def iter_bytes(self) -> list[bytes]:
        return self._chunks


class _StreamingClient:
    def __init__(self, response: _StreamingResponse | Exception) -> None:
        self.response = response
        self.closed = False

    def stream(self, *_: object, **__: object) -> _StreamingResponse:
        if isinstance(self.response, Exception):
            raise self.response
        return self.response

    def close(self) -> None:
        self.closed = True


def test_httpx_transport_bounds_streams_redacts_failures_and_closes() -> None:
    transport = _HttpxMultipartTransport()
    stream = _StreamingClient(_StreamingResponse([b"{", b"}"]))
    transport._client = stream  # type: ignore[assignment]
    result = transport.post(
        url="https://sam.example:443/v1/segment",
        headers={},
        files=(),
        timeout_seconds=1,
        max_response_bytes=2,
    )
    assert result.body == b"{}"
    transport.close()
    assert stream.closed

    oversized = _HttpxMultipartTransport()
    oversized._client = _StreamingClient(_StreamingResponse([b"123"]))  # type: ignore[assignment]
    with pytest.raises(Sam3ClientError) as captured:
        oversized.post(
            url="https://sam.example:443/v1/segment",
            headers={},
            files=(),
            timeout_seconds=1,
            max_response_bytes=2,
        )
    assert captured.value.code == "response_too_large"

    failed = _HttpxMultipartTransport()
    failed._client = _StreamingClient(OSError("private socket detail"))  # type: ignore[assignment]
    with pytest.raises(Sam3ClientError) as captured:
        failed.post(
            url="https://sam.example:443/v1/segment",
            headers={},
            files=(),
            timeout_seconds=1,
            max_response_bytes=2,
        )
    assert captured.value.code == "transport_failed"
    assert "private socket" not in str(captured.value)
