"""DINO identity client: contract against the real ``create_dino_app`` and failure modes.

The embedding backend behind the real app is a labelled in-process double (vectors derived
from the mean pixel color); retry, protocol and size cases use ``httpx.MockTransport``
doubles. Nothing here loads weights, touches CUDA or opens a socket.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from image_correction.config import GenerationAcceptanceSettings, GenerationDinoClientSettings
from image_correction.dino_artifacts import DinoError
from image_correction.dino_backend import DinoFeatures
from image_correction.dino_identity_client import (
    DINO_EMBEDDINGS_ROUTE,
    DinoIdentityClient,
    DinoIdentityClientError,
    DinoImage,
    dino_bearer_authorization,
)
from image_correction.dino_server import create_dino_app
from image_correction.dino_service import DinoService
from image_correction.dino_settings import DinoSettings
from image_correction.embedding_inputs import EmbeddingImage
from image_correction.generation_acceptance import (
    DinoMetric,
    accept_generation_candidates,
    measure_dino_metric,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from tests.config_factories import generation_acceptance_payload, generation_dino_client_payload
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    PROMPT_TAGS,
    ScriptedTransport,
    generation_candidate,
    real_verifier,
    reference_item,
    tags_ledger,
)
from tests.unit.test_dino_service import profile

KEY = "TEST_ONLY_" * 8
IDENTITY = "c" * 64
DIMENSIONS = 384
# The native-mode DINO profile needs sides that are multiples of its 14-pixel patch.
PATCH_SIZE = (28, 28)


class ColorBackend:
    """Labelled double: a pooled vector whose first three entries are the mean RGB."""

    def __init__(self, settings: DinoSettings) -> None:
        self.settings = settings
        self.encoded = 0

    async def load(self) -> None:
        from image_correction.dino_capacity import effective_dino_capacity

        self.capacity = effective_dino_capacity(
            self.settings, self.settings.device_ids, evidence_class="CPU contract double"
        )

    async def encode(self, images: Sequence[EmbeddingImage]) -> tuple[DinoFeatures, ...]:
        self.encoded += len(images)
        patch = 14
        out = []
        for item in images:
            rgb = np.asarray(item.pixels.convert("RGB"), dtype=np.float32).mean(axis=(0, 1)) / 255
            vector = np.zeros(DIMENSIONS, dtype=np.float32)
            vector[:3] = rgb + 0.01
            grid = (item.height // patch, item.width // patch)
            out.append(
                DinoFeatures(
                    vector, np.ones((grid[0] * grid[1], DIMENSIONS), dtype=np.float32), grid
                )
            )
        return tuple(out)

    async def aclose(self) -> None:
        return None


class _Chunked(httpx.AsyncByteStream):
    """A labelled streaming body: a real transport streams, so the doubles must too."""

    def __init__(self, data: bytes, chunk: int = 64) -> None:
        self._data, self._chunk = data, chunk

    async def __aiter__(self):
        for start in range(0, len(self._data), self._chunk):
            yield self._data[start : start + self._chunk]


def _resp(
    status: int,
    *,
    json: object | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    import json as jsonlib

    if json is not None:
        content = jsonlib.dumps(json).encode()
    return httpx.Response(status, headers=headers, stream=_Chunked(content or b""))


def _service(root: Path) -> tuple[DinoService, list[ColorBackend]]:
    backends: list[ColorBackend] = []

    async def factory(settings: DinoSettings, _root: Path, _device: str) -> ColorBackend:
        backend = ColorBackend(settings)
        backends.append(backend)
        return backend

    return DinoService(profile(), root, factory), backends


def _client_settings(model: str, **overrides: object) -> GenerationDinoClientSettings:
    payload = generation_dino_client_payload(model=model, **overrides)
    return GenerationDinoClientSettings.model_validate(payload)


def _png(color: str) -> DinoImage:
    from tests.unit.generation_acceptance_doubles import png_bytes

    return DinoImage("image/png", png_bytes(color, (28, 28)))


def _client(
    model: str, transport: httpx.AsyncBaseTransport, **overrides: object
) -> DinoIdentityClient:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    client = DinoIdentityClient(
        _client_settings(model, **overrides),
        authorization=dino_bearer_authorization(KEY),
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
    )
    client.slept = slept  # type: ignore[attr-defined]
    return client


def _asgi(service: DinoService, *, key: str = KEY) -> httpx.ASGITransport:
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(key))
    return httpx.ASGITransport(
        app=wrap_inbound_app(create_dino_app(service), security, bearer=True)
    )


def _ok_body(model: str, vectors: Sequence[Sequence[float]]) -> dict[str, Any]:
    return {
        "object": "list",
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": list(vector)}
            for index, vector in enumerate(vectors)
        ],
        "identity_sha256": IDENTITY,
    }


def _ok(model: str, vectors: Sequence[Sequence[float]], **headers: str) -> httpx.Response:
    base = {"x-dino-protocol": "dino-v1", "x-dino-identity": IDENTITY}
    base.update(headers)
    return _resp(200, json=_ok_body(model, vectors), headers=base)


def _mock(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


# --- contract against the real service app ----------------------------------------------


@pytest.mark.asyncio
async def test_embeds_through_the_real_app_with_the_bearer_key(tmp_path: Path) -> None:
    service, backends = _service(tmp_path)
    client = _client(service.settings.model, _asgi(service))
    result = await client.embed([_png("red"), _png("red"), _png("blue")])
    assert len(result.vectors) == 3 and all(len(item) == DIMENSIONS for item in result.vectors)
    assert result.vectors[0] == result.vectors[1] != result.vectors[2]
    assert len(result.identity_sha256) == 64
    assert backends[0].encoded == 3
    await service.close()


@pytest.mark.asyncio
async def test_wrong_service_key_is_refused_without_leaking_it(tmp_path: Path) -> None:
    service, backends = _service(tmp_path)
    client = DinoIdentityClient(
        _client_settings(service.settings.model),
        authorization=dino_bearer_authorization("OTHER_KEY_" * 8),
        ca_bundle=None,
        transport=_asgi(service),
    )
    with pytest.raises(DinoIdentityClientError) as caught:
        await client.embed([_png("red")])
    assert "OTHER_KEY_" not in str(caught.value) and KEY not in str(caught.value)
    assert "OTHER_KEY_" not in repr(client)
    assert not backends or backends[0].encoded == 0
    await service.close()


@pytest.mark.asyncio
async def test_model_mismatch_is_a_non_retried_service_error(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    client = _client("some-other-model", _asgi(service))
    with pytest.raises(DinoIdentityClientError) as caught:
        await client.embed([_png("red")])
    assert caught.value.code == "invalid_request"
    assert client.slept == []  # type: ignore[attr-defined]
    await service.close()


@pytest.mark.asyncio
async def test_measure_metric_end_to_end_is_report_only(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    client = _client(service.settings.model, _asgi(service))
    candidate = generation_candidate(0, "red", size=PATCH_SIZE)
    close = reference_item("k1", "red", ["req_a"], size=PATCH_SIZE)
    far = reference_item("k2", "blue", ["req_b"], size=PATCH_SIZE)
    metric = await measure_dino_metric(
        client, mode="report", candidate=candidate, references=[close, far]
    )
    assert metric.status == "measured", metric
    assert len(metric.cosines) == 2
    assert metric.cosines[0] == pytest.approx(1.0) and metric.cosines[1] < metric.cosines[0]
    assert metric.mean == pytest.approx(sum(metric.cosines) / 2)
    assert metric.service_identity_sha256 is not None
    await service.close()


@pytest.mark.asyncio
async def test_dino_failure_never_changes_a_verdict_driver_level(tmp_path: Path) -> None:
    # DINO-01/02: the verdict of a candidate is identical with a measured, a failed and an
    # absent DINO service; only the recorded metric differs.
    prompt, ledger = tags_ledger(PROMPT_TAGS)
    refs = (reference_item("k1", "red", [ledger.requirements[0].id], size=PATCH_SIZE),)
    settings = GenerationAcceptanceSettings.model_validate(generation_acceptance_payload())
    service, _ = _service(tmp_path)
    clients: dict[str, DinoIdentityClient | None] = {
        "measured": _client(service.settings.model, _asgi(service)),
        "failed": _client(
            service.settings.model, _mock(lambda request: _resp(500, json={})), max_attempts=1
        ),
        "absent": None,
    }
    from tests.unit.generation_acceptance_doubles import ScriptedJudge

    statuses: dict[str, tuple[FinalResultStatus, str]] = {}
    for name, dino_client in clients.items():
        result = await accept_generation_candidates(
            job_id=JOB_ID,
            ledger=ledger,
            original_prompt=prompt,
            candidates=[generation_candidate(0, "red", size=PATCH_SIZE)],
            references=refs,
            cap_reasons=(),
            settings=settings,
            verifier=real_verifier(ScriptedTransport()),
            judge=ScriptedJudge(),
            dino_client=dino_client,
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
        )
        statuses[name] = (result.best.status, result.best.dino.status)
    assert statuses == {
        "measured": (FinalResultStatus.PASSED_AUTOMATED_CHECKS, "measured"),
        "failed": (FinalResultStatus.PASSED_AUTOMATED_CHECKS, "unavailable"),
        "absent": (FinalResultStatus.PASSED_AUTOMATED_CHECKS, "not_configured"),
    }
    await service.close()


@pytest.mark.asyncio
async def test_metric_statuses_without_a_service() -> None:
    candidate = generation_candidate(0, "red")
    refs = [reference_item("k1", "red", ["req_a"])]
    assert (
        await measure_dino_metric(None, mode="off", candidate=candidate, references=refs)
    ).status == "off"
    assert (
        await measure_dino_metric(None, mode="report", candidate=candidate, references=refs)
    ).status == "not_configured"
    client = _client("m", _mock(lambda request: _ok("m", [[1.0]])))
    assert (
        await measure_dino_metric(client, mode="report", candidate=candidate, references=[])
    ).status == "no_references"
    with pytest.raises(Exception, match="identity_metric_mode_invalid"):
        await measure_dino_metric(client, mode="gate", candidate=candidate, references=refs)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_zero_norm_vectors_make_the_metric_unavailable_not_a_number() -> None:
    client = _client("m", _mock(lambda request: _ok("m", [[0.0, 0.0], [1.0, 0.0]])))
    metric = await measure_dino_metric(
        client,
        mode="report",
        candidate=generation_candidate(0, "red"),
        references=[reference_item("k1", "red", ["req_a"])],
    )
    assert metric == DinoMetric(status="unavailable", cause="non_finite_cosine")


# --- request shape and retry policy ------------------------------------------------------


@pytest.mark.asyncio
async def test_request_is_the_dino_v1_pooled_float_contract_with_the_bearer_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok("m", [[1.0, 0.0], [0.0, 1.0]])

    await _client("m", _mock(handler)).embed([_png("red"), _png("blue")])
    request = seen[0]
    body = json.loads(request.content)
    assert request.method == "POST" and request.url.path == DINO_EMBEDDINGS_ROUTE
    assert request.headers["authorization"] == "Bearer " + KEY
    assert request.headers["accept-encoding"] == "identity"
    assert body["model"] == "m" and body["encoding_format"] == "float"
    assert body["output_format"] == "pooled"
    assert len(body["input"]) == 2 and all(
        item.startswith("data:image/png;base64,") for item in body["input"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 502, 503, 504])
async def test_retryable_statuses_are_retried_within_max_attempts(status: int) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return _resp(status, json={"error": {"code": "service_busy"}})
        return _ok("m", [[1.0]])

    client = _client("m", _mock(handler), max_attempts=3, retry_backoff_seconds=0.25)
    assert (await client.embed([_png("red")])).vectors == ((1.0,),)
    assert calls["n"] == 2 and client.slept == [0.25]  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_exhausted_attempts_report_the_last_service_code() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(503, json={"error": {"code": "service_busy"}})

    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(handler), max_attempts=3).embed([_png("red")])
    assert caught.value.code == "service_busy" and calls["n"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422, 500])
async def test_other_statuses_are_not_retried(status: int) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(status, json={"error": {"code": "invalid_request"}})

    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(handler), max_attempts=3).embed([_png("red")])
    assert caught.value.code == "invalid_request" and calls["n"] == 1


@pytest.mark.asyncio
async def test_transport_errors_are_retried_then_reported_as_unavailable() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(handler), max_attempts=2).embed([_png("red")])
    assert caught.value.code == "dino_unavailable" and calls["n"] == 2


@pytest.mark.asyncio
async def test_error_body_that_is_not_a_known_shape_becomes_a_fixed_code() -> None:
    for content in (
        b"<html>boom</html>",
        b'{"error":{"code":"Bad Code!"}}',
        b'{"error":"x"}',
        b"[]",
    ):
        transport = _mock(lambda request, c=content: _resp(400, content=c))
        with pytest.raises(DinoIdentityClientError) as caught:
            await _client("m", transport).embed([_png("red")])
        assert caught.value.code == "dino_error"


@pytest.mark.asyncio
async def test_total_deadline_stops_retrying() -> None:
    clock = {"now": 0.0}

    def monotonic() -> float:
        return clock["now"]

    async def sleep(seconds: float) -> None:
        clock["now"] += 100.0

    def handler(request: httpx.Request) -> httpx.Response:
        clock["now"] += 1.0
        return _resp(503, json={"error": {"code": "service_busy"}})

    client = DinoIdentityClient(
        _client_settings(
            "m", max_attempts=5, total_deadline_seconds=30.0, retry_backoff_seconds=0.5
        ),
        authorization=dino_bearer_authorization(KEY),
        ca_bundle=None,
        transport=_mock(handler),
        monotonic=monotonic,
        sleep=sleep,
    )
    with pytest.raises(DinoIdentityClientError) as caught:
        await client.embed([_png("red")])
    assert caught.value.code == "deadline_exceeded"


@pytest.mark.asyncio
async def test_redirects_are_never_followed() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(307, headers={"location": "http://evil.example/v1/embeddings"})

    with pytest.raises(DinoIdentityClientError):
        await _client("m", _mock(handler)).embed([_png("red")])
    assert calls["n"] == 1


# --- response validation -----------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"x-dino-protocol": "dino-v2"}, "protocol_mismatch"),
        ({"x-dino-identity": "short"}, "protocol_mismatch"),
        ({"x-dino-identity": "G" * 64}, "protocol_mismatch"),
    ],
)
async def test_protocol_and_identity_headers_are_required(
    headers: dict[str, str], code: str
) -> None:
    transport = _mock(lambda request: _ok("m", [[1.0]], **headers))
    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", transport).embed([_png("red")])
    assert caught.value.code == code


@pytest.mark.asyncio
async def test_missing_protocol_header_is_refused() -> None:
    response = _resp(200, json=_ok_body("m", [[1.0]]), headers={"x-dino-identity": IDENTITY})
    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(lambda request: response)).embed([_png("red")])
    assert caught.value.code == "protocol_mismatch"


@pytest.mark.asyncio
async def test_oversize_response_is_refused_while_streaming_and_by_content_length() -> None:
    big = _ok("m", [[0.5] * 200])
    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(lambda request: big), max_response_bytes=1024).embed([_png("red")])
    assert caught.value.code == "response_too_large"
    declared = _resp(
        200,
        content=b"{}",
        headers={
            "x-dino-protocol": "dino-v1",
            "x-dino-identity": IDENTITY,
            "content-length": "999999999",
        },
    )
    with pytest.raises(DinoIdentityClientError) as caught2:
        await _client("m", _mock(lambda request: declared), max_response_bytes=1024).embed(
            [_png("red")]
        )
    assert caught2.value.code == "response_too_large"


def _raw_ok(raw: bytes) -> httpx.Response:
    return _resp(
        200, content=raw, headers={"x-dino-protocol": "dino-v1", "x-dino-identity": IDENTITY}
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        b'{"object":"list","model":"m","data":[]}',
        b'{"object":"other","model":"m","data":[{"object":"embedding","index":0,"embedding":[1.0]}]}',
        b'{"object":"list","model":"x","data":[{"object":"embedding","index":0,"embedding":[1.0]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":1,"embedding":[1.0]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":true,"embedding":[1.0]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":[]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":"abc"}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":[NaN]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":[Infinity]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":[true]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":["1"]}]}',
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":[1e999]}]}',
    ],
)
async def test_malformed_response_bodies_are_refused(raw: bytes) -> None:
    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(lambda request: _raw_ok(raw))).embed([_png("red")])
    assert caught.value.code == "response_invalid"


@pytest.mark.asyncio
async def test_duplicate_index_wrong_count_and_ragged_dimensions_are_refused() -> None:
    duplicate = {
        "object": "list",
        "model": "m",
        "data": [
            {"object": "embedding", "index": 0, "embedding": [1.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0]},
        ],
    }
    ragged = _ok_body("m", [[1.0], [1.0, 2.0]])
    for body, images in ((duplicate, 2), (ragged, 2), (_ok_body("m", [[1.0]]), 2)):
        transport = _mock(lambda request, b=body: _raw_ok(json.dumps(b).encode()))
        with pytest.raises(DinoIdentityClientError) as caught:
            await _client("m", transport).embed([_png("red")] * images)
        assert caught.value.code == "response_invalid"


@pytest.mark.asyncio
async def test_out_of_order_indexes_are_returned_in_request_order() -> None:
    body = {
        "object": "list",
        "model": "m",
        "data": [
            {"object": "embedding", "index": 1, "embedding": [0.0, 1.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0, 0.0]},
        ],
    }
    result = await _client("m", _mock(lambda request: _raw_ok(json.dumps(body).encode()))).embed(
        [_png("red"), _png("blue")]
    )
    assert result.vectors == ((1.0, 0.0), (0.0, 1.0))


# --- construction guards -----------------------------------------------------------------


def test_authorization_and_image_inputs_are_validated() -> None:
    for bad in ("", "has space", "tab\t", "unié", "bad;char", 3):
        with pytest.raises(DinoIdentityClientError) as caught:
            dino_bearer_authorization(bad)  # type: ignore[arg-type]
        assert caught.value.code == "service_key_invalid"
    assert dino_bearer_authorization("abc-._~+/=") == b"Bearer abc-._~+/="
    settings = _client_settings("m")
    for bad_auth in (b"Basic abc", "Bearer abc"):
        with pytest.raises(ValueError, match="Bearer"):
            DinoIdentityClient(settings, authorization=bad_auth, ca_bundle=None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        DinoIdentityClient(object(), authorization=b"Bearer x", ca_bundle=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="media type"):
        DinoImage("image/gif", b"x")
    with pytest.raises(ValueError, match="bytes"):
        DinoImage("image/png", b"")
    with pytest.raises(ValueError, match="bytes"):
        DinoImage("image/png", bytearray(b"x"))  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_empty_or_foreign_image_lists_are_refused_before_any_request() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _ok("m", [[1.0]])

    client = _client("m", _mock(handler))
    for bad in ([], [object()]):
        with pytest.raises(DinoIdentityClientError) as caught:
            await client.embed(bad)  # type: ignore[arg-type]
        assert caught.value.code == "request_invalid"
    assert calls["n"] == 0


def test_error_code_grammar_is_enforced() -> None:
    assert DinoIdentityClientError("Not A Code").code == "dino_error"
    assert DinoIdentityClientError("service_busy").code == "service_busy"


def test_real_service_error_codes_pass_the_client_grammar() -> None:
    for code in ("invalid_request", "service_busy", "service_closed", "modality_not_supported"):
        assert DinoIdentityClientError(code).code == code
    assert issubclass(DinoError, Exception)


@pytest.mark.asyncio
async def test_concurrent_embeds_use_independent_http_clients() -> None:
    gate = asyncio.Event()
    active = {"n": 0, "max": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        active["n"] += 1
        active["max"] = max(active["max"], active["n"])
        await gate.wait()
        active["n"] -= 1
        return _ok("m", [[1.0]])

    client = _client("m", _mock(handler))  # type: ignore[arg-type]
    tasks = [asyncio.create_task(client.embed([_png("red")])) for _ in range(3)]
    await asyncio.sleep(0.05)
    gate.set()
    results = await asyncio.gather(*tasks)
    assert active["max"] == 3 and all(item.vectors == ((1.0,),) for item in results)
