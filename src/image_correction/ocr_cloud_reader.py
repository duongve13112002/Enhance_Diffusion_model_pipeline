"""Paid OCR adapters with an OCR-only grant and a durable call reservation."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import httpx
from google.genai import types

from .claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
from .claude_client import claude_ocr_message
from .config import (
    ConfigurationError,
    OcrCloudReaderSettings,
    ResolvedRuntimeSettings,
    project_service_secret_loader,
)
from .gemini_client_pin import pinned_gemini_client
from .json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from .ocr_call_window import reserve_ocr_count
from .ocr_contracts import OcrError, unique_ocr_pairs
from .ocr_image import PreparedImage
from .ocr_settings import OcrSettings
from .ocr_vlm_reader import OcrRemoteResult, RemoteOcrBackend
from .secrets import SecretLoadError
from .sqlite_driver import SqliteDriver, SqliteSetupError
from .wait_limits import bounded_wait

# Protocol-bound media type. The service supplies prepared PNG bytes.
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
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._sqlite.connect(self._path, timeout=bounded_wait(seconds))) as db, db:
                db.execute("BEGIN IMMEDIATE")
                reserve_ocr_count(db, self._provider, self._grant, datetime.now(UTC))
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


def _check_headers(headers: httpx.Headers, limit: int) -> None:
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


_CloudRead = Callable[[PreparedImage, float, Callable[[], None]], Awaitable[dict[str, object]]]


class CloudOcrBackend(RemoteOcrBackend):
    def __init__(
        self,
        settings: OcrSettings,
        grant: OcrCloudReaderSettings,
        window: OcrCallWindow | None,
        read: _CloudRead,
    ) -> None:
        super().__init__(settings, time.monotonic)
        self._grant, self._window, self._read = grant, window, read

    async def _reserve(self, seconds: float) -> None:
        window = self._window
        if window is None:
            return
        task = asyncio.create_task(asyncio.to_thread(window.reserve, seconds))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # The ledger write must finish before the owning request releases its slot.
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

            def on_dispatch() -> None:
                nonlocal dispatched
                self._calls += 1
                dispatched = True

            try:
                async with asyncio.timeout(seconds):
                    if self._window is not None:
                        await self._reserve(seconds)
                        on_dispatch()
                    replies.append(await self._read(image, seconds, on_dispatch))
            except OcrError as error:
                self._failed_calls += int(dispatched)
                replies.append(error)
            except (TimeoutError, httpx.TimeoutException):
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
    window = None
    owner = resolved.ocr_claude_owner
    shared = None
    try:
        if settings.reader == "claude":
            if (
                owner is None
                or grant.claude_usd is None
                or owner.settings.model_id != settings.model
                or grant.expected_upstream_model != settings.model
                or owner.settings.ledger.sqlite_policy() != grant.sqlite_policy
                or resolved.project_paths.resolve(
                    grant.claude_usd.owner_profile, approved_directories={"configs"}
                )
                != owner.profile
            ):
                raise OcrError("setup_refused")
            shared = ClaudeCallLedger(
                resolved.project_paths, owner.settings.ledger, require_existing=True
            )
        elif settings.reader == "gemini":
            path = resolved.project_paths.resolve(grant.ledger_path, approved_directories={"runs"})
            window = OcrCallWindow(path, settings.reader, grant)
        else:
            raise OcrError("setup_refused")
        key = (
            project_service_secret_loader(resolved).load(grant.api_key_file).value
            if read_service_key is None
            else read_service_key(grant.api_key_file)
        )
    except (
        SecretLoadError,
        ConfigurationError,
        ClaudeLedgerError,
        SqliteSetupError,
        OSError,
        ValueError,
    ):
        raise OcrError("setup_refused") from None
    if not key or not key.strip():
        raise OcrError("setup_refused")

    async def read(
        image: PreparedImage, seconds: float, on_dispatch: Callable[[], None]
    ) -> dict[str, object]:
        if shared is not None and owner is not None:
            message = await claude_ocr_message(
                ledger=shared,
                owner=owner,
                grant=grant,
                key=key,
                image=image,
                seconds=seconds,
                on_dispatch=on_dispatch,
            )
            if not message.content or any(part.type != "text" for part in message.content):
                raise OcrError("reader_output_invalid")
            return _reply(
                "".join(part.text for part in message.content),
                message.stop_reason,
                "end_turn",
                "max_tokens",
                message.model,
            )
        return await _gemini_read(key, settings.model, grant, image)

    return CloudOcrBackend(settings, grant, window, read)
