from __future__ import annotations

import hashlib
import json
import os
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import uuid4

import pytest

import image_correction.qwen_smoke as smoke_module
from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import AuditExecutionError
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.qwen_client import OwnedRawResponse, QwenClientError, QwenValidatedResult
from image_correction.qwen_smoke import (
    QwenLiveSmokeError,
    run_qwen_audit_smoke,
    run_qwen_image_dependence_smoke,
)


def _png(width: int = 32, height: int = 24) -> bytes:
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, height)


def _resolved(project_tmp: Path):
    root = project_tmp / f"qwen-smoke-{uuid4().hex}"
    root.mkdir()
    return resolve_runtime_settings(RuntimeSettings(profile="smoke-test"), root)


class FakeSupervisor:
    instances: ClassVar[list[FakeSupervisor]] = []

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.running = False
        self.owned_pid: int | None = None
        self.stop_count = 0
        self.instances.append(self)

    def __enter__(self) -> FakeSupervisor:
        self.running = True
        self.owned_pid = 123
        return self

    def __exit__(self, *_args: object) -> None:
        self.stop()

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
    monkeypatch.setattr(smoke_module, "QwenServerSupervisor", FakeSupervisor)
    monkeypatch.setattr(smoke_module, "managed_qwen_server_config", lambda _resolved: None)
    monkeypatch.setattr(
        smoke_module,
        "qwen_client_from_settings",
        lambda _resolved: FakeClient(fail=fail),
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
    assert json.loads(result.evidence_path.read_text())["service_stopped"] is True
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
        (resolved.project_paths.root / "runs/output/qwen-image-dependence-failure.json").read_text()
    )
    assert evidence["responses"][0]["content"]
    assert evidence["service_stopped"] is True
    assert not FakeSupervisor.instances[0].running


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
    evidence = json.loads(result.evidence_path.read_text())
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
        (
            resolved.project_paths.root / "runs/audit-output/qwen-audit-smoke-failure.json"
        ).read_text()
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
