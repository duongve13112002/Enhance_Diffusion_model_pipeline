"""Attempt 5 authorization regressions; real CPU stores, synthetic consumer doubles."""

from __future__ import annotations

import asyncio
import copy
import gc
import pickle
import subprocess
import sys
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter

import image_correction
from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_artifacts import sweep_auto_reference_retention
from image_correction.auto_reference_execution import finalize_auto_reference_result
from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferenceRevokedError,
    AutoReferenceUse,
    dispatch_auto_reference_use,
    validate_auto_reference_subject,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind as Kind,
)
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import EditorResult, EditorResultStatus
from image_correction.support_assembly import (
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from tests.support.source_root import source_environment, source_root
from tests.unit.auto_reference_doubles import NOW
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_auto_reference_revocation import revoke
from tests.unit.test_auto_reference_use_guard import Recorder, attempt_for, lease_held, run_attempt
from tests.unit.test_candidate_coordinator import route
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask


@pytest.fixture(autouse=True)
def assert_source_origin() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(source_root())


def prepared_at(root: Path) -> tuple[Any, Any, Any]:
    # Generic lifetime probes need executable content under both branches. Use an
    # observed replacement with real support evidence; ADD-specific probes retain
    # their separate attestation requirement and never borrow this fixture's authority.
    support = _approved(_support(EditOperationKind.REPLACE), SamExecutor((_mask((1, 1, 5, 6)),)))
    stored = Stored(root, support, verdict="mismatch")
    routed, prepared = _prepare(stored, support, _resolved())
    return stored, routed, prepared


def test_public_construction_and_copying_cannot_mint_authority(tmp_path: Path) -> None:
    stored, _, prepared = prepared_at(tmp_path)
    with pytest.raises(TypeError):
        # The formerly public scalar constructor, including forged extended expiry.
        AutoReferenceUse(  # type: ignore[call-arg]
            stored.store,
            "job-1",
            bundle_artifact_sha256="a" * 64,
            expires_at=stored.built.bundle.expires_at + timedelta(days=1),
            now=lambda: stored.built.bundle.expires_at + timedelta(seconds=1),
        )
    with pytest.raises(AutoReferenceRevokedError):
        AutoReferenceUse(stored.registry, _key=object())
    for copier in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError, match="serialized or copied"):
            copier(prepared.use)
    rebuilt = object.__new__(AutoReferenceUse)
    rebuilt._issuer = prepared.use._issuer
    with pytest.raises(AutoReferenceRevokedError, match="not registered"):
        dispatch_auto_reference_use(rebuilt, True, pytest.fail, "rebuilt token ran")
    stored.registry._now = lambda: stored.built.bundle.expires_at + timedelta(seconds=1)
    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(pytest.fail, "expired registry evidence ran")


@pytest.mark.parametrize("job_id", ["job-1", "job-2"])
def test_foreign_store_or_job_never_dispatches_revoked_bytes(tmp_path: Path, job_id: str) -> None:
    donor, _, prepared = prepared_at(tmp_path / "donor")
    victim = attempt_for(tmp_path / "victim", EditOperationKind.REPLACE, composite=False)
    revoke(victim.stored)
    support = replace(victim.support, job_id=job_id, auto_reference_use=prepared.use)
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=SamExecutor((_mask((1, 1, 5, 6)),)),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    calls: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        calls.append("called")
        pytest.fail("foreign authority reached a consumer")

    result = CorrectionPipeline(
        auto_reference_store=victim.stored.store,
        editor=forbidden,
        technical_verifier=forbidden,
        visual_verifier=forbidden,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(work)
    assert not calls
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("auto_reference_authority_revoked",)
    assert donor.store.auto_reference_purge_state("job-1") == "none"


def test_subclass_is_refused_before_virtual_dispatch(tmp_path: Path) -> None:
    stored, support, prepared = prepared_at(tmp_path)

    class Forged(AutoReferenceUse):
        def dispatch(self, consumer: Any, *args: Any, **kwargs: Any) -> Any:
            return consumer(*args, **kwargs)

    forged = object.__new__(Forged)
    forged._issuer = prepared.use._issuer
    replace(support, auto_reference_use=forged)
    revoke(stored)
    calls: list[bool] = []
    with pytest.raises(AutoReferenceRevokedError):
        dispatch_auto_reference_use(forged, True, lambda: calls.append(True))
    assert calls == []


def test_adapter_and_model_copy_preserve_identity_but_issuer_must_stay_live(tmp_path: Path) -> None:
    attempt = attempt_for(tmp_path, EditOperationKind.ADD, composite=False)
    adapted = TypeAdapter(SupportAssemblyRequest).validate_python(attempt.support)
    assert adapted.auto_reference_use is attempt.prepared.use
    copied = attempt.work.model_copy()
    assert copied._auto_reference_use is attempt.prepared.use
    use = attempt.prepared.use
    attempt.stored.registry = None
    gc.collect()
    with pytest.raises(AutoReferenceRevokedError, match="no longer live"):
        use.dispatch(pytest.fail, "dead issuer ran")


def test_only_minted_same_job_same_store_sources_dispatch(tmp_path: Path) -> None:
    stored, _, prepared = prepared_at(tmp_path / "owner")
    donor, _, foreign = prepared_at(tmp_path / "foreign")
    other, _, _ = prepared_at(tmp_path / "other")

    class Subclass(AutoReferenceUse):
        pass

    @settings(max_examples=20)
    @given(
        source=st.sampled_from(["minted", "copied", "rebuilt", "subclassed", "foreign"]),
        same_job=st.booleans(),
        same_store=st.booleans(),
    )
    def check(source: str, same_job: bool, same_store: bool) -> None:
        use = prepared.use
        if source in {"copied", "rebuilt", "subclassed"}:
            use = object.__new__(Subclass if source == "subclassed" else AutoReferenceUse)
            if source != "rebuilt":
                use._issuer = prepared.use._issuer
        elif source == "foreign":
            use = foreign.use
        store = stored.store if same_store else other.store
        calls: list[bool] = []
        allowed = source == "minted" and same_job and same_store
        try:
            validate_auto_reference_subject(use, "job-1" if same_job else "job-2", store)
            dispatch_auto_reference_use(use, True, lambda: calls.append(True))
        except AutoReferenceRevokedError:
            assert not allowed
        assert calls == ([True] if allowed else [])

    check()
    assert donor.store is not stored.store


def test_fresh_interpreter_cannot_reconstruct_authority(tmp_path: Path) -> None:
    program = """
import os
from pathlib import Path
import image_correction
expected = Path(os.environ['PYTHONPATH']).resolve()
assert Path(image_correction.__file__).resolve().is_relative_to(expected)
from image_correction.correction_jobs import (
    AutoReferenceUse, AutoReferenceRevokedError, dispatch_auto_reference_use,
)
try:
    AutoReferenceUse(None, 'job-1', bundle_artifact_sha256='a' * 64,
                     expires_at='2099-01-01', now=lambda: None)
except TypeError:
    pass
else:
    raise AssertionError('scalar reconstruction succeeded')
use = object.__new__(AutoReferenceUse)
try:
    dispatch_auto_reference_use(use, True, lambda: print('UNAUTHORIZED'))
except AutoReferenceRevokedError:
    print('refused without live registry')
else:
    raise AssertionError('reconstruction dispatched')
"""
    result = subprocess.run(
        # Unresolved: on Linux the venv interpreter is a symlink, and resolving it starts the
        # base interpreter without the venv's site-packages.
        [sys.executable, "-B", "-c", program],
        env=source_environment(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    # CI prints one line per failure (--tb=line); put the exception line first.
    assert result.returncode == 0, " | ".join(reversed(result.stderr.strip().splitlines()[-4:]))
    assert result.stdout.strip() == "refused without live registry"


@pytest.mark.parametrize("revoked", [False, True])
@pytest.mark.parametrize(
    "error_type",
    [
        RuntimeError,
        TimeoutError,
        asyncio.CancelledError,
        KeyboardInterrupt,
        SystemExit,
        BaseException,
    ],
)
def test_every_exception_exit_rechecks_and_releases(
    tmp_path: Path, revoked: bool, error_type: type[BaseException]
) -> None:
    stored, _, prepared = prepared_at(tmp_path)
    failure = error_type("labelled consumer failure")

    def fail() -> None:
        if revoked:
            with pytest.raises(AutoReferencePurgeError):
                revoke(stored)
        raise failure

    interrupt = error_type in (asyncio.CancelledError, KeyboardInterrupt, SystemExit)
    expected = error_type if interrupt or not revoked else AutoReferenceRevokedError
    with pytest.raises(expected) as caught:
        prepared.use.dispatch(fail)
    assert not lease_held(stored.store)
    grant = stored.registry._auto_reference_grant(prepared.use)
    assert grant.active.acquire(blocking=False)
    grant.active.release()
    if revoked:
        assert stored.store.get_job("job-1").reason_code == "auto_reference_authority_revoked"
        assert (
            isinstance(caught.value.__cause__, AutoReferenceRevokedError)
            if interrupt
            else caught.value.__cause__ is failure
        )
        stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")
        assert stored.store.auto_reference_purge_state("job-1") == "completed"
    else:
        assert caught.value is failure
        assert prepared.use.dispatch(lambda: "released") == "released"


@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize("timing", ["before", "after_raw", "registration", "after_commit"])
def test_revocation_leaves_no_derived_candidate_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, composite: bool, timing: str
) -> None:
    attempt = attempt_for(tmp_path, EditOperationKind.ADD, composite=composite)
    store = attempt.stored.store
    _, final = run_attempt(attempt, Recorder(store, lambda: None))
    assert final.editor_result.candidate is not None
    original_add = store.add_artifact
    original_record = store.record_candidate

    def add(*args: Any, **kwargs: Any) -> Any:
        result = original_add(*args, **kwargs)
        if timing == "after_raw" and args[1] is Kind.RAW_CANDIDATE:
            revoke(attempt.stored)
        return result

    def record(*args: Any, **kwargs: Any) -> Any:
        if timing == "registration":
            revoke(attempt.stored)
        return original_record(*args, **kwargs)

    monkeypatch.setattr(store, "add_artifact", add)
    monkeypatch.setattr(store, "record_candidate", record)
    if timing == "before":
        revoke(attempt.stored)

    # The stand-in carries the real reason-code recorder (decisions 384, 397); this local route
    # is not a soft-guide route, so the recorder never reads a user mask. The job holds no plan-less
    # dispatch record (decision 1050), which the real readers below find in the store.
    coordinator = SimpleNamespace(_store=store)
    for reader in ("_holds_unplanned_record", "_unplanned_tokens"):
        setattr(coordinator, reader, partial(getattr(CandidateCoordinator, reader), coordinator))
    coordinator._recorded_reason_codes = partial(
        CandidateCoordinator._recorded_reason_codes, coordinator
    )

    def persist() -> None:
        CandidateCoordinator._persist_candidate(
            coordinator,
            route("local", lambda _: final, lambda: None),
            0,
            final,
        )

    if timing == "after_commit":
        persist()
        revoke(attempt.stored)
    else:
        with pytest.raises(AutoReferenceRevokedError):
            persist()
    assert store.auto_reference_purge_state("job-1") == "completed"
    assert not list((store.artifact_root / "job-1").glob("*candidate-*.blob"))
    assert not list((store.artifact_root / "job-1").glob("final_report-*.blob"))
    assert not list((store.artifact_root / "job-1").glob("support_mask-*.blob"))


def test_rights_purge_drains_outputs_after_normal_terminal_cleanup(tmp_path: Path) -> None:
    stored, _, _ = prepared_at(tmp_path)
    record, _ = stored.store.add_artifact("job-1", Kind.RAW_CANDIDATE, "image/png", b"candidate")
    path = stored.store.artifact_path(record.artifact_id)
    stored.store.purge_auto_reference_images("job-1", reason="job_ended")
    assert path.exists()
    assert stored.store.read_artifact(record.artifact_id) == b"candidate"
    stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert not path.exists()
    with pytest.raises(AutoReferenceRevokedError):
        stored.store.read_artifact(record.artifact_id)


def test_identity_missing_authority_uses_the_same_revocation_error(tmp_path: Path) -> None:
    attempt = attempt_for(tmp_path, EditOperationKind.ADD, composite=False)
    _, final = run_attempt(attempt, Recorder(attempt.stored.store, lambda: None))
    with pytest.raises(Exception, match="current use authority") as caught:
        finalize_auto_reference_result(
            final,
            replace(attempt.prepared, use=None),
            registry=attempt.stored.registry,
            authorization=attempt.stored.authorization,
            resolved=_resolved(),
            support=attempt.support,
            judge=None,
            owner_run_id="job-1",
            deadline_monotonic=float("inf"),
        )
    assert type(caught.value) is AutoReferenceRevokedError


def test_revoke_between_file_write_and_artifact_registration_cleans_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import correction_jobs as store_module

    stored, _, _ = prepared_at(tmp_path)
    original = store_module.publish_no_clobber
    seen: list[bool] = []

    def publish_then_revoke(source: Any, destination: Any) -> bool:
        created = original(source, destination)
        if Path(destination).name.startswith("raw_candidate-"):
            seen.append(True)
            revoke(stored)
        return created

    monkeypatch.setattr(store_module, "publish_no_clobber", publish_then_revoke)
    with pytest.raises(AutoReferenceRevokedError):
        stored.store.add_artifact("job-1", Kind.RAW_CANDIDATE, "image/png", b"derived")
    assert seen == [True]
    assert not list((stored.store.artifact_root / "job-1").glob("raw_candidate-*.blob"))
    assert not [a for a in stored.store.artifacts_for_job("job-1") if a.kind is Kind.RAW_CANDIDATE]


@pytest.mark.parametrize("selector", ["owner", "record_ids", "rights_policy_ids", "blob_ids"])
def test_notice_after_normal_purge_remains_discoverable_until_outputs_drain(
    tmp_path: Path, selector: str
) -> None:
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    record, _ = store.add_artifact("job-1", Kind.RAW_CANDIDATE, "image/png", b"candidate")
    path = store.artifact_path(record.artifact_id)
    store.purge_auto_reference_images("job-1", reason="job_ended")
    with store._auto_reference_lease("job-1"):
        with pytest.raises(AutoReferencePurgeError):
            revoke(stored, selector)
        assert store.auto_reference_purge_state("job-1") == "started"
        assert store.auto_reference_purge_targets() == ("job-1",)
        with pytest.raises(AutoReferenceRevokedError):
            store.read_artifact(record.artifact_id)
    assert sweep_auto_reference_retention(store, now=NOW)
    assert store.auto_reference_purge_state("job-1") == "completed"
    assert store.auto_reference_purge_targets(include_retained_outputs=True) == ()
    assert not path.exists()


def test_interrupt_precedence_survives_lease_release_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.correction_jobs as jobs

    stored, _, prepared = prepared_at(tmp_path)
    original_unlock = jobs._unlock_file

    def broken_unlock(descriptor: int) -> None:
        original_unlock(descriptor)
        raise OSError("labelled release failure after unlocking")

    def interrupt() -> None:
        with pytest.raises(AutoReferencePurgeError):
            revoke(stored)
        raise KeyboardInterrupt("labelled interrupt")

    with monkeypatch.context() as patch:
        patch.setattr(jobs, "_unlock_file", broken_unlock)
        with pytest.raises(KeyboardInterrupt, match="labelled interrupt"):
            prepared.use.dispatch(interrupt)
    assert stored.store.get_job("job-1").reason_code == "auto_reference_authority_revoked"
    assert not lease_held(stored.store)
    stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")


@pytest.mark.parametrize("consuming_store", ["missing", "foreign", "same"])
def test_consuming_pipeline_binds_store_independently_of_carried_token(
    tmp_path: Path, consuming_store: str
) -> None:
    attempt = attempt_for(tmp_path / "owner", EditOperationKind.ADD, composite=False)
    other, _, _ = prepared_at(tmp_path / "other")
    stores = {"missing": None, "foreign": other.store, "same": attempt.stored.store}
    calls: list[str] = []

    def editor(request: Any, instruction: Any) -> EditorResult:
        calls.append(request.request_id)
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("labelled_double",),
        )

    def unused(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("unsupported editor must stop verification")

    result = CorrectionPipeline(
        editor=editor,
        technical_verifier=unused,
        visual_verifier=unused,
        preservation=NATIVE_ONLY_PRESERVATION,
        auto_reference_store=stores[consuming_store],
    ).run(attempt.work.model_copy())
    assert len(calls) == (consuming_store == "same")
    if consuming_store != "same":
        assert result.reason_codes == ("auto_reference_authority_revoked",)


@pytest.mark.parametrize(
    "kind",
    [
        Kind.RAW_CANDIDATE,
        Kind.COMPOSITE_CANDIDATE,
        Kind.SUPPORT_MASK,
        Kind.TECHNICAL_REPORT,
        Kind.VISUAL_REPORT,
        Kind.FINAL_REPORT,
    ],
)
def test_every_derived_artifact_kind_is_drained_and_refuses_late_writes(
    tmp_path: Path, kind: Kind
) -> None:
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    record, _ = store.add_artifact("job-1", kind, "application/octet-stream", b"derived")
    path = store.artifact_path(record.artifact_id)
    revoke(stored)
    assert not path.exists()
    with pytest.raises(AutoReferenceRevokedError):
        store.read_artifact(record.artifact_id)
    with pytest.raises(AutoReferenceRevokedError):
        store.add_artifact("job-1", kind, "application/octet-stream", b"late-derived")
    assert not list((store.artifact_root / "job-1").glob(f"{kind.value}-*.blob"))
