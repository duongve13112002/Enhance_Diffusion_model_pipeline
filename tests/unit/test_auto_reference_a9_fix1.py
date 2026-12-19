"""A9 fix-1 review probes, tracked with offline stores and transport doubles."""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import math
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from image_correction import auto_reference_access as access
from image_correction.auto_reference_artifacts import sweep_auto_reference_retention
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.correction_jobs import (
    AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
    AutoReferencePurgeError,
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobStoreError,
)
from image_correction.correction_runtime import correction_settings_from_runtime
from image_correction.embedding_live_smoke import _config_sha256 as embedding_config_sha256
from image_correction.r1_cli_manifests import runtime_settings_sha256
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.wp8_evaluation import planning_identity
from tests.support.generation_polarity import with_edit_judge, with_test_authority
from tests.support.module_view import ModuleView
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_config import _references
from tests.unit.test_auto_reference_one_door import first_image


@pytest.mark.parametrize("mode", [None, "off", "auto"])
def test_complete_dumps_and_identity_only_retry_projection(tmp_path, mode):
    resolved = load_runtime_settings("configs/dev.yaml", Path.cwd())
    payload = resolved.settings.model_dump(mode="python")
    if mode is not None:
        payload["correction"]["references"] = (
            _references()
            if mode == "auto"
            else resolved.settings.correction.references.model_dump(mode="python")
        )
    if mode == "auto":
        # C11 e1: ``auto`` must be able to admit a keyword; labelled test-only stand-in.
        # Decision 706: no authority under ``ledger``, so the ``vlm`` judge decides (dev keeps
        # merged_vlm off).
        with_test_authority(with_edit_judge(payload))
        bind_used_roles(payload)
    baseline = replace(resolved, settings=RuntimeSettings.model_validate(payload))
    changed = copy.deepcopy(payload)
    changed["correction"]["store"].update(
        handoff_max_attempts=7, handoff_retry_backoff_seconds=0.123
    )
    other = replace(resolved, settings=RuntimeSettings.model_validate(changed))
    for dump in (
        other.settings.model_dump(mode="json"),
        json.loads(other.settings.model_dump_json()),
        other.settings.model_dump(mode="json", include={"correction"}),
        runtime_settings_profile_payload(other.settings),
    ):
        assert dump["correction"]["store"]["handoff_max_attempts"] == 7
        assert dump["correction"]["store"]["handoff_retry_backoff_seconds"] == 0.123
    profile = tmp_path / "configs" / "profile.yaml"
    profile.parent.mkdir()
    profile.write_text(
        yaml.safe_dump(runtime_settings_profile_payload(other.settings)), encoding="utf-8"
    )
    reloaded = load_runtime_settings("configs/profile.yaml", tmp_path)
    assert reloaded.settings.correction.store == other.settings.correction.store
    for digest in (
        runtime_config_sha256,
        runtime_settings_sha256,
        embedding_config_sha256,
        lambda item: correction_settings_from_runtime(item).config_sha256,
        lambda item: planning_identity(item, include_store=True),
    ):
        assert (digest(baseline) != digest(other)) == (mode == "auto")
    assert planning_identity(baseline, include_store=False) == planning_identity(
        other, include_store=False
    )


def test_off_planning_identity_ignores_retry_policy():
    """N3: exercise the direct store consumer independently of general dumps."""
    resolved = load_runtime_settings("configs/dev.yaml", Path.cwd())
    data = resolved.settings.model_dump(mode="python")
    data["correction"]["store"].update(handoff_max_attempts=7, handoff_retry_backoff_seconds=0.123)
    other = replace(resolved, settings=RuntimeSettings.model_validate(data))
    assert planning_identity(resolved, include_store=True) == planning_identity(
        other, include_store=True
    )


@pytest.mark.parametrize(
    "reasons",
    [
        ("job_ended",),
        ("rights_revoked",),
        ("rights_expired",),
        ("rights_unverifiable",),
        ("job_ended", "rights_revoked"),
    ],
)
def test_interrupted_purge_sweep_resumes_committed_reason(tmp_path, monkeypatch, reasons):
    """Claude C2: sharing violation must not upgrade job-end cleanup to rights loss."""
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    output, _ = store.add_artifact(
        "job-1", CorrectionArtifactKind.FINAL_REPORT, "application/json", b'{"final":true}'
    )
    output_path = store.artifact_root / output.relative_path
    image = next(
        row
        for row in store.artifacts_for_job("job-1")
        if row.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
    )
    blocked_path = store.artifact_root / image.relative_path
    original = Path.unlink

    def sharing_violation(path, *args, **kwargs):
        if path == blocked_path:
            raise PermissionError("test-owned sharing violation")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", sharing_violation)
        for reason in reasons:
            with pytest.raises(AutoReferencePurgeError):
                store.purge_auto_reference_images("job-1", reason=reason)
    assert store._auto_reference_purge_reasons("job-1") == (set(reasons), set())
    results = sweep_auto_reference_retention(store, now=stored.registry.auto_reference_now())
    expected = min(set(reasons) - {"job_ended"} or set(reasons))
    assert [result.reason for result in results] == [expected]
    assert store._auto_reference_purge_reasons("job-1") == (set(reasons), {expected})
    assert not blocked_path.exists()
    assert output_path.exists() == (expected == "job_ended")


@pytest.mark.parametrize("failure", ["new_started", "completion", "inspection"])
def test_committed_rights_recovery_needs_no_new_marker(tmp_path, monkeypatch, failure):
    """N1: known D survives failed writes/observation and never says not_committed."""
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    output, _ = store.add_artifact(
        "job-1", CorrectionArtifactKind.FINAL_REPORT, "application/json", b'{"final":true}'
    )
    store._mark_auto_reference_purge("job-1", "rights_revoked")
    original_add = store.add_artifact
    original_purge = store.purge_auto_reference_images

    def add(*args, **kwargs):
        if failure == "completion" or args[2] == AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE:
            raise OSError("test-owned disk full")
        return original_add(*args, **kwargs)

    def purge(*args, **kwargs):
        if failure == "inspection":

            def unreadable(job):
                raise CorrectionJobStoreError("test-owned later inspection failure")

            monkeypatch.setattr(store, "_auto_reference_purge_reasons", unreadable)
        return original_purge(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(store, "add_artifact", add)
        patch.setattr(store, "purge_auto_reference_images", purge)
        if failure == "new_started":
            results = sweep_auto_reference_retention(
                store, now=stored.registry.auto_reference_now()
            )
            assert results[0].reason == "rights_revoked"
        else:
            with pytest.raises(AutoReferencePurgeError) as raised:
                sweep_auto_reference_retention(store, now=stored.registry.auto_reference_now())
            assert raised.value.reason_code == "revoked_drain_incomplete"
    assert (store.artifact_root / output.relative_path).exists() == (failure == "inspection")


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("bound", ["request", "lease"])
@pytest.mark.parametrize("boundary", [-0.000001, 0.0, 0.01])
def test_forward_aware_deadline_at_h(tmp_path, monkeypatch, asynchronous, bound, boundary):
    """Sol R1: request now+20ms; at H jump forward while monotonic stays still."""
    stored, _, prepared = prepared_at(tmp_path)
    now = stored.registry.auto_reference_now()
    request_deadline = now + (timedelta(seconds=0.02) if bound == "request" else timedelta(days=1))
    with stored.store._write_transaction() as connection:
        connection.execute(
            "UPDATE correction_jobs SET deadline_at=? WHERE job_id=?",
            (request_deadline.isoformat(), "job-1"),
        )
    sent, checked = [], []
    original = type(prepared.use).require_current

    def validate(use):
        original(use)
        if inspect.currentframe().f_back.f_code.co_name == "hand_off":
            checked.append(True)
            deadline = (
                request_deadline if bound == "request" else access._SCOPE.get().lease.deadline
            )
            stored.registry._now = lambda: deadline + timedelta(seconds=boundary)

    monkeypatch.setattr(type(prepared.use), "require_current", validate)
    monkeypatch.setattr(access, "time", ModuleView(access.time, monotonic=lambda: 100.0))

    async def invoke(value):
        sent.append(bool(value))

    def consume():
        plan = access.ReferenceWireValue(first_image(prepared), "bytes")
        if asynchronous:
            return asyncio.run(access.release_to_transport_async(plan, invoke))
        return access.release_to_transport(plan, lambda value: sent.append(bool(value)))

    if boundary < 0:
        prepared.use.dispatch(consume)
    else:
        message = "retry deadline expired" if bound == "request" else "refused|expired"
        with pytest.raises(AutoReferenceRevokedError, match=message):
            prepared.use.dispatch(consume)
    assert checked == [True] and sent == ([True] if boundary < 0 else [])


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("bound", ["request", "lease"])
@pytest.mark.parametrize("equal", [False, True])
def test_exact_monotonic_cap_at_h(tmp_path, monkeypatch, asynchronous, bound, equal):
    """Claude N2: equality refuses; one float below permits, despite wall rollback."""
    stored, _, prepared = prepared_at(tmp_path)
    now = stored.registry.auto_reference_now()
    with stored.store._write_transaction() as connection:
        connection.execute(
            "UPDATE correction_jobs SET deadline_at=? WHERE job_id=?",
            (
                (
                    now + (timedelta(seconds=0.02) if bound == "request" else timedelta(days=1))
                ).isoformat(),
                "job-1",
            ),
        )
    tick, sent, checked = [100.0], [], []
    original = type(prepared.use).require_current

    def validate(use):
        original(use)
        frame = inspect.currentframe().f_back
        if frame.f_code.co_name == "hand_off":
            cap = frame.f_locals["self"]._retry_deadline
            assert cap > tick[0]
            tick[0] = cap if equal else math.nextafter(cap, -math.inf)
            stored.registry._now = lambda: now - timedelta(seconds=10)
            checked.append(True)

    monkeypatch.setattr(type(prepared.use), "require_current", validate)
    monkeypatch.setattr(access, "time", ModuleView(access.time, monotonic=lambda: tick[0]))

    async def invoke(value):
        sent.append(bool(value))

    def consume():
        plan = access.ReferenceWireValue(first_image(prepared), "bytes")
        if asynchronous:
            return asyncio.run(access.release_to_transport_async(plan, invoke))
        return access.release_to_transport(plan, lambda value: sent.append(bool(value)))

    if equal:
        with pytest.raises(AutoReferenceRevokedError, match="retry deadline expired"):
            prepared.use.dispatch(consume)
    else:
        prepared.use.dispatch(consume)
    assert checked == [True] and sent == ([] if equal else [True])


@pytest.mark.parametrize("asynchronous", [False, True])
def test_request_comparison_callback_precedes_last_local_check(tmp_path, monkeypatch, asynchronous):
    stored, _, prepared = prepared_at(tmp_path)
    now = stored.registry.auto_reference_now()
    sent, compared = [], []
    with stored.store._write_transaction() as connection:
        connection.execute(
            "UPDATE correction_jobs SET deadline_at=? WHERE job_id=?",
            ((now + timedelta(seconds=0.02)).isoformat(), "job-1"),
        )

    class ClockSample(datetime):
        def __ge__(self, other):
            if other == now + timedelta(seconds=0.02):

                class Comparison:
                    def __bool__(self):
                        access._SCOPE.get().active = False
                        compared.append(True)
                        return False

                return Comparison()
            return False

    def clock():
        if inspect.currentframe().f_back.f_code.co_name == "_check_release":
            return ClockSample.fromtimestamp(now.timestamp(), now.tzinfo)
        return now

    monkeypatch.setattr(stored.registry, "auto_reference_now", clock)
    monkeypatch.setattr(access, "time", ModuleView(access.time, monotonic=lambda: 100.0))

    async def invoke(value):
        sent.append(bool(value))

    def consume():
        plan = access.ReferenceWireValue(first_image(prepared), "bytes")
        if asynchronous:
            return asyncio.run(access.release_to_transport_async(plan, invoke))
        return access.release_to_transport(plan, sent.append)

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert compared == [True] and sent == []
