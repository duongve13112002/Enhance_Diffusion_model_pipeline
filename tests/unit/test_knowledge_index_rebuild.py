"""CPU operator contracts with labelled HTTP and owned-child doubles."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
from argparse import Namespace
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from image_correction.knowledge_api import IndexStatus, ReaderBudgetTransition
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.service_drain import DRAIN_PATH
from scripts.r3_e2e import knowledge_index_rebuild as rebuild

BUILD = "build-" + "a" * 32
ACTIVE = "snapshot-" + "b" * 24
READY_ETAG = '"' + "c" * 64 + '"'
KEY = "owned-dummy-curator-key"
BUILD_REASON = "store_transfer_max_calls_exhausted"
COVERAGE = {
    "complete": 4,
    "partial": 1,
    "zero": 2,
    "indexed_links": 8,
    "excluded_links": 3,
    "pending_index": True,
    "excluded_by_reason": {"asset_not_indexed": 3},
}


def status(state: str, **changes: object) -> dict[str, object]:
    return {
        "buildId": BUILD,
        "state": state,
        "activeRevision": ACTIVE if state == "idle" else None,
        "candidateRevision": ACTIVE if state == "ready" else None,
        "indexedRecords": 8,
        "skippedRightsClass": 0,
        "startedAt": None,
        "finishedAt": None,
        "failureCode": None,
        "etag": READY_ETAG,
        **changes,
    }


class FakeHost(rebuild.RebuildHost):
    """There is no real process, socket, system command, or sleep."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.clock = 0.0
        self.busy: set[int] = set()
        self.active: set[int] = set()
        self.spawned: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.stopped: list[int] = []
        self.ports: list[int] = []
        self.unowned: set[int] = set()
        self.stop_fails: set[int] = set()
        self.handle_stops: list[int] = []
        self.handle_stop_fails: set[int] = set()
        self.interrupt_on_spawn = False
        self.interrupt_on_stop: int | None = None

    def now(self) -> float:
        return self.clock

    def sleep(self, seconds: float) -> None:
        assert seconds > 0
        self.clock += seconds

    def spawn(
        self,
        argv: Sequence[str],
        stdout: Path,
        stderr: Path,
        record: Callable[[int, str], None],
        environment: Mapping[str, str],
    ) -> int:
        assert not environment
        self.spawned.append(argv[2])
        self.commands.append(tuple(argv))
        pid = len(self.spawned)
        self.active.add(pid)
        record(pid, f"identity-{pid}")
        if self.interrupt_on_spawn:
            signal.raise_signal(signal.SIGINT)
        return pid

    def port_free(self, port: int) -> bool:
        self.ports.append(port)
        return port not in self.busy

    def owns_listener(self, child: rebuild.Child, seconds: float) -> bool:
        assert seconds > 0
        return child.pid in self.active - self.unowned

    def windows_tree(self, child: rebuild.Child) -> dict[int, str]:
        return {child.pid: child.identity} if not self.exited(child.pid) else {}

    def tree_exited(self, child: rebuild.Child) -> bool:
        return self.exited(child.pid)

    def exited(self, pid: int) -> bool:
        return pid not in self.active

    def kill_tree(
        self,
        pid: int,
        identity: str,
        grace_seconds: float,
        command_timeout_seconds: float,
        poll_seconds: float,
    ) -> str:
        assert identity == f"identity-{pid}"
        self.stopped.append(pid)
        if pid == self.interrupt_on_stop:
            signal.raise_signal(signal.SIGINT)
        if pid in self.stop_fails:
            raise OSError("synthetic stop error")
        self.active.discard(pid)
        return "stopped"

    def stop_owned_process(self, child: rebuild.Child, seconds: float) -> None:
        self.handle_stops.append(child.pid)
        if child.pid in self.handle_stop_fails:
            raise OSError("synthetic handle refusal")
        self.active.discard(child.pid)


class FakeHttp:
    def __init__(self, host: FakeHost, mode: str = "ok") -> None:
        self.host = host
        self.mode = mode
        self.calls: list[httpx.Request] = []
        self.status_reads = 0
        self.active = False

    def client(self) -> rebuild.Http:
        return rebuild.Http(httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path == DRAIN_PATH:
            return httpx.Response(503)  # Exercise the recorded-PID fallback on Windows.
        if path == "/health":
            if self.mode == "interrupt":
                raise KeyboardInterrupt
            if self.mode == "unhealthy":
                return httpx.Response(503)
            port = request.url.port
            service = "managed-embedding" if port == 8099 else "knowledge-curator"
            assert "Authorization" not in request.headers
            return httpx.Response(200, json={"status": "alive", "service": service})
        if path == rebuild.INDEX_PATH + "/builds":
            if self.mode == "refused":
                return httpx.Response(403, json={"error": {"code": KEY, "message": KEY}})
            if self.mode == "failed_replay":
                return httpx.Response(200, json=status("failed", failureCode=BUILD_REASON))
            return httpx.Response(200, json=status("building"))
        if path.endswith("/activate"):
            if self.mode == "interrupt_activation":
                raise KeyboardInterrupt
            if self.mode == "etag":
                return httpx.Response(409, json={"error": {"code": "index_etag_mismatch"}})
            if self.mode == "activation_timeout":
                raise httpx.ReadTimeout("labelled timeout")
            self.active = True
            return httpx.Response(200, json=status("idle"))
        assert path == rebuild.INDEX_PATH + "/status"
        self.status_reads += 1
        if self.active:
            body = status("idle")
            if self.mode != "coverage_unavailable":
                body["catalogueCoverage"] = COVERAGE
            return httpx.Response(200, json=body)
        if self.mode == "wrong_build":
            return httpx.Response(
                200, json=status("failed", buildId="build-" + "d" * 32, failureCode=BUILD_REASON)
            )
        if self.mode == "failed":
            return httpx.Response(200, json=status("failed", failureCode=BUILD_REASON))
        if self.mode == "unsafe_failure":
            return httpx.Response(200, json=status("failed", failureCode=KEY))
        state = "building" if self.mode == "timeout" or self.status_reads == 1 else "ready"
        return httpx.Response(200, json=status(state))


def listeners(root: Path) -> tuple[rebuild.Listener, rebuild.Listener]:
    return (
        rebuild.Listener("embedding-serve", root / "embed.yaml", 8099, 3, 4096, 1, None),
        rebuild.Listener(
            "knowledge-serve", root / "knowledge.yaml", 8092, 5, 4096, 1, f"Bearer {KEY}"
        ),
    )


def execute(
    host: FakeHost,
    http: FakeHttp,
    operation: rebuild.Operation,
    failures: list[str],
) -> IndexStatus:
    return rebuild._owned_rebuild(
        host,
        http.client(),
        listeners(host.root),
        rebuild.Timeouts(3, 1, 3, 4),
        operation,
        host.root / "logs",
        failures,
    )


def test_the_real_host_starts_a_child_through_the_inherited_spawn(project_tmp: Path) -> None:
    """``RebuildHost`` inherits the launcher's ``spawn``, which the double replaces. The child is a
    stand-in package that prints its subcommand and exits."""
    package = project_tmp / "src" / "image_correction"
    package.mkdir(parents=True)
    # Without it the folder is a namespace portion and the installed package wins.
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(
        "import sys, time\nprint(sys.argv[1])\ntime.sleep(1)\n", encoding="utf-8"
    )
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    host = rebuild.RebuildHost(project_tmp, rebuild.project_environment(project_tmp))
    logs = project_tmp / "logs"
    logs.mkdir()
    try:
        with pytest.raises(rebuild.RebuildError, match="embedding-serve_exited"):
            rebuild._start(
                host,
                rebuild.Http(),
                [],
                replace(listeners(project_tmp)[0], port=port),
                rebuild.Timeouts(60, 0.1, 5, 5),
                logs,
            )
        log_text = (logs / "embedding-serve.out.log").read_text(encoding="utf-8")
        assert log_text.strip() == "embedding-serve"
    finally:
        for process in host._children.values():
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)


def test_build_then_ready_etag_then_activate_and_report(project_tmp: Path) -> None:
    host = FakeHost(project_tmp)
    http = FakeHttp(host)
    operation = rebuild.Operation("fixture-run-id")
    failures: list[str] = []
    checked = execute(host, http, operation, failures)
    assert checked.active_revision == ACTIVE and operation.activated == ACTIVE
    assert checked.catalogue_coverage is not None
    assert checked.catalogue_coverage.aggregate() == {
        "complete": 4,
        "partial": 1,
        "zero": 2,
        "indexed_links": 8,
        "excluded_links": 3,
    }
    calls = [request for request in http.calls if request.url.path.startswith(rebuild.INDEX_PATH)]
    assert [(call.method, call.url.path.removeprefix(rebuild.INDEX_PATH)) for call in calls] == [
        ("POST", "/builds"),
        ("GET", "/status"),
        ("GET", "/status"),
        ("POST", f"/builds/{BUILD}/activate"),
        ("GET", "/status"),
    ]
    assert calls[0].headers["Idempotency-Key"] == "fixture-run-id"
    assert calls[3].headers["If-Match"] == READY_ETAG
    assert all(call.headers["Authorization"] == f"Bearer {KEY}" for call in calls)
    assert host.spawned == ["embedding-serve", "knowledge-serve"]
    assert host.stopped == [2, 1] and not host.active and not failures


def test_reader_budget_pin_only_reaches_knowledge_child(project_tmp: Path) -> None:
    host = FakeHost(project_tmp)
    embedding, knowledge = listeners(project_tmp)
    pin = f"{ACTIVE}:1"
    rebuild._owned_rebuild(
        host,
        FakeHttp(host).client(),
        (embedding, replace(knowledge, reader_budget_transition=ReaderBudgetTransition.parse(pin))),
        rebuild.Timeouts(3, 1, 3, 4),
        rebuild.Operation("transition"),
        project_tmp / "logs",
        [],
    )
    assert "--reader-budget-transition" not in host.commands[0]
    assert host.commands[1][-2:] == ("--reader-budget-transition", pin)


@pytest.mark.parametrize("port", [8092, 8099])
def test_occupied_port_refuses_before_either_child(project_tmp: Path, port: int) -> None:
    host = FakeHost(project_tmp)
    host.busy.add(port)
    http = FakeHttp(host)
    with pytest.raises(rebuild.RebuildError, match="port_in_use"):
        execute(host, http, rebuild.Operation("fixture"), [])
    assert not host.spawned and not host.stopped and not http.calls


def test_unowned_health_listener_is_never_contacted(project_tmp: Path) -> None:
    host = FakeHost(project_tmp)
    host.unowned.add(1)
    http = FakeHttp(host)
    with pytest.raises(rebuild.RebuildError, match="embedding-serve_startup_timeout"):
        execute(host, http, rebuild.Operation("fixture"), [])
    assert host.clock == 3 and host.stopped == [1] and not http.calls


@pytest.mark.parametrize(
    ("mode", "reason", "stopped"),
    [
        ("refused", "index_http_403", [2, 1]),
        ("wrong_build", "index_build_changed", [2, 1]),
        ("failed", "index_build_failed", [2, 1]),
        ("timeout", "index_wait_timeout", [2, 1]),
        ("unhealthy", "embedding-serve_startup_timeout", [1]),
        ("etag", "index_etag_mismatch", [2, 1]),
        ("activation_timeout", "mutation_timeout_check_status", [2, 1]),
        ("coverage_unavailable", "activated_coverage_unavailable", [2, 1]),
    ],
)
def test_refusal_stops_only_owned_children(
    project_tmp: Path,
    mode: str,
    reason: str,
    stopped: list[int],
) -> None:
    host = FakeHost(project_tmp)
    http = FakeHttp(host, mode)
    operation = rebuild.Operation("fixture")
    failures: list[str] = []
    with pytest.raises(rebuild.RebuildError, match=f"^{reason}$"):
        execute(host, http, operation, failures)
    activation_calls = [request for request in http.calls if request.url.path.endswith("/activate")]
    assert len(activation_calls) == (
        1 if mode in {"etag", "activation_timeout", "coverage_unavailable"} else 0
    )
    assert operation.activated == (ACTIVE if mode == "coverage_unavailable" else None)
    assert host.stopped == stopped and not host.active and not failures
    if mode == "timeout":
        assert host.clock == 4


@pytest.mark.parametrize("interrupt_spawn", [False, True])
def test_interrupt_cleans_up_child_before_knowledge_start(
    project_tmp: Path,
    interrupt_spawn: bool,
) -> None:
    host = FakeHost(project_tmp)
    host.interrupt_on_spawn = interrupt_spawn
    http = FakeHttp(host, "ok" if interrupt_spawn else "interrupt")
    with pytest.raises(KeyboardInterrupt):
        execute(host, http, rebuild.Operation("fixture"), [])
    assert host.spawned == ["embedding-serve"] and host.stopped == [1] and not host.active


def test_one_cleanup_failure_does_not_skip_the_other_child(project_tmp: Path) -> None:
    host = FakeHost(project_tmp)
    host.stop_fails.add(2)
    host.handle_stop_fails.add(2)
    failures: list[str] = []
    execute(host, FakeHttp(host), rebuild.Operation("fixture"), failures)
    assert failures == ["knowledge-serve"] and host.stopped == [2, 1]


def test_tree_stop_failure_reaps_the_owned_handle(project_tmp: Path) -> None:
    host = FakeHost(project_tmp)
    host.stop_fails.add(2)
    failures: list[str] = []
    execute(host, FakeHttp(host), rebuild.Operation("fixture"), failures)
    assert not failures and not host.active
    assert host.stopped == [2, 1] and host.handle_stops == [2]


@pytest.mark.parametrize("interrupt_cleanup", [False, True])
def test_interrupt_after_both_children_start_stops_both(
    project_tmp: Path,
    interrupt_cleanup: bool,
) -> None:
    host = FakeHost(project_tmp)
    host.interrupt_on_stop = 2 if interrupt_cleanup else None
    mode = "ok" if interrupt_cleanup else "interrupt_activation"
    operation = rebuild.Operation("fixture")
    with pytest.raises(KeyboardInterrupt):
        execute(host, FakeHttp(host, mode), operation, [])
    assert operation.build_id == BUILD
    assert operation.activated == (ACTIVE if interrupt_cleanup else None)
    assert host.stopped == [2, 1] and not host.active


@pytest.mark.parametrize(
    ("owner", "root_identity", "accepted"),
    [
        (91, "100", True),
        (92, "100", True),
        (93, "100", True),
        (97, "100", False),
        (98, "100", False),
        (92, "500", False),
        (92, None, False),
    ],
)
def test_windows_listener_must_belong_to_the_recorded_process_tree(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    owner: int,
    root_identity: str | None,
    accepted: bool,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SYSTEMROOT", str(project_tmp))
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    identities = {91: root_identity, 92: "200", 93: "300", 97: "400", 98: "50"}
    monkeypatch.setattr(rebuild, "process_identity", identities.get)
    monkeypatch.setattr(rebuild, "_windows_parent_pids", lambda: {92: 91, 93: 92, 97: 80, 98: 91})
    lines = [f"TCP 127.0.0.1:8099 0.0.0.0:0 LISTENING {owner}".encode()]
    monkeypatch.setattr(
        subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=b"\n".join(lines))
    )
    child = rebuild.Child(listeners(project_tmp)[0], 91, "100")
    host = rebuild.RebuildHost(project_tmp)
    monkeypatch.setattr(host, "exited", lambda _: False)
    assert host.owns_listener(child, 3) is accepted
    lines[:] = [
        b"TCP 127.0.0.1:8099 0.0.0.0:0 LISTENING 92",
        b"TCP 127.0.0.1:8099 0.0.0.0:0 LISTENING 97",
    ]
    assert not host.owns_listener(child, 3)
    lines[:] = [b"TCP 127.0.0.1:8099 127.0.0.1:32001 ESTABLISHED 91"]
    assert not host.owns_listener(child, 3)


@pytest.mark.parametrize("reused_pid", [91, 92])
def test_windows_netstat_does_not_authorize_a_reused_pid(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    reused_pid: int,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SYSTEMROOT", str(project_tmp))
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    identities = {91: "100", 92: "200"}
    monkeypatch.setattr(rebuild, "process_identity", identities.get)
    monkeypatch.setattr(rebuild, "_windows_parent_pids", lambda: {92: 91})

    def netstat(*_args: object, **_kwargs: object) -> SimpleNamespace:
        identities[reused_pid] = "500"
        return SimpleNamespace(stdout=b"TCP 127.0.0.1:8099 0.0.0.0:0 LISTENING 92")

    monkeypatch.setattr(subprocess, "run", netstat)
    host = rebuild.RebuildHost(project_tmp)
    monkeypatch.setattr(host, "exited", lambda _: False)
    assert not host.owns_listener(rebuild.Child(listeners(project_tmp)[0], 91, "100"), 3)


def test_linux_listener_and_cleanup_use_the_owned_session(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(rebuild, "Path", lambda _: project_tmp)
    monkeypatch.setattr(rebuild, "linux_process_group_ids", lambda _: (91, 92))
    monkeypatch.setattr(os, "getpgid", lambda _: 91, raising=False)
    monkeypatch.setattr(os, "getsid", lambda _: 91, raising=False)
    monkeypatch.setattr(rebuild, "process_identity", {91: "100", 92: "200"}.get)
    (project_tmp / "91/net").mkdir(parents=True)
    (project_tmp / "91/net/tcp").write_text(
        "0: 0100007F:1FA3 00000000:0000 0A 0 0 0 0 0 33\n", encoding="ascii"
    )
    (project_tmp / "91/fd").mkdir()
    (project_tmp / "92/fd").mkdir(parents=True)
    (project_tmp / "92/fd/1").touch()
    monkeypatch.setattr(rebuild, "_fd_target", lambda _: "socket:[33]")
    child = rebuild.Child(listeners(project_tmp)[0], 91, "100")
    host = rebuild.RebuildHost(project_tmp)
    monkeypatch.setattr(host, "exited", lambda _: False)
    assert host.owns_listener(child, 3)
    monkeypatch.setattr(os, "getsid", lambda pid: pid, raising=False)
    assert not host.owns_listener(child, 3)

    monkeypatch.setattr(host, "exited", lambda _: True)
    monkeypatch.setattr(host, "_group_alive", lambda _: True)
    assert not host.tree_exited(child)
    monkeypatch.setattr(host, "_group_alive", lambda _: False)
    assert host.tree_exited(child)


@pytest.mark.parametrize(
    "error", [subprocess.TimeoutExpired("netstat", 1), subprocess.CalledProcessError(1, "netstat")]
)
def test_startup_retries_transient_ownership_probe_errors(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: subprocess.SubprocessError,
) -> None:
    host = FakeHost(project_tmp)
    owned = host.owns_listener
    errors = [error]

    def intermittent(child: rebuild.Child, seconds: float) -> bool:
        if errors:
            raise errors.pop()
        return owned(child, seconds)

    monkeypatch.setattr(host, "owns_listener", intermittent)
    failures: list[str] = []
    result = execute(host, FakeHttp(host), rebuild.Operation("fixture"), failures)
    assert result.active_revision == ACTIVE and host.clock == 2
    assert not host.active and not failures


def test_windows_teardown_verifies_recorded_descendants_after_root_exit(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    child = rebuild.Child(listeners(project_tmp)[0], 91, "100", {92: "200", 93: "300"})
    identities = {92: "200", 93: "400"}  # PID 93 has already been reused.
    monkeypatch.setattr(rebuild, "process_identity", identities.get)
    host = rebuild.RebuildHost(project_tmp)
    monkeypatch.setattr(host, "exited", lambda _: True)
    stopped: list[int] = []

    def stop(pid: int, identity: str, *_timing: float) -> str:
        assert identities.pop(pid) == identity
        stopped.append(pid)
        return "stopped"

    monkeypatch.setattr(host, "kill_tree", stop)
    assert not host.tree_exited(child)
    host.stop_windows_descendants(child, host.now() + 4, 1)
    assert stopped == [92] and host.tree_exited(child)


@pytest.mark.parametrize(
    ("mode", "error", "reason", "status_reads"),
    [
        ("failed", "index_build_failed", BUILD_REASON, 1),
        ("failed_replay", "index_build_failed", BUILD_REASON, 0),
        ("unsafe_failure", "index_build_failed", None, 1),
        ("wrong_build", "index_build_changed", None, 1),
    ],
)
def test_reports_only_the_closed_reason_from_the_same_build(
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    mode: str,
    error: str,
    reason: str | None,
    status_reads: int,
) -> None:
    host = FakeHost(project_tmp)
    fake = FakeHttp(host, mode)
    operation = rebuild.Operation("failure-key")
    failures: list[str] = []
    with pytest.raises(rebuild.RebuildError, match=error):
        execute(host, fake, operation, failures)
    rebuild._print_failure(error, operation, None, failures)
    output = capsys.readouterr().err
    assert json.loads(output)["service_failure_code"] == reason
    assert KEY not in output
    assert fake.status_reads == status_reads
    assert not host.active and failures == []


@pytest.mark.parametrize(
    ("mode", "reason"), [("ok", None), ("failed", BUILD_REASON), ("unsafe_failure", None)]
)
def test_dry_run_only_reads_status(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
    reason: str | None,
) -> None:
    monkeypatch.setattr(sys, "prefix", str(project_tmp / ".venv"))
    host = FakeHost(project_tmp)
    fake = FakeHttp(host, mode)
    fake.active = mode == "ok"
    monkeypatch.setattr(rebuild, "_profiles", lambda _: ((listeners(project_tmp)[1],), 4))
    http = fake.client()
    monkeypatch.setattr(rebuild, "Http", lambda: http)
    code = rebuild.run(
        ["--project-root", str(project_tmp), "--config", "configs/knowledge.yaml", "--dry-run"]
    )
    assert code == 0 and fake.calls[0].method == "GET" and len(fake.calls) == 1
    output = capsys.readouterr()
    payload = json.loads(output.out)
    assert payload["snapshot_id"] == (ACTIVE if fake.active else None)
    assert payload["service_failure_code"] == reason
    assert KEY not in output.out + output.err


@pytest.mark.parametrize("outside_run_root", [False, True])
def test_cli_uses_only_the_configured_project_run_log_root(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outside_run_root: bool,
) -> None:
    monkeypatch.setattr(sys, "prefix", str(project_tmp / ".venv"))
    host = FakeHost(project_tmp)
    http = FakeHttp(host).client()
    monkeypatch.setattr(rebuild, "_profiles", lambda _: (listeners(project_tmp), 19))
    monkeypatch.setattr(rebuild, "Http", lambda: http)
    monkeypatch.setattr(rebuild, "RebuildHost", lambda *_: host)
    monkeypatch.setattr(rebuild, "project_environment", lambda _: {})
    logs = project_tmp / "runs" / "chosen"
    logs.mkdir(parents=True)
    log_root = project_tmp if outside_run_root else logs
    code = rebuild.run(
        [
            "--project-root",
            str(project_tmp),
            "--config",
            "configured-knowledge",
            "--embedding-profile",
            "configured-embedding",
            "--log-root",
            str(log_root),
            "--startup-timeout-seconds",
            "3",
            "--poll-seconds",
            "1",
            "--shutdown-timeout-seconds",
            "4",
        ]
    )
    output = capsys.readouterr()
    assert KEY not in output.out + output.err
    if outside_run_root:
        assert code == 2 and not host.spawned and not list(logs.iterdir())
    else:
        assert code == 0 and host.stopped == [2, 1] and len(list(logs.iterdir())) == 1


@pytest.mark.parametrize("body", [b"[" * 64, b"x" * 4097])
def test_bounded_status_refuses_malformed_payload(project_tmp: Path, body: bytes) -> None:
    http = rebuild.Http(httpx.MockTransport(lambda _: httpx.Response(200, content=body)))
    with pytest.raises(rebuild.RebuildError, match=r"index_status_invalid|response_too_large"):
        rebuild._status(http, listeners(project_tmp)[1], "GET", "/status", {}, 2)


def test_redirect_is_not_followed_with_the_curator_credential(project_tmp: Path) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(307, headers={"Location": "http://localhost:2/redirected"})

    with pytest.raises(rebuild.RebuildError, match="index_http_307"):
        rebuild._status(
            rebuild.Http(httpx.MockTransport(respond)),
            listeners(project_tmp)[1],
            "GET",
            "/status",
            {},
            2,
        )
    assert len(calls) == 1 and calls[0].url.port == 8092


@pytest.mark.parametrize("credential_mode", ["loopback", "keyed", "missing"])
def test_curator_and_embedding_profile_validation(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    credential_mode: str,
) -> None:
    api: Any = SimpleNamespace(
        bind_host="127.0.0.1",
        port=9022,
        tls=SimpleNamespace(mode="none"),
        enable_index=True,
        gateway_actor_id="curator" if credential_mode != "loopback" else None,
        development_actor_id="local-curator",
        trusted_gateway_required=False,
        inbound_api_key_file="configured-curator-key" if credential_mode == "keyed" else None,
        public_request_timeout_ms=3000,
        max_response_bytes=4096,
        server_graceful_shutdown_seconds=3,
    )
    engine = SimpleNamespace(model="configured-embedder", dimensions=32, family="fixture")
    embedding_api = SimpleNamespace(**vars(api))
    embedding_api.port = 9023
    embedding_api.request_timeout_seconds = 3
    embedding_api.inbound_api_key_file = None
    embed = SimpleNamespace(
        settings=SimpleNamespace(embedding=SimpleNamespace(api=embedding_api, engine=engine)),
        config_path=project_tmp / "embed.yaml",
    )
    knowledge = SimpleNamespace(
        config_path=project_tmp / "knowledge.yaml",
        project_paths=project_tmp,
        settings=SimpleNamespace(
            knowledge=SimpleNamespace(index=SimpleNamespace(verification_reader_model_id=None))
        ),
    )
    runtime = SimpleNamespace(
        api=api,
        build_timeout_seconds=19,
        external_embedding=SimpleNamespace(
            family=engine.family,
            config=SimpleNamespace(
                base_url="http://127.0.0.1:9023/v1", model=engine.model, dimensions=32, endpoints=()
            ),
        ),
    )
    paths: list[str] = []

    def load_key(_root: Path, *, inbound_api_key_file: str, **_kwargs: object) -> Any:
        paths.append(inbound_api_key_file)
        return SimpleNamespace(bearer_authorization=lambda: f"Bearer {KEY}".encode())

    monkeypatch.setattr(rebuild, "load_inbound_security", load_key)
    monkeypatch.setattr(rebuild, "assemble_knowledge_runtime_settings", lambda _: runtime)
    monkeypatch.setattr(
        rebuild,
        "load_service_settings",
        lambda _path, _root, kind: knowledge if kind == "knowledge" else embed,
    )
    args = Namespace(
        dry_run=False,
        config=knowledge.config_path,
        embedding_profile=embed.config_path,
        project_root=project_tmp,
    )
    if credential_mode == "missing":
        with pytest.raises(rebuild.RebuildError, match="curator_key_path_required"):
            rebuild._profiles(args)
        return
    configured, seconds = rebuild._profiles(args)
    assert [item.port for item in configured] == [9023, 9022] and seconds == 19
    assert paths == (["configured-curator-key"] if credential_mode == "keyed" else [])
    embedding_api.port = 9024
    with pytest.raises(rebuild.RebuildError, match="embedding_profile_binding_mismatch"):
        rebuild._profiles(args)


@pytest.mark.parametrize(
    "argument", [[], ["--embedding-profile", "profile", "--poll-seconds", "nan"]]
)
def test_rebuild_requires_explicit_profile_and_finite_operator_budgets(argument: list[str]) -> None:
    with pytest.raises(SystemExit, match="2"):
        rebuild._parse(["--project-root", ".", "--config", "foo", *argument])


def test_rebuild_pins_child_origin_in_host_environment(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "prefix", str(project_tmp / ".venv"))
    host = FakeHost(project_tmp)
    http = FakeHttp(host).client()
    seen_env: list[dict[str, str]] = []

    def make_host(_root: Path, env: dict[str, str]) -> FakeHost:
        seen_env.append(env)
        return host

    monkeypatch.setattr(rebuild, "_profiles", lambda _: (listeners(project_tmp), 19))
    monkeypatch.setattr(rebuild, "Http", lambda: http)
    monkeypatch.setattr(rebuild, "RebuildHost", make_host)
    logs = project_tmp / "runs" / "chosen"
    logs.mkdir(parents=True)
    code = rebuild.run(
        [
            "--project-root",
            str(project_tmp),
            "--config",
            "configured-knowledge",
            "--embedding-profile",
            "configured-embedding",
            "--log-root",
            str(logs),
            "--startup-timeout-seconds",
            "3",
            "--poll-seconds",
            "1",
            "--shutdown-timeout-seconds",
            "4",
        ]
    )
    assert code == 0
    assert len(seen_env) == 1
    env = seen_env[0]
    expected_root = str(package_root())
    assert env["PYTHONPATH"] == expected_root
    assert env[PARENT_PACKAGE_ROOT] == expected_root
    assert env["PYTHONNOUSERSITE"] == "1"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
