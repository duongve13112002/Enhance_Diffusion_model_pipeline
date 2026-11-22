"""Production adapters of the live WP8 harness: owned children, ports, resources, store.

``wp8_live`` drives every external effect through the protocols in ``wp8_live_runtime``;
this module supplies their real implementations:

- owned project-Python children in a Windows Job (kill on close) or a Linux guardian
  (subreaper with ECHILD teardown proof), each with a create-only project-local log;
- the service launcher (``correction-serve``, ``editor-serve``, ``sam3-serve``,
  ``vlm-serve``) and its post-readiness ownership check;
- the operator CLI runner (``correction-review-register`` / ``correction-review-fork``)
  with a bounded stdout capture and an owned-tree stop on timeout;
- the loopback port probe, the host/GPU memory probe and the read-only durable store;
- the per-profile route facts and the assembled ``LiveContext`` of one phase run.

Fail-closed invariant: an owned child is reported stopped only when its whole tree is
verified gone; an unverifiable stop keeps the owner object alive (never dropped) and
surfaces as ``owned_cleanup_unverified``.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from image_correction.config import (
    WEELLM_EDITOR_BACKENDS,
    ResolvedRuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_jobs import (
    CorrectionArtifactRecord,
    CorrectionJobStore,
    DurableCorrectionJob,
)
from image_correction.correction_runtime import correction_store_from_runtime
from image_correction.editor_process import project_editor_python
from image_correction.linux_process_ownership import LinuxLaunchError, LinuxOwnedProcess
from image_correction.paths import resolve_project_path
from image_correction.process_origin import child_origin_environment
from image_correction.requirement_ledger import LOCAL_PLANNER_PROVIDER_ID
from image_correction.resource_envelope import discover_resource_inventory
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.sam3_process_ownership import WindowsJob
from image_correction.vlm_selection import configured_planner_identity
from image_correction.wait_limits import bounded_wait
from image_correction.wp8_contracts import ResourceSettings, RouteSettings, ServeCommand
from image_correction.wp8_evaluation import (
    FrozenRun,
    ProfileRecord,
    WP8EvaluationError,
    owned_listener,
    url_origin,
    validate_loopback_dependencies,
)
from image_correction.wp8_live import (
    FixtureSources,
    LiveContext,
    LiveInputs,
    RouteFacts,
)
from image_correction.wp8_live_io import (
    MAX_OPERATOR_OUTPUT_BYTES,
    OPERATOR_COMMAND_UNRESOLVED,
    OWNED_CLEANUP_UNVERIFIED,
    OWNED_SERVICE_LAUNCH_FAILED,
    OWNED_SERVICE_UNVERIFIED,
    InfrastructureStopError,
    LoopbackHttpClient,
    OperatorKind,
    loopback_origin,
)
from image_correction.wp8_live_runtime import (
    Clock,
    OperatorResult,
    OwnedChild,
    ResourceSample,
    ServiceSpec,
)
from image_correction.wp8_residency import REGISTRY as RESIDENCY_REGISTRY
from image_correction.wp8_residency import route_residency_units

# Protocol-bound names: the operator CLI commands and their confirmation flags.
_OPERATOR_ARGUMENTS: Mapping[str, tuple[str, str, str]] = {
    "support-preview": (
        "correction-support-preview",
        "--preview-request",
        "--confirm-support-preview",
    ),
    "register": ("correction-review-register", "--review-decision", "--confirm-reviewed-plan"),
    "fork": ("correction-review-fork", "--fork-packet", "--confirm-reviewed-fork"),
}
# Safety-bound: the system variables a child may inherit (Windows needs its root and
# NVML its installation root); everything else is set explicitly below.
_SYSTEM_ENVIRONMENT = ("SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL")
# Safety-bound offline, no-telemetry and isolation flags of every owned child.
_FIXED_ENVIRONMENT: Mapping[str, str] = {
    "PYTHONNOUSERSITE": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTHONUTF8": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "DIFFUSERS_OFFLINE": "1",
    "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "DO_NOT_TRACK": "1",
    "CUDA_DEVICE_ORDER": "PCI_BUS_ID",
}
# Cache variables redirected below the profile's managed cache root (relative names).
_CACHE_DIRECTORIES: Mapping[str, str] = {
    "HF_HOME": "huggingface",
    "HF_HUB_CACHE": "huggingface/hub",
    "HF_XET_CACHE": "huggingface/xet",
    "TORCH_HOME": "torch",
    "XDG_CACHE_HOME": "xdg",
    "CUDA_CACHE_PATH": "cuda",
    "PYTHONPYCACHEPREFIX": "pycache",
    "USERPROFILE": "home",
    "HOME": "home",
    "APPDATA": "appdata",
    "LOCALAPPDATA": "localappdata",
    "TRITON_CACHE_DIR": "triton",
    "TORCHINDUCTOR_CACHE_DIR": "inductor",
}
_LOG_LIMIT = 9_999

# Owners whose teardown could not be proven. Keeping the object keeps its Job handle
# (kill-on-close) or its Linux guardian control socket alive for this process's life,
# so an unverified tree is never silently released by garbage collection.
_RETAINED: list[object] = []


def retained_owner_count() -> int:
    """How many unverified owners this process is holding (for reports and tests)."""

    return len(_RETAINED)


def _retain(owner: object) -> None:
    _RETAINED.append(owner)


class OwnedProjectChild:
    """One owned project-Python child (Windows Job or Linux guardian) and its log."""

    def __init__(
        self,
        process: Any,
        job: WindowsJob | None,
        log: IO[bytes],
        *,
        poll_seconds: float,
        monotonic: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self._process = process
        self._job = job
        self._log = log
        self._poll = poll_seconds
        self._monotonic = monotonic
        self._sleep = sleep
        self._stopped: bool | None = None

    @property
    def stdout(self) -> IO[bytes] | None:
        stream = getattr(self._process, "stdout", None)
        return stream if stream is not None else None

    def poll(self) -> int | None:
        result = self._process.poll()
        return None if result is None else int(result)

    def process_ids(self) -> tuple[int, ...]:
        if self._job is not None:
            return tuple(self._job.process_ids())
        return tuple(self._process.process_ids())

    def stop(self, timeout_seconds: float) -> bool:
        """Stop the whole tree once; True only when its teardown is proven."""

        if self._stopped is not None:
            return self._stopped
        try:
            if self._job is not None:
                verified = self._stop_windows(self._job, timeout_seconds)
            else:
                verified = self._stop_linux(timeout_seconds)
        except Exception:  # every stop failure is an unknown tree state
            verified = False
        finally:
            with contextlib.suppress(OSError):
                self._log.close()
        if not verified:
            _retain(self)
        self._stopped = verified
        return verified

    def _stop_windows(self, job: WindowsJob, timeout: float) -> bool:
        deadline = self._monotonic() + timeout
        job.terminate()
        try:
            self._process.wait(timeout=bounded_wait(max(0.0, deadline - self._monotonic())))
        except subprocess.TimeoutExpired:
            job.terminate()
            self._process.wait(timeout=bounded_wait(max(0.0, deadline - self._monotonic())))
        # The leader can exit before its descendants; the Job lists every live member.
        while job.process_ids():
            if self._monotonic() + self._poll > deadline:
                return False
            self._sleep(self._poll)
        self._process.close()
        job.close()
        return True

    def _stop_linux(self, timeout: float) -> bool:
        self._process.stop(timeout=timeout)
        return bool(self._process.cleanup_verified)


def spawn_owned_python(
    root: Path,
    argv: Sequence[str],
    *,
    env: Mapping[str, str],
    log_path: Path,
    capture_stdout: bool,
    startup_timeout_seconds: float,
    teardown_timeout_seconds: float,
    lease_custody: bool,
    poll_seconds: float,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> OwnedProjectChild:
    """Start one project-Python child inside an owned tree, logging stderr create-only."""

    from image_correction.editor_process import _creation_flags

    stdout = subprocess.PIPE if capture_stdout else subprocess.DEVNULL
    log = log_path.open("xb")
    try:
        if sys.platform == "win32":
            job = WindowsJob()
            try:
                process: Any = job.spawn_project_python(
                    project_root=root,
                    argv=list(argv),
                    cwd=root,
                    env=dict(env),
                    stdin=subprocess.DEVNULL,
                    stdout=stdout,
                    stderr=log,
                    creationflags=_creation_flags(),
                    cleanup_timeout_seconds=teardown_timeout_seconds,
                )
            except Exception as error:
                try:
                    job.close()
                except Exception as close_error:
                    _retain(job)
                    raise InfrastructureStopError(
                        OWNED_CLEANUP_UNVERIFIED, "a failed launch left an unverified Job"
                    ) from close_error
                raise InfrastructureStopError(
                    OWNED_SERVICE_LAUNCH_FAILED, "the owned child could not be launched"
                ) from error
            return OwnedProjectChild(
                process, job, log, poll_seconds=poll_seconds, monotonic=monotonic, sleep=sleep
            )
        if sys.platform == "linux":
            try:
                process = LinuxOwnedProcess.spawn(
                    argv=list(argv),
                    cwd=root,
                    env=dict(env),
                    stdin=subprocess.DEVNULL,
                    stdout=stdout,
                    stderr=log,
                    startup_timeout_seconds=startup_timeout_seconds,
                    shutdown_seconds=teardown_timeout_seconds / 2,
                    kill_seconds=teardown_timeout_seconds / 2,
                    lease_custody=lease_custody,
                )
            except LinuxLaunchError as error:
                if not error.cleanup_verified:
                    _retain(error.owner)
                    raise InfrastructureStopError(
                        OWNED_CLEANUP_UNVERIFIED, "a failed launch left an unverified guardian"
                    ) from error
                raise InfrastructureStopError(
                    OWNED_SERVICE_LAUNCH_FAILED, "the owned child could not be launched"
                ) from error
            return OwnedProjectChild(
                process, None, log, poll_seconds=poll_seconds, monotonic=monotonic, sleep=sleep
            )
        raise InfrastructureStopError(
            OWNED_SERVICE_LAUNCH_FAILED, "owned process launch is unsupported on this platform"
        )
    except BaseException:
        log.close()
        raise


def _managed_root(resolved: ResolvedRuntimeSettings, name: str) -> Path:
    value = resolved.managed_paths.get(name)
    if not isinstance(value, Path):
        raise InfrastructureStopError(
            OWNED_SERVICE_LAUNCH_FAILED, f"the profile has no managed {name}"
        )
    return value


def service_environment(
    root: Path, resolved: ResolvedRuntimeSettings, *, label: str
) -> dict[str, str]:
    """A credential-free offline environment whose temp and caches stay in the project.

    Temporary files and caches go below the profile's validated managed temp and cache
    roots, in a ``wp8-<label>`` directory per child; the checkout's ``src`` comes first
    on ``PYTHONPATH`` (this process's package root, ``process_origin``) so a worktree run
    imports its own package.
    """

    environment: dict[str, str] = {}
    names = list(_SYSTEM_ENVIRONMENT)
    if sys.platform == "win32":
        names.append("PROGRAMFILES")
    for name in names:
        if name in os.environ and name.casefold() not in {key.casefold() for key in environment}:
            environment[name] = os.environ[name]
    segment = f"wp8-{label}"
    temp = resolve_project_path(root, _managed_root(resolved, "temp_root") / segment)
    cache = resolve_project_path(root, _managed_root(resolved, "cache_root") / segment)
    directories = {"TEMP": temp, "TMP": temp, "TMPDIR": temp}
    directories.update({name: cache / relative for name, relative in _CACHE_DIRECTORIES.items()})
    for name, path in directories.items():
        contained = resolve_project_path(root, path)
        contained.mkdir(parents=True, exist_ok=True)
        environment[name] = str(resolve_project_path(root, contained, require_exists=True))
    executable = project_editor_python(root)
    search = [str(executable.parent)]
    system_root = environment.get("SystemRoot") or environment.get("SYSTEMROOT")
    if sys.platform == "win32" and system_root:
        search.append(str(Path(system_root) / "System32"))
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi is not None:
        driver = str(Path(nvidia_smi).resolve(strict=True).parent)
        if driver not in search:
            search.append(driver)
    environment.update(_FIXED_ENVIRONMENT)
    environment["PATH"] = os.pathsep.join(search)
    environment.update(child_origin_environment())
    return environment


class _LogNames:
    """Create-only, sequentially numbered log files of one live invocation."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._count = 0
        self._lock = threading.Lock()

    def next(self, name: str) -> Path:
        with self._lock:
            self._count += 1
            if self._count > _LOG_LIMIT:
                raise InfrastructureStopError(
                    OWNED_SERVICE_LAUNCH_FAILED, "the live log count exceeded its bound"
                )
            index = self._count
        self._directory.mkdir(parents=True, exist_ok=True)
        return self._directory / f"{index:04d}-{name}.log"


class ProfileCache:
    """Resolved runtime profiles by project-relative path (each loaded once)."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._cache: dict[str, ResolvedRuntimeSettings] = {}

    def get(self, relative: str) -> ResolvedRuntimeSettings:
        resolved = self._cache.get(relative)
        if resolved is None:
            resolved = load_runtime_settings(relative, self._root)
            self._cache[relative] = resolved
        return resolved


class ProjectServiceLauncher:
    """Launch the four allowlisted owned services from a run's generated profiles."""

    def __init__(
        self,
        root: Path,
        logs: Path,
        resources: ResourceSettings,
        clock: Clock,
        profiles: ProfileCache,
    ) -> None:
        self._root = root
        self._logs = _LogNames(logs)
        self._resources = resources
        self._clock = clock
        self._profiles = profiles

    def _resolved(self, spec: ServiceSpec) -> ResolvedRuntimeSettings:
        try:
            return self._profiles.get(spec.profile_path)
        except Exception as error:  # an unloadable profile is a launch failure
            raise InfrastructureStopError(
                OWNED_SERVICE_LAUNCH_FAILED, "the service profile cannot be loaded"
            ) from error

    def argv(self, spec: ServiceSpec) -> list[str]:
        config = resolve_project_path(
            self._root, spec.profile_path, approved_directories={"configs"}, require_exists=True
        )
        argv = [
            str(project_editor_python(self._root)),
            "-m",
            "image_correction",
            spec.command.value,
            "--project-root",
            str(self._root),
            "--config",
            str(config),
        ]
        if spec.command is ServeCommand.EDITOR:
            if spec.service_id is None:
                raise InfrastructureStopError(
                    OWNED_SERVICE_LAUNCH_FAILED, "editor-serve needs its service ID"
                )
            argv += ["--service-id", spec.service_id]
        return argv

    def launch(self, spec: ServiceSpec) -> OwnedChild:
        resolved = self._resolved(spec)
        try:
            argv = self.argv(spec)
            environment = service_environment(self._root, resolved, label=spec.log_name)
            log_path = self._logs.next(spec.log_name)
        except InfrastructureStopError:
            raise
        except Exception as error:
            raise InfrastructureStopError(
                OWNED_SERVICE_LAUNCH_FAILED, f"{spec.command.value} launch setup failed"
            ) from error
        resources = self._resources
        return spawn_owned_python(
            self._root,
            argv,
            env=environment,
            log_path=log_path,
            capture_stdout=False,
            startup_timeout_seconds=resources.service_readiness_timeout_seconds,
            teardown_timeout_seconds=resources.service_stop_timeout_seconds,
            # A served editor or correction service may launch lease-holding guardians.
            lease_custody=True,
            poll_seconds=resources.release_poll_interval_seconds,
            monotonic=self._clock.monotonic,
            sleep=self._clock.sleep,
        )

    def verify_owned(self, spec: ServiceSpec, child: OwnedChild) -> None:
        """After readiness: the answering listener must be this owned, live tree.

        The port was refused before launch and only this tree started since; a WeeLLM
        editor also names its serving PID, which must be one of the owned tree's.
        """

        try:
            if child.poll() is not None or not child.process_ids():
                raise InfrastructureStopError(
                    OWNED_SERVICE_UNVERIFIED, f"{spec.command.value} tree is not running"
                )
            if spec.command is not ServeCommand.EDITOR:
                return
            from image_correction.images_edit_qualification import (
                fetch_service_info,
                require_owned_server,
            )

            assert spec.service_id is not None
            local = owned_listener(self._resolved(spec), spec.service_id)
            if url_origin(local.base_url) != loopback_origin(spec.readiness_base_url):
                raise InfrastructureStopError(
                    OWNED_SERVICE_UNVERIFIED, "the editor listener origin differs"
                )
            info = fetch_service_info(
                local.base_url.rstrip("/"), self._resources.service_readiness_timeout_seconds
            )
            require_owned_server(
                info, child.process_ids(), required=local.backend in WEELLM_EDITOR_BACKENDS
            )
        except InfrastructureStopError:
            raise
        except Exception as error:  # any unverifiable ownership is an unknown listener
            raise InfrastructureStopError(
                OWNED_SERVICE_UNVERIFIED, f"{spec.command.value} ownership is unverified"
            ) from error


class _BoundedReader(threading.Thread):
    """Drain a child's stdout; keep at most ``limit`` + 1 bytes (overflow is detected)."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        super().__init__(daemon=True)
        self._stream = stream
        self._limit = limit
        self.data = bytearray()

    def run(self) -> None:
        try:
            while chunk := self._stream.read(65_536):
                if len(self.data) <= self._limit:
                    self.data.extend(chunk[: self._limit + 1 - len(self.data)])
        except (OSError, ValueError):
            return


class ProjectOperatorRunner:
    """Run the trusted operator CLI as an owned child with a bounded single-line output."""

    def __init__(
        self,
        root: Path,
        logs: Path,
        resources: ResourceSettings,
        clock: Clock,
    ) -> None:
        self._root = root
        self._logs = _LogNames(logs)
        self._resources = resources
        self._clock = clock

    def argv(self, kind: OperatorKind, *, profile_path: str, input_path: str) -> list[str]:
        command, flag, confirm = _OPERATOR_ARGUMENTS[kind]
        config = resolve_project_path(
            self._root, profile_path, approved_directories={"configs"}, require_exists=True
        )
        source = resolve_project_path(
            self._root, input_path, approved_directories={"runs"}, require_exists=True
        )
        return [
            str(project_editor_python(self._root)),
            "-m",
            "image_correction",
            command,
            "--project-root",
            str(self._root),
            "--config",
            str(config),
            flag,
            str(source),
            confirm,
        ]

    def run(
        self, kind: OperatorKind, *, profile_path: str, input_path: str, timeout_seconds: float
    ) -> OperatorResult:
        resources = self._resources
        try:
            argv = self.argv(kind, profile_path=profile_path, input_path=input_path)
            resolved = load_runtime_settings(profile_path, self._root)
            environment = service_environment(self._root, resolved, label=f"operator-{kind}")
            log_path = self._logs.next(f"operator-{kind}")
        except InfrastructureStopError:
            raise
        except Exception as error:
            raise InfrastructureStopError(
                OPERATOR_COMMAND_UNRESOLVED, "the operator command could not be prepared"
            ) from error
        reader: _BoundedReader | None = None
        reader_started = False
        exit_code: int | None = None
        child = spawn_owned_python(
            self._root,
            argv,
            env=environment,
            log_path=log_path,
            capture_stdout=True,
            startup_timeout_seconds=timeout_seconds,
            teardown_timeout_seconds=resources.service_stop_timeout_seconds,
            lease_custody=False,
            poll_seconds=resources.release_poll_interval_seconds,
            monotonic=self._clock.monotonic,
            sleep=self._clock.sleep,
        )
        try:
            stream = child.stdout
            if stream is None:
                raise InfrastructureStopError(
                    OPERATOR_COMMAND_UNRESOLVED, "no operator output pipe"
                )
            reader = _BoundedReader(stream, MAX_OPERATOR_OUTPUT_BYTES)
            reader.start()
            reader_started = True
            deadline = self._clock.monotonic() + timeout_seconds
            while True:
                exit_code = child.poll()
                if exit_code is not None or self._clock.monotonic() >= deadline:
                    break
                self._clock.sleep(bounded_wait(resources.release_poll_interval_seconds))
        finally:
            cleanup_error: BaseException | None = None
            try:
                stopped = child.stop(resources.service_stop_timeout_seconds)
            except BaseException as error:
                # Unknown ownership must outlive this stack, even if stop itself interrupts.
                _retain(child)
                stopped = False
                cleanup_error = error
            try:
                if reader_started and reader is not None:
                    reader.join(bounded_wait(resources.service_stop_timeout_seconds))
            except BaseException as error:
                if stopped:
                    raise InfrastructureStopError(
                        OPERATOR_COMMAND_UNRESOLVED,
                        "the operator output reader could not be joined",
                    ) from error
                cleanup_error = cleanup_error or error
            if not stopped:
                raise InfrastructureStopError(
                    OWNED_CLEANUP_UNVERIFIED, "the operator command tree was not released"
                ) from cleanup_error
        assert reader is not None
        if exit_code is None or reader.is_alive():
            raise InfrastructureStopError(
                OPERATOR_COMMAND_UNRESOLVED, "the operator command did not finish in time"
            )
        return OperatorResult(exit_code, bytes(reader.data))


class ProjectPortProbe:
    """Loopback listener probes; a timeout or error is an unknown (in-use) state."""

    def __init__(self, probe_timeout_seconds: float) -> None:
        self._timeout = probe_timeout_seconds

    @staticmethod
    def _address(origin: str) -> tuple[str, int]:
        from urllib.parse import urlsplit

        parsed = urlsplit(loopback_origin(origin))
        assert parsed.hostname is not None and parsed.port is not None
        return parsed.hostname, parsed.port

    def free(self, origin: str) -> bool:
        from image_correction.images_edit_qualification import port_is_free

        host, port = self._address(origin)
        return port_is_free(port, self._timeout, host=host)

    def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool:
        from image_correction.images_edit_qualification import wait_for_port_release

        host, port = self._address(origin)
        return wait_for_port_release(port, timeout_seconds, poll_seconds, host=host)[0]


class InventoryProbe:
    """Host available RAM and per-device used GPU memory (NVIDIA inventory required)."""

    def __init__(self, timeout_seconds: float) -> None:
        self._timeout = timeout_seconds

    def sample(self) -> ResourceSample:
        # Safety-bound: release verification needs the device sample, so a host without
        # an NVIDIA inventory refuses admission instead of skipping the GPU check.
        inventory = discover_resource_inventory(self._timeout, True)
        return ResourceSample(
            inventory.host.available_bytes,
            tuple(
                sorted(
                    (item.device_id, item.total_bytes - item.available_bytes)
                    for item in inventory.devices
                )
            ),
        )


class DurableStoreReader:
    """The run-local durable correction store, read only while no service runs."""

    def __init__(self, store: CorrectionJobStore) -> None:
        self._store = store

    def get_job(self, job_id: str) -> DurableCorrectionJob | None:
        return self._store.get_job(job_id)

    def runnable_jobs(self) -> tuple[DurableCorrectionJob, ...]:
        return self._store.runnable_jobs()

    def artifacts(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]:
        return self._store.artifacts_for_job(job_id)

    def read_artifact(self, artifact_id: str) -> bytes:
        return self._store.read_artifact(artifact_id)


def open_store_reader(resolved: ResolvedRuntimeSettings) -> DurableStoreReader | None:
    """None before the run's first job (the store constructor would create the DB)."""

    correction = resolved.settings.correction
    if correction is None:
        raise InfrastructureStopError(
            OWNED_SERVICE_LAUNCH_FAILED, "the profile has no correction store"
        )
    database = resolve_project_path(resolved.project_paths.root, correction.store.database_path)
    if not database.is_file():
        return None
    return DurableStoreReader(correction_store_from_runtime(resolved))


def system_clock() -> Clock:
    return Clock(time.monotonic, lambda: datetime.now(UTC), time.sleep)


def production_route_facts(resolved: ResolvedRuntimeSettings, route: RouteSettings) -> RouteFacts:
    """Read one generated profile's live facts (no network, no model load).

    The capability comes from the same trusted route lookup the operator CLI uses, so
    a fork or decision request names exactly what registration will verify.
    """

    from image_correction.correction_jobs_api import correction_api_limits_from_runtime
    from image_correction.correction_production import _load_route_capabilities

    settings = resolved.settings
    correction = settings.correction
    planner = settings.requirement_planner
    if correction is None or planner is None:
        raise WP8EvaluationError(f"route {route.route_id} profile has no correction planner")
    editors = [item for item in route.owned_services if item.command is ServeCommand.EDITOR]
    if len(editors) != 1 or editors[0].service_id is None:
        raise WP8EvaluationError(f"route {route.route_id} owns no single editor listener")
    validate_loopback_dependencies(resolved, route)
    try:
        capability = _load_route_capabilities(resolved, route.route_id)
        listener = owned_listener(resolved, editors[0].service_id)
        images = settings.editor.openai_images_for_route(route.route_id)
        components: dict[str, object] = {
            "route": settings.editor.services[route.route_id].model_dump(mode="json"),
            "listener": listener.edit_evidence_projection(),
            "images_binding": None if images is None else images.model_dump(mode="json"),
        }
        limits = correction_api_limits_from_runtime(resolved)
        qwen_model_id = configured_planner_identity(resolved)[1]
        residency = route_residency_units(resolved, route)
    except WP8EvaluationError:
        raise
    except Exception as error:  # stale evidence or an unbound route is a setup failure
        raise WP8EvaluationError(f"route {route.route_id} live facts are unavailable") from error
    service = correction.service
    return RouteFacts(
        capability_id=capability.capability_id,
        qwen_provider_id=LOCAL_PLANNER_PROVIDER_ID,
        qwen_model_id=qwen_model_id,
        baseline_components=components,
        jobs_limits=limits,
        planning_timeout_seconds=service.planning_timeout_seconds,
        dispatch_timeout_seconds=(
            service.support_timeout_seconds
            + service.reference_timeout_seconds
            + service.candidate_timeout_seconds
        ),
        candidate_timeout_seconds=service.candidate_timeout_seconds,
        cleanup_timeout_seconds=service.cleanup_timeout_seconds,
        residency_units=residency,
    )


def production_context(run: FrozenRun, inputs: LiveInputs, *, logs: Path) -> LiveContext:
    """The real adapters of one live phase invocation (logs stay in the run's scratch)."""

    root = run.store.project_root
    resources = run.settings.resources
    clock = system_clock()
    profiles = ProfileCache(root)
    facts_cache: dict[str, RouteFacts] = {}

    def resolved_for(profile: ProfileRecord) -> ResolvedRuntimeSettings:
        resolved = profiles.get(profile.relative_path)
        if runtime_config_sha256(resolved) != profile.config_sha256:
            raise WP8EvaluationError(f"profile {profile.profile_id} changed after the freeze")
        return resolved

    def facts(profile: ProfileRecord) -> RouteFacts:
        cached = facts_cache.get(profile.profile_id)
        if cached is None:
            cached = production_route_facts(
                resolved_for(profile), run.settings.route(profile.route_id)
            )
            facts_cache[profile.profile_id] = cached
        return cached

    def open_store(profile: ProfileRecord) -> DurableStoreReader | None:
        return open_store_reader(resolved_for(profile))

    return LiveContext(
        http=LoopbackHttpClient(),
        launcher=ProjectServiceLauncher(root, logs, resources, clock, profiles),
        ports=ProjectPortProbe(resources.local_http_timeout_seconds),
        resources=InventoryProbe(resources.resource_probe_timeout_seconds),
        operator=ProjectOperatorRunner(root, logs, resources, clock),
        clock=clock,
        open_store=open_store,
        facts=facts,
        sources=FixtureSources(run, inputs),
        residency=RESIDENCY_REGISTRY,
    )


__all__ = [
    "DurableStoreReader",
    "InventoryProbe",
    "OwnedProjectChild",
    "ProfileCache",
    "ProjectOperatorRunner",
    "ProjectPortProbe",
    "ProjectServiceLauncher",
    "open_store_reader",
    "production_context",
    "production_route_facts",
    "retained_owner_count",
    "service_environment",
    "spawn_owned_python",
    "system_clock",
]
