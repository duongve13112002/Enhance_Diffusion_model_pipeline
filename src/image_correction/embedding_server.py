"""OpenAI-compatible HTTP boundary for the managed embedding scheduler."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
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
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    LeasedBackendFactory,
    leased_embedding_backend_factory,
)
from image_correction.json_depth import (
    MAX_REQUEST_JSON_DEPTH,
    JsonDepthError,
    validate_json_bounded,
)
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
from image_correction.service_boundary import (
    InboundSecurity,
    ServiceBoundaryError,
    load_inbound_security,
    wrap_inbound_app,
)

from .owned_service_events import run_listener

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
        app: Any,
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
        ssl_certfile: str | None,
        ssl_keyfile: str | None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class ManagedEmbeddingComposition:
    # ``app`` is the FastAPI application wrapped by the WP12-A1 inbound boundary.
    app: Any
    service: ManagedEmbeddingService
    api_settings: ManagedEmbeddingApiSettings
    security: InboundSecurity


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
    gpu_lease_snapshot: Callable[[], dict[str, Any] | None] = lambda: None,
    healthy: Callable[[], bool] = lambda: True,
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

    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(
        title="Managed Embedding API",
        version="embedding-v1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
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

    @app.get("/health", response_model=None)
    async def health() -> dict[str, str] | JSONResponse:
        # Public liveness only: no model, capacity or lease detail (WP12-A1). A failed
        # unload that stranded a GPU lease makes the process unhealthy (QA P3-13):
        # only a restart releases the lease, so the liveness probe asks for one.
        # A failed backend close on any device leaves memory ownership unknown, so it
        # is reported the same way even when no GPU lease is configured.
        reason = (
            "gpu_lease_stranded"
            if not healthy()
            else "backend_cleanup_failed"
            if service.snapshot().cleanup_error_code is not None
            else None
        )
        if reason is not None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "managed-embedding",
                    "protocol_version": "v1",
                    "reason": reason,
                },
            )
        return {"status": "alive", "service": "managed-embedding", "protocol_version": "v1"}

    @app.get("/v1/service-info")
    async def service_info() -> dict[str, Any]:
        return {
            "schema_version": "0.1",
            "service": "managed-embedding",
            "model": model,
            "dimensions": dimensions,
            "capacity": {
                "max_concurrent_requests": api_settings.max_concurrent_requests,
                "max_request_bytes": api_settings.max_request_bytes,
                "max_response_bytes": api_settings.max_response_bytes,
                "request_timeout_seconds": api_settings.request_timeout_seconds,
            },
            "gpu_lease": gpu_lease_snapshot(),
        }

    @app.post(_EMBEDDINGS_ROUTE)
    async def create_embeddings(
        http_request: Request,
        input_kind_header: Annotated[
            str | None, Header(alias=_INPUT_KIND_HEADER, max_length=32)
        ] = None,
    ) -> JSONResponse:
        request_body = bytearray()
        async for chunk in http_request.stream():
            if len(request_body) + len(chunk) > _required(api_settings.max_request_bytes):
                return _error_response(413, "request_too_large", "Request payload is too large.")
            request_body.extend(chunk)
        try:
            request = validate_json_bounded(
                EmbeddingHttpRequest, bytes(request_body), max_depth=MAX_REQUEST_JSON_DEPTH
            )
        except JsonDepthError:
            return _error_response(422, "invalid_request", "Request validation failed.")
        except ValueError:
            return _error_response(400, "invalid_request", "Embedding request is invalid.")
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
                    # A server-side cleanup failure is unavailability, never a client 400.
                    "managed_embedding_cleanup_failed",
                    GPU_LEASE_CONFLICT_CODE,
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
    try:
        security = load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=api.inbound_api_key_file,
            tls=api.tls,
            credential_context=resolved,
        )
    except ServiceBoundaryError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from None
    factory = leased_embedding_backend_factory(
        resolved, backend_factory or TransformersQwenEmbeddingBackendFactory()
    )
    service = ManagedEmbeddingService(settings, factory)
    lease_manager = factory.manager if isinstance(factory, LeasedBackendFactory) else None
    app = create_managed_embedding_app(
        service=service,
        api_settings=api,
        model=settings.model,
        dimensions=settings.dimensions,
        gpu_lease_snapshot=(lambda: None) if lease_manager is None else lease_manager.snapshot,
        healthy=(
            (lambda: factory.healthy)
            if isinstance(factory, LeasedBackendFactory)
            else (lambda: True)
        ),
    )
    return ManagedEmbeddingComposition(
        app=wrap_inbound_app(app, security, bearer=True),
        service=service,
        api_settings=api,
        security=security,
    )


def serve_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    *,
    run_server: EmbeddingServerRunner = uvicorn.run,
) -> None:
    """Run one async process that owns the configured per-device scheduler."""

    from image_correction.host_service_set import HostServiceSetError, validate_host_service_set

    try:
        validate_host_service_set(resolved, "embedding")
    except HostServiceSetError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from error
    composition = compose_managed_embedding_service(resolved)
    api = composition.api_settings
    run_listener(
        run_server,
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
        server_header=_required(api.server_header_enabled),
        reload=False,
        factory=False,
        ws="none",
        # Always proxy_headers=False; proxy TLS mode wraps the app explicitly.
        **composition.security.uvicorn_kwargs(),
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
