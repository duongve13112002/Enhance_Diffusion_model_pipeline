"""The configured VLM as an OCR reader: bounded chat-completion calls, no weights here.

This backend has the supervisor's surface (``start``, ``run``, ``stop``, ``snapshot``), so
the service drives either one. A slot is one call in flight to the VLM service; ``run`` holds
one slot for a whole batch and reads its images one after the other. The VLM service is
another deployment: this module never starts it, never retries a call whose outcome is
unknown (a repeated chat completion is a second paid or GPU-bound generation), and keeps the
service key only in the ``Authorization`` header. Every failure is a fixed ``OcrError`` code.
Image boxes come back ``unverified`` until the O4 measurement against ground truth.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

import httpx

from image_correction.wait_limits import bounded_wait

from .config import (
    ConfigurationError,
    OcrVlmSettings,
    ResolvedRuntimeSettings,
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
)
from .json_depth import JsonDepthError, loads_bounded
from .ocr_contracts import OcrError, unique_ocr_pairs
from .ocr_image import PreparedImage
from .ocr_settings import OcrSettings
from .ocr_supervisor import StopEvidence
from .outbound_tls import OutboundTlsError, client_verify, resolve_ca_bundle
from .secrets import SecretLoadError
from .vlm_runtime import runtime_adapter

type OcrRemoteResult = dict[str, object] | OcrError

# Protocol-bound: the OpenAI-compatible chat route that llama.cpp, vLLM, SGLang and the
# project's own VLM gateway serve.
CHAT_ROUTE: Final = "/v1/chat/completions"
# Protocol-bound: the RFC 6750 b64token grammar a receiver accepts.
_BEARER_TOKEN: Final = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
# Protocol-bound: choices, message, content parts of a chat reply; one more level is slack.
_REPLY_JSON_DEPTH: Final = 8


def bearer_authorization(value: str) -> bytes:
    """The ``Authorization`` value of a loaded key; an unusable key is a setup refusal."""
    if not isinstance(value, str) or _BEARER_TOKEN.fullmatch(value) is None:
        raise OcrError("setup_refused")
    return b"Bearer " + value.encode("ascii")


def chat_request_body(vlm: OcrVlmSettings, image: PreparedImage) -> bytes:
    """One grounding request: the prepared PNG first, then the configured instruction.

    Only fields the runtime adapter documents are sent, so a gateway that rejects unknown
    fields accepts it; the thinking switch is sent on every request.
    """
    adapter = runtime_adapter(vlm.runtime)
    uri = "data:image/png;base64," + base64.b64encode(image.png).decode("ascii")
    payload: dict[str, Any] = {
        "model": vlm.model_alias,
        "temperature": vlm.temperature,
        adapter.max_tokens_field: vlm.max_output_tokens,
        "chat_template_kwargs": {"enable_thinking": vlm.thinking},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": uri}},
                    {"type": "text", "text": vlm.prompt},
                ],
            }
        ],
    }
    # ``model`` and ``messages`` are the chat envelope; the rest must be runtime-documented.
    adapter.require_documented_fields(
        {name: value for name, value in payload.items() if name not in {"model", "messages"}}
    )
    return json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode(
        "ascii"
    )


async def _read_bounded(response: httpx.Response, limit: int) -> bytes:
    data = bytearray()
    async for chunk in response.aiter_raw():
        data.extend(chunk)
        if len(data) > limit:
            raise OcrError("response_too_large")
    return bytes(data)


def parse_chat_reply(raw: bytes) -> dict[str, object]:
    """Keep the reported model alongside the one OCR choice until service validation."""
    try:
        payload = loads_bounded(
            raw.decode("utf-8"), max_depth=_REPLY_JSON_DEPTH, object_pairs_hook=unique_ocr_pairs
        )
        choices = payload["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError("one choice expected")
        message, finish = choices[0]["message"], choices[0]["finish_reason"]
        text = message["content"]
    except (UnicodeError, ValueError, KeyError, TypeError, RecursionError, JsonDepthError):
        raise OcrError("reader_output_invalid") from None
    if not isinstance(text, str) or not isinstance(finish, str):
        raise OcrError("reader_output_invalid")
    reply: dict[str, object] = {"text": text, "finish_reason": finish}
    if "model" in payload:
        reply["model"] = payload["model"]
    return reply


class RemoteOcrBackend(ABC):
    """Common admission slots and drain for reader backends without a local model."""

    def __init__(self, settings: OcrSettings, monotonic: Callable[[], float]) -> None:
        self._settings = settings
        self._monotonic = monotonic
        self._idle: asyncio.Queue[int] = asyncio.Queue()
        self._busy: set[int] = set()
        self._inflight: set[asyncio.Future[list[OcrRemoteResult]]] = set()
        self._started = False
        self._calls = 0
        self._failed_calls = 0

    @property
    def started(self) -> bool:
        return self._started

    def snapshot(self) -> dict[str, Any]:
        total = self._settings.resources.worker_count
        return {
            "state": "ready" if self._started else "idle",
            "slots_total": total,
            "slots_ready": total if self._started else 0,
            "slots_busy": len(self._busy),
            "slots_retired": 0,
            "worker_restarts": 0,
            "stranded_processes": 0,
            "lease_held": False,
            "upstream_calls": self._calls,
            "upstream_failures": self._failed_calls,
        }

    async def start(self, *, deadline: float | None = None) -> None:
        """Open the slots. The VLM service is not probed: its health is another deployment's."""
        if self._started:
            return
        for slot in range(self._settings.resources.worker_count):
            self._idle.put_nowait(slot)
        self._started = True

    async def run(
        self, images: Sequence[PreparedImage], *, timeout: float, wait_seconds: float
    ) -> list[OcrRemoteResult]:
        """Read ``images`` on the first idle slot, in order; any failed image fails the batch."""
        if not self._started:
            raise OcrError("service_closed")
        try:
            slot = await asyncio.wait_for(self._idle.get(), timeout=wait_seconds)
        except TimeoutError:
            raise OcrError("request_timeout") from None
        self._busy.add(slot)
        work = asyncio.ensure_future(self._read_batch(images, self._monotonic() + timeout))
        self._inflight.add(work)
        try:
            return await work
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is not None and task.cancelling() == 0 and work.cancelled():
                # stop() cancelled the call, not the caller.
                raise OcrError("service_closed") from None
            raise
        finally:
            self._inflight.discard(work)
            self._busy.discard(slot)
            if self._started:
                self._idle.put_nowait(slot)

    @abstractmethod
    async def _read_batch(
        self, images: Sequence[PreparedImage], deadline: float
    ) -> list[OcrRemoteResult]: ...

    async def stop(self) -> StopEvidence:
        """Cancel what is in flight and close the slots; there is no process or lease to prove."""
        self._started = False
        pending = list(self._inflight)
        for work in pending:
            work.cancel()
        for work in pending:
            with contextlib.suppress(BaseException):
                await work
        while not self._idle.empty():
            self._idle.get_nowait()
        return StopEvidence()


class VlmReaderBackend(RemoteOcrBackend):
    """The OpenAI-compatible upstream reader."""

    def __init__(
        self,
        settings: OcrSettings,
        *,
        authorization: bytes | None,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if settings.vlm is None:
            raise ValueError("the VLM reader backend requires the vlm reader profile")
        if authorization is not None and not authorization.startswith(b"Bearer "):
            raise ValueError("VLM client authorization must be a Bearer value")
        super().__init__(settings, monotonic)
        self._vlm = settings.vlm
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport

    def __repr__(self) -> str:
        return "VlmReaderBackend(base_url=<configured>, authorization=<redacted>)"

    async def _read_batch(
        self, images: Sequence[PreparedImage], deadline: float
    ) -> list[OcrRemoteResult]:
        vlm = self._vlm
        client_kwargs: dict[str, Any] = {
            "base_url": vlm.base_url,
            "follow_redirects": False,
            "trust_env": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        else:
            try:
                client_kwargs["verify"] = client_verify(self._ca_bundle)
            except OutboundTlsError:
                raise OcrError("setup_refused") from None
        replies: list[OcrRemoteResult] = []
        async with httpx.AsyncClient(**client_kwargs) as client:
            for image in images:
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise OcrError("request_timeout")
                replies.append(
                    await self._call(client, image, min(vlm.call_timeout_seconds, remaining))
                )
        return replies

    async def _call(
        self, client: httpx.AsyncClient, image: PreparedImage, seconds: float
    ) -> dict[str, object]:
        vlm = self._vlm
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
        }
        if self._authorization is not None:
            headers["Authorization"] = self._authorization.decode("ascii")
        timeout = httpx.Timeout(
            bounded_wait(seconds), connect=bounded_wait(min(vlm.connect_timeout_seconds, seconds))
        )
        self._calls += 1
        try:
            # httpx limits each phase and chunk; this bounds the call as a whole.
            async with asyncio.timeout(seconds):
                async with client.stream(
                    "POST",
                    CHAT_ROUTE,
                    content=chat_request_body(vlm, image),
                    headers=headers,
                    timeout=timeout,
                ) as response:
                    if response.status_code != 200:
                        # The body is not read: an error text is never echoed.
                        raise OcrError(_status_code(response.status_code))
                    declared = response.headers.get("content-length")
                    if declared is not None and (
                        not declared.isdigit() or int(declared) > vlm.max_response_bytes
                    ):
                        raise OcrError("response_too_large")
                    raw = await _read_bounded(response, vlm.max_response_bytes)
        except OcrError:
            self._failed_calls += 1
            raise
        except (TimeoutError, httpx.TimeoutException):
            self._failed_calls += 1
            raise OcrError("request_timeout") from None
        except (httpx.TransportError, httpx.InvalidURL):
            self._failed_calls += 1
            raise OcrError("reader_failed") from None
        try:
            return parse_chat_reply(raw)
        except OcrError:
            self._failed_calls += 1
            raise


def _status_code(status: int) -> str:
    # Protocol-bound: the statuses a VLM service uses for "try later"; others are failures.
    return "service_busy" if status in {429, 503} else "reader_failed"


def vlm_backend_from_settings(
    resolved: ResolvedRuntimeSettings,
    settings: OcrSettings,
    *,
    read_service_key: Callable[[str], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> VlmReaderBackend:
    """Build the backend of a ``vlm`` profile: load the key and resolve the CA bundle.

    The key comes through the project's strict secret loader and goes straight into the
    backend; a key or bundle that cannot be used is a fixed setup refusal, never a fallback
    to an unauthenticated call or the default trust store. ``read_service_key`` and
    ``transport`` are test seams.
    """
    vlm = settings.vlm
    if vlm is None:
        raise OcrError("setup_refused")
    authorization: bytes | None = None
    if vlm.api_key_file is not None:
        try:
            if read_service_key is None:
                key = project_service_secret_loader(resolved).load(vlm.api_key_file).value
            else:
                key = read_service_key(vlm.api_key_file)
        except (SecretLoadError, ConfigurationError):
            raise OcrError("setup_refused") from None
        authorization = bearer_authorization(key)
    try:
        ca_bundle = resolve_ca_bundle(
            resolved.project_paths,
            vlm.tls_ca_bundle_file,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
    except (OutboundTlsError, ConfigurationError):
        raise OcrError("setup_refused") from None
    return VlmReaderBackend(
        settings, authorization=authorization, ca_bundle=ca_bundle, transport=transport
    )
