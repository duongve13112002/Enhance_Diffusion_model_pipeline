"""OpenAI-compatible HTTP boundary for the managed embedding scheduler."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol, cast
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.config import ManagedEmbeddingApiSettings, ResolvedRuntimeSettings
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendFactory,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
)
from image_correction.qwen_embedding_backend import TransformersQwenEmbeddingBackendFactory

_EMBEDDINGS_ROUTE: Literal["/v1/embeddings"] = "/v1/embeddings"
_INPUT_KIND_HEADER = "X-Image-Correction-Input-Kind"
_QUERY_KIND = "query-v1"
_DOCUMENT_KIND = "document-v1"


class _RequestTooLargeError(RuntimeError):
    pass


class _ResponseTooLargeError(RuntimeError):
    pass


class EmbeddingHttpRequest(BaseModel):
    """Strict supported subset of the OpenAI Embeddings request."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)

    input: str | list[str]
    model: str = Field(min_length=1, max_length=256)
    encoding_format: Literal["float"] = "float"
    dimensions: StrictInt | None = Field(default=None, ge=1, le=65_536)


class EmbeddingServerRunner(Protocol):
    def __call__(
        self,
        app: FastAPI,
        *,
        host: str,
        port: int,
        workers: int,
        backlog: int,
        limit_concurrency: int,
        timeout_keep_alive: int,
        timeout_graceful_shutdown: int,
        access_log: bool,
        proxy_headers: bool,
        server_header: bool,
        reload: bool,
        factory: bool,
        ws: str,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class ManagedEmbeddingComposition:
    app: FastAPI
    service: ManagedEmbeddingService
    api_settings: ManagedEmbeddingApiSettings


class _EmbeddingBoundaryMiddleware:
    """Bound HTTP bytes, admission and elapsed time before model work."""

    def __init__(self, app: ASGIApp, *, settings: ManagedEmbeddingApiSettings) -> None:
        self._app = app
        self._settings = settings
        self._active = 0
        self._lock = asyncio.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = uuid4().hex
        max_request = _required(self._settings.max_request_bytes)
        max_response = _required(self._settings.max_response_bytes)
        if _content_length(scope) > max_request:
            await _send_error(send, 413, "request_too_large", request_id)
            return
        async with self._lock:
            if self._active >= _required(self._settings.max_concurrent_requests):
                await _send_error(send, 503, "service_busy", request_id)
                return
            self._active += 1
        task = asyncio.create_task(
            self._serve(scope, receive, send, request_id, max_request, max_response)
        )
        try:
            await asyncio.wait_for(
                asyncio.shield(task), timeout=_required(self._settings.request_timeout_seconds)
            )
        except TimeoutError:
            task.cancel()
            with suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(
                    task, timeout=_required(self._settings.cleanup_timeout_seconds)
                )
            await _send_error(send, 504, "request_timeout", request_id)
        except _RequestTooLargeError:
            await _send_error(send, 413, "request_too_large", request_id)
        except _ResponseTooLargeError:
            await _send_error(send, 502, "response_too_large", request_id)
        finally:
            async with self._lock:
                self._active -= 1

    async def _serve(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        request_id: str,
        max_request: int,
        max_response: int,
    ) -> None:
        messages = await _read_request_messages(receive, max_request)
        index = 0

        async def replay_receive() -> Message:
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return {"type": "http.disconnect"}

        response_messages: list[Message] = []
        response_bytes = 0

        async def capture_send(message: Message) -> None:
            nonlocal response_bytes
            if message["type"] == "http.response.body":
                response_bytes += len(message.get("body", b""))
                if response_bytes > max_response:
                    raise _ResponseTooLargeError
            response_messages.append(message)

        await self._app(scope, replay_receive, capture_send)
        for message in response_messages:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)


def create_managed_embedding_app(
    *,
    service: ManagedEmbeddingService,
    api_settings: ManagedEmbeddingApiSettings,
    model: str,
    dimensions: int,
) -> FastAPI:
    """Create the bounded API without loading the configured model."""

    if not api_settings.enabled:
        raise ValueError("managed embedding API is disabled")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        try:
            yield
        finally:
            await service.close()

    app = FastAPI(title="Managed Embedding API", version="embedding-v1", lifespan=lifespan)
    app.add_middleware(_EmbeddingBoundaryMiddleware, settings=api_settings)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return _error_response(400, "invalid_request", "Embedding request is invalid.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if error.status_code == 404 else "request_failed"
        return _error_response(error.status_code, code, "Embedding request failed.")

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, __: Exception) -> JSONResponse:
        return _error_response(500, "internal_error", "Embedding service failed.")

    @app.post(_EMBEDDINGS_ROUTE)
    async def create_embeddings(
        request: EmbeddingHttpRequest,
        input_kind_header: Annotated[
            str | None, Header(alias=_INPUT_KIND_HEADER, max_length=32)
        ] = None,
    ) -> JSONResponse:
        if request.model != model:
            return _error_response(400, "model_not_supported", "Requested model is unavailable.")
        if request.dimensions is not None and request.dimensions != dimensions:
            return _error_response(
                400, "dimensions_not_supported", "Requested dimensions are unavailable."
            )
        texts: Sequence[str] = (request.input,) if isinstance(request.input, str) else request.input
        configured_default = cast(
            Literal["query", "document"], _required(api_settings.default_input_kind)
        )
        input_kind: Literal["query", "document"]
        if input_kind_header is None:
            input_kind = configured_default
            response_kind = f"{configured_default}-v1"
        elif input_kind_header == _QUERY_KIND:
            input_kind = "query"
            response_kind = _QUERY_KIND
        elif input_kind_header == _DOCUMENT_KIND:
            input_kind = "document"
            response_kind = _DOCUMENT_KIND
        else:
            return _error_response(
                400,
                "input_kind_not_supported",
                "Embedding input kind extension is unavailable.",
            )
        try:
            result = await service.embed(texts, input_kind=input_kind)
        except ManagedEmbeddingError as error:
            status = (
                503
                if error.code
                in {
                    "managed_embedding_overloaded",
                    "managed_embedding_backend_unavailable",
                    "managed_embedding_closed",
                    "managed_embedding_failed",
                }
                else 504
                if error.code == "managed_embedding_timeout"
                else 400
            )
            return _error_response(status, error.code, "Managed embedding request failed.")
        if result.prompt_tokens is None:
            return _error_response(
                502,
                "usage_unavailable",
                "Embedding backend did not return required token usage.",
            )
        body = {
            "object": "list",
            "model": result.model,
            "data": [
                {"object": "embedding", "index": index, "embedding": list(vector)}
                for index, vector in enumerate(result.vectors)
            ],
            "usage": {
                "prompt_tokens": result.prompt_tokens,
                "total_tokens": result.prompt_tokens,
            },
        }
        encoded = json.dumps(body, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > _required(api_settings.max_response_bytes):
            return _error_response(
                502, "response_too_large", "Embedding response exceeded its limit."
            )
        return JSONResponse(body, headers={_INPUT_KIND_HEADER: response_kind})

    return app


def compose_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    *,
    backend_factory: ManagedEmbeddingBackendFactory | None = None,
) -> ManagedEmbeddingComposition:
    """Compose the HTTP service while preserving lazy backend construction."""

    runtime = assemble_knowledge_runtime_settings(resolved)
    settings = runtime.managed_embedding
    api = runtime.managed_embedding_api
    if settings is None or not api.enabled:
        raise KnowledgeRuntimeConfigurationError("managed embedding HTTP service is unavailable")
    service = ManagedEmbeddingService(
        settings,
        backend_factory or TransformersQwenEmbeddingBackendFactory(),
    )
    app = create_managed_embedding_app(
        service=service,
        api_settings=api,
        model=settings.model,
        dimensions=settings.dimensions,
    )
    return ManagedEmbeddingComposition(app=app, service=service, api_settings=api)


def serve_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    *,
    run_server: EmbeddingServerRunner = uvicorn.run,
) -> None:
    """Run one async process that owns the configured per-device scheduler."""

    composition = compose_managed_embedding_service(resolved)
    api = composition.api_settings
    run_server(
        composition.app,
        host=_required(api.bind_host),
        port=_required(api.port),
        workers=_required(api.server_workers),
        backlog=_required(api.server_backlog),
        # Uvicorn 0.52 rejects at equality, so one protocol bookkeeping slot
        # is required in addition to the application's configured capacity.
        limit_concurrency=_required(api.max_concurrent_requests) + 1,
        timeout_keep_alive=_required(api.keep_alive_timeout_seconds),
        timeout_graceful_shutdown=_required(api.server_graceful_shutdown_seconds),
        access_log=_required(api.access_log_enabled),
        proxy_headers=_required(api.proxy_headers_enabled),
        server_header=_required(api.server_header_enabled),
        reload=False,
        factory=False,
        ws="none",
    )


def _required[T](value: T | None) -> T:
    if value is None:
        raise KnowledgeRuntimeConfigurationError("managed embedding server setting is unavailable")
    return value


def _content_length(scope: Scope) -> int:
    for name, value in scope.get("headers", []):
        if name.lower() == b"content-length":
            try:
                parsed = int(value)
            except ValueError:
                return 0
            return max(parsed, 0)
    return 0


async def _read_request_messages(receive: Receive, limit: int) -> list[Message]:
    messages: list[Message] = []
    total = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] == "http.request":
            total += len(message.get("body", b""))
            if total > limit:
                raise _RequestTooLargeError
            if not message.get("more_body", False):
                return messages
        elif message["type"] == "http.disconnect":
            return messages


def _error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "type": "invalid_request_error", "code": code}},
    )


async def _send_error(send: Send, status: int, code: str, request_id: str) -> None:
    response = _error_response(status, code, "Embedding service request failed.")
    response.headers["x-request-id"] = request_id
    await response(
        cast(Scope, {"type": "http"}),
        cast(Receive, _unreachable_receive),
        send,
    )


async def _unreachable_receive() -> Message:
    return {"type": "http.disconnect"}


__all__ = [
    "EmbeddingHttpRequest",
    "ManagedEmbeddingComposition",
    "compose_managed_embedding_service",
    "create_managed_embedding_app",
    "serve_managed_embedding_service",
]
