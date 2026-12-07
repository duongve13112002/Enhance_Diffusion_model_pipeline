"""Authenticated gateway in front of the managed llama.cpp Qwen VLM replicas.

``llama-server`` stays on loopback because its ``--api-key`` comparison is not constant
time and its TLS support is a compile-time option (N037). This gateway is the network
service instead (R2 WP12-A1, PM decision pending user review): it owns inbound key
authentication and TLS through ``service_boundary``, bounded admission (429), request
and response byte bounds, a request deadline (504) and the host GPU lease of every
replica through the supervisor pool. It forwards only non-streaming
``POST /v1/chat/completions`` for the configured model alias and never forwards the
caller's credential to the loopback replica.
"""

from __future__ import annotations

import asyncio
import binascii
import json
import math
import re
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from contextlib import ExitStack, asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from image_correction.json_depth import (
    JSON_SCHEMA_ENVELOPE_DEPTH,
    JSON_SCHEMA_REFUSAL_MARGIN,
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    loads_bounded,
)
from image_correction.wait_limits import bounded_int32, bounded_wait

from .concurrency import ServiceBusyError
from .gpu_lease import GPU_LEASE_CONFLICT_CODE, GPU_LEASE_CONFLICT_STATUS, GpuLeaseConflictError
from .image_headers import read_encoded_image_header
from .owned_service_events import LISTENER_SERVER_WORKERS, run_listener
from .qwen_service import (
    QwenLeaseStrandedError,
    QwenServiceError,
    QwenSupervisorPool,
    managed_qwen_supervisor_pool,
)
from .service_boundary import (
    ServiceBoundaryError,
    load_inbound_security,
    wrap_inbound_app,
)
from .service_drain import DrainHooks, draining_runner
from .service_signal_front import (
    SignalContext,
    SignalCounters,
    close_service,
    with_signal_front,
)
from .vlm_backend import (
    AttachedAdapter,
    AttachedBackendPool,
    BackendAdapter,
    BackendNotReadyError,
    BackendResponseRefusedError,
    LlamaCppAdapter,
    attached_pool,
)
from .vlm_runtime import (
    MAX_SEED,
    MAX_TOP_K,
    VLM_STAGE_ROLES,
    runtime_adapter,
    validate_stop_sequences,
)

# Protocol-bound: the only forwarded OpenAI-compatible operation.
_CHAT_ROUTE = "/v1/chat/completions"
# Protocol-bound: how often the close re-reads the pool for a returned replica lease; the
# wait itself is bounded by the profile's ``request_timeout_seconds``.
_LEASE_RELEASE_POLL_SECONDS = 0.05
# Protocol-bound: the WP10 request envelope the project Qwen client sends. Sampler and
# budget fields come from the runtime adapter table (``vlm_runtime.py``, N030).
_ENVELOPE_FIELDS = frozenset({"model", "messages", "n", "stream", "response_format"})
_MESSAGE_ROLES = frozenset({"system", "user", "assistant"})
# Parser-bound limits on the request shape (not deployment choices).
_MAX_MESSAGES = 64
_MAX_CONTENT_PARTS = 256
# Protocol-bound and safety-bound: the only accepted image URL form (WP10 inline images). It is
# also the SSRF rule for every backend kind: vLLM fetches http(s) and ``file`` media and SGLang
# fetches http(s), ``file://``, paths and bare base64, so a remote or local reference is never
# forwarded (S5; no profile key). The group captures the declared subtype that the decoded
# magic bytes must match.
_DATA_IMAGE_URL = re.compile(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]*={0,2})")
# Protocol-bound WP10 sampler ranges: (minimum, maximum, minimum inclusive).
# The selected vision profile supplies the separate temperature ceiling.
_FLOAT_SAMPLER_RANGES: dict[str, tuple[float, float, bool]] = {
    "top_p": (0.0, 1.0, False),
    "min_p": (0.0, 1.0, True),
    "presence_penalty": (-2.0, 2.0, True),
    "frequency_penalty": (-2.0, 2.0, True),
}
# No documented upper bound (the profile field has none either): only a positive finite number.
_REPETITION_PENALTY_RANGE = (0.0, math.inf, False)
# ``MAX_SEED`` is the signed 31-bit WP10 bound: inside uint32 and below llama.cpp's
# 0xFFFFFFFF "random seed" sentinel (N030 addendum).
_INTEGER_SAMPLER_RANGES: dict[str, tuple[int, int]] = {
    "top_k": (0, MAX_TOP_K),
    "seed": (0, MAX_SEED),
}


class VlmGatewayError(RuntimeError):
    """Gateway composition failed; the message names no path or credential."""


class _ResponseTooLargeError(RuntimeError):
    pass


class _RejectedRequestError(ValueError):
    """A request outside the WP10 contract; ``code`` is the public 400 error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class GatewayRequestPolicy:
    """The request contract the gateway enforces before any replica sees a byte.

    Every value comes from the gateway's own vision profile: the model alias, the
    largest configured stage output budget, the per-image and total image budgets and
    the ``vision.service`` request-shape caps (image count, pixel bound and
    ``json_schema`` byte and depth caps).
    """

    model_alias: str
    max_output_tokens: int
    max_image_bytes: int
    max_total_image_bytes: int
    max_images_per_request: int
    max_image_pixels: int
    max_json_schema_bytes: int
    max_json_schema_depth: int
    sampling_temperature_max: float
    max_tokens_field: str
    thinking_budget_field: str | None
    repetition_penalty_field: str
    allowed_fields: frozenset[str]

    def __post_init__(self) -> None:
        for value in (
            self.max_output_tokens,
            self.max_image_bytes,
            self.max_total_image_bytes,
            self.max_images_per_request,
            self.max_image_pixels,
            self.max_json_schema_bytes,
            self.max_json_schema_depth,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("gateway request budgets must be positive integers")
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("gateway total image budget is smaller than one image budget")
        if type(self.sampling_temperature_max) is not float or (
            not math.isfinite(self.sampling_temperature_max) or self.sampling_temperature_max < 0
        ):
            raise ValueError("gateway temperature limit must be a finite nonnegative number")


def gateway_request_policy(vision: Any) -> GatewayRequestPolicy:
    """Derive the gateway request policy from a validated managed vision profile."""

    service = vision.service
    if service is None:
        raise VlmGatewayError("VLM gateway requires a managed vision profile with a gateway")
    adapter = runtime_adapter(vision.runtime)
    return GatewayRequestPolicy(
        model_alias=vision.model_alias,
        max_output_tokens=max(
            vision.request_parameters(stage).max_output_tokens for stage in VLM_STAGE_ROLES
        ),
        max_image_bytes=vision.max_image_bytes,
        max_total_image_bytes=vision.max_total_image_bytes,
        max_images_per_request=service.max_images_per_request,
        max_image_pixels=service.max_image_pixels,
        max_json_schema_bytes=service.max_json_schema_bytes,
        max_json_schema_depth=service.max_json_schema_depth,
        sampling_temperature_max=vision.sampling_temperature_max,
        max_tokens_field=adapter.max_tokens_field,
        thinking_budget_field=adapter.thinking_budget_field,
        repetition_penalty_field=adapter.repetition_penalty_field,
        allowed_fields=_ENVELOPE_FIELDS | adapter.documented_wire_fields(),
    )


class UpstreamPost(Protocol):
    def __call__(
        self, url: str, body: bytes, *, timeout_seconds: float, max_response_bytes: int
    ) -> tuple[int, bytes]: ...


class _ForwardStop(threading.Event):
    """Wake both synchronous lease acquisition and the forwarder's async transport."""

    def __init__(self) -> None:
        super().__init__()
        self.signal: Future[None] = Future()

    def set(self) -> None:
        if not self.is_set():
            super().set()
            self.signal.set_result(None)


def post_to_replica(
    url: str, body: bytes, *, timeout_seconds: float, max_response_bytes: int
) -> tuple[int, bytes]:
    """POST one JSON body to a loopback replica and read a bounded response."""

    return asyncio.run(
        _post_before_deadline(
            url, body, time.monotonic() + timeout_seconds, time.monotonic, max_response_bytes, None
        )
    )


async def _read_replica(
    url: str, body: bytes, timeout_seconds: float, max_response_bytes: int
) -> tuple[int, bytes]:
    async with (
        httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(bounded_wait(timeout_seconds)),
        ) as client,
        client.stream(
            "POST", url, content=body, headers={"content-type": "application/json"}
        ) as response,
    ):
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > max_response_bytes:
                raise _ResponseTooLargeError
            chunks.append(chunk)
        return response.status_code, b"".join(chunks)


async def _post_before_deadline(
    url: str,
    body: bytes,
    deadline: float,
    clock: Callable[[], float],
    max_response_bytes: int,
    stop: _ForwardStop | None,
) -> tuple[int, bytes]:
    remaining = deadline - clock()
    if remaining <= 0 or (stop is not None and stop.is_set()):
        raise TimeoutError
    exchange = asyncio.create_task(_read_replica(url, body, remaining, max_response_bytes))
    stopped = asyncio.wrap_future(stop.signal) if stop is not None else None
    watches = (exchange,) if stopped is None else (exchange, stopped)
    await asyncio.wait(
        watches,
        timeout=bounded_wait(max(0.0, deadline - clock())),
        return_when=asyncio.FIRST_COMPLETED,
    )
    if exchange.done() and clock() < deadline and not (stop is not None and stop.is_set()):
        return exchange.result()
    # Cancel once, then let the stream and client exit before the lease owner unwinds.
    exchange.cancel()
    with suppress(asyncio.CancelledError, httpx.HTTPError, _ResponseTooLargeError):
        await exchange
    raise TimeoutError


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code}})


class _GatewaySignals:
    """The gateway's counters for ``service-signals/1`` (no queue; a slot is one replica)."""

    def __init__(self, pool: GatewayPool, settings: Any, active: Callable[[], int]) -> None:
        self._pool = pool
        self._settings = settings
        self._active = active

    def counters(self) -> SignalCounters:
        pool = self._pool
        if isinstance(pool, AttachedBackendPool):
            return pool.signal_counters(self._settings.max_concurrent_requests, self._active())
        replicas = pool.supervisors
        stranded = any(replica.stranded for replica in replicas)
        state: Literal["serving", "closed", "failed"] = "serving"
        if pool.closed:
            state = "closed"
        elif stranded:
            # A replica whose stop failed still holds its GPU lease: only a restart helps.
            state = "failed"
        return SignalCounters(
            state=state,
            requests_limit=self._settings.max_concurrent_requests,
            requests_active=self._active(),
            queue_limit=0,
            queue_depth=0,
            slots_total=len(replicas),
            slots_busy=pool.busy_replicas,
            loaded=any(replica.loaded for replica in replicas),
            unit="requests",
            fault_code="gpu_lease_stranded" if stranded else None,
            load=pool.load_reading(),
        )


GatewayPool = QwenSupervisorPool | AttachedBackendPool


def create_vlm_gateway_app(
    pool: GatewayPool,
    settings: Any,
    *,
    policy: GatewayRequestPolicy,
    upstream_post: UpstreamPost = post_to_replica,
    clock: Callable[[], float] = time.monotonic,
    signals: SignalContext | None = None,
    adapter: BackendAdapter | None = None,
) -> FastAPI:
    """Create the bounded gateway; replicas start only for an admitted request.

    ``signals`` is the ``service-signals/1`` seam: ``serve_vlm_gateway`` always passes it from
    the profile; only unit tests of the chat wire alone omit it. ``adapter`` is the backend
    kind's answer filter (the supervised llama.cpp path when omitted: every answer unchanged);
    an attached pool starts its poller with the app and stops it with the drain.
    """

    active = 0
    model_alias = policy.model_alias
    backend = LlamaCppAdapter() if adapter is None else adapter

    def stop_when_released() -> None:
        # A request the drain cancelled has set its cancel event, but its worker thread keeps the
        # replica lease until the upstream call returns, at most the request timeout; the pool
        # refuses to stop before that. A lease still held past it fails the close (and the drain).
        # The wall clock, not the injected request clock: a test clock may never advance.
        limit = time.monotonic() + settings.request_timeout_seconds
        while pool.busy_replicas and time.monotonic() < limit:
            time.sleep(_LEASE_RELEASE_POLL_SECONDS)
        pool.stop()

    async def close() -> None:
        await asyncio.to_thread(stop_when_released)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        try:
            if isinstance(pool, (AttachedBackendPool, QwenSupervisorPool)):
                pool.start()
            yield
        finally:
            await close_service(front, close)

    # No generated documentation routes: they would be reachable only with the key, and
    # the gateway publishes its contract in docs instead (QA P3-2).
    app = FastAPI(
        title="Qwen VLM Gateway",
        version="vlm-gateway-v1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    front = (
        None
        if signals is None
        else signals.front("qwen-vlm-gateway", _GatewaySignals(pool, settings, lambda: active))
    )
    if front is not None:
        # An attached backend is the operator's resident model: a clean stop proves no release.
        resident = isinstance(pool, AttachedBackendPool)
        with_signal_front(app, front, drain=DrainHooks(close=close, resident=resident))

    @app.get("/health", response_model=None)
    async def health() -> dict[str, str] | JSONResponse:
        reason = None if front is None else front.health_failure()
        if reason is not None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "qwen-vlm-gateway",
                    "protocol_version": "v1",
                    "reason": reason,
                },
            )
        return {"status": "alive", "service": "qwen-vlm-gateway", "protocol_version": "v1"}

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [{"id": model_alias, "object": "model", "owned_by": "project"}],
        }

    @app.get("/v1/service-info")
    async def service_info() -> dict[str, Any]:
        return {
            **({} if front is None else {"signals": front.info_block()}),
            "schema_version": "0.1",
            "service": "qwen-vlm-gateway",
            "model": model_alias,
            "capacity": {
                "max_concurrent_requests": settings.max_concurrent_requests,
                "max_request_bytes": settings.max_request_bytes,
                "max_response_bytes": settings.max_response_bytes,
                "request_timeout_seconds": settings.request_timeout_seconds,
                "active_requests": active,
                "replicas": len(pool.supervisors),
            },
            "gpu_lease": [supervisor.gpu_lease_snapshot() for supervisor in pool.supervisors],
            **({"backend": pool.backend_info()} if isinstance(pool, AttachedBackendPool) else {}),
        }

    @app.post(_CHAT_ROUTE)
    async def chat_completions(request: Request) -> Response:
        nonlocal active
        if active >= settings.max_concurrent_requests:
            return _error(429, "overloaded")
        deadline = clock() + settings.request_timeout_seconds
        cancel = _ForwardStop()
        # Taken last, directly before the ``try``: nothing between the count and its release
        # can raise.
        active += 1
        release_now = True

        def return_slot(worker: asyncio.Future[tuple[int, bytes]]) -> None:
            nonlocal active
            active -= 1
            if not worker.cancelled():
                worker.exception()

        try:
            async with asyncio.timeout(settings.request_timeout_seconds):
                body = await _bounded_body(request, settings.max_request_bytes)
                if body is None:
                    return _error(413, "request_too_large")
                try:
                    forwarded = validate_gateway_request(body, policy)
                except _RejectedRequestError as rejected:
                    return _error(400, rejected.code)
                forwarding = asyncio.ensure_future(
                    asyncio.to_thread(
                        _forward, pool, upstream_post, forwarded, deadline, cancel, clock, settings
                    )
                )
                try:
                    status, payload = await asyncio.shield(forwarding)
                except asyncio.CancelledError:
                    # A running thread cannot be interrupted, so it keeps the slot until it
                    # ends; the handler does not wait for it.
                    cancel.set()
                    release_now = False
                    forwarding.add_done_callback(return_slot)
                    raise
        except TimeoutError:
            cancel.set()
            return _error(504, "deadline_exceeded")
        except asyncio.CancelledError:
            # Cancelled by the drain (or a disconnect): the worker thread stops waiting too.
            cancel.set()
            raise
        except ServiceBusyError:
            return _error(429, "overloaded")
        except BackendNotReadyError as not_ready:
            return _error(503, not_ready.code)
        except GpuLeaseConflictError:
            return _error(GPU_LEASE_CONFLICT_STATUS, GPU_LEASE_CONFLICT_CODE)
        except _ResponseTooLargeError:
            return _error(502, "response_too_large")
        except QwenLeaseStrandedError:
            return _error(503, "gpu_lease_stranded")
        except (QwenServiceError, httpx.HTTPError):
            return _error(503, "upstream_unavailable")
        finally:
            if release_now:
                active -= 1
        try:
            status, payload = backend.finish(status, payload)
        except BackendResponseRefusedError as refused:
            return _error(refused.status, refused.code)
        if status == 200:
            try:
                if not _is_json_object(payload):
                    return _error(502, "invalid_upstream_response")
            except _RejectedRequestError:
                return _error(502, "invalid_upstream_response")
        return Response(content=payload, status_code=status, media_type="application/json")

    return app


def _forward(
    pool: GatewayPool,
    upstream_post: UpstreamPost,
    body: bytes,
    deadline: float,
    cancel: _ForwardStop,
    clock: Callable[[], float],
    settings: Any,
) -> tuple[int, bytes]:
    with pool.lease(deadline=deadline, cancel_event=cancel) as supervisor:
        remaining = deadline - clock()
        if remaining <= 0 or cancel.is_set():
            raise TimeoutError
        url = f"{supervisor.base_url}/chat/completions"
        if upstream_post is post_to_replica:
            return asyncio.run(
                _post_before_deadline(
                    url, body, deadline, clock, settings.max_response_bytes, cancel
                )
            )
        return upstream_post(
            url,
            body,
            timeout_seconds=remaining,
            max_response_bytes=settings.max_response_bytes,
        )


async def _bounded_body(request: Request, limit: int) -> bytes | None:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        return None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _unique_object(pairs: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _RejectedRequestError("invalid_request")
        result[key] = value
    return result


def _reject_constant(_: str) -> Any:
    raise _RejectedRequestError("invalid_request")


def validate_gateway_request(body: bytes, policy: GatewayRequestPolicy) -> bytes:
    """Validate one chat request and return the canonical body to forward.

    Only the WP10 fields are accepted; every image is an inline PNG, JPEG or WebP data
    URL within the configured byte budgets; ``n`` is forced to 1 and streaming stays
    off. Raises ``_RejectedRequestError`` with the public error code otherwise.
    """

    try:
        payload = loads_bounded(
            body,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=(
                policy.max_json_schema_depth
                + JSON_SCHEMA_ENVELOPE_DEPTH
                + JSON_SCHEMA_REFUSAL_MARGIN
            ),
        )
    except _RejectedRequestError:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise _RejectedRequestError("invalid_request") from None
    if not isinstance(payload, dict):
        raise _RejectedRequestError("invalid_request")
    if set(payload) - policy.allowed_fields:
        raise _RejectedRequestError("unsupported_field")
    if payload.get("stream", False) is not False:
        raise _RejectedRequestError("streaming_unsupported")
    if payload.get("model") != policy.model_alias:
        raise _RejectedRequestError("model_not_supported")
    choices = payload.get("n", 1)
    if type(choices) is not int or choices != 1:
        raise _RejectedRequestError("unsupported_choice_count")
    budget = payload.get(policy.max_tokens_field)
    if type(budget) is not int or not 1 <= budget <= policy.max_output_tokens:
        raise _RejectedRequestError("max_tokens_exceeded")
    _validate_messages(payload.get("messages"), policy)
    _validate_sampler_fields(payload, policy)
    _validate_response_format(payload.get("response_format"), policy)
    payload["n"] = 1
    payload["stream"] = False
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _validate_messages(messages: object, policy: GatewayRequestPolicy) -> None:
    if not isinstance(messages, list) or not 1 <= len(messages) <= _MAX_MESSAGES:
        raise _RejectedRequestError("invalid_request")
    total_image_bytes = 0
    images = 0
    for message in messages:
        if (
            not isinstance(message, dict)
            or set(message) != {"role", "content"}
            or message["role"] not in _MESSAGE_ROLES
        ):
            raise _RejectedRequestError("invalid_request")
        content = message["content"]
        if isinstance(content, str):
            continue
        if not isinstance(content, list) or not 1 <= len(content) <= _MAX_CONTENT_PARTS:
            raise _RejectedRequestError("invalid_request")
        for part in content:
            if not isinstance(part, dict):
                raise _RejectedRequestError("invalid_request")
            if part.get("type") == "text" and set(part) == {"type", "text"}:
                if not isinstance(part["text"], str):
                    raise _RejectedRequestError("invalid_request")
                continue
            if part.get("type") != "image_url" or set(part) != {"type", "image_url"}:
                raise _RejectedRequestError("unsupported_content")
            images += 1
            # Count before decoding, so an oversized request decodes nothing more.
            if images > policy.max_images_per_request:
                raise _RejectedRequestError("image_count_exceeded")
            total_image_bytes += _inline_image_bytes(part["image_url"], policy)
            if total_image_bytes > policy.max_total_image_bytes:
                raise _RejectedRequestError("image_budget_exceeded")


def _inline_image_bytes(image_url: object, policy: GatewayRequestPolicy) -> int:
    """Return the decoded size of one inline image; any other URL is rejected.

    The decoded bytes must be a decodable PNG, JPEG or WebP within the pixel bound whose
    magic bytes match the declared subtype (QA round 2); only the header is read.
    """

    if not isinstance(image_url, dict) or set(image_url) != {"url"}:
        raise _RejectedRequestError("unsupported_content")
    url = image_url["url"]
    match = _DATA_IMAGE_URL.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        # http(s), file, ftp and every other scheme would make a replica fetch a URL.
        raise _RejectedRequestError("unsupported_image_url")
    declared = f"image/{match.group(1)}"
    encoded = match.group(2)
    if not encoded or len(encoded) % 4:
        raise _RejectedRequestError("invalid_image")
    # Bound the size before decoding any byte.
    size = len(encoded) // 4 * 3 - (len(encoded) - len(encoded.rstrip("=")))
    if size > policy.max_image_bytes:
        raise _RejectedRequestError("image_budget_exceeded")
    try:
        decoded = binascii.a2b_base64(encoded, strict_mode=True)
    except binascii.Error:
        raise _RejectedRequestError("invalid_image") from None
    try:
        header = read_encoded_image_header(decoded, max_image_pixels=policy.max_image_pixels)
    except ValueError:
        # Undecodable, unsupported or over the pixel bound; no detail is echoed.
        raise _RejectedRequestError("invalid_image") from None
    if header.media_type != declared:
        raise _RejectedRequestError("image_type_mismatch")
    return len(decoded)


def _in_float_range(value: object, bounds: tuple[float, float, bool]) -> bool:
    minimum, maximum, minimum_inclusive = bounds
    # JSON integers such as ``1`` are accepted as numbers; ``bool`` is not a number here.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        # A JSON integer beyond the float range (``10**400``) raises OverflowError; it
        # is a client error, never a 500 (QA round 3 P3-A).
        number = float(value)
    except (OverflowError, ValueError):
        return False
    if not math.isfinite(number):
        return False
    above_minimum = number >= minimum if minimum_inclusive else number > minimum
    return above_minimum and number <= maximum


def _validate_sampler_fields(payload: dict[str, Any], policy: GatewayRequestPolicy) -> None:
    ranges = _FLOAT_SAMPLER_RANGES | {
        "temperature": (0.0, policy.sampling_temperature_max, True),
        policy.repetition_penalty_field: _REPETITION_PENALTY_RANGE,
    }
    for name, bounds in ranges.items():
        value = payload.get(name)
        if value is not None and not _in_float_range(value, bounds):
            raise _RejectedRequestError("invalid_request")
    for name, (minimum, maximum) in _INTEGER_SAMPLER_RANGES.items():
        value = payload.get(name)
        if value is not None and (type(value) is not int or not minimum <= value <= maximum):
            raise _RejectedRequestError("invalid_request")
    if policy.thinking_budget_field is not None:
        thinking = payload.get(policy.thinking_budget_field)
        if thinking is not None and (
            type(thinking) is not int or not 0 <= thinking <= policy.max_output_tokens
        ):
            raise _RejectedRequestError("max_tokens_exceeded")
    stop = payload.get("stop")
    if stop is not None:
        if not isinstance(stop, list):
            raise _RejectedRequestError("invalid_request")
        try:
            # WP10 stop contract: at most four unique, non-empty, NUL-free sequences of
            # at most 64 characters each.
            validate_stop_sequences(tuple(stop))
        except ValueError:
            raise _RejectedRequestError("invalid_request") from None
    template = payload.get("chat_template_kwargs")
    if template is not None and (
        not isinstance(template, dict)
        or set(template) != {"enable_thinking"}
        or type(template["enable_thinking"]) is not bool
    ):
        raise _RejectedRequestError("invalid_request")


def _validate_response_format(response_format: object, policy: GatewayRequestPolicy) -> None:
    if response_format is None:
        return
    if not isinstance(response_format, dict):
        raise _RejectedRequestError("invalid_request")
    kind = response_format.get("type")
    if kind == "json_object" and set(response_format) == {"type"}:
        return
    if kind == "json_schema" and set(response_format) == {"type", "json_schema"}:
        schema = response_format["json_schema"]
        if (
            isinstance(schema, dict)
            and set(schema) <= {"name", "strict", "schema", "description"}
            and isinstance(schema.get("schema"), dict)
        ):
            _bound_json_schema(schema, policy)
            return
    raise _RejectedRequestError("invalid_request")


def _bound_json_schema(json_schema: dict[str, Any], policy: GatewayRequestPolicy) -> None:
    """Cap the nesting of ``schema`` and the compact byte size of ``json_schema``.

    Grammar compilation on the replica grows with both (QA round 2). Depth counts dict
    and list containers, the schema root being depth 1, and is measured iteratively
    before the size, so a deep schema is never re-serialized.
    """

    stack: list[tuple[dict[str, Any] | list[Any], int]] = [(json_schema["schema"], 1)]
    while stack:
        node, depth = stack.pop()
        if depth > policy.max_json_schema_depth:
            raise _RejectedRequestError("json_schema_too_deep")
        children: Iterable[Any] = node.values() if isinstance(node, dict) else node
        stack.extend((child, depth + 1) for child in children if isinstance(child, dict | list))
    encoded = json.dumps(json_schema, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > policy.max_json_schema_bytes:
        raise _RejectedRequestError("json_schema_too_large")


def _is_json_object(payload: bytes) -> bool:
    try:
        return isinstance(loads_bounded(payload, max_depth=MAX_STORED_JSON_DEPTH), dict)
    except JsonDepthError:
        raise _RejectedRequestError("invalid_upstream_response") from None
    except (UnicodeError, ValueError):
        return False


def serve_vlm_gateway(
    resolved: Any,
    *,
    run_server: Callable[..., None] | None = None,
    pool_factory: Callable[[Any], QwenSupervisorPool] = managed_qwen_supervisor_pool,
    attached_factory: Callable[[Any], tuple[AttachedBackendPool, AttachedAdapter]] = attached_pool,
) -> None:
    """Serve the configured gateway and always stop every owned replica.

    ``run_server`` is a test seam; the default is the draining listener (S2). An ``attached``
    profile fronts a vLLM or SGLang server the operator started: the pool owns only a poller.
    """

    from .host_service_set import HostServiceSetError, validate_host_service_set
    from .managed_service_server import ManagedServiceServerError, managed_runtime_environment

    vision = resolved.settings.vision
    if vision is None or vision.deployment_mode == "external" or vision.service is None:
        raise VlmGatewayError("VLM gateway requires a managed vision profile with a gateway")
    service = vision.service
    try:
        security = load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=service.inbound_api_key_file,
            tls=service.tls,
            credential_context=resolved,
        )
    except ServiceBoundaryError as error:
        raise VlmGatewayError(str(error)) from None
    try:
        validate_host_service_set(resolved, "vlm")
    except HostServiceSetError as error:
        raise VlmGatewayError(str(error)) from error
    # The gateway's own caches and temporary files stay under its service scope, as for
    # every other managed listener (decision 369).
    with ExitStack() as scope:
        try:
            scope.enter_context(managed_runtime_environment(resolved, service.service_id))
        except ManagedServiceServerError as error:
            raise VlmGatewayError(str(error)) from error
        pool: GatewayPool
        adapter: BackendAdapter
        if vision.deployment_mode == "attached":
            pool, adapter = attached_factory(vision)
        else:
            pool, adapter = pool_factory(resolved), LlamaCppAdapter()
        try:
            signals = SignalContext.from_runtime(resolved.settings)
            app = create_vlm_gateway_app(
                pool,
                service,
                policy=gateway_request_policy(vision),
                signals=signals,
                adapter=adapter,
            )
            run_listener(
                draining_runner(signals.drain) if run_server is None else run_server,
                wrap_inbound_app(
                    app, security, bearer=True, public_paths=signals.policy.public_paths
                ),
                host=service.bind_host,
                port=service.port,
                workers=LISTENER_SERVER_WORKERS,
                backlog=bounded_int32(service.server_backlog),
                # QA P3-10: uvicorn's connection guard (503 text/plain) sits above the
                # application admission bound (429 ``overloaded``), so an admitted-but-full
                # gateway answers 429. It counts every open connection before
                # authentication, including idle keep-alive connections and the pollers of
                # ``/ready``: an operator sizes ``max_open_connections`` for them (S1, Q2).
                limit_concurrency=bounded_int32(service.max_open_connections),
                timeout_keep_alive=int(bounded_wait(service.keep_alive_timeout_seconds)),
                timeout_graceful_shutdown=int(bounded_wait(service.graceful_shutdown_seconds)),
                access_log=service.access_log_enabled,
                server_header=service.server_header_enabled,
                reload=False,
                factory=False,
                ws="none",
                **security.uvicorn_kwargs(),
            )
        finally:
            if not pool.closed:
                pool.stop()


__all__ = [
    "GatewayRequestPolicy",
    "VlmGatewayError",
    "create_vlm_gateway_app",
    "gateway_request_policy",
    "post_to_replica",
    "serve_vlm_gateway",
    "validate_gateway_request",
]
