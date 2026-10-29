"""CPU fake-transport integration tests for the Qwen audit application service."""

from __future__ import annotations

import hashlib
import json
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.contracts import CorrectionRequest
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import LocalImageAttachment, QwenClient
from image_correction.qwen_service import QwenServerSupervisor
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.config_factories import make_qwen_server_config

PNG = b"\x89PNG\r\n\x1a\n" + b"integration-image"


class FakeTransport:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.closed = False

    def create_completion(self, **_kwargs: Any) -> dict[str, Any]:
        return self.response

    def close(self) -> None:
        self.closed = True


def request_and_source(
    root: Path, request_id: str = "audit-1"
) -> tuple[CorrectionRequest, LocalImageAttachment]:
    image = root / "runs" / request_id / "source.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(PNG)
    digest = hashlib.sha256(PNG).hexdigest()
    request = CorrectionRequest(
        request_id=request_id,
        original_prompt="a red fox",
        enhanced_prompt="cinematic fox detail",
        source_image_id="source-1",
        source_sha256=digest,
        source_size={"width": 64, "height": 64},
        user_selections={},
        explicit_reference_ids=[],
        policy={"max_extra_vlm_calls": 0},
        provider_profile_id="test",
        output_dir=f"runs/{request_id}",
        upstream_metadata={"generator": "fixture", "private_url": "internal-marker"},
    )
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id="source-1",
            sha256=digest,
            width=64,
            height=64,
        ),
        image,
    )
    return request, attachment


def valid_no_op_plan() -> dict[str, Any]:
    return {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "entity",
                "text": "A red fox is present",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "a red fox",
                },
                "depends_on": [],
                "status": "satisfied",
                "evidence": "A red fox is visible.",
                "observation_type": "visible",
            }
        ],
        "entities": [
            {
                "id": "e1",
                "description": "The visible red fox",
                "visibility": "visible",
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            }
        ],
        "knowledge_decisions": [],
        "regions": [],
        "edits": [],
        "retrieval_requests": [],
        "recommendation": "unchanged",
        "open_questions": [],
        "coverage_notes": "The requested fox is present and needs no edit.",
    }


def service(
    root: Path,
    transport: FakeTransport,
    events: list[str],
) -> QwenAuditService:
    @contextmanager
    def service_context() -> Iterator[object]:
        events.append("start")
        try:
            yield object()
        finally:
            events.append("stop")

    @contextmanager
    def client_context() -> Iterator[QwenClient]:
        with QwenClient(
            project_root=root,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1",
                expected_model="qwen35-2b",
            ),
            transport=transport,
        ) as client:
            yield client

    return QwenAuditService(
        paths=ProjectPaths(root),
        renderer=VlmPromptRenderer(Path(__file__).resolve().parents[2]),
        client_context=client_context,
        service_context=service_context,
        protocol="full_audit_plan_v06",
    )


def response(content: str) -> dict[str, Any]:
    return {
        "id": "completion-1",
        "model": "qwen35-2b",
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
    }


def test_audit_service_validates_persists_and_stops(project_tmp: Path) -> None:
    root = project_tmp / f"audit-service-{uuid4().hex}"
    root.mkdir()
    request, source = request_and_source(root)
    transport = FakeTransport(response(json.dumps(valid_no_op_plan())))
    events: list[str] = []

    result = service(root, transport, events).audit(
        AuditInvocation(
            request=request, source_image=source, change_kind_ceiling=UNGATED_CHANGE_KINDS
        )
    )

    assert result.plan.recommendation == "unchanged"
    assert len(result.raw_response_artifacts) == 1
    artifact = result.raw_response_artifacts[0]
    assert (root / artifact.relative_path).is_file()
    assert result.qwen_live_receipt is not None
    assert result.qwen_live_receipt.request_id == request.request_id
    assert result.qwen_live_receipt.model_id == "qwen35-2b"
    assert result.qwen_live_receipt.plan_sha256 == canonical_plan_sha256(result.plan)
    assert result.qwen_live_receipt.response_sha256 == artifact.sha256
    assert result.qwen_live_receipt.response_artifact_relative_path == artifact.relative_path
    assert events == ["start", "stop"]
    assert transport.closed
    assert "cinematic fox detail" in result.prompt.user_text
    assert "internal-marker" not in result.prompt.user_text


def test_invalid_plan_is_retained_and_service_stops(project_tmp: Path) -> None:
    root = project_tmp / f"audit-error-{uuid4().hex}"
    root.mkdir()
    request, source = request_and_source(root)
    transport = FakeTransport(response('{"schema_version":"0.5"}'))
    events: list[str] = []

    with pytest.raises(AuditExecutionError) as captured:
        service(root, transport, events).audit(
            AuditInvocation(
                request=request, source_image=source, change_kind_ceiling=UNGATED_CHANGE_KINDS
            )
        )

    assert captured.value.code == "response_validation_failed"
    assert len(captured.value.artifacts) == 1
    assert events == ["start", "stop"]
    assert transport.closed


def test_invocation_binds_source_identity_and_reference_allowlist(
    project_tmp: Path,
) -> None:
    root = project_tmp / f"audit-input-{uuid4().hex}"
    root.mkdir()
    request, source = request_and_source(root)
    wrong = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id="other-source",
            sha256=source.manifest.sha256,
            width=64,
            height=64,
        ),
        source.path,
    )
    with pytest.raises(ValueError, match="does not match"):
        AuditInvocation(
            request=request, source_image=wrong, change_kind_ceiling=UNGATED_CHANGE_KINDS
        )


def test_invocation_rejects_untrusted_reference_and_candidate_bindings(
    project_tmp: Path,
) -> None:
    root = project_tmp / f"audit-bindings-{uuid4().hex}"
    root.mkdir()
    request, source = request_and_source(root)
    wrongly_labeled_source = LocalImageAttachment(
        ImageManifestEntry(
            label="REFERENCE:source-1",
            image_id="source-1",
            sha256=source.manifest.sha256,
            width=64,
            height=64,
        ),
        source.path,
    )
    with pytest.raises(ValueError, match="SOURCE label"):
        AuditInvocation(
            request=request,
            source_image=wrongly_labeled_source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
        )

    reference = LocalImageAttachment(
        ImageManifestEntry(
            label="REFERENCE:ref-1",
            image_id="ref-1",
            sha256=source.manifest.sha256,
            width=64,
            height=64,
        ),
        source.path,
    )
    with pytest.raises(ValueError, match="unique"):
        AuditInvocation(
            request=request,
            source_image=source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
            reference_images=(reference, reference),
        )
    with pytest.raises(ValueError, match="allowlist"):
        AuditInvocation(
            request=request,
            source_image=source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
            reference_images=(reference,),
        )
    with pytest.raises(ValueError, match="candidate"):
        AuditInvocation(
            request=request,
            source_image=source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
            knowledge_candidates=({"record_id": "candidate-1"},),
            knowledge_candidate_ids=frozenset({"candidate-2"}),
        )


def test_response_persistence_io_failure_is_redacted(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / f"audit-io-{uuid4().hex}"
    root.mkdir()
    request, source = request_and_source(root)
    transport = FakeTransport(response(json.dumps(valid_no_op_plan())))
    audit = service(root, transport, [])
    private_marker = str(root)

    def fail_write(_target: Path, _content: bytes) -> None:
        raise PermissionError(private_marker)

    monkeypatch.setattr(audit, "_write_private_file_once", fail_write)
    with pytest.raises(AuditExecutionError) as captured:
        audit.audit(
            AuditInvocation(
                request=request, source_image=source, change_kind_ceiling=UNGATED_CHANGE_KINDS
            )
        )

    assert captured.value.code == "raw-response-persistence-failed"
    assert private_marker not in str(captured.value)


class _ManagedProcess:
    def __init__(self) -> None:
        self.return_code: int | None = None
        self.events: list[str] = []
        self.pid = 42

    def poll(self) -> int | None:
        return self.return_code

    def terminate(self) -> None:
        self.events.append("terminate")
        self.return_code = 0

    def wait(self, timeout: float) -> int:
        self.events.append(f"wait:{timeout}")
        assert self.return_code is not None
        return self.return_code


class _BlockingTransport(FakeTransport):
    def __init__(
        self,
        response_payload: dict[str, Any],
        entered: threading.Barrier,
        release: threading.Event,
    ) -> None:
        super().__init__(response_payload)
        self._entered = entered
        self._release = release

    def create_completion(self, **_kwargs: Any) -> dict[str, Any]:
        self._entered.wait(timeout=2)
        assert self._release.wait(timeout=2)
        return self.response


def test_concurrent_audits_overlap_share_lease_and_isolate_raw_artifacts(
    project_tmp: Path,
) -> None:
    root = project_tmp / f"concurrent-audits-{uuid4().hex}"
    root.mkdir()
    executable = root / "build" / "llama" / "llama-server.exe"
    model = root / "models" / "qwen" / "model.gguf"
    mmproj = root / "models" / "qwen" / "mmproj.gguf"
    for path in (executable, model, mmproj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    process = _ManagedProcess()
    launches: list[tuple[str, ...]] = []

    def process_factory(command: tuple[str, ...], **_kwargs: object) -> _ManagedProcess:
        launches.append(command)
        return process

    supervisor = QwenServerSupervisor(
        ProjectPaths(root),
        make_qwen_server_config(
            executable_path=executable,
            model_path=model,
            mmproj_path=mmproj,
            thinking=False,
            reasoning_budget_tokens=0,
            port=port,
            shutdown_timeout_seconds=0.5,
        ),
        process_factory=process_factory,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )
    entered = threading.Barrier(3)
    release = threading.Event()
    first_plan = valid_no_op_plan()
    first_plan["requirements"][0]["evidence"] = "First concurrent audit observed a red fox."
    second_plan = valid_no_op_plan()
    second_plan["requirements"][0]["evidence"] = "Second concurrent audit observed a red fox."
    transports = iter(
        (
            _BlockingTransport(response(json.dumps(first_plan)), entered, release),
            _BlockingTransport(response(json.dumps(second_plan)), entered, release),
        )
    )
    transport_lock = threading.Lock()

    @contextmanager
    def client_context() -> Iterator[QwenClient]:
        with transport_lock:
            transport = next(transports)
        with QwenClient(
            project_root=root,
            config=QwenClientConfig(
                base_url=f"http://127.0.0.1:{port}/v1",
                expected_model="qwen35-2b",
            ),
            transport=transport,
        ) as client:
            yield client

    audit = QwenAuditService(
        paths=ProjectPaths(root),
        renderer=VlmPromptRenderer(Path(__file__).resolve().parents[2]),
        client_context=client_context,
        service_context=supervisor.lease,
        protocol="full_audit_plan_v06",
    )
    first_request, first_source = request_and_source(root, "audit-one")
    second_request, second_source = request_and_source(root, "audit-two")
    outcomes: dict[str, AuditExecution] = {}
    errors: list[BaseException] = []

    def invoke(name: str, request: CorrectionRequest, source: LocalImageAttachment) -> None:
        try:
            outcomes[name] = audit.audit(
                AuditInvocation(
                    request=request, source_image=source, change_kind_ceiling=UNGATED_CHANGE_KINDS
                )
            )
        except BaseException as error:
            errors.append(error)

    callers = [
        threading.Thread(target=invoke, args=("first", first_request, first_source)),
        threading.Thread(target=invoke, args=("second", second_request, second_source)),
    ]
    for caller in callers:
        caller.start()
    entered.wait(timeout=2)
    assert supervisor.active_leases == 2
    assert supervisor.running
    assert len(launches) == 1
    assert process.events == []
    release.set()
    for caller in callers:
        caller.join(timeout=2)
        assert not caller.is_alive()

    assert errors == []
    assert not supervisor.running
    assert supervisor.active_leases == 0
    assert process.events == ["terminate", "wait:0.5"]
    first_result = outcomes["first"]
    second_result = outcomes["second"]
    first_artifact = first_result.raw_response_artifacts[0]
    second_artifact = second_result.raw_response_artifacts[0]
    assert first_artifact.owner_job_id == "audit-one"
    assert second_artifact.owner_job_id == "audit-two"
    assert first_artifact.relative_path.startswith("runs/audit-one/")
    assert second_artifact.relative_path.startswith("runs/audit-two/")
    assert (root / first_artifact.relative_path).read_text(encoding="utf-8") != (
        root / second_artifact.relative_path
    ).read_text(encoding="utf-8")
