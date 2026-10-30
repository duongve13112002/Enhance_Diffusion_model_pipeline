"""DINO identity client: contract against the real ``create_dino_app`` and failure modes.

The embedding backend behind the real app is a labelled in-process double (vectors derived
from the mean pixel color); retry, protocol and size cases use ``httpx.MockTransport``
doubles. Nothing here loads weights, touches CUDA or opens a socket.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import math
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from pydantic import ValidationError

from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationDinoClientSettings,
    ResolvedRuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.dino_artifacts import DinoError
from image_correction.dino_backend import DinoFeatures
from image_correction.dino_identity_client import (
    DINO_EMBEDDINGS_ROUTE,
    DinoIdentityClient,
    DinoIdentityClientError,
    DinoImage,
    dino_bearer_authorization,
    dino_identity_client_from_settings,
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
from image_correction.paths import ProjectPaths
from image_correction.result_gate import FinalResultStatus
from image_correction.secrets import LoadedSecret, SecretLoadError
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from tests.config_factories import (
    endpoint_dispatch_payload,
    generation_acceptance_payload,
    generation_dino_client_payload,
)
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    PROMPT_TAGS,
    ScriptedTransport,
    generation_candidate,
    real_verifier,
    reference_item,
    tags_ledger,
)
from tests.unit.test_dino_service import profile
from tests.unit.wp12_tls_material import new_authority, pem_certificate, write_owned

ROOT = Path(__file__).resolve().parents[2]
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
    model: str,
    transport: httpx.AsyncBaseTransport,
    *,
    monotonic: Callable[[], float] | None = None,
    **overrides: object,
) -> DinoIdentityClient:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    clock = {} if monotonic is None else {"monotonic": monotonic}
    client = DinoIdentityClient(
        _client_settings(model, **overrides),
        authorization=dino_bearer_authorization(KEY),
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
        **clock,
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
            count_gate=LISTED_GATE,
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
        await measure_dino_metric(
            client,
            mode="gate",
            candidate=candidate,
            references=refs,  # type: ignore[arg-type]
        )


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
@pytest.mark.parametrize("status", [429, 503])
async def test_refusals_before_start_are_retried_within_max_attempts(status: int) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return _resp(status, json={"error": {"code": "service_busy"}})
        return _ok("m", [[1.0]])

    # A frozen clock keeps the pause (backoff minus time since the failure) exact; a real
    # monotonic clock moves by microseconds on Linux.
    client = _client(
        "m",
        _mock(handler),
        monotonic=lambda: 1000.0,
        max_attempts=3,
        retry_backoff_seconds=0.25,
    )
    assert (await client.embed([_png("red")])).vectors == ((1.0,),)
    assert calls["n"] == 2 and client.slept == [0.25]  # type: ignore[attr-defined]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [502, 504])
async def test_a_gateway_answer_is_retried_on_a_lone_endpoint_up_to_the_profile_total(
    status: int,
) -> None:
    # 502/504 may follow work, so they are ambiguous; the DINO call is idempotent and unpaid, so
    # a one-entry list is tried again until dispatch.max_endpoint_attempts is used (the
    # pre-S3 contract, no source cap: decision 315).
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(status, json={"error": {"code": "service_busy"}})

    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(handler), max_attempts=4).embed([_png("red")])
    assert caught.value.code == "service_busy" and calls["n"] == 4

    recovered = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        recovered["n"] += 1
        if recovered["n"] <= 3:
            return _resp(status, json={"error": {"code": "service_busy"}})
        return _ok("m", [[1.0]])

    client = _client(
        "m",
        _mock(flaky),
        monotonic=lambda: 1000.0,
        max_attempts=4,
        retry_backoff_seconds=0.25,
    )
    assert (await client.embed([_png("red")])).vectors == ((1.0,),)
    assert recovered["n"] == 4 and client.slept == [0.25] * 3  # type: ignore[attr-defined]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [httpx.ReadTimeout("slow"), httpx.ReadError("reset"), httpx.WriteTimeout("body")],
)
async def test_a_lost_reply_is_retried_on_a_lone_endpoint_up_to_the_profile_total(
    error: httpx.TransportError,
) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 4:
            raise type(error)(str(error), request=request)
        return _ok("m", [[1.0]])

    client = _client("m", _mock(handler), max_attempts=4)
    assert (await client.embed([_png("red")])).vectors == ((1.0,),)
    assert calls["n"] == 4

    always = {"n": 0}

    def never(request: httpx.Request) -> httpx.Response:
        always["n"] += 1
        raise type(error)(str(error), request=request)

    with pytest.raises(DinoIdentityClientError) as caught:
        await _client("m", _mock(never), max_attempts=3).embed([_png("red")])
    assert caught.value.code == "dino_unavailable" and always["n"] == 3


@pytest.mark.asyncio
async def test_a_connect_timeout_is_a_failed_connect_that_proves_nothing_was_sent() -> None:
    # F8: ConnectTimeout is raised by httpcore only while the connection opens, before any
    # request byte is written, so DINO, SAM 3 and the SDK dispatcher all say ``not_sent``.
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectTimeout("black hole", request=request)

    client = _client("m", _mock(handler), max_attempts=3)
    with pytest.raises(DinoIdentityClientError):
        await client.embed([_png("red")])
    assert calls["n"] == 3
    slot = next(iter(client._pool._slots.values()))  # type: ignore[attr-defined]
    assert slot.in_flight == 0


@pytest.mark.asyncio
async def test_a_cancelled_backoff_pause_releases_the_endpoint_slot() -> None:
    # F4: the reservation made by the send step is released when the backoff sleep is
    # cancelled, otherwise the pool would see a permanently busy endpoint.
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(502, json={"error": {"code": "service_busy"}})

    client = _client("m", _mock(handler), max_attempts=4, retry_backoff_seconds=0.5)

    async def cancelled(seconds: float) -> None:
        raise asyncio.CancelledError

    client._sleep = cancelled  # type: ignore[attr-defined]
    with pytest.raises(asyncio.CancelledError):
        await client.embed([_png("red")])
    slot = next(iter(client._pool._slots.values()))  # type: ignore[attr-defined]
    assert calls["n"] == 1 and slot.in_flight == 0 and slot.sent_since_reading == 0


@pytest.mark.asyncio
async def test_a_cancelled_probe_frees_the_probe_slot_without_judging_the_endpoint() -> None:
    # D3 (mutant B3 for DINO): two endpoints with readings, so the first step is a probe. A
    # caller cancelled inside it leaves nothing marked as probing and no cooldown.
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise asyncio.CancelledError

    client = _client(
        "m",
        _mock(handler),
        endpoints=[{"url": "https://a.example:8443"}, {"url": "https://b.example:8443"}],
        dispatch=endpoint_dispatch_payload(
            readings="service_signals", idempotent=True, max_endpoint_attempts=3
        ),
        allow_remote_endpoint=True,
    )
    with pytest.raises(asyncio.CancelledError):
        await client.embed([_png("red")])
    slots = list(client._pool._slots.values())  # type: ignore[attr-defined]
    assert calls["n"] == 1 and len(slots) == 2
    assert all(not s.probing and s.cooldown_until == 0.0 and s.in_flight == 0 for s in slots)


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
        (
            b'{"object":"other","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":[1.0]}]}'
        ),
        (
            b'{"object":"list","model":"x",'
            b'"data":[{"object":"embedding","index":0,"embedding":[1.0]}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":1,"embedding":[1.0]}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":true,"embedding":[1.0]}]}'
        ),
        b'{"object":"list","model":"m","data":[{"object":"embedding","index":0,"embedding":[]}]}',
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":"abc"}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":[NaN]}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":[Infinity]}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":[true]}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":["1"]}]}'
        ),
        (
            b'{"object":"list","model":"m",'
            b'"data":[{"object":"embedding","index":0,"embedding":[1e999]}]}'
        ),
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
            DinoIdentityClient(
                settings,
                authorization=bad_auth,  # type: ignore[arg-type]
                ca_bundle=None,
            )
    with pytest.raises(TypeError):
        DinoIdentityClient(
            object(),  # type: ignore[arg-type]
            authorization=b"Bearer x",
            ca_bundle=None,
        )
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


# --- a2 F-02: the whole call is bounded by one wall-clock deadline -----------------------


class _Trickle(httpx.AsyncByteStream):
    """A labelled slow peer: one byte per ``delay`` seconds, so each chunk is on time."""

    def __init__(self, chunks: int, delay: float) -> None:
        self._chunks, self._delay = chunks, delay

    async def __aiter__(self):
        for _ in range(self._chunks):
            await asyncio.sleep(self._delay)
            yield b" "


def _trickling(status: int = 200) -> httpx.Response:
    headers = {"x-dino-protocol": "dino-v1", "x-dino-identity": IDENTITY} if status == 200 else {}
    return httpx.Response(status, headers=headers, stream=_Trickle(10, 0.2))


def _timed_client(**overrides: object) -> DinoIdentityClient:
    values: dict[str, object] = {
        "total_deadline_seconds": 0.5,
        "read_timeout_seconds": 0.4,
        "connect_timeout_seconds": 0.4,
        "max_attempts": 1,
        "retry_backoff_seconds": 0.0,
    }
    values.update(overrides)
    return DinoIdentityClient(
        _client_settings("m", **values),
        authorization=dino_bearer_authorization(KEY),
        ca_bundle=None,
        transport=_mock(lambda request: _trickling()),
    )


@pytest.mark.asyncio
async def test_f02_a_peer_that_trickles_its_body_cannot_outlive_the_total_deadline() -> None:
    # Every chunk arrives within the read timeout, so only a whole-call bound can stop it;
    # the reviewer reproduced 2.06 s against a 0.5 s deadline before the bound existed.
    started = time.monotonic()
    with pytest.raises(DinoIdentityClientError) as caught:
        await _timed_client().embed([_png("red")])
    elapsed = time.monotonic() - started
    assert caught.value.code == "deadline_exceeded"
    assert elapsed < 1.2


@pytest.mark.asyncio
async def test_f02_the_job_deadline_ends_the_call_before_the_clients_own_deadline() -> None:
    client = _timed_client(total_deadline_seconds=30.0, read_timeout_seconds=30.0)
    started = time.monotonic()
    with pytest.raises(DinoIdentityClientError) as caught:
        await client.embed([_png("red")], deadline_monotonic=time.monotonic() + 0.3)
    assert caught.value.code == "deadline_exceeded"
    assert time.monotonic() - started < 1.2


@pytest.mark.asyncio
async def test_f02_an_expired_job_deadline_sends_no_request() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _ok("m", [[1.0]])

    client = _client("m", _mock(handler))
    for deadline in (time.monotonic() - 1.0, time.monotonic()):
        with pytest.raises(DinoIdentityClientError) as caught:
            await client.embed([_png("red")], deadline_monotonic=deadline)
        assert caught.value.code == "deadline_exceeded"
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_f02_a_slow_error_body_is_bounded_by_the_deadline_too() -> None:
    client = DinoIdentityClient(
        _client_settings(
            "m",
            total_deadline_seconds=0.5,
            read_timeout_seconds=0.4,
            connect_timeout_seconds=0.4,
            max_attempts=1,
            retry_backoff_seconds=0.0,
        ),
        authorization=dino_bearer_authorization(KEY),
        ca_bundle=None,
        transport=_mock(lambda request: _trickling(503)),
    )
    started = time.monotonic()
    with pytest.raises(DinoIdentityClientError) as caught:
        await client.embed([_png("red")])
    assert caught.value.code == "deadline_exceeded"
    assert time.monotonic() - started < 1.2


@pytest.mark.asyncio
async def test_f02_a_job_deadline_that_is_not_a_number_is_refused() -> None:
    client = _client("m", _mock(lambda request: _ok("m", [[1.0]])))
    for bad in (math.nan, math.inf, "soon", True):
        with pytest.raises(DinoIdentityClientError) as caught:
            await client.embed([_png("red")], deadline_monotonic=bad)  # type: ignore[arg-type]
        assert caught.value.code == "request_invalid"


@pytest.mark.asyncio
async def test_f02_a_fast_answer_inside_the_deadline_still_succeeds() -> None:
    client = _client("m", _mock(lambda request: _ok("m", [[1.0, 0.0]])))
    result = await client.embed([_png("red")], deadline_monotonic=time.monotonic() + 30.0)
    assert result.vectors == ((1.0, 0.0),)


class _RecordingClient:
    """A labelled double of ``DinoIdentityClient`` that records the deadline it is given."""

    def __init__(self) -> None:
        self.deadlines: list[float | None] = []

    async def embed(
        self, images: Sequence[DinoImage], *, deadline_monotonic: float | None = None
    ) -> object:
        self.deadlines.append(deadline_monotonic)
        raise DinoIdentityClientError("service_busy")


@pytest.mark.asyncio
async def test_f02_the_job_deadline_flows_from_the_driver_into_the_dino_step() -> None:
    prompt, ledger = tags_ledger(PROMPT_TAGS)
    refs = (reference_item("k1", "red", [ledger.requirements[0].id]),)
    recorder = _RecordingClient()
    deadline = time.monotonic() + 600.0
    from tests.unit.generation_acceptance_doubles import ScriptedJudge

    result = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=ledger,
        original_prompt=prompt,
        candidates=[generation_candidate(0, "red"), generation_candidate(1, "green")],
        references=refs,
        cap_reasons=(),
        settings=GenerationAcceptanceSettings.model_validate(generation_acceptance_payload()),
        verifier=real_verifier(ScriptedTransport()),
        judge=ScriptedJudge(),
        dino_client=recorder,  # type: ignore[arg-type]
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        max_identity_references_per_call=4,
        max_identity_extra_calls=0,
        deadline_monotonic=deadline,
        count_gate=LISTED_GATE,
    )
    assert recorder.deadlines == [deadline, deadline]
    assert all(
        item.dino == DinoMetric(status="unavailable", cause="service_busy")
        for item in result.ranked
    )
    assert result.automatic_passes == (0, 1)


@pytest.mark.asyncio
async def test_f02_an_expired_job_deadline_makes_the_metric_unavailable_not_a_verdict_change() -> (
    None
):
    client = _client("m", _mock(lambda request: _ok("m", [[1.0], [1.0]])))
    metric = await measure_dino_metric(
        client,
        mode="report",
        candidate=generation_candidate(0, "red"),
        references=[reference_item("k1", "red", ["req_a"])],
        deadline_monotonic=time.monotonic() - 1.0,
    )
    assert metric == DinoMetric(status="unavailable", cause="deadline_exceeded")


# --- a2 F-04: dino.api_key_file and dino.tls_ca_bundle_file are consumed ------------------


def _resolved_with(tmp_path: Path, **dino_overrides: object) -> ResolvedRuntimeSettings:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    pipeline = base.settings.generation_pipeline
    assert pipeline is not None
    acceptance = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(dino=generation_dino_client_payload(**dino_overrides))
    )
    settings = base.settings.model_copy(
        update={"generation_pipeline": pipeline.model_copy(update={"acceptance": acceptance})}
    )
    return dataclasses.replace(base, settings=settings, project_paths=ProjectPaths(tmp_path))


def test_f04_no_dino_block_builds_no_client() -> None:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    assert dino_identity_client_from_settings(base) is None


@pytest.mark.asyncio
async def test_f04_the_factory_sends_the_configured_key_model_and_url(tmp_path: Path) -> None:
    resolved = _resolved_with(
        tmp_path,
        api_key_file=".secrets/other-dino.key",
        model="dino-other-model",
        base_url="http://127.0.0.1:9123",
        max_attempts=1,
    )
    asked: list[str] = []
    seen: list[httpx.Request] = []

    def read_service_key(path: str) -> str:
        asked.append(path)
        return "TEST_ONLY_factory_key"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok("dino-other-model", [[1.0, 0.0]])

    client = dino_identity_client_from_settings(
        resolved, read_service_key=read_service_key, transport=_mock(handler)
    )
    assert client is not None
    assert asked == [".secrets/other-dino.key"]
    result = await client.embed([_png("red")])
    assert result.vectors == ((1.0, 0.0),)
    assert str(seen[0].url) == "http://127.0.0.1:9123/v1/embeddings"
    assert seen[0].headers["authorization"] == "Bearer TEST_ONLY_factory_key"
    assert json.loads(seen[0].content)["model"] == "dino-other-model"
    assert "TEST_ONLY_factory_key" not in repr(client)


def test_f04_a_key_that_cannot_be_read_or_used_is_a_fixed_setup_error(tmp_path: Path) -> None:
    resolved = _resolved_with(tmp_path)

    def unreadable(path: str) -> str:
        raise SecretLoadError()

    with pytest.raises(DinoIdentityClientError) as missing:
        dino_identity_client_from_settings(resolved, read_service_key=unreadable)
    assert missing.value.code == "service_key_unavailable"
    # The strict project loader, on a project that has no such key file.
    with pytest.raises(DinoIdentityClientError) as absent:
        dino_identity_client_from_settings(resolved)
    assert absent.value.code == "service_key_unavailable"
    with pytest.raises(DinoIdentityClientError) as invalid:
        dino_identity_client_from_settings(resolved, read_service_key=lambda path: "has space key")
    assert invalid.value.code == "service_key_invalid"
    assert "has space key" not in str(invalid.value)


def test_f04_the_ca_bundle_is_resolved_inside_the_project_or_refused(tmp_path: Path) -> None:
    write_owned(tmp_path, ".cache/dino-ca.pem", pem_certificate(new_authority("dino test CA")))
    write_owned(tmp_path, ".cache/garbage.pem", b"not a certificate")
    remote = {"base_url": "https://dino.example.org:9443", "allow_remote_endpoint": True}
    good = dino_identity_client_from_settings(
        _resolved_with(tmp_path, tls_ca_bundle_file="./.cache/dino-ca.pem", **remote),
        read_service_key=lambda path: "TEST_ONLY_factory_key",
    )
    assert good is not None
    assert good._ca_bundle == (tmp_path / ".cache" / "dino-ca.pem").resolve()
    for name in ("./.cache/garbage.pem", "./.cache/absent.pem"):
        with pytest.raises(DinoIdentityClientError) as caught:
            dino_identity_client_from_settings(
                _resolved_with(tmp_path, tls_ca_bundle_file=name, **remote),
                read_service_key=lambda path: "TEST_ONLY_factory_key",
            )
        assert caught.value.code == "tls_ca_bundle_unavailable"
    with pytest.raises(ValidationError):
        _resolved_with(tmp_path, tls_ca_bundle_file="../outside.pem", **remote)


def test_f04_the_key_path_is_registered_with_the_resolved_credentials() -> None:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    assert "generation_dino_service" not in base.credential_paths
    pipeline = base.settings.generation_pipeline
    assert pipeline is not None
    acceptance = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(
            dino=generation_dino_client_payload(api_key_file=".secrets/other-dino.key")
        )
    )
    settings = base.settings.model_copy(
        update={"generation_pipeline": pipeline.model_copy(update={"acceptance": acceptance})}
    )
    resolved = resolve_runtime_settings(settings, ROOT)
    assert resolved.credential_paths["generation_dino_service"].name == "other-dino.key"
    assert resolved.credential_paths["generation_dino_service"].parent.name == ".secrets"
