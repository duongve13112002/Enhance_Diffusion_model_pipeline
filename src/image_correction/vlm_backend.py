"""Backend adapters of the VLM gateway (R3-SERVICE-RESOURCES S5; decisions 315, 371, 373, 408).

The gateway fronts one of three OpenAI-compatible chat servers. ``llama_cpp`` is the supervised
``llama-server`` replicas of ``qwen_service`` (unchanged: its adapter passes every answer through).
``vllm`` and ``sglang`` are *attached*: an operator started the server, the gateway starts and stops
nothing, and the model and version it serves are declared by the profile, not verified at the
weight level (``identity: declared``). What the gateway can check it checks on every poll and fails
closed on any doubt:

* the backend answers its health route with 200;
* ``/v1/models`` lists exactly the configured alias (exact string equality);
* the backend reports the declared release (vLLM ``GET /version``, SGLang ``GET /server_info``);
* every 200 chat answer echoes the alias as ``model`` (a consistency check: vLLM v0.30.0 answers
  with its first served name, SGLang v0.5.20 echoes the request's model name, so only the
  ``/v1/models`` poll above proves the served name; ``docs/note/R3-served-model-identity.md``);
* with a ``vision.served_model.reported_root`` the listing's ``root`` equals it exactly (vLLM lists
  the raw ``--model`` argument; a self-report, not a revision or a hash).

A backend that cannot be read, that answers outside the pinned protocol, or that reports another
alias or version is never served, and nothing falls back to another backend, replica or model. The
optional ``/metrics`` scrape only enriches the capacity block; readiness never depends on it.

Wire shapes (pinned sources, ``docs/note/R3-s5-backend-protocols.md``): vLLM v0.30.0 ``/health``
200/503, ``/version`` ``{"version": ...}``, ``/v1/models`` OpenAI list, ``/metrics`` Prometheus text
with ``vllm:`` gauges; SGLang v0.5.20 ``/health`` 200/503 (it may generate one token),
``/v1/models``, ``/server_info`` with a ``"version"`` key, ``/metrics`` only with
``--enable-metrics``.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

from image_correction.wait_limits import bounded_wait

from .concurrency import ServiceBusyError
from .json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from .service_signal_front import SignalCounters
from .service_signals import BACKEND_MISMATCH_CODE, SERVICE_STARTING_CODE, ServiceState
from .vlm_runtime import attached_freshness_seconds
from .vlm_served_identity import ServedModelExpectation, served_text_matches

_LOGGER = logging.getLogger(__name__)

AttachedKind = Literal["vllm", "sglang"]

# Parser-bound: the largest probe body read (health, models, version, metrics). SGLang's
# ``/server_info`` carries the resolved server arguments; a larger body is a protocol error.
PROBE_BODY_BYTES = 4_194_304
# Parser-bound: the longest version string accepted from a backend (it is echoed in service-info).
_MAX_VERSION_CHARACTERS = 64
_VERSION_TEXT = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]*")
# PEP 440 local version label: the build tag a CUDA wheel may append to the public version.
_LOCAL_LABEL = re.compile(r"\+[0-9A-Za-z]+(?:[._-][0-9A-Za-z]+)*")
_METRIC_NAME = re.compile(r"[A-Za-z_:][A-Za-z0-9_:]*")
_METRIC_VALUE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_METRIC_TIMESTAMP = re.compile(r"-?[0-9]+")
# Parser-bound: an exact integer count in a float gauge (2**53 is where floats stop being exact).
_MAX_GAUGE_COUNT = 2**53

# Protocol-bound: the not-ready reasons a reading carries (service-info ``backend.reason``).
REASON_UNREACHABLE = "backend_unreachable"
REASON_UNHEALTHY = "backend_unhealthy"
REASON_IDENTITY = BACKEND_MISMATCH_CODE
REASON_VERSION = "backend_version_mismatch"
REASON_PROTOCOL = "backend_protocol_error"
# The classification rule (S5 integration, review P3-2): an HTTP 200 whose body the pinned
# protocol refuses (another model or release, an unreadable model list or version, an oversize
# body) is a configuration fault no wait clears. It is operator-visible (one WARNING per episode,
# the fixed ``/ready`` reason, the ``service_ready_fault`` gauge) and carries no ``Retry-After``;
# clients exclude the endpoint (``backend_identity_mismatch``). A non-200 status or a transport
# failure on any route, a single version-route 404 included, is transient: ``backend_unhealthy``
# or ``backend_unreachable``, chat code ``upstream_unavailable`` with ``Retry-After``.
_FAULT_REASONS = frozenset({REASON_IDENTITY, REASON_VERSION, REASON_PROTOCOL})


class BackendProtocolError(ValueError):
    """A backend answer outside the pinned protocol; the message never carries body content."""


class BackendIdentityError(BackendProtocolError):
    """The backend lists another model than the configured alias."""


class BackendVersionError(BackendProtocolError):
    """The backend reports another release than the declared one, or none that can be read."""


class BackendNotReadyError(RuntimeError):
    """No fresh, ready reading: ``code`` is the fixed public 503 code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class BackendResponseRefusedError(RuntimeError):
    """A backend chat answer the gateway will not pass on; ``status`` and ``code`` are fixed."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class AttachedPoolError(RuntimeError):
    """The attached pool could not stop cleanly (a request lease or the poller is still alive)."""


def _json_object(body: bytes) -> dict[str, Any]:
    try:
        parsed = loads_bounded(body, max_depth=MAX_STORED_JSON_DEPTH)
    except (UnicodeError, ValueError, RecursionError):
        raise BackendProtocolError("backend answer is not bounded JSON") from None
    if not isinstance(parsed, dict):
        raise BackendProtocolError("backend answer is not a JSON object")
    return parsed


def require_listed_alias(body: bytes, alias: str) -> None:
    """Accept ``GET /v1/models`` only when it lists exactly one model whose id is ``alias``."""

    listed = _json_object(body).get("data")
    if not isinstance(listed, list):
        raise BackendProtocolError("backend model list has no data array")
    identifiers: list[str] = []
    for entry in listed:
        identifier = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(identifier, str):
            raise BackendProtocolError("backend model entry has no string id")
        identifiers.append(identifier)
    if identifiers != [alias]:
        raise BackendIdentityError("backend does not serve exactly the configured model alias")


def require_listed_served_model(body: bytes, alias: str, reported_root: str | None) -> None:
    """``require_listed_alias`` plus, when the profile pins one, the listing's exact ``root``.

    ``reported_root`` is ``vision.served_model.reported_root`` (R3-VLM-NEUTRAL R2): vLLM lists
    the raw ``--model`` argument there. A missing, non-text or different root is an identity
    mismatch; ``None`` (artifact_proof ``declared_only``) asks the runtime for nothing more.
    """

    require_listed_alias(body, alias)
    if reported_root is None:
        return
    listed = _json_object(body)["data"]
    if not served_text_matches(reported_root, listed[0].get("root")):
        raise BackendIdentityError("backend model root differs from the pinned reported root")


def parse_reported_version(body: bytes) -> str:
    """The ``version`` string of a ``/version`` or ``/server_info`` answer, bounded and plain."""

    version = _json_object(body).get("version")
    if (
        not isinstance(version, str)
        or len(version) > _MAX_VERSION_CHARACTERS
        or _VERSION_TEXT.fullmatch(version) is None
    ):
        raise BackendVersionError("backend reports no readable version")
    return version


def release_matches(declared_release: str, reported: str) -> bool:
    """True when ``reported`` is the declared release (``v0.30.0`` reports ``0.30.0``).

    A PEP 440 local label (``0.30.0+cu130``) names a build of that public version and is accepted;
    any other suffix, prefix or case difference is another version.
    """

    public = declared_release.removeprefix("v")
    if not public:
        return False
    if reported == public:
        return True
    return (
        reported.startswith(public) and _LOCAL_LABEL.fullmatch(reported[len(public) :]) is not None
    )


def _skip_labels(line: str, start: int) -> int:
    """Index after the label set that opens at ``line[start] == "{"``."""

    index = start + 1
    quoted = False
    while index < len(line):
        character = line[index]
        if quoted:
            if character == "\\":
                index += 2
                continue
            if character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character == "}":
            return index + 1
        index += 1
    raise BackendProtocolError("unterminated metric label set")


def parse_prometheus_gauges(text: str, names: Sequence[str]) -> dict[str, int]:
    """Sum the requested count gauges of a Prometheus text exposition (format 0.0.4).

    Only the requested names are read; every other line is ignored. A requested sample must carry
    a finite, non-negative whole number (a count of requests) and may not repeat the same label
    set; otherwise ``BackendProtocolError``. A name that does not appear is absent from the result.
    """

    wanted = frozenset(names)
    totals: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for raw in text.split("\n"):
        line = raw.rstrip("\r").lstrip()
        if not line or line.startswith("#"):
            continue
        matched = _METRIC_NAME.match(line)
        if matched is None or matched.group(0) not in wanted:
            continue
        name = matched.group(0)
        end = matched.end()
        labels = ""
        if end < len(line) and line[end] == "{":
            label_end = _skip_labels(line, end)
            labels = line[end:label_end]
            end = label_end
        fields = line[end:].split()
        if (
            not fields
            or len(fields) > 2
            or (len(fields) == 2 and not _METRIC_TIMESTAMP.fullmatch(fields[1]))
        ):
            raise BackendProtocolError("metric sample has no value")
        if _METRIC_VALUE.fullmatch(fields[0]) is None:
            raise BackendProtocolError("metric value is not a finite number")
        value = float(fields[0])
        if not math.isfinite(value) or value < 0 or value != int(value) or value > _MAX_GAUGE_COUNT:
            raise BackendProtocolError("metric value is not a non-negative whole count")
        if (name, labels) in seen:
            raise BackendProtocolError("metric series repeats")
        seen.add((name, labels))
        totals[name] = totals.get(name, 0) + int(value)
    return totals


class BackendTransport(Protocol):
    def get(self, url: str, *, timeout_seconds: float, max_bytes: int) -> tuple[int, bytes]: ...


class _ProbeTooLargeError(RuntimeError):
    pass


def get_from_backend(url: str, *, timeout_seconds: float, max_bytes: int) -> tuple[int, bytes]:
    """GET one probe route of a loopback backend: no proxy, no redirect, bounded body and time.

    ``timeout_seconds`` is both the per-operation httpx timeout and the total deadline of the
    probe, checked after the headers and after every body chunk (a slow-drip body can no longer
    outlast it); an operation already in flight still ends within its own timeout.
    """

    began = time.monotonic()
    with (
        httpx.Client(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(bounded_wait(timeout_seconds)),
        ) as client,
        client.stream("GET", url) as response,
    ):
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > max_bytes:
                raise _ProbeTooLargeError
            chunks.append(chunk)
            if time.monotonic() - began > timeout_seconds:
                raise httpx.ReadTimeout("probe exceeded its total deadline")
        if time.monotonic() - began > timeout_seconds:
            raise httpx.ReadTimeout("probe exceeded its total deadline")
        return response.status_code, b"".join(chunks)


@dataclass(frozen=True, slots=True)
class KindProtocol:
    """The routes and gauge names of one attached server kind (pinned sources, module docstring)."""

    health_path: str
    version_path: str
    running_gauge: str
    waiting_gauge: str


KIND_PROTOCOLS: Mapping[AttachedKind, KindProtocol] = {
    "vllm": KindProtocol(
        health_path="/health",
        version_path="/version",
        running_gauge="vllm:num_requests_running",
        waiting_gauge="vllm:num_requests_waiting",
    ),
    "sglang": KindProtocol(
        health_path="/health",
        version_path="/server_info",
        running_gauge="sglang:num_running_reqs",
        waiting_gauge="sglang:num_queue_reqs",
    ),
}


@dataclass(frozen=True, slots=True)
class BackendReading:
    """What one poll found; ``ready`` only when every check passed."""

    checked_at: float
    ready: bool
    reason: str | None
    reported_version: str | None
    running: int | None
    waiting: int | None


@dataclass(frozen=True, slots=True)
class AttachedBackendSpec:
    """Everything the poller needs from the validated profile; no value is defaulted here."""

    kind: AttachedKind
    alias: str
    # ``vision.served_model.reported_root``; None = the runtime is asked for no root (declared).
    reported_root: str | None
    release: str
    base_url: str
    probe_timeout_seconds: float
    poll_interval_seconds: float

    @property
    def root_url(self) -> str:
        return self.base_url.removesuffix("/").removesuffix("/v1")

    @property
    def freshness_seconds(self) -> float:
        """How long a reading is trusted (``attached_freshness_seconds``; finite by validation)."""

        return attached_freshness_seconds(self.poll_interval_seconds, self.probe_timeout_seconds)


class AttachedBackend:
    """Probes one attached server and keeps the latest reading (poll thread or explicit calls)."""

    def __init__(
        self,
        spec: AttachedBackendSpec,
        *,
        transport: BackendTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if spec.kind not in KIND_PROTOCOLS:
            raise ValueError("attached backend kind is not supported")
        self.spec = spec
        self._protocol = KIND_PROTOCOLS[spec.kind]
        self._transport: BackendTransport = transport if transport is not None else _HttpTransport()
        self._clock = clock
        self._lock = threading.Lock()
        self._latest: BackendReading | None = None
        self._poll: object | None = None
        # The mismatch reason already logged in the current episode (``None`` between episodes).
        self._announced: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll_once(self) -> BackendReading:
        """Run one probe cycle and store the reading; never raises.

        The reading is stamped with the start of the cycle, so it never looks newer than the
        earliest probe it contains.
        """

        poll = object()
        with self._lock:
            started = self._clock()
            if not self._stop.is_set():
                self._poll = poll
        try:
            reading = self._probe(started)
        except Exception:
            # The poller must outlive any parser or transport surprise: it reads as not ready.
            reading = self._unready(started, REASON_PROTOCOL)
        mismatch = reading.reason if reading.reason in _FAULT_REASONS else None
        with self._lock:
            if self._poll is not poll:
                return reading
            self._poll = None
            self._latest = reading
            announce = mismatch is not None and mismatch != self._announced
            self._announced = mismatch
        if mismatch is not None and announce:
            # One line per mismatch reason and episode: a permanent mismatch is a configuration
            # fault the operator must fix, and it must not hide behind ``starting``. Only fixed
            # codes and values the profile already states are logged, never a backend body.
            _LOGGER.warning(
                "attached %s backend is not served: %s (declared model alias %r, release %s); "
                "fix the backend or the profile",
                self.spec.kind,
                mismatch,
                self.spec.alias,
                self.spec.release,
            )
        return reading

    @staticmethod
    def _unready(started: float, reason: str, version: str | None = None) -> BackendReading:
        return BackendReading(started, False, reason, version, None, None)

    def _get(self, path: str) -> tuple[int, bytes]:
        """One probe, bounded by ``probe_timeout_seconds`` in total, not per operation only."""

        began = self._clock()
        answer = self._transport.get(
            f"{self.spec.root_url}{path}",
            timeout_seconds=self.spec.probe_timeout_seconds,
            max_bytes=PROBE_BODY_BYTES,
        )
        if self._clock() - began > self.spec.probe_timeout_seconds:
            raise httpx.ReadTimeout("probe exceeded its total deadline")
        return answer

    def _probe(self, started: float) -> BackendReading:
        spec = self.spec
        try:
            status, _ = self._get(self._protocol.health_path)
            if status != 200:
                return self._unready(started, REASON_UNHEALTHY)
            status, body = self._get("/v1/models")
            if status != 200:
                return self._unready(started, REASON_UNHEALTHY)
            require_listed_served_model(body, spec.alias, spec.reported_root)
            status, body = self._get(self._protocol.version_path)
            if status != 200:
                # A route that does not answer is a transient outage, not a different release.
                return self._unready(started, REASON_UNHEALTHY)
            version = parse_reported_version(body)
            if not release_matches(spec.release, version):
                return self._unready(started, REASON_VERSION, version)
        except BackendIdentityError:
            return self._unready(started, REASON_IDENTITY)
        except BackendVersionError:
            return self._unready(started, REASON_VERSION)
        except BackendProtocolError:
            return self._unready(started, REASON_PROTOCOL)
        except (httpx.HTTPError, OSError):
            return self._unready(started, REASON_UNREACHABLE)
        except _ProbeTooLargeError:
            return self._unready(started, REASON_PROTOCOL)
        running, waiting = self._scrape()
        return BackendReading(started, True, None, version, running, waiting)

    def _scrape(self) -> tuple[int | None, int | None]:
        """Running and waiting counts, or ``(None, None)``; a failed scrape changes nothing else."""

        try:
            status, body = self._get("/metrics")
            if status != 200:
                return None, None
            gauges = parse_prometheus_gauges(
                body.decode("utf-8"),
                (self._protocol.running_gauge, self._protocol.waiting_gauge),
            )
        except (BackendProtocolError, UnicodeError, httpx.HTTPError, OSError, _ProbeTooLargeError):
            return None, None
        running = gauges.get(self._protocol.running_gauge)
        waiting = gauges.get(self._protocol.waiting_gauge)
        if running is None or waiting is None:
            return None, None
        return running, waiting

    def latest(self) -> BackendReading | None:
        with self._lock:
            return self._latest

    def fresh(self) -> BackendReading | None:
        """The latest reading while it is within the freshness window, else ``None``."""

        reading = self.latest()
        if reading is None or self._clock() - reading.checked_at > self.spec.freshness_seconds:
            return None
        return reading

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                raise RuntimeError("attached backend poller is already started")
            self._stop.clear()
            thread = threading.Thread(target=self._run, name="vlm-backend-poller", daemon=True)
            thread.start()
            self._thread = thread

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll_once()
            self._stop.wait(min(self.spec.poll_interval_seconds, threading.TIMEOUT_MAX))

    def stop(self) -> None:
        """Stop the poller; a probe in flight ends within its own timeout."""

        with self._lock:
            self._stop.set()
            self._poll = None
            thread = self._thread
        if thread is None:
            return
        # The platform wait limit (``threading.TIMEOUT_MAX``) caps a huge but finite window; a
        # larger value would raise ``OverflowError`` out of ``stop``.
        thread.join(timeout=min(self.spec.freshness_seconds, threading.TIMEOUT_MAX))
        if thread.is_alive():
            raise AttachedPoolError("attached backend poller did not stop")
        with self._lock:
            if self._thread is thread:
                self._thread = None


class _HttpTransport:
    def get(self, url: str, *, timeout_seconds: float, max_bytes: int) -> tuple[int, bytes]:
        return get_from_backend(url, timeout_seconds=timeout_seconds, max_bytes=max_bytes)


@dataclass(frozen=True, slots=True)
class AttachedEndpoint:
    """The one replica-shaped view of an attached server (what ``pool.supervisors`` lists)."""

    base_url: str
    stranded: bool = False
    # The operator's model is resident for as long as the profile declares the member (it is
    # never this service's to unload), so the endpoint is loaded, never "released".
    loaded: bool = True

    def gpu_lease_snapshot(self) -> dict[str, Any]:
        # The gateway takes no lease and releases nothing: the operator owns the backend's GPU
        # memory, and the host file admits its declared bytes as a resident member.
        return {"mode": "operator_owned", "held": False}


class AttachedBackendPool:
    """The pool surface the gateway uses, over an attached server (no process is owned).

    ``capacity`` is the number of concurrent sequences the declared engines accept
    (``server_parallel_slots`` x ``parallelism.data``); a lease beyond it is refused as busy.
    """

    def __init__(
        self,
        backend: AttachedBackend,
        *,
        capacity: int,
        max_queue_requests: int | None,
    ) -> None:
        if type(capacity) is not int or capacity < 1:
            raise ValueError("attached pool capacity must be a positive integer")
        if max_queue_requests is not None and (
            type(max_queue_requests) is not int or max_queue_requests < 1
        ):
            raise ValueError("attached pool queue limit must be a positive integer or null")
        self.backend = backend
        self.capacity = capacity
        self.max_queue_requests = max_queue_requests
        self._endpoint = AttachedEndpoint(backend.spec.base_url)
        self._lock = threading.Lock()
        self._leased = 0
        self._closed = False
        self._started = False

    @property
    def supervisors(self) -> tuple[AttachedEndpoint, ...]:
        return (self._endpoint,)

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def busy_replicas(self) -> int:
        with self._lock:
            return self._leased

    def start(self) -> None:
        """Start the poller; the gateway lifespan calls it once."""

        with self._lock:
            if self._closed or self._started:
                raise RuntimeError("attached backend pool cannot be started")
            self._started = True
        self.backend.start()

    @contextmanager
    def lease(
        self,
        *,
        deadline: float | None = None,
        shutdown_deadline: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[AttachedEndpoint]:
        """Reserve one sequence on a backend whose latest reading is fresh and ready."""

        del deadline, shutdown_deadline
        if cancel_event is not None and cancel_event.is_set():
            raise TimeoutError
        self._require_ready()
        with self._lock:
            if self._closed:
                raise BackendNotReadyError("service_closed")
            if self._leased >= self.capacity:
                raise ServiceBusyError("attached backend has no free sequence")
            self._leased += 1
        try:
            yield self._endpoint
        finally:
            with self._lock:
                self._leased -= 1

    def _require_ready(self) -> None:
        latest = self.backend.latest()
        if latest is None:
            raise BackendNotReadyError(SERVICE_STARTING_CODE)
        reading = self.backend.fresh()
        if reading is None or not reading.ready:
            code = "upstream_unavailable"
            if reading is not None and reading.reason in _FAULT_REASONS:
                code = REASON_IDENTITY
            raise BackendNotReadyError(code)

    def stop(self) -> None:
        """Close the pool and stop the poller; the backend itself is never touched.

        The poller is stopped even when leases are still held (the error is raised after it).
        """

        with self._lock:
            self._closed = True
            leased = self._leased
        try:
            if leased:
                raise AttachedPoolError("attached backend pool still has request leases")
        finally:
            self.backend.stop()

    def _view(self) -> tuple[ServiceState, dict[str, Any], int | None, int | None]:
        """State, the service-info ``backend`` block and the scraped running/waiting counts."""

        spec = self.backend.spec
        reading = self.backend.fresh()
        latest = self.backend.latest()
        state: ServiceState = "starting"
        if self.closed:
            state = "closed"
        elif reading is not None and reading.ready:
            state = "serving"
        running: int | None = None
        waiting: int | None = None
        if state == "serving" and reading is not None:
            running, waiting = reading.running, reading.waiting
        scraped = running is not None and waiting is not None
        reason: str | None
        if state == "serving":
            reason = None
        elif latest is None:
            reason = "not_polled"
        elif reading is None:
            reason = "stale_reading"
        else:
            reason = reading.reason
        block: dict[str, Any] = {
            "kind": spec.kind,
            "identity": "declared",
            "version_declared": spec.release,
            "version_reported": None if latest is None else latest.reported_version,
            "ready": state == "serving",
            "reason": reason,
            "capacity_source": "backend" if scraped else "local",
            "gpu": "operator_owned",
        }
        return state, block, running, waiting

    def backend_info(self) -> dict[str, Any]:
        """The ``backend`` block of ``GET /v1/service-info`` (declared identity, never verified)."""

        return self._view()[1]

    def signal_counters(self, requests_limit: int, requests_active: int) -> SignalCounters:
        """The ``service-signals/1`` counters: ``serving`` only on a fresh, ready reading.

        A closed pool reports only its own leases as busy, so the drain does not wait on the load
        other clients put on the shared backend. ``loaded`` is always true: the operator's model
        stays resident whatever this service does (``unload: resident``, ``release_proof: none``),
        and the counters declare ``release_proof_none``, so the generic drain proof
        (``counters_released``) can never read a close as a release; a clean drain of an
        attached gateway ends ``stopped_resident`` (the gateway stopped, nothing was released),
        a failed close ``failed``.

        A reading that is not ready because of an identity, version or protocol fault (the rule
        above ``_FAULT_REASONS``) carries the fixed fault code ``backend_identity_mismatch`` in
        state ``starting`` (a configuration fault no wait clears: ``/ready`` gives no
        ``Retry-After`` and ``/metrics`` names it); ``backend.reason`` names which fault.
        """

        state, block, running, waiting = self._view()
        local = self.busy_replicas
        busy = min(self.capacity, local if running is None else max(local, running))
        mismatch = state == "starting" and block["reason"] in _FAULT_REASONS
        return SignalCounters(
            state=state,
            requests_limit=requests_limit,
            requests_active=requests_active,
            queue_limit=0 if self.max_queue_requests is None else self.max_queue_requests,
            queue_depth=0 if waiting is None else waiting,
            slots_total=self.capacity,
            slots_busy=busy,
            loaded=True,
            release_proof_none=True,
            unit="requests",
            fault_code=REASON_IDENTITY if mismatch else None,
            extra={"backend": block},
        )


class BackendAdapter(Protocol):
    """What the gateway asks of a backend kind besides leasing it."""

    kind: str

    def finish(self, status: int, payload: bytes) -> tuple[int, bytes]:
        """The status and body to return for a backend chat answer, or raise
        :class:`BackendResponseRefusedError` with a fixed code."""
        ...


class LlamaCppAdapter:
    """The supervised ``llama-server`` path: every answer passes through unchanged."""

    kind = "llama_cpp"

    def finish(self, status: int, payload: bytes) -> tuple[int, bytes]:
        return status, payload


class AttachedAdapter:
    """vLLM and SGLang answers: only a 200 JSON object echoing the alias is passed on.

    An error body of an attached server can quote the prompt or its own arguments, so it is
    replaced by a fixed code: 429 and 5xx read as unavailable, any other status as rejected.
    """

    def __init__(self, kind: AttachedKind, alias: str) -> None:
        if kind not in KIND_PROTOCOLS:
            raise ValueError("attached backend kind is not supported")
        self.kind: str = kind
        self._alias = alias

    def finish(self, status: int, payload: bytes) -> tuple[int, bytes]:
        if status != 200:
            if status == 429 or status >= 500:
                raise BackendResponseRefusedError(503, "upstream_unavailable")
            raise BackendResponseRefusedError(502, "upstream_rejected")
        try:
            answer = _json_object(payload)
        except BackendProtocolError:
            raise BackendResponseRefusedError(502, "invalid_upstream_response") from None
        if answer.get("model") != self._alias:
            raise BackendResponseRefusedError(502, REASON_IDENTITY)
        return status, payload


def _pinned_root(expectation: ServedModelExpectation | None) -> str | None:
    """The root the listing must report: only an ``artifact_proof`` of ``reported_root`` asks."""

    if expectation is None or expectation.artifact_proof != "reported_root":
        return None
    return expectation.reported_root


def attached_spec(vision: Any) -> AttachedBackendSpec:
    """The poller spec of a validated ``attached`` vision profile."""

    if vision.deployment_mode != "attached" or vision.backend is None:
        raise ValueError("an attached backend needs an attached vision profile")
    assert vision.runtime_release is not None
    assert vision.readiness_poll_interval_seconds is not None
    assert vision.readiness_probe_timeout_seconds is not None
    return AttachedBackendSpec(
        kind=vision.runtime,
        alias=vision.model_alias,
        reported_root=_pinned_root(vision.served_model),
        release=vision.runtime_release,
        base_url=vision.base_url.rstrip("/"),
        probe_timeout_seconds=vision.readiness_probe_timeout_seconds,
        poll_interval_seconds=vision.readiness_poll_interval_seconds,
    )


def attached_pool(
    vision: Any, *, transport: BackendTransport | None = None
) -> tuple[AttachedBackendPool, AttachedAdapter]:
    """The pool and adapter of a validated ``attached`` vision profile."""

    spec = attached_spec(vision)
    backend = AttachedBackend(spec, transport=transport)
    assert vision.server_parallel_slots is not None
    pool = AttachedBackendPool(
        backend,
        capacity=vision.server_parallel_slots * vision.backend.parallelism.data,
        max_queue_requests=vision.backend.max_queue_requests,
    )
    return pool, AttachedAdapter(spec.kind, spec.alias)


__all__ = [
    "KIND_PROTOCOLS",
    "AttachedAdapter",
    "AttachedBackend",
    "AttachedBackendPool",
    "AttachedBackendSpec",
    "AttachedEndpoint",
    "AttachedPoolError",
    "BackendAdapter",
    "BackendIdentityError",
    "BackendNotReadyError",
    "BackendProtocolError",
    "BackendReading",
    "BackendResponseRefusedError",
    "BackendTransport",
    "BackendVersionError",
    "LlamaCppAdapter",
    "attached_pool",
    "attached_spec",
    "get_from_backend",
    "parse_prometheus_gauges",
    "parse_reported_version",
    "release_matches",
    "require_listed_alias",
    "require_listed_served_model",
]
