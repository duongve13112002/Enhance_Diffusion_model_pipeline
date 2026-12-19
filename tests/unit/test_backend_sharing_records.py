"""Decision 1011. Real job stores with a labelled generation-stage double and no model calls."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from image_correction import generation_pipeline_runtime as generation
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_jobs import CorrectionJobIntegrityError
from image_correction.correction_runtime import correction_store_from_runtime
from image_correction.edit_e2e_service import EditJob
from image_correction.generation_jobs import GenerationJobState
from tests.unit.generation_pipeline_doubles import ScriptedStages, build_store
from tests.unit.test_correction_jobs import create_job
from tests.unit.test_generation_jobs import DIGEST, NOW, create
from tests.unit.test_generation_pipeline_wiring import enabled_resolved
from tests.unit.test_r3_e2e_generation_driver import drv
from tests.unit.test_vlm_backends import dev_raw


def test_generation_keeps_original_sharing_through_progress_and_terminal_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = enabled_resolved(tmp_path)
    expected = list(resolved.settings.vlm_backend_sharing())
    assert expected and "generation_verifier" in expected[0]["roles"]
    monkeypatch.setattr(
        generation,
        "build_production_stages",
        lambda resolved, **kw: ScriptedStages(resolved.settings.generation_pipeline),
    )
    service = generation.generation_service_from_runtime(
        resolved, requirement_runtime=None, config_sha256=DIGEST
    )
    assert service is not None
    store = service._store
    job, created = create(store)
    assert created and job.record["vlm_backend_sharing"] == expected
    store.merge_record(
        job.job_id, expected_resumes=0, record_update={"vlm_backend_sharing": [], "progress": {}}
    )
    replayed, created = create(store)
    assert not created and replayed.record["vlm_backend_sharing"] == expected
    final, applied = store.finalize(
        job.job_id,
        expected_version=None,
        terminal_state=GenerationJobState.FAILED,
        reason_code="record_too_large",
        record_update={"failure": "record_too_large"},
        replace_record=True,
        now=NOW,
    )
    assert applied and final.record["vlm_backend_sharing"] == expected
    assert "progress" not in final.record


def test_an_unprofiled_job_cannot_gain_a_sharing_claim_from_a_stage(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    updated = store.merge_record(
        job.job_id, expected_resumes=0, record_update={"vlm_backend_sharing": []}
    )
    assert "vlm_backend_sharing" not in updated.record


def test_edit_record_uses_creation_profile_and_preserves_the_request_keys(tmp_path: Path) -> None:
    raw = dev_raw()
    raw["vlm_backends"]["other_name"] = raw["vlm_backends"]["local_vlm"]
    raw["vlm_role_backends"]["audit"] = "other_name"
    settings = RuntimeSettings.model_validate(raw)
    store = correction_store_from_runtime(resolve_runtime_settings(settings, tmp_path))
    job = create_job(store)
    expected = list(settings.vlm_backend_sharing())
    assert "other_name" in expected[0]["backend"]
    reopened = correction_store_from_runtime(
        resolve_runtime_settings(RuntimeSettings.model_validate(dev_raw()), tmp_path)
    )
    replayed = create_job(reopened)
    assert replayed.job_id == job.job_id
    record = {"prompt": "test"}
    document = drv.edit_job_document(EditJob.from_durable(replayed), record)
    assert document["vlm_backend_sharing"] == expected
    assert document["record"] == record
    assert create_job(reopened, "new").vlm_backend_sharing != job.vlm_backend_sharing


def test_edit_migration_leaves_old_rows_unknown_and_refuses_corrupt_metadata(
    tmp_path: Path,
) -> None:
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(dev_raw()), tmp_path)
    store = correction_store_from_runtime(resolved)
    old = create_job(store)
    with closing(sqlite3.connect(store.database_path)) as db, db:
        db.execute("ALTER TABLE correction_jobs DROP COLUMN vlm_backend_sharing")
    migrated = correction_store_from_runtime(resolved)
    previous = migrated.get_job(old.job_id)
    assert previous is not None and previous.vlm_backend_sharing is None
    assert "vlm_backend_sharing" not in drv.edit_job_document(EditJob.from_durable(previous), {})
    new = create_job(migrated, "new")
    assert new.vlm_backend_sharing
    with closing(sqlite3.connect(store.database_path)) as db, db:
        db.execute(
            "UPDATE correction_jobs SET vlm_backend_sharing = ? WHERE job_id = ?",
            ('[{"backend":"unbound"}]', new.job_id),
        )
    with pytest.raises(CorrectionJobIntegrityError, match="sharing"):
        migrated.get_job(new.job_id)
