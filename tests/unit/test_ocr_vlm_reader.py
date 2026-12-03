"""The VLM reader backend against a labelled in-process HTTP double (never a real VLM).

The double (``httpx.MockTransport``) proves request shape, bounds, slot handling, error
mapping and cleanup; reader quality against ground truth is the O4 live measurement.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import yaml
from PIL import Image

from image_correction import ocr_vlm_reader as reader
from image_correction.config import ConfigurationError
from image_correction.ocr_contracts import OcrError
from image_correction.ocr_image import PreparedImage
from image_correction.ocr_settings import OcrSettings, load_ocr_service_settings
from image_correction.vlm_runtime import runtime_adapter

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configs/services/ocr-vlm-8gb.example.yaml"
GROUNDED = json.dumps([{"bbox_2d": [100, 200, 500, 600], "text_content": "SALE"}])


def settings(**changes: Any) -> OcrSettings:
    raw = yaml.safe_load(PROFILE.read_text("utf-8"))["ocr"]
    for dotted, value in changes.items():
        target = raw
        *parents, leaf = dotted.split("__")
        for key in parents:
            target = target[key]
        target[leaf] = value
    return OcrSettings.model_validate(raw)


def prepared(side: int = 8) -> PreparedImage:
    buffer = io.BytesIO()
    Image.new("RGB", (side, side), (10, 20, 30)).save(buffer, format="PNG")
    return PreparedImage(
        original=(side, side),
        reader_input=(side, side),
        frame=cast(Any, None),
        png=buffer.getvalue(),
        sha256="0" * 64,
    )


class Body(httpx.AsyncByteStream):
    """A response body that is still unread, as a real socket delivers it."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._data


def streamed_response(data: bytes, status: int = 200) -> httpx.Response:
    return httpx.Response(status, headers={"content-length": str(len(data))}, stream=Body(data))


def chat(content: str = GROUNDED, finish: str = "stop") -> httpx.Response:
    body = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    return streamed_response(json.dumps(body).encode())


def backend(
    handler: Callable[[httpx.Request], Any],
    *,
    authorization: bytes | None = None,
    **changes: Any,
) -> reader.VlmReaderBackend:
    return reader.VlmReaderBackend(
        settings(**changes),
        authorization=authorization,
        ca_bundle=None,
        transport=httpx.MockTransport(handler),
    )


async def started(instance: reader.VlmReaderBackend) -> reader.VlmReaderBackend:
    await instance.start()
    return instance


async def run(instance: reader.VlmReaderBackend, count: int = 1, **kwargs: Any) -> list[Any]:
    options = {"timeout": 30.0, "wait_seconds": 5.0} | kwargs
    return await instance.run([prepared() for _ in range(count)], **options)


async def failure(instance: reader.VlmReaderBackend, **kwargs: Any) -> str:
    with pytest.raises(OcrError) as caught:
        await run(instance, **kwargs)
    return caught.value.code


def test_request_is_one_user_message_image_first_with_only_documented_fields() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions" and request.method == "POST"
        seen.append(json.loads(request.content))
        return chat()

    async def go() -> list[Any]:
        return await run(await started(backend(handler)))

    assert asyncio.run(go()) == [{"text": GROUNDED, "finish_reason": "stop"}]
    body = seen[0]
    config = settings().vlm
    assert config is not None
    assert set(body) == {
        "model",
        "temperature",
        "max_tokens",
        "chat_template_kwargs",
        "messages",
    }
    assert body["model"] == config.model_alias and body["max_tokens"] == config.max_output_tokens
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    (message,) = body["messages"]
    assert message["role"] == "user"
    image_part, text_part = message["content"]
    assert text_part == {"type": "text", "text": config.prompt}
    prefix = "data:image/png;base64,"
    assert image_part["image_url"]["url"].startswith(prefix)
    sent = base64.b64decode(image_part["image_url"]["url"][len(prefix) :])
    assert sent == prepared().png


def test_request_values_come_from_the_profile_and_the_runtime_names_the_token_field() -> None:
    config = reader.chat_request_body(
        cast(
            Any, settings(vlm__runtime="vllm", vlm__temperature=0.5, vlm__max_output_tokens=7).vlm
        ),
        prepared(),
    )
    body = json.loads(config)
    assert runtime_adapter("vllm").max_tokens_field == "max_completion_tokens"
    assert body["max_completion_tokens"] == 7 and "max_tokens" not in body
    assert body["temperature"] == 0.5


def test_the_key_goes_only_into_the_authorization_header() -> None:
    headers: list[httpx.Headers] = []

    def handler(request: httpx.Request) -> httpx.Response:
        headers.append(request.headers)
        return chat()

    async def go() -> None:
        await run(await started(backend(handler, authorization=b"Bearer sekret123")))
        await run(await started(backend(handler)))

    asyncio.run(go())
    assert headers[0]["authorization"] == "Bearer sekret123"
    assert "authorization" not in headers[1]
    assert headers[0]["accept-encoding"] == "identity"
    instance = backend(handler, authorization=b"Bearer sekret123")
    assert "sekret123" not in repr(instance)


def test_a_batch_is_read_in_order_on_one_slot() -> None:
    order: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        order.append(len(order))
        return chat(json.dumps([{"bbox_2d": [0, 0, 1, 1], "text_content": f"n{len(order)}"}]))

    async def go() -> tuple[list[Any], dict[str, Any]]:
        instance = await started(backend(handler))
        replies = await run(instance, 3)
        return replies, instance.snapshot()

    replies, snapshot = asyncio.run(go())
    assert [json.loads(r["text"])[0]["text_content"] for r in replies] == ["n1", "n2", "n3"]
    assert snapshot["upstream_calls"] == 3 and snapshot["slots_busy"] == 0


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, "service_busy"),
        (503, "service_busy"),
        (400, "reader_failed"),
        (401, "reader_failed"),
        (500, "reader_failed"),
        (502, "reader_failed"),
    ],
)
def test_upstream_statuses_map_to_fixed_codes_without_a_retry(status: int, code: str) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, text="secret upstream text")

    async def go() -> tuple[str, dict[str, Any]]:
        instance = await started(backend(handler))
        return await failure(instance), instance.snapshot()

    got, snapshot = asyncio.run(go())
    assert got == code and calls == [1]
    assert snapshot["upstream_failures"] == 1 and snapshot["slots_busy"] == 0


def test_a_transport_failure_is_reader_failed_and_the_slot_returns() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused for sekret")

    async def go() -> tuple[str, OcrError]:
        instance = await started(backend(handler))
        code = await failure(instance)
        with pytest.raises(OcrError) as again:
            await run(instance)
        return code, again.value

    code, again = asyncio.run(go())
    assert code == "reader_failed" and "sekret" not in str(again)


def test_a_slow_upstream_hits_the_call_timeout() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return chat()

    async def go() -> str:
        return await failure(
            await started(
                backend(handler, vlm__call_timeout_seconds=0.05, vlm__connect_timeout_seconds=0.01)
            )
        )

    assert asyncio.run(go()) == "request_timeout"


def test_the_batch_deadline_is_enforced_before_any_call() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return chat()

    async def go() -> str:
        return await failure(await started(backend(handler)), timeout=0.0)

    assert asyncio.run(go()) == "request_timeout" and calls == []


class Chunks(httpx.AsyncByteStream):
    def __init__(self, total: int) -> None:
        self._total = total

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self._total // 10):
            yield b"x" * 10


def test_the_reply_is_bounded_by_the_declared_and_by_the_streamed_size() -> None:
    def declared(request: httpx.Request) -> httpx.Response:
        return streamed_response(b"x" * 200)

    def streamed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Chunks(200))

    async def go(handler: Callable[[httpx.Request], Any]) -> str:
        return await failure(await started(backend(handler, vlm__max_response_bytes=100)))

    assert asyncio.run(go(declared)) == "response_too_large"
    assert asyncio.run(go(streamed)) == "response_too_large"


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b'{"choices": []}',
        b'{"choices": [{}, {}]}',
        b'{"choices": [{"message": {"content": null}, "finish_reason": "stop"}]}',
        b'{"choices": [{"message": {"content": "x"}, "finish_reason": 1}]}',
        b"[1, 2]",
        b"\xff\xfe",
        b"[" * 20 + b"]" * 20,
    ],
)
def test_a_malformed_chat_reply_is_reader_output_invalid(payload: bytes) -> None:
    async def go() -> str:
        return await failure(await started(backend(lambda request: streamed_response(payload))))

    assert asyncio.run(go()) == "reader_output_invalid"


def test_slots_bound_the_calls_in_flight_and_overlap_is_real() -> None:
    state = {"now": 0, "peak": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.05)
        state["now"] -= 1
        return chat()

    async def go() -> dict[str, Any]:
        instance = await started(backend(handler))
        await asyncio.gather(*(run(instance) for _ in range(5)))
        return instance.snapshot()

    snapshot = asyncio.run(go())
    assert snapshot["slots_total"] == 2 and state["peak"] == 2
    assert snapshot["upstream_calls"] == 5 and snapshot["slots_busy"] == 0


def test_the_slot_count_is_effective() -> None:
    state = {"now": 0, "peak": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.03)
        state["now"] -= 1
        return chat()

    async def go() -> None:
        instance = await started(
            backend(handler, resources__workers_per_gpu=1, resources__cpu_threads=1)
        )
        await asyncio.gather(*(run(instance) for _ in range(3)))

    asyncio.run(go())
    assert state["peak"] == 1


def test_waiting_for_a_slot_is_bounded() -> None:
    gate: asyncio.Event

    async def handler(request: httpx.Request) -> httpx.Response:
        await gate.wait()
        return chat()

    async def go() -> str:
        nonlocal gate
        gate = asyncio.Event()
        instance = await started(backend(handler))
        busy = [asyncio.ensure_future(run(instance)) for _ in range(2)]
        await asyncio.sleep(0.05)
        code = await failure(instance, wait_seconds=0.05)
        gate.set()
        await asyncio.gather(*busy)
        return code

    assert asyncio.run(go()) == "request_timeout"


def test_stop_cancels_a_call_in_flight_and_leaves_nothing_behind() -> None:
    entered: asyncio.Event

    async def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        await asyncio.sleep(60)
        return chat()

    async def go() -> tuple[str, dict[str, Any], Any]:
        nonlocal entered
        entered = asyncio.Event()
        instance = await started(backend(handler))
        pending = asyncio.ensure_future(failure(instance))
        await entered.wait()
        evidence = await instance.stop()
        return await pending, instance.snapshot(), evidence

    code, snapshot, evidence = asyncio.run(go())
    assert code == "service_closed"
    assert snapshot["state"] == "idle" and snapshot["slots_busy"] == 0
    assert (evidence.lease_released, evidence.stranded, evidence.releases) == (True, 0, [])


def test_a_cancelled_caller_frees_its_slot() -> None:
    entered: asyncio.Event

    async def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        await asyncio.sleep(60)
        return chat()

    async def go() -> dict[str, Any]:
        nonlocal entered
        entered = asyncio.Event()
        instance = await started(
            backend(handler, resources__workers_per_gpu=1, resources__cpu_threads=1)
        )
        pending = asyncio.ensure_future(run(instance))
        await entered.wait()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(pending, timeout=5)
        async with asyncio.timeout(5):
            while instance.snapshot()["slots_busy"] != 0:
                await asyncio.sleep(0.01)
        return instance.snapshot()

    snapshot = asyncio.run(go())
    assert snapshot["slots_busy"] == 0 and snapshot["state"] == "ready"


def test_run_before_start_and_after_stop_is_service_closed() -> None:
    async def go() -> tuple[str, str]:
        instance = backend(lambda request: chat())
        before = await failure(instance)
        await instance.start()
        await instance.stop()
        return before, await failure(instance)

    assert asyncio.run(go()) == ("service_closed", "service_closed")


def test_start_is_idempotent_and_stop_is_repeatable() -> None:
    async def go() -> dict[str, Any]:
        instance = backend(lambda request: chat())
        await instance.start()
        await instance.start()
        await instance.stop()
        await instance.stop()
        return instance.snapshot()

    assert asyncio.run(go())["slots_total"] == 2


def test_the_backend_refuses_a_local_reader_profile() -> None:
    raw = yaml.safe_load((ROOT / "configs/services/ocr.example.yaml").read_text("utf-8"))["ocr"]
    with pytest.raises(ValueError):
        reader.VlmReaderBackend(OcrSettings.model_validate(raw), authorization=None, ca_bundle=None)
    with pytest.raises(ValueError):
        reader.VlmReaderBackend(settings(), authorization=b"raw-key", ca_bundle=None)


def test_bearer_authorization_accepts_a_token_and_refuses_anything_else() -> None:
    assert reader.bearer_authorization("abc-123._~+/=") == b"Bearer abc-123._~+/="
    for bad in ("", "has space", "line\nbreak", "ünï"):
        with pytest.raises(OcrError) as caught:
            reader.bearer_authorization(bad)
        assert caught.value.code == "setup_refused" and (not bad or bad not in str(caught.value))


def test_backend_from_settings_loads_the_key_and_refuses_an_unusable_one() -> None:
    resolved = load_ocr_service_settings(PROFILE, ROOT)
    keyed = settings(vlm__api_key_file="./.secrets/ocr-vlm.key")
    paths: list[str] = []

    def read(path: str) -> str:
        paths.append(path)
        return "tok123"

    built = reader.vlm_backend_from_settings(resolved, keyed, read_service_key=read)
    assert paths == ["./.secrets/ocr-vlm.key"] and "tok123" not in repr(built)
    keyless = reader.vlm_backend_from_settings(resolved, settings())
    assert keyless.started is False

    def broken(path: str) -> str:
        raise ConfigurationError("unreadable")

    for loader in (broken, lambda path: "bad key"):
        with pytest.raises(OcrError) as caught:
            reader.vlm_backend_from_settings(resolved, keyed, read_service_key=loader)
        assert caught.value.code == "setup_refused"
