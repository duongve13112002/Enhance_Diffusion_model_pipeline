"""OpenAI-compatible HTTP boundary for the managed embedding scheduler.

The ``input`` string or string-list request is the qualified Qwen wire and stays
byte-for-byte unchanged. An ``embeddinggemma2`` or ``qwen3_vl_embedding`` service
additionally accepts the vLLM-style ``messages`` form (``text`` and ``image_url`` data-URI
parts) and ``encoding_format: base64`` (N060 section 6.4); a Qwen service rejects both exactly as
before, as a 400 ``invalid_request``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
import time
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol, cast
from uuid import uuid4

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.config import ManagedEmbeddingApiSettings, ResolvedRuntimeSettings
from image_correction.embedding_families import (
    EMBEDDING_IDENTITY_REQUEST_HEADER,
    EMBEDDING_IDENTITY_RESPONSE_HEADER,
    EMBEDDING_IDENTITY_SCHEMA,
    EMBEDDINGGEMMA2_FAMILY,
    MISTRAL_EMBEDDING_FAMILY,
    MISTRAL_PROMPT_TEMPLATE_ID,
    QWEN3_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_FAMILY,
    EmbeddingPromptIdentity,
    EmbeddingRunIdentity,
    embeddinggemma2_prompt_identity,
    prompt_sha256,
    qwen3_prompt_identity,
    qwen3_vl_image_preprocessing,
    qwen3_vl_prompt_identity,
)
from image_correction.embedding_gemma2_artifacts import (
    EmbeddingGemma2ArtifactError,
    EmbeddingGemma2Prompts,
    load_embeddinggemma2_prompts,
)
from image_correction.embedding_inputs import (
    IMAGE_INVALID,
    IMAGE_TOO_LARGE,
    INVALID_REQUEST,
    MIXED_INPUT_UNSUPPORTED,
    MODALITY_NOT_SUPPORTED,
    EmbeddingImageLimits,
    EmbeddingInputError,
    decode_embedding_images,
    parse_embedding_messages,
)
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GpuLeaseManager,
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
    assemble_embedding_service_settings,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendFactory,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    ManagedEmbeddingSettings,
)
from image_correction.paths import managed_environment_paths, scoped_runtime_environment
from image_correction.qwen_embedding_backend import TransformersQwenEmbeddingBackendFactory
from image_correction.resources import wait_non_abandonable_task
from image_correction.service_boundary import (
    InboundSecurity,
    ServiceBoundaryError,
    load_inbound_security,
    wrap_inbound_app,
)
from image_correction.service_drain import (
    DrainController,
    DrainHooks,
    StartupInterruptedError,
    draining_runner,
)
from image_correction.service_signal_front import (
    ActiveRequests,
    SignalContext,
    SignalCounters,
    close_service,
    is_signal_request,
    merged_active,
    with_signal_front,
)
from image_correction.wait_limits import bounded_int32, bounded_wait

from .owned_service_events import LISTENER_SERVER_WORKERS, run_listener

_EMBEDDINGS_ROUTE: Literal["/v1/embeddings"] = "/v1/embeddings"
_INPUT_KIND_HEADER = "X-Image-Correction-Input-Kind"
_QUERY_KIND = "query-v1"
_DOCUMENT_KIND = "document-v1"
# The response echo for an image request, whose role is fixed by its modality.
_IMAGE_KIND = "image-v1"
_SERVICE_INFO_SCHEMA_VERSION = "0.2"
# Protocol-bound HTTP status of each documented input rejection (N060 section 6.4).
_INPUT_ERROR_STATUS = {
    INVALID_REQUEST: 400,
    MODALITY_NOT_SUPPORTED: 400,
    MIXED_INPUT_UNSUPPORTED: 400,
    IMAGE_INVALID: 400,
    IMAGE_TOO_LARGE: 413,
}

PromptLoader = Callable[[ManagedEmbeddingSettings], EmbeddingGemma2Prompts]


class _RequestTooLargeError(RuntimeError):
    pass


class _ResponseTooLargeError(RuntimeError):
    pass


class EmbeddingHttpRequest(BaseModel):
    """Strict supported subset of the OpenAI Embeddings request.

    Exactly one of ``input`` and ``messages`` is present. ``messages`` and ``base64`` are
    served only by an ``embeddinggemma2`` service; the handler enforces that.
    """

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)

    input: str | list[str] | None = None
    messages: list[Any] | None = None
    model: str = Field(min_length=1, max_length=256)
    encoding_format: Literal["float", "base64"] = "float"
    dimensions: StrictInt | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def require_one_input_form(self) -> EmbeddingHttpRequest:
        has_input = "input" in self.model_fields_set
        has_messages = "messages" in self.model_fields_set
        if has_input == has_messages:
            raise ValueError("exactly one of input and messages is required")
        if (has_input and self.input is None) or (has_messages and self.messages is None):
            raise ValueError("the embedding input cannot be null")
        return self


class EmbeddingServerRunner(Protocol):
    def __call__(
        self,
        app: Any,
        *,
        host: str,
        port: int,
        workers: int,
        backlog: int,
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


class _EmbeddingSignals:
    """The managed embedding service's counters for ``service-signals/1``."""

    def __init__(
        self,
        service: ManagedEmbeddingService,
        api_settings: ManagedEmbeddingApiSettings,
        active: ActiveRequests,
        healthy: Callable[[], bool],
    ) -> None:
        self._service = service
        self._api = api_settings
        self._active = active
        self._healthy = healthy

    def counters(self) -> SignalCounters:
        lifecycle = self._service.snapshot()
        settings = self._service.settings
        state: Literal["serving", "closed", "failed"] = "serving"
        if lifecycle.cleanup_error_code is not None:
            state = "failed"
        elif lifecycle.closed:
            state = "closed"
        return SignalCounters(
            state=state,
            requests_limit=_required(self._api.max_concurrent_requests),
            requests_active=merged_active(lifecycle.active_requests, self._active),
            queue_limit=settings.max_queue_requests,
            queue_depth=lifecycle.queue_depth,
            slots_total=settings.worker_count,
            slots_busy=lifecycle.active_batches,
            # A live worker owns a loaded backend (workers start on demand and stop on drain).
            loaded=lifecycle.worker_count > 0,
            unit="requests",
            stranded=not self._healthy(),
            fault_code=lifecycle.cleanup_error_code,
            load=self._service.load_reading(),
        )


@dataclass(frozen=True, slots=True)
class ManagedEmbeddingComposition:
    # ``app`` is the FastAPI application wrapped by the WP12-A1 inbound boundary.
    app: Any
    service: ManagedEmbeddingService
    api_settings: ManagedEmbeddingApiSettings
    security: InboundSecurity
    # The listener's lease declaration (None when the binding does not share a GPU).
    declaration: GpuLeaseManager | None = None
    # The listener's drain (S2); None only for an in-memory profile without the deadline.
    drain: DrainController | None = None
    # The factory's start-up library import (R-261); None when the family factory has none.
    preload_libraries: Callable[[], None] | None = None


class _EmbeddingBoundaryMiddleware:
    """Bound HTTP bytes, admission and elapsed time before model work."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: ManagedEmbeddingApiSettings,
        active: ActiveRequests | None = None,
    ) -> None:
        self._app = app
        self._settings = settings
        # The one count of admitted requests: this boundary writes it, the signal source reads it.
        self._load = ActiveRequests() if active is None else active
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
        # Signal routes report saturation, so they never count against the cap.
        counted = not is_signal_request(scope)
        if counted:
            async with self._lock:
                if self._load.count >= _required(self._settings.max_concurrent_requests):
                    await _send_error(send, 503, "service_busy", request_id)
                    return
                self._load.count += 1
        task = asyncio.create_task(
            self._serve(scope, receive, send, request_id, max_request, max_response)
        )
        try:
            await asyncio.wait_for(
                asyncio.shield(task), timeout=_required(self._settings.request_timeout_seconds)
            )
        except TimeoutError:
            await self._stop_owned(task)
            await _send_error(send, 504, "request_timeout", request_id)
        except _RequestTooLargeError:
            await _send_error(send, 413, "request_too_large", request_id)
        except _ResponseTooLargeError:
            await _send_error(send, 502, "response_too_large", request_id)
        except asyncio.CancelledError:
            # The shield keeps the work task alive when only the caller is cancelled, so the
            # slot is held until the task has really stopped.
            await self._stop_owned(task)
            raise
        finally:
            if counted:
                # Synchronous: a lock wait here could be cancelled away, leaking the slot.
                self._load.count -= 1

    async def _stop_owned(self, task: asyncio.Task[None]) -> None:
        """Cancel the work and return only once it has stopped, whatever else is cancelled."""
        task.cancel()
        with suppress(asyncio.CancelledError, TimeoutError):
            await asyncio.wait_for(
                asyncio.shield(task), timeout=_required(self._settings.cleanup_timeout_seconds)
            )
        # Past the cleanup deadline the work is still not abandoned: the slot stays taken.
        while not task.done():
            with suppress(asyncio.CancelledError):
                await asyncio.shield(task)
        with suppress(asyncio.CancelledError, Exception):
            task.result()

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
    gpu_ledger_view: Callable[[], dict[str, Any]] | None = None,
    lease_declaration: GpuLeaseManager | None = None,
    healthy: Callable[[], bool] = lambda: True,
    prompts: EmbeddingGemma2Prompts | None = None,
    signals: SignalContext | None = None,
    startup_priming_timeout_seconds: float | None = None,
) -> FastAPI:
    """Create the bounded API without loading the configured model.

    ``startup_priming_timeout_seconds`` (R3-EMBED-PRIME) makes the app's own startup run one
    self-test embed under that deadline before it can answer ``/health``; ``None`` keeps the
    fully lazy start.

    ``gpu_ledger_view`` (``GpuLeaseManager.ledger_view``) blocks briefly on the host ledger, so
    only the keyed ``/v1/service-info`` calls it, in a worker thread; ``/ready`` and ``/health``
    never do.

    ``signals`` is the ``service-signals/1`` seam: every composition passes it (from the
    profile's ``signals`` block); only unit tests that exercise the wire alone omit it.

    The served identity (decision 162c) is never supplied: it is derived here from the
    service settings, plus, for ``embeddinggemma2``, the prompt record read from the
    verified snapshot (``prompts``), exactly as the configured composition derives it.
    """

    if not api_settings.enabled:
        raise ValueError("managed embedding API is disabled")
    settings = service.settings
    family = settings.family
    served_identity = served_embedding_identity(settings, prompts)
    if served_identity.model != model or served_identity.dimensions != dimensions:
        raise ValueError("embedding identity does not match the served settings")
    # The role-aware wire (``messages``, base64) belongs to every family but the Qwen text one.
    gemma = family in (EMBEDDINGGEMMA2_FAMILY, QWEN3_VL_EMBEDDING_FAMILY, MISTRAL_EMBEDDING_FAMILY)
    image_limits = _image_limits(settings)
    decoders: set[asyncio.Task[tuple[Any, ...]]] = set()

    async def close() -> None:
        started_at = time.monotonic()
        try:
            await service.close()
            if decoders:
                remaining = _required(api_settings.cleanup_timeout_seconds) - (
                    time.monotonic() - started_at
                )
                _, pending = await asyncio.wait(tuple(decoders), timeout=max(0.0, remaining))
                if pending:
                    raise RuntimeError("embedding preprocessing cleanup is unverified")
        finally:
            if lease_declaration is not None:
                lease_declaration.retract_protocol()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        try:
            if lease_declaration is not None:
                lease_declaration.publish_protocol()
            if startup_priming_timeout_seconds is not None:
                # R3-EMBED-PRIME: the listener answers /health only after the self-test; a
                # failure aborts the start-up (uvicorn exits non-zero), no lazy fallback.
                priming = service.prime(timeout_seconds=startup_priming_timeout_seconds)
                drain = None if front is None else front.drain
                try:
                    # A stop request during the self-test cancels it and aborts the start-up
                    # before the listener binds (uvicorn's drain only starts after start-up).
                    if drain is None:
                        await priming
                    else:
                        await drain.run_startup(priming)
                except StartupInterruptedError:
                    logging.getLogger(__name__).warning(
                        "embedding start-up self-test cancelled by a stop request"
                    )
                    raise
                except Exception as error:
                    code = getattr(error, "code", type(error).__name__)
                    logging.getLogger(__name__).error(
                        "embedding start-up self-test failed (%s); no lazy fallback is used", code
                    )
                    raise
            yield
        finally:
            await close_service(front, close)

    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(
        title="Managed Embedding API",
        version="embedding-v1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    active = ActiveRequests()
    app.add_middleware(_EmbeddingBoundaryMiddleware, settings=api_settings, active=active)
    front = (
        None
        if signals is None
        else signals.front(
            "managed-embedding", _EmbeddingSignals(service, api_settings, active, healthy)
        )
    )
    if front is not None:
        # Release proof: the counters say closed, no live worker (each released its lease
        # after its unload), no cleanup fault and no stranded lease.
        with_signal_front(app, front, drain=DrainHooks(close=close))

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
        if reason is None and front is not None:
            reason = front.health_failure()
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
        # ``identity`` holds exactly the values the A2 threshold-set digest v2 binds.
        from .resources import current_precision_ownership

        signals_block = {} if front is None else {"signals": front.info_block()}
        ledger_block = (
            {}
            if gpu_ledger_view is None
            else {"gpu_ledger": await asyncio.to_thread(gpu_ledger_view)}
        )
        # An image-serving Qwen3-VL service echoes the pixel pipeline and bounds its image
        # vectors are built under (the client refuses another version or visual-token budget).
        preprocessing_block = (
            {
                "image_preprocessing": qwen3_vl_image_preprocessing(
                    _required(settings.image_max_soft_tokens)
                )
            }
            if served_identity.family == QWEN3_VL_EMBEDDING_FAMILY
            and "image" in served_identity.modalities
            else {}
        )
        if served_identity.mistral_image is not None:
            preprocessing_block = {"image_preprocessing": served_identity.mistral_image.evidence()}
        return {
            **signals_block,
            **ledger_block,
            **preprocessing_block,
            "schema_version": _SERVICE_INFO_SCHEMA_VERSION,
            "service": "managed-embedding",
            "model": model,
            "dimensions": dimensions,
            "family": served_identity.family,
            "modalities": list(served_identity.modalities),
            "encoding_formats": ["float", "base64"] if gemma else ["float"],
            "identity": served_identity.as_dict(),
            "precision_owner": current_precision_ownership(),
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
        bind_identity: Annotated[
            str | None, Header(alias=EMBEDDING_IDENTITY_REQUEST_HEADER, max_length=32)
        ] = None,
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
        if bind_identity is not None and bind_identity != EMBEDDING_IDENTITY_SCHEMA:
            return _error_response(
                400, "embedding_identity_unsupported", "Identity schema is invalid."
            )
        if not gemma and (
            "messages" in request.model_fields_set or request.encoding_format != "float"
        ):
            # The qualified Qwen wire: these fields stay the pre-R3-E2 validation error.
            return _error_response(400, "invalid_request", "Embedding request is invalid.")
        if request.model != model:
            return _error_response(400, "model_not_supported", "Requested model is unavailable.")
        if request.dimensions is not None and request.dimensions != dimensions:
            return _error_response(
                400, "dimensions_not_supported", "Requested dimensions are unavailable."
            )
        texts: Sequence[str] = ()
        images: tuple[Any, ...] | None = None
        if request.messages is None:
            assert request.input is not None
            texts = (request.input,) if isinstance(request.input, str) else request.input
        else:
            try:
                parsed = parse_embedding_messages(
                    request.messages,
                    limits=image_limits,
                    max_inputs=settings.max_batch_inputs,
                )
            except EmbeddingInputError as error:
                return _input_error_response(error)
            if parsed.kind == "image":
                if input_kind_header is not None:
                    # An image's role is fixed by its modality; a text role is ambiguous.
                    return _error_response(
                        400,
                        "input_kind_not_supported",
                        "Embedding input kind extension is unavailable.",
                    )
                assert image_limits is not None
                try:
                    # The Qwen3-VL card composites alpha onto white; no other family does.
                    decoding = asyncio.create_task(
                        asyncio.to_thread(
                            decode_embedding_images,
                            parsed.images,
                            image_limits,
                            alpha_on_white=family == QWEN3_VL_EMBEDDING_FAMILY,
                        )
                    )
                    decoders.add(decoding)
                    try:
                        images = await wait_non_abandonable_task(decoding)
                    finally:
                        decoders.remove(decoding)
                except EmbeddingInputError as error:
                    return _input_error_response(error)
            else:
                texts = parsed.texts
        configured_default = cast(
            Literal["query", "document"], _required(api_settings.default_input_kind)
        )
        input_kind: Literal["query", "document"]
        if images is not None:
            input_kind = configured_default  # Unused: images take the image role.
            response_kind = _IMAGE_KIND
        elif input_kind_header is None:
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
            if images is not None:
                result = await service.embed_images(images)
            else:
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
            # One WARNING per refusal: the status and fixed codes only (the access log has the
            # status alone, and the body code was never logged).
            logger.warning(
                "embedding_request_refused status=%s code=%s cause=%s",
                status,
                error.code,
                error.cause,
            )
            return _error_response(
                status, error.code, "Managed embedding request failed.", cause=error.cause
            )
        prompt_tokens = result.prompt_tokens
        if prompt_tokens is None and images is not None and family == MISTRAL_EMBEDDING_FAMILY:
            # This wire counts tokenizer tokens. Mistral still images do not use a tokenizer.
            prompt_tokens = 0
        if prompt_tokens is None:
            return _error_response(
                502,
                "usage_unavailable",
                "Embedding backend did not return required token usage.",
            )
        body = {
            "object": "list",
            "model": result.model,
            "data": [
                {
                    "object": "embedding",
                    "index": index,
                    "embedding": (
                        encode_base64_embedding(vector)
                        if request.encoding_format == "base64"
                        else list(vector)
                    ),
                }
                for index, vector in enumerate(result.vectors)
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "total_tokens": prompt_tokens,
            },
        }
        encoded = json.dumps(body, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > _required(api_settings.max_response_bytes):
            return _error_response(
                502, "response_too_large", "Embedding response exceeded its limit."
            )
        headers = {_INPUT_KIND_HEADER: response_kind}
        if bind_identity is not None:
            try:
                headers[EMBEDDING_IDENTITY_RESPONSE_HEADER] = EmbeddingRunIdentity.model_validate(
                    served_identity.as_dict()
                ).sha256()
            except ValueError:
                return _error_response(
                    502, "embedding_identity_unavailable", "Embedding identity is unavailable."
                )
        return JSONResponse(body, headers=headers)

    return app


def compose_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    *,
    backend_factory: ManagedEmbeddingBackendFactory | None = None,
    prompt_loader: PromptLoader | None = None,
) -> ManagedEmbeddingComposition:
    """Compose the HTTP service while preserving lazy backend construction.

    The backend follows the configured family; nothing falls back across families. An
    ``embeddinggemma2`` service reads its prompts from the verified snapshot here (a
    bounded, hash-checked read of one small file), so ``/v1/service-info`` reports the
    served prompt identity before the model ever loads.
    """

    settings, api = assemble_embedding_service_settings(resolved)
    return _compose_managed_embedding_service(
        resolved, settings, api, backend_factory=backend_factory, prompt_loader=prompt_loader
    )


def _compose_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    settings: ManagedEmbeddingSettings,
    api: ManagedEmbeddingApiSettings,
    *,
    backend_factory: ManagedEmbeddingBackendFactory | None = None,
    prompt_loader: PromptLoader | None = None,
) -> ManagedEmbeddingComposition:
    if not api.enabled:
        raise KnowledgeRuntimeConfigurationError("managed embedding HTTP service is unavailable")
    prompts: EmbeddingGemma2Prompts | None = None
    if settings.family == EMBEDDINGGEMMA2_FAMILY:
        try:
            prompts = (prompt_loader or load_embeddinggemma2_prompts)(settings)
        except EmbeddingGemma2ArtifactError as error:
            raise KnowledgeRuntimeConfigurationError(str(error)) from None
    # Validates the prompt names before any listener or worker exists.
    served_embedding_identity(settings, prompts)
    try:
        security = load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=api.inbound_api_key_file,
            tls=api.tls,
            credential_context=resolved,
        )
    except ServiceBoundaryError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from None
    selected_factory: ManagedEmbeddingBackendFactory
    if backend_factory is not None:
        selected_factory = backend_factory
    elif settings.family == QWEN3_EMBEDDING_FAMILY:
        selected_factory = TransformersQwenEmbeddingBackendFactory()
    elif settings.family == QWEN3_VL_EMBEDDING_FAMILY:
        # The backend module imports torch and transformers only when a worker loads; it
        # applies the snapshot's own default instruction, which the identity hash binds.
        from image_correction.qwen3_vl_embedding_backend import (
            TransformersQwen3VLEmbeddingBackendFactory,
        )

        selected_factory = TransformersQwen3VLEmbeddingBackendFactory()
    elif settings.family == MISTRAL_EMBEDDING_FAMILY:
        from .mistral_multimodal_embedding_backend import MistralMultimodalEmbeddingBackendFactory

        selected_factory = MistralMultimodalEmbeddingBackendFactory(settings)
    elif settings.family == EMBEDDINGGEMMA2_FAMILY:
        # The backend module imports torch and transformers only when a worker loads.
        from image_correction.embedding_gemma2_backend import (
            TransformersEmbeddingGemma2BackendFactory,
        )

        # The worker applies the very prompt record whose hashes /v1/service-info reports.
        served_prompts = prompts
        assert served_prompts is not None
        selected_factory = TransformersEmbeddingGemma2BackendFactory(
            prompt_loader=lambda _settings: served_prompts
        )
    else:
        raise KnowledgeRuntimeConfigurationError("embedding family has no managed backend")
    factory = leased_embedding_backend_factory(resolved, selected_factory)
    service = ManagedEmbeddingService(settings, factory)
    lease_manager = factory.manager if isinstance(factory, LeasedBackendFactory) else None
    signals = SignalContext.from_runtime(resolved.settings)
    app = create_managed_embedding_app(
        service=service,
        api_settings=api,
        model=settings.model,
        dimensions=settings.dimensions,
        gpu_lease_snapshot=(lambda: None) if lease_manager is None else lease_manager.snapshot,
        gpu_ledger_view=None if lease_manager is None else lease_manager.ledger_view,
        lease_declaration=lease_manager,
        healthy=(
            (lambda: factory.healthy)
            if isinstance(factory, LeasedBackendFactory)
            else (lambda: True)
        ),
        prompts=prompts,
        signals=signals,
        startup_priming_timeout_seconds=(
            None
            if resolved.settings.embedding is None
            else resolved.settings.embedding.startup_priming_timeout_seconds
        ),
    )
    return ManagedEmbeddingComposition(
        app=wrap_inbound_app(app, security, bearer=True, public_paths=signals.policy.public_paths),
        service=service,
        api_settings=api,
        security=security,
        declaration=lease_manager,
        drain=signals.drain,
        preload_libraries=_factory_preload(factory),
    )


def _factory_preload(factory: object) -> Callable[[], None] | None:
    preload = getattr(factory, "preload_libraries", None)
    return preload if callable(preload) else None


def _preload_embedding_libraries(composition: ManagedEmbeddingComposition) -> None:
    """Run the family library import before the listener binds (R-261).

    Imports only: no weights, no device, no lease. A failure is a start-up error and the
    process exits before ``/health`` can answer; there is no lazy fallback for that run.
    """

    preload = composition.preload_libraries
    if preload is None:
        raise KnowledgeRuntimeConfigurationError(
            "embedding.preload_libraries_at_startup is true but the family backend "
            "has no preload_libraries"
        )
    try:
        preload()
    except Exception as error:
        code = getattr(error, "code", type(error).__name__)
        raise KnowledgeRuntimeConfigurationError(
            f"embedding library preload failed at startup ({code}); no lazy fallback is used"
        ) from error


def serve_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    *,
    run_server: EmbeddingServerRunner | None = None,
) -> None:
    """Run one async process that owns the configured per-device scheduler.

    ``run_server`` is a test seam; the default is the draining listener (S2).
    """

    from .resources import validate_inprocess_embedding_precision

    settings, api = assemble_embedding_service_settings(resolved)
    validate_inprocess_embedding_precision(settings.allow_tf32, settings.worker_count)
    if settings.family == MISTRAL_EMBEDDING_FAMILY:
        from .mistral_multimodal_embedding_backend import mistral_embedding_environment

        with mistral_embedding_environment(settings):
            _serve_managed_embedding_service(resolved, settings, api, run_server=run_server)
    else:
        environment = managed_environment_paths(
            settings.project_root, settings.cache_path, settings.temp_path, None
        )
        with scoped_runtime_environment(environment):
            _serve_managed_embedding_service(resolved, settings, api, run_server=run_server)


def _serve_managed_embedding_service(
    resolved: ResolvedRuntimeSettings,
    managed_embedding: ManagedEmbeddingSettings,
    api: ManagedEmbeddingApiSettings,
    *,
    run_server: EmbeddingServerRunner | None,
) -> None:
    from image_correction.host_service_set import HostServiceSetError, validate_host_service_set

    try:
        validate_host_service_set(resolved, "embedding")
    except HostServiceSetError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from error
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((managed_embedding.allow_tf32,), "embedding_server")
    service_section = resolved.settings.embedding
    if service_section is None:
        raise KnowledgeRuntimeConfigurationError("embedding service settings are unavailable")
    preload_at_startup = service_section.preload_libraries_at_startup
    composition = _compose_managed_embedding_service(resolved, managed_embedding, api)
    try:
        if preload_at_startup:
            _preload_embedding_libraries(composition)
        run_listener(
            draining_runner(composition.drain) if run_server is None else run_server,
            composition.app,
            host=_required(api.bind_host),
            port=_required(api.port),
            workers=LISTENER_SERVER_WORKERS,
            backlog=bounded_int32(_required(api.server_backlog)),
            # No ``limit_concurrency``: uvicorn counts idle keep-alive connections against it
            # and answers plain-text 503 on the signal routes of a saturated service (N037);
            # the boundary middleware bounds requests.
            timeout_keep_alive=int(bounded_wait(_required(api.keep_alive_timeout_seconds))),
            timeout_graceful_shutdown=int(
                bounded_wait(_required(api.server_graceful_shutdown_seconds))
            ),
            access_log=_required(api.access_log_enabled),
            server_header=_required(api.server_header_enabled),
            reload=False,
            factory=False,
            ws="none",
            # Always proxy_headers=False; proxy TLS mode wraps the app explicitly.
            **composition.security.uvicorn_kwargs(),
        )
    finally:
        if composition.declaration is not None:
            composition.declaration.retract_protocol()


def served_embedding_identity(
    settings: ManagedEmbeddingSettings,
    prompts: EmbeddingGemma2Prompts | None,
) -> EmbeddingPromptIdentity:
    """The one derivation of the served identity, used by the composition and the builder.

    Every field comes from the validated settings (and, for ``embeddinggemma2``, from the
    snapshot prompt record), so no caller can advertise a field the service does not use.
    """

    if settings.family == QWEN3_EMBEDDING_FAMILY:
        if prompts is not None:
            raise KnowledgeRuntimeConfigurationError(
                "a qwen3_embedding service takes no snapshot prompt record"
            )
        identity = qwen3_embedding_identity(settings)
    elif settings.family == EMBEDDINGGEMMA2_FAMILY:
        if prompts is None:
            raise KnowledgeRuntimeConfigurationError(
                "an embeddinggemma2 service needs its snapshot prompt record"
            )
        identity = embeddinggemma2_identity(settings, prompts)
    elif settings.family == QWEN3_VL_EMBEDDING_FAMILY:
        if prompts is not None:
            raise KnowledgeRuntimeConfigurationError(
                "a qwen3_vl_embedding service takes no snapshot prompt record"
            )
        identity = qwen3_vl_embedding_identity(settings)
    elif settings.family == MISTRAL_EMBEDDING_FAMILY:
        from .mistral_multimodal_embedding_artifacts import mistral_implementation_sha256

        if prompts is not None:
            raise KnowledgeRuntimeConfigurationError("Mistral takes no snapshot prompt record")
        identity = EmbeddingPromptIdentity(
            family=settings.family,
            model=settings.model,
            revision=settings.revision,
            dtype=settings.dtype,
            max_length_tokens=settings.max_length_tokens,
            dimensions=settings.dimensions,
            modalities=settings.modalities,
            prompt_template_id=MISTRAL_PROMPT_TEMPLATE_ID,
            query_prompt_sha256=prompt_sha256(""),
            document_prompt_sha256=prompt_sha256(""),
            allow_tf32=settings.allow_tf32,
            mistral_image=settings.mistral_image,
            mistral_implementation_sha256=mistral_implementation_sha256(),
        )
    else:
        raise KnowledgeRuntimeConfigurationError("embedding family has no served identity")
    # The approved identity constants must agree with what the settings actually serve.
    if (
        identity.family,
        identity.model,
        identity.revision,
        identity.dtype,
        identity.max_length_tokens,
        identity.dimensions,
        identity.modalities,
    ) != (
        settings.family,
        settings.model,
        settings.revision,
        settings.dtype,
        settings.max_length_tokens,
        settings.dimensions,
        settings.modalities,
    ):
        raise KnowledgeRuntimeConfigurationError(
            "embedding identity does not match the served settings"
        )
    return identity


def qwen3_embedding_identity(settings: ManagedEmbeddingSettings) -> EmbeddingPromptIdentity:
    """The served identity of a Qwen service, derived from its validated instruction."""

    if settings.family != QWEN3_EMBEDDING_FAMILY or settings.instruction is None:
        raise KnowledgeRuntimeConfigurationError("qwen3_embedding identity needs its instruction")
    return qwen3_prompt_identity(
        instruction=settings.instruction,
        dtype=settings.dtype,
        allow_tf32=settings.allow_tf32,
        max_length_tokens=settings.max_length_tokens,
        dimensions=settings.dimensions,
    )


def qwen3_vl_embedding_identity(settings: ManagedEmbeddingSettings) -> EmbeddingPromptIdentity:
    """The served identity of a Qwen3-VL service, derived from its validated instruction."""

    if settings.family != QWEN3_VL_EMBEDDING_FAMILY or settings.instruction is None:
        raise KnowledgeRuntimeConfigurationError(
            "qwen3_vl_embedding identity needs its query instruction"
        )
    return qwen3_vl_prompt_identity(
        instruction=settings.instruction,
        dtype=settings.dtype,
        allow_tf32=settings.allow_tf32,
        max_length_tokens=settings.max_length_tokens,
        dimensions=settings.dimensions,
        modalities=settings.modalities,
    )


def embeddinggemma2_identity(
    settings: ManagedEmbeddingSettings,
    prompts: EmbeddingGemma2Prompts,
) -> EmbeddingPromptIdentity:
    """The served identity of a Gemma service from the prompts of its verified snapshot."""

    if (
        settings.family != EMBEDDINGGEMMA2_FAMILY
        or prompts.query_prompt_name != settings.query_prompt_name
        or prompts.document_prompt_name != settings.document_prompt_name
    ):
        raise KnowledgeRuntimeConfigurationError(
            "embeddinggemma2 prompts do not match the configured prompt names"
        )
    return embeddinggemma2_prompt_identity(
        query_prompt=prompts.query,
        document_prompt=prompts.document,
        dtype=settings.dtype,
        allow_tf32=settings.allow_tf32,
        max_length_tokens=settings.max_length_tokens,
        dimensions=settings.dimensions,
        modalities=settings.modalities,
    )


def encode_base64_embedding(vector: Sequence[float]) -> str:
    """Little-endian float32 bytes in standard base64, the OpenAI ``base64`` format.

    The stock OpenAI client decodes it with ``numpy.frombuffer(..., dtype="float32")``;
    the vectors are float32 tensors already, so packing loses no precision.
    """

    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")


def _image_limits(settings: ManagedEmbeddingSettings) -> EmbeddingImageLimits | None:
    if "image" not in settings.modalities:
        return None
    if (
        settings.max_images_per_input is None
        or settings.max_image_bytes is None
        or settings.max_image_pixels is None
    ):
        raise ValueError("image embeddings require every image bound")
    return EmbeddingImageLimits(
        max_images_per_input=settings.max_images_per_input,
        max_image_bytes=settings.max_image_bytes,
        max_image_pixels=settings.max_image_pixels,
        allowed_media_types=frozenset(settings.allowed_image_media_types),
    )


def _input_error_response(error: EmbeddingInputError) -> JSONResponse:
    status = _INPUT_ERROR_STATUS.get(error.code)
    if status is None:
        return _error_response(400, INVALID_REQUEST, "Embedding request is invalid.")
    return _error_response(status, error.code, "Embedding request input is unsupported.")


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


logger = logging.getLogger(__name__)


def _error_response(
    status: int, code: str, message: str, *, cause: str | None = None
) -> JSONResponse:
    error: dict[str, str] = {"message": message, "type": "invalid_request_error", "code": code}
    if cause is not None:
        # Additive optional field: the backend refusal code (fixed grammar, never text).
        error["cause"] = cause
    return JSONResponse(status_code=status, content={"error": error})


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
    "PromptLoader",
    "compose_managed_embedding_service",
    "create_managed_embedding_app",
    "embeddinggemma2_identity",
    "encode_base64_embedding",
    "qwen3_embedding_identity",
    "qwen3_vl_embedding_identity",
    "serve_managed_embedding_service",
    "served_embedding_identity",
]
