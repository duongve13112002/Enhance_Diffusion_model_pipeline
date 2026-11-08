"""CPU-only doubles for the explicit SAM 3 live smoke harness."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import threading
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image

import image_correction.sam3_smoke as smoke_module
from image_correction.concurrency import ConcurrencySnapshot
from image_correction.config import resolve_runtime_settings
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamProvenance,
    SamQuery,
    SamQueryResult,
    SamRequest,
    SamResponse,
    SamWorkItem,
)
from image_correction.sam3_smoke import Sam3LiveSmokeError, run_sam3_live_smoke
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)


def _png(color: str) -> bytes:
    image = Image.new("RGB", (8, 6), color)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def _mask() -> bytes:
    image = Image.new("L", (8, 6), 255)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def _candidate(query_id: str, *, suffix: str = "candidate") -> SamCandidate:
    mask = _mask()
    digest = hashlib.sha256(mask).hexdigest()
    return SamCandidate(
        candidate_id=f"{query_id}-{suffix}",
        query_id=query_id,
        score=0.9,
        box=PixelBox(x0=0, y0=0, x1=8, y1=6),
        area_pixels=48,
        mask_png_base64=base64.b64encode(mask).decode("ascii"),
        mask_sha256=digest,
    )


class _FakeService:
    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail
        self._concurrent = threading.Barrier(2)
        self.closed = 0
        self.calls: list[str] = []

    def segment(self, item: SamWorkItem) -> SamResponse:
        self.calls.append(item.request.request_id)
        if self._fail:
            raise RuntimeError("synthetic runtime failure")
        if item.request.request_id.startswith("sam3-smoke-concurrent-"):
            self._concurrent.wait(timeout=2)
        query = item.request.queries[0]
        if query.query_id == "car-absent":
            result = SamQueryResult(query_id=query.query_id, status="not_detected")
        elif query.query_id == "red-mug-multi":
            result = SamQueryResult(
                query_id=query.query_id,
                status="detected",
                candidates=(
                    _candidate(query.query_id),
                    _candidate(query.query_id, suffix="second"),
                ),
            )
        else:
            result = SamQueryResult(
                query_id=query.query_id,
                status="detected",
                candidates=(_candidate(query.query_id),),
            )
        return SamResponse(
            request_id=item.request.request_id,
            image_id=item.request.image_id,
            results=(result,),
            provenance=SamProvenance(
                tf32={
                    "requested_allow_tf32": False,
                    "cuda_matmul_allow_tf32": False,
                    "cudnn_allow_tf32": False,
                    "cuda_matmul_fp32_tf32": False,
                    "cpu_mkldnn_untouched": True,
                },
                model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
                transformers_version="5.17.0",
                device="cpu",
                dtype="float32",
            ),
        )

    def snapshot(self) -> ConcurrencySnapshot:
        return ConcurrencySnapshot(
            admitted=len(self.calls),
            completed=len(self.calls),
            rejected=0,
            active_batches=0,
            queue_depth=0,
            worker_count=0,
            max_active_batches=0,
            max_batch_size=2,
        )

    def close(self, *, timeout_seconds: float = 5.0) -> None:
        assert timeout_seconds > 0
        self.closed += 1

    def lifecycle_snapshot(self) -> dict[str, object]:
        # Explicit fixture evidence only; this class never performs model inference.
        return {"cleanup_verified": self.closed > 0, "ownership": "test_double"}


class _LeakingFakeService(_FakeService):
    def snapshot(self) -> ConcurrencySnapshot:
        snapshot = super().snapshot()
        return ConcurrencySnapshot(
            admitted=snapshot.admitted,
            completed=snapshot.completed,
            rejected=snapshot.rejected,
            active_batches=0,
            queue_depth=0,
            worker_count=1,
            max_active_batches=snapshot.max_active_batches,
            max_batch_size=snapshot.max_batch_size,
        )


def _resolved(project_tmp: Path) -> object:
    root = project_tmp / "sam3-smoke-root"
    root.mkdir(exist_ok=True)
    return resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="sam3-smoke",
            segmentation=managed_segmentation_settings(),
        ),
        root,
    )


def _fixtures(resolved: object) -> Path:
    root = resolved.project_paths.root  # type: ignore[attr-defined]
    fixture_root = root / "runs" / "sam3-fixtures"
    fixture_root.mkdir(parents=True, exist_ok=True)
    for index, case in enumerate(smoke_module.sam3_smoke_cases()):
        (fixture_root / case.filename).write_bytes(_png(f"#{index:06x}"))
    return fixture_root


def test_smoke_matrix_uses_approved_generated_fixture_cases() -> None:
    matrix = [
        (case.name, case.filename, case.query.text, case.query.box_labels, case.query.selection)
        for case in smoke_module.sam3_smoke_cases()
    ]

    assert matrix == [
        ("red_ceramic_mug_text", "mugs-edge-multi.png", "red ceramic mug", (), "all"),
        ("left_saucepan_positive_box", "pots-boxes.png", None, (1,), "all"),
        (
            "cooking_pot_negative_oven_handle",
            "pots-boxes.png",
            "cooking pot",
            (0,),
            "all",
        ),
        (
            "red_ceramic_mug_multi_instance",
            "mugs-edge-multi.png",
            "red ceramic mug",
            (),
            "all",
        ),
        ("car_absent_meadow", "meadow-negative.png", "car", (), "all"),
        ("orange_cat_occlusion", "cat-occlusion.png", "orange cat", (), "all"),
    ]
    positive = smoke_module.sam3_smoke_cases()[1].query.boxes[0]
    negative = smoke_module.sam3_smoke_cases()[2].query.boxes[0]
    assert (positive.x0, positive.y0, positive.x1, positive.y1) == (0.02, 0.47, 0.44, 0.78)
    assert (negative.x0, negative.y0, negative.x1, negative.y1) == (0.28, 0.05, 0.73, 0.14)


def test_live_smoke_records_cases_concurrency_and_cleanup(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(project_tmp)
    fixtures = _fixtures(resolved)
    service = _FakeService()
    output_directory = f"runs/sam3-output-{uuid4().hex}"
    monkeypatch.setattr(
        smoke_module,
        "_resource_sample",
        lambda _pid, _gpu_ids: {
            "process_running": True,
            "process_rss_bytes": 12,
            "board_gpu_memory": [{"memory_used_mib": 34}],
        },
    )

    result = run_sam3_live_smoke(
        resolved,
        fixture_directory=fixtures.relative_to(resolved.project_paths.root),
        output_directory=output_directory,
        resource_cadence_seconds=0.4,
        service_factory=lambda _resolved: service,
    )

    assert result.passed
    # A cadence above the former 0.25 s source cap is a caller value and is recorded as given.
    written = json.loads(
        (resolved.project_paths.root / output_directory / "sam3-live-smoke.json").read_text("utf-8")
    )
    assert written["resource_monitor"]["cadence_seconds"] == 0.4
    assert result.case_count == 7
    assert result.concurrent_overlap_observed
    assert result.service_stopped
    assert service.closed == 1
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["private_input_persisted"] is False
    assert evidence["cached_feature_behavior"]["observable"] is False
    assert evidence["scheduler"]["max_batch_size"] == 2
    assert evidence["peak_process_rss_bytes"] == 12
    assert evidence["peak_board_gpu_used_mib"] == 34
    assert evidence["total_wall_seconds"] >= 0
    assert evidence["concurrent_pair_seconds"] is not None
    assert evidence["resource_monitor"]["sample_count"] >= 1
    assert evidence["resource_monitor"]["thread_exited"] is True
    assert "mugs-edge-multi.png" not in result.evidence_path.read_text(encoding="utf-8")


def test_live_smoke_writes_redacted_failure_and_closes_service(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixtures = _fixtures(resolved)
    service = _FakeService(fail=True)
    output_directory = f"runs/sam3-failure-{uuid4().hex}"

    with pytest.raises(Sam3LiveSmokeError, match="failed"):
        run_sam3_live_smoke(
            resolved,
            fixture_directory=fixtures.relative_to(resolved.project_paths.root),
            output_directory=output_directory,
            resource_cadence_seconds=0.2,
            service_factory=lambda _resolved: service,
        )

    assert service.closed == 1
    evidence = json.loads(
        (resolved.project_paths.root / output_directory / "sam3-live-smoke-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["passed"] is False
    assert evidence["private_input_persisted"] is False
    assert evidence["resource_monitor"]["thread_exited"] is True
    assert "synthetic runtime failure" not in json.dumps(evidence)


def test_live_smoke_rejects_missing_project_local_fixture(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    output_directory = f"runs/sam3-output-{uuid4().hex}"

    with pytest.raises(Sam3LiveSmokeError, match="fixture"):
        run_sam3_live_smoke(
            resolved,
            fixture_directory="runs/missing-fixtures",
            output_directory=output_directory,
            resource_cadence_seconds=0.2,
            service_factory=lambda _resolved: _FakeService(),
        )


def test_live_smoke_fixture_loader_enforces_pixel_cap(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixture_root = _fixtures(resolved)
    with pytest.raises(Sam3LiveSmokeError, match="readable image"):
        smoke_module._load_case(
            fixture_root,
            smoke_module.sam3_smoke_cases()[0],
            2.0,
            47,
        )


def test_live_smoke_fails_when_workers_remain_after_close(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixtures = _fixtures(resolved)
    service = _LeakingFakeService()
    output_directory = f"runs/sam3-leaking-{uuid4().hex}"

    with pytest.raises(Sam3LiveSmokeError, match="workers remained"):
        run_sam3_live_smoke(
            resolved,
            fixture_directory=fixtures.relative_to(resolved.project_paths.root),
            output_directory=output_directory,
            resource_cadence_seconds=0.2,
            service_factory=lambda _resolved: service,
        )

    assert service.closed == 1
    evidence = json.loads(
        (resolved.project_paths.root / output_directory / "sam3-live-smoke-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["service_stopped"] is False


def test_resource_monitor_samples_during_work_and_joins_deterministically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sampled = threading.Event()

    def sample(_pid: int, _gpu_ids: tuple[int, ...]) -> dict[str, object]:
        sampled.set()
        return {"process_running": True, "process_rss_bytes": 10, "board_gpu_memory": []}

    monkeypatch.setattr(smoke_module, "_resource_sample", sample)
    monitor = smoke_module._ResourceMonitor(123, (0,), cadence_seconds=0.1)
    monitor.start()
    assert sampled.wait(timeout=2)
    monitor.stop()

    assert monitor.stopped
    assert len(monitor.samples) >= 1


def test_resource_monitor_rejects_invalid_cadence_and_duplicate_start() -> None:
    for invalid in (0, -0.1, math.nan, math.inf, True, "0.2"):
        with pytest.raises(ValueError, match="cadence"):
            smoke_module._ResourceMonitor(123, (), cadence_seconds=invalid)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        smoke_module._ResourceMonitor(123, ())  # type: ignore[call-arg]
    # No source ceiling: one second, above the former 0.25 s cap, is a valid caller value.
    assert smoke_module._ResourceMonitor(123, (), cadence_seconds=1.0).cadence_seconds == 1.0

    monitor = smoke_module._ResourceMonitor(123, (), cadence_seconds=0.1)
    monitor.start()
    try:
        with pytest.raises(RuntimeError, match="already running"):
            monitor.start()
    finally:
        monitor.stop()


@pytest.mark.parametrize(
    ("request_timeout", "service_deadline", "expected_bound"),
    [(180.0, 120.0, 122.0), (80.0, 120.0, 82.0)],
)
def test_compatible_pair_uses_shared_request_bound_for_cold_start_without_sleep(
    monkeypatch: pytest.MonkeyPatch,
    request_timeout: float,
    service_deadline: float,
    expected_bound: float,
) -> None:
    clock = [100.0]
    joins: list[float] = []
    barriers: list[float] = []

    class FakeBarrier:
        def __init__(self, count: int) -> None:
            assert count == 3

        def wait(self, *, timeout: float) -> None:
            barriers.append(timeout)

    class FakeThread:
        def __init__(self, *, target: object, args: tuple[int]) -> None:
            self.target = target
            self.args = args

        def start(self) -> None:
            pass

        def join(self, *, timeout: float) -> None:
            joins.append(timeout)
            self.target(*self.args)
            if self.args == (1,):
                clock[0] += 45.0

        def is_alive(self) -> bool:
            return False

    service = _FakeService()
    service.config = SimpleNamespace(end_to_end_deadline_seconds=service_deadline)
    service._concurrent = SimpleNamespace(wait=lambda **_: None)
    data = _png("white")
    source = SamWorkItem(
        request=SamRequest(
            request_id="cold-start",
            image_id="image",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=8,
            image_height=6,
            queries=(
                SamQuery(
                    query_id="cup",
                    text="cup",
                    max_candidates=32,
                ),
            ),
            timeout_seconds=request_timeout,
        ),
        image_bytes=data,
    )
    monkeypatch.setattr(
        smoke_module, "threading", SimpleNamespace(Thread=FakeThread, Barrier=FakeBarrier)
    )
    monkeypatch.setattr(smoke_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    summaries, elapsed = smoke_module._run_compatible_pair(service, source)

    assert joins == [expected_bound, expected_bound - 45.0]
    assert all(0 < bound <= expected_bound for bound in barriers)
    assert summaries[0]["wait_bound_seconds"] == expected_bound
    assert summaries[0]["request_deadline_seconds"] == expected_bound - 2.0
    assert elapsed == 45.0


def test_resource_sampler_sums_owned_members_once_without_publishing_pids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        smoke_module,
        "_resource_sample",
        lambda *_: {
            "process_rss_bytes": 10,
            "board_gpu_memory": [],
        },
    )
    rss_calls: list[int] = []

    def rss(pid: int) -> int:
        rss_calls.append(pid)
        return {101: 4 * 1024 * 1024, 102: 40 * 1024 * 1024}[pid]

    monkeypatch.setattr(smoke_module, "_process_rss_bytes", rss)
    sample = smoke_module._sample_owned_resources(1, (), (101, 102, 102))
    assert rss_calls == [101, 102]
    assert sample["compute_children_rss_bytes"] == 44 * 1024 * 1024
    assert sample["parent_and_compute_rss_bytes"] == 44 * 1024 * 1024 + 10
    assert sample["compute_children_observed"] == 2
    assert sample["compute_children_running"] == 2
    assert "pid" not in repr(sample).lower()
