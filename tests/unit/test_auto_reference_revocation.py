"""Barrier-controlled CPU regressions for cached authority; all editors/judges are doubles."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_artifacts import (
    RevokedReferences,
    purge_revoked_references,
    sweep_auto_reference_retention,
)
from image_correction.auto_reference_execution import finalize_auto_reference_result
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferenceRevokedError,
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
)
from image_correction.correction_jobs_api import _revoke_owned_auto_references
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineStatus,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import EditorResult, EditorResultStatus
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.support.source_root import source_root
from tests.unit.auto_reference_doubles import NOW, ScriptedJudge
from tests.unit.test_auto_reference_artifacts import populate
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_auto_references import _passed
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask


@pytest.fixture(autouse=True)
def assert_source_origin() -> None:
    """Verify the selected source in each worker, including copied-source mutants."""
    import image_correction

    assert Path(image_correction.__file__).resolve().is_relative_to(source_root())


def revoke(stored: Stored, selector: str = "owner") -> None:
    if selector == "owner":
        job = stored.store.get_job("job-1")
        assert job is not None
        _revoke_owned_auto_references(stored.store, job.job_id, job.actor_id, job.etag)
    else:
        entry = stored.built.bundle.keywords[0].entries[0]
        value = {
            "record_ids": entry.record_id,
            "rights_policy_ids": entry.rights.policy_id,
            "blob_ids": entry.blob.blob_id,
        }[selector]
        assert purge_revoked_references(
            stored.store, RevokedReferences(**{selector: frozenset({value})})
        )


def unused(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("a refused editor must not reach verification")


def finalize(stored: Stored, support: Any, prepared: Any, judge: Any) -> Any:
    return finalize_auto_reference_result(
        _passed(),
        prepared,
        registry=stored.registry,
        authorization=stored.authorization,
        resolved=_resolved(),
        support=support,
        judge=judge,
        owner_run_id="job-1.auto-reference-identity",
        deadline_monotonic=float("inf"),
    )


@pytest.mark.parametrize("operation", [EditOperationKind.ADD, EditOperationKind.REPLACE])
@pytest.mark.parametrize("selector", ["owner", "record_ids", "rights_policy_ids", "blob_ids"])
def test_revoke_between_preparation_and_dispatch(
    tmp_path: Path,
    operation: EditOperationKind,
    selector: str,
) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _support(operation)
    if operation is EditOperationKind.REPLACE:
        support = _approved(support, executor)
    stored = Stored(
        tmp_path,
        support,
        verdict="mismatch" if operation is EditOperationKind.REPLACE else "absent",
    )
    prepared_barrier = threading.Event()
    dispatch_barrier = threading.Event()
    calls: list[object] = []

    def editor(request: Any, instruction: Any) -> EditorResult:
        calls.append(request.references)
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("labelled_double",),
        )

    def attempt() -> Any:
        routed, prepared = _prepare(stored, support, _resolved())
        prepared_barrier.set()
        assert dispatch_barrier.wait(15)
        work = assemble_correction_pipeline_input(
            routed,
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            placement_authority=stored.placement_authority,
            host_contact_base_fraction=1.0,
        )
        assert work.support_status.value == "ready"
        pipeline = CorrectionPipeline(
            auto_reference_store=stored.store,
            editor=editor,
            technical_verifier=unused,
            visual_verifier=unused,
            preservation=NATIVE_ONLY_PRESERVATION,
        )
        return pipeline.run(work), prepared

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(attempt)
        try:
            assert prepared_barrier.wait(15)
            revoke(stored, selector)
        finally:
            dispatch_barrier.set()
        result, prepared = future.result(timeout=15)
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("auto_reference_authority_revoked",)
    assert calls == []
    judge = ScriptedJudge(default="match")
    with pytest.raises(AutoReferenceRevokedError):
        finalize(stored, support, prepared, judge)
    assert judge.calls == []


@pytest.mark.parametrize("stage", ["editor", "identity"])
def test_revocation_invalidates_active_use_before_purge_completion(
    tmp_path: Path, stage: str
) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _approved(_support(EditOperationKind.REPLACE), executor)
    stored = Stored(tmp_path, support, verdict="mismatch")
    routed, prepared = _prepare(stored, support, _resolved())
    entered = threading.Event()
    release = threading.Event()
    judge = ScriptedJudge(default="match")
    calls: list[str] = []

    def callback(*args: Any, **kwargs: Any) -> Any:
        calls.append(stage)
        entered.set()
        assert release.wait(15)
        if stage == "identity":
            return judge(**kwargs)
        request = args[0]
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("labelled_double",),
        )

    def attempt() -> Any:
        if stage == "identity":
            return finalize(stored, support, prepared, callback)
        work = assemble_correction_pipeline_input(
            routed,
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
        return CorrectionPipeline(
            auto_reference_store=stored.store,
            editor=callback,
            technical_verifier=unused,
            visual_verifier=unused,
            preservation=NATIVE_ONLY_PRESERVATION,
        ).run(work)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(attempt)
        try:
            assert entered.wait(15)
            with pytest.raises(AutoReferencePurgeError, match="active"):
                revoke(stored)
            assert stored.store.auto_reference_purge_state("job-1") == "started"
        finally:
            release.set()
        if stage == "identity":
            with pytest.raises(AutoReferenceRevokedError):
                future.result(timeout=15)
        else:
            result = future.result(timeout=15)
            assert result.status is PipelineStatus.FAILED
            assert result.reason_codes == ("auto_reference_authority_revoked",)
    assert calls == [stage]
    revoke(stored)
    assert stored.store.auto_reference_purge_state("job-1") == "completed"


def test_use_lease_coordinates_independent_store_instances(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    assert prepared.use is not None
    other = CorrectionJobStore(
        stored.store._project_root,
        stored.store.database_path,
        stored.store.artifact_root,
        stored.store._limits,
    )

    def purge_while_active() -> None:
        with pytest.raises(AutoReferencePurgeError, match="active"):
            other.purge_auto_reference_images("job-1", reason="rights_revoked")

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(purge_while_active)
    other.purge_auto_reference_images("job-1", reason="rights_revoked")
    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(pytest.fail, "cached authority survived restart/another store")


def test_revocation_binding_property(tmp_path: Path) -> None:
    @settings(max_examples=18)
    @given(
        selector=st.sampled_from(["record_ids", "rights_policy_ids", "blob_ids"]),
        matches=st.booleans(),
        suffix=st.text(alphabet="abc012", min_size=1, max_size=8),
    )
    def check(selector: str, matches: bool, suffix: str) -> None:
        # Each example gets independent state; no reset/regrant of a revoked job.
        root = tmp_path / f"example-{len(list(tmp_path.iterdir()))}"
        support = _support()
        stored = Stored(root, support)
        _, prepared = _prepare(stored, support, _resolved())
        entry = stored.built.bundle.keywords[0].entries[0]
        identity = {
            "record_ids": entry.record_id,
            "rights_policy_ids": entry.rights.policy_id,
            "blob_ids": entry.blob.blob_id,
        }[selector]
        selected = identity if matches else f"unrelated-{suffix}"
        results = purge_revoked_references(
            stored.store,
            RevokedReferences(**{selector: frozenset({selected})}),
        )
        assert bool(results) is matches
        assert prepared.use is not None
        if matches:
            with pytest.raises(AutoReferenceRevokedError):
                prepared.use.dispatch(
                    pytest.fail, "a matching revocation must invalidate the prepared binding"
                )
        else:
            assert prepared.use.dispatch(lambda: "dispatched") == "dispatched"

    check()


def test_cached_use_requires_exact_bundle_digest(tmp_path: Path) -> None:
    stored = Stored(tmp_path, _support())
    bundle = next(
        item
        for item in stored.store.artifacts_for_job("job-1")
        if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
    )

    @settings(max_examples=20)
    @given(digest=st.binary(min_size=32, max_size=32).map(bytes.hex))
    def check(digest: str) -> None:
        if digest == bundle.sha256:
            return
        with (
            pytest.raises(AutoReferenceRevokedError, match="binding changed"),
            stored.store.auto_reference_use(
                "job-1",
                bundle_artifact_sha256=digest,
                expires_at=stored.built.bundle.expires_at,
                now=lambda: NOW,
            ),
        ):
            pytest.fail("a different bundle cannot use cached authority")

    check()


def test_revocation_coordinates_another_process(tmp_path: Path) -> None:
    stored = Stored(tmp_path, _support())
    _, prepared = _prepare(stored, _support(), _resolved())
    assert prepared.use is not None
    code = """
import sys
from pathlib import Path
import image_correction
assert Path(image_correction.__file__).resolve().is_relative_to(Path(sys.argv[4]).resolve())
from image_correction.correction_jobs import (
    CorrectionJobStore, CorrectionStoreLimits, AutoReferencePurgeError)
store = CorrectionJobStore(
    Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), CorrectionStoreLimits(
        busy_timeout_ms=500, handoff_max_attempts=3, handoff_retry_backoff_seconds=0.05,
        max_transaction_records=3, max_recovery_jobs=10, retention_seconds=60))
try:
    store.purge_auto_reference_images('job-1', reason='rights_revoked')
except AutoReferencePurgeError:
    assert store.auto_reference_purge_state('job-1') == 'started'
else:
    raise AssertionError('revocation completed while another process was using the images')
"""

    def purge_from_another_process() -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                code,
                str(stored.store._project_root),
                str(stored.store.database_path),
                str(stored.store.artifact_root),
                str(source_root()),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(purge_from_another_process)
    revoke(stored)


def test_final_acceptance_checks_tombstone_in_its_transaction(tmp_path: Path) -> None:
    from tests.unit.test_correction_jobs import store

    job_store = store(tmp_path)
    job, _, _ = populate(job_store)
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ):
        job = job_store.transition(job.job_id, state, expected_etag=job.etag)
    job_store.purge_auto_reference_images(job.job_id, reason="rights_revoked")
    result = job_store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED,
        expected_etag=job.etag,
        reason_code="candidate_accepted_automatically",
    )
    assert result.state is CorrectionJobState.FAILED
    assert result.reason_code == "auto_reference_authority_revoked"


def test_revoked_candidate_cannot_be_persisted(tmp_path: Path) -> None:
    stored = Stored(tmp_path, _support())
    report, _ = stored.store.add_artifact(
        "job-1",
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        b"{}",
    )
    record = CandidateAttemptRecord(
        job_id="job-1",
        ordinal=0,
        service_id="local",
        pipeline_status="passed",
        result_sha256=report.sha256,
        result_artifact_id=report.artifact_id,
        raw_candidate_artifact_id=None,
        reason_codes=(),
        production_eligible=True,
        evaluation_only=False,
        reviewable=True,
        created_at=datetime.now(UTC),
    )
    revoke(stored)
    with pytest.raises(AutoReferenceRevokedError):
        stored.store.record_candidate(record)
    assert stored.store.candidates_for_job("job-1") == ()


def test_serialized_pipeline_input_cannot_recreate_use_authority(tmp_path: Path) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _approved(_support(EditOperationKind.REPLACE), executor)
    stored = Stored(tmp_path, support, verdict="mismatch")
    routed, _ = _prepare(stored, support, _resolved())
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    # Binary image inputs use the Python transport dump; private authority is absent.
    dumped = work.model_dump(mode="python")
    assert "auto_reference_use" not in dumped and "_auto_reference_use" not in dumped
    # Revalidation from public fields preserves the trusted plan/request objects,
    # but cannot reconstruct the registry's private executable authority.
    copied = CorrectionPipelineInput(**{key: getattr(work, key) for key in type(work).model_fields})
    result = CorrectionPipeline(
        auto_reference_store=stored.store,
        editor=unused,
        technical_verifier=unused,
        visual_verifier=unused,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(copied)
    assert result.reason_codes == ("auto_reference_authority_revoked",)


def test_expired_prepared_material_cannot_be_used(tmp_path: Path) -> None:
    stored = Stored(tmp_path, _support())
    bundle = next(
        item
        for item in stored.store.artifacts_for_job("job-1")
        if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
    )
    with (
        pytest.raises(AutoReferenceRevokedError, match="expired"),
        stored.store.auto_reference_use(
            "job-1",
            bundle_artifact_sha256=bundle.sha256,
            expires_at=stored.built.bundle.expires_at,
            now=lambda: NOW + timedelta(days=30),
        ),
    ):
        pytest.fail("expired cached bytes must not be dispatched")


def test_lease_io_failure_keeps_invalidation_retryable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored = Stored(tmp_path, _support())
    _, prepared = _prepare(stored, _support(), _resolved())
    assert prepared.use is not None
    original_open = os.open

    def deny_lease(path: Any, *args: Any, **kwargs: Any) -> int:
        if Path(path).name == "auto-reference-use.lock":
            raise PermissionError("test-owned lease refusal")
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", deny_lease)
        with pytest.raises(AutoReferencePurgeError) as failure:
            revoke(stored)
        assert failure.value.reason_code == "revoked_drain_incomplete"
        assert "lease is unavailable" in str(failure.value.__cause__)
    assert stored.store.auto_reference_purge_state("job-1") == "started"
    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(
            pytest.fail, "a failed physical purge must still invalidate authority"
        )
    assert sweep_auto_reference_retention(stored.store, now=NOW)
    assert stored.store.auto_reference_purge_state("job-1") == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("raise_from_route", [True, False])
async def test_coordinator_reports_revoked_attempt_as_failed(
    tmp_path: Path,
    raise_from_route: bool,
) -> None:
    from image_correction.candidate_coordinator import CandidateCoordinator, CandidateReviewMode
    from tests.unit.test_candidate_coordinator import passed_result, queue_candidate, route
    from tests.unit.test_candidate_coordinator import settings as coordinator_settings
    from tests.unit.test_correction_jobs import store

    job_store = store(tmp_path)
    job = queue_candidate(job_store, "job-1")
    job_store.add_artifact(
        "job-1", CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, "image/png", b"dummy"
    )
    cleaned: list[str] = []

    def execute(context: Any) -> Any:
        # The route double models either a guarded call refusing or an earlier
        # passing result reaching persistence after the revocation transaction.
        job_store.purge_auto_reference_images(context.job_id, reason="rights_revoked")
        if raise_from_route:
            raise AutoReferenceRevokedError("automatic reference authority revoked")
        return passed_result(context.job_id)

    coordinator = CandidateCoordinator(
        store=job_store,
        routes=(route("sdxl", execute, lambda: cleaned.append("cleanup")),),
        settings=coordinator_settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.FAILED
    assert outcome.reason_code == "auto_reference_authority_revoked"
    assert job_store.candidates_for_job(job.job_id) == ()
    assert cleaned == ["cleanup"]


@pytest.mark.asyncio
@pytest.mark.parametrize("configured", [True, False])
async def test_absent_references_retention_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured: bool,
) -> None:
    import image_correction.correction_jobs_api as api
    from image_correction.config import RuntimeSettings, load_runtime_settings
    from tests.unit.test_auto_reference_config import ROOT, _dev
    from tests.unit.test_correction_runtime import composed_runtime

    raw = _dev()
    raw["correction"].pop("references", None)
    if configured:
        raw["correction"]["service"]["auto_reference_retention_interval_seconds"] = 0.01
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(raw),
    )
    assert resolved.settings.correction is not None
    assert resolved.settings.correction.references is None
    # This legacy helper derives its root from the .tmp/tests/<case> layout.
    runtime_path = tmp_path / ".tmp" / "tests" / "runtime"
    runtime_path.mkdir(parents=True)
    runtime = composed_runtime(runtime_path)
    job, _, blob = populate(runtime.store)
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
    ):
        job = runtime.store.transition(job.job_id, state, expected_etag=job.etag)
    clock = NOW
    monkeypatch.setattr(api, "_utc_now", lambda: clock)
    observed = asyncio.Event()
    first_sweep = asyncio.Event()
    loop = asyncio.get_running_loop()
    original_sweep = sweep_auto_reference_retention

    def sweep(*args: Any, **kwargs: Any) -> Any:
        result = original_sweep(*args, **kwargs)
        loop.call_soon_threadsafe(first_sweep.set)
        if result:
            loop.call_soon_threadsafe(observed.set)
        return result

    monkeypatch.setattr(api, "sweep_auto_reference_retention", sweep)
    app = api.correction_jobs_app_from_runtime(
        resolved=resolved,
        runtime=runtime,
        planning_factory=unused,
        review_resolver=unused,
        review_importer=unused,
    )
    if not configured:
        with pytest.raises(ValueError, match="retained automatic references require"):
            async with app.router.lifespan_context(app):
                pytest.fail("unmaintained retained state must refuse startup")
        return
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(first_sweep.wait(), 15)
        assert (runtime.store._artifact_root / blob.relative_path).is_file()
        clock = NOW + timedelta(days=30)
        await asyncio.wait_for(observed.wait(), 15)
        with pytest.raises(CorrectionJobStoreError, match="purged"):
            runtime.store.read_artifact(blob.artifact_id)
