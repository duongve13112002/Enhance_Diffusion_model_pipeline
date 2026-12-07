"""Fail-closed credential preflight and redacted logs for owned serve children.

Only fixed events reach disk. Arbitrary Python/native stdout and stderr are consumed
in memory and discarded: substring scrubbing cannot safely handle encoded keys.
The Windows Job launcher still receives only supported PIPE/DEVNULL handles.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
import threading
from collections.abc import Callable, Iterator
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
    StartupPhase,
    emit_failure,
    event_sink,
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
_DRAIN_SECONDS = 5.0
_READ_BYTES = 4096
_LOG_BYTES = 8192
_PHASE_LINES = {
    f"startup_phase_{phase}".encode("ascii"): cast(StartupPhase, phase) for phase in PHASES
}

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
                # The stream drainer may write between a phase and its refusal. A descendant
                # refusal or any other intervening line ends the candidate phase.
                if line != b"child_output_redacted":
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

    read_fd, write_fd = os.pipe()
    saved: list[int] = []

    def consume() -> None:
        recorded = False
        with os.fdopen(read_fd, "rb", buffering=0) as stream:
            while stream.read(_READ_BYTES):
                if not recorded:
                    event("child_output_redacted")
                    recorded = True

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
