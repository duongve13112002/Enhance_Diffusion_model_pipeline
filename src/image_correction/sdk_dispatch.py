"""Endpoint dispatch around SDK clients that own their own HTTP exchange.

The VLM and embedding clients call a pinned OpenAI SDK per endpoint. These dispatchers sit
above one SDK client per endpoint: they choose the endpoint with an :class:`EndpointPool`,
classify what a failed call proves with :func:`classify_sdk_failure`, and read the
``service-signals/1`` probes with a separate HTTP client that has the same trust and
credential. Both sets of clients stay unaware of each other.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, TypeVar

from image_correction.client_dispatch import (
    PROBE_BODY_MAX_BYTES,
    DispatchError,
    DispatchRun,
    DispatchStep,
    EndpointPool,
    IdentityOf,
    connect_failed,
    probe_body,
    ready_url,
    service_info_url,
)
from image_correction.endpoint_settings import DispatchSettings
from image_correction.outbound_tls import client_verify
from image_correction.service_demand import DemandService
from image_correction.service_dispatch import AttemptOutcome
from image_correction.service_signals import BACKEND_MISMATCH_CODE
from image_correction.wait_limits import bounded_wait

_T = TypeVar("_T")
# Protocol-bound: the service-signals/1 admission refusals, sent before any work started.
_REFUSAL_STATUSES = frozenset({429, 503})
# Protocol-bound: gateway and gateway-timeout answers may follow work that already ran.
_AMBIGUOUS_STATUSES = frozenset({502, 504})
# Protocol-bound: the statuses the attached gateway answers ``backend_identity_mismatch`` with
# (503 before the request was forwarded, 502 on a backend answer).
_MISMATCH_STATUSES = frozenset({502, 503})


def classify_sdk_failure(error: BaseException) -> tuple[AttemptOutcome | None, str | None]:
    """``(outcome, Retry-After)`` of a failure dispatch may act on, ``(None, None)`` otherwise.

    A 429 or 503 is the service refusing before it started; a 502 or 504, a read timeout or a
    connection that broke after connecting may follow work and is ambiguous; only a failed
    connect or connect timeout (:func:`connect_failed`, checked first because the SDK reports
    both a connect timeout and a read timeout as ``APITimeoutError``) proves nothing was
    sent. Every other failure is a definite answer and is surfaced unchanged by the caller.

    The attached VLM gateway's codes (S5) need no extra outcome: ``service_starting`` is a 503
    with ``Retry-After``, so it is a refusal whose advice the pool honours up to the call's
    deadline; ``backend_identity_mismatch`` is a 503 (before any work) or a 502 (on an answer)
    without ``Retry-After``, classified like any 503 or 502 here, and
    :func:`is_backend_mismatch` additionally excludes the endpoint for the rest of the call.
    """

    from openai import APIConnectionError, APIStatusError, APITimeoutError

    if isinstance(error, APIStatusError):
        status = error.status_code
        if status in _REFUSAL_STATUSES:
            return "refused_before_start", error.response.headers.get("retry-after")
        return ("ambiguous", None) if status in _AMBIGUOUS_STATUSES else (None, None)
    if isinstance(error, (APITimeoutError, APIConnectionError)) and connect_failed(error):
        return "not_sent", None
    if isinstance(error, (APITimeoutError, APIConnectionError, TimeoutError)):
        return "ambiguous", None
    return None, None


def is_backend_mismatch(error: BaseException) -> bool:
    """Whether ``error`` is the gateway saying its backend serves another model or release.

    The attached VLM gateway (S5) answers 503 before any work or 502 on a chat answer with the
    error code ``backend_identity_mismatch``. That is a configuration fault no wait clears, so
    the endpoint is excluded for the rest of the call: it is never retried, and another
    endpoint is used only as the call's retry class allows (``next_attempt``). The code is
    read only from a 502 or 503 status error whose body is the gateway's ``{"error": {"code"}}``
    shape as the SDK parses it.
    """

    from openai import APIStatusError

    if not isinstance(error, APIStatusError) or error.status_code not in _MISMATCH_STATUSES:
        return False
    body = error.body
    return isinstance(body, Mapping) and body.get("code") == BACKEND_MISMATCH_CODE


def build_sdk_pool(
    urls: tuple[str, ...],
    dispatch: DispatchSettings,
    identity_of: IdentityOf,
    clock: Callable[[], float],
    service: DemandService | None = None,
) -> EndpointPool:
    """The pure-compute pool of one SDK client (chat and embeddings carry no side effect).

    ``service`` names the pool in the ``service_demand_waiting`` gauge (S6); ``None`` keeps it out.
    """

    return EndpointPool(
        urls,
        retry_class="pure_compute",
        idempotent=dispatch.idempotent,
        policy=dispatch.policy,
        readings=dispatch.readings,
        capacity_poll_seconds=dispatch.capacity_poll_seconds,
        capacity_ttl_seconds=dispatch.capacity_ttl_seconds,
        cooldown_seconds=dispatch.cooldown_seconds,
        max_endpoint_attempts=dispatch.max_endpoint_attempts,
        identity_of=identity_of,
        clock=clock,
        service=service,
    )


def _stop_error(step: DispatchStep, last_error: BaseException | None) -> BaseException:
    if last_error is not None:
        return last_error
    if step.reason == "deadline_exceeded":
        return TimeoutError("dispatch deadline exceeded")
    return DispatchError(f"no endpoint could take the request ({step.reason})")


def _probe_target(step: DispatchStep) -> str:
    assert step.url is not None
    return ready_url(step.url) if step.probe == "ready" else service_info_url(step.url)


class SyncSdkDispatcher:
    """Run one blocking SDK call against the endpoint the pool chooses."""

    def __init__(
        self,
        pool: EndpointPool,
        *,
        ca_bundle: Path | None,
        auth_headers: Callable[[], dict[str, str]],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._pool = pool
        self._ca_bundle = ca_bundle
        self._auth_headers = auth_headers
        self._clock = clock
        self._sleep = sleep
        self._probe_client: Any = None
        self._probe_lock = threading.Lock()

    def call(self, invoke: Callable[[str, float], _T], timeout_seconds: float) -> _T:
        deadline = self._clock() + timeout_seconds
        run = self._pool.run(deadline)
        last_error: BaseException | None = None
        while True:
            step = run.step()
            if step.kind == "wait":
                assert step.until is not None
                try:
                    self._sleep(max(step.until - self._clock(), 0.0))
                except BaseException:
                    run.close()
                    raise
                continue
            if step.kind == "probe":
                self._probe(run, step)
                continue
            if step.kind == "stop":
                raise _stop_error(step, last_error)
            assert step.url is not None
            outcome: AttemptOutcome = "ambiguous"
            retry_after: str | None = None
            mismatch = False
            remaining = deadline - self._clock()
            if remaining <= 0:
                run.finish(step.url, "not_sent", None)
                run.close()
                raise TimeoutError("SDK request deadline expired before dispatch")
            try:
                result = invoke(step.url, min(timeout_seconds, remaining))
            except Exception as error:
                classified, advice = classify_sdk_failure(error)
                if classified is None:
                    outcome = "completed"
                    raise
                outcome, retry_after = classified, advice
                mismatch = is_backend_mismatch(error)
                last_error = error
                continue
            else:
                outcome = "completed"
                return result
            finally:
                run.finish(step.url, outcome, retry_after, exclude_for_call=mismatch)

    def _probe(self, run: DispatchRun, step: DispatchStep) -> None:
        import httpx

        assert step.url is not None and step.probe is not None and step.timeout is not None
        try:
            with self._probe_lock:
                # One client for all threads: two probes must not each build one and leak a pool.
                if self._probe_client is None:
                    self._probe_client = httpx.Client(
                        follow_redirects=False,
                        trust_env=False,
                        verify=client_verify(self._ca_bundle),
                    )
            target = _probe_target(step)
            headers = self._auth_headers()
        except BaseException:
            run.abandon_probe(step)
            raise
        try:
            with self._probe_client.stream(
                "GET",
                target,
                headers=headers,
                timeout=bounded_wait(step.timeout),
            ) as response:
                raw = bytearray()
                for chunk in response.iter_raw():
                    raw.extend(chunk)
                    if len(raw) > PROBE_BODY_MAX_BYTES:
                        break
                answer = (
                    response.status_code,
                    probe_body(bytes(raw)),
                    response.headers.get("retry-after"),
                )
        except httpx.HTTPError:
            run.probe_failed(step)
        except BaseException:
            run.abandon_probe(step)
            raise
        else:
            run.probe_done(step, *answer)

    def close(self) -> None:
        if self._probe_client is not None:
            self._probe_client.close()


class AsyncSdkDispatcher:
    """The cancellable counterpart of :class:`SyncSdkDispatcher`."""

    def __init__(
        self,
        pool: EndpointPool,
        *,
        ca_bundle: Path | None,
        auth_headers: Callable[[], dict[str, str]],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._pool = pool
        self._ca_bundle = ca_bundle
        self._auth_headers = auth_headers
        self._clock = clock
        self._sleep = sleep
        self._probe_client: Any = None

    async def call(
        self, invoke: Callable[[str, float], Awaitable[_T]], timeout_seconds: float
    ) -> _T:
        deadline = self._clock() + timeout_seconds
        run = self._pool.run(deadline)
        last_error: BaseException | None = None
        while True:
            step = run.step()
            if step.kind == "wait":
                assert step.until is not None
                try:
                    await self._sleep(max(step.until - self._clock(), 0.0))
                except BaseException:
                    run.close()
                    raise
                continue
            if step.kind == "probe":
                await self._probe(run, step)
                continue
            if step.kind == "stop":
                raise _stop_error(step, last_error)
            assert step.url is not None
            outcome: AttemptOutcome = "ambiguous"
            retry_after: str | None = None
            mismatch = False
            remaining = deadline - self._clock()
            if remaining <= 0:
                run.finish(step.url, "not_sent", None)
                run.close()
                raise TimeoutError("SDK request deadline expired before dispatch")
            try:
                result = await invoke(step.url, min(timeout_seconds, remaining))
            except Exception as error:
                classified, advice = classify_sdk_failure(error)
                if classified is None:
                    outcome = "completed"
                    raise
                outcome, retry_after = classified, advice
                mismatch = is_backend_mismatch(error)
                last_error = error
                continue
            else:
                outcome = "completed"
                return result
            finally:
                run.finish(step.url, outcome, retry_after, exclude_for_call=mismatch)

    async def _probe(self, run: DispatchRun, step: DispatchStep) -> None:
        import httpx

        assert step.url is not None and step.probe is not None and step.timeout is not None
        try:
            if self._probe_client is None:
                self._probe_client = httpx.AsyncClient(
                    follow_redirects=False, trust_env=False, verify=client_verify(self._ca_bundle)
                )
            target = _probe_target(step)
            headers = self._auth_headers()
        except BaseException:
            run.abandon_probe(step)
            raise
        try:
            async with self._probe_client.stream(
                "GET",
                target,
                headers=headers,
                timeout=bounded_wait(step.timeout),
            ) as response:
                raw = bytearray()
                async for chunk in response.aiter_raw():
                    raw.extend(chunk)
                    if len(raw) > PROBE_BODY_MAX_BYTES:
                        break
                answer = (
                    response.status_code,
                    probe_body(bytes(raw)),
                    response.headers.get("retry-after"),
                )
        except httpx.HTTPError:
            run.probe_failed(step)
        except BaseException:
            # A cancelled caller proves nothing about the endpoint; free the probe slot.
            run.abandon_probe(step)
            raise
        else:
            run.probe_done(step, *answer)

    async def close(self) -> None:
        if self._probe_client is not None:
            await self._probe_client.aclose()
