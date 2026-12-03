"""Standalone ``ocr-v1`` HTTP service and launcher: ``python -m image_correction.ocr_server``.

Routes: ``GET /health`` (public liveness), ``GET /ready`` (admission readiness and headroom),
``GET /v1/service-info`` and ``POST /v1/ocr``. The inbound key, TLS and proxy handling are the
shared service boundary; bytes, admission and time are bounded before any image is decoded.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.wait_limits import bounded_int32, bounded_wait

from .config import ResolvedRuntimeSettings
from .gpu_lease import OCR_LEASE_LABEL, gpu_lease_manager_from_settings
from .host_service_set import budgeted_lease_claim
from .ocr_contracts import (
    CLOUD_OCR_READERS,
    ERROR_STATUS,
    EVIDENCE_REQUEST_HEADER,
    EVIDENCE_WIRE_VERSION,
    OBSERVED_READERS,
    WIRE_VERSION,
    OcrError,
    OcrResponse,
    parse_ocr_request,
    response_bytes,
)
from .ocr_identity import line_boxes_status, reader_identity
from .ocr_service import OcrBackend, OcrService
from .ocr_settings import OcrSettings, load_ocr_service_settings, require_ocr_service_settings
from .ocr_supervisor import OcrSupervisor
from .ocr_vlm_reader import vlm_backend_from_settings
from .owned_service_events import LISTENER_SERVER_WORKERS, run_listener
from .process_origin import child_origin_refusal
from .service_boundary import InboundSecurity, load_inbound_security, wrap_inbound_app
from .service_drain import DrainHooks, draining_runner
from .service_signal_front import (
    ActiveRequests,
    SignalContext,
    SignalCounters,
    close_service,
    is_signal_request,
    with_signal_front,
)


def error_response(code: str) -> JSONResponse:
    """The one error body: a fixed code and its status, never a message or input."""
    return JSONResponse({"error": {"code": code}}, status_code=ERROR_STATUS.get(code, 503))


class _TooLargeError(RuntimeError):
    pass


class _MalformedBodyError(RuntimeError):
    pass


class _ResponseTooLargeError(RuntimeError):
    pass


class OcrBoundary:
    """Bound request bytes, concurrent requests, response bytes and elapsed time (ASGI).

    The body is read in full (and bounded) before the app sees it, and the app's response is
    captured and bounded before it is sent, so an oversized answer becomes a clean 502.
    """

    def __init__(
        self, app: ASGIApp, *, settings: OcrSettings, active: ActiveRequests | None = None
    ) -> None:
        self._app = app
        self._settings = settings
        self._active = active or ActiveRequests()

    async def _send_error(self, send: Send, code: str, request_id: str) -> None:
        response = error_response(code)
        response.headers["x-request-id"] = request_id
        await response({"type": "http"}, _no_receive, send)

    @staticmethod
    def _declared_length(scope: Scope) -> int:
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    return max(int(value), 0)
                except ValueError:
                    return 0
        return 0

    async def _serve(self, scope: Scope, receive: Receive, send: Send, request_id: str) -> None:
        api = self._settings.api
        body = bytearray()
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return  # the client left: nothing to answer, nothing started
            if message["type"] != "http.request":
                raise _MalformedBodyError
            body.extend(message.get("body", b""))
            if len(body) > api.max_request_bytes:
                raise _TooLargeError
            more = bool(message.get("more_body", False))
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return {"type": "http.disconnect"}
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        captured: list[Message] = []
        size = 0

        async def capture(message: Message) -> None:
            nonlocal size
            if message["type"] == "http.response.body":
                size += len(message.get("body", b""))
                if size > api.max_response_bytes:
                    raise _ResponseTooLargeError
            captured.append(message)

        await self._app(scope, replay, capture)
        for message in captured:
            if message["type"] == "http.response.start":
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        (b"x-request-id", request_id.encode("ascii")),
                    ],
                }
            await send(message)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        api = self._settings.api
        request_id = uuid4().hex
        if self._declared_length(scope) > api.max_request_bytes:
            await self._send_error(send, "request_too_large", request_id)
            return
        counted = not is_signal_request(scope)
        if counted and self._active.count >= api.max_concurrent_requests:
            await self._send_error(send, "service_busy", request_id)
            return
        self._active.count += counted
        task = asyncio.create_task(self._serve(scope, receive, send, request_id))

        def finished(owner: asyncio.Task[None]) -> None:
            self._active.count -= counted
            if not owner.cancelled():
                owner.exception()

        task.add_done_callback(finished)
        try:
            await asyncio.wait_for(asyncio.shield(task), self._settings.request_timeout_seconds)
        except TimeoutError:
            # The response can time out while a decoder still owns the request slot.
            task.cancel()
            await self._send_error(send, "request_timeout", request_id)
        except _TooLargeError:
            await self._send_error(send, "request_too_large", request_id)
        except _MalformedBodyError:
            await self._send_error(send, "invalid_request", request_id)
        except _ResponseTooLargeError:
            await self._send_error(send, "response_too_large", request_id)
        except asyncio.CancelledError:
            task.cancel()
            raise


async def _no_receive() -> Message:
    return {"type": "http.disconnect"}


def line_features(settings: OcrSettings) -> dict[str, Any]:
    """What a client may rely on in ``lines`` for the configured reader and task."""
    task = settings.paddle.task if settings.paddle is not None else None
    boxes = line_boxes_status(settings.reader, task)
    if settings.reader in OBSERVED_READERS:
        return {"boxes": boxes, "polygon": False, "confidence": False}
    identity = reader_identity(settings.reader)
    return {
        "boxes": boxes,
        "polygon": identity.polygon and boxes != "none",
        "confidence": identity.confidence,
    }


class _OcrSignals:
    """The OCR service's counters for ``service-signals/1`` (queue and slots count images)."""

    def __init__(self, service: OcrService) -> None:
        self._service = service

    def counters(self) -> SignalCounters:
        capacity = self._service.capacity()
        return SignalCounters(
            state=capacity["state"],
            requests_limit=capacity["requests_limit"],
            requests_active=capacity["requests_active"],
            queue_limit=capacity["queue_limit"],
            queue_depth=capacity["queue_depth"],
            slots_total=capacity["slots_total"],
            slots_busy=capacity["slots_busy"],
            loaded=capacity["loaded"],
            loading=capacity["loading"],
            unit="images",
            stranded=self._service.stranded,
            fault_code=self._service.fault_code,
            load=self._service.load_reading(),
            extra={
                key: capacity[key]
                for key in ("images_per_request_limit", "batch_images_limit", "batches_in_flight")
            },
        )


def create_ocr_app(service: OcrService, *, signals: SignalContext) -> FastAPI:
    settings, api = service.settings, service.settings.api

    async def close() -> None:
        # Readiness drops first; the queue then ends and the reader is stopped.
        service.begin_drain()
        await service.close()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        try:
            yield
        finally:
            await close_service(front, close)

    app = FastAPI(
        title="OCR service",
        version=WIRE_VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    active = ActiveRequests()
    service.bind_boundary_load(lambda: active.count)
    app.add_middleware(OcrBoundary, settings=settings, active=active)
    front = signals.front("ocr", _OcrSignals(service))
    # Release proof: the counters say closed, reader not started, nothing stranded.
    with_signal_front(app, front, drain=DrainHooks(close=close))

    @app.get("/health")
    async def health() -> JSONResponse:
        # Liveness fails only where a restart helps: a failed or closed service, or a reader
        # that cannot be reaped. Load, saturation and an unloaded reader never fail it.
        state = service.state
        reason: str | None = None
        if state in {"failed", "closed"}:
            reason = service.fault_code or state
        elif service.stranded:
            reason = "cleanup_failed"
        else:
            # A drain that could not prove the release (S2).
            reason = front.health_failure()
        if reason is not None:
            return JSONResponse({"status": "unavailable", "reason": reason}, status_code=503)
        return JSONResponse({"status": "ok", "service": "ocr", "protocol_version": WIRE_VERSION})

    @app.get("/v1/service-info")
    async def info() -> dict[str, Any]:
        identity = None if settings.reader in OBSERVED_READERS else reader_identity(settings.reader)
        return {
            "schema": WIRE_VERSION,
            "reader": settings.reader,
            "model": settings.model,
            "revision": settings.revision,
            "identity_sha256": service.identity_sha256,
            "task": settings.paddle.task if settings.paddle is not None else None,
            "replicable": front.replication.replicable,
            "signals": front.info_block(),
            "live_qualified": False,
            "licence_name": None if identity is None else identity.licence_name,
            "licence_source": None if identity is None else identity.licence_source,
            "lines": line_features(settings),
            "coordinate_frame": (
                "oriented_pixels" if settings.exif_orientation == "apply" else "stored_pixels"
            ),
            "limits": {
                "max_images_per_request": settings.max_images_per_request,
                "max_image_bytes": settings.max_image_bytes,
                "max_image_pixels": settings.max_image_pixels,
                "max_long_side": settings.max_long_side,
                "max_lines_per_image": settings.max_lines_per_image,
                "allowed_image_media_types": list(settings.allowed_image_media_types),
                "max_request_bytes": api.max_request_bytes,
                "max_response_bytes": api.max_response_bytes,
            },
            "capacity": service.capacity(),
            "lifecycle": service.snapshot(),
        }

    @app.post("/v1/ocr")
    async def read(raw_request: Request) -> Response:
        try:
            requested_evidence = raw_request.headers.get(EVIDENCE_REQUEST_HEADER)
            if requested_evidence not in (None, EVIDENCE_WIRE_VERSION):
                raise OcrError("invalid_request")
            if settings.cloud is not None and requested_evidence is None:
                raise OcrError("invalid_request")
            version = (
                EVIDENCE_WIRE_VERSION
                if requested_evidence is not None and settings.reader in OBSERVED_READERS
                else WIRE_VERSION
            )
            request = parse_ocr_request(await raw_request.body())
            if request.model != settings.model:
                raise OcrError("invalid_request")
            results = await service.read(request.images)
            if version == WIRE_VERSION:
                results = [item.model_copy(update={"observation": None}) for item in results]
            body = response_bytes(
                OcrResponse.model_validate(
                    {
                        "schema": version,
                        "model": settings.model,
                        "reader": settings.reader,
                        "identity_sha256": service.identity_sha256,
                        "results": tuple(results),
                    }
                )
            )
        except OcrError as error:
            return error_response(error.code)
        if len(body) > api.max_response_bytes:
            return error_response("response_too_large")
        return Response(
            body,
            media_type="application/json",
            headers={"X-Ocr-Protocol": version, "X-Ocr-Identity": service.identity_sha256},
        )

    return app


def build_backend(resolved: ResolvedRuntimeSettings, settings: OcrSettings) -> OcrBackend:
    """The reader backend of a profile: bounded VLM calls, or the worker supervisor."""
    if settings.reader == "vlm":
        return vlm_backend_from_settings(resolved, settings)
    if settings.reader in CLOUD_OCR_READERS:
        from .ocr_cloud_reader import cloud_backend_from_settings

        return cloud_backend_from_settings(resolved, settings)
    # The declared host set is checked (membership, exclusivity, byte admission); a budgeted
    # share also takes its ledger claim from it.
    claim = budgeted_lease_claim(resolved, "ocr")
    manager = gpu_lease_manager_from_settings(
        resolved.project_paths, settings.gpu_sharing, label=OCR_LEASE_LABEL, budget=claim
    )
    return OcrSupervisor(
        settings,
        resolved.project_paths,
        lease_manager=manager,
        base_environment=dict(os.environ),
    )


def compose_ocr(
    resolved: ResolvedRuntimeSettings,
    backend: OcrBackend | None = None,
    *,
    signals: SignalContext | None = None,
) -> tuple[ASGIApp, OcrService, InboundSecurity]:
    """Wire settings, backend, service and the inbound boundary; ``backend`` is a test seam.

    ``signals`` defaults to the profile's (the listener passes its own, to run its drain).
    """
    settings = require_ocr_service_settings(resolved)
    security = load_inbound_security(
        resolved.project_paths,
        inbound_api_key_file=settings.api.inbound_api_key_file,
        tls=settings.api.tls,
        credential_context=resolved,
    )
    service = OcrService(
        settings, build_backend(resolved, settings) if backend is None else backend
    )
    if signals is None:
        signals = SignalContext.from_runtime(resolved.settings)
    app = wrap_inbound_app(
        create_ocr_app(service, signals=signals),
        security,
        bearer=True,
        public_paths=signals.policy.public_paths,
    )
    return app, service, security


def serve(resolved: ResolvedRuntimeSettings) -> None:
    signals = SignalContext.from_runtime(resolved.settings)
    app, service, security = compose_ocr(resolved, signals=signals)
    api = service.settings.api
    run_listener(
        draining_runner(signals.drain),
        app,
        host=api.bind_host,
        port=api.port,
        workers=LISTENER_SERVER_WORKERS,
        backlog=bounded_int32(api.server_backlog),
        # No ``limit_concurrency``: uvicorn counts idle keep-alive connections against it and
        # would answer plain-text 503 on the signal routes. ``OcrBoundary`` bounds requests.
        timeout_keep_alive=int(bounded_wait(api.keep_alive_timeout_seconds)),
        timeout_graceful_shutdown=int(bounded_wait(api.server_graceful_shutdown_seconds)),
        access_log=api.access_log_enabled,
        server_header=api.server_header_enabled,
        reload=False,
        factory=False,
        ws="none",
        **security.uvicorn_kwargs(),
    )


def main(argv: list[str] | None = None) -> int:
    # Operators also start the front directly, so the origin is checked only when a parent
    # pinned one (required=False).
    if (refused := child_origin_refusal(required=False)) is not None:
        return refused
    parser = argparse.ArgumentParser(description="Serve the ocr-v1 text-reading service")
    parser.add_argument("--config", required=True)
    parser.add_argument("--project-root", required=True)
    args = parser.parse_args(argv)
    serve(load_ocr_service_settings(Path(args.config), Path(args.project_root)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
