"""CPU fake-transport integration tests for the Qwen audit application service."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from image_correction.audit_service import (
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.contracts import CorrectionRequest
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import LocalImageAttachment, QwenClient, QwenClientConfig
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer

PNG = b"\x89PNG\r\n\x1a\n" + b"integration-image"


class FakeTransport:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.closed = False

    def create_completion(self, **_kwargs: Any) -> dict[str, Any]:
        return self.response

    def close(self) -> None:
        self.closed = True


def request_and_source(root: Path) -> tuple[CorrectionRequest, LocalImageAttachment]:
    image = root / "runs" / "audit-1" / "source.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(PNG)
    digest = hashlib.sha256(PNG).hexdigest()
    request = CorrectionRequest(
        request_id="audit-1",
        original_prompt="a red fox",
        enhanced_prompt="cinematic fox detail",
        source_image_id="source-1",
        source_sha256=digest,
        source_size={"width": 64, "height": 64},
        user_selections={},
        explicit_reference_ids=[],
        policy={"max_extra_vlm_calls": 0},
        provider_profile_id="test",
        output_dir="runs/audit-1",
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
        AuditInvocation(request=request, source_image=source)
    )

    assert result.plan.recommendation == "unchanged"
    assert len(result.raw_response_artifacts) == 1
    artifact = result.raw_response_artifacts[0]
    assert (root / artifact.relative_path).is_file()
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
            AuditInvocation(request=request, source_image=source)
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
        AuditInvocation(request=request, source_image=wrong)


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
        AuditInvocation(request=request, source_image=wrongly_labeled_source)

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
            reference_images=(reference, reference),
        )
    with pytest.raises(ValueError, match="allowlist"):
        AuditInvocation(
            request=request,
            source_image=source,
            reference_images=(reference,),
        )
    with pytest.raises(ValueError, match="candidate"):
        AuditInvocation(
            request=request,
            source_image=source,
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
        audit.audit(AuditInvocation(request=request, source_image=source))

    assert captured.value.code == "raw-response-persistence-failed"
    assert private_marker not in str(captured.value)
