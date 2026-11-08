from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import uuid4

import pytest

import image_correction.qwen_smoke as smoke_module
from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import AuditExecutionError
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.qwen_client import OwnedRawResponse, QwenClientError, QwenValidatedResult
from image_correction.qwen_smoke import (
    QwenLiveSmokeError,
    run_qwen_audit_smoke,
    run_qwen_concurrency_smoke,
    run_qwen_image_dependence_smoke,
)
from tests.config_factories import (
    make_execution_settings,
    make_runtime_settings,
    managed_segmentation_settings,
    managed_vision_payload,
    managed_vision_settings,
    verification_settings,
)
from tests.support.bounded_io import bounded_readline
from tests.support.resource_profiles import lease_block

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _dev_vlm() -> Any:
    """Role descriptors of the tracked dev profile; vision requires an explicit vlm block."""
    return load_runtime_settings("configs/dev.yaml", PROJECT_ROOT).settings.vlm


def _png(width: int = 32, height: int = 24) -> bytes:
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, height)


def _resolved(project_tmp: Path):
    root = project_tmp / f"qwen-smoke-{uuid4().hex}"
    root.mkdir()
    return resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="smoke-test",
            segmentation=managed_segmentation_settings(),
            vision=managed_vision_settings(),
            vlm=_dev_vlm(),
        ),
        root,
    )


class FakeSupervisor:
    instances: ClassVar[list[FakeSupervisor]] = []

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.running = False
        self.owned_pid: int | None = None
        self.active_leases = 0
        self.parallel_slots = 2
        self.base_url = "http://127.0.0.1:8080/v1"
        self.stop_count = 0
        self.instances.append(self)

    def __enter__(self) -> FakeSupervisor:
        self.running = True
        self.owned_pid = 123
        return self

    def __exit__(self, *_args: object) -> None:
        self.stop()

    @contextmanager
    def lease(self) -> Any:
        self.active_leases += 1
        try:
            with self:
                yield self
        finally:
            self.active_leases -= 1

    def stop(self) -> None:
        self.stop_count += 1
        self.running = False
        self.owned_pid = None


class FakeClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def request_validated(self, **kwargs: Any) -> QwenValidatedResult[Any]:
        image_id = kwargs["images"][0].manifest.image_id
        subject = "fox" if image_id == "smoke-fox" else "car"
        content = json.dumps({"subject": subject, "dominant_color": "red", "object_count": 1})
        raw = OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage="vision_smoke",
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            utf8_bytes=len(content),
            response_id="fixture",
            model="qwen35-2b",
            finish_reason="stop",
        )
        if self.fail:
            raise QwenClientError(
                "response_validation_failed",
                "redacted",
                raw_responses=(raw,),
            )
        value = kwargs["validator"](json.loads(content))
        return QwenValidatedResult(value=value, raw_responses=(raw,), repaired=False)


class ConcurrentFakeSupervisor:
    instances: ClassVar[list[ConcurrentFakeSupervisor]] = []

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self._lock = threading.Lock()
        self.active_leases = 0
        self.running = False
        self.owned_pid: int | None = None
        self.parallel_slots = 2
        self.base_url = "http://127.0.0.1:8080/v1"
        self.launches = 0
        self.stops = 0
        self.instances.append(self)

    @contextmanager
    def lease(self) -> Any:
        with self._lock:
            if self.active_leases == 0:
                self.running = True
                self.owned_pid = 321
                self.launches += 1
            self.active_leases += 1
        try:
            yield self
        finally:
            with self._lock:
                self.active_leases -= 1
                if self.active_leases == 0:
                    self.running = False
                    self.owned_pid = None
                    self.stops += 1

    def stop(self) -> None:
        assert self.active_leases == 0
        if self.running:
            self.running = False
            self.owned_pid = None
            self.stops += 1


class DelayedStartupSupervisor(ConcurrentFakeSupervisor):
    release_startup = threading.Event()
    startup_entered = threading.Event()

    @contextmanager
    def lease(self) -> Any:
        self.startup_entered.set()
        assert self.release_startup.wait(timeout=2)
        with super().lease() as supervisor:
            yield supervisor


class ConcurrentFakeClient:
    def __init__(self, entered: threading.Barrier, *, fail: bool = False) -> None:
        self._entered = entered
        self._fail = fail
        self.closed = False

    def __enter__(self) -> ConcurrentFakeClient:
        return self

    def __exit__(self, *_args: object) -> None:
        self.closed = True

    def request_validated(self, **kwargs: Any) -> QwenValidatedResult[Any]:
        assert kwargs["images"]
        self._entered.wait(timeout=2)
        content = json.dumps({"image_reviewed": True, "visual_summary": "fixture image"})
        raw = OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage="vision_concurrency_smoke",
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            utf8_bytes=len(content),
            response_id="fixture",
            model="qwen35-2b",
            finish_reason="stop",
        )
        if self._fail:
            raise QwenClientError("service_unavailable", "redacted", raw_responses=(raw,))
        return QwenValidatedResult(
            value=kwargs["validator"](json.loads(content)), raw_responses=(raw,), repaired=False
        )


class FakePool:
    def __init__(self, supervisor: Any) -> None:
        self.supervisors = (supervisor,)
        self.closed = False

    def lease(self) -> Any:
        return self.supervisors[0].lease()

    def stop(self) -> None:
        assert all(item.active_leases == 0 for item in self.supervisors)
        self.closed = True
        for supervisor in self.supervisors:
            supervisor.stop()


class FakeManagedClientPool:
    client_factory: ClassVar[Any] = lambda: FakeClient()

    def __init__(self, _resolved: Any, *, pool: FakePool) -> None:
        self.pool = pool

    @contextmanager
    def session(self, *, stage: str) -> Any:
        assert stage in {"base", "audit"}
        with self.pool.lease() as supervisor, FakeManagedClientPool.client_factory() as client:
            yield SimpleNamespace(supervisor=supervisor, client=client)


def _prepare(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fail: bool = False,
):
    resolved = _resolved(project_tmp)
    image_dir = resolved.project_paths.root / "runs" / "inputs"
    image_dir.mkdir(parents=True)
    (image_dir / "fox.png").write_bytes(_png())
    (image_dir / "car.png").write_bytes(_png())
    FakeSupervisor.instances.clear()
    supervisor = FakeSupervisor()
    pool = FakePool(supervisor)
    FakeManagedClientPool.client_factory = lambda: FakeClient(fail=fail)
    monkeypatch.setattr(smoke_module, "managed_qwen_supervisor_pool", lambda _resolved: pool)
    monkeypatch.setattr(
        smoke_module,
        "ManagedQwenClientPool",
        FakeManagedClientPool,
    )
    monkeypatch.setattr(
        smoke_module,
        "_resource_sample",
        lambda pid, _gpus: {
            "process_running": pid is not None,
            "process_rss_bytes": 10 if pid is not None else None,
            "board_gpu_memory": [],
        },
    )
    return resolved


def test_image_dependence_smoke_persists_evidence_and_stops(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _prepare(project_tmp, monkeypatch)

    result = run_qwen_image_dependence_smoke(
        resolved,
        fox_image="runs/inputs/fox.png",
        car_image="runs/inputs/car.png",
        output_directory="runs/output",
    )

    assert result.passed
    assert [item.subject for item in result.observations] == ["fox", "car"]
    assert result.service_stopped
    assert json.loads(result.evidence_path.read_text(encoding="utf-8"))["service_stopped"] is True
    assert FakeSupervisor.instances[0].stop_count >= 1


def test_image_dependence_failure_retains_raw_response_and_stops(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _prepare(project_tmp, monkeypatch, fail=True)

    with pytest.raises(QwenLiveSmokeError, match="response_validation_failed"):
        run_qwen_image_dependence_smoke(
            resolved,
            fox_image="runs/inputs/fox.png",
            car_image="runs/inputs/car.png",
            output_directory="runs/output",
        )

    evidence = json.loads(
        (resolved.project_paths.root / "runs/output/qwen-image-dependence-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["responses"][0]["content"]
    assert evidence["service_stopped"] is True
    assert not FakeSupervisor.instances[0].running


def test_concurrency_smoke_proves_shared_leases_request_overlap_and_cleanup(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(project_tmp)
    image_dir = resolved.project_paths.root / "runs" / "inputs"
    image_dir.mkdir(parents=True)
    (image_dir / "first.png").write_bytes(_png())
    (image_dir / "second.png").write_bytes(_png())
    ConcurrentFakeSupervisor.instances.clear()
    request_barrier = threading.Barrier(2)
    pool = FakePool(ConcurrentFakeSupervisor())
    FakeManagedClientPool.client_factory = lambda: ConcurrentFakeClient(request_barrier)
    monkeypatch.setattr(
        smoke_module,
        "managed_qwen_supervisor_pool",
        lambda _resolved: pool,
    )
    monkeypatch.setattr(
        smoke_module,
        "ManagedQwenClientPool",
        FakeManagedClientPool,
    )
    monkeypatch.setattr(
        smoke_module,
        "_resource_sample",
        lambda pid, _gpus: {
            "process_running": pid is not None,
            "process_rss_bytes": 10 if pid is not None else None,
            "board_gpu_memory": [],
        },
    )

    result = run_qwen_concurrency_smoke(
        resolved,
        first_image="runs/inputs/first.png",
        second_image="runs/inputs/second.png",
        output_directory="runs/concurrency-output",
    )

    assert result.passed
    assert result.parallel_slots == 2
    assert result.overlap_seconds > 0
    assert result.service_stopped
    supervisor = ConcurrentFakeSupervisor.instances[0]
    assert supervisor.launches == 1
    assert supervisor.stops == 1
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["max_active_leases"] == 2
    assert evidence["request_time_overlap_observed"] is True
    assert evidence["gpu_kernel_concurrency_claimed"] is False
    assert all(call["result_bound"] for call in evidence["calls"])
    assert "fixture image" not in result.evidence_path.read_text(encoding="utf-8")


def test_concurrency_smoke_failure_aborts_waiters_and_stops_shared_server(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(project_tmp)
    image_dir = resolved.project_paths.root / "runs" / "inputs"
    image_dir.mkdir(parents=True)
    (image_dir / "first.png").write_bytes(_png())
    (image_dir / "second.png").write_bytes(_png())
    ConcurrentFakeSupervisor.instances.clear()
    pool = FakePool(ConcurrentFakeSupervisor())
    FakeManagedClientPool.client_factory = lambda: ConcurrentFakeClient(
        threading.Barrier(2), fail=True
    )
    monkeypatch.setattr(
        smoke_module,
        "managed_qwen_supervisor_pool",
        lambda _resolved: pool,
    )
    monkeypatch.setattr(
        smoke_module,
        "ManagedQwenClientPool",
        FakeManagedClientPool,
    )
    monkeypatch.setattr(smoke_module, "_resource_sample", lambda _pid, _gpus: {})

    with pytest.raises(QwenLiveSmokeError, match="concurrency call failed"):
        run_qwen_concurrency_smoke(
            resolved,
            first_image="runs/inputs/first.png",
            second_image="runs/inputs/second.png",
            output_directory="runs/concurrency-failure",
        )

    assert not ConcurrentFakeSupervisor.instances[0].running
    evidence = json.loads(
        (
            resolved.project_paths.root
            / "runs/concurrency-failure/qwen-concurrency-smoke-failure.json"
        ).read_text(encoding="utf-8")
    )
    assert evidence["service_stopped"] is True


def test_concurrency_smoke_uses_startup_budget_beyond_old_short_barrier(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / f"qwen-delayed-startup-{uuid4().hex}"
    root.mkdir()
    settings = RuntimeSettings.model_validate(
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model", timeout_seconds=2.0),
            "execution": make_execution_settings(),
            "profile": "delayed-startup",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": _dev_vlm().model_dump(mode="python"),
            "vision": managed_vision_payload()
            | {
                "startup_timeout_seconds": 31.0,
                "request_timeout_seconds": 2.0,
                "gpu_lease": lease_block(directory="./.tmp/gpu-leases", timeout_seconds=30.0),
            },
            "service_profile": None,
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
        }
    )
    resolved = resolve_runtime_settings(settings, root)
    image_dir = resolved.project_paths.root / "runs" / "inputs"
    image_dir.mkdir(parents=True)
    (image_dir / "first.png").write_bytes(_png())
    (image_dir / "second.png").write_bytes(_png())
    DelayedStartupSupervisor.instances.clear()
    DelayedStartupSupervisor.release_startup.clear()
    DelayedStartupSupervisor.startup_entered.clear()
    observed_timeouts: list[float] = []
    real_barrier = threading.Barrier

    class RecordingBarrier:
        def __init__(self, parties: int) -> None:
            self._barrier = real_barrier(parties)

        def wait(self, timeout: float | None = None) -> int:
            assert timeout is not None
            observed_timeouts.append(timeout)
            return self._barrier.wait(timeout=timeout)

        def abort(self) -> None:
            self._barrier.abort()

    request_barrier = real_barrier(2)
    pool = FakePool(DelayedStartupSupervisor())
    FakeManagedClientPool.client_factory = lambda: ConcurrentFakeClient(request_barrier)
    monkeypatch.setattr(
        smoke_module,
        "managed_qwen_supervisor_pool",
        lambda _resolved: pool,
    )
    monkeypatch.setattr(
        smoke_module,
        "ManagedQwenClientPool",
        FakeManagedClientPool,
    )
    monkeypatch.setattr(smoke_module.threading, "Barrier", RecordingBarrier)
    monkeypatch.setattr(smoke_module, "_resource_sample", lambda _pid, _gpus: {})
    outcome: list[object] = []

    runner = threading.Thread(
        target=lambda: outcome.append(
            run_qwen_concurrency_smoke(
                resolved,
                first_image="runs/inputs/first.png",
                second_image="runs/inputs/second.png",
                output_directory="runs/concurrency-output",
            )
        )
    )
    runner.start()
    assert DelayedStartupSupervisor.startup_entered.wait(timeout=2)
    DelayedStartupSupervisor.release_startup.set()
    runner.join(timeout=5)

    assert not runner.is_alive()
    assert len(outcome) == 1
    assert all(timeout == 36.0 for timeout in observed_timeouts)
    assert smoke_module._concurrency_timeout_bounds(settings.vision) == (36.0, 2.0, 38.0)


def _audit_plan(invocation: Any) -> AuditPlan:
    return AuditPlan.validate_payload(
        {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": "req_1",
                    "kind": "entity",
                    "text": "fox",
                    "source": {
                        "kind": "user_prompt",
                        "ref": "original_prompt",
                        "span": "A fox.",
                    },
                    "depends_on": [],
                    "status": "satisfied",
                    "evidence": "A fox is visible.",
                    "observation_type": "visible",
                }
            ],
            "entities": [
                {
                    "id": "ent_1",
                    "description": "fox",
                    "visibility": "visible",
                    "box_xyxy_norm": None,
                }
            ],
            "knowledge_decisions": [],
            "regions": [],
            "edits": [],
            "retrieval_requests": [],
            "recommendation": "unchanged",
            "open_questions": [],
            "coverage_notes": "The one requested entity is visible.",
        },
        context=invocation.validation_context(),
    )


def test_audit_smoke_builds_request_persists_plan_and_stops(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _prepare(project_tmp, monkeypatch)

    class FakeAuditService:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        def audit(self, invocation: Any) -> Any:
            return SimpleNamespace(
                plan=_audit_plan(invocation),
                prompt=SimpleNamespace(templates=()),
                raw_response_artifacts=(),
            )

    monkeypatch.setattr(smoke_module, "QwenAuditService", FakeAuditService)
    monkeypatch.setattr(smoke_module, "VlmPromptRenderer", lambda _root: object())

    result = run_qwen_audit_smoke(
        resolved,
        source_image="runs/inputs/fox.png",
        original_prompt="A fox.",
        output_directory="runs/audit-output",
    )

    assert result.passed
    assert result.recommendation == "unchanged"
    assert result.requirement_count == 1
    assert result.service_stopped
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["plan"]["requirements"][0]["source"]["ref"] == "original_prompt"


def test_audit_smoke_failure_stops_and_reports_retained_artifacts(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _prepare(project_tmp, monkeypatch)

    class FailingAuditService:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        def audit(self, _invocation: Any) -> Any:
            raise AuditExecutionError("response_validation_failed")

    monkeypatch.setattr(smoke_module, "QwenAuditService", FailingAuditService)
    monkeypatch.setattr(smoke_module, "VlmPromptRenderer", lambda _root: object())

    with pytest.raises(QwenLiveSmokeError, match="response_validation_failed"):
        run_qwen_audit_smoke(
            resolved,
            source_image="runs/inputs/fox.png",
            original_prompt="A fox.",
            output_directory="runs/audit-output",
        )

    evidence = json.loads(
        (resolved.project_paths.root / "runs/audit-output/qwen-audit-smoke-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["raw_response_artifact_count"] == 0
    assert evidence["service_stopped"] is True
    assert not FakeSupervisor.instances[0].running


def test_resource_helpers_parse_gpu_samples_and_current_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke_module.shutil, "which", lambda _name: "nvidia-smi")
    monkeypatch.setattr(
        smoke_module.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=(
                "0, Test GPU, 8192, 1234, 600.1\n1, Other GPU, 24576, 50, 600.1\ninvalid row\n"
            ),
        ),
    )

    snapshot = smoke_module._gpu_memory_snapshot((0,))
    sample = smoke_module._resource_sample(0, (0,))

    assert snapshot == [
        {
            "index": 0,
            "name": "Test GPU",
            "memory_total_mib": 8192,
            "memory_used_mib": 1234,
            "driver_version": "600.1",
        }
    ]
    assert sample["process_running"] is False
    assert (
        smoke_module._maximum_gpu_sample(
            [{"board_gpu_memory": snapshot}, {"board_gpu_memory": "invalid"}]
        )
        == 1234
    )
    assert smoke_module._maximum_sample([{"rss": None}, {"rss": 10}, {"rss": 20}], "rss") == 20
    assert smoke_module._process_rss_bytes(os.getpid()) is not None


@pytest.mark.skipif(os.name != "nt", reason="Windows ctypes RSS concurrency regression")
def test_process_rss_sampler_is_safe_across_concurrent_monitors() -> None:
    barrier = threading.Barrier(9)
    samples: list[int | None] = []
    errors: list[BaseException] = []

    def sample() -> None:
        try:
            barrier.wait(timeout=2)
            samples.extend(smoke_module._process_rss_bytes(os.getpid()) for _ in range(25))
        except BaseException as error:
            errors.append(error)

    workers = [threading.Thread(target=sample) for _ in range(8)]
    for worker in workers:
        worker.start()
    barrier.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=5)

    assert not any(worker.is_alive() for worker in workers)
    assert not errors
    assert len(samples) == 200
    assert all(isinstance(value, int) and value > 0 for value in samples)


def test_resource_and_png_helpers_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke_module.shutil, "which", lambda _name: None)
    assert smoke_module._gpu_memory_snapshot((0,)) == []
    assert smoke_module._gpu_memory_snapshot(()) == []
    assert smoke_module._maximum_gpu_sample([]) is None
    assert smoke_module._maximum_sample([], "missing") is None

    with pytest.raises(QwenLiveSmokeError, match="valid PNG"):
        smoke_module._png_dimensions(b"not-png")
    with pytest.raises(QwenLiveSmokeError, match="dimensions"):
        smoke_module._png_dimensions(_png(0, 1))


def test_process_rss_returns_none_when_windows_loader_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke_module.os, "name", "nt")
    monkeypatch.delattr(smoke_module.ctypes, "windll", raising=False)

    assert smoke_module._process_rss_bytes(os.getpid()) is None


@pytest.mark.skipif(os.name != "nt", reason="Windows process API regression test")
def test_windows_rss_sampler_observes_committed_child_allocation() -> None:
    child_code = "\n".join(
        (
            "import sys",
            "print('ready', flush=True)",
            "sys.stdin.readline()",
            "payload = bytearray(32 * 1024 * 1024)",
            "for index in range(0, len(payload), 4096): payload[index] = 1",
            "print('allocated', flush=True)",
            "sys.stdin.readline()",
        )
    )
    child_executable = getattr(sys, "_base_executable", sys.executable)
    child = subprocess.Popen(
        (child_executable, "-c", child_code),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdin is not None
        assert bounded_readline(child.stdout, what="the child's ready line").strip() == "ready"
        before = smoke_module._process_rss_bytes(child.pid)
        assert before is not None
        child.stdin.write("allocate\n")
        child.stdin.flush()
        assert bounded_readline(child.stdout, what="the child's allocated line").strip() == (
            "allocated"
        )
        after = smoke_module._process_rss_bytes(child.pid)
        assert after is not None
        assert after >= before + (16 * 1024 * 1024)
        child.stdin.write("exit\n")
        child.stdin.flush()
        assert child.wait(timeout=5) == 0
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
