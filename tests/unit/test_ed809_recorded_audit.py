"""The audit-only harness with labelled CPU doubles and tiny owned records."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_receipt import ConfiguredAuditIdentity
from image_correction.audit_service import AuditExecutionError
from image_correction.paths import ProjectPaths
from scripts.r3_e2e.run_recorded_audit import main, measure, prepare
from tests.integration.test_qwen_audit_service import request_and_source
from tests.unit.test_edit_e2e_service import _png
from tests.unit.test_observation_audit import PROMPT, ledger


def _record(directory: Path, name: str, value: Any) -> Path:
    data = json.dumps(value).encode()
    path = directory / f"{name}-{hashlib.sha256(data).hexdigest()}.blob"
    path.write_bytes(data)
    return path


def test_audit_harness_binds_inputs_and_reports_cpu_failure(project_tmp: Path) -> None:
    request, _ = request_and_source(project_tmp)
    image = _png(width=request.source_size.width, height=request.source_size.height)
    request = request.model_copy(
        update={"original_prompt": PROMPT, "source_sha256": hashlib.sha256(image).hexdigest()}
    )
    job_dir = project_tmp / "runs" / request.request_id
    job_dir.mkdir(parents=True, exist_ok=True)
    source = job_dir / "source.png"
    source.write_bytes(image)
    trusted = ledger(request.original_prompt)
    request_record = _record(job_dir, "request", request.model_dump(mode="json"))
    artifact = _record(
        job_dir,
        "planning_evidence",
        {
            "request_id": request.request_id,
            "ledger_sha256": trusted.sha256,
            "ledger": trusted.model_dump(mode="json"),
        },
    )
    # A labelled config double limits input reads without composing a live runtime.
    service = SimpleNamespace(
        max_metadata_bytes=100_000, max_image_bytes=100_000, max_image_pixels=10_000
    )
    planner = SimpleNamespace(audit_provider_id="local", audit_protocol="observation_first_v1")
    vision = SimpleNamespace(deployment_mode="managed_local", runtime="llama_cpp")
    settings = SimpleNamespace(
        correction=SimpleNamespace(service=service),
        requirement_planner=planner,
        require_vision=lambda: vision,
        policy=SimpleNamespace(change_kind_ceiling=()),
    )
    resolved: Any = SimpleNamespace(project_paths=ProjectPaths(project_tmp), settings=settings)
    kwargs = {
        "planning_path": artifact,
        "request_path": request_record,
        "source_path": source,
        "run_id": "audit-replay",
        "out": project_tmp / "runs" / "audit-replay",
    }
    invocation = prepare(resolved, **kwargs)  # type: ignore[arg-type]

    def audit_double(invocation_arg: Any) -> Any:
        assert invocation_arg is invocation
        raise AuditExecutionError("response_validation_failed", detail="contract:bad_action")

    identity = ConfiguredAuditIdentity("local", "local_live", "audit-fixture-model", 100_000)
    result = measure(invocation, audit_double, identity=identity)
    assert result["configured_audit_identity"] == {
        "provider_id": "local",
        "model_id": "audit-fixture-model",
    }
    assert result["review_codes"] == ["response_validation_failed", "contract:bad_action"]
    assert result["calls"] is None
    assert result["seconds"] >= 0
    planner.audit_provider_id = "claude"
    with pytest.raises(ValueError, match="managed local"):
        prepare(resolved, **kwargs)  # type: ignore[arg-type]
    planner.audit_provider_id = "local"
    artifact.write_bytes(artifact.read_bytes() + b" ")
    with pytest.raises(ValueError, match="digest"):
        prepare(resolved, **kwargs)  # type: ignore[arg-type]


def test_harness_requires_live_opt_in_before_any_artifact_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = (
        "--project-root",
        "--config",
        "--planning-artifact",
        "--request-artifact",
        "--source-image",
        "--output-dir",
        "--run-id",
        "--preflight-profile",
    )
    with pytest.raises(SystemExit) as refused:
        main([word for name in paths for word in (name, "absent")])
    assert refused.value.code == 2
    assert "requires --confirm-live" in capsys.readouterr().err
