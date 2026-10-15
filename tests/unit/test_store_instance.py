"""S4: local stores, ``scaling.max_replicas`` and the per-host instance lock (decision 371).

Pre-mortem classes: 1 (a second replica's restart recovery fails the first one's live jobs),
3 (two processes against one SQLite store) and 12 (a store on a network filesystem, where
the lock gives no exclusion).
"""

from __future__ import annotations

import asyncio
import gc
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from pydantic import ValidationError

from image_correction import gpu_lease
from image_correction import store_instance as instance_module
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from image_correction.correction_jobs import CorrectionJobStore
from image_correction.correction_jobs_api import DurableCorrectionDispatcher
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.generation_jobs import GenerationJobState, GenerationJobStore
from image_correction.gpu_lease import GpuLeaseManager
from image_correction.knowledge_store import KnowledgeStore as SqliteKnowledgeStore
from image_correction.store_instance import (
    INSTANCE_LOCK_SUFFIX,
    ServiceInstanceConflictError,
    StoreLocalityError,
    hold_store_instance,
    require_local_linux_mount,
    require_local_store_directory,
    require_local_windows_volume,
)
from image_correction.store_interfaces import (
    BudgetLedger,
    GpuLedger,
    IdempotencyStore,
    JobStore,
    KnowledgeStore,
)
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import build_store, make_service

ROOT = Path(__file__).resolve().parents[2]

# Child process: hold the store's lock until a line arrives on stdin, then release it.
HOLDER = (
    "import sys\n"
    "from pathlib import Path\n"
    "from image_correction.store_instance import hold_store_instance\n"
    "hold = hold_store_instance(Path(sys.argv[1]))\n"
    "print('held', flush=True)\n"
    "sys.stdin.readline()\n"
    "hold.release()\n"
)
# Child process: try the lock once and report the outcome.
PROBE = (
    "import sys\n"
    "from pathlib import Path\n"
    "from image_correction.store_instance import ServiceInstanceConflictError\n"
    "from image_correction.store_instance import hold_store_instance\n"
    "try:\n"
    "    hold_store_instance(Path(sys.argv[1])).release()\n"
    "except ServiceInstanceConflictError:\n"
    "    print('conflict')\n"
    "else:\n"
    "    print('held')\n"
)


def _environment(scratch: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "TEMP": str(scratch),
        "TMP": str(scratch),
    }


@contextmanager
def _holder(database: Path) -> Iterator[subprocess.Popen[bytes]]:
    child = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(database)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_environment(database.parent),
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == b"held"
        yield child
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
        for stream in (child.stdin, child.stdout):
            if stream is not None:
                stream.close()


def _release_holder(child: subprocess.Popen[bytes]) -> None:
    assert child.stdin is not None
    child.stdin.write(b"\n")
    child.stdin.flush()
    assert child.wait(timeout=10) == 0


def _probe(database: Path) -> str:
    completed = subprocess.run(
        [sys.executable, "-c", PROBE, str(database)],
        capture_output=True,
        env=_environment(database.parent),
        timeout=60,
        check=True,
    )
    return completed.stdout.decode().strip()


def _database(tmp_path: Path) -> Path:
    directory = tmp_path / "store"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "jobs.sqlite3"


# --- class 3: one process per store -------------------------------------------------------


def test_a_second_process_is_refused_until_the_holder_releases(tmp_path: Path) -> None:
    database = _database(tmp_path)
    with _holder(database) as child:
        with pytest.raises(ServiceInstanceConflictError, match="another process"):
            hold_store_instance(database)
        _release_holder(child)
    hold = hold_store_instance(database)
    assert hold.held
    hold.release()
    assert (database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}").is_file()


def test_a_killed_holder_never_strands_the_store(tmp_path: Path) -> None:
    database = _database(tmp_path)
    with _holder(database) as child:
        child.kill()
        child.wait(timeout=10)
    # The OS drops the lock with the process; poll its (Windows) release latency, bounded.
    deadline = time.monotonic() + 10.0
    while True:
        try:
            hold_store_instance(database).release()
            return
        except ServiceInstanceConflictError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def test_holders_in_one_process_share_the_lock_until_the_last_release(tmp_path: Path) -> None:
    database = _database(tmp_path)
    first, second = hold_store_instance(database), hold_store_instance(database)
    first.release()
    first.release()  # idempotent: never drops the other holder's share
    assert not first.held and second.held
    assert _probe(database) == "conflict"
    second.release()
    assert _probe(database) == "held"


def test_a_dropped_holder_releases_at_garbage_collection(tmp_path: Path) -> None:
    database = _database(tmp_path)
    hold = hold_store_instance(database)
    assert _probe(database) == "conflict"
    del hold
    gc.collect()
    assert _probe(database) == "held"


def test_two_store_paths_lock_independently(tmp_path: Path) -> None:
    one, other = _database(tmp_path), tmp_path / "store" / "other.sqlite3"
    with _holder(one):
        hold = hold_store_instance(other)
        hold.release()


@pytest.mark.skipif(sys.platform == "win32", reason="an open file cannot be replaced on Windows")
def test_a_replaced_lock_file_is_refused(tmp_path: Path) -> None:
    database = _database(tmp_path)
    hold = hold_store_instance(database)
    try:
        replacement = database.parent / "replacement"
        replacement.write_bytes(b"")
        os.replace(replacement, database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}")
        with pytest.raises(ServiceInstanceConflictError, match="replaced"):
            hold_store_instance(database)
    finally:
        hold.release()


# --- class 1: refused before recovery, the live owner's jobs untouched -------------------


@pytest.mark.asyncio
async def test_generation_start_is_refused_before_recovery_touches_live_jobs(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path / "generation")
    job, created = store.create_job(
        actor_id="actor-a",
        idempotency_key="k",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    assert created and job.state is GenerationJobState.ACCEPTED
    service, _, _ = make_service(tmp_path, store=store, clock=lambda: NOW)
    with _holder(store.database_path) as child:
        with pytest.raises(ServiceInstanceConflictError):
            await service.start()
        live = store.get_job(job.job_id)
        assert live is not None and live.state is GenerationJobState.ACCEPTED
        _release_holder(child)
    # Once the other process has gone, this process owns recovery and ends the job.
    recovered = await service.start()
    assert [(job_id, state) for job_id, state, _ in recovered] == [
        (job.job_id, GenerationJobState.FAILED)
    ]
    await service.aclose()
    assert _probe(store.database_path) == "held"


class _RecordingStore:
    """Test double: a correction store that records whether recovery ran."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.recoveries = 0

    def recover_interrupted(self, **_: object) -> tuple[object, ...]:
        self.recoveries += 1
        raise _RecoveryReachedError


class _RecoveryReachedError(Exception):
    """Stops ``recover`` right after the store's recovery ran (test-only)."""


async def _closed() -> None:
    return None


@pytest.mark.asyncio
async def test_correction_recovery_is_refused_while_another_process_serves_the_store(
    tmp_path: Path,
) -> None:
    store = _RecordingStore(_database(tmp_path))
    runtime = SimpleNamespace(store=store, settle_recovered_automatic=None, close=_closed)
    dispatcher = DurableCorrectionDispatcher(
        runtime=cast(Any, runtime),
        planning_factory=cast(Any, None),
        max_concurrent_jobs=1,
        max_queue_jobs=1,
        shutdown_timeout_seconds=5.0,
    )
    with _holder(store.database_path) as child:
        with pytest.raises(ServiceInstanceConflictError):
            await dispatcher.recover()
        assert store.recoveries == 0
        _release_holder(child)
    with pytest.raises(_RecoveryReachedError):
        await dispatcher.recover()
    assert store.recoveries == 1
    assert _probe(store.database_path) == "conflict"
    await dispatcher.close()
    assert _probe(store.database_path) == "held"


# --- class 12: the store directory must be local ------------------------------------------

MOUNTINFO = "\n".join(
    [
        "22 1 8:1 / / rw - ext4 /dev/sda1 rw",
        "40 22 0:50 / /srv/project rw - ext4 /dev/sdb1 rw",
        "41 22 0:51 / /srv/project/runs rw - {kind} server:/export rw",
    ]
)


@pytest.mark.parametrize("kind", sorted(gpu_lease._NETWORK_FILESYSTEMS))
def test_every_network_filesystem_is_refused_for_a_store(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(gpu_lease, "_read_mountinfo", lambda: MOUNTINFO.format(kind=kind))
    with pytest.raises(StoreLocalityError, match=f"local filesystem, not {kind}"):
        require_local_linux_mount("/srv/project/runs/correction")
    require_local_linux_mount("/srv/project/.tmp/correction")


@pytest.mark.parametrize("failure", ["unreadable", "malformed", "empty"])
def test_unverifiable_linux_store_locality_fails_closed(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    def read() -> str:
        if failure == "unreadable":
            raise OSError("test-owned procfs denied")
        return "garbage" if failure == "malformed" else ""

    monkeypatch.setattr(gpu_lease, "_read_mountinfo", read)
    with pytest.raises(StoreLocalityError, match="cannot be verified"):
        require_local_linux_mount("/srv/project/runs")


@pytest.mark.parametrize(
    "target",
    [
        "\\\\server\\share\\runs",
        "\\\\?\\UNC\\server\\share\\runs",
        "\\\\?\\unc\\server\\share\\runs",
        "//server/share/runs",
    ],
)
def test_windows_network_share_is_refused_without_a_volume_lookup(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    def lookup(_: str) -> int:
        raise AssertionError("a share must be refused before any volume lookup")

    monkeypatch.setattr(instance_module, "windows_drive_type", lookup)
    with pytest.raises(StoreLocalityError, match="network share"):
        require_local_windows_volume(target)


@pytest.mark.parametrize(
    "drive_type, local",
    [(0, False), (1, False), (2, True), (3, True), (4, False), (5, False), (6, True)],
)
def test_windows_store_volume_must_be_local(
    monkeypatch: pytest.MonkeyPatch, drive_type: int, local: bool
) -> None:
    seen: list[str] = []

    def lookup(target: str) -> int:
        seen.append(target)
        return drive_type

    monkeypatch.setattr(instance_module, "windows_drive_type", lookup)
    if local:
        require_local_windows_volume("\\\\?\\D:\\project\\runs")
        assert seen == ["D:\\project\\runs"]
        return
    with pytest.raises(StoreLocalityError, match="local volume"):
        require_local_windows_volume("D:\\project\\runs")


def test_windows_volume_lookup_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def lookup(_: str) -> int:
        raise OSError("test-owned lookup failure")

    monkeypatch.setattr(instance_module, "windows_drive_type", lookup)
    with pytest.raises(StoreLocalityError, match="cannot be verified"):
        require_local_windows_volume("D:\\project\\runs")


@pytest.mark.skipif(sys.platform != "win32", reason="real Win32 volume lookup")
def test_the_real_windows_volume_of_a_test_store_is_local(tmp_path: Path) -> None:
    assert instance_module.windows_drive_type(str(tmp_path)) in {2, 3, 6}
    require_local_store_directory(tmp_path)


def test_an_unsupported_platform_cannot_prove_locality(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(StoreLocalityError, match="this platform"):
        require_local_store_directory(Path("/srv/project/runs"))


def test_a_remote_store_is_refused_before_any_lock_file_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database = _database(tmp_path)
    if sys.platform == "win32":
        monkeypatch.setattr(instance_module, "windows_drive_type", lambda _: 4)
    else:
        monkeypatch.setattr(gpu_lease, "_read_mountinfo", lambda: "22 1 0:9 / / rw - nfs4 s:/ rw")
    with pytest.raises(StoreLocalityError):
        hold_store_instance(database)
    assert not (database.parent / f"{database.name}{INSTANCE_LOCK_SUFFIX}").exists()


# --- scaling.max_replicas -----------------------------------------------------------------

# Independent oracle (scaling note section 4 table): the stores each process kind keeps.
STATEFUL_PROFILES = {
    "configs/services/correction.example.yaml": ("JobStore", "IdempotencyStore", "BudgetLedger"),
    "configs/services/knowledge.example.yaml": ("KnowledgeStore",),
    "configs/evaluation/r3-gen-8gb.example.yaml": (
        "JobStore",
        "IdempotencyStore",
        "KnowledgeStore",
        "BudgetLedger",
    ),
}
STATELESS_PROFILES = (
    "configs/services/sam3.example.yaml",
    "configs/services/editor-sdxl.example.yaml",
    "configs/services/vlm.example.yaml",
    "configs/services/embedding.example.yaml",
    "configs/services/dino.example.yaml",
)


def _with_scaling(relative: str, scaling: object) -> RuntimeSettings:
    # The committed profile, revalidated with another ``scaling`` (the loader validates
    # the same model, and only accepts files below ``configs/``).
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    payload["scaling"] = scaling
    return RuntimeSettings.model_validate(payload)


def test_every_tracked_runtime_profile_declares_one_replica() -> None:
    swept = 0
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "service_profile" not in raw:
            continue
        swept += 1
        assert raw.get("scaling") == {"max_replicas": 1}, path.name
    assert swept >= 41


@pytest.mark.parametrize("relative", sorted(STATEFUL_PROFILES))
def test_more_replicas_are_refused_naming_the_local_stores(relative: str) -> None:
    """``RuntimeSettings.validate_replicas_against_local_stores`` refuses the scaling bound."""
    settings = load_runtime_settings(relative, ROOT).settings
    assert settings.replication().local_stores == STATEFUL_PROFILES[relative]
    with pytest.raises(ValidationError) as refused:
        _with_scaling(relative, {"max_replicas": 2})
    assert ", ".join(STATEFUL_PROFILES[relative]) in str(refused.value)
    assert "needs a shared store" in str(refused.value)


@pytest.mark.parametrize("relative", STATELESS_PROFILES)
def test_a_stateless_service_accepts_a_non_default_replica_count(relative: str) -> None:
    settings = _with_scaling(relative, {"max_replicas": 3})
    assert settings.scaling.max_replicas == 3
    assert settings.replication().replicable


@pytest.mark.parametrize(
    "scaling",
    [
        None,
        {},
        {"max_replicas": 0},
        {"max_replicas": -1},
        {"max_replicas": True},
        {"max_replicas": "2"},
        {"max_replicas": 1.0},
        {"max_replicas": 1, "min_replicas": 1},
    ],
)
def test_an_invalid_replica_bound_is_refused(scaling: object) -> None:
    with pytest.raises(ValidationError):
        _with_scaling("configs/services/sam3.example.yaml", scaling)


@pytest.mark.parametrize("scaling", ["absent", None, {}, [1]])
def test_the_loader_refuses_a_profile_without_a_replica_bound(
    project_tmp: Path, scaling: object
) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    if scaling == "absent":
        del payload["scaling"]
    else:
        payload["scaling"] = scaling
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "no-scaling.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match=r"scaling\.max_replicas explicitly"):
        load_runtime_settings("configs/no-scaling.yaml", project_tmp)


def test_each_component_declares_its_own_store() -> None:
    sam3 = load_runtime_settings(ROOT / "configs/services/sam3.example.yaml", ROOT).settings
    correction = load_runtime_settings(
        ROOT / "configs/services/correction.example.yaml", ROOT
    ).settings
    bare = correction.model_copy(
        update={
            "requirement_planner": None,
            "claude": None,
            "editor": correction.editor.model_copy(update={"gemini": None}),
        }
    )
    assert bare.replication().local_stores == ("JobStore", "IdempotencyStore")
    claude = bare.model_copy(update={"claude": SimpleNamespace(enabled=True)})
    assert claude.replication().local_stores[-1] == "BudgetLedger"
    disabled = bare.model_copy(update={"claude": SimpleNamespace(enabled=False)})
    assert "BudgetLedger" not in disabled.replication().local_stores
    gemini = bare.model_copy(update={"editor": correction.editor})
    assert correction.editor.gemini is not None
    assert gemini.replication().local_stores[-1] == "BudgetLedger"
    planner = bare.model_copy(update={"requirement_planner": correction.requirement_planner})
    assert planner.replication().local_stores[-1] == "BudgetLedger"
    # A non-correction kind only reads these blocks as a client.
    client = sam3.model_copy(
        update={"claude": SimpleNamespace(enabled=True), "editor": correction.editor}
    )
    assert client.replication().replicable


# --- store interfaces ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "interface, implementations",
    [
        (JobStore, (CorrectionJobStore, GenerationJobStore)),
        (IdempotencyStore, (CorrectionJobStore, GenerationJobStore)),
        (KnowledgeStore, (SqliteKnowledgeStore,)),
        (BudgetLedger, (ClaudeCallLedger, GeminiCallLedger)),
        (GpuLedger, (GpuLeaseManager,)),
    ],
)
def test_current_stores_provide_every_interface_member(
    interface: type, implementations: tuple[type, ...]
) -> None:
    members = interface.__protocol_attrs__  # type: ignore[attr-defined]
    assert members
    for implementation in implementations:
        assert all(hasattr(implementation, name) for name in members), implementation


def test_store_interfaces_have_no_behaviour_of_their_own() -> None:
    # Runtime checks are structural: an object with the members conforms, nothing more.
    assert isinstance(SimpleNamespace(acquire=lambda *_: None, snapshot=dict), GpuLedger)
    assert not isinstance(SimpleNamespace(acquire=lambda *_: None), GpuLedger)
    assert asyncio.iscoroutinefunction(GeminiCallLedger.reserve)
    assert not asyncio.iscoroutinefunction(ClaudeCallLedger.reserve)
