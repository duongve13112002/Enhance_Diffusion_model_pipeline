"""CPU-only contracts for staged SDXL service-concurrency qualification."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from test_editor_smoke import _resource_probe, _runtime, _successful_run

import image_correction.editor_concurrency_smoke as concurrency_smoke
import image_correction.editor_smoke as base_smoke
from image_correction.concurrency import ConcurrencySnapshot, ServiceDeadlineError
from image_correction.editor_concurrency_smoke import (
    EditorServiceConcurrencyError,
    run_sdxl_editor_service_concurrency_smoke,
)
from image_correction.editor_contracts import (
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImagePayload,
    ImageRole,
    RawCandidateProvenance,
)
from image_correction.editor_service import EditorBatchObservation, EditorBatchObserver
from image_correction.editor_smoke import GpuBoardSample, load_sdxl_editor_capabilities
from image_correction.local_editor import LocalEditorError
from image_correction.resource_envelope import ResourceInventory


def test_default_service_factory_forwards_the_resource_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    observed: dict[str, object] = {}

    def probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
        raise AssertionError("the forwarding test must not execute the probe")

    def factory(*args: object, **kwargs: object) -> object:
        observed["args"] = args
        observed["kwargs"] = kwargs
        return sentinel

    monkeypatch.setattr(
        concurrency_smoke,
        "editor_service_for_concurrency_qualification_from_settings",
        factory,
    )
    result = concurrency_smoke._default_service_factory(
        object(),
        object(),  # type: ignore[arg-type]
        lambda _observation: None,
        resource_inventory_probe=probe,
    )

    assert result is sentinel
    assert observed["kwargs"]["resource_inventory_probe"] is probe  # type: ignore[index]


def _candidate(request: EditRequest) -> EditorResult:
    descriptor = request.source.descriptor
    candidate_descriptor = ImageDescriptor(
        image_id=f"candidate-{request.request_id}",
        role=ImageRole.CANDIDATE,
        sha256=descriptor.sha256,
        media_type=descriptor.media_type,
        size=descriptor.size,
        byte_count=descriptor.byte_count,
    )
    candidate = ImagePayload(descriptor=candidate_descriptor, data=request.source.data)
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=candidate,
        provenance=RawCandidateProvenance(
            provenance_id=f"provenance-{request.request_id}",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            raw_candidate_image_id=candidate_descriptor.image_id,
            raw_candidate_sha256=candidate_descriptor.sha256,
            raw_candidate_byte_count=candidate_descriptor.byte_count,
            raw_candidate_retained=True,
        ),
    )


class FakeQualificationService:
    def __init__(
        self,
        capabilities: EditorCapabilities,
        observer: EditorBatchObserver,
    ) -> None:
        self.capabilities = capabilities
        self._observer = observer
        self._lock = threading.Lock()
        self._happy_ready = threading.Event()
        self._happy: list[str] = []
        self._closed = False
        self._admitted = 0
        self._completed = 0

    def edit(
        self,
        request: EditRequest,
        *,
        timeout_seconds: float | None = None,
    ) -> EditorResult:
        if request.capabilities != self.capabilities:
            raise LocalEditorError("capability_mismatch", "fixed test failure")
        with self._lock:
            self._admitted += 1
        if request.request_id == "service-deadline":
            raise ServiceDeadlineError("fixed deadline")
        if request.request_id.startswith("service-concurrency-"):
            started = time.monotonic()
            with self._lock:
                self._happy.append(request.request_id)
                if len(self._happy) == 2:
                    self._observer(
                        EditorBatchObservation(
                            slot=0,
                            request_ids=tuple(self._happy),
                            started_monotonic=started,
                            ended_monotonic=time.monotonic(),
                            outcome="completed",
                        )
                    )
                    self._happy_ready.set()
            assert self._happy_ready.wait(timeout=1)
            time.sleep(0.05)
        else:
            started = time.monotonic()
            self._observer(
                EditorBatchObservation(
                    slot=0,
                    request_ids=(request.request_id,),
                    started_monotonic=started,
                    ended_monotonic=time.monotonic(),
                    outcome="completed",
                )
            )
        with self._lock:
            self._completed += 1
        return _candidate(request)

    def snapshot(self) -> ConcurrencySnapshot:
        observed_work = self._admitted > 0
        return ConcurrencySnapshot(
            admitted=self._admitted,
            completed=self._completed,
            rejected=0,
            active_batches=0,
            queue_depth=0,
            worker_count=0,
            max_active_batches=1 if observed_work else 0,
            max_batch_size=2 if observed_work else 0,
        )

    def lifecycle_snapshot(self) -> dict[str, Any]:
        return {
            "ownership": "project_managed",
            "healthy": True,
            "cleanup_verified": True,
            "workers": [
                {
                    "slot": 0,
                    "generation": 2,
                    "generations_reaped": 2,
                    "compute_child_alive": False,
                    "compute_child_reaped": True,
                    "cleanup_verified": True,
                    "healthy": True,
                    "ownership": "test",
                    "exit_reason": "completed",
                    "exit_code": 0,
                    "termination_escalated": False,
                    "io_worker_alive": False,
                }
            ],
        }

    @property
    def model_resident(self) -> bool:
        return False

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self, *, timeout_seconds: float = 5.0) -> None:
        self._closed = True


def _gpu_sample() -> tuple[GpuBoardSample, ...]:
    return (
        GpuBoardSample(
            index=0,
            name="Test GPU",
            memory_total_mib=24_576,
            memory_used_mib=100,
            driver_version="999.1",
        ),
    )


def _run_fake_gate(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[object, Path, Path]:
    resolved, base_output, identity = _successful_run(
        project_tmp,
        monkeypatch,
        output_name="base-qualification",
    )
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(base_smoke, "verify_sdxl_inpaint_snapshot", lambda _paths: snapshot)
    monkeypatch.setattr(
        concurrency_smoke,
        "verify_sdxl_inpaint_snapshot",
        lambda _paths: snapshot,
    )
    output = project_tmp / "runs" / "service-qualification"

    def factory(
        _resolved: object,
        capabilities: EditorCapabilities,
        observer: EditorBatchObserver,
    ) -> FakeQualificationService:
        return FakeQualificationService(capabilities, observer)

    result = run_sdxl_editor_service_concurrency_smoke(
        resolved,
        base_output / "sdxl-editor-qualification.json",
        output,
        service_factory=factory,
        runtime_identity_provider=lambda _backend: identity,
        board_sampler=lambda _backend: _gpu_sample(),
        resource_inventory_probe=_resource_probe,
    )
    assert result.passed and result.concurrent_overlap_observed and result.service_stopped
    return resolved, base_output, output


def test_two_stage_gate_mints_concurrency_only_from_service_report(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_loader = load_sdxl_editor_capabilities
    resolved, base_output, output = _run_fake_gate(project_tmp, monkeypatch)
    base_path = base_output / "sdxl-editor-qualification.json"
    service_path = output / "sdxl-editor-service-concurrency.json"

    base_only = original_loader(
        resolved,
        base_path,
        runtime_identity_provider=lambda _backend: _runtime(),
    )
    qualified = original_loader(
        resolved,
        base_path,
        service_path,
        runtime_identity_provider=lambda _backend: _runtime(),
    )

    assert base_only.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert base_only.concurrency_evidence is None
    assert qualified.concurrency_mode is ConcurrencyMode.MICRO_BATCH
    assert qualified.max_concurrent_requests == 2
    assert qualified.concurrency_evidence is not None
    assert qualified.mask_execution_evidence is not None
    assert (
        qualified.mask_execution_evidence.binding.report_sha256
        == hashlib.sha256(base_path.read_bytes()).hexdigest()
    )
    assert (
        qualified.concurrency_evidence.binding.report_sha256
        == hashlib.sha256(service_path.read_bytes()).hexdigest()
    )
    report = json.loads(service_path.read_bytes())
    assert report["base_report_sha256"] == hashlib.sha256(base_path.read_bytes()).hexdigest()
    assert {frozenset(batch["request_ids"]) for batch in report["batches"]} == {
        frozenset({"service-concurrency-a", "service-concurrency-b"}),
        frozenset({"service-deadline-sibling"}),
    }
    assert {item["request_id"] for item in report["candidates"]} == {
        "service-concurrency-a",
        "service-concurrency-b",
        "service-deadline-sibling",
    }
    assert report["resources"]["service_closed"] is True
    assert report["resources"]["resource_returned"] is True


@pytest.mark.parametrize("mutation", ["base_hash", "candidate", "implementation"])
def test_explicit_invalid_service_evidence_fails_closed_without_capacity_fallback(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    original_loader = load_sdxl_editor_capabilities
    resolved, base_output, output = _run_fake_gate(project_tmp, monkeypatch)
    base_path = base_output / "sdxl-editor-qualification.json"
    service_path = output / "sdxl-editor-service-concurrency.json"
    if mutation == "candidate":
        candidate = next(output.glob("candidate-*.png"))
        candidate.write_bytes(b"changed")
    else:
        report = json.loads(service_path.read_bytes())
        key = "base_report_sha256" if mutation == "base_hash" else "service_implementation_sha256"
        report[key] = "f" * 64
        service_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(EditorServiceConcurrencyError):
        original_loader(
            resolved,
            base_path,
            service_path,
            runtime_identity_provider=lambda _backend: _runtime(),
        )


def test_service_gate_refuses_to_overwrite_existing_output(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, base_output, output = _run_fake_gate(project_tmp, monkeypatch)
    with pytest.raises(EditorServiceConcurrencyError, match="output must be empty"):
        run_sdxl_editor_service_concurrency_smoke(
            resolved,
            base_output / "sdxl-editor-qualification.json",
            output,
            service_factory=lambda *_args: pytest.fail("service must not start"),
            runtime_identity_provider=lambda _backend: _runtime(),
            board_sampler=lambda _backend: _gpu_sample(),
            resource_inventory_probe=_resource_probe,
        )
