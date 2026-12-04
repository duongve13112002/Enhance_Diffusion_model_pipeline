"""Paid OCR adapters with an OCR-only grant and a durable call reservation."""

from __future__ import annotations

import asyncio
import base64
import ssl
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import anthropic
import certifi
import httpx
import httpx2
from google.genai import types

from .config import (
    ConfigurationError,
    OcrCloudReaderSettings,
    ResolvedRuntimeSettings,
    project_service_secret_loader,
)
from .gemini_client_pin import pinned_gemini_client
from .json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from .ocr_contracts import OcrError, unique_ocr_pairs
from .ocr_image import PreparedImage
from .ocr_settings import OcrSettings
from .ocr_vlm_reader import OcrRemoteResult, RemoteOcrBackend
from .secrets import SecretLoadError
from .sqlite_driver import SqliteDriver, SqliteSetupError

# Protocol-bound upstream origin and media type. The service supplies prepared PNG bytes.
_CLAUDE_ORIGIN: Final = "https://api.anthropic.com"
_PNG: Final = "image/png"


class OcrCallWindow:
    """Count each attempted upstream dispatch, including ambiguous failures, exactly once."""

    def __init__(self, path: Path, provider: str, grant: OcrCloudReaderSettings) -> None:
        self._path = path
        self._provider = provider
        self._grant = grant
        try:
            self._sqlite = SqliteDriver(grant.sqlite_policy)
        except SqliteSetupError:
            raise OcrError("setup_refused") from None

    def reserve(self, seconds: float) -> None:
        grant = self._grant
        start = grant.window_start.isoformat(timespec="microseconds")
        end = grant.window_end.isoformat(timespec="microseconds")
        key = (self._provider, grant.window_id)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._sqlite.connect(self._path, timeout=seconds)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                now = datetime.now(UTC)
                if not grant.window_start <= now < grant.window_end:
                    raise OcrError("reader_budget_exhausted")
                db.execute(
                    """CREATE TABLE IF NOT EXISTS ocr_windows (
                    provider TEXT NOT NULL, window_id TEXT NOT NULL, starts TEXT NOT NULL,
                    ends TEXT NOT NULL, cap INTEGER NOT NULL, used INTEGER NOT NULL,
                    PRIMARY KEY (provider, window_id))"""
                )
                window = db.execute(
                    "SELECT starts, ends, cap FROM ocr_windows WHERE provider=? AND window_id=?",
                    key,
                ).fetchone()
                if window is None:
                    overlap = db.execute(
                        "SELECT 1 FROM ocr_windows WHERE provider=? AND starts < ? AND ends > ?",
                        (self._provider, end, start),
                    ).fetchone()
                    if overlap is not None:
                        raise OcrError("setup_refused")
                    db.execute(
                        "INSERT INTO ocr_windows VALUES (?, ?, ?, ?, ?, 0)",
                        (*key, start, end, grant.max_calls),
                    )
                elif window != (start, end, grant.max_calls):
                    raise OcrError("setup_refused")
                reserved = db.execute(
                    "UPDATE ocr_windows SET used=used+1 "
                    "WHERE provider=? AND window_id=? AND used<cap",
                    key,
                )
                if reserved.rowcount != 1:
                    raise OcrError("reader_budget_exhausted")
        except (OSError, self._sqlite.Error, SqliteSetupError):
            raise OcrError("setup_refused") from None


async def _bounded_chunks(chunks: AsyncIterator[bytes], limit: int) -> AsyncIterator[bytes]:
    body = bytearray()
    async for chunk in chunks:
        if len(body) + len(chunk) > limit:
            raise OcrError("response_too_large")
        body.extend(chunk)
    try:
        loads_bounded(body, max_depth=MAX_REQUEST_JSON_DEPTH, object_pairs_hook=unique_ocr_pairs)
    except (UnicodeError, ValueError, RecursionError):
        raise OcrError("reader_output_invalid") from None
    yield bytes(body)


class _GeminiStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream, limit: int) -> None:
        self._stream, self._limit = stream, limit

    def __aiter__(self) -> AsyncIterator[bytes]:
        return _bounded_chunks(self._stream.__aiter__(), self._limit)

    async def aclose(self) -> None:
        await self._stream.aclose()


class _ClaudeStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream, limit: int) -> None:
        self._stream, self._limit = stream, limit

    def __aiter__(self) -> AsyncIterator[bytes]:
        return _bounded_chunks(self._stream.__aiter__(), self._limit)

    async def aclose(self) -> None:
        await self._stream.aclose()


def _check_headers(headers: httpx.Headers | httpx2.Headers, limit: int) -> None:
    if headers.get("content-encoding", "identity") != "identity":
        raise OcrError("reader_output_invalid")
    declared = headers.get("content-length")
    if declared is not None and (
        not declared.isascii()
        or not declared.isdecimal()
        or len(declared) > len(str(limit))
        or int(declared) > limit
    ):
        raise OcrError("response_too_large")


async def _gemini_read(
    key: str, model: str, grant: OcrCloudReaderSettings, image: PreparedImage
) -> dict[str, object]:
    async def limit_response(response: httpx.Response) -> None:
        try:
            _check_headers(response.headers, grant.max_response_bytes)
            if not isinstance(response.stream, httpx.AsyncByteStream):
                raise OcrError("reader_output_invalid")
            response.stream = _GeminiStream(response.stream, grant.max_response_bytes)
        except OcrError:
            await response.aclose()
            raise

    options = types.HttpOptions(
        headers={"Accept-Encoding": "identity"},
        retry_options=types.HttpRetryOptions(attempts=1),  # One charge covers one SDK attempt.
        async_client_args={"event_hooks": {"response": [limit_response]}},
    )
    client = pinned_gemini_client(api_key=key, trust_env=False, http_options=options)
    try:
        response = await client.aio.models.generate_content(
            model=model,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_bytes(data=image.png, mime_type=_PNG),
                    types.Part(text=grant.prompt),
                ],
            ),
            config=types.GenerateContentConfig(
                candidate_count=1,
                temperature=grant.temperature,
                max_output_tokens=grant.max_output_tokens,
                response_mime_type="application/json",
            ),
        )
    finally:
        try:
            await client.aio.aclose()
        finally:
            client.close()
    candidates = response.candidates or []
    if len(candidates) != 1:
        raise OcrError("reader_output_invalid")
    candidate = candidates[0]
    parts = candidate.content.parts if candidate.content is not None else None
    if not parts or any(part.text is None or part.thought for part in parts):
        raise OcrError("reader_output_invalid")
    return _reply(
        "".join(part.text or "" for part in parts),
        candidate.finish_reason,
        "STOP",
        "MAX_TOKENS",
        response.model_version,
    )


async def _claude_read(
    key: str, model: str, grant: OcrCloudReaderSettings, image: PreparedImage
) -> dict[str, object]:
    async def limit_response(response: httpx2.Response) -> None:
        try:
            _check_headers(response.headers, grant.max_response_bytes)
            if not isinstance(response.stream, httpx2.AsyncByteStream):
                raise OcrError("reader_output_invalid")
            response.stream = _ClaudeStream(response.stream, grant.max_response_bytes)
        except OcrError:
            await response.aclose()
            raise

    try:
        async with (
            httpx2.AsyncClient(
                trust_env=False,
                follow_redirects=False,
                verify=ssl.create_default_context(cafile=certifi.where()),
                event_hooks={"response": [limit_response]},
            ) as http,
            anthropic.AsyncAnthropic(
                api_key=key,
                base_url=_CLAUDE_ORIGIN,
                max_retries=0,
                http_client=http,
                default_headers={"Accept-Encoding": "identity"},
            ) as client,
        ):
            message = await client.messages.create(
                model=model,
                max_tokens=grant.max_output_tokens,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": _PNG,
                                    "data": base64.b64encode(image.png).decode("ascii"),
                                },
                            },
                            {"type": "text", "text": grant.prompt},
                        ],
                    }
                ],
            )
    except anthropic.APIConnectionError as error:
        # The SDK wraps transport-hook refusals as connection errors.
        if isinstance(error.__cause__, OcrError):
            raise OcrError(error.__cause__.code) from None
        raise
    if not message.content or any(part.type != "text" for part in message.content):
        raise OcrError("reader_output_invalid")
    return _reply(
        "".join(part.text for part in message.content if part.type == "text"),
        message.stop_reason,
        "end_turn",
        "max_tokens",
        message.model,
    )


def _reply(
    text: str, finish: object, complete: str, truncated: str, model: object
) -> dict[str, object]:
    if finish not in (complete, truncated):
        raise OcrError("reader_output_invalid")
    result: dict[str, object] = {
        "text": text,
        "finish_reason": "stop" if finish == complete else "length",
    }
    if model is not None:
        result["model"] = model
    return result


_CloudRead = Callable[
    [str, str, OcrCloudReaderSettings, PreparedImage], Awaitable[dict[str, object]]
]


class CloudOcrBackend(RemoteOcrBackend):
    def __init__(
        self,
        settings: OcrSettings,
        grant: OcrCloudReaderSettings,
        key: str,
        window: OcrCallWindow,
        read: _CloudRead,
    ) -> None:
        super().__init__(settings, time.monotonic)
        self._grant, self._key, self._window, self._read = grant, key, window, read

    async def _reserve(self, seconds: float) -> None:
        task = asyncio.create_task(asyncio.to_thread(self._window.reserve, seconds))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # SQLite cannot be cancelled from the event loop. Drain the reservation before
            # releasing this slot so no write can outlive the backend that owns it.
            with suppress(OcrError):
                await task
            raise

    async def _read_batch(
        self, images: Sequence[PreparedImage], deadline: float
    ) -> list[OcrRemoteResult]:
        replies: list[OcrRemoteResult] = []
        for image in images:
            seconds = min(self._grant.call_timeout_seconds, deadline - self._monotonic())
            if seconds <= 0:
                replies.append(OcrError("request_timeout"))
                continue
            dispatched = False
            try:
                async with asyncio.timeout(seconds):
                    await self._reserve(seconds)
                    self._calls += 1
                    dispatched = True
                    replies.append(
                        await self._read(self._key, self._settings.model, self._grant, image)
                    )
            except OcrError as error:
                self._failed_calls += int(dispatched)
                replies.append(error)
            except (
                TimeoutError,
                anthropic.APITimeoutError,
                httpx.TimeoutException,
                httpx2.TimeoutException,
            ):
                self._failed_calls += int(dispatched)
                replies.append(OcrError("request_timeout"))
            except Exception:
                self._failed_calls += int(dispatched)
                replies.append(OcrError("reader_failed"))
        return replies


def cloud_backend_from_settings(
    resolved: ResolvedRuntimeSettings,
    settings: OcrSettings,
    *,
    read_service_key: Callable[[str], str] | None = None,
) -> CloudOcrBackend:
    grant = settings.cloud
    if (
        grant is None
        or not grant.authorize_ocr_verification
        or settings.reader not in resolved.settings.verification.attesting_providers
    ):
        raise OcrError("setup_refused")
    readers: dict[str, _CloudRead] = {"gemini": _gemini_read, "claude": _claude_read}
    reader = readers.get(settings.reader)
    if reader is None:
        raise OcrError("setup_refused")
    try:
        path = resolved.project_paths.resolve(grant.ledger_path, approved_directories={"runs"})
        key = (
            project_service_secret_loader(resolved).load(grant.api_key_file).value
            if read_service_key is None
            else read_service_key(grant.api_key_file)
        )
    except (SecretLoadError, ConfigurationError, ValueError):
        raise OcrError("setup_refused") from None
    if not key or not key.strip():
        raise OcrError("setup_refused")
    return CloudOcrBackend(
        settings, grant, key, OcrCallWindow(path, settings.reader, grant), reader
    )
