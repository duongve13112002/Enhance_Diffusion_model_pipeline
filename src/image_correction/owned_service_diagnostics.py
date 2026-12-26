"""Fail-closed credential preflight and redacted logs for owned serve children.

Only fixed events and bounded records built here from closed vocabularies reach disk.
Arbitrary Python/native stdout and stderr are consumed in memory and discarded:
substring scrubbing cannot safely handle encoded keys. The one exception is the concept
stage warning, read only as a whole line and rewritten from allowlisted tokens.
The Windows Job launcher still receives only supported PIPE/DEVNULL handles.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

from .config import (
    SERVICE_PROFILE_KINDS,
    ResolvedRuntimeSettings,
    ServiceProfileKind,
    _loopback_outbound_destinations,
    load_service_settings,
    project_service_secret_loader,
)
from .outbound_tls import resolve_ca_bundle
from .owned_service_events import (
    CREDENTIALS_REFUSED as CREDENTIALS_REFUSED,
)
from .owned_service_events import (
    EVENTS,
    PHASES,
    STAGE_WARNING_RECORD,
    TIMELINE_RECORD,
    StartupPhase,
    emit_failure,
    event_sink,
    record_sink,
)
from .owned_service_events import (
    SETUP_REFUSED as SETUP_REFUSED,
)
from .paths import ProjectPaths
from .process_origin import child_origin_refusal
from .service_boundary import ServiceBoundaryError, load_inbound_security

# Protocol-bound diagnostic vocabulary shared with the owning launcher/qualifier.
_EVENTS = EVENTS
# Safety-bound drain deadline, read size and log-read ceiling; no inference policy.
# The read ceiling covers every fixed event plus every record the limits below allow.
_DRAIN_SECONDS = 5.0
_READ_BYTES = 4096
_LOG_BYTES = 65536
_PHASE_LINES = {
    f"startup_phase_{phase}".encode("ascii"): cast(StartupPhase, phase) for phase in PHASES
}
# Safety-bound: records per process and kind (one more line says the limit was reached).
_RECORD_LIMITS = {STAGE_WARNING_RECORD: 32, TIMELINE_RECORD: 256}
_RECORD_PREFIXES = tuple(f"{kind} ".encode("ascii") for kind in _RECORD_LIMITS)
# Protocol-bound: the longest child line that can be a stage warning, and the only stage
# warnings kept, the ones behind the pool code ``embedder_failed``, as
# ``concept_pool_stack.log_stage_failure`` writes them.
_WARNING_LINE_BYTES = 256
_WARNING_FRAME = re.compile(
    rb"concept_stage_failed stage=([a-z]+) failure=([a-z_]+) "
    rb"exception=([A-Za-z_][A-Za-z0-9_]*) code=(None|[a-z0-9_]+)\r?"
)
_WARNING_PAIRS = frozenset(
    {
        ("embedder", "embedder_failed"),
        ("catalogue", "embedder_identity_failed"),
        ("catalogue", "embedder_batch_failed"),
    }
)
# Protocol-bound: exception classes and fixed package codes the embedding path raises.
# A value outside them is recorded as ``unlisted``, never as the text the child wrote.
_WARNING_EXCEPTIONS = frozenset(
    {
        "AssertionError",
        "AttributeError",
        "ConnectionError",
        "EmbeddingIdentityError",
        "ExceptionGroup",
        "GpuLeaseConflictError",
        "GpuLeaseError",
        "GpuLeaseStrandedError",
        "GpuLeaseTimeoutError",
        "GpuLedgerError",
        "IndexError",
        "KeyError",
        "KnowledgeApiError",
        "KnowledgeRuntimeConfigurationError",
        "ManagedEmbeddingError",
        "ManagedEmbeddingWorkerExhaustedError",
        "MemoryError",
        "OpenAIEmbeddingError",
        "OSError",
        "RuntimeError",
        "ServiceBusyError",
        "ServiceDeadlineError",
        "TimeoutError",
        "TypeError",
        "ValidationError",
        "ValueError",
    }
)
_WARNING_CODES = frozenset(
    {
        "drain_cancelled",
        "embedding_batch_size_invalid",
        "embedding_client_closed",
        "embedding_close_failed",
        "embedding_close_timeout",
        "embedding_closed",
        "embedding_count_mismatch",
        "embedding_dimension_mismatch",
        "embedding_extension_forbidden",
        "embedding_identity_mismatch",
        "embedding_identity_unavailable",
        "embedding_image_unsupported",
        "embedding_index_mismatch",
        "embedding_input_invalid",
        "embedding_input_kind_required",
        "embedding_input_too_large",
        "embedding_model_mismatch",
        "embedding_overloaded",
        "embedding_probe_policy_mismatch",
        "embedding_request_failed",
        "embedding_response_invalid",
        "embedding_response_too_large",
        "embedding_result_incomplete",
        "embedding_role_not_acknowledged",
        "embedding_role_not_processed",
        "embedding_timeout",
        "embedding_unavailable",
        "embedding_vector_invalid",
        "embedding_vector_non_finite",
        "gpu_lease_conflict",
        "gpu_lease_failed",
        "gpu_lease_timeout",
        "managed_embedding_backend_unavailable",
        "managed_embedding_cancelled",
        "managed_embedding_cleanup_failed",
        "managed_embedding_close_timeout",
        "managed_embedding_closed",
        "managed_embedding_failed",
        "managed_embedding_invalid_input",
        "managed_embedding_invalid_response",
        "managed_embedding_modality_unsupported",
        "managed_embedding_overloaded",
        "managed_embedding_prime_unload_timeout",
        "managed_embedding_timeout",
        "service_busy",
        "service_draining",
        "service_shutting_down",
        "service_starting",
        "store_capacity_exhausted",
        "upstream_unavailable",
    }
)


def stage_warning_record(line: bytes) -> str | None:
    """Rewrite one whole child line from allowlisted tokens, or ``None`` to discard it."""
    if len(line) > _WARNING_LINE_BYTES or (match := _WARNING_FRAME.fullmatch(line)) is None:
        return None
    stage, failure, exception, code = (group.decode("ascii") for group in match.groups())
    if (stage, failure) not in _WARNING_PAIRS:
        return None
    if exception not in _WARNING_EXCEPTIONS:
        exception = "unlisted"
    if code == "None":
        code = "none"
    elif code not in _WARNING_CODES:
        code = "unlisted"
    return f"stage={stage} failure={failure} exception={exception} code={code}"


class _StageWarningScanner:
    """Reassemble child lines from pipe chunks, holding at most one bounded line."""

    def __init__(self) -> None:
        self._line = bytearray()
        self._overlong = False

    def feed(self, chunk: bytes) -> Iterator[str]:
        *complete, rest = chunk.split(b"\n")
        for part in complete:
            self._keep(part)
            if not self._overlong:
                record = stage_warning_record(bytes(self._line))
                if record is not None:
                    yield record
            self._line.clear()
            self._overlong = False
        self._keep(rest)

    def _keep(self, part: bytes) -> None:
        if self._overlong or len(self._line) + len(part) > _WARNING_LINE_BYTES:
            self._overlong = True
            self._line.clear()
        else:
            self._line += part


type StartupFailureReason = Literal["owned_child_credentials_refused", "owned_child_setup_refused"]


def failure_events(log_path: Path) -> tuple[str, ...]:
    """Project only complete allowlisted failure events from a bounded owned log."""
    allowed = {
        event.encode("ascii"): event
        for event in _EVENTS
        if event not in {"child_started", "child_output_redacted"}
    }
    try:
        with log_path.open("rb") as stream:
            lines = stream.read(_LOG_BYTES).split(b"\n")[:-1]
        return tuple(sorted({allowed[line] for line in lines if line in allowed}))
    except OSError:
        return ()


def credential_failure(log_path: Path) -> bool:
    """Read only the fixed diagnostic vocabulary, never return arbitrary child text."""
    return startup_failure(log_path) == CREDENTIALS_REFUSED


def startup_failure(log_path: Path) -> StartupFailureReason | None:
    """Return the first owned startup failure from the fixed log vocabulary."""
    refusal = startup_refusal(log_path)
    return None if refusal is None else refusal[0]


def startup_refusal(log_path: Path) -> tuple[StartupFailureReason, StartupPhase | None] | None:
    """Pair an owned refusal with its fixed phase when the log records both."""
    phase: StartupPhase | None = None
    try:
        with log_path.open("rb") as stream:
            lines = stream.read(_LOG_BYTES).split(b"\n")
            for line in lines[:-1]:
                if line == CREDENTIALS_REFUSED.encode("ascii"):
                    return (
                        "owned_child_credentials_refused",
                        phase if phase == "credentials" else None,
                    )
                if line == SETUP_REFUSED.encode("ascii"):
                    return "owned_child_setup_refused", phase if phase != "credentials" else None
                # The stream drainer and the record writer may write between a phase and
                # its refusal. A descendant refusal or any other line ends the candidate phase.
                if line != b"child_output_redacted" and not line.startswith(_RECORD_PREFIXES):
                    phase = _PHASE_LINES.get(line)
    except OSError:
        pass
    return None


@contextlib.contextmanager
def _capture(log: BinaryIO) -> Iterator[Callable[[str], None]]:
    """Consume both OS streams before any payload can enter the diagnostic log."""
    lock = threading.Lock()
    recorded_events: set[str] = set()

    def event(code: str) -> None:
        if code not in _EVENTS:
            raise ValueError("unknown owned child diagnostic")
        with lock:
            if code in recorded_events:
                return
            recorded_events.add(code)
            log.write((code + "\n").encode("ascii"))
            log.flush()

    written = dict.fromkeys(_RECORD_LIMITS, 0)

    def record(kind: str, body: str) -> None:
        with lock:
            written[kind] += 1
            if written[kind] > _RECORD_LIMITS[kind] + 1:
                return
            if written[kind] > _RECORD_LIMITS[kind]:
                body = "limit_reached"
            at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            log.write(f"{kind} at={at} {body}\n".encode("ascii"))
            log.flush()

    read_fd, write_fd = os.pipe()
    saved: list[int] = []

    def consume() -> None:
        recorded = False
        warnings = _StageWarningScanner()
        with os.fdopen(read_fd, "rb", buffering=0) as stream:
            while chunk := stream.read(_READ_BYTES):
                if not recorded:
                    event("child_output_redacted")
                    recorded = True
                for body in warnings.feed(chunk):
                    # The drain must go on when the log disk fails, or the child blocks.
                    with contextlib.suppress(OSError):
                        record(STAGE_WARNING_RECORD, body)

    reader = threading.Thread(target=consume, name="owned-child-log", daemon=True)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        for descriptor in (1, 2):
            saved.append(os.dup(descriptor))
            os.dup2(write_fd, descriptor)
        os.close(write_fd)
        write_fd = -1
        reader.start()
        with record_sink(record):
            yield event
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        for descriptor, original in zip((1, 2), saved, strict=False):
            os.dup2(original, descriptor)
            os.close(original)
        if write_fd != -1:
            os.close(write_fd)
        if reader.ident is not None:
            reader.join(_DRAIN_SECONDS)
            if reader.is_alive():
                raise RuntimeError("owned child diagnostic drain expired")
        else:
            os.close(read_fd)


def select_listener(
    resolved: ResolvedRuntimeSettings, kind: ServiceProfileKind, service_id: str | None
) -> Any:
    """Resolve listener identity before credentials are inspected."""
    settings = resolved.settings
    api: Any
    if kind == "editor":
        if service_id is None:
            local = settings.editor.local
            service_id = local.service.service_id if local is not None and local.service else None
        locals_ = tuple(settings.editor.local_services.values()) or (settings.editor.local,)
        matches = [
            local.service
            for local in locals_
            if local is not None
            and local.service is not None
            and local.service.service_id == service_id
        ]
        if len(matches) != 1:
            raise ServiceBoundaryError("owned editor service identity is invalid")
        api = matches[0]
    elif kind == "sam3":
        api = settings.segmentation.service if settings.segmentation is not None else None
    elif kind == "vlm":
        api = settings.vision.service if settings.vision is not None else None
    elif kind == "embedding":
        api = settings.embedding.api if settings.embedding is not None else None
    elif kind == "knowledge":
        api = settings.knowledge.api if settings.knowledge is not None else None
    elif kind == "dino":
        api = settings.dino.api if settings.dino is not None else None
    else:
        api = settings.correction.service if settings.correction is not None else None
    if api is None:
        raise ServiceBoundaryError("owned service listener is missing")
    return api


def preflight_credentials(
    root: Path,
    config: Path,
    kind: ServiceProfileKind,
    service_id: str | None,
    *,
    require_test_security: bool,
    resolved: ResolvedRuntimeSettings | None = None,
    listener: Any = None,
) -> None:
    """Reload the exact serve profile and validate credentials before any model/load/bind."""
    if resolved is None:
        resolved = load_service_settings(config, root, kind)
    api = select_listener(resolved, kind, service_id) if listener is None else listener
    if require_test_security and resolved.settings.loopback_test_security is None:
        raise ServiceBoundaryError("owned test child requires credential context")
    loader = project_service_secret_loader(resolved)
    settings = resolved.settings
    if settings.loopback_test_security is not None:
        # Use the same destination inventory as the mode validator. Disabled provider
        # credentials are outside this service-key inventory and are never opened.
        for destination in _loopback_outbound_destinations(settings):
            key_file = getattr(destination, "service_api_key_file", None)
            if key_file is not None:
                loader.load(key_file)
            resolve_ca_bundle(
                resolved.project_paths,
                getattr(destination, "tls_ca_bundle_file", None),
                forbidden_secret_root=resolved.service_credential_root,
            )
    if require_test_security and api.inbound_api_key_file is None:
        raise ServiceBoundaryError("owned test child requires an inbound key")
    load_inbound_security(
        resolved.project_paths,
        inbound_api_key_file=api.inbound_api_key_file,
        tls=api.tls,
        credential_context=resolved,
    )


def run_with_diagnostics(
    root: Path,
    config: Path,
    kind: ServiceProfileKind,
    service_id: str | None,
    log_path: Path,
    invoke: Callable[[], int],
    *,
    require_test_security: bool,
    settings_loader: Callable[[str | Path, str | Path, ServiceProfileKind], ResolvedRuntimeSettings]
    | None = None,
) -> int:
    path = ProjectPaths(root).resolve(log_path, approved_directories={"runs"})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as log, _capture(log) as event, event_sink(event):
        try:
            loader = load_service_settings if settings_loader is None else settings_loader
            resolved = loader(config, root, kind)
        except (OSError, ValueError, RuntimeError):
            emit_failure("configuration")
            return 2
        try:
            listener = select_listener(resolved, kind, service_id)
        except (OSError, ValueError, RuntimeError):
            emit_failure("identity")
            return 2
        try:
            preflight_credentials(
                root,
                config,
                kind,
                service_id,
                require_test_security=require_test_security,
                resolved=resolved,
                listener=listener,
            )
        except (OSError, ValueError, RuntimeError):
            emit_failure("credentials")
            return 2
        event("child_started")
        try:
            result = invoke()
        except (Exception, SystemExit):
            event(SETUP_REFUSED)
            return 2
        if result != 0:
            event(SETUP_REFUSED)
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--require-test-security", action="store_true")
    parser.add_argument(
        "command", choices=[kind + "-serve" for kind in SERVICE_PROFILE_KINDS if kind != "dino"]
    )
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--service-id")
    args = parser.parse_args()
    if (refused := child_origin_refusal()) is not None:
        return refused
    kind = cast(ServiceProfileKind, args.command.removesuffix("-serve"))
    argv = [args.command, "--project-root", str(args.project_root), "--config", str(args.config)]
    if args.service_id is not None:
        argv += ["--service-id", args.service_id]

    def invoke() -> int:
        from .cli import main as serve_main

        return serve_main(argv)

    return run_with_diagnostics(
        args.project_root,
        args.config,
        kind,
        args.service_id,
        args.log,
        invoke,
        require_test_security=args.require_test_security,
    )


if __name__ == "__main__":
    raise SystemExit(main())
