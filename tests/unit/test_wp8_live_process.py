"""WP8 live production adapters: owned-child teardown, launcher, operator runner, facts.

CPU only. No process is spawned: the platform owner (Windows Job or Linux guardian), the
spawned process, the service-info reader and the inventory probe are labelled doubles,
and the project interpreter is a test-owned ``.venv`` layout that is never executed.
The profiles are real copies of ``configs/`` in a project-local test root.
"""

from __future__ import annotations

import dataclasses
import io
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from test_wp8_evaluation import (  # noqa: F401  (wp8_root fixture import)
    QWEN_ROUTE,
    ROUTE_PROFILES,
    SDXL,
    prepare,
    wp8_root,
    write_settings,
)
from test_wp8_live_runtime import FakeClock, example_resources

import image_correction
from image_correction import images_edit_qualification, wp8_live_process
from image_correction.config import load_runtime_settings
from image_correction.paths import ProjectPathError
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.wp8_contracts import ServeCommand
from image_correction.wp8_evaluation import WP8EvaluationError, owned_listener
from image_correction.wp8_live import load_live_inputs
from image_correction.wp8_live_io import (
    OPERATOR_COMMAND_UNRESOLVED,
    OWNED_CLEANUP_UNVERIFIED,
    OWNED_SERVICE_LAUNCH_FAILED,
    OWNED_SERVICE_UNVERIFIED,
    InfrastructureStopError,
    WP8LiveError,
)
from image_correction.wp8_live_process import (
    InventoryProbe,
    OwnedProjectChild,
    ProfileCache,
    ProjectOperatorRunner,
    ProjectPortProbe,
    ProjectServiceLauncher,
    _LogNames,
    open_store_reader,
    production_context,
    production_route_facts,
    retained_owner_count,
    service_environment,
    spawn_owned_python,
)
from image_correction.wp8_live_runtime import ServiceSpec

WORKTREE = Path(__file__).resolve().parents[2]
EDITOR_URL = "http://127.0.0.1:8100"
CORRECTION_URL = "http://127.0.0.1:8070"
PACKET = "runs/r/packet.json"


def test_suite_imports_this_worktree_source() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(WORKTREE / "src")


def fake_venv(root: Path) -> Path:
    """A test-owned interpreter layout (never executed) and the checkout's ``src``."""

    windows = wp8_live_process.sys.platform == "win32"
    scripts = root / ".venv" / ("Scripts" if windows else "bin")
    scripts.mkdir(parents=True)
    executable = scripts / ("python.exe" if windows else "python")
    executable.write_bytes(b"")
    (root / ".venv" / "pyvenv.cfg").write_text(
        "home = test-owned\ninclude-system-site-packages = false\n", encoding="utf-8"
    )
    (root / "src").mkdir(exist_ok=True)
    return executable.resolve()


class Process:
    """Labelled test double of a spawned process (Linux guardian or Windows leader)."""

    def __init__(self, *, verified: bool = True, stdout: bytes | None = None) -> None:
        self.cleanup_verified = verified
        self.stdout = None if stdout is None else io.BytesIO(stdout)
        self.exit_code: int | None = None
        self.calls: list[str] = []

    def poll(self) -> int | None:
        return self.exit_code

    def process_ids(self) -> tuple[int, ...]:
        return (4242,)

    def stop(self, timeout: float) -> None:
        self.calls.append(f"stop:{timeout}")

    def wait(self, timeout: float) -> int:
        self.calls.append("wait")
        return 0

    def close(self) -> None:
        self.calls.append("close")


class Job:
    """Labelled test double of the Windows Job owner; its member list drains in order."""

    def __init__(self, members: list[tuple[int, ...]]) -> None:
        self.members = members
        self.calls: list[str] = []

    def terminate(self) -> None:
        self.calls.append("terminate")

    def process_ids(self) -> tuple[int, ...]:
        return self.members.pop(0) if len(self.members) > 1 else self.members[0]

    def close(self) -> None:
        self.calls.append("close")


def child(process: Process, job: Job | None, fake: FakeClock) -> OwnedProjectChild:
    return OwnedProjectChild(
        process,
        job,  # type: ignore[arg-type]
        io.BytesIO(),
        poll_seconds=1.0,
        monotonic=fake.clock.monotonic,
        sleep=fake.sleep,
    )


def test_owned_child_reports_stopped_only_after_a_proven_teardown() -> None:
    fake = FakeClock()
    linux = child(Process(), None, fake)
    assert linux.stop(10.0) and linux.stop(10.0)
    retained = retained_owner_count()
    unproven = child(Process(verified=False), None, fake)
    assert not unproven.stop(10.0) and not unproven.stop(10.0)
    assert retained_owner_count() == retained + 1

    job = Job([(1, 2), (2,), ()])
    process = Process()
    windows = child(process, job, fake)
    assert windows.process_ids() == (1, 2)
    assert windows.stop(10.0)
    assert job.calls == ["terminate", "close"] and process.calls == ["wait", "close"]
    assert fake.sleeps == [1.0]

    class SlowLeader(Process):
        def wait(self, timeout: float) -> int:
            self.calls.append("wait")
            if self.calls.count("wait") == 1:
                raise subprocess.TimeoutExpired("leader", timeout)
            return 0

    second = Job([()])
    assert child(SlowLeader(), second, FakeClock()).stop(10.0)
    assert second.calls == ["terminate", "terminate", "close"]

    lingering = Job([(7,)])
    stuck = child(Process(), lingering, FakeClock())
    assert not stuck.stop(3.0) and "close" not in lingering.calls
    assert retained_owner_count() == retained + 2

    class Raising(Process):
        def stop(self, timeout: float) -> None:
            raise OSError("test-owned guardian failure")

    assert not child(Raising(), None, fake).stop(1.0)
    assert retained_owner_count() == retained + 3


def test_unsupported_platform_launch_refuses_and_closes_its_log(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_path = wp8_root / "launch.log"

    def launch() -> OwnedProjectChild:
        return spawn_owned_python(
            wp8_root,
            ["python"],
            env={},
            log_path=log_path,
            capture_stdout=False,
            startup_timeout_seconds=1.0,
            teardown_timeout_seconds=1.0,
            lease_custody=False,
            poll_seconds=0.1,
        )

    with monkeypatch.context() as patched:
        patched.setattr(wp8_live_process.sys, "platform", "test-unsupported")
        with pytest.raises(InfrastructureStopError) as refused:
            launch()
    assert refused.value.reason_code == OWNED_SERVICE_LAUNCH_FAILED
    log_path.unlink()  # closed: Windows refuses to delete an open file
    log_path.write_bytes(b"x")
    with pytest.raises(FileExistsError):
        launch()


def test_log_names_are_create_only_numbered_and_bounded(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = _LogNames(wp8_root / "logs")
    first = names.next("plan--correction-serve")
    second = names.next("plan--correction-serve")
    assert (first.name, second.name) == (
        "0001-plan--correction-serve.log",
        "0002-plan--correction-serve.log",
    )
    monkeypatch.setattr(wp8_live_process, "_LOG_LIMIT", 2)
    with pytest.raises(InfrastructureStopError) as bounded:
        names.next("x")
    assert bounded.value.reason_code == OWNED_SERVICE_LAUNCH_FAILED


def spec(command: ServeCommand, service_id: str | None, profile: str) -> ServiceSpec:
    url = EDITOR_URL if command is ServeCommand.EDITOR else CORRECTION_URL
    return ServiceSpec(command, service_id, profile, url, f"test--{command.value}")


def launcher(root: Path) -> ProjectServiceLauncher:
    return ProjectServiceLauncher(
        root, root / ".tmp/logs", example_resources(), FakeClock().clock, ProfileCache(root)
    )


def test_service_launcher_builds_allowlisted_argv_from_the_route_profile(
    wp8_root: Path,  # noqa: F811
) -> None:
    executable = fake_venv(wp8_root)
    profile = ROUTE_PROFILES[SDXL]
    owned = launcher(wp8_root)
    editor = owned.argv(spec(ServeCommand.EDITOR, "sdxl-editor", profile))
    assert editor[0] == str(executable)
    assert editor[1:4] == ["-m", "image_correction", "editor-serve"]
    assert editor[-2:] == ["--service-id", "sdxl-editor"]
    assert str((wp8_root / profile).resolve()) in editor
    correction = owned.argv(spec(ServeCommand.CORRECTION, None, profile))
    assert correction[3] == "correction-serve" and "--service-id" not in correction
    with pytest.raises(InfrastructureStopError) as unnamed:
        owned.argv(spec(ServeCommand.EDITOR, None, profile))
    assert unnamed.value.reason_code == OWNED_SERVICE_LAUNCH_FAILED
    (wp8_root / "runs").mkdir()
    (wp8_root / "runs/p.yaml").write_bytes((wp8_root / profile).read_bytes())
    with pytest.raises(ProjectPathError):
        owned.argv(spec(ServeCommand.CORRECTION, None, "runs/p.yaml"))
    with pytest.raises(InfrastructureStopError) as missing:
        owned.launch(spec(ServeCommand.CORRECTION, None, "configs/evaluation/absent.yaml"))
    assert missing.value.reason_code == OWNED_SERVICE_LAUNCH_FAILED


def test_service_environment_is_credential_free_offline_and_project_local(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executable = fake_venv(wp8_root)
    monkeypatch.setenv("OPENAI_API_KEY", "test-dummy-not-a-credential")
    monkeypatch.setenv("HF_TOKEN", "test-dummy-not-a-credential")
    monkeypatch.setenv("PYTHONPATH", "elsewhere")
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    environment = service_environment(wp8_root, resolved, label="unit")
    assert "OPENAI_API_KEY" not in environment and "HF_TOKEN" not in environment
    # The child imports this process's package root (``process_origin``).
    assert environment["PYTHONPATH"] == str(package_root())
    assert environment[PARENT_PACKAGE_ROOT] == str(package_root())
    assert environment["HF_HUB_OFFLINE"] == "1" and environment["PYTHONNOUSERSITE"] == "1"
    assert environment["PATH"].split(wp8_live_process.os.pathsep)[0] == str(executable.parent)
    root = wp8_root.resolve()
    for name in ("TEMP", "TMP", "TMPDIR", "HF_HOME", "TORCH_HOME", "HOME", "USERPROFILE"):
        path = Path(environment[name])
        assert path.is_relative_to(root) and path.is_dir() and "wp8-unit" in path.parts


def test_operator_runner_captures_one_bounded_result_and_stops_its_tree(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_venv(wp8_root)
    (wp8_root / "runs/r").mkdir(parents=True)
    packet = wp8_root / PACKET
    packet.write_bytes(b"{}")
    profile = ROUTE_PROFILES[SDXL]
    fake = FakeClock()
    resources = example_resources().model_copy(update={"max_operator_output_bytes": 256})
    runner = ProjectOperatorRunner(wp8_root, wp8_root / ".tmp/logs", resources, fake.clock)
    argv = runner.argv("fork", profile_path=profile, input_path=PACKET)
    assert argv[3] == "correction-review-fork"
    assert argv[-3:] == ["--fork-packet", str(packet.resolve()), "--confirm-reviewed-fork"]
    register = runner.argv("register", profile_path=profile, input_path=PACKET)
    assert register[3] == "correction-review-register"
    assert register[-3] == "--review-decision" and register[-1] == "--confirm-reviewed-plan"
    with pytest.raises(InfrastructureStopError) as outside:
        runner.run("fork", profile_path=profile, input_path="configs/dev.yaml", timeout_seconds=5)
    assert outside.value.reason_code == OPERATOR_COMMAND_UNRESOLVED

    spawned: list[dict[str, Any]] = []

    def spawn(script: Process) -> Any:
        def fake_spawn(root: Path, argv: list[str], **kwargs: Any) -> OwnedProjectChild:
            spawned.append({"argv": argv, **kwargs})
            return child(script, None, fake)

        return fake_spawn

    def run(kind: Any, timeout: float = 5.0) -> Any:
        return runner.run(kind, profile_path=profile, input_path=PACKET, timeout_seconds=timeout)

    done = Process(stdout=b'{"status":"imported"}\n')
    done.exit_code = 0
    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", spawn(done))
    result = run("fork")
    assert (result.exit_code, result.stdout) == (0, b'{"status":"imported"}\n')
    assert spawned[-1]["capture_stdout"] is True and spawned[-1]["lease_custody"] is False
    assert spawned[-1]["argv"] == argv
    assert Path(spawned[-1]["log_path"]).is_relative_to(wp8_root / ".tmp/logs")
    assert done.calls and done.calls[-1].startswith("stop:")

    flood = Process(stdout=b"x" * (resources.max_operator_output_bytes + 100))
    flood.exit_code = 0
    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", spawn(flood))
    assert len(run("fork").stdout) == resources.max_operator_output_bytes + 1

    hung = Process(stdout=b"")
    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", spawn(hung))
    with pytest.raises(InfrastructureStopError) as late:
        run("register", 3.0)
    assert late.value.reason_code == OPERATOR_COMMAND_UNRESOLVED
    assert hung.calls[-1].startswith("stop:")

    leaked = Process(stdout=b"", verified=False)
    leaked.exit_code = 0
    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", spawn(leaked))
    with pytest.raises(InfrastructureStopError) as unverified:
        run("register")
    assert unverified.value.reason_code == OWNED_CLEANUP_UNVERIFIED

    piped = Process()
    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", spawn(piped))
    with pytest.raises(InfrastructureStopError) as no_pipe:
        run("fork")
    assert no_pipe.value.reason_code == OPERATOR_COMMAND_UNRESOLVED
    assert piped.calls and piped.calls[-1].startswith("stop:")


@pytest.mark.parametrize("fault", ["pipe", "construct", "start", "poll", "clock", "sleep"])
@pytest.mark.parametrize("stop_mode", ["verified", "unverified", "raise", "interrupt"])
def test_operator_runner_cleans_up_every_post_spawn_failure(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    stop_mode: str,
) -> None:
    """Labelled child/reader doubles; no child process or reader thread starts."""

    fake_venv(wp8_root)
    (wp8_root / "runs/r").mkdir(parents=True)
    (wp8_root / PACKET).write_bytes(b"{}")
    resources = example_resources().model_copy(update={"service_stop_timeout_seconds": 17.0})
    fake = FakeClock()
    original = KeyboardInterrupt("polling interrupted") if fault == "sleep" else RuntimeError(fault)
    cleanup = (
        KeyboardInterrupt("stop interrupted")
        if stop_mode == "interrupt"
        else RuntimeError("stop failed")
    )
    calls: list[tuple[str, float | None]] = []
    process = Process(stdout=b"", verified=stop_mode != "unverified")
    owner = child(process, None, fake)

    class SpyChild:
        """Labelled owner wrapper; false stop delegates to real retention logic."""

        @property
        def stdout(self) -> Any:
            if fault == "pipe":
                raise original
            return owner.stdout

        def poll(self) -> int | None:
            if fault == "poll":
                raise original
            return None

        def stop(self, timeout_seconds: float) -> bool:
            calls.append(("stop", timeout_seconds))
            if stop_mode in {"raise", "interrupt"}:
                raise cleanup
            return owner.stop(timeout_seconds)

    class Reader:
        """Labelled thread double records startup and bounded join attempts."""

        def __init__(self, stream: Any, limit: int) -> None:
            assert stream is owner.stdout and limit == resources.max_operator_output_bytes
            if fault == "construct":
                raise original

        def start(self) -> None:
            calls.append(("start", None))
            if fault == "start":
                raise original

        def join(self, timeout: float) -> None:
            calls.append(("join", timeout))

    def sleep(seconds: float) -> None:
        assert seconds == resources.release_poll_interval_seconds
        raise original

    def monotonic() -> float:
        if fault == "clock":
            raise original
        return float(fake.clock.monotonic())

    clock = dataclasses.replace(fake.clock, monotonic=monotonic, sleep=sleep)
    spy = SpyChild()
    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", lambda *args, **kwargs: spy)
    monkeypatch.setattr(wp8_live_process, "_BoundedReader", Reader)
    retained = retained_owner_count()
    runner = ProjectOperatorRunner(wp8_root, wp8_root / ".tmp/logs", resources, clock)
    with pytest.raises(BaseException) as raised:
        runner.run(
            "fork", profile_path=ROUTE_PROFILES[SDXL], input_path=PACKET, timeout_seconds=50.0
        )
    started = fault in {"poll", "clock", "sleep"}
    expected: list[tuple[str, float | None]] = (
        [] if fault in {"pipe", "construct"} else [("start", None)]
    )
    expected.append(("stop", 17.0))
    if started:
        expected.append(("join", 17.0))
    assert calls == expected
    if stop_mode == "verified":
        assert raised.value is original
        assert retained_owner_count() == retained
    else:
        assert isinstance(raised.value, InfrastructureStopError)
        assert raised.value.reason_code == OWNED_CLEANUP_UNVERIFIED
        assert retained_owner_count() == retained + 1
        if stop_mode in {"raise", "interrupt"}:
            assert raised.value.__cause__ is cleanup


@pytest.mark.parametrize("stop_mode", ["verified", "unverified"])
def test_operator_runner_join_failure_respects_cleanup_precedence(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    stop_mode: str,
) -> None:
    """A labelled reader join failure cannot hide an unverified owned tree."""

    fake_venv(wp8_root)
    (wp8_root / "runs/r").mkdir(parents=True)
    (wp8_root / PACKET).write_bytes(b"{}")
    fake = FakeClock()
    process = Process(stdout=b"", verified=stop_mode == "verified")
    process.exit_code = 0
    owner = child(process, None, fake)
    failure = RuntimeError("join failed")

    def join(reader: Any, timeout: float) -> None:
        raise failure

    monkeypatch.setattr(wp8_live_process, "spawn_owned_python", lambda *args, **kwargs: owner)
    monkeypatch.setattr(wp8_live_process._BoundedReader, "start", lambda self: None)
    monkeypatch.setattr(wp8_live_process._BoundedReader, "join", join)
    runner = ProjectOperatorRunner(
        wp8_root, wp8_root / ".tmp/logs", example_resources(), fake.clock
    )
    with pytest.raises(InfrastructureStopError) as raised:
        runner.run(
            "fork", profile_path=ROUTE_PROFILES[SDXL], input_path=PACKET, timeout_seconds=50.0
        )
    assert process.calls and process.calls[-1].startswith("stop:")
    assert raised.value.reason_code == (
        OPERATOR_COMMAND_UNRESOLVED if stop_mode == "verified" else OWNED_CLEANUP_UNVERIFIED
    )
    assert raised.value.__cause__ is failure


class Owned:
    """Labelled test double of a started owned child."""

    def __init__(self, *, exit_code: int | None = None, ids: tuple[int, ...] = (4242,)) -> None:
        self.exit_code = exit_code
        self.ids = ids

    def poll(self) -> int | None:
        return self.exit_code

    def process_ids(self) -> tuple[int, ...]:
        return self.ids

    def stop(self, timeout_seconds: float) -> bool:
        return True


def test_ownership_check_binds_the_listener_to_the_owned_tree(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = ROUTE_PROFILES[SDXL]
    owned = launcher(wp8_root)
    owned.verify_owned(spec(ServeCommand.CORRECTION, None, profile), Owned())
    for dead in (Owned(exit_code=1), Owned(ids=())):
        with pytest.raises(InfrastructureStopError) as stopped:
            owned.verify_owned(spec(ServeCommand.CORRECTION, None, profile), dead)
        assert stopped.value.reason_code == OWNED_SERVICE_UNVERIFIED
    seen: list[tuple[str, float]] = []
    answer: dict[str, Any] = {"server_pid": None}

    def info(base_url: str, timeout: float) -> dict[str, Any]:
        seen.append((base_url, timeout))
        return answer

    monkeypatch.setattr(images_edit_qualification, "fetch_service_info", info)
    editor = spec(ServeCommand.EDITOR, "sdxl-editor", profile)
    # The SDXL listener names no serving PID; the free port and the owned tree carry it.
    owned.verify_owned(editor, Owned())
    answer["server_pid"] = 4242
    owned.verify_owned(editor, Owned())
    listener = owned_listener(load_runtime_settings(profile, wp8_root), "sdxl-editor")
    assert {item[0] for item in seen} == {listener.base_url.rstrip("/")}
    assert seen[0][0].startswith(EDITOR_URL)
    answer["server_pid"] = 99
    with pytest.raises(InfrastructureStopError) as other:
        owned.verify_owned(editor, Owned())
    assert other.value.reason_code == OWNED_SERVICE_UNVERIFIED
    moved = dataclasses.replace(editor, readiness_base_url="http://127.0.0.1:8199")
    calls = len(seen)
    with pytest.raises(InfrastructureStopError) as elsewhere:
        owned.verify_owned(moved, Owned())
    assert elsewhere.value.reason_code == OWNED_SERVICE_UNVERIFIED and len(seen) == calls


def test_port_probe_and_inventory_probe_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ProjectPortProbe._address(CORRECTION_URL) == ("127.0.0.1", 8070)
    with pytest.raises(WP8LiveError):
        ProjectPortProbe._address("http://example.com:8070")
    inventory = SimpleNamespace(
        host=SimpleNamespace(available_bytes=64),
        devices=(
            SimpleNamespace(device_id=1, total_bytes=100, available_bytes=40),
            SimpleNamespace(device_id=0, total_bytes=100, available_bytes=90),
        ),
    )
    calls: list[tuple[float, bool]] = []

    def discover(timeout: float, require_nvidia: bool) -> Any:
        calls.append((timeout, require_nvidia))
        return inventory

    monkeypatch.setattr(wp8_live_process, "discover_resource_inventory", discover)
    sampled = InventoryProbe(7.0).sample()
    assert sampled.host_available_bytes == 64 and sampled.devices == ((0, 10), (1, 60))
    assert calls == [(7.0, True)]


def test_store_reader_and_route_facts_fail_closed(wp8_root: Path) -> None:  # noqa: F811
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    assert open_store_reader(resolved) is None
    without = SimpleNamespace(settings=SimpleNamespace(correction=None, requirement_planner=None))
    with pytest.raises(InfrastructureStopError):
        open_store_reader(without)  # type: ignore[arg-type]
    run = prepare(wp8_root)
    with pytest.raises(WP8EvaluationError, match="no correction planner"):
        production_route_facts(without, run.settings.route(SDXL))  # type: ignore[arg-type]
    with pytest.raises(WP8EvaluationError, match="single editor listener"):
        production_route_facts(resolved, run.settings.route(QWEN_ROUTE))
    # The copied profile names qualification evidence this test root does not hold.
    with pytest.raises(WP8EvaluationError, match="live facts are unavailable"):
        production_route_facts(resolved, run.settings.route(SDXL))


def test_production_facts_preserve_the_configured_candidate_window(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import correction_production
    from image_correction.config import RuntimeSettings, resolve_runtime_settings

    run = prepare(wp8_root)
    original = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    raw = original.settings.model_dump(mode="python")
    raw["correction"]["service"]["candidate_timeout_seconds"] = 1000.0
    # Decision 282c: a 1000 s window covers one edit round of this route, not the profile's 2.
    raw["execution"]["max_edit_rounds"] = 1
    # The shortest edit-batching chain must fit it too: 300 + 2 * 2 * 170 + 20 = 1000.
    raw["correction"]["edit_batching"]["pass_timeout_seconds"] = 170.0
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), wp8_root)
    monkeypatch.setattr(
        correction_production,
        "_load_route_capabilities",
        lambda *_args: SimpleNamespace(capability_id="labelled-capability-double"),
    )
    facts = production_route_facts(resolved, run.settings.route(SDXL))
    assert facts.qwen_provider_id == "local"
    assert facts.candidate_timeout_seconds == 1000.0
    assert facts.dispatch_timeout_seconds == 1420.0


def test_production_facts_bind_the_descriptor_model_id_not_the_wire_alias(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import correction_production
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.vlm_selection import configured_planner_identity

    run = prepare(wp8_root)
    raw = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root).settings.model_dump(mode="python")
    raw["vision"]["model_alias"] = "transport-alias"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), wp8_root)
    monkeypatch.setattr(
        correction_production,
        "_load_route_capabilities",
        lambda *_args: SimpleNamespace(capability_id="labelled-capability-double"),
    )
    facts = production_route_facts(resolved, run.settings.route(SDXL))
    assert facts.qwen_model_id == configured_planner_identity(resolved)[1]
    assert facts.qwen_model_id == "qwen35-2b"


def test_production_context_passes_the_configured_resource_probe_timeout(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(raw: dict[str, Any]) -> None:
        raw["resources"]["resource_probe_timeout_seconds"] = 7.5

    write_settings(wp8_root, mutate)
    run = prepare(wp8_root)
    verified = dataclasses.replace(run, freeze={**run.freeze, "fixture_bytes_verified": True})
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    ctx = production_context(verified, inputs, logs=wp8_root / ".tmp/wp8-t1/logs")
    calls: list[tuple[float, bool]] = []
    inventory = SimpleNamespace(host=SimpleNamespace(available_bytes=64), devices=())

    def discover(timeout: float, require_nvidia: bool) -> Any:
        calls.append((timeout, require_nvidia))
        return inventory

    monkeypatch.setattr(wp8_live_process, "discover_resource_inventory", discover)
    assert ctx.resources.sample().host_available_bytes == 64
    assert calls == [(7.5, True)]


def test_production_context_needs_a_verified_freeze_and_unchanged_profiles(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    logs = wp8_root / ".tmp/wp8-t1/logs"
    with pytest.raises(WP8EvaluationError, match="verified fixture bytes"):
        production_context(run, inputs, logs=logs)
    verified = dataclasses.replace(run, freeze={**run.freeze, "fixture_bytes_verified": True})
    ctx = production_context(verified, inputs, logs=logs)
    profile = run.profile(f"{SDXL}-plan")
    assert ctx.open_store(profile) is None
    with pytest.raises(WP8EvaluationError, match="live facts are unavailable"):
        ctx.facts(profile)
    other = run.profile(f"{SDXL}-dilation-2px")
    target = wp8_root / other.relative_path
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    raw["correction"]["preservation"][SDXL]["mask_dilation_px"] = 3
    target.unlink()
    target.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    fresh = production_context(verified, inputs, logs=logs)
    with pytest.raises(WP8EvaluationError, match="changed after the freeze"):
        fresh.facts(other)
    with pytest.raises(WP8EvaluationError, match="changed after the freeze"):
        fresh.open_store(other)
