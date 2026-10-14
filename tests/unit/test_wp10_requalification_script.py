"""CPU checks for the tracked R2 WP10 live requalification driver (no GPU, no model)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.config_factories import vlm_evidence_sink, vlm_request_parameters

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "wp10_vlm_live_requalification.py"


@pytest.fixture(scope="module")
def driver() -> ModuleType:
    spec = importlib.util.spec_from_file_location("wp10_vlm_live_requalification", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_request_ids_are_rebound_only_where_they_match(driver: ModuleType) -> None:
    stored = {
        "request_id": "edit-1",
        "provenance": {"request_id": "edit-1", "note": "edit-1"},
        "items": [{"request_id": "other"}, {"request_id": "edit-1"}],
    }
    rebound = driver._rebind_request_id(stored, "edit-1", "edit-1-wp10-abc")
    assert rebound == {
        "request_id": "edit-1-wp10-abc",
        "provenance": {"request_id": "edit-1-wp10-abc", "note": "edit-1"},
        "items": [{"request_id": "other"}, {"request_id": "edit-1-wp10-abc"}],
    }
    assert stored["request_id"] == "edit-1"


def test_paths_outside_their_approved_directory_are_refused(driver: ModuleType) -> None:
    for value, under in (
        ("runs", "runs"),
        ("configs/dev.yaml", "runs"),
        ("runs/../models/x", "runs"),
        (str(ROOT.parent / "outside"), "runs"),
    ):
        with pytest.raises(driver.RequalificationError):
            driver._inside_project(value, under=under)
    assert driver._inside_project("runs/r2-wp10-live", under="runs") == (
        ROOT / "runs" / "r2-wp10-live"
    )


def test_paths_without_a_common_root_are_refused_not_crashed(
    driver: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QA P3-6: ``commonpath`` raises ``ValueError`` for another Windows drive."""

    if sys.platform == "win32":
        other_drive = "Z:" if ROOT.drive.upper() != "Z:" else "Y:"
        with pytest.raises(driver.RequalificationError, match="must be a path below"):
            driver._inside_project(f"{other_drive}\\runs\\x", under="runs")

    def no_common_root(_paths: object) -> str:
        raise ValueError("Paths don't have the same drive")

    # The same refusal on every platform, independent of the drive layout.
    monkeypatch.setattr(driver.os.path, "commonpath", no_common_root)
    with pytest.raises(driver.RequalificationError, match="must be a path below"):
        driver._inside_project("runs/r2-wp10-live", under="runs")


@pytest.mark.parametrize("label", ["", "a/b", "..", "x" * 65, "run 1"])
def test_labels_are_portable_fragments(driver: ModuleType, label: str) -> None:
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        driver._label(label)


def test_live_stages_require_explicit_confirmation(driver: ModuleType) -> None:
    code = driver.main(
        [
            "stages",
            "--config",
            "configs/dev.yaml",
            "--label",
            "never-run",
            "--job-dir",
            "runs/x",
            "--authorization",
            "runs/x/a.blob",
            "--verifier-dir",
            "runs/y",
            "--output-root",
            "runs/r2-wp10-live",
            "--gpu-sample-seconds",
            "0.5",
            "--preflight-profile",
            "configs/preflight/test-double.yaml",
        ]
    )
    assert code == 2


def test_thinking_on_profile_requires_an_explicit_budget(driver: ModuleType) -> None:
    code = driver.main(
        [
            "profile",
            "--base",
            "configs/dev.yaml",
            "--label",
            "never-written",
            "--output-root",
            "runs/r2-wp10-live",
            "--thinking",
            "on",
        ]
    )
    assert code == 2
    assert not (ROOT / "configs" / "evaluation" / "wp10-never-written.local.yaml").exists()


def _stored_edit_dir(project_tmp: Path) -> tuple[Path, Any]:
    from test_correction_pipeline import SOURCE_BYTES, edit_request

    request = edit_request()
    directory = project_tmp / "verifier"
    directory.mkdir()
    payload = request.model_dump(mode="json", exclude={"source": {"data"}})
    (directory / "edit_request.json").write_text(json.dumps(payload), encoding="utf-8")
    (directory / "source.png").write_bytes(SOURCE_BYTES)
    return directory, request


def test_stored_edit_request_is_rebuilt_from_json_and_bound_files(
    driver: ModuleType, project_tmp: Path
) -> None:
    # WP10 QA P3-1: the driver reads JSON plus hash-bound image files, never a pickle.
    script = SCRIPT.read_text(encoding="utf-8")
    assert "import pickle" not in script and "pickle.load" not in script
    directory, request = _stored_edit_dir(project_tmp)
    assert driver._stored_edit_request(directory) == request


def test_stored_edit_request_rejects_changed_or_unstored_images(
    driver: ModuleType, project_tmp: Path
) -> None:
    directory, _ = _stored_edit_dir(project_tmp)
    original_source = (directory / "source.png").read_bytes()
    (directory / "source.png").write_bytes(b"source-image-bytez")
    with pytest.raises(driver.RequalificationError, match="source image does not match"):
        driver._stored_edit_request(directory)
    (directory / "source.png").write_bytes(original_source)

    path = directory / "edit_request.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    for key, value in (("references", [{"reference_id": "r1"}]), ("region_guide", {})):
        path.write_text(json.dumps({**payload, key: value}), encoding="utf-8")
        with pytest.raises(driver.RequalificationError, match="without stored bytes"):
            driver._stored_edit_request(directory)
    path.write_text(json.dumps({**payload, "native_mask": {"image": "x"}}), encoding="utf-8")
    with pytest.raises(driver.RequalificationError, match="native mask is invalid"):
        driver._stored_edit_request(directory)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(driver.RequalificationError, match="JSON is invalid"):
        driver._stored_edit_request(directory)
    path.unlink()
    with pytest.raises(driver.RequalificationError, match="unreadable"):
        driver._stored_edit_request(directory)


def test_wp10_refuses_unregistered_manifest_before_loading_images(driver, project_tmp) -> None:
    from test_visual_composition import _authorization, _editor_inputs

    from image_correction.reviewed_authorizations import encode_reviewed_execution_authorization
    from tests.registry_authority_fixtures import review_registry

    context, request, _, _, plan = _editor_inputs()
    registry, _ = review_registry(ROOT, plan, source_bytes=request.source.data)
    path = project_tmp / "unregistered.blob"
    path.write_bytes(encode_reviewed_execution_authorization(_authorization(plan, context)))
    with pytest.raises(
        driver.RequalificationError,
        match=r"^stored WP10 authorization refused: authorization is not registered$",
    ):
        driver._verification_inputs(path, project_tmp / "missing-images", "test", registry=registry)


def test_call_records_bind_each_record_and_reasoning_file(
    driver: ModuleType, project_tmp: Path
) -> None:
    sink = vlm_evidence_sink(project_tmp / "vlm-evidence", persist_reasoning_text=True)
    usage: Any = __import__("image_correction.vlm_evidence", fromlist=["x"]).CompletionUsageRecord(
        prompt_tokens=1,
        completion_tokens=2,
        reasoning_tokens=None,
        reasoning_tokens_source="not_reported_by_runtime",
        reasoning_present=True,
        reasoning_utf8_bytes=5,
        reasoning_sha256="b" * 64,
    )
    record = sink.record(
        owner_run_id="run-wp10-abc",
        stage="verify",
        stage_role="verification",
        runtime="llama_cpp",
        request=vlm_request_parameters(),
        model="qwen-local",
        finish_reason="stop",
        content_sha256="a" * 64,
        content_utf8_bytes=4,
        usage=usage,
        reasoning_text="think",
    )
    (item,) = driver._call_records(project_tmp / "vlm-evidence")
    assert item["record_path"] == record.relative_to(ROOT).as_posix()
    assert item["owner_run_id"] == "run-wp10-abc"
    assert item["stage_role"] == "verification"
    assert len(item["record_sha256"]) == 64
    assert item["reasoning_text_sha256"] is not None
    assert json.loads(record.read_text(encoding="utf-8"))["reasoning"]["text_persisted"] is True


def test_manifest_digest_changes_with_planner_text(
    driver: ModuleType, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import argparse

    required = {
        "src/image_correction/requirement_planner.py",
        "src/image_correction/prompt_segments.py",
        "src/image_correction/requirement_ledger.py",
    }
    assert required <= set(driver.IMPLEMENTATION_SOURCES)
    monkeypatch.setattr(driver, "ROOT", project_tmp)
    monkeypatch.setattr(driver, "IMPLEMENTATION_SOURCES", tuple(sorted(required)))
    for name in required:
        path = project_tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("initial", encoding="utf-8")
    output = project_tmp / "runs" / "manifest-test"
    output.mkdir(parents=True)
    args = argparse.Namespace(
        output_root=str(output), profile=[], exclude=[], evidence_class="cpu_test"
    )
    assert driver.command_manifest(args) == 0
    first = json.loads((output / driver.MANIFEST_NAME).read_text(encoding="utf-8"))
    (project_tmp / "src/image_correction/requirement_planner.py").write_text(
        "changed prompt", encoding="utf-8"
    )
    assert driver.command_manifest(args) == 0
    second = json.loads((output / driver.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert (
        first["implementation_sha256"]["src/image_correction/requirement_planner.py"]
        != second["implementation_sha256"]["src/image_correction/requirement_planner.py"]
    )
