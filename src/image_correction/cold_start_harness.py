"""Cold-start measurement harness for one managed service profile (S6; R-254, R-255, R-261).

For each cycle the harness starts the real ``*-serve`` command from the validated profile, waits
for ``/health`` and the keyed ``/ready``, sends one labelled first request, reads the service's own
``signals.cold_start`` record, drains the service through the keyed ``POST /v1/drain`` and proves
that the process ended with status 0 and the GPU memory returned. It records the phases on its own
monotonic clock and writes one create-exclusive report under ``runs/``.

Fail-closed rules (tests in ``tests/unit/test_cold_start_harness.py``):

* A cycle is ``measured`` only when every step above succeeded **and** the service's published
  ``profile_sha256`` equals the digest computed here from the same profile, its ``replica_id``
  stayed the same across both reads, it counted exactly one cold start, and its own figure is not
  longer than the harness's view of the same request. Anything else is ``failed`` with a fixed
  reason, carries no figure, and stops the run: a failed cycle may have left a child behind.
* No mean, median or minimum is computed; cycles are reported one by one. The OS file-cache state
  is recorded as ``unknown`` (the harness cannot flush it); ``--after-reboot`` is an operator
  assertion and is labelled as such.
* Only a child this process started is ever stopped, by its recorded handle. The report carries
  hashes and counts, never the credential, the request body or a response body.

The first request is a synthetic, project-local probe file (``cold_start_probe``); the hash of the
file and of the built body are both recorded. This is not a quality test: it proves when the
service can answer, not that the answer is right.

The owned-process deadlines are never source constants: the stop budget is the profile's own
(``scaling.drain_deadline_seconds`` plus the listener's graceful shutdown), the start and kill
budgets are required flags (:func:`owned_bounds`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from image_correction.cold_start_probe import Probe, ProbeError, read_probe
from image_correction.config import (
    LOOPBACK_BIND_HOSTS,
    WILDCARD_BIND_LOOPBACK,
    ConfigurationError,
    ResolvedRuntimeSettings,
    load_service_settings,
)
from image_correction.images_edit_endpoint import IMAGES_EDIT_PATH
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.outbound_tls import client_verify
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError
from image_correction.service_cold_start import COLD_START_BASIS, profile_identity_sha256
from image_correction.service_drain import DRAIN_PATH, DRAIN_STOPPED_RESIDENT_EXIT_STATUS
from image_correction.wait_limits import bounded_wait

REPORT_SCHEMA = "service-cold-start-report/1"
# Protocol-bound: the managed services that carry the keyed signal routes and the drain.
ServiceKind = Literal["dino", "sam3", "embedding", "vlm", "editor", "ocr"]
SERVICE_KINDS: tuple[str, ...] = ("dino", "sam3", "embedding", "vlm", "editor", "ocr")
# Protocol-bound: these two services compare the raw key; every other one compares ``Bearer``.
_RAW_KEY_KINDS = frozenset({"sam3", "editor"})
# Protocol-bound: two monotonic clocks in two processes agree to within their tick (the Windows
# tick is 15.6 ms); the service's figure may exceed the harness's view of the same request by
# this much without being inconsistent.
# Protocol-bound: polling cadence of /health and /ready; it bounds no deadline.
_POLL_SECONDS = 0.05
# Protocol-bound: the Windows CREATE_NO_WINDOW flag, the only flag the owned launch accepts.
_CREATE_NO_WINDOW = 0x08000000
# Parser-bound: largest service-info answer read.
_MAX_INFO_BYTES = 262_144

Reason = Literal[
    "setup_refused",
    "child_start_failed",
    "child_exited_before_ready",
    "startup_timeout",
    "info_invalid",
    "profile_mismatch",
    "already_cold_measured",
    "first_request_failed",
    "request_timeout",
    "measurement_missing",
    "measurement_inconsistent",
    "replica_changed",
    "drain_refused",
    "drain_timeout",
    "exit_status_nonzero",
    "stopped_resident",
    "child_not_reaped",
    "gpu_not_returned",
    "gpu_unreadable",
    "unexpected_error",
    "interrupted",
]


class HarnessError(RuntimeError):
    """A refused setup or a failed cycle; the message is a fixed reason code."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


@dataclass(frozen=True, slots=True)
class Listener:
    """Where a service listens, read from its own validated profile."""

    scheme: Literal["http", "https"]
    host: str
    port: int
    key_file: str | None

    @property
    def origin(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{host}:{self.port}"


def _listener_block(kind: str, settings: Any, service_id: str | None) -> Any:
    """The profile's listener settings of one service kind; refuses a missing or unusable one."""
    block: Any
    if kind == "dino":
        block = None if settings.dino is None else settings.dino.api
    elif kind == "embedding":
        block = None if settings.embedding is None else settings.embedding.api
    elif kind == "ocr":
        block = None if settings.ocr is None else settings.ocr.api
    elif kind == "sam3":
        block = None if settings.segmentation is None else settings.segmentation.service
    elif kind == "vlm":
        block = None if settings.vision is None else settings.vision.service
    elif kind == "editor":
        block = _editor_listener(settings, service_id)
    else:
        raise HarnessError("setup_refused")
    if (
        block is None
        or getattr(block, "enabled", True) is not True
        or block.bind_host is None
        or block.port is None
        or block.tls is None
        or block.tls.mode == "proxy"
    ):
        raise HarnessError("setup_refused")
    return block


def listener_of(kind: str, resolved: ResolvedRuntimeSettings, service_id: str | None) -> Listener:
    """The loopback address and key file of one service listener; refuses a missing block."""
    block = _listener_block(kind, resolved.settings, service_id)
    host = (
        block.bind_host
        if block.bind_host in LOOPBACK_BIND_HOSTS
        else WILDCARD_BIND_LOOPBACK.get(block.bind_host)
    )
    # A listener bound to a non-wildcard remote address is not reachable by this harness.
    if host is None:
        raise HarnessError("setup_refused")
    return Listener(
        "https" if block.tls.mode == "service" else "http",
        host,
        block.port,
        block.inbound_api_key_file,
    )


@dataclass(frozen=True, slots=True)
class OwnedBounds:
    """The three deadlines of the owned-process helpers; none is a source constant."""

    startup_seconds: float
    shutdown_seconds: float
    kill_seconds: float

    def __post_init__(self) -> None:
        for value in (self.startup_seconds, self.shutdown_seconds, self.kill_seconds):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise HarnessError("setup_refused")


def owned_bounds(
    kind: str, resolved: ResolvedRuntimeSettings, service_id: str | None, settings: RunSettings
) -> OwnedBounds:
    """Derive the owned-process deadlines from the profile and the operator's flags.

    * startup: the operator's ``--startup-timeout-seconds`` (the harness's own start budget; the
      profile has no deadline for starting a front process);
    * shutdown: the profile's own stop budget, ``scaling.drain_deadline_seconds`` (how long a
      stopping listener lets admitted work finish) plus the listener's graceful-shutdown seconds;
    * kill: the operator's ``--kill-timeout-seconds`` (the profile has no kill deadline).

    A profile without a positive drain deadline or graceful-shutdown value is refused.
    """
    block = _listener_block(kind, resolved.settings, service_id)
    graceful = getattr(block, "graceful_shutdown_seconds", None)
    if graceful is None:
        graceful = getattr(block, "server_graceful_shutdown_seconds", None)
    drain = resolved.settings.scaling.drain_deadline_seconds
    if type(graceful) is not int or type(drain) is not int or graceful < 1 or drain < 1:
        raise HarnessError("setup_refused")
    return OwnedBounds(
        startup_seconds=settings.startup_timeout_seconds,
        shutdown_seconds=float(bounded_wait(drain + graceful)),
        kill_seconds=settings.kill_timeout_seconds,
    )


def _editor_listener(settings: Any, service_id: str | None) -> Any:
    # Same selection as ``serve_editor_service``: named local services win, else ``editor.local``.
    editor = settings.editor
    candidates = list(editor.local_services.values()) or (
        [] if editor.local is None else [editor.local]
    )
    if service_id is None:
        raise HarnessError("setup_refused")
    matches = [
        item.service
        for item in candidates
        if item.service is not None and item.service.service_id == service_id
    ]
    return matches[0] if len(matches) == 1 else None


def load_profile(kind: str, config: Path, project_root: Path) -> ResolvedRuntimeSettings:
    """Load the profile through the loader the service itself uses, so the digests agree."""
    if kind == "dino":
        from image_correction.dino_settings import load_dino_service_settings

        return load_dino_service_settings(config, project_root)
    if kind == "ocr":
        from image_correction.ocr_settings import load_ocr_service_settings

        return load_ocr_service_settings(config, project_root)
    if kind in SERVICE_KINDS:
        return load_service_settings(config, project_root, kind)  # type: ignore[arg-type]
    raise HarnessError("setup_refused")


def serve_command(
    kind: str, python: Path, project_root: Path, config: Path, service_id: str | None
) -> list[str]:
    """The exact serve command of one kind; the same entry points an operator would run."""
    base = [str(python)]
    common = ["--project-root", str(project_root), "--config", str(config)]
    if kind == "dino":
        return [*base, "-m", "image_correction.dino_server", *common]
    if kind == "ocr":
        return [*base, "-m", "image_correction.ocr_server", *common]
    table = {"sam3": "sam3-serve", "vlm": "vlm-serve", "embedding": "embedding-serve"}
    if kind in table:
        return [*base, "-m", "image_correction", table[kind], *common]
    if kind == "editor" and service_id is not None:
        return [
            *base,
            "-m",
            "image_correction",
            "editor-serve",
            *common,
            "--service-id",
            service_id,
        ]
    raise HarnessError("setup_refused")


def authorization(kind: str, key: str, path: str) -> str:
    """The Authorization value the receiver compares (raw for SAM 3 and the editors)."""
    if kind in _RAW_KEY_KINDS and not (kind == "editor" and path == IMAGES_EDIT_PATH):
        return key
    return f"Bearer {key}"


class Child(Protocol):
    pid: int

    def poll(self) -> int | None: ...
    def wait(self, timeout: float | None = None) -> int: ...
    def kill(self) -> None: ...
    def tree_reaped(self) -> bool: ...
    def close(self) -> None: ...


def is_request_timeout(error: BaseException) -> bool:
    """Whether ``error`` is a transport timeout of any HTTP family this project runs.

    ``httpx`` (0.28.1, ``requirements.txt``; what :class:`SystemRuntime` uses) and ``httpx2``
    (2.12.0, installed with ``openai==3.13.0``) share no classes, and neither
    ``TimeoutException`` derives from the builtin ``TimeoutError``, so a handler for the builtin
    alone lets a live request timeout through as a generic failure.
    """
    import httpx
    import httpx2

    return isinstance(error, (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException))


class Runtime(Protocol):
    """Everything with a side effect; tests substitute labelled doubles."""

    def monotonic(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...
    def spawn(self, argv: Sequence[str]) -> Child: ...
    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Any]: ...

    def post(
        self, url: str, headers: Mapping[str, str], body: bytes, content_type: str, timeout: float
    ) -> int: ...
    def gpu_used_mib(self) -> dict[int, int] | None: ...
    def hardware(self) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class RunSettings:
    """Every value is given by the operator; none has a default."""

    cycles: int
    pause_seconds: float
    startup_timeout_seconds: float
    request_timeout_seconds: float
    drain_timeout_seconds: float
    kill_timeout_seconds: float
    gpu_tolerance_mib: int
    clock_slack_seconds: float
    after_reboot: bool

    def __post_init__(self) -> None:
        for name in (
            "pause_seconds",
            "clock_slack_seconds",
            "startup_timeout_seconds",
            "request_timeout_seconds",
            "drain_timeout_seconds",
            "kill_timeout_seconds",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HarnessError("setup_refused")
            minimum_ok = (
                value >= 0 if name in ("pause_seconds", "clock_slack_seconds") else value > 0
            )
            if not math.isfinite(value) or not minimum_ok:
                raise HarnessError("setup_refused")
        for count, minimum in ((self.cycles, 1), (self.gpu_tolerance_mib, 0)):
            if type(count) is not int or count < minimum:
                raise HarnessError("setup_refused")
        if type(self.after_reboot) is not bool:
            raise HarnessError("setup_refused")


def _finite(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _reach(
    runtime: Runtime,
    child: Child,
    url: str,
    headers: Mapping[str, str],
    settings: RunSettings,
    began: float,
) -> tuple[Any, float]:
    """Poll ``url`` until it answers 200; the child ending or the budget lapsing fails."""
    while True:
        if child.poll() is not None:
            raise HarnessError("child_exited_before_ready")
        try:
            status, body = runtime.get(url, headers, settings.request_timeout_seconds)
        except Exception:
            status, body = 0, None
        if status == 200:
            return body, runtime.monotonic()
        if runtime.monotonic() - began >= settings.startup_timeout_seconds:
            raise HarnessError("startup_timeout")
        runtime.sleep(_POLL_SECONDS)


def _block(info: Any) -> dict[str, Any]:
    try:
        block = info["signals"]["cold_start"]
    except (KeyError, TypeError):
        raise HarnessError("info_invalid") from None
    needed = {"basis", "profile_sha256", "replica_id", "cold_starts_total", "seconds_last"}
    if (
        not isinstance(block, dict)
        or not needed <= set(block)
        or block["basis"] != COLD_START_BASIS
    ):
        raise HarnessError("info_invalid")
    total = block["cold_starts_total"]
    if type(total) is not int or total < 0:
        raise HarnessError("info_invalid")
    last = block["seconds_last"]
    if (last is None) != (total == 0) or (last is not None and not _finite(last)):
        raise HarnessError("info_invalid")
    return block


def run_cycle(
    runtime: Runtime,
    *,
    kind: str,
    argv: Sequence[str],
    listener: Listener,
    key: str | None,
    probe: Probe,
    expected_profile_sha256: str,
    settings: RunSettings,
    cycle: int,
) -> dict[str, Any]:
    """One start-request-drain cycle; returns a measured record or raises :class:`HarnessError`.

    The caller turns a raised reason into a ``failed`` record; the child is always ended here and
    its ownership handles are closed on every exit path, so a multi-cycle run holds none.
    """
    gpu_before = runtime.gpu_used_mib()
    began = runtime.monotonic()
    try:
        child = runtime.spawn(argv)
    except Exception:
        raise HarnessError("child_start_failed") from None
    try:
        return _measure(
            runtime,
            child,
            kind=kind,
            listener=listener,
            key=key,
            probe=probe,
            expected_profile_sha256=expected_profile_sha256,
            settings=settings,
            cycle=cycle,
            gpu_before=gpu_before,
            began=began,
        )
    finally:
        _release(child)


def _release(child: Child) -> None:
    """Close the ownership handles of a child that has ended (or was killed) this cycle."""
    try:
        child.close()
    except Exception:
        # The cycle already has its verdict; a handle that cannot close yet is released by the
        # owner's kill-on-close or guardian when this process ends, and the run stops here.
        return


def _measure(
    runtime: Runtime,
    child: Child,
    *,
    kind: str,
    listener: Listener,
    key: str | None,
    probe: Probe,
    expected_profile_sha256: str,
    settings: RunSettings,
    cycle: int,
    gpu_before: dict[int, int] | None,
    began: float,
) -> dict[str, Any]:
    headers = {} if key is None else {"Authorization": authorization(kind, key, "/ready")}
    origin = listener.origin
    clean = False
    try:
        _, listening = _reach(runtime, child, origin + "/health", {}, settings, began)
        _, ready = _reach(runtime, child, origin + "/ready", headers, settings, began)
        before = _block(_info(runtime, origin, headers, settings))
        if before["profile_sha256"] != expected_profile_sha256:
            raise HarnessError("profile_mismatch")
        if before["cold_starts_total"] != 0:
            raise HarnessError("already_cold_measured")
        request_headers = (
            {"Authorization": authorization(kind, key, probe.path)} if key is not None else {}
        )
        requested = runtime.monotonic()
        try:
            status = runtime.post(
                origin + probe.path,
                request_headers,
                probe.body,
                probe.content_type,
                settings.request_timeout_seconds,
            )
        except Exception as error:
            if is_request_timeout(error):
                raise HarnessError("request_timeout") from None
            raise HarnessError("first_request_failed") from None
        answered = runtime.monotonic()
        if type(status) is not int or not 200 <= status < 300:
            raise HarnessError("first_request_failed")
        after = _block(_info(runtime, origin, headers, settings))
        if after["replica_id"] != before["replica_id"]:
            raise HarnessError("replica_changed")
        if after["profile_sha256"] != expected_profile_sha256:
            raise HarnessError("profile_mismatch")
        # Zero counted cold starts is what a service with no load of its own publishes (an
        # attached gateway passes ``load=None``). The cycle still ends through the drain, never a
        # kill, so the exit status can say why nothing was measured; more than one is anomalous.
        unmeasured = after["cold_starts_total"] == 0
        if after["cold_starts_total"] > 1:
            raise HarnessError("measurement_missing")
        client_seconds = answered - requested
        if not unmeasured and after["seconds_last"] > client_seconds + settings.clock_slack_seconds:
            raise HarnessError("measurement_inconsistent")
        exit_code = _drain(runtime, child, origin, headers, settings)
        clean = True
    finally:
        if not clean:
            _end(runtime, child, settings.kill_timeout_seconds)
    # Only exit 0 proves a drain and a release. An attached gateway fronts a resident backend it
    # never unloads and exits ``stopped_resident``: that is no release and no cold start of the
    # backend, so it is reported as its own status (S5, S6).
    if exit_code == DRAIN_STOPPED_RESIDENT_EXIT_STATUS:
        raise HarnessError("stopped_resident")
    if exit_code != 0:
        raise HarnessError("exit_status_nonzero")
    if not child.tree_reaped():
        raise HarnessError("child_not_reaped")
    if unmeasured:
        raise HarnessError("measurement_missing")
    gpu_after = runtime.gpu_used_mib()
    returned: bool | None = None
    if gpu_before is not None and gpu_after is not None:
        returned = all(
            gpu_after.get(index, 0) <= used + settings.gpu_tolerance_mib
            for index, used in gpu_before.items()
        )
        if not returned:
            raise HarnessError("gpu_not_returned")
    load_seconds = after.get("load_seconds_last")
    return {
        "cycle": cycle,
        "status": "measured",
        "reason": None,
        "cache_state": (
            "operator_asserted_after_reboot" if settings.after_reboot and cycle == 1 else "unknown"
        ),
        "replica_id": after["replica_id"],
        "profile_sha256": after["profile_sha256"],
        "process_to_listening_seconds": listening - began,
        "listening_to_ready_seconds": ready - listening,
        "first_request_client_seconds": client_seconds,
        "first_request_service_seconds": after["seconds_last"],
        "load_seconds": load_seconds if _finite(load_seconds) else None,
        "load_scope": after.get("load_scope") if load_seconds is not None else None,
        "total_seconds": answered - began,
        "exit_code": exit_code,
        "gpu_used_before_mib": gpu_before,
        "gpu_used_after_mib": gpu_after,
        "gpu_returned": returned,
    }


def _info(runtime: Runtime, origin: str, headers: Mapping[str, str], settings: RunSettings) -> Any:
    try:
        status, body = runtime.get(
            origin + "/v1/service-info", headers, settings.request_timeout_seconds
        )
    except Exception:
        raise HarnessError("info_invalid") from None
    if status != 200 or not isinstance(body, dict):
        raise HarnessError("info_invalid")
    return body


def _drain(
    runtime: Runtime,
    child: Child,
    origin: str,
    headers: Mapping[str, str],
    settings: RunSettings,
) -> int:
    """Drain through the keyed route and wait for the child's own exit; never kills here."""
    try:
        status = runtime.post(
            origin + DRAIN_PATH, headers, b"", "application/json", settings.request_timeout_seconds
        )
    except Exception as error:
        if is_request_timeout(error):
            raise HarnessError("drain_timeout") from None
        raise HarnessError("drain_refused") from None
    if status != 202:
        raise HarnessError("drain_refused")
    deadline = runtime.monotonic() + settings.drain_timeout_seconds
    while True:
        code = child.poll()
        if code is not None:
            return code
        if runtime.monotonic() >= deadline:
            raise HarnessError("drain_timeout")
        runtime.sleep(_POLL_SECONDS)


def _end(runtime: Runtime, child: Child, kill_wait_seconds: float) -> None:
    """Stop a child this harness started after a failed cycle (recorded handle only)."""
    try:
        if child.poll() is None:
            child.kill()
            child.wait(bounded_wait(kill_wait_seconds))
    except Exception:
        # The cycle already has its reason and this runs in a ``finally``: an owner that refuses
        # the stop (a latched Linux owner) or a child that outlives the kill wait must not replace
        # it. The run ends at the first failure, and the owner's kill-on-close or guardian ends
        # the tree when the handles close or this process exits.
        runtime.sleep(0.0)


def run_harness(
    runtime: Runtime,
    *,
    kind: str,
    argv: Sequence[str],
    listener: Listener,
    key: str | None,
    probe: Probe,
    expected_profile_sha256: str,
    settings: RunSettings,
) -> dict[str, Any]:
    """All cycles, one record each; the first failure ends the run (a child may remain).

    The cycles finished so far always reach the report: an unexpected exception ends the running
    cycle as ``unexpected_error`` and an interrupt as ``interrupted`` (the report is then marked
    ``interrupted`` and the caller still writes it).
    """
    cycles: list[dict[str, Any]] = []
    interrupted = False
    running = 0
    # Read inside the guard: an interrupt during the query keeps the cycles (an empty record then).
    hardware: dict[str, Any] = {}
    try:
        for number in range(1, settings.cycles + 1):
            running = number
            try:
                record = run_cycle(
                    runtime,
                    kind=kind,
                    argv=argv,
                    listener=listener,
                    key=key,
                    probe=probe,
                    expected_profile_sha256=expected_profile_sha256,
                    settings=settings,
                    cycle=number,
                )
            except HarnessError as error:
                cycles.append(_failed(number, error.reason))
                break
            except Exception:
                cycles.append(_failed(number, "unexpected_error"))
                break
            running = 0
            cycles.append(record)
            if number < settings.cycles:
                runtime.sleep(bounded_wait(settings.pause_seconds))
        hardware = runtime.hardware()
    except KeyboardInterrupt:
        interrupted = True
        if running:
            cycles.append(_failed(running, "interrupted"))
    return {
        "schema": REPORT_SCHEMA,
        "service": kind,
        "basis": COLD_START_BASIS,
        "profile_sha256": expected_profile_sha256,
        "probe": {
            "label": probe.label,
            "path": probe.path,
            "file_sha256": probe.file_sha256,
            "body_sha256": probe.body_sha256,
        },
        "requested_cycles": settings.cycles,
        "pause_seconds": settings.pause_seconds,
        "complete": len(cycles) == settings.cycles
        and all(c["status"] == "measured" for c in cycles),
        "interrupted": interrupted,
        "hardware": hardware,
        "cycles": cycles,
    }


def _failed(cycle: int, reason: Reason) -> dict[str, Any]:
    status = "stopped_resident" if reason == "stopped_resident" else "failed"
    return {"cycle": cycle, "status": status, "reason": reason}


class SystemRuntime:
    """The real process, HTTP and ``nvidia-smi`` side effects (live only; ``not_run`` on CPU CI)."""

    def __init__(
        self, project_root: Path, verify: Any, bounds: OwnedBounds, query_timeout_seconds: float
    ) -> None:
        self._root = project_root
        self._verify = verify
        self._bounds = bounds
        self._query_timeout = query_timeout_seconds

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(bounded_wait(seconds))

    def spawn(self, argv: Sequence[str]) -> Child:
        from image_correction.process_origin import child_origin_environment

        environment = dict(os.environ)
        environment.update(
            **child_origin_environment(), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1"
        )
        if sys.platform == "win32":
            return self._spawn_windows(argv, environment)
        return self._spawn_linux(argv, environment)

    def _spawn_windows(self, argv: Sequence[str], environment: Mapping[str, str]) -> Child:
        from image_correction.sam3_process_ownership import WindowsJob

        job = WindowsJob()
        try:
            process = job.spawn_project_python(
                project_root=self._root,
                argv=list(argv),
                cwd=self._root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
                cleanup_timeout_seconds=self._bounds.shutdown_seconds + self._bounds.kill_seconds,
            )
        except BaseException:
            job.close()
            raise
        return _JobChild(job, process)

    def _spawn_linux(self, argv: Sequence[str], environment: Mapping[str, str]) -> Child:
        from image_correction.linux_process_ownership import LinuxOwnedProcess

        owned = LinuxOwnedProcess.spawn(
            argv=list(argv),
            cwd=self._root,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startup_timeout_seconds=self._bounds.startup_seconds,
            shutdown_seconds=self._bounds.shutdown_seconds,
            kill_seconds=self._bounds.kill_seconds,
            lease_custody=True,
        )
        return _LinuxChild(owned)

    def _client(self, timeout: float) -> Any:
        import httpx

        return httpx.Client(
            verify=self._verify,
            trust_env=False,
            follow_redirects=False,
            timeout=bounded_wait(timeout),
        )

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Any]:
        # Streamed, so the byte bound is real: the read stops at the first chunk that passes it
        # instead of buffering whatever the peer sends. The bound counts decoded bytes only when
        # the body is identity-coded, so ``identity`` is asked for and any other coding is
        # refused before one body byte is read (the service never compresses this answer).
        request_headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"}
        request_headers["Accept-Encoding"] = "identity"
        with (
            self._client(timeout) as client,
            client.stream("GET", url, headers=request_headers) as response,
        ):
            if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
                return response.status_code, None
            received = bytearray()
            for chunk in response.iter_bytes():
                received += chunk
                if len(received) > _MAX_INFO_BYTES:
                    return response.status_code, None
            try:
                document = loads_bounded(
                    bytes(received).decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH
                )
            except (ValueError, RecursionError):
                return response.status_code, None
            return response.status_code, document

    def post(
        self, url: str, headers: Mapping[str, str], body: bytes, content_type: str, timeout: float
    ) -> int:
        # A transport timeout propagates as ``httpx.TimeoutException``; ``is_request_timeout``
        # classifies it in the cycle, so no translation is needed (or lossy) here.
        with self._client(timeout) as client:
            response = client.post(
                url, headers={**headers, "Content-Type": content_type}, content=body
            )
            return int(response.status_code)

    def gpu_used_mib(self) -> dict[int, int] | None:
        try:
            completed = subprocess.run(
                ["nvidia-smi", "--query-gpu=index,memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                timeout=bounded_wait(self._query_timeout),
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        used: dict[int, int] = {}
        for line in completed.stdout.decode("ascii", "replace").splitlines():
            if not line.strip():
                continue
            try:
                index, value = (int(item.strip()) for item in line.split(","))
            except ValueError:
                # Output that is not ``index, MiB`` (a driver warning, ``[N/A]``) cannot prove
                # the GPU returned: refuse the cycle with a fixed reason, never guess a figure.
                raise HarnessError("gpu_unreadable") from None
            used[index] = value
        return used

    def hardware(self) -> dict[str, Any]:
        devices: list[dict[str, Any]] = []
        try:
            completed = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=index,name,memory.total,driver_version",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                timeout=bounded_wait(self._query_timeout),
                check=True,
            )
            for line in completed.stdout.decode("ascii", "replace").splitlines():
                index, name, total, driver = (item.strip() for item in line.split(","))
                devices.append(
                    {
                        "index": int(index),
                        "name": name,
                        "memory_total_mib": int(total),
                        "driver": driver,
                    }
                )
        except (OSError, subprocess.SubprocessError, ValueError):
            devices = []
        return {
            "gpus": devices,
            "os": platform.platform(),
            "python": platform.python_version(),
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }


class _JobChild:
    def __init__(self, job: Any, process: Any) -> None:
        self._job, self._process, self.pid = job, process, int(process.pid)

    def poll(self) -> int | None:
        return self._process.poll()  # type: ignore[no-any-return]

    def wait(self, timeout: float | None = None) -> int:
        return self._process.wait(bounded_wait(timeout))  # type: ignore[no-any-return]

    def kill(self) -> None:
        self._process.kill()

    def tree_reaped(self) -> bool:
        return not self._job.process_ids()

    def close(self) -> None:
        # The process handle first (it ends a tree that is still running), then the job handle;
        # both are attempted even if the first raises.
        try:
            self._process.close()
        finally:
            self._job.close()


class _LinuxChild:
    def __init__(self, owned: Any) -> None:
        self._owned, self.pid = owned, int(owned.pid)

    def poll(self) -> int | None:
        return self._owned.poll()  # type: ignore[no-any-return]

    def wait(self, timeout: float | None = None) -> int:
        return self._owned.wait(bounded_wait(timeout))  # type: ignore[no-any-return]

    def kill(self) -> None:
        self._owned.kill()

    def tree_reaped(self) -> bool:
        return bool(getattr(self._owned, "cleanup_verified", False))

    def close(self) -> None:
        # Closes the pipes and the control socket; the owner refuses before verified reaping.
        self._owned.close()


def report_path(project_root: Path, output: Path) -> Path:
    """The validated report path: below ``runs/`` and inside the project root."""
    try:
        return ProjectPaths(project_root).resolve(output, approved_directories={"runs"})
    except ValueError:
        raise HarnessError("setup_refused") from None


def write_report(project_root: Path, output: Path, report: Mapping[str, Any]) -> Path:
    """Create the report exclusively under ``runs/``; an existing file is never replaced."""
    path = report_path(project_root, output)
    # Serialize first: a payload that cannot be written leaves no half-written report.
    text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the cold start of one managed service")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--service", choices=SERVICE_KINDS, required=True)
    parser.add_argument("--service-id", default=None)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--cycles", type=int, required=True)
    parser.add_argument("--pause-seconds", type=float, required=True)
    parser.add_argument("--startup-timeout-seconds", type=float, required=True)
    parser.add_argument("--request-timeout-seconds", type=float, required=True)
    parser.add_argument("--drain-timeout-seconds", type=float, required=True)
    parser.add_argument("--kill-timeout-seconds", type=float, required=True)
    parser.add_argument("--gpu-tolerance-mib", type=int, required=True)
    parser.add_argument("--clock-slack-seconds", type=float, required=True)
    parser.add_argument("--ca-bundle", type=Path, default=None)
    parser.add_argument("--after-reboot", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--confirm-live", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_live:
        print("refused: --confirm-live is required to start a service", file=sys.stderr)
        return 2
    try:
        settings = RunSettings(
            cycles=args.cycles,
            pause_seconds=args.pause_seconds,
            startup_timeout_seconds=args.startup_timeout_seconds,
            request_timeout_seconds=args.request_timeout_seconds,
            drain_timeout_seconds=args.drain_timeout_seconds,
            kill_timeout_seconds=args.kill_timeout_seconds,
            gpu_tolerance_mib=args.gpu_tolerance_mib,
            clock_slack_seconds=args.clock_slack_seconds,
            after_reboot=args.after_reboot,
        )
        root = args.project_root.resolve(strict=True)
        python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.is_file() or Path(sys.prefix).resolve() != (root / ".venv").resolve():
            raise HarnessError("setup_refused")
        resolved = load_profile(args.service, args.config, root)
        listener = listener_of(args.service, resolved, args.service_id)
        key = (
            None
            if listener.key_file is None
            else SecretLoader(resolved.project_paths).load(listener.key_file).value
        )
        if listener.scheme == "https" and args.ca_bundle is None:
            raise HarnessError("setup_refused")
        try:
            probe = read_probe(root, args.probe)
        except ProbeError:
            raise HarnessError("setup_refused") from None
        bounds = owned_bounds(args.service, resolved, args.service_id, settings)
        # Refuse an existing report before any service starts, not after the live run.
        if report_path(root, args.output).exists():
            raise HarnessError("setup_refused")
        command = serve_command(
            args.service, python, root, args.config.resolve(strict=True), args.service_id
        )
        runtime = SystemRuntime(
            root,
            client_verify(None if args.ca_bundle is None else args.ca_bundle.resolve()),
            bounds,
            settings.request_timeout_seconds,
        )
        report = run_harness(
            runtime,
            kind=args.service,
            argv=command,
            listener=listener,
            key=key,
            probe=probe,
            expected_profile_sha256=profile_identity_sha256(resolved.settings),
            settings=settings,
        )
        write_report(root, args.output, report)
    except HarnessError as error:
        print(f"refused: {error.reason}", file=sys.stderr)
        return 2
    except (ConfigurationError, SecretLoadError, OSError, ValueError):
        print("refused: setup_refused", file=sys.stderr)
        return 2
    if report["interrupted"]:
        # The partial report is written; 130 is the conventional status of an interrupted process.
        return 130
    return 0 if report["complete"] else 1


__all__ = [
    "REPORT_SCHEMA",
    "SERVICE_KINDS",
    "HarnessError",
    "Listener",
    "OwnedBounds",
    "Probe",
    "RunSettings",
    "SystemRuntime",
    "authorization",
    "is_request_timeout",
    "listener_of",
    "load_profile",
    "main",
    "owned_bounds",
    "read_probe",
    "report_path",
    "run_cycle",
    "run_harness",
    "serve_command",
    "write_report",
]

if __name__ == "__main__":
    raise SystemExit(main())
