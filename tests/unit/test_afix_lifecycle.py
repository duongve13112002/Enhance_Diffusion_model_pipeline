"""Lifecycle regressions with owned fixtures and labelled model doubles."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
from contextlib import closing, suppress
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from image_correction import editor_process, managed_service_server, qwen_service, sam3_process
from image_correction.config import GenerationDeadlineSettings, resolve_runtime_settings
from image_correction.generation_jobs import GenerationArtifactError, GenerationJobState
from image_correction.generation_pipeline import GenerationSubmission, PlanOutcome
from image_correction.merged_vlm_contract import IntentReading
from image_correction.paths import ProjectPathError
from image_correction.vlm_selection import VlmSelectionSettings
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    managed_vision_settings,
    verification_settings,
)
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_jobs import create, finalize
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_generation_retrieval import _tags
from tests.unit.test_qwen_service import vlm_selection_payload

STATE = GenerationJobState


def settings_for_clock():
    limits = GenerationDeadlineSettings(
        job_seconds=5,
        planning_seconds=1,
        retrieval_seconds=1,
        enhancement_seconds=1,
        generation_seconds=1,
        verification_seconds=1,
    )
    return pipeline_settings(deadlines=limits)


@pytest.mark.asyncio
async def test_003_the_whole_job_time_starts_at_the_claim(tmp_path, monkeypatch):
    """Admission and the wait in the durable queue have their own limit (decision 1205)."""

    elapsed = 0.0
    service, stages, _ = make_service(
        tmp_path,
        settings=settings_for_clock(),
        clock=lambda: NOW + timedelta(seconds=elapsed),
        monotonic=lambda: elapsed,
    )
    remaining = []

    async def slow_admission(_submission):
        nonlocal elapsed
        elapsed = 4.0

    async def observe(context):
        remaining.append(context.deadline_monotonic - elapsed)

    monkeypatch.setattr(service, "_check_cloud_budget", slow_admission)
    stages.on_plan = observe
    try:
        job, _ = await service.submit(
            actor_id="actor",
            idempotency_key="job",
            submission=GenerationSubmission(prompt=stages.plan_text),
        )
        await asyncio.wait_for(service.wait_idle(), timeout=30)
        # The reply shows no deadline before the claim, and the claim may already have happened.
        assert job.deadline_at in (None, NOW + timedelta(seconds=9))
        job = await service.get("actor", job.job_id)
        assert (job.deadline_at - NOW).total_seconds() == 9
        assert remaining == [5.0]
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_003_claimed_job_expires_without_taking_a_slot(tmp_path):
    runs = {}

    def elapsed():
        # The claim sets the deadline before the job has a run; then 0.1 s of it is left.
        return 4.9 if runs else 0.0

    service, stages, store = make_service(
        tmp_path,
        settings=settings_for_clock(),
        clock=lambda: NOW + timedelta(seconds=elapsed()),
        monotonic=elapsed,
    )
    runs = service._runs
    permits = service._settings.admission.max_concurrent_jobs
    for _ in range(permits):
        await service._slots.acquire()
    try:
        job, _ = await service.submit(
            actor_id="actor",
            idempotency_key="job",
            submission=GenerationSubmission(prompt=stages.plan_text),
        )
        try:
            await asyncio.wait_for(service.wait_idle(), timeout=2)
        except TimeoutError:
            pytest.fail("job remained open after consuming its original budget")
        assert store.get_job(job.job_id).state is STATE.TIMED_OUT
        assert not stages.calls.get("plan")
    finally:
        await service.aclose()
        for _ in range(permits):
            service._slots.release()


@pytest.mark.parametrize("stage", ["prepare", "generate1", "accept"])
@pytest.mark.asyncio
async def test_006_resume_keeps_verified_likeness_intent(tmp_path, stage):
    base = pipeline_settings()
    settings = base.model_copy(
        update={
            "likeness": base.likeness.model_copy(update={"block_named_persons": True}),
        }
    )
    stages = ScriptedStages(settings)
    _envelope, ledger = _tags(stages.plan_text)
    intent = IntentReading(complete=True, identities=(), variants=())
    stages.plan_override = replace(
        PlanOutcome(ledger, None, "qwen", "qwen-planner"),
        merged=SimpleNamespace(
            concepts_unbound=False,
            record=lambda: {},
            call=SimpleNamespace(reply=SimpleNamespace(intent=intent), replies=()),
        ),
    )
    stopped = await crash(tmp_path, at=stage, n=1, settings=settings, stages=stages)
    service, resumed, _ = await restart(stopped, tmp_path)
    try:
        terminal = job_of(stopped)
        assert terminal.state is STATE.COMPLETED, (terminal.state, terminal.reason_code)
        assert not resumed.calls.get("plan")
    finally:
        await service.aclose()


def test_004_reopens_pending_unlink(tmp_path, monkeypatch):
    store = build_store(tmp_path, retention_seconds=1)
    job, _ = create(store)
    artifact = store.add_artifact(job.job_id, "candidate", 0, b"image", media_type="image/png")
    finalize(store, job.job_id, STATE.FAILED)
    path = store.artifact_root / artifact.relative_path
    real_unlink = Path.unlink

    def fail_one(candidate, *args, **kwargs):
        if candidate == path:
            raise PermissionError("test-owned first unlink failure")
        return real_unlink(candidate, *args, **kwargs)

    expired = NOW + timedelta(seconds=1)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_one)
        with suppress(PermissionError):
            store.sweep_expired(expired)
    assert path.is_file()
    with pytest.raises(GenerationArtifactError, match="artifact_purged"):
        store.read_artifact(job.job_id, "candidate", 0)
    reopened = build_store(tmp_path, retention_seconds=1)
    reopened.sweep_expired(expired)
    assert not path.exists()


def test_004_migrates_legacy_purges_and_preserves_unverified_bytes(tmp_path):
    store = build_store(tmp_path, retention_seconds=1, max_recovery_jobs=1)
    job, _ = create(store)
    damaged = store.add_artifact(job.job_id, "candidate", 0, b"image", media_type="image/png")
    intact = store.add_artifact(job.job_id, "candidate", 1, b"other", media_type="image/png")
    finalize(store, job.job_id, STATE.FAILED)
    damaged_path = store.artifact_root / damaged.relative_path
    damaged_path.write_bytes(b"wrong")
    with closing(sqlite3.connect(tmp_path / "jobs.sqlite3")) as legacy:
        legacy.execute("DROP INDEX generation_artifacts_pending_purge")
        legacy.execute("ALTER TABLE generation_artifacts DROP COLUMN deletion_completed_at")
        legacy.execute("UPDATE generation_artifacts SET purged_at = purge_at")
        legacy.commit()

    reopened = build_store(tmp_path, retention_seconds=1, max_recovery_jobs=1)
    expired = NOW + timedelta(seconds=1)
    assert reopened.sweep_expired(expired) == 1
    assert damaged_path.read_bytes() == b"wrong"
    assert not (store.artifact_root / intact.relative_path).exists()
    damaged_path.write_bytes(b"image")
    assert reopened.sweep_expired(expired) == 1
    assert not damaged_path.exists()


def test_007_profile_paths_reach_native_child(tmp_path, monkeypatch):
    settings = make_runtime_settings(
        verification=verification_settings("model"),
        profile="managed-factory",
        segmentation=managed_segmentation_settings(),
        vlm=VlmSelectionSettings.model_validate(vlm_selection_payload()),
        vision=managed_vision_settings(),
    )
    settings = settings.model_copy(
        update={
            "paths": settings.paths.model_copy(
                update={"cache_root": ".cache/chosen", "temp_root": ".tmp/chosen"}
            )
        }
    )
    resolved = resolve_runtime_settings(settings, tmp_path)
    for name in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test-owned fixture")
    monkeypatch.setattr(qwen_service.platform, "system", lambda: "Windows")
    for supervisor in qwen_service.managed_qwen_supervisor_pool(resolved).supervisors:
        env = supervisor._runtime_environment()
        assert Path(env["HF_HOME"]).is_relative_to(resolved.managed_paths["cache_root"])
        assert Path(env["TMP"]).is_relative_to(resolved.managed_paths["temp_root"])


@pytest.mark.parametrize("leaf", ["service", "huggingface"])
def test_sus003_containment_before_export(tmp_path, leaf):
    root = tmp_path / "project"
    outside = tmp_path / "fixture-peer"
    cache = root / ".cache"
    temp = root / ".tmp"
    outside.mkdir()
    target = cache / "service" if leaf == "service" else cache / "service" / leaf
    target.parent.mkdir(parents=True)
    if os.name == "nt":
        subprocess.run(
            ("cmd.exe", "/d", "/c", "mklink", "/J", str(target), str(outside)),
            check=True,
            capture_output=True,
            timeout=30,
        )
    else:
        target.symlink_to(outside, target_is_directory=True)
    resolved = SimpleNamespace(
        project_paths=SimpleNamespace(root=root),
        managed_paths={"cache_root": cache, "temp_root": temp},
    )
    try:
        with (
            pytest.raises(managed_service_server.ManagedServiceServerError),
            managed_service_server.managed_runtime_environment(resolved, "service"),
        ):
            pass
        assert not (temp / "service").exists()
        assert not tuple(outside.iterdir())
    finally:
        if os.name == "nt":
            target.rmdir()
        else:
            target.unlink()


@pytest.mark.parametrize(
    "environment",
    [editor_process.project_editor_environment, sam3_process.project_worker_environment],
)
def test_sus003_child_only_cache_leaf_stays_inside_service_root(tmp_path, monkeypatch, environment):
    cache = tmp_path / ".cache/chosen"
    peer = tmp_path / ".cache/peer"
    temp = tmp_path / ".tmp/chosen"
    cache.mkdir(parents=True)
    peer.mkdir()
    leaf = cache / "triton"
    if os.name == "nt":
        subprocess.run(
            ("cmd.exe", "/d", "/c", "mklink", "/J", str(leaf), str(peer)),
            check=True,
            capture_output=True,
            timeout=30,
        )
    else:
        leaf.symlink_to(peer, target_is_directory=True)
    monkeypatch.setenv("IMAGE_CORRECTION_MANAGED_CACHE_ROOT", str(cache))
    monkeypatch.setenv("IMAGE_CORRECTION_MANAGED_TEMP_ROOT", str(temp))
    for module, attr in (
        (editor_process, "project_editor_python"),
        (sam3_process, "project_python"),
    ):
        monkeypatch.setattr(module, attr, lambda _root: tmp_path / "python")
    config = SimpleNamespace(
        project_root=tmp_path, backend=SimpleNamespace(device="cpu"), cpu_threads=1
    )
    try:
        with pytest.raises(ProjectPathError):
            environment(config)
        assert not temp.exists()
    finally:
        if os.name == "nt":
            leaf.rmdir()
        else:
            leaf.unlink()
