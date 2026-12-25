"""R-267: the test-UI launcher (start order, health waits, recorded PIDs, teardown, sampler).

The launch logic runs over a labelled in-memory host double (a fake process table, clock, port
table and GPU/RAM readings): no model, service or GPU is started. One test spawns a real idle
Python child (not a model) to prove the platform process handling stops it by recorded PID.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import http.client
import importlib.util
import json
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest import mock

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "r3_e2e" / "test_ui_launch.py"
EXAMPLE = ROOT / "configs" / "evaluation" / "r3-test-ui-launch.example.yaml"


def _load() -> ModuleType:
    name = "test_ui_launch_under_test"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


launch = _load()
PORTS = {"flux-editor": 8101, "correction-gen": 8070, "correction-edit": 8071, "test-ui": 8765}


class FakeHost:
    """A labelled double of the host: processes, listening ports, clock and readings."""

    def __init__(self) -> None:
        self.t = 0.0
        self.next_pid = 1000
        self.alive: dict[int, str] = {}
        self.spawned: list[tuple[str, list[str]]] = []
        self.killed: list[int] = []
        self.identity: dict[int, str] = {}
        self.raise_on: dict[int, BaseException] = {}
        self.kill_args: list[tuple[float, float, float]] = []
        self.healthy_after: dict[str, float] = dict.fromkeys(PORTS, 1.0)
        self.started_at: dict[str, float] = {}
        self.crash: set[str] = set()
        self.stuck_ports: set[int] = set()
        self.foreign_ports: set[int] = set()
        self.gpu: list[int | None] = [0]
        self.ram = 20000.0
        self.reads = 0
        self.own: set[int] = set()  # children of the process that runs the stop
        self.environments: dict[str, dict[str, str]] = {}
        # A ready probe: how long it runs and its exit code (None: it never ends).
        self.probes: dict[str, tuple[float, int] | None] = {}
        self.returncodes: dict[int, int] = {}

    def spawn(
        self,
        argv: Sequence[str],
        stdout: Path,
        stderr: Path,
        record: Callable[[int, str], None],
        environment: Mapping[str, str],
    ) -> int:
        name = stdout.name.removesuffix(".out.log")
        self.next_pid += 1
        pid = self.next_pid
        self.alive[pid] = name
        self.own.add(pid)
        self.identity[pid] = f"created-{pid}"
        self.started_at[name] = self.t
        self.spawned.append((name, list(argv)))
        self.environments[name] = dict(environment)
        try:
            record(pid, self.identity[pid])
        except BaseException:
            # The contract of the real host: a child that could not be recorded is stopped.
            self.alive.pop(pid)
            self.killed.append(pid)
            raise
        return pid

    def kill_tree(
        self,
        pid: int,
        identity: str,
        grace_seconds: float,
        command_timeout_seconds: float,
        poll_seconds: float,
    ) -> str:
        self.kill_args.append((grace_seconds, command_timeout_seconds, poll_seconds))
        if pid in self.raise_on:
            raise self.raise_on[pid]
        if self.identity.get(pid) != identity:
            return "pid_reused"  # the PID belongs to another process now: nothing is signalled
        if pid not in self.alive and pid not in self.own:
            return "leader_gone"  # a later ``down``: no ownership proof, nothing is signalled
        self.killed.append(pid)
        self.alive.pop(pid, None)
        return "stopped"

    def _up(self, name: str) -> bool:
        return (
            name in self.started_at and self.t - self.started_at[name] >= self.healthy_after[name]
        )

    def http_ok(self, url: str, timeout_seconds: float) -> bool:
        return any(
            f":{port}/" in url and self._up(name) and name in self.alive.values()
            for name, port in PORTS.items()
        )

    def port_listening(self, port: int, timeout_seconds: float) -> bool:
        if port in self.foreign_ports or port in self.stuck_ports:
            return True
        return any(PORTS.get(name) == port for name in self.alive.values())

    def returncode(self, pid: int) -> int | None:
        name = self.alive.get(pid)
        if name is not None:
            script = self.probes.get(name)
            if script is None or self.t - self.started_at[name] < script[0]:
                return None
            self.alive.pop(pid)
            self.returncodes[pid] = script[1]
        return self.returncodes.get(pid)

    def gpu_used_mib(self, command: Sequence[str], timeout_seconds: float) -> int | None:
        value = self.gpu[min(self.reads, len(self.gpu) - 1)]
        self.reads += 1
        return value

    def free_ram_mb(self) -> float:
        return self.ram

    def exited(self, pid: int) -> bool:
        name = self.alive.get(pid)
        if name is None:
            return True
        if name in self.crash:
            self.alive.pop(pid)
            return True
        return False

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def _profile() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    return raw


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project root holding every file the example profile's path tokens name."""

    for rel in (
        "configs/evaluation/r3-gen-8gb-correction.local.yaml",
        "configs/evaluation/r3-edit-8gb-correction.local.yaml",
        "configs/evaluation/r3-test-ui.example.yaml",
        "configs/evaluation/launch.yaml",
        "scripts/r3_e2e/test_ui_serve.py",
        "scripts/r3_e2e/concept_pool_ready.py",
    ):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x", encoding="utf-8")
    (tmp_path / "configs/evaluation/launch.yaml").write_text(yaml.safe_dump(_profile()), "utf-8")
    return tmp_path


def _launcher(project: Path, host: FakeHost, **changes: Any) -> Any:
    raw = _profile() | changes
    paths = ProjectPaths(project)
    return launch.Launcher(launch.LaunchSettings.model_validate(raw), paths, host)


# --- the profile -------------------------------------------------------------------------------


def test_the_example_profile_validates_and_names_the_local_stack() -> None:
    parsed = launch.LaunchSettings.model_validate(_profile())
    assert [item.name for item in parsed.services] == list(PORTS)
    assert [item.port for item in parsed.services] == list(PORTS.values())
    assert parsed.watched_ports() == [8070, 8071, 8080, 8090, 8101, 8765]


def _mutations() -> list[tuple[str, Any]]:
    def drop(key: str) -> Any:
        return lambda raw: raw.pop(key)

    def service(change: Any) -> Any:
        return lambda raw: change(raw["services"][0])

    return [
        ("missing_log_root", drop("log_root")),
        ("missing_gates", drop("gates")),
        ("unknown_key", lambda raw: raw.update(extra=1)),
        ("wrong_schema", lambda raw: raw.update(schema_version="other/1")),
        ("zero_grace", lambda raw: raw.update(stop_grace_seconds=0)),
        ("missing_stop_command_timeout", drop("stop_command_timeout_seconds")),
        ("zero_stop_command_timeout", lambda raw: raw.update(stop_command_timeout_seconds=0)),
        ("missing_stop_poll", drop("stop_poll_seconds")),
        ("negative_stop_poll", lambda raw: raw.update(stop_poll_seconds=-0.1)),
        ("string_port", service(lambda s: s.update(port="8101"))),
        ("port_zero", service(lambda s: s.update(port=0))),
        ("empty_command", service(lambda s: s.update(command=[]))),
        ("bad_name", service(lambda s: s.update(name="Flux Editor"))),
        ("remote_health", service(lambda s: s.update(health_url="http://example.test:8101/h"))),
        ("file_health", service(lambda s: s.update(health_url="file:///etc/passwd"))),
        ("no_timeout", service(lambda s: s.pop("health_timeout_seconds"))),
        ("duplicate_port", lambda raw: raw["services"][1].update(port=8101)),
        ("duplicate_name", lambda raw: raw["services"][1].update(name="flux-editor")),
        ("no_services", lambda raw: raw.update(services=[])),
        ("negative_interval", lambda raw: raw["sample"].update(interval_seconds=-1)),
        ("missing_gpu_key", lambda raw: raw["sample"].pop("gpu_command")),
        ("missing_environment", service(lambda s: s.pop("environment"))),
        ("null_environment", service(lambda s: s.update(environment=None))),
        ("number_value", service(lambda s: s.update(environment={"PYTHONHASHSEED": 0}))),
        ("missing_ready_probe", service(lambda s: s.pop("ready_probe"))),
        ("probe_without_timeout", service(lambda s: s.update(ready_probe={"command": ["x"]}))),
        ("probe_without_command", service(lambda s: s.update(ready_probe={"timeout_seconds": 5}))),
        (
            "probe_empty_command",
            service(lambda s: s.update(ready_probe={"command": [], "timeout_seconds": 5})),
        ),
        (
            "probe_zero_timeout",
            service(lambda s: s.update(ready_probe={"command": ["x"], "timeout_seconds": 0})),
        ),
        (
            "probe_endless_timeout",
            service(
                lambda s: s.update(ready_probe={"command": ["x"], "timeout_seconds": float("inf")})
            ),
        ),
        (
            "probe_unknown_key",
            service(
                lambda s: s.update(
                    ready_probe={"command": ["x"], "timeout_seconds": 5, "retries": 1}
                )
            ),
        ),
    ]


@pytest.mark.parametrize(("case", "mutate"), _mutations(), ids=[c for c, _ in _mutations()])
def test_an_invalid_or_incomplete_profile_is_refused(case: str, mutate: Any) -> None:
    raw = copy.deepcopy(_profile())
    mutate(raw)
    with pytest.raises(ValueError):
        launch.LaunchSettings.model_validate(raw)


def test_a_non_default_profile_value_is_honoured(project: Path) -> None:
    raw = _profile()
    raw["gates"]["min_free_ram_mb"] = 123
    raw["sample"]["ports"] = [9999]
    parsed = launch.LaunchSettings.model_validate(raw)
    assert parsed.gates.min_free_ram_mb == 123 and 9999 in parsed.watched_ports()
    host = FakeHost()
    host.ram = 100.0
    with pytest.raises(launch.LaunchError) as refused:
        launch.Launcher(parsed, ProjectPaths(project), host).gates()
    assert refused.value.code == "ram_too_low"


def test_load_settings_refuses_a_profile_outside_configs_or_unreadable(project: Path) -> None:
    paths = ProjectPaths(project)
    ok = launch.load_settings(paths, Path("configs/evaluation/launch.yaml"))
    assert ok.log_root == "runs/test-ui-launch"
    (project / "scripts/bad.yaml").write_text(yaml.safe_dump(_profile()), encoding="utf-8")
    for name in ("scripts/bad.yaml", "configs/evaluation/missing.yaml", "../outside.yaml"):
        with pytest.raises(launch.LaunchError) as refused:
            launch.load_settings(paths, Path(name))
        assert refused.value.code == "launch_profile_invalid"
    (project / "configs/evaluation/broken.yaml").write_text("a: [", encoding="utf-8")
    with pytest.raises(launch.LaunchError):
        launch.load_settings(paths, Path("configs/evaluation/broken.yaml"))


# --- path tokens -------------------------------------------------------------------------------


def _service(command: list[str]) -> Any:
    spec = copy.deepcopy(_profile()["services"][0])
    spec["command"] = command
    return launch.ServiceSpec.model_validate(spec)


def test_path_tokens_must_stay_inside_the_project_and_exist(project: Path) -> None:
    paths = ProjectPaths(project)
    ok = launch.resolve_command(
        paths, _service(["-m", "x", "@path:configs/evaluation/launch.yaml"])
    )
    assert ok == ["-m", "x", "configs/evaluation/launch.yaml"]
    (project / ".secrets").mkdir()
    (project / ".secrets" / "k").write_text("dummy", encoding="utf-8")
    absolute = str(Path(project.anchor) / "x")
    for bad in ("../outside.yaml", "configs/evaluation/absent.yaml", absolute, ".secrets/k"):
        with pytest.raises(launch.LaunchError) as refused:
            launch.resolve_command(paths, _service([f"@path:{bad}"]))
        assert refused.value.code == "command_path_refused"


@pytest.fixture(scope="module")
def _module_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("proj")
    (base / "configs").mkdir()
    (base / "configs" / "a.yaml").write_text("x", encoding="utf-8")
    return base


@settings(max_examples=200, deadline=None)
@given(token=st.text(alphabet="./\\:abcA ~$%-_*?", max_size=24))
def test_a_resolved_path_token_never_leaves_the_project_root(
    _module_project: Path, token: str
) -> None:
    """Invariant: any token resolves to a project-relative path inside the root, or is refused."""

    try:
        out = launch.resolve_command(ProjectPaths(_module_project), _service([f"@path:{token}"]))
    except launch.LaunchError as refused:
        assert refused.code == "command_path_refused"
        return
    resolved = (_module_project / out[0]).resolve()
    assert resolved.is_relative_to(_module_project.resolve()) and resolved.exists()
    assert not Path(out[0]).is_absolute() and ".." not in Path(out[0]).parts


def _expanduser_without_home(self: Path) -> Path:
    """The real failure of a CI job or service account with no home: ``~`` cannot expand."""
    if str(self).startswith("~"):
        raise RuntimeError("Could not determine home directory.")
    return self


@settings(max_examples=200, deadline=None)
@given(token=st.text(alphabet="./\\:abcA ~$%-_*?", max_size=24))
def test_a_resolved_path_token_is_refused_or_inside_the_root_without_a_home(
    _module_project: Path, token: str
) -> None:
    """The same invariant on a host with no home directory (the CI case ``~?``)."""

    with mock.patch.object(Path, "expanduser", _expanduser_without_home):
        try:
            out = launch.resolve_command(
                ProjectPaths(_module_project), _service([f"@path:{token}"])
            )
        except launch.LaunchError as refused:
            assert refused.code == "command_path_refused"
            return
    assert (_module_project / out[0]).resolve().is_relative_to(_module_project.resolve())
    assert not Path(out[0]).is_absolute() and ".." not in Path(out[0]).parts


@pytest.mark.parametrize("token", ["~", "~?", "~/configs/evaluation/launch.yaml", "~user/x"])
def test_a_home_relative_path_is_refused_with_a_code_when_no_home_exists(
    project: Path, token: str
) -> None:
    paths = ProjectPaths(project)
    with mock.patch.object(Path, "expanduser", _expanduser_without_home):
        with pytest.raises(launch.LaunchError) as command:
            launch.resolve_command(paths, _service([f"@path:{token}"]))
        assert command.value.code == "command_path_refused"
        with pytest.raises(launch.LaunchError) as profile:
            launch.load_settings(paths, Path(token))
        assert profile.value.code == "launch_profile_invalid"
        broken = launch.LaunchSettings.model_validate(_profile() | {"log_root": token})
        with pytest.raises(launch.LaunchError) as log_root:
            launch.Launcher(broken, paths, FakeHost()).log_dir("runs/x")
        assert log_root.value.code == "log_root_refused"


# --- up ----------------------------------------------------------------------------------------


def test_up_starts_in_order_records_every_pid_and_waits_for_health(project: Path) -> None:
    host = FakeHost()
    host.healthy_after = {
        "flux-editor": 12.0,
        "correction-gen": 6.0,
        "correction-edit": 7.0,
        "test-ui": 3.0,
    }
    launcher = _launcher(project, host)
    log_dir, report = launcher.up("20261127T000000Z")
    assert [name for name, _ in host.spawned] == list(PORTS)
    assert [item["name"] for item in report] == list(PORTS)
    # A service healthy after 7 s is seen at the next 2 s poll tick (8 s).
    assert [item["healthy_seconds"] for item in report] == [12.0, 6.0, 8.0, 3.0]
    state = json.loads((log_dir / "state.json").read_text("utf-8"))
    assert [item["pid"] for item in state["services"]] == sorted(host.alive)
    assert [item["port"] for item in state["services"]] == list(PORTS.values())
    assert host.killed == []
    flux = dict(host.spawned)["flux-editor"]
    assert flux[:3] == ["-m", "image_correction", "editor-serve"]
    assert "configs/evaluation/r3-gen-8gb-correction.local.yaml" in flux
    assert log_dir.parent == project / "runs" / "test-ui-launch"


@pytest.mark.parametrize(
    ("failing", "code"), [("not_healthy", "service_not_healthy"), ("crash", "service_exited")]
)
def test_a_service_that_never_turns_healthy_stops_everything_started(
    project: Path, failing: str, code: str
) -> None:
    host = FakeHost()
    if failing == "not_healthy":
        host.healthy_after["correction-edit"] = 10_000.0
    else:
        host.crash.add("correction-edit")
    launcher = _launcher(project, host)
    with pytest.raises(launch.LaunchError) as refused:
        launcher.up("20261127T000001Z")
    assert refused.value.code == code
    started = [pid for pid, _name in sorted(host.alive.items())] + host.killed
    assert host.alive == {} or set(host.alive) <= set(host.killed)
    # Reverse start order: the newest PID is stopped first, and each started PID exactly once.
    assert host.killed == sorted(host.killed, reverse=True) and len(host.killed) == 3
    assert started


def test_a_health_wait_honours_the_profile_timeout(project: Path) -> None:
    host = FakeHost()
    host.healthy_after["flux-editor"] = 30.0
    raw = _profile()
    raw["services"][0]["health_timeout_seconds"] = 10.0
    launcher = launch.Launcher(
        launch.LaunchSettings.model_validate(raw), ProjectPaths(project), host
    )
    with pytest.raises(launch.LaunchError) as refused:
        launcher.up("20261127T000002Z")
    assert refused.value.code == "service_not_healthy" and 10.0 <= host.t < 14.0


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (lambda h: h.foreign_ports.add(8080), "port_in_use"),
        (lambda h: h.foreign_ports.add(8765), "port_in_use"),
        (lambda h: h.gpu.__setitem__(0, 1025), "gpu_not_idle"),
        (lambda h: h.gpu.__setitem__(0, None), "gpu_unreadable"),
        (lambda h: setattr(h, "ram", 7999.0), "ram_too_low"),
    ],
)
def test_up_refuses_before_starting_anything_when_a_gate_fails(
    project: Path, setup: Any, code: str
) -> None:
    host = FakeHost()
    setup(host)
    with pytest.raises(launch.LaunchError) as refused:
        _launcher(project, host).up("20261127T000003Z")
    assert refused.value.code == code and host.spawned == []
    assert not (project / "runs" / "test-ui-launch").exists()


def test_the_gpu_gate_is_skipped_when_the_profile_has_no_gpu_tool(project: Path) -> None:
    raw = _profile()
    raw["sample"]["gpu_command"] = None
    host = FakeHost()
    host.gpu = [99999]
    launcher = launch.Launcher(
        launch.LaunchSettings.model_validate(raw), ProjectPaths(project), host
    )
    assert launcher.gates()["gpu_used_mib"] is None


# --- down and sample ---------------------------------------------------------------------------


def test_down_stops_the_recorded_pids_in_reverse_and_reports_free_ports(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000004Z")
    pids = sorted(host.alive)
    result = launcher.down(log_dir)
    assert host.killed == list(reversed(pids)) and host.alive == {}
    assert result["ports_still_listening"] == [] and result["gpu_used_mib"] == 0
    assert [item["pid"] for item in result["stopped"]] == list(reversed(pids))


def test_down_reports_a_port_that_stays_busy(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000005Z")
    host.stuck_ports.add(8080)
    result = launcher.down(log_dir)
    assert result["ports_still_listening"] == [8080]
    # Only the recorded PIDs were stopped: the foreign listener is reported, never killed.
    assert len(host.killed) == 4


def test_only_a_run_directory_under_the_log_root_is_accepted(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000006Z")
    assert launcher.log_dir(log_dir.relative_to(project)) == log_dir.resolve()
    (project / "runs" / "other").mkdir()
    (project / "runs" / "test-ui-launch" / "20261127T000006Z" / "nested").mkdir()
    for bad in ("runs/other", "runs/test-ui-launch/20261127T000006Z/nested", "runs/absent", ".."):
        with pytest.raises(launch.LaunchError) as refused:
            launcher.log_dir(bad)
        assert refused.value.code == "log_dir_refused"
    with pytest.raises(launch.LaunchError) as unreadable:
        launcher.down(
            (project / "runs" / "test-ui-launch").resolve() / "20261127T000006Z" / "nested"
        )
    assert unreadable.value.code == "state_unreadable"


def test_the_sampler_writes_one_row_per_interval_and_a_summary(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000007Z")
    host.reads = 0
    host.gpu = [100, 3900, 4100, 800]
    host.ram = 9000.0
    summary = launcher.sample(log_dir, 3.0)
    rows = [
        json.loads(line) for line in (log_dir / "samples.jsonl").read_text("utf-8").splitlines()
    ]
    assert summary["samples"] == len(rows) == 4
    assert summary["peak_gpu_used_mib"] == 4100 and summary["min_free_ram_mb"] == 9000
    assert summary["ports_seen_listening"] == [8070, 8071, 8101, 8765]
    assert [row["gpu_used_mib"] for row in rows] == [100, 3900, 4100, 800]
    assert json.loads((log_dir / "sample-summary.json").read_text("utf-8")) == summary


# --- teardown safety (reviewer probes of fix round 1) -------------------------------------------


def _state(log_dir: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((log_dir / "state.json").read_text("utf-8"))
    return loaded


def test_up_records_pid_and_identity_inside_spawn_and_marks_stopped_after_down(
    project: Path,
) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000010Z")
    state = _state(log_dir)
    assert state["schema_version"] == "r3-test-ui-launch-state/1"
    assert [(s["pid"], s["identity"]) for s in state["services"]] == [
        (pid, f"created-{pid}") for pid in sorted(host.identity)
    ]
    assert not any(item["stopped"] for item in state["services"])
    launcher.down(log_dir)
    assert all(item["stopped"] for item in _state(log_dir)["services"])


def test_a_second_down_stops_nothing_and_says_so(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000011Z")
    first = launcher.down(log_dir)
    killed = list(host.killed)
    second = launcher.down(log_dir)
    assert len(killed) == 4 and host.killed == killed
    assert second["stopped"] == [] and second["stop_failed"] == 0
    assert "nothing" in second["message"] and "4 service" in first["message"]


def test_a_reused_pid_is_never_signalled_and_the_entry_is_closed(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000012Z")
    reused = sorted(host.identity)[1]
    host.identity[reused] = "a-different-process-created-later"
    result = launcher.down(log_dir)
    assert reused not in host.killed and len(host.killed) == 3
    assert [item["status"] for item in result["stopped"] if item["pid"] == reused] == ["pid_reused"]
    assert result["stop_failed"] == 0
    assert all(item["stopped"] for item in _state(log_dir)["services"])


def test_a_gone_leader_is_not_signalled_by_down_and_counts_as_a_failed_stop(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir, _report = launcher.up("20261127T000013Z")
    gone = sorted(host.identity)[2]
    host.alive.pop(gone)  # the leader exited on its own; its group members are unknown
    host.own.clear()  # ``down`` runs in a later process: it is not the leader's parent
    result = launcher.down(log_dir)
    assert gone not in host.killed and len(host.killed) == 3
    assert [i["status"] for i in result["stopped"] if i["pid"] == gone] == ["leader_gone"]
    # Services start in profile order, so the third PID belongs to the third service.
    assert result["stop_failed"] == 1
    assert result["leader_gone_survivors_possible"] == [list(PORTS)[2]]
    # A retry would answer the same: the entry is closed, and a second down stops nothing.
    assert all(item["stopped"] for item in _state(log_dir)["services"])
    assert launcher.down(log_dir)["stopped"] == []
    # The command line exits 2 for it (survivors are not ruled out).
    host2 = FakeHost()
    cmd = _launcher(project, host2)
    log2, _ = cmd.up("20261127T000014Z")
    host2.alive.pop(sorted(host2.identity)[0])
    host2.own.clear()
    code = launch.run(
        [
            *("--project-root", str(project), "--config", "configs/evaluation/launch.yaml"),
            *("down", "--log-dir", log2.relative_to(project).as_posix()),
        ],
        lambda _root: host2,
    )
    assert code == 2 and "leader_gone" in capsys.readouterr().out


def _write_state(log_dir: Path, **changes: Any) -> None:
    state = {
        "schema_version": "r3-test-ui-launch-state/1",
        "services": [
            {"name": "test-ui", "pid": 4242, "port": 8765, "identity": "x", "stopped": False}
        ],
    } | changes
    (log_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")


def _entry(**changes: Any) -> list[dict[str, Any]]:
    entry = {"name": "test-ui", "pid": 4242, "port": 8765, "identity": "x", "stopped": False}
    return [entry | changes]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"services": _entry(pid=0)}, "state_invalid"),
        ({"services": _entry(pid=-1)}, "state_invalid"),
        ({"services": _entry(pid=True)}, "state_invalid"),
        ({"services": _entry(pid="4242")}, "state_invalid"),
        ({"services": _entry(name="Not A Name")}, "state_invalid"),
        ({"services": _entry(stopped="no")}, "state_invalid"),
        ({"services": _entry(extra=1)}, "state_invalid"),
        ({"services": [{"name": "test-ui", "pid": 4242, "port": 8765}]}, "state_invalid"),
        ({"schema_version": "r3-test-ui-launch/1"}, "state_invalid"),
        ({"services": "none"}, "state_invalid"),
        # A service the profile does not name, or at another port, is not this run's to stop.
        ({"services": _entry(name="someone-else")}, "state_profile_mismatch"),
        ({"services": _entry(port=1234)}, "state_profile_mismatch"),
        # A probe entry of a service that declares no probe.
        ({"services": _entry(port=None)}, "state_profile_mismatch"),
        ({"services": _entry(port=0)}, "state_invalid"),
    ],
)
def test_a_malformed_or_foreign_state_file_is_refused_before_any_signal(
    project: Path, changes: dict[str, Any], code: str
) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    log_dir = project / "runs" / "test-ui-launch" / "20261127T000013Z"
    log_dir.mkdir(parents=True)
    _write_state(log_dir, **changes)
    with pytest.raises(launch.LaunchError) as refused:
        launcher.down(log_dir)
    assert refused.value.code == code and host.kill_args == [] and host.killed == []
    (log_dir / "state.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(launch.LaunchError) as unreadable:
        launcher.down(log_dir)
    assert unreadable.value.code == "state_unreadable" and host.kill_args == []


def test_one_failing_stop_does_not_skip_the_others_and_down_reports_it(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    host = FakeHost()
    common = ["--project-root", str(project), "--config", "configs/evaluation/launch.yaml"]
    assert launch.run([*common, "up"], lambda _root: host) == 0
    up = json.loads(capsys.readouterr().out)
    pids = sorted(host.alive)
    host.raise_on[pids[2]] = subprocess.TimeoutExpired("taskkill", 30)
    host.raise_on[pids[1]] = PermissionError("not ours")
    assert launch.run([*common, "down", "--log-dir", up["log_dir"]], lambda _r: host) == 2
    result = json.loads(capsys.readouterr().out)
    # The newest two fail; the oldest and the newest-but-one still get stopped.
    assert sorted(host.killed) == [pids[0], pids[3]] and result["stop_failed"] == 2
    failed = {item["pid"]: item for item in result["stopped"] if item["status"] == "failed"}
    assert failed[pids[2]]["error"] == "TimeoutExpired"
    assert failed[pids[1]]["error"] == "PermissionError"
    log_dir = project / up["log_dir"]
    assert [item["stopped"] for item in _state(log_dir)["services"]] == [True, False, False, True]
    # A retry stops only what failed.
    host.raise_on.clear()
    host.stuck_ports.clear()
    assert launch.run([*common, "down", "--log-dir", up["log_dir"]], lambda _r: host) == 0
    assert sorted(host.killed) == pids and len(host.killed) == 4


def test_a_raising_kill_during_the_up_cleanup_keeps_the_original_error(project: Path) -> None:
    host = FakeHost()
    host.crash.add("correction-edit")
    launcher = _launcher(project, host)
    host.raise_on[1002] = OSError("denied")  # the second service started
    with pytest.raises(launch.LaunchError) as refused:
        launcher.up("20261127T000014Z")
    assert refused.value.code == "service_exited"
    # The services after the failing one were still stopped (1003 crashed, 1001 is older).
    assert sorted(host.killed) == [1001, 1003]


def test_a_failing_state_write_during_the_up_cleanup_keeps_the_original_error(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = FakeHost()
    host.crash.add("correction-edit")
    launcher = _launcher(project, host)
    real_write = launch.Launcher._write_state
    calls: list[int] = []

    def flaky(log_dir: Path, state: Any) -> None:
        calls.append(1)
        if len(calls) > 3:  # the three records of ``up`` work; the cleanup's writes fail
            raise OSError("disk full")
        real_write(log_dir, state)

    monkeypatch.setattr(launch.Launcher, "_write_state", staticmethod(flaky))
    with pytest.raises(launch.LaunchError) as refused:
        launcher.up("20261127T000018Z")
    assert refused.value.code == "service_exited" and len(calls) > 3


def test_an_interrupt_while_waiting_for_health_stops_everything_started(project: Path) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)
    original = host.http_ok

    def interrupted(url: str, timeout_seconds: float) -> bool:
        if ":8070/" in url:
            raise KeyboardInterrupt
        return original(url, timeout_seconds)

    host.http_ok = interrupted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        launcher.up("20261127T000015Z")
    assert sorted(host.killed) == [1001, 1002] and host.alive == {}


def test_a_spawn_whose_record_fails_is_stopped_by_the_host(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = FakeHost()
    launcher = _launcher(project, host)

    def broken(log_dir: Path, state: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(launch.Launcher, "_write_state", staticmethod(broken))
    with pytest.raises(OSError, match="disk full"):
        launcher.up("20261127T000016Z")
    assert host.killed == [1001] and host.alive == {} and len(host.spawned) == 1


def test_the_stop_timeouts_are_taken_from_the_profile(project: Path) -> None:
    host = FakeHost()
    raw = _profile() | {
        "stop_grace_seconds": 7.5,
        "stop_command_timeout_seconds": 11.0,
        "stop_poll_seconds": 0.25,
    }
    launcher = launch.Launcher(
        launch.LaunchSettings.model_validate(raw), ProjectPaths(project), host
    )
    log_dir, _report = launcher.up("20261127T000017Z")
    launcher.down(log_dir)
    assert set(host.kill_args) == {(7.5, 11.0, 0.25)} and len(host.kill_args) == 4


# --- the command line --------------------------------------------------------------------------


def test_the_command_line_runs_up_sample_and_down_over_the_double(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    host = FakeHost()
    common = ["--project-root", str(project), "--config", "configs/evaluation/launch.yaml"]
    assert launch.run([*common, "up"], lambda _root: host) == 0
    up = json.loads(capsys.readouterr().out)
    assert [item["name"] for item in up["services"]] == list(PORTS)
    log = ["--log-dir", up["log_dir"]]
    assert launch.run([*common, "sample", *log, "--duration-seconds", "1"], lambda _r: host) == 0
    assert json.loads(capsys.readouterr().out)["samples"] == 2
    assert launch.run([*common, "down", *log], lambda _r: host) == 0
    assert json.loads(capsys.readouterr().out)["ports_still_listening"] == []
    host.stuck_ports.add(8090)
    host.alive.clear()
    assert launch.run([*common, "down", *log], lambda _r: host) == 2


def test_the_command_line_refuses_with_a_fixed_code(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    host = FakeHost()
    base = ["--project-root", str(project)]
    assert (
        launch.run([*base, "--config", "configs/evaluation/none.yaml", "up"], lambda _r: host) == 2
    )
    assert json.loads(capsys.readouterr().out) == {"error": "launch_profile_invalid"}
    common = [*base, "--config", "configs/evaluation/launch.yaml"]
    assert (
        launch.run(
            [*common, "sample", "--log-dir", "runs", "--duration-seconds", "0"], lambda _r: host
        )
        == 2
    )
    assert json.loads(capsys.readouterr().out) == {"error": "duration_invalid"}
    host.foreign_ports.add(8101)
    assert launch.run([*common, "up"], lambda _r: host) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "port_in_use"}
    assert host.spawned == []


# --- the real host operations (no model) -------------------------------------------------------


def test_the_real_host_operations_read_ports_ram_and_stop_a_child_by_pid(tmp_path: Path) -> None:
    ops = launch.RealOps(tmp_path, dict(launch.project_environment(tmp_path)))
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        assert ops.port_listening(port, 1.0)
    assert not ops.port_listening(port, 0.5)
    assert ops.free_ram_mb() > 0
    assert ops.gpu_used_mib([sys.executable, "-c", "print(7)"], 20.0) == 7
    assert ops.gpu_used_mib([sys.executable, "-c", "print('x')"], 20.0) is None
    assert ops.gpu_used_mib(["definitely-not-a-command-xyz"], 1.0) is None
    recorded: list[tuple[int, str]] = []
    pid = ops.spawn(
        ["-c", "import time; time.sleep(120)"],
        tmp_path / "o.log",
        tmp_path / "e.log",
        lambda child, identity: recorded.append((child, identity)),
        {},
    )
    assert ops.returncode(pid) is None and ops.returncode(pid + 100_000) is None
    identity = recorded[0][1]
    try:
        assert not ops.exited(pid)
        # The identity was read at spawn and is the one the live process still has.
        assert (
            recorded == [(pid, identity)] and identity and launch.process_identity(pid) == identity
        )
        # A PID with another creation time (a reused PID) is not signalled, whatever it is.
        assert ops.kill_tree(pid, "another-creation-time", 5.0, 5.0, 0.1) == "pid_reused"
        assert not ops.exited(pid)
    finally:
        assert ops.kill_tree(pid, identity, 10.0, 10.0, 0.1) == "stopped"
    deadline = time.monotonic() + 20
    while not ops.exited(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert ops.exited(pid) and launch.process_identity(pid) is None
    # Windows has no group to signal; POSIX finds the own child's group already empty.
    expected = "leader_gone" if sys.platform == "win32" else "not_running"
    assert ops.kill_tree(pid, identity, 5.0, 5.0, 0.1) == expected
    assert "ANTHROPIC_BASE_URL" not in launch.project_environment(tmp_path)
    assert launch.project_environment(tmp_path)["PYTHONNOUSERSITE"] == "1"


def test_a_reply_that_is_not_http_counts_as_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def garbage(*_args: object, **_kwargs: object) -> None:
        raise http.client.BadStatusLine("not-http")

    monkeypatch.setattr(launch.urllib.request, "urlopen", garbage)
    assert launch.RealOps(tmp_path, {}).http_ok("http://127.0.0.1:1/health", 1.0) is False


@pytest.mark.parametrize("pid", [0, -1, -4242])
def test_the_real_host_refuses_a_non_positive_pid_before_any_signal(
    tmp_path: Path, pid: int
) -> None:
    ops = launch.RealOps(tmp_path, {})
    with pytest.raises(launch.LaunchError) as refused:
        ops.kill_tree(pid, "x", 1.0, 1.0, 0.1)
    assert refused.value.code == "pid_invalid"


def test_the_real_host_stops_a_child_it_could_not_record(tmp_path: Path) -> None:
    ops = launch.RealOps(tmp_path, dict(launch.project_environment(tmp_path)))
    seen: list[int] = []

    def failing(pid: int, identity: str) -> None:
        seen.append(pid)
        raise OSError("state write failed")

    with pytest.raises(OSError, match="state write failed"):
        ops.spawn(
            ["-c", "import time; time.sleep(120)"],
            tmp_path / "o.log",
            tmp_path / "e.log",
            failing,
            {},
        )
    deadline = time.monotonic() + 20
    while not ops.exited(seen[0]) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert ops.exited(seen[0])


@pytest.mark.skipif(
    sys.platform == "win32", reason="process groups of a dead leader are POSIX only"
)
def test_the_group_of_an_own_child_is_stopped_after_its_leader_exited(tmp_path: Path) -> None:
    """The ``up`` cleanup case: this process holds the leader's ``Popen``, so the group is ours."""

    import os

    ops = launch.RealOps(tmp_path, dict(launch.project_environment(tmp_path)))
    marker = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys; "
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
        f"open({str(marker)!r}, 'w').write(str(c.pid))"
    )
    recorded: list[tuple[int, str]] = []
    pid = ops.spawn(
        ["-c", script],
        tmp_path / "o.log",
        tmp_path / "e.log",
        lambda a, b: recorded.append((a, b)),
        {},
    )
    deadline = time.monotonic() + 20
    while (not ops.exited(pid) or not marker.exists()) and time.monotonic() < deadline:
        time.sleep(0.1)
    grandchild = int(marker.read_text(encoding="ascii"))
    try:
        assert ops.exited(pid) and launch.process_identity(grandchild) is not None
        assert ops.kill_tree(pid, recorded[0][1], 10.0, 10.0, 0.1) == "stopped"
        deadline = time.monotonic() + 20
        while launch.process_identity(grandchild) is not None and time.monotonic() < deadline:
            time.sleep(0.1)
        assert launch.process_identity(grandchild) is None
    finally:
        with contextlib.suppress(OSError):
            os.kill(grandchild, 9)


def test_a_later_down_signals_nothing_when_the_leader_is_gone(tmp_path: Path) -> None:
    """``down`` runs in another process: a fresh host holds no ``Popen``, so a missing leader is
    ``leader_gone`` and its group (on POSIX, a surviving grandchild) is not signalled."""

    starter = launch.RealOps(tmp_path, dict(launch.project_environment(tmp_path)))
    marker = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys; "
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
        f"open({str(marker)!r}, 'w').write(str(c.pid))"
    )
    recorded: list[tuple[int, str]] = []
    pid = starter.spawn(
        ["-c", script],
        tmp_path / "o.log",
        tmp_path / "e.log",
        lambda a, b: recorded.append((a, b)),
        {},
    )
    deadline = time.monotonic() + 20
    while (not starter.exited(pid) or not marker.exists()) and time.monotonic() < deadline:
        time.sleep(0.1)
    grandchild = int(marker.read_text(encoding="ascii"))
    try:
        assert starter.exited(pid) and launch.process_identity(grandchild) is not None
        later = launch.RealOps(tmp_path, {})  # the process that runs ``down``
        assert later.kill_tree(pid, recorded[0][1], 10.0, 10.0, 0.1) == "leader_gone"
        time.sleep(0.5)
        assert launch.process_identity(grandchild) is not None  # still running: never signalled
    finally:
        # Only the grandchild this test's own script started.
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(grandchild), "/F"], capture_output=True)
        else:
            import os

            with contextlib.suppress(OSError):
                os.kill(grandchild, 9)


# --- WEBUI1: service environment and ready probe (decision 1087) -------------------------

PROBE_SCRIPT = ROOT / "scripts" / "r3_e2e" / "concept_pool_ready.py"


def _probed(timeout_seconds: float = 60.0, **service: Any) -> dict[str, Any]:
    """The example with a ready probe on the second service."""

    raw = copy.deepcopy(_profile())
    raw["services"][1]["ready_probe"] = {
        "command": ["@path:scripts/r3_e2e/concept_pool_ready.py", "--text", "x"],
        "timeout_seconds": timeout_seconds,
    }
    raw["services"][1].update(service)
    return raw


def _probe_launcher(project: Path, host: FakeHost, raw: dict[str, Any]) -> Any:
    return launch.Launcher(launch.LaunchSettings.model_validate(raw), ProjectPaths(project), host)


def test_the_tracked_example_adds_no_variable_and_no_probe() -> None:
    parsed = launch.LaunchSettings.model_validate(_profile())
    assert [(s.environment, s.ready_probe) for s in parsed.services] == [({}, None)] * 4


@pytest.mark.parametrize(
    "environment",
    [
        {"PYTHONHASHSEED": "0"},
        {"CUDA_VISIBLE_DEVICES": "0,1", "CUDA_DEVICE_ORDER": "PCI_BUS_ID"},
        {"CUDA_VISIBLE_DEVICES": ""},
        {"OMP_NUM_THREADS": "4", "MKL_NUM_THREADS": "4"},
    ],
)
def test_each_service_gets_exactly_its_allowed_variables(
    project: Path, environment: dict[str, str]
) -> None:
    raw = copy.deepcopy(_profile())
    raw["services"][0]["environment"] = environment
    host = FakeHost()
    _probe_launcher(project, host, raw).up("20261127T000100Z")
    assert host.environments["flux-editor"] == environment
    assert host.environments["correction-gen"] == {}


@pytest.mark.parametrize(
    "name",
    [
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "HF_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "PATH",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "TEMP",
        "HOME",
        "HTTP_PROXY",
        "pythonhashseed",
        "PYTHONHASHSEED ",
        "",
    ],
)
def test_an_unlisted_or_secret_looking_variable_is_refused(name: str) -> None:
    raw = copy.deepcopy(_profile())
    raw["services"][0]["environment"] = {name: "0"}
    with pytest.raises(ValueError, match="not allowed"):
        launch.LaunchSettings.model_validate(raw)


@pytest.mark.parametrize(
    "value", ["a b", "0\n", "0\x00", "../x", "C:/x", "http://h", '"0"', "$HOME", "x" * 513]
)
def test_a_value_that_is_not_a_plain_token_is_refused(value: str) -> None:
    raw = copy.deepcopy(_profile())
    raw["services"][0]["environment"] = {"PYTHONHASHSEED": value}
    with pytest.raises(ValueError, match="plain token"):
        launch.LaunchSettings.model_validate(raw)


@given(name=st.text(max_size=30), value=st.text(max_size=30))
def test_an_accepted_variable_is_always_a_listed_name_with_a_plain_value(
    name: str, value: str
) -> None:
    raw = copy.deepcopy(_profile())
    raw["services"][0]["environment"] = {name: value}
    try:
        launch.LaunchSettings.model_validate(raw)
    except ValueError:
        return
    assert name in launch._ENVIRONMENT_NAMES
    assert all(char.isascii() and (char.isalnum() or char in "_,-") for char in value)


def test_the_real_host_adds_the_variables_to_its_child(tmp_path: Path) -> None:
    base = dict(launch.project_environment(tmp_path)) | {"cuda_visible_devices": "9"}
    ops = launch.RealOps(tmp_path, base)
    script = (
        "import os, sys; "
        "print(os.environ.get('CUDA_VISIBLE_DEVICES'), os.environ.get('PYTHONHASHSEED'), "
        "os.environ.get('PYTHONNOUSERSITE')); sys.exit(3)"
    )
    pid = ops.spawn(
        ["-c", script],
        tmp_path / "o.log",
        tmp_path / "e.log",
        lambda _pid, _identity: None,
        {"CUDA_VISIBLE_DEVICES": "0", "PYTHONHASHSEED": "7"},
    )
    deadline = time.monotonic() + 30
    while ops.returncode(pid) is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ops.returncode(pid) == 3
    assert (tmp_path / "o.log").read_text("utf-8").split() == ["0", "7", "1"]


def test_the_probe_runs_after_its_service_and_before_the_next(project: Path) -> None:
    host = FakeHost()
    host.probes["correction-gen.probe"] = (7.0, 0)
    launcher = _probe_launcher(project, host, _probed(environment={"PYTHONHASHSEED": "0"}))
    log_dir, report = launcher.up("20261127T000101Z")
    assert [name for name, _ in host.spawned] == [
        "flux-editor",
        "correction-gen",
        "correction-gen.probe",
        "correction-edit",
        "test-ui",
    ]
    assert dict(host.spawned)["correction-gen.probe"] == [
        "scripts/r3_e2e/concept_pool_ready.py",
        "--text",
        "x",
    ]
    assert host.environments["correction-gen.probe"] == {"PYTHONHASHSEED": "0"}
    # 7 s of work seen at the next 2 s poll tick.
    assert [item.get("ready_probe_seconds") for item in report] == [None, 8.0, None, None]
    entries = _state(log_dir)["services"]
    assert [(e["name"], e["port"], e["stopped"]) for e in entries] == [
        ("flux-editor", 8101, False),
        ("correction-gen", 8070, False),
        ("correction-gen", None, True),
        ("correction-edit", 8071, False),
        ("test-ui", 8765, False),
    ]
    result = launcher.down(log_dir)
    # The finished probe is not signalled and is not a lost leader.
    assert len(result["stopped"]) == 4 and result["stop_failed"] == 0
    assert host.alive == {} and len(host.killed) == 4


@pytest.mark.parametrize(
    ("probe", "code", "probe_killed"),
    [
        ((1.0, 2), "ready_probe_failed", False),
        ((1.0, 3), "ready_probe_failed", False),
        ((1.0, -9), "ready_probe_failed", False),
        (None, "ready_probe_timeout", True),
    ],
)
def test_a_probe_that_fails_or_hangs_stops_everything_started(
    project: Path, probe: tuple[float, int] | None, code: str, probe_killed: bool
) -> None:
    host = FakeHost()
    host.probes["correction-gen.probe"] = probe
    launcher = _probe_launcher(project, host, _probed(timeout_seconds=25.0))
    with pytest.raises(launch.LaunchError) as refused:
        launcher.up("20261127T000102Z")
    assert refused.value.code == code and host.alive == {}
    assert [name for name, _ in host.spawned][-1] == "correction-gen.probe"
    probe_pid = 1003
    assert (probe_pid in host.killed) is probe_killed
    assert {1001, 1002} <= set(host.killed)
    if probe_killed:
        # The bound is the profile's: the probe started at t=4 and was stopped 25 s later.
        assert host.t == pytest.approx(29.0)


def test_a_service_that_exits_during_its_probe_stops_the_probe_too(project: Path) -> None:
    host = FakeHost()
    host.probes["correction-gen.probe"] = None
    original = host.returncode

    def crash_later(pid: int) -> int | None:
        if "correction-gen.probe" in dict(host.spawned):
            host.crash.add("correction-gen")
        return original(pid)

    host.returncode = crash_later  # type: ignore[method-assign]
    with pytest.raises(launch.LaunchError) as refused:
        _probe_launcher(project, host, _probed()).up("20261127T000103Z")
    assert refused.value.code == "service_exited"
    assert 1003 in host.killed and host.alive == {}


def test_an_interrupt_during_the_probe_stops_the_probe_and_the_services(project: Path) -> None:
    host = FakeHost()
    host.probes["correction-gen.probe"] = None

    def interrupted(_pid: int) -> int | None:
        raise KeyboardInterrupt

    host.returncode = interrupted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        _probe_launcher(project, host, _probed()).up("20261127T000104Z")
    assert sorted(host.killed) == [1001, 1002, 1003] and host.alive == {}


def test_a_probe_left_open_in_the_state_file_is_reported_under_its_own_name(
    project: Path,
) -> None:
    host = FakeHost()
    host.probes["correction-gen.probe"] = (1.0, 0)
    launcher = _probe_launcher(project, host, _probed())
    log_dir, _ = launcher.up("20261127T000106Z")
    state = _state(log_dir)
    state["services"][2]["stopped"] = False  # a launcher that died before it closed the probe
    (log_dir / launch.STATE_FILE).write_text(json.dumps(state), encoding="utf-8")
    result = launcher.down(log_dir)
    assert [item["name"] for item in result["stopped"]] == [
        "test-ui",
        "correction-edit",
        "correction-gen.probe",
        "correction-gen",
        "flux-editor",
    ]


def test_a_missing_probe_script_refuses_before_anything_starts(project: Path) -> None:
    raw = _probed()
    raw["services"][1]["ready_probe"]["command"] = ["@path:scripts/r3_e2e/absent.py"]
    host = FakeHost()
    with pytest.raises(launch.LaunchError) as refused:
        _probe_launcher(project, host, raw).up("20261127T000105Z")
    assert refused.value.code == "command_path_refused" and host.spawned == []


# --- the concept-pool probe script -----------------------------------------------------


def _load_probe() -> ModuleType:
    name = "concept_pool_ready_under_test"
    spec = importlib.util.spec_from_file_location(name, PROBE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


probe_script = _load_probe()


class FakePool:
    """A labelled double of the pool client: one scripted answer or client error per request."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.requests: list[Any] = []

    def __call__(self) -> FakePool:
        return self

    async def pool(self, request: Any) -> Any:
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if answer.startswith("error:"):
            raise probe_script.ConceptPoolClientError(answer.removeprefix("error:"))
        if answer == "ok":
            return SimpleNamespace(status="ok", failure=None)
        return SimpleNamespace(status="failed", failure=answer)


def _wait(pool: FakePool, wait_seconds: float = 60.0, poll_seconds: float = 5.0) -> Any:
    clock = [0.0]
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    async def go() -> Any:
        return await probe_script.wait_ready(
            pool,
            "request",
            wait_seconds=wait_seconds,
            poll_seconds=poll_seconds,
            clock=lambda: clock[0],
            sleep=sleep,
        )

    try:
        return asyncio.run(go()), sleeps
    except probe_script.ProbeError as error:
        return error.code, sleeps


def test_the_probe_waits_on_the_three_slow_answers_until_the_pool_is_ok() -> None:
    pool = FakePool("catalogue_unusable", "retrieval_timeout", "error:knowledge_timeout", "ok")
    result, sleeps = _wait(pool)
    assert result == (15.0, 4) and sleeps == [5.0, 5.0, 5.0]
    assert pool.requests == ["request"] * 4


@pytest.mark.parametrize(
    "answer",
    [
        "internal_error",
        "text_unusable",
        "embedder_failed",
        "retrieval_busy",
        "error:knowledge_transport_failed",
        "error:response_invalid",
        "error:unauthorized",
    ],
)
def test_the_probe_stops_at_once_on_any_other_answer(answer: str) -> None:
    pool = FakePool(answer, "ok")
    result, sleeps = _wait(pool)
    assert result == "concept_pool_" + answer.removeprefix("error:")
    assert sleeps == [] and len(pool.requests) == 1


@pytest.mark.parametrize(
    ("wait_seconds", "poll_seconds", "sleeps"),
    [(12.0, 5.0, [5.0, 5.0, 2.0]), (3.0, 1.0, [1.0, 1.0, 1.0])],
)
def test_the_probe_bounds_its_wait_by_the_given_values(
    wait_seconds: float, poll_seconds: float, sleeps: list[float]
) -> None:
    result, slept = _wait(FakePool("catalogue_unusable"), wait_seconds, poll_seconds)
    assert result == "probe_timeout" and slept == sleeps


_PROBE_ARGS = [
    *("--project-root", "."),
    *("--config", "configs/evaluation/x.yaml"),
    *("--text", "private probe words"),
    *("--wait-seconds", "30"),
    *("--poll-seconds", "1"),
]


def test_the_probe_command_line_reports_codes_and_never_the_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    pool = FakePool("ok")
    assert probe_script.run(_PROBE_ARGS, lambda _root, _config: pool) == 0
    assert json.loads(capsys.readouterr().out)["ready"] is True
    (request,) = pool.requests
    assert request.text == "private probe words" and request.job_id.startswith("warmup-")
    assert probe_script.run(_PROBE_ARGS, lambda _r, _c: FakePool("internal_error")) == 2
    printed = capsys.readouterr().out
    assert json.loads(printed) == {"error": "concept_pool_internal_error"}
    assert "private" not in printed
    long_text = [*_PROBE_ARGS[:5], "x" * 100_000, *_PROBE_ARGS[6:]]
    assert probe_script.run(long_text, lambda _r, _c: pool) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "probe_text_invalid"}


@pytest.mark.parametrize("flag", ["--config", "--text", "--wait-seconds", "--poll-seconds"])
def test_every_probe_value_is_required(flag: str) -> None:
    at = _PROBE_ARGS.index(flag)
    with pytest.raises(SystemExit):
        probe_script.run(_PROBE_ARGS[:at] + _PROBE_ARGS[at + 2 :])


@pytest.mark.parametrize("flag", ["--wait-seconds", "--poll-seconds"])
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "soon"])
def test_a_probe_time_that_is_not_positive_and_finite_is_refused(flag: str, value: str) -> None:
    at = _PROBE_ARGS.index(flag)
    with pytest.raises(SystemExit):
        probe_script.run([*_PROBE_ARGS[: at + 1], value, *_PROBE_ARGS[at + 2 :]])


@pytest.mark.parametrize(
    "config",
    ["configs/evaluation/absent.yaml", "configs/evaluation/r3-gen-8gb-correction.example.yaml"],
)
def test_a_profile_without_a_usable_pool_client_is_refused(config: str) -> None:
    with pytest.raises(probe_script.ProbeError) as refused:
        probe_script.client_factory(ROOT, Path(config))
    assert refused.value.code == "runtime_profile_invalid"
