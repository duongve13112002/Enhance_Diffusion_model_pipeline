"""Standalone DINO OpenAI-compatible image embedding API and launcher."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
from contextlib import asynccontextmanager, suppress
from functools import partial
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator
from starlette.types import Message, Receive, Scope, Send

from image_correction.wait_limits import bounded_int32, bounded_wait

from .config import ResolvedRuntimeSettings
from .dino_artifacts import DinoError
from .dino_backend import await_owned, effective_geometry, load_dino_backend
from .dino_capacity import DinoCapacityError
from .dino_environment import dino_environment
from .dino_identity import approved_dino_identity
from .dino_service import DinoFactory, DinoService
from .dino_settings import DinoSettings, load_dino_service_settings, require_dino_service_settings
from .embedding_inputs import (
    EmbeddingImageLimits,
    EmbeddingInputError,
    base64_encoded_length,
    decode_embedding_images,
    parse_embedding_messages,
    parse_image_data_uri,
)
from .embedding_server import (
    _content_length,
    _EmbeddingBoundaryMiddleware,
    _RequestTooLargeError,
    _ResponseTooLargeError,
    _send_error,
)
from .host_service_set import HostServiceSetError, budgeted_lease_claim
from .json_depth import JsonDepthError, validate_json_bounded
from .owned_service_events import LISTENER_SERVER_WORKERS, run_listener
from .paths import ProjectPaths
from .process_origin import child_origin_refusal
from .service_boundary import PUBLIC_HEALTH_PATHS, load_inbound_security, wrap_inbound_app
from .service_drain import DrainHooks, draining_runner
from .service_signal_front import (
    ActiveRequests,
    SignalContext,
    SignalCounters,
    close_service,
    is_signal_request,
    merged_active,
    with_signal_front,
)

MAX_DINO_REQUEST_JSON_DEPTH = 16  # Versioned DINO wire parser bound.

_STATUS = {
    "invalid_request": 400,
    "modality_not_supported": 400,
    "image_invalid": 400,
    "mixed_input_unsupported": 400,
    "patch_geometry_mismatch": 400,
    "image_too_large": 413,
    "service_busy": 503,
    "gpu_lease_conflict": 503,
    "request_timeout": 504,
}


class DinoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    model: str = Field(min_length=1, max_length=256)
    input: str | list[str] | None = None
    messages: list[Any] | None = None
    encoding_format: Literal["float", "base64"] = "float"
    dimensions: StrictInt | None = Field(default=None, ge=1)
    output_format: Literal["pooled", "patch_tokens"] | None = None

    @model_validator(mode="after")
    def one_input(self) -> DinoRequest:
        if ("input" in self.model_fields_set) == ("messages" in self.model_fields_set) or (
            self.input is None and self.messages is None
        ):
            raise ValueError("exactly one nonnull input form is required")
        return self


def boundary_settings(settings: DinoSettings) -> Any:
    """Adapt names to the existing, separately tested byte/admission ASGI boundary."""
    from types import SimpleNamespace

    return SimpleNamespace(
        **settings.api.model_dump(), request_timeout_seconds=settings.request_timeout_seconds
    )


def error_response(code: str, status: int | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status or _STATUS.get(code, 503))


class DinoBoundary(_EmbeddingBoundaryMiddleware):
    """Reuse bounded capture/replay; retain the request task on disconnect cancellation."""

    _settings: Any  # Adapter values originate in the validated DINO schema.

    async def _stop_owned(self, task: asyncio.Task[None]) -> None:
        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), self._settings.cleanup_timeout_seconds)
        except TimeoutError:
            logging.getLogger(__name__).warning("dino_request_cleanup_deadline_exceeded")
            with suppress(asyncio.CancelledError):
                await await_owned(task)
        except asyncio.CancelledError:
            with suppress(asyncio.CancelledError):
                await await_owned(task)

    async def _serve(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        request_id: str,
        max_request: int,
        max_response: int,
    ) -> None:
        # Coalesce chunks: even millions of empty chunks cannot grow a message list.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                raise asyncio.CancelledError
            if message["type"] != "http.request":
                raise DinoError("invalid_request")
            body.extend(message.get("body", b""))
            if len(body) > max_request:
                raise _RequestTooLargeError
            if not message.get("more_body", False):
                break
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return {"type": "http.disconnect"}
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        messages: list[Message] = []
        size = 0

        async def capture(message: Message) -> None:
            nonlocal size
            if message["type"] == "http.response.body":
                size += len(message.get("body", b""))
                if size > max_response:
                    raise _ResponseTooLargeError
            messages.append(message)

        await self._app(scope, replay, capture)
        for message in messages:
            if message["type"] == "http.response.start":
                headers = [
                    *message.get("headers", []),
                    (b"x-request-id", request_id.encode("ascii")),
                ]
                message = {**message, "headers": headers}
            await send(message)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = uuid4().hex
        if _content_length(scope) > self._settings.max_request_bytes:
            await _send_error(send, 413, "request_too_large", request_id)
            return
        # Signal routes report saturation, so they never count against the cap.
        counted = not is_signal_request(scope)
        if counted:
            async with self._lock:
                if self._load.count >= self._settings.max_concurrent_requests:
                    await _send_error(send, 503, "service_busy", request_id)
                    return
                self._load.count += 1
        task = asyncio.create_task(
            self._serve(
                scope,
                receive,
                send,
                request_id,
                self._settings.max_request_bytes,
                self._settings.max_response_bytes,
            )
        )
        try:
            await asyncio.wait_for(asyncio.shield(task), self._settings.request_timeout_seconds)
        except TimeoutError:
            await self._stop_owned(task)
            await _send_error(send, 504, "request_timeout", request_id)
        except _RequestTooLargeError:
            await _send_error(send, 413, "request_too_large", request_id)
        except _ResponseTooLargeError:
            await _send_error(send, 502, "response_too_large", request_id)
        except asyncio.CancelledError:
            await self._stop_owned(task)
            raise
        finally:
            if counted:
                # Synchronous: a lock wait here could be cancelled away, leaking the slot.
                self._load.count -= 1


class _DinoSignals:
    """The DINO service's counters for ``service-signals/1`` (queue and slots count images)."""

    def __init__(self, service: DinoService, active: ActiveRequests) -> None:
        self._service = service
        self._active = active

    def counters(self) -> SignalCounters:
        snapshot = self._service.snapshot()
        settings = self._service.settings
        state: Literal["serving", "closed", "failed"] = "serving"
        if snapshot["cleanup_error_code"] is not None:
            state = "failed"
        elif snapshot["closed"]:
            state = "closed"
        return SignalCounters(
            state=state,
            requests_limit=settings.api.max_concurrent_requests,
            requests_active=merged_active(snapshot["active_requests"], self._active),
            queue_limit=settings.max_queue_depth,
            queue_depth=snapshot["outstanding_images"],
            slots_total=settings.worker_count,
            slots_busy=snapshot["active_workers"],
            loaded=snapshot["resident_workers"] > 0,
            unit="images",
            fault_code=snapshot["cleanup_error_code"],
            load=self._service.load_reading(),
        )


def create_dino_app(service: DinoService, *, signals: SignalContext | None = None) -> FastAPI:
    settings, api = service.settings, service.settings.api
    limits = EmbeddingImageLimits(
        settings.max_images_per_request,
        settings.max_image_bytes,
        settings.max_image_pixels,
        frozenset(settings.allowed_image_media_types),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        try:
            yield
        finally:
            await close_service(front, service.close)

    app = FastAPI(
        title="DINO embedding service",
        version="dino-v1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    active = ActiveRequests()
    app.add_middleware(DinoBoundary, settings=boundary_settings(settings), active=active)
    front = None if signals is None else signals.front("dino", _DinoSignals(service, active))
    if front is not None:
        # Release proof: the counters say closed, no resident worker, no fault (allocator
        # zero is checked by each backend's unload, which faults the service otherwise).
        with_signal_front(app, front, drain=DrainHooks(close=service.close))

    @app.get("/health")
    async def health() -> JSONResponse:
        snapshot = service.snapshot()
        healthy = (
            snapshot["cleanup_error_code"] is None
            and not snapshot["closed"]
            and (front is None or front.health_failure() is None)
        )
        return JSONResponse(
            {"status": "ok" if healthy else "unavailable"}, status_code=200 if healthy else 503
        )

    @app.get("/v1/service-info")
    async def info() -> dict[str, Any]:
        identity = approved_dino_identity(settings.family, settings.model_variant)
        signals_block = {} if front is None else {"signals": front.info_block()}
        return {
            **signals_block,
            "schema": "dino-v1",
            "identity_sha256": service.identity_sha256,
            "model": settings.model,
            "family": settings.family,
            "variant": settings.model_variant,
            "revision": settings.revision,
            "manifest_sha256": settings.manifest_sha256,
            "dimensions": settings.dimensions,
            "dtype": settings.dtype,
            "allow_tf32": settings.allow_tf32,
            "attention_implementation": settings.attention_implementation,
            "pooling_mode": settings.pooling_mode,
            "preprocessing_mode": settings.preprocessing_mode,
            "patch_size": identity.patch_size,
            "licence_name": identity.licence_name,
            "licence_source": identity.licence_source,
            "live_qualified": False,
            "lifecycle": service.snapshot(),
        }

    @app.post("/v1/embeddings")
    async def embed(raw_request: Request) -> JSONResponse:
        try:
            raw = await raw_request.body()
            request = validate_json_bounded(DinoRequest, raw, max_depth=MAX_DINO_REQUEST_JSON_DEPTH)
            if request.model != settings.model or request.dimensions not in (
                None,
                settings.dimensions,
            ):
                raise DinoError("invalid_request")
            output_format = request.output_format or settings.output_format
            if (output_format == "pooled" and request.encoding_format != "float") or (
                output_format == "patch_tokens"
                and "encoding_format" in request.model_fields_set
                and request.encoding_format != "base64"
            ):
                raise DinoError("invalid_request")
            if request.input is not None:
                values = [request.input] if isinstance(request.input, str) else request.input
                if not values or len(values) > settings.max_images_per_request:
                    raise DinoError("invalid_request")
                if any(not value.startswith("data:") for value in values):
                    raise DinoError("modality_not_supported")
                encoded = tuple(parse_image_data_uri(value, limits) for value in values)
            else:
                parsed = parse_embedding_messages(
                    request.messages, limits=limits, max_inputs=settings.max_images_per_request
                )
                if parsed.kind != "image":
                    raise DinoError("modality_not_supported")
                encoded = parsed.images
            if len(encoded) > settings.max_images_per_request:
                raise DinoError("invalid_request")
            # Decode off the event loop so independent requests can enter concurrently.
            images = await await_owned(
                asyncio.create_task(asyncio.to_thread(decode_embedding_images, encoded, limits))
            )
            identity = approved_dino_identity(settings.family, settings.model_variant)
            output_bytes = 0
            for image in images:
                height, width = effective_geometry(image, settings)
                # Protocol-bound JSON header envelope plus worst-case f32 text length.
                elements = settings.dimensions
                if output_format == "patch_tokens":
                    elements *= (height // identity.patch_size) * (width // identity.patch_size)
                    output_bytes += base64_encoded_length(4 * elements) + 1_024
                else:
                    output_bytes += 32 * elements + 1_024
            if output_bytes > api.max_response_bytes:
                return error_response("response_too_large", 502)
            features = await service.embed(images)
            output_format = request.output_format or settings.output_format
            entries = []
            for index, feature in enumerate(features):
                entry: dict[str, Any] = {"object": "embedding", "index": index}
                if output_format == "patch_tokens":
                    # PM answer: patches always use base64 IEEE754 little-endian f32.
                    entry.update(
                        embedding=base64.b64encode(
                            feature.patches.astype("<f4", copy=False).tobytes(order="C")
                        ).decode("ascii"),
                        shape=list(feature.patches.shape),
                        dtype="float32",
                        byte_order="little",
                        encoding_format="base64",
                        patch_shape=[*feature.grid, settings.dimensions],
                        token_count=feature.patches.shape[0],
                    )
                else:
                    entry.update(
                        embedding=feature.pooled.tolist(),
                        shape=[settings.dimensions],
                        dtype="float32",
                        encoding_format="float",
                    )
                entries.append(entry)
            body = {
                "object": "list",
                "model": settings.model,
                "data": entries,
                "usage": {"prompt_tokens": 0, "total_tokens": 0},
                "identity_sha256": service.identity_sha256,
            }
            # Serialize once before the bounded ASGI send; errors never echo input.
            if (
                len(json.dumps(body, allow_nan=False, separators=(",", ":")).encode())
                > api.max_response_bytes
            ):
                return error_response("response_too_large", 502)
            return JSONResponse(
                body,
                headers={"X-Dino-Protocol": "dino-v1", "X-Dino-Identity": service.identity_sha256},
            )
        except JsonDepthError:
            return error_response("json_depth_exceeded", 422)
        except (DinoError, EmbeddingInputError) as error:
            if isinstance(error, DinoCapacityError):
                return JSONResponse(
                    {
                        "error": {
                            "code": error.code,
                            "message": error.message,
                            "capacity": error.capacity,
                        }
                    },
                    status_code=503,
                )
            return error_response(error.code)
        except (ValidationError, ValueError):
            return error_response("invalid_request", 400)

    return app


def compose_dino(
    settings: DinoSettings,
    root: Path,
    factory: DinoFactory | None = None,
    *,
    credential_context: ResolvedRuntimeSettings | None = None,
    signals: SignalContext | None = None,
) -> tuple[Any, DinoService, Any]:
    """Compose the DINO app; ``signals`` comes from the loaded profile (``None`` only in the
    unit tests that exercise the embedding wire alone)."""

    if signals is None and credential_context is not None:
        signals = SignalContext.from_runtime(credential_context.settings)
    security = load_inbound_security(
        ProjectPaths(root),
        inbound_api_key_file=settings.api.inbound_api_key_file,
        tls=settings.api.tls,
        credential_context=credential_context,
    )
    # A loaded profile is checked against its declared host set (membership, exclusivity,
    # byte admission); a budgeted share also takes its ledger claim from it.
    claim = None if credential_context is None else budgeted_lease_claim(credential_context, "dino")
    if settings.resources.share == "budgeted" and claim is None:
        raise HostServiceSetError("a budgeted DINO service needs its loaded host profile")
    if factory is None:
        factory = partial(load_dino_backend, lease_budget=claim)
    service = DinoService(settings, root, factory)
    public_paths = PUBLIC_HEALTH_PATHS if signals is None else signals.policy.public_paths
    app = create_dino_app(service, signals=signals)
    return (
        wrap_inbound_app(app, security, bearer=True, public_paths=public_paths),
        service,
        security,
    )


def main(argv: list[str] | None = None) -> int:
    # Operators also start the front directly, so the origin is checked only when a parent
    # pinned one (required=False); the cold-start harness is such a parent.
    if (refused := child_origin_refusal(required=False)) is not None:
        return refused
    parser = argparse.ArgumentParser(description="Serve pinned local DINO image embeddings")
    parser.add_argument("--config", required=True)
    parser.add_argument("--project-root", required=True)
    args = parser.parse_args(argv)
    resolved = load_dino_service_settings(args.config, args.project_root)
    settings = require_dino_service_settings(resolved)
    with dino_environment(settings, resolved.project_paths.root):
        serve(settings, resolved.project_paths.root, credential_context=resolved)
    return 0


def serve(
    settings: DinoSettings, root: Path, *, credential_context: ResolvedRuntimeSettings | None = None
) -> None:
    signals = (
        None
        if credential_context is None
        else SignalContext.from_runtime(credential_context.settings)
    )
    app, _, security = compose_dino(
        settings, root, credential_context=credential_context, signals=signals
    )
    api = settings.api
    run_listener(
        # Refuses a listener without a drain (no loaded profile, or no drain deadline).
        draining_runner(None if signals is None else signals.drain),
        app,
        host=api.bind_host,
        port=api.port,
        workers=LISTENER_SERVER_WORKERS,
        backlog=bounded_int32(api.server_backlog),
        # No ``limit_concurrency`` (N037): it would answer plain-text 503 on the signal routes
        # of a saturated service; ``DinoBoundary`` bounds requests.
        timeout_keep_alive=int(bounded_wait(api.keep_alive_timeout_seconds)),
        timeout_graceful_shutdown=int(bounded_wait(api.server_graceful_shutdown_seconds)),
        access_log=api.access_log_enabled,
        server_header=api.server_header_enabled,
        reload=False,
        factory=False,
        ws="none",
        **security.uvicorn_kwargs(),
    )


if __name__ == "__main__":
    raise SystemExit(main())
