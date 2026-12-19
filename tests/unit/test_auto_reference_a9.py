"""A9 phase, final deadline and configuration regressions; offline CPU evidence."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import inspect
import random
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from image_correction import auto_reference_access as access
from image_correction.auto_reference_artifacts import sweep_auto_reference_retention
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_jobs import (
    AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
    AutoReferenceHandoffBusyError,
    AutoReferencePurgeError,
    AutoReferencePurgeNotCommittedError,
    AutoReferencePurgeStateUnknownError,
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobStoreError,
)
from image_correction.reviewed_authorizations import _canonical_json, runtime_config_sha256
from tests.support.generation_polarity import with_edit_judge, with_test_authority
from tests.support.module_view import ModuleView
from tests.support.profile_identity_history import pre_candidate_check_profile_payload
from tests.support.repin_638 import repin_row
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_auto_reference_a8 import peer_for
from tests.unit.test_auto_reference_a8_fix1 import revoke_http
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_config import _references
from tests.unit.test_auto_reference_off_golden import EXPECTED_PROFILE_DIGESTS
from tests.unit.test_auto_reference_one_door import first_image


def revoke(root, store, entry, expected):
    """Exercise real public, U-owning locked or in-memory ASGI entry points."""
    if entry == "api":
        response = asyncio.run(revoke_http(root, store, store.get_job("job-1").etag))
        status, code = {
            AutoReferencePurgeNotCommittedError: (409, "auto_reference_revocation_not_committed"),
            AutoReferencePurgeError: (409, "auto_reference_revocation_incomplete"),
            AutoReferencePurgeStateUnknownError: (503, "auto_reference_revocation_state_unknown"),
        }[expected]
        assert (response.status_code, response.json()) == (status, {"error": code})
    else:
        with pytest.raises(expected) as failure:
            if entry == "locked":
                with store._auto_reference_lease("job-1"):
                    store._purge_auto_reference_images_locked("job-1", reason="rights_revoked")
            else:
                store.purge_auto_reference_images("job-1", reason="rights_revoked")
        assert type(failure.value) is expected
        assert failure.value.reason_code == expected.reason_code


@pytest.mark.parametrize("entry", ["public", "locked", "api"])
@pytest.mark.parametrize("earlier", ["job_ended", "rights_expired", "rights_unverifiable"])
def test_unrelated_marker_never_establishes_this_revocation(tmp_path, entry, earlier):
    """R2-C1: a real earlier purge and peer B cannot certify an unwritten reason."""
    stored, _, _ = prepared_at(tmp_path / "authority")
    store = stored.store
    derived, _ = store.add_artifact(
        "job-1", CorrectionArtifactKind.TECHNICAL_REPORT, "application/json", b'{"a9":1}'
    )
    output = store.artifact_root / derived.relative_path
    store.purge_auto_reference_images("job-1", reason=earlier)
    store._limits = store._limits.model_copy(update={"busy_timeout_ms": 20})
    with peer_for(store) as peer:
        assert peer.call("hold-b") == "B"
        try:
            revoke(tmp_path, store, entry, AutoReferencePurgeNotCommittedError)
        finally:
            assert peer.call("release-b") == "released"
    assert store._auto_reference_purge_reasons("job-1") == ({earlier}, {earlier})
    assert output.exists() == (earlier == "job_ended")
    # Retrying the requested reason actually publishes D and drains retained output.
    store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert "rights_revoked" in set.union(*store._auto_reference_purge_reasons("job-1"))
    assert not output.exists()


@pytest.mark.parametrize("entry", ["public", "locked", "api"])
@pytest.mark.parametrize("fault", ["read", "missing"])
def test_interrupted_d_first_inspection_is_unknown(tmp_path, monkeypatch, entry, fault):
    """FIX1-SOL-F1: a genuine prior D, including real missing payload I/O."""
    stored, _, prepared = prepared_at(tmp_path / "authority")
    store = stored.store
    derived, _ = store.add_artifact(
        "job-1", CorrectionArtifactKind.TECHNICAL_REPORT, "application/json", b'{"a9":2}'
    )
    with peer_for(store) as peer, store._auto_reference_lease("job-1"):
        assert peer.call("purge") == "revoked_drain_incomplete"
    assert store.auto_reference_purge_state("job-1") == "started"
    payload = None
    if fault == "read":

        def unreadable(job):
            raise CorrectionJobStoreError("test-owned unavailable marker inspection")

        monkeypatch.setattr(store, "_auto_reference_purge_reasons", unreadable)
    else:
        marker = next(
            item
            for item in store.artifacts_for_job("job-1")
            if item.media_type == AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE
        )
        path = store.artifact_root / marker.relative_path
        payload = path.read_bytes()
        path.unlink()
    with pytest.raises((AutoReferenceRevokedError, CorrectionJobStoreError)):
        prepared.use.require_current()
    try:
        revoke(tmp_path, store, entry, AutoReferencePurgeStateUnknownError)
    finally:
        monkeypatch.undo()
        if payload is not None:
            path.write_bytes(payload)  # Test-only repair of the exact missing payload.
    assert "job-1" in store.auto_reference_purge_targets()
    assert sweep_auto_reference_retention(store, now=stored.registry.auto_reference_now())
    assert not (store.artifact_root / derived.relative_path).exists()
    assert store.auto_reference_purge_state("job-1") == "completed"


@pytest.mark.parametrize("entry", ["public", "locked", "api"])
def test_observed_d_survives_later_inspection_failure(tmp_path, monkeypatch, entry):
    stored, _, _ = prepared_at(tmp_path / "authority")
    store = stored.store
    original = store._auto_reference_purge_reasons
    inspections = []

    def inspect_marker(job):
        inspections.append(job)
        if len(inspections) > 1:
            raise CorrectionJobStoreError("test-owned second inspection failure")
        return original(job)

    monkeypatch.setattr(store, "_auto_reference_purge_reasons", inspect_marker)
    revoke(tmp_path, store, entry, AutoReferencePurgeError)
    monkeypatch.undo()
    assert store.auto_reference_purge_state("job-1") == "started"


@pytest.mark.parametrize("entry", ["public", "locked", "api"])
@pytest.mark.parametrize("reconcile", [False, True])
@pytest.mark.parametrize("observed_first", [False, True])
def test_partial_inspection_preserves_observed_d(
    tmp_path, monkeypatch, entry, reconcile, observed_first
):
    """A validated D remains evidence when the next marker payload is unreadable."""
    stored, _, _ = prepared_at(tmp_path / "authority")
    store = stored.store
    original_add = store.add_artifact

    def publish_then_fail(*args):
        original_add(*args)
        original_add(
            "job-1",
            CorrectionArtifactKind.AUTO_REFERENCE_PURGE,
            AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
            b"test-owned invalid later marker",
        )
        raise OSError("test-owned post-commit cleanup failure")

    if reconcile:
        monkeypatch.setattr(store, "add_artifact", publish_then_fail)
    else:
        store._mark_auto_reference_purge("job-1", "rights_revoked")
        original_add(
            "job-1",
            CorrectionArtifactKind.AUTO_REFERENCE_PURGE,
            AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
            b"test-owned invalid later marker",
        )
    # The real enumeration is ordered by artifact identity. Make both causal read
    # orders deterministic without forging a marker or an outcome exception.
    original_records = store.artifacts_for_job

    invalid_size = len(b"test-owned invalid later marker")

    def ordered_records(job):
        return tuple(
            sorted(
                original_records(job),
                key=lambda item: item.size_bytes == invalid_size,
                reverse=not observed_first,
            )
        )

    monkeypatch.setattr(store, "artifacts_for_job", ordered_records)
    revoke(
        tmp_path,
        store,
        entry,
        AutoReferencePurgeError if observed_first else AutoReferencePurgeStateUnknownError,
    )


@pytest.mark.parametrize("asynchronous", [False, True])
def test_monotonic_cap_expires_during_validation_before_h(tmp_path, monkeypatch, asynchronous):
    """FIX1-SOL-F2: expiry inside B plus wall rollback must never reach transport."""
    stored, _, prepared = prepared_at(tmp_path)
    now = stored.registry.auto_reference_now()
    with stored.store._write_transaction() as connection:
        connection.execute(
            "UPDATE correction_jobs SET deadline_at = ? WHERE job_id = ?",
            ((now + timedelta(seconds=0.02)).isoformat(), "job-1"),
        )
    monotonic = [100.0]
    validated, sent = [], []
    original = type(prepared.use).require_current

    def validate(use):
        original(use)
        if inspect.currentframe().f_back.f_code.co_name == "hand_off":
            validated.append(True)
            monotonic[0] = 100.03
            stored.registry._now = lambda: now - timedelta(seconds=1)

    monkeypatch.setattr(type(prepared.use), "require_current", validate)
    monkeypatch.setattr(access, "time", ModuleView(access.time, monotonic=lambda: monotonic[0]))

    async def invoke(value):
        sent.append(value)

    def consume():
        plan = access.ReferenceWireValue(first_image(prepared), "bytes")
        if asynchronous:
            return asyncio.run(access.release_to_transport_async(plan, invoke))
        return access.release_to_transport(plan, sent.append)

    with pytest.raises(AutoReferenceRevokedError, match="retry deadline expired"):
        prepared.use.dispatch(consume)
    assert validated == [True] and sent == []


@pytest.mark.parametrize("asynchronous", [False, True])
def test_nonbusy_refusal_is_not_retried_or_relabelled(tmp_path, monkeypatch, asynchronous):
    """Claude MX1: assert exact reservation count and preserve the non-BUSY type."""
    stored, _, prepared = prepared_at(tmp_path)
    original = stored.store._connection
    reservations, sent = [], []

    @contextmanager
    def connection(*, nonblocking=False):
        if nonblocking:
            reservations.append(True)
            raise CorrectionJobStoreError("test-owned private open failure")
        with original() as value:
            yield value

    monkeypatch.setattr(stored.store, "_connection", connection)

    async def invoke(value):
        sent.append(value)

    def consume():
        plan = access.ReferenceWireValue(first_image(prepared), "bytes")
        if asynchronous:
            return asyncio.run(access.release_to_transport_async(plan, invoke))
        return access.release_to_transport(plan, sent.append)

    with pytest.raises(AutoReferenceRevokedError) as failure:
        prepared.use.dispatch(consume)
    assert not isinstance(failure.value, AutoReferenceHandoffBusyError)
    assert reservations == [True] and sent == []


@pytest.mark.parametrize("callback", ["sample", "comparison"])
def test_final_monotonic_callback_precedes_local_recheck(tmp_path, monkeypatch, callback):
    """D6 also covers the newly sampled clock, including comparison coercion."""
    stored, _, prepared = prepared_at(tmp_path)
    assert stored.registry is not None  # Retain the issuer: the use holds a weak reference.
    sent, revoked = [], []

    def clock():
        if inspect.currentframe().f_back.f_code.co_name == "_check_release":
            scope = access._SCOPE.get()

            def revoke_scope():
                scope.active = False
                revoked.append(True)

            if callback == "sample":
                revoke_scope()
            else:

                class Comparison:
                    def __bool__(self):
                        revoke_scope()
                        return False

                class Sample(float):
                    def __ge__(self, other):
                        return Comparison()

                return Sample(100.0)
        return 100.0

    monkeypatch.setattr(access, "time", ModuleView(access.time, monotonic=clock))
    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(
            lambda: access.release_to_transport(
                access.ReferenceWireValue(first_image(prepared), "bytes"), sent.append
            )
        )
    assert revoked == [True] and sent == []


@pytest.mark.parametrize("profile", sorted(EXPECTED_PROFILE_DIGESTS))
def test_retry_digest_changes_only_in_auto_mode(profile):
    """R2-C2 siblings: absent/off invariant, on policy binding, lossless Python dump."""
    resolved = load_runtime_settings(profile, Path.cwd())
    payload = resolved.settings.model_dump(mode="python")
    for mode in (None, "off", "auto"):
        data = copy.deepcopy(payload)
        if mode is not None:
            data["correction"]["references"] = (
                _references()
                if mode == "auto"
                else resolved.settings.correction.references.model_dump(mode="python")
            )
        if mode == "auto":
            planner = resolved.settings.requirement_planner
            if planner is not None and planner.planner_provider_id == "gemini":
                # ``language_fields: required`` is refused for a Gemini planner (no acceptance
                # evidence), so this profile takes the labelled frozen-bundle reuse instead.
                data["correction"]["references"]["frozen_reuse_unproven_negation"] = "allow"
            else:
                # C11 e1: ``auto`` must be able to admit a keyword; labelled test-only stand-in.
                # Decision 706: no authority under ``ledger``, so the ``vlm`` judge decides.
                with_test_authority(with_edit_judge(data))
            # Decision 1011: automatic references use the reference judge role; bind it.
            bind_used_roles(data)
        base = RuntimeSettings.model_validate(data)
        changed = copy.deepcopy(data)
        changed["correction"]["store"].update(
            handoff_max_attempts=7, handoff_retry_backoff_seconds=0.123
        )
        other = RuntimeSettings.model_validate(changed)
        first = base.model_dump(mode="json")
        second = other.model_dump(mode="json")
        h1 = runtime_config_sha256(replace(resolved, settings=base))
        h2 = runtime_config_sha256(replace(resolved, settings=other))
        if mode == "auto":
            assert h1 != h2
        else:
            assert h1 == h2
            historical = pre_candidate_check_profile_payload(base, profile)
            assert (
                hashlib.sha256(_canonical_json(historical)).hexdigest()
                == repin_row("a2", profile)["new"]
            )
        assert first["correction"]["store"].pop("handoff_max_attempts") == 3
        assert second["correction"]["store"].pop("handoff_max_attempts") == 7
        assert first["correction"]["store"].pop("handoff_retry_backoff_seconds") == 0.05
        assert second["correction"]["store"].pop("handoff_retry_backoff_seconds") == 0.123
        assert first == second
        rebuilt = RuntimeSettings.model_validate(other.model_dump(mode="python"))
        assert rebuilt.correction.store.handoff_max_attempts == 7
        assert rebuilt.correction.store.handoff_retry_backoff_seconds == 0.123


def test_randomized_two_process_outcome_recovery(tmp_path, monkeypatch):
    schedules = [
        (prior_d, entry) for prior_d in (False, True) for entry in ("public", "locked", "api")
    ]
    random.Random(1769).shuffle(schedules)
    for index, (prior_d, entry) in enumerate(schedules):
        root = tmp_path / str(index)
        stored, _, _ = prepared_at(root / "authority")
        store = stored.store
        store._limits = store._limits.model_copy(update={"busy_timeout_ms": 20})
        output, _ = store.add_artifact(
            "job-1", CorrectionArtifactKind.TECHNICAL_REPORT, "application/json", b'{"a9":3}'
        )
        store.purge_auto_reference_images("job-1", reason="job_ended")
        with peer_for(store) as peer:
            if prior_d:
                with store._auto_reference_lease("job-1"):
                    assert peer.call("purge") == "revoked_drain_incomplete"
                original = store._auto_reference_purge_reasons

                def unavailable(job):
                    raise CorrectionJobStoreError("test-owned observation failure")

                monkeypatch.setattr(store, "_auto_reference_purge_reasons", unavailable)
                revoke(root, store, entry, AutoReferencePurgeStateUnknownError)
                monkeypatch.setattr(store, "_auto_reference_purge_reasons", original)
                assert "job-1" in store.auto_reference_purge_targets()
            else:
                assert peer.call("hold-b") == "B"
                try:
                    revoke(root, store, entry, AutoReferencePurgeNotCommittedError)
                finally:
                    assert peer.call("release-b") == "released"
                assert "job-1" not in store.auto_reference_purge_targets()
            assert peer.call("purge") == "committed"
        assert not (store.artifact_root / output.relative_path).exists()
        assert store.auto_reference_purge_state("job-1") == "completed"
