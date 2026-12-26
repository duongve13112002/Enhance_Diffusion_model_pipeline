"""Fixed process-local startup events; no child output is interpreted as authority."""

from __future__ import annotations

import errno
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import Any, Literal

StartupPhase = Literal["configuration", "identity", "credentials", "bind", "model_load"]
StartupReason = Literal[
    "startup_cancelled",
    "gpu_lease_timeout",
    "gpu_lease_conflict",
    "gpu_lease_failed",
    "owned_cleanup_failed",
    "child_spawn_failed",
    "child_exited_before_ready",
    "readiness_deadline_exceeded",
    "model_load_failed",
    "resource_limited",
    "vlm_budget_exceeded",
]
STARTUP_REASONS = frozenset(
    {
        "startup_cancelled",
        "gpu_lease_timeout",
        "gpu_lease_conflict",
        "gpu_lease_failed",
        "owned_cleanup_failed",
        "child_spawn_failed",
        "child_exited_before_ready",
        "readiness_deadline_exceeded",
        "model_load_failed",
        # B3 VLM sizing (``cap: none``): free memory refused before spawn, or the board-use
        # delta after readiness exceeded budget plus reserve.
        "resource_limited",
        "vlm_budget_exceeded",
    }
)
# Safety-bound (section 8): every project listener runs one server process, because its
# admission queue, GPU leases, worker pool and ledgers are in-process state.
LISTENER_SERVER_WORKERS = 1
# Protocol-bound event vocabulary. No free text, paths or exception messages.
PHASES = ("configuration", "identity", "credentials", "bind", "model_load")
CREDENTIALS_REFUSED = "owned_child_credentials_refused"
SETUP_REFUSED = "owned_child_setup_refused"
EVENTS = frozenset(
    {CREDENTIALS_REFUSED, SETUP_REFUSED, "child_output_redacted", "child_started"}
    | {f"startup_phase_{phase}" for phase in PHASES}
    | {f"descendant_startup_{phase}_refused" for phase in PHASES}
    | {f"descendant_reason_{reason}" for reason in STARTUP_REASONS}
)
# Protocol-bound: the two kinds of bounded diagnostic record kept beside the fixed events.
STAGE_WARNING_RECORD = "concept_stage_warning"
TIMELINE_RECORD = "editor_timeline"
# Protocol-bound: the editor worker start timeline. A record holds one of these events, a
# monotonic reading and integer fields; never text, paths or request identities.
TIMELINE_EVENTS = frozenset(
    {
        "lease_wait_started",
        "lease_acquired",
        "lease_failed",
        "spawn_started",
        "spawned",
        "spawn_failed",
        "reused",
        "ready",
        "startup_timed_out",
        "startup_deadline_exceeded",
        "batch_deadline_exceeded",
        "exited",
        "exit_unverified",
    }
)
TIMELINE_FIELDS = ("slot", "generation", "cold", "new_lease", "exit_code")
# Safety-bound: a field outside 32-bit signed or unsigned range (every exit code fits) is left out.
_FIELD_MIN, _FIELD_MAX = -(2**31), 2**32 - 1
_lock = threading.RLock()
_sink: Callable[[str], None] | None = None
_record_sink: Callable[[str, str], None] | None = None


@contextmanager
def record_sink(sink: Callable[[str, str], None]) -> Iterator[None]:
    """Register the owned log's bounded record writer, restore it on exit."""
    global _record_sink
    with _lock:
        if _record_sink is not None:
            raise RuntimeError("owned diagnostic capture is already active")
        _record_sink = sink
    try:
        yield
    finally:
        with _lock:
            _record_sink = None


def emit_timeline(event: str, **fields: int | None) -> None:
    """Record one worker start step in an owned log; nothing happens outside one."""
    if event not in TIMELINE_EVENTS or not set(fields) <= set(TIMELINE_FIELDS):
        raise ValueError("unknown timeline record")
    values = [f"event={event}", f"monotonic_ms={int(time.monotonic() * 1000)}"]
    for name in TIMELINE_FIELDS:
        value = fields.get(name)
        if type(value) is int and _FIELD_MIN <= value <= _FIELD_MAX:
            values.append(f"{name}={value}")
    with _lock:
        if _record_sink is not None:
            # A broken diagnostic disk must never change what the editor does.
            with suppress(OSError, ValueError):
                _record_sink(TIMELINE_RECORD, " ".join(values))


@contextmanager
def event_sink(sink: Callable[[str], None]) -> Iterator[None]:
    """Register one owned-process log across request threads, restore it on exit."""
    global _sink
    with _lock:
        if _sink is not None:
            raise RuntimeError("owned diagnostic capture is already active")
        _sink = sink
    try:
        yield
    finally:
        with _lock:
            _sink = None


def emit_failure(
    phase: StartupPhase, *, descendant: bool = False, reason: StartupReason | None = None
) -> None:
    """Emit only known events from an actual startup boundary, including descendants."""
    if phase not in PHASES or (reason is not None and reason not in STARTUP_REASONS):
        raise ValueError("unknown startup phase")
    with _lock:
        if _sink is not None:
            # A broken diagnostic disk must not prevent the owner's reaper from running.
            with suppress(OSError):
                _sink(f"startup_phase_{phase}")
                _sink(
                    f"descendant_startup_{phase}_refused"
                    if descendant
                    else (CREDENTIALS_REFUSED if phase == "credentials" else SETUP_REFUSED)
                )
                if reason is not None:
                    _sink(f"descendant_reason_{reason}")


def run_listener(run: Callable[..., None], *args: Any, **kwargs: Any) -> None:
    """Identify refusals at the server start boundary, including uvicorn SystemExit."""
    previous_factory = logging.getLogRecordFactory()

    def record_factory(*record_args: Any, **record_kwargs: Any) -> logging.LogRecord:
        record = previous_factory(*record_args, **record_kwargs)
        # Uvicorn 0.52.4 logs the OSError object at create_server refusal. Its
        # configure_logging removes prior handlers but preserves the record factory.
        # Text and exit status cannot distinguish bind from lifespan setup failures.
        if (
            record.name == "uvicorn.error"
            and isinstance(record.msg, OSError)
            and record.msg.errno in {errno.EADDRINUSE, errno.EADDRNOTAVAIL, errno.EACCES}
        ):
            emit_failure("bind")
        return record

    logging.setLogRecordFactory(record_factory)
    try:
        try:
            run(*args, **kwargs)
        except OSError as error:
            if error.errno in {errno.EADDRINUSE, errno.EADDRNOTAVAIL, errno.EACCES}:
                emit_failure("bind")
            raise
    finally:
        logging.setLogRecordFactory(previous_factory)
