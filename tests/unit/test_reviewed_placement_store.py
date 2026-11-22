"""F4 durable lifecycle tests.

Labelled test doubles: proposal decoding, and the two R3 I3 proof checks
(child lineage and the attested SOURCE decision), which only record or refuse.
The real proof checks are covered end to end in test_r3_semantic_attestation.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import pytest

from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobLimitError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    CorrectionStoreLimits,
    DurableCorrectionJob,
    PlacementDecisionRecord,
    PlacementPublicationRecord,
)


@pytest.fixture
def store(tmp_path: Path) -> CorrectionJobStore:
    return CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        tmp_path / "jobs.sqlite3",
        tmp_path / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=7000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )


@pytest.fixture
def publication(
    store: CorrectionJobStore, monkeypatch: pytest.MonkeyPatch
) -> PlacementPublicationRecord:
    """Keep codec behavior out of SQL tests; no substitute execution or provider."""
    # Patch attributes of the real module instead of replacing it in sys.modules: the
    # store lazily imports other names from it (PendingPlacementEvidence) on every
    # transition, and a bare stand-in module breaks that import chain.
    codec = importlib.import_module("image_correction.reviewed_placement")
    monkeypatch.setattr(
        codec, "PLACEMENT_PROPOSAL_MEDIA_TYPE", "application/x-placement", raising=False
    )
    monkeypatch.setattr(codec, "PROPOSAL_MAX_BYTES", 1048576, raising=False)

    def decode(payload: bytes, *, max_bytes: int) -> SimpleNamespace:
        assert len(payload) <= max_bytes
        data = json.loads(payload)
        data["created_at"] = datetime.fromisoformat(data["created_at"])
        data["deadline_at"] = datetime.fromisoformat(data["deadline_at"])
        data["child_request"] = SimpleNamespace(**data["child_request"])
        return SimpleNamespace(**data)

    monkeypatch.setattr(codec, "decode_proposal", decode, raising=False)
    monkeypatch.setattr(codec, "proposal_sha256", lambda _: "a" * 64, raising=False)
    # R3 I3: COMPLETED re-checks the bound proof through the transaction reader.
    # These labelled doubles record that call; the real attestation and lineage
    # checks are covered end to end in test_r3_semantic_attestation.
    proof_calls: list[tuple[str, object]] = []
    monkeypatch.setattr(codec, "proof_calls", proof_calls, raising=False)
    monkeypatch.setattr(
        codec,
        "validate_placement_child_lineage",
        lambda reader, proposal: proof_calls.append(("lineage", reader)),
        raising=False,
    )
    monkeypatch.setattr(
        codec,
        "resolve_attested_decision",
        lambda reader, proposal, decision: proof_calls.append(("attestation", reader)),
        raising=False,
    )
    parent, _ = store.create_job(
        "parent",
        actor_id="actor",
        idempotency_key="parent-key",
        request_sha256="b" * 64,
        deadline_at=datetime.now(UTC) + timedelta(minutes=3),
    )
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.NEEDS_REVIEW,
    ):
        parent = store.transition(parent.job_id, state, expected_etag=parent.etag)
    evidence, _ = store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        b'{"outcome":"needs_review"}',
    )
    now = datetime.now(UTC)
    payload = json.dumps(
        {
            "proposal_id": "proposal",
            "parent_job_id": parent.job_id,
            "parent_actor_id": parent.actor_id,
            "parent_request_sha256": parent.request_sha256,
            "planning_evidence_sha256": evidence.sha256,
            "child_request": {"request_id": "child"},
            "child_request_sha256": "c" * 64,
            "config_sha256": "d" * 64,
            "deadline_at": parent.deadline_at.isoformat(),
            "created_at": now.isoformat(),
        }
    ).encode()
    artifact, _ = store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.PLACEMENT_PROPOSAL,
        "application/x-placement",
        payload,
    )
    record = PlacementPublicationRecord(
        "proposal",
        parent.job_id,
        parent.actor_id,
        parent.etag,
        artifact.artifact_id,
        "a" * 64,
        evidence.sha256,
        "child",
        "c" * 64,
        "d" * 64,
        parent.deadline_at,
        now,
    )
    store.publish_placement_proposal(record)
    return record


def decision(
    publication: PlacementPublicationRecord,
    *,
    choice: Literal["accept", "reject"] = "accept",
    suffix: str = "",
) -> PlacementDecisionRecord:
    return PlacementDecisionRecord(
        publication.proposal_id,
        publication.proposal_sha256,
        "decision" + suffix,
        "reviewer" + suffix,
        choice,
        datetime.now(UTC),
    )


def accept(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> PlacementDecisionRecord:
    record = decision(publication)
    store.record_placement_decision(
        record,
        expected_parent_etag=publication.parent_etag,
        evaluated_at=datetime.now(UTC),
    )
    return record


def claim(
    store: CorrectionJobStore,
    publication: PlacementPublicationRecord,
    *,
    key: str = "child-key",
    now: datetime | None = None,
) -> tuple[DurableCorrectionJob, bool]:
    return store.claim_reviewed_placement_fork(
        publication.proposal_id,
        proposal_sha256=publication.proposal_sha256,
        config_sha256=publication.config_sha256,
        child_idempotency_key=key,
        evaluated_at=now or datetime.now(UTC),
    )


def ready_child(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> DurableCorrectionJob:
    accept(store, publication)
    child, _ = claim(store, publication)
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
    ):
        child = store.transition(child.job_id, state, expected_etag=child.etag)
    return child


def register(
    store: CorrectionJobStore,
    publication: PlacementPublicationRecord,
    *,
    suffix: str = "",
    config: str | None = None,
    expires_at: datetime | None = None,
) -> CorrectionAuthorizationRecord:
    artifact, _ = store.add_artifact(
        publication.child_job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        json.dumps({"test_authorization": suffix}).encode(),
    )
    record = CorrectionAuthorizationRecord(
        "authorization" + suffix,
        publication.child_job_id,
        publication.parent_actor_id,
        "service" + suffix,
        "capability",
        publication.child_request_sha256,
        "e" * 64,
        config or publication.config_sha256,
        artifact.artifact_id,
        "f" * 64,
        expires_at,
        datetime.now(UTC) - timedelta(seconds=2),
    )
    store.register_authorization(record, idempotency_key="auth-key" + suffix)
    return record


def peers(store: CorrectionJobStore) -> tuple[CorrectionJobStore, ...]:
    return tuple(
        CorrectionJobStore(
            Path(__file__).resolve().parents[2],
            store.database_path,
            store.artifact_root,
            CorrectionStoreLimits(
                busy_timeout_ms=7000,
                handoff_max_attempts=3,
                handoff_retry_backoff_seconds=0.05,
                max_transaction_records=3,
                max_recovery_jobs=10,
                retention_seconds=0,
            ),
        )
        for _ in range(2)
    )


def race(
    stores: tuple[CorrectionJobStore, ...],
    operation: Callable[[CorrectionJobStore, int], str],
) -> tuple[str, ...]:
    barrier = threading.Barrier(2)

    def run(index: int) -> str:
        barrier.wait(timeout=10)
        try:
            return operation(stores[index], index)
        except CorrectionJobConflictError:
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        return tuple(pool.map(run, range(2)))


def test_accept_reject_race_one_immutable_winner(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    """ATK-CON-01: separate store connections race after a real barrier."""
    records = (decision(publication), decision(publication, choice="reject", suffix="-2"))

    def operation(peer: CorrectionJobStore, index: int) -> str:
        peer.record_placement_decision(
            records[index],
            expected_parent_etag=publication.parent_etag,
            evaluated_at=datetime.now(UTC),
        )
        return "accepted"

    assert sorted(race(peers(store), operation)) == ["accepted", "refused"]
    stored = store.placement_decision(publication.proposal_id)
    assert stored in records
    assert store.placement_claim(publication.proposal_id) is None


def test_claim_race_one_child_and_same_bytes_retry_refuses(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    """ATK-CON-02: neither a new nonce nor identical bytes creates more work."""
    accepted = accept(store, publication)

    def operation(peer: CorrectionJobStore, index: int) -> str:
        child, created = claim(peer, publication, key=f"child-key-{index}")
        assert created and child.deadline_at == publication.deadline_at
        return "claimed"

    assert sorted(race(peers(store), operation)) == ["claimed", "refused"]
    stored = store.placement_claim(publication.proposal_id)
    assert stored is not None
    assert stored.child_job_id == publication.child_job_id
    assert stored.decision_id == accepted.decision_id
    with pytest.raises(CorrectionJobConflictError, match="consumed"):
        claim(store, publication)


def test_dispatch_race_and_fallback_never_rearms(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    """ATK-CON-03: a concurrent dispatch or later fallback cannot spend twice."""
    child = ready_child(store, publication)
    authorization = register(store, publication)

    def operation(peer: CorrectionJobStore, _: int) -> str:
        peer.transition(
            child.job_id,
            CorrectionJobState.CANDIDATE_RUNNING,
            expected_etag=child.etag,
        )
        return "dispatched"

    assert sorted(race(peers(store), operation)) == ["dispatched", "refused"]
    dispatch = store.placement_dispatch(publication.proposal_id)
    assert dispatch is not None
    assert dispatch.authorization_id == authorization.authorization_id
    assert dispatch.candidate_index == 0
    running = store.get_job(child.job_id)
    assert running is not None
    with pytest.raises(CorrectionJobConflictError, match="spent"):
        store.transition(
            child.job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=running.etag,
        )
    stopped = store.transition(
        child.job_id,
        CorrectionJobState.FAILED,
        expected_etag=running.etag,
    )
    assert stopped.state is CorrectionJobState.FAILED
    assert store.placement_dispatch(publication.proposal_id) == dispatch
    with pytest.raises(CorrectionJobConflictError, match="consumed"):
        claim(store, publication, key="different-key")


@pytest.mark.parametrize(
    "state",
    [
        CorrectionJobState.SUBMITTED,
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.CANDIDATE_RUNNING,
    ],
)
def test_interrupted_f4_children_never_reenter_ordinary_planning(
    store: CorrectionJobStore, publication: PlacementPublicationRecord, state: CorrectionJobState
) -> None:
    """ATK-CON-04/07: a partial or ambiguous child remains consumed after recovery."""
    accept(store, publication)
    child, _ = claim(store, publication)
    route = [
        CorrectionJobState.SUBMITTED,
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ]
    for step in route[1 : route.index(state) + 1]:
        if step is CorrectionJobState.CANDIDATE_RUNNING:
            register(store, publication)
        child = store.transition(child.job_id, step, expected_etag=child.etag)
    assert store.runnable_jobs() == ()
    recovered = store.recover_interrupted()
    assert len(recovered) == 1
    assert recovered[0].state is CorrectionJobState.FAILED
    assert store.runnable_jobs() == ()
    with pytest.raises(CorrectionJobConflictError, match="consumed"):
        claim(store, publication)


def test_reject_is_final_despite_reviewer_or_nonce_change(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    """ATK-CON-05: a different reviewer cannot replace a terminal rejection."""
    rejected = decision(publication, choice="reject")
    store.record_placement_decision(
        rejected,
        expected_parent_etag=publication.parent_etag,
        evaluated_at=datetime.now(UTC),
    )
    with pytest.raises(CorrectionJobConflictError, match="immutable"):
        store.record_placement_decision(
            decision(publication, suffix="-other"),
            expected_parent_etag=publication.parent_etag,
            evaluated_at=datetime.now(UTC),
        )
    with pytest.raises(CorrectionJobConflictError, match="acceptance"):
        claim(store, publication)
    assert store.get_job(publication.child_job_id) is None


@pytest.mark.parametrize("mutation", ["hash", "etag", "future", "before-publication"])
def test_decision_counterparts_and_chronology_refuse(
    store: CorrectionJobStore, publication: PlacementPublicationRecord, mutation: str
) -> None:
    record = decision(publication)
    etag = publication.parent_etag
    if mutation == "hash":
        record = replace(record, proposal_sha256="f" * 64)
    elif mutation == "etag":
        etag = "f" * 64
    elif mutation == "future":
        record = replace(record, decided_at=publication.deadline_at + timedelta(seconds=1))
    else:
        record = replace(record, decided_at=publication.created_at - timedelta(seconds=1))
    with pytest.raises(CorrectionJobConflictError):
        store.record_placement_decision(
            record,
            expected_parent_etag=etag,
            evaluated_at=datetime.now(UTC),
        )
    assert store.placement_decision(publication.proposal_id) is None


@pytest.mark.parametrize("stage", ["decision", "claim", "dispatch"])
def test_cancellation_refuses_each_consumption_boundary(
    store: CorrectionJobStore, publication: PlacementPublicationRecord, stage: str
) -> None:
    if stage == "claim":
        accept(store, publication)
    elif stage == "dispatch":
        child = ready_child(store, publication)
        register(store, publication)
    store.request_cancel(publication.parent_job_id, expected_etag=publication.parent_etag)
    parent = store.get_job(publication.parent_job_id)
    assert parent is not None and parent.cancel_requested
    with pytest.raises(CorrectionJobConflictError, match="cancelled"):
        if stage == "decision":
            accept(store, publication)
        elif stage == "claim":
            claim(store, publication)
        else:
            store.transition(
                child.job_id,
                CorrectionJobState.CANDIDATE_RUNNING,
                expected_etag=child.etag,
            )
    assert store.placement_dispatch(publication.proposal_id) is None


def test_expired_claim_and_config_drift_refuse(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    accept(store, publication)
    with pytest.raises(CorrectionJobConflictError, match="expired"):
        claim(store, publication, now=publication.deadline_at)
    with pytest.raises(CorrectionJobConflictError, match="acceptance"):
        claim(store, replace(publication, config_sha256="f" * 64))
    assert store.placement_claim(publication.proposal_id) is None


@pytest.mark.parametrize("case", ["missing", "multiple", "config", "expiry", "ordinal", "cancel"])
def test_dispatch_requires_exact_live_authorization_and_candidate_zero(
    store: CorrectionJobStore, publication: PlacementPublicationRecord, case: str
) -> None:
    child = ready_child(store, publication)
    if case != "missing":
        register(
            store,
            publication,
            config="f" * 64 if case == "config" else None,
            expires_at=datetime.now(UTC) - timedelta(seconds=1) if case == "expiry" else None,
        )
    if case == "multiple":
        register(store, publication, suffix="-other")
    if case == "cancel":
        child = store.request_cancel(child.job_id, expected_etag=child.etag)
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            child.job_id,
            CorrectionJobState.CANDIDATE_RUNNING,
            expected_etag=child.etag,
            candidate_index=1 if case == "ordinal" else 0,
        )
    assert store.placement_dispatch(publication.proposal_id) is None


def test_publication_unique_parent_and_artifact_integrity(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    assert store.placement_for_parent(publication.parent_job_id) == publication
    assert store.placement_for_child(publication.child_job_id) == publication
    with pytest.raises(CorrectionJobConflictError, match="already published"):
        store.publish_placement_proposal(publication)
    artifact = store.artifact_path(publication.proposal_artifact_id)
    payload = artifact.read_bytes()
    artifact.write_bytes(payload.replace(b'"child"', b'"other"'))
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() != hashlib.sha256(payload).hexdigest()
    with pytest.raises(CorrectionJobStoreError, match="integrity"):
        accept(store, publication)


def test_authorized_normal_child_completes_without_mutating_parent(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    child = ready_child(store, publication)
    register(store, publication)
    for state in (
        CorrectionJobState.CANDIDATE_RUNNING,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
        CorrectionJobState.COMPLETED,
    ):
        child = store.transition(child.job_id, state, expected_etag=child.etag)
    assert child.state is CorrectionJobState.COMPLETED
    parent = store.get_job(publication.parent_job_id)
    assert parent is not None and parent.etag == publication.parent_etag
    assert store.placement_dispatch(publication.proposal_id) is not None
    calls = sys.modules["image_correction.reviewed_placement"].proof_calls
    assert [kind for kind, _ in calls] == ["lineage", "attestation"]
    assert all(reader is calls[0][1] for _, reader in calls)


@pytest.mark.parametrize("lost", ["lineage", "attestation"])
def test_r3_completion_without_bound_proof_refuses_inside_the_store(
    store: CorrectionJobStore,
    publication: PlacementPublicationRecord,
    monkeypatch: pytest.MonkeyPatch,
    lost: str,
) -> None:
    """R3 I3: a direct COMPLETED transition cannot persist a child whose proof is lost."""

    def refuse(*_: object) -> None:
        raise ValueError(f"{lost} no longer resolves")

    codec = sys.modules["image_correction.reviewed_placement"]
    target = (
        "validate_placement_child_lineage" if lost == "lineage" else "resolve_attested_decision"
    )
    monkeypatch.setattr(codec, target, refuse)
    child = ready_child(store, publication)
    register(store, publication)
    for state in (
        CorrectionJobState.CANDIDATE_RUNNING,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
    ):
        child = store.transition(child.job_id, state, expected_etag=child.etag)
    with pytest.raises(CorrectionJobConflictError, match="bound SOURCE attestation"):
        store.transition(child.job_id, CorrectionJobState.COMPLETED, expected_etag=child.etag)
    unchanged = store.get_job(child.job_id)
    assert unchanged is not None and unchanged.etag == child.etag
    assert unchanged.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    stopped = store.transition(
        child.job_id, CorrectionJobState.NEEDS_REVIEW, expected_etag=child.etag
    )
    assert stopped.state is CorrectionJobState.NEEDS_REVIEW


def test_new_proposal_nonce_child_and_artifact_cannot_reissue_same_parent(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    payload = json.loads(store.read_artifact(publication.proposal_artifact_id))
    payload["proposal_id"] = "proposal-renamed"
    payload["child_request"]["request_id"] = "child-renamed"
    artifact, _ = store.add_artifact(
        publication.parent_job_id,
        CorrectionArtifactKind.PLACEMENT_PROPOSAL,
        "application/x-placement",
        json.dumps(payload).encode(),
    )
    alias = replace(
        publication,
        proposal_id="proposal-renamed",
        child_job_id="child-renamed",
        proposal_artifact_id=artifact.artifact_id,
    )
    with pytest.raises(CorrectionJobConflictError, match="already published"):
        store.publish_placement_proposal(alias)
    assert store.get_placement_publication(alias.proposal_id) is None


@pytest.mark.parametrize(
    "field",
    [
        "parent_actor_id",
        "parent_etag",
        "proposal_sha256",
        "planning_evidence_sha256",
        "child_job_id",
        "child_request_sha256",
        "config_sha256",
        "deadline_at",
        "created_at",
    ],
)
def test_publication_index_and_payload_counterparts_refuse_drift(
    store: CorrectionJobStore, publication: PlacementPublicationRecord, field: str
) -> None:
    original = getattr(publication, field)
    if field.endswith("_at"):
        changed = original - timedelta(seconds=1)
    elif field.endswith("sha256") or field == "parent_etag":
        changed = "f" * 64
    else:
        changed = original + "-other"
    with pytest.raises(CorrectionJobConflictError):
        store.publish_placement_proposal(replace(publication, **{field: changed}))


def test_wrong_artifact_kind_cannot_be_published_as_proposal(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    evidence = next(
        item
        for item in store.artifacts_for_job(publication.parent_job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    )
    with pytest.raises(CorrectionJobConflictError, match="role or owner"):
        store.publish_placement_proposal(
            replace(publication, proposal_artifact_id=evidence.artifact_id)
        )
    with pytest.raises(CorrectionJobConflictError, match="media type"):
        store.add_artifact(
            publication.parent_job_id,
            CorrectionArtifactKind.PLACEMENT_PROPOSAL,
            "application/json",
            store.read_artifact(publication.proposal_artifact_id),
        )


def test_claim_transaction_capacity_is_atomic_and_existing_key_cannot_hijack(
    store: CorrectionJobStore, publication: PlacementPublicationRecord
) -> None:
    accept(store, publication)
    limited = CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        store.database_path,
        store.artifact_root,
        CorrectionStoreLimits(
            busy_timeout_ms=7000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=2,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    with pytest.raises(CorrectionJobLimitError, match="record bound"):
        claim(limited, publication)
    assert store.get_job(publication.child_job_id) is None
    assert store.placement_claim(publication.proposal_id) is None
    with pytest.raises(CorrectionJobConflictError, match="submission key"):
        claim(store, publication, key="parent-key")
    assert store.get_job(publication.child_job_id) is None
    assert store.placement_claim(publication.proposal_id) is None
    assert claim(store, publication)[1]
