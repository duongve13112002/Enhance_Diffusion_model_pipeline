"""Real store retention and strict reply bindings; no network or provider calls."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from auto_reference_doubles import NOW, Ref, build_bundle
from hypothesis import given
from hypothesis import strategies as st
from test_correction_jobs import create_job, store

from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    audit_receipt_view,
    stored_reply_locator,
)
from image_correction.auto_reference_artifacts import (
    RevokedReferences,
    StoredReply,
    StoredReplyError,
    decode_reply,
    purge_revoked_references,
    store_replies,
    stored_replies,
    sweep_auto_reference_retention,
    verify_placement_pictures,
    verify_stored_replies,
)
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferencePurgeNotCommittedError,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStoreError,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind as Kind,
)
from image_correction.correction_jobs_api import _maintain_auto_reference_retention
from image_correction.correction_runtime import DurableCorrectionRuntime


def populate(job_store: Any, job_id: str = "job-1") -> tuple[Any, Any, Any]:
    job = create_job(job_store, job_id)
    built = build_bundle([("q1", "hat", [Ref("hat-1")])], job_id=job_id)
    bundle, _ = job_store.add_artifact(
        job_id, Kind.AUTO_REFERENCE_BUNDLE, "application/json", built.bundle_bytes
    )
    blob, _ = job_store.add_artifact(
        job_id, Kind.AUTO_REFERENCE_IMAGE, "image/png", next(iter(built.blobs.values()))
    )
    return job, bundle, blob


def test_terminal_purge_keeps_metadata_and_other_artifacts(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    job, bundle, blob = populate(job_store)
    path = job_store._artifact_root / blob.relative_path
    source, _ = job_store.add_artifact(job.job_id, Kind.SOURCE_IMAGE, "image/png", b"source")
    ended = job_store.transition(
        job.job_id, CorrectionJobState.FAILED, expected_etag=job.etag, reason_code="test_failure"
    )
    assert ended.state.is_terminal
    assert not path.exists()
    assert blob in job_store.artifacts_for_job(job.job_id)
    assert job_store.read_artifact(bundle.artifact_id)
    assert job_store.read_artifact(source.artifact_id) == b"source"
    assert job_store.auto_reference_purge_state(job.job_id) == "completed"
    with pytest.raises(CorrectionJobStoreError, match="purged"):
        job_store.read_artifact(blob.artifact_id)
    with pytest.raises(CorrectionJobConflictError):
        job_store.add_artifact(job.job_id, Kind.AUTO_REFERENCE_IMAGE, "image/png", b"late")
    assert job_store.purge_auto_reference_images(job.job_id, reason="job_ended").already_complete


def test_expiry_and_revocation_scan_past_unexpired_first_page(project_tmp: Path) -> None:
    job_store = store(project_tmp, max_recovery_jobs=1)
    _, _, first = populate(job_store, "a-job")
    _, _, last = populate(job_store, "z-job")
    assert sweep_auto_reference_retention(job_store, now=NOW) == ()
    results = purge_revoked_references(
        job_store, RevokedReferences(record_ids=frozenset({"hat-1"}))
    )
    assert {result.job_id for result in results} == {"a-job", "z-job"}
    for blob in (first, last):
        with pytest.raises(CorrectionJobStoreError, match="purged"):
            job_store.read_artifact(blob.artifact_id)
    _, _, expired = populate(job_store, "expired")
    results = sweep_auto_reference_retention(job_store, now=NOW + timedelta(days=30))
    assert [item.job_id for item in results] == ["expired"]
    assert results[0].reason == "rights_expired"
    assert expired in job_store.artifacts_for_job("expired")


@pytest.mark.parametrize("field", ["record_ids", "rights_policy_ids", "blob_ids"])
def test_every_revocation_identity_is_effective(project_tmp: Path, field: str) -> None:
    job_store = store(project_tmp)
    _, _, blob = populate(job_store)
    built = build_bundle([("q1", "hat", [Ref("hat-1")])])
    entry = built.bundle.keywords[0].entries[0]
    value = {
        "record_ids": entry.record_id,
        "rights_policy_ids": entry.rights.policy_id,
        "blob_ids": blob.sha256,
    }[field]
    assert purge_revoked_references(job_store, RevokedReferences(**{field: frozenset({value})}))


def test_failed_revocation_purge_is_durable_and_retried_before_expiry(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_store = store(project_tmp)
    _, _, blob = populate(job_store)
    target = job_store._artifact_root / blob.relative_path
    original = Path.unlink

    def refuse(path: Path, *args: Any, **kwargs: Any) -> None:
        if path == target:
            raise PermissionError("test-owned refusal")
        original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", refuse)
        with pytest.raises(AutoReferencePurgeError):
            purge_revoked_references(job_store, RevokedReferences(record_ids=frozenset({"hat-1"})))
    assert target.exists()
    assert job_store.auto_reference_purge_state("job-1") == "started"
    with pytest.raises(CorrectionJobStoreError, match="purged"):
        job_store.read_artifact(blob.artifact_id)
    assert sweep_auto_reference_retention(job_store, now=NOW)
    assert not target.exists()


def test_missing_bundle_is_purged_and_naive_clock_is_refused(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    create_job(job_store)
    blob, _ = job_store.add_artifact("job-1", Kind.AUTO_REFERENCE_IMAGE, "image/png", b"bytes")
    with pytest.raises(ValueError):
        sweep_auto_reference_retention(job_store, now=NOW.replace(tzinfo=None))
    result = sweep_auto_reference_retention(job_store, now=NOW)
    assert result[0].reason == "rights_unverifiable"
    with pytest.raises(CorrectionJobStoreError):
        job_store.read_artifact(blob.artifact_id)


def test_raw_reply_persistence_binds_stage_job_and_digest(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    create_job(job_store)
    create_job(job_store, "job-2")
    text = "{malformed Qwen reply"
    reply = StoredReply("reference_audit", hashlib.sha256(text.encode()).hexdigest(), text)
    store_replies(job_store, "job-1", [reply])
    assert stored_replies(job_store, "job-1") == (reply,)
    verify_stored_replies(job_store, "job-1", {"reference_audit": [reply.sha256]})
    for job_id, stage in (("job-2", "reference_audit"), ("job-1", "reference_identity")):
        with pytest.raises(StoredReplyError):
            verify_stored_replies(
                job_store,
                job_id,
                {stage: [reply.sha256]},  # type: ignore[dict-item]
            )


def placement_receipt(reply_sha256: str, pictures: list[dict[str, Any]] | None) -> dict[str, Any]:
    """A raw receipt of one cloud placement whose locator carries the proof of its pictures."""

    call: dict[str, Any] = {
        "stage": "placement",
        "prompt_revision": "PLACEMENT_V1",
        "call_id_sha256": "1" * 64,
        "request_sha256": "2" * 64,
        "response_sha256": reply_sha256,
        "response_artifact_relative_path": stored_reply_locator(1, reply_sha256),
        "answering_model_id": "claude-haiku-5-5",
        "identity_verified": True,
    }
    if pictures is not None:
        call["image_transfers"] = pictures
    raw = {
        "provider_id": "claude",
        "evidence_source": "claude_live",
        "request_id": "job-1",
        "source_sha256": "a" * 64,
        "original_prompt_sha256": "3" * 64,
        "plan_sha256": "4" * 64,
        "model_id": "claude-haiku-5-5",
        "protocol": "observation_first_v1",
        "calls": [call],
    }
    (proof,) = audit_receipt_view(AuditExecutionReceiptV2.model_validate(raw)).picture_proofs
    call["response_artifact_relative_path"] = stored_reply_locator(1, reply_sha256, proof)
    return raw


def test_a_stored_placement_reply_proves_the_pictures_of_its_receipt(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    for job_id in ("job-1", "job-2"):
        create_job(job_store, job_id)
    text = "{}"
    digest = hashlib.sha256(text.encode()).hexdigest()
    # A rotated photo: the original and the upright copy that was sent have their own hashes.
    picture = {
        "label": "SOURCE",
        "image_id": "source",
        "original_sha256": "a" * 64,
        "original_bytes": 10,
        "original_width": 32,
        "original_height": 64,
        "transfer_sha256": "b" * 64,
        "transfer_bytes": 11,
        "transfer_width": 32,
        "transfer_height": 64,
    }

    def view(pictures: list[dict[str, Any]] | None) -> Any:
        raw = placement_receipt(digest, pictures)
        return audit_receipt_view(AuditExecutionReceiptV2.model_validate(raw))

    written = view([picture])
    reply = StoredReply("placement", digest, text, picture_proof=written.picture_proofs[0])
    assert decode_reply(reply.encode()) == reply
    store_replies(job_store, "job-1", [reply])
    store_replies(job_store, "job-2", [StoredReply("placement", digest, text)])  # the older form
    verify_placement_pictures(job_store, "job-1", written)
    with pytest.raises(StoredReplyError):
        verify_placement_pictures(job_store, "job-2", written)
    # Each forged receipt is consistent in itself (its locator carries its own proof).
    for forged in (
        [picture | {"transfer_sha256": "c" * 64}],
        [picture, picture | {"label": "CONTEXT", "image_id": "context"}],
        [],
        None,
    ):
        for job_id in ("job-1", "job-2"):
            with pytest.raises(StoredReplyError):
                verify_placement_pictures(job_store, job_id, view(forged))


@pytest.mark.parametrize(
    "bad",
    [
        {"stage": "reference_audit"},
        {"picture_proof": "not-a-digest"},
        {"request_sha256": "2" * 64},
    ],
)
def test_only_a_placement_reply_names_a_picture_proof(bad: dict[str, Any]) -> None:
    fields = {"stage": "placement", "content": "{}", "picture_proof": "5" * 64}
    fields["sha256"] = hashlib.sha256(b"{}").hexdigest()
    with pytest.raises(StoredReplyError):
        StoredReply(**cast(Any, fields | bad))


@given(
    st.text(alphabet=st.characters(blacklist_categories=["Cs"])),
    st.sampled_from(["reference_audit", "reference_identity", "placement"]),
)
def test_reply_roundtrip_and_content_tampering_property(text: str, stage: Any) -> None:
    reply = StoredReply(stage, hashlib.sha256(text.encode()).hexdigest(), text)
    assert decode_reply(reply.encode()) == reply
    with pytest.raises(StoredReplyError):
        StoredReply(stage, reply.sha256, text + "x")
    with pytest.raises(StoredReplyError):
        decode_reply(reply.encode() + b" ")


@pytest.mark.asyncio
async def test_active_service_sweep_repeats_and_drains_on_stop(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.correction_jobs_api as api

    job_store = store(project_tmp)
    populate(job_store)
    stop = asyncio.Event()
    observed = asyncio.Event()
    clock = NOW
    loop = asyncio.get_running_loop()
    real_sweep = sweep_auto_reference_retention

    def sweep(*args: Any, **kwargs: Any) -> Any:
        result = real_sweep(*args, **kwargs)
        if result:
            loop.call_soon_threadsafe(observed.set)
        return result

    monkeypatch.setattr(api, "_utc_now", lambda: clock)
    monkeypatch.setattr(api, "sweep_auto_reference_retention", sweep)
    runtime = cast(DurableCorrectionRuntime, SimpleNamespace(store=job_store))
    task = asyncio.create_task(_maintain_auto_reference_retention(runtime, stop, 0.01))
    try:
        clock = NOW + timedelta(days=30)
        await asyncio.wait_for(observed.wait(), 30)
    finally:
        stop.set()
        await asyncio.wait_for(task, 30)
    assert job_store.auto_reference_purge_state("job-1") == "completed"


def test_purge_refuses_changed_file_and_preserves_fail_closed_marker(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    _, _, blob = populate(job_store)
    target = job_store._artifact_root / blob.relative_path
    target.write_bytes(b"x" * blob.size_bytes)
    with pytest.raises(AutoReferencePurgeError):
        job_store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert target.exists()
    assert job_store.auto_reference_purge_state("job-1") == "started"
    with pytest.raises(CorrectionJobStoreError, match="purged"):
        job_store.read_artifact(blob.artifact_id)


def test_revocation_endpoint_owner_and_etag_guards(project_tmp: Path) -> None:
    from image_correction.correction_jobs_api import (
        CorrectionAuthenticationError,
        _revoke_owned_auto_references,
    )

    job_store = store(project_tmp)
    job, _, blob = populate(job_store)
    with pytest.raises(CorrectionAuthenticationError):
        _revoke_owned_auto_references(job_store, job.job_id, "other-owner", job.etag)
    with pytest.raises(AutoReferencePurgeNotCommittedError) as refusal:
        _revoke_owned_auto_references(job_store, job.job_id, job.actor_id, "0" * 64)
    assert refusal.value.reason_code == "not_committed"
    assert (job_store._artifact_root / blob.relative_path).is_file()
    _revoke_owned_auto_references(job_store, job.job_id, job.actor_id, job.etag)
    with pytest.raises(CorrectionJobStoreError, match="purged"):
        job_store.read_artifact(blob.artifact_id)


@pytest.mark.asyncio
async def test_revocation_route_authenticates_owner_and_purges(project_tmp: Path) -> None:
    import httpx
    from test_correction_jobs_api import api_limits, authorize
    from test_correction_runtime import composed_runtime

    from image_correction.correction_jobs_api import create_correction_jobs_app

    runtime = composed_runtime(project_tmp)
    job, _, blob = populate(runtime.store)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,  # type: ignore[arg-type]
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=authorize,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        url = f"/v1/correction/jobs/{job.job_id}/automatic-references/revoke"
        payload = {"expected_etag": job.etag}
        rejected = await client.post(url, headers={"x-actor": "other"}, json=payload)
        assert rejected.status_code == 403
        assert (runtime.store._artifact_root / blob.relative_path).is_file()
        accepted = await client.post(url, headers={"x-actor": job.actor_id}, json=payload)
        assert accepted.status_code == 204
        with pytest.raises(CorrectionJobStoreError, match="purged"):
            runtime.store.read_artifact(blob.artifact_id)
