from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_editor_smoke import _runtime, _successful_run

import image_correction.editor_smoke as smoke
from image_correction.editor_smoke import (
    EditorLiveSmokeError,
    load_sdxl_editor_capabilities,
)


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("config_sha256", "stale for this configuration"),
        ("implementation_sha256", "stale for this implementation"),
    ],
)
def test_stale_report_identity_never_reaches_runtime_probe_or_mints_capabilities(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    message: str,
) -> None:
    resolved, output, _identity = _successful_run(project_tmp, monkeypatch)
    report_path = output / "sdxl-editor-qualification.json"
    report = json.loads(report_path.read_bytes())
    report[field] = "0" * 64
    report_path.write_text(json.dumps(report), encoding="utf-8")
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    with pytest.raises(EditorLiveSmokeError, match=message):
        load_sdxl_editor_capabilities(
            resolved,
            report_path,
            runtime_identity_provider=lambda _config: pytest.fail(
                "stale report must fail before runtime qualification"
            ),
        )


@pytest.mark.parametrize("source_name", ["input-source.bin", "source.png"])
def test_replaced_source_bytes_never_back_report_source_identity(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    source_name: str,
) -> None:
    resolved, output, identity = _successful_run(project_tmp, monkeypatch)
    source_path = output / source_name
    source_path.write_bytes(source_path.read_bytes() + b"replacement")
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    with pytest.raises(EditorLiveSmokeError, match="source evidence changed"):
        load_sdxl_editor_capabilities(
            resolved,
            output / "sdxl-editor-qualification.json",
            runtime_identity_provider=lambda _config: identity,
        )


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("resource", "evidence is invalid"),
        ("gpu_identity", "evidence is invalid"),
        ("model_identity", "evidence is invalid"),
    ],
)
def test_forged_resource_or_model_identity_evidence_never_mints_capabilities(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
    message: str,
) -> None:
    resolved, output, identity = _successful_run(project_tmp, monkeypatch)
    report_path = output / "sdxl-editor-qualification.json"
    report = json.loads(report_path.read_bytes())
    if mutation == "resource":
        report["resources"]["after_board_gpu"][0]["memory_used_mib"] += 65
    elif mutation == "gpu_identity":
        report["resources"]["after_board_gpu"][0]["driver_version"] = "forged-driver"
    else:
        report["model_revision"] = "different-revision"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    with pytest.raises(EditorLiveSmokeError, match=message):
        load_sdxl_editor_capabilities(
            resolved,
            report_path,
            runtime_identity_provider=lambda _config: identity,
        )


def test_capability_loader_rejects_a_valid_report_from_another_runtime(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, output, _identity = _successful_run(project_tmp, monkeypatch)
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    with pytest.raises(EditorLiveSmokeError, match="different runtime"):
        load_sdxl_editor_capabilities(
            resolved,
            output / "sdxl-editor-qualification.json",
            runtime_identity_provider=lambda _config: _runtime().model_copy(
                update={"torch_version": "different-runtime"}
            ),
        )
