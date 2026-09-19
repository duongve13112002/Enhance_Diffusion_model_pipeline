"""Focused SQLite WAL, revision, audit, and snapshot tests."""

from __future__ import annotations

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType

import pytest
from pydantic import ValidationError

from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssetPayload,
    AuditAction,
    ConceptPayload,
    EdgePayload,
    FacetState,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.knowledge_import import ValidatedAsset, ValidatedKnowledgeImport
from image_correction.knowledge_store import (
    KnowledgeConflictError,
    KnowledgeStore,
    KnowledgeStoreError,
    KnowledgeStoreLimitError,
    KnowledgeStoreLimits,
)
from image_correction.references import (
    ConceptKind,
    EdgeType,
    LifecycleState,
    ReferenceAsset,
    ReferenceConcept,
    ReferenceEdge,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)

NOW = datetime(2026, 9, 19, 10, 0, tzinfo=UTC)
PNG = b"\x89PNG\r\n\x1a\nstore-test"


def store_limits(**overrides: int) -> KnowledgeStoreLimits:
    values = {
        "busy_timeout_ms": 2_321,
        "max_records_per_transaction": 7,
        "max_read_records": 31,
        "max_read_connections": 3,
        "max_write_connections": 2,
        "failed_import_blob_policy": "retain_content_addressed",
    }
    values.update(overrides)
    return KnowledgeStoreLimits.model_validate(values)


def make_store(project_root: Path, project_tmp: Path, **overrides: int) -> KnowledgeStore:
    return KnowledgeStore(
        project_root,
        project_tmp / "knowledge.sqlite3",
        project_tmp / "blobs",
        store_limits(**overrides),
    )


def approved() -> ReviewDecision:
    return ReviewDecision(
        state=ReviewState.APPROVED,
        reviewed_by="reviewer-1",
        reviewed_at=NOW,
    )


def publisher_record(
    record_id: str,
    version_id: str,
    *,
    revision_number: int = 1,
    revision_of: str | None = None,
    name: str | None = None,
    created_at: datetime = NOW,
) -> KnowledgeRecord:
    payload = PublisherPayload(
        publisher_id=record_id,
        name=name or record_id,
        authority_tier="official",
    )
    return KnowledgeRecord(
        record_id=record_id,
        version_id=version_id,
        domain=KnowledgeDomain.OTHER,
        revision_number=revision_number,
        revision_of=revision_of,
        created_at=created_at,
        created_by="curator-1",
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=approved(),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def edge_record(edge_id: str, source: str, target: str) -> KnowledgeRecord:
    payload = EdgePayload(
        edge=ReferenceEdge(
            edge_id=edge_id,
            source_id=source,
            relationship=EdgeType.PART_OF,
            target_id=target,
            version_id=f"{edge_id}-reference-v1",
            sha256="c" * 64,
        )
    )
    return KnowledgeRecord(
        record_id=edge_id,
        version_id=f"{edge_id}-v1",
        domain=KnowledgeDomain.VIETNAMESE_UNIFORM,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=approved(),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def concept_record(concept_id: str) -> KnowledgeRecord:
    payload = ConceptPayload(
        concept=ReferenceConcept(
            concept_id=concept_id,
            version_id=f"{concept_id}-reference-v1",
            kind=ConceptKind.COMPONENT,
            preferred_label=concept_id,
        )
    )
    return KnowledgeRecord(
        record_id=concept_id,
        version_id=f"{concept_id}-v1",
        domain=KnowledgeDomain.VIETNAMESE_UNIFORM,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=approved(),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def asset_record() -> KnowledgeRecord:
    digest = hashlib.sha256(PNG).hexdigest()
    payload = AssetPayload(
        asset=ReferenceAsset(
            asset_id="asset-1",
            version_id="asset-reference-v1",
            sha256=digest,
            content_type="image/png",
            roles=(ReferenceRole.COMPONENT_EVIDENCE,),
            rights_policy_id="rights-1",
            lifecycle_state=LifecycleState.ACTIVE,
        ),
        bundle_path="assets/example.png",
        applicability_id="applicability-1",
        transfer_policy_id="transfer-1",
    )
    return KnowledgeRecord(
        record_id="asset-1",
        version_id="asset-v1",
        domain=KnowledgeDomain.HANOI_LANDMARK,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=approved(),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def asset_link_records() -> tuple[KnowledgeRecord, ...]:
    payloads = (
        ApplicabilityPayload(
            applicability_id="applicability-1",
            subject_id="asset-1",
            facets={"domain": FacetValue(state=FacetState.KNOWN, value="pilot")},
        ),
        TransferPolicyPayload(
            transfer_policy_id="transfer-1",
            subject_id="asset-1",
            transfer_policy=TransferPolicy(allowed_properties=frozenset({"geometry"})),
        ),
        RightsPolicyPayload(
            rights_policy=RightsPolicy(
                policy_id="rights-1",
                version_id="rights-reference-v1",
                permissions={RightsAction.STORE: RightsDecision.GRANTED},
            )
        ),
    )
    return tuple(
        KnowledgeRecord(
            record_id=payload_identity(payload),
            version_id=f"{payload_identity(payload)}-v1",
            domain=KnowledgeDomain.HANOI_LANDMARK,
            revision_number=1,
            revision_of=None,
            created_at=NOW,
            created_by="curator-1",
            lifecycle_state=KnowledgeLifecycleState.ACTIVE,
            review=approved(),
            payload_sha256=knowledge_payload_sha256(payload),
            payload=payload,
        )
        for payload in payloads
    )


def test_store_enables_wal_and_persists_append_only_versions_and_audit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    created = store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="create-publisher",
        expected_version_id=None,
    )
    second = publisher_record(
        "publisher-1",
        "publisher-v2",
        revision_number=2,
        revision_of=first.version_id,
        name="Updated publisher",
        created_at=NOW + timedelta(seconds=1),
    )
    revised = store.create_version(
        second,
        actor_id="curator-1",
        idempotency_key="revise-publisher",
        expected_version_id=first.version_id,
    )

    assert store.journal_mode == "wal"
    assert created.created and revised.created
    assert store.get_version(first.version_id) == first
    assert store.get_current(first.record_id) == second
    events = store.list_audit_events(10)
    assert tuple(event.action for event in events) == (AuditAction.CREATE, AuditAction.REVISE)
    assert all(event.idempotency_key_sha256 != "create-publisher" for event in events)

    with sqlite3.connect(store.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE knowledge_records SET record_kind = 'changed' WHERE version_id = ?",
                (first.version_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("DELETE FROM knowledge_audit_events")


def test_idempotency_replays_exact_result_and_rejects_key_reuse(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    initial = store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="stable-operation",
        expected_version_id=None,
    )
    replay = store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="stable-operation",
        expected_version_id=None,
    )

    assert not replay.created
    assert replay.records == initial.records
    assert replay.audit_event_ids == initial.audit_event_ids
    changed = publisher_record("publisher-2", "publisher-2-v1")
    with pytest.raises(KnowledgeConflictError, match="another operation"):
        store.create_version(
            changed,
            actor_id="curator-1",
            idempotency_key="stable-operation",
            expected_version_id=None,
        )


def test_duplicate_identity_invalid_chain_and_stale_concurrent_writes_fail_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="initial",
        expected_version_id=None,
    )
    duplicate = publisher_record("publisher-1", "duplicate-v1")
    with pytest.raises(KnowledgeConflictError, match="stale"):
        store.create_version(
            duplicate,
            actor_id="curator-1",
            idempotency_key="duplicate",
            expected_version_id=None,
        )

    revisions = [
        publisher_record(
            "publisher-1",
            f"publisher-v2-{index}",
            revision_number=2,
            revision_of=first.version_id,
            created_at=NOW + timedelta(seconds=index + 1),
        )
        for index in range(2)
    ]

    def write(index: int) -> str:
        try:
            store.create_version(
                revisions[index],
                actor_id="curator-1",
                idempotency_key=f"concurrent-{index}",
                expected_version_id=first.version_id,
            )
        except KnowledgeConflictError:
            return "conflict"
        return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, range(2)))
    assert sorted(results) == ["conflict", "created"]


def test_wal_reader_retains_committed_snapshot_during_later_commit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="first",
        expected_version_id=None,
    )

    with store.read_snapshot() as snapshot:
        assert snapshot.list_current(10) == (first,)
        second = publisher_record("publisher-2", "publisher-2-v1")
        store.create_version(
            second,
            actor_id="curator-1",
            idempotency_key="second",
            expected_version_id=None,
        )
        assert snapshot.list_current(10) == (first,)

    assert len(store.list_current(10)) == 2


def test_graph_cycle_and_transaction_read_bounds_fail_before_partial_commit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp, max_records_per_transaction=1)
    for concept_id in ("a", "b"):
        store.create_version(
            concept_record(concept_id),
            actor_id="curator-1",
            idempotency_key=f"concept-{concept_id}",
            expected_version_id=None,
        )
    first_edge = edge_record("edge-a", "a", "b")
    store.create_version(
        first_edge,
        actor_id="curator-1",
        idempotency_key="edge-a",
        expected_version_id=None,
    )
    second_edge = edge_record("edge-b", "b", "a")
    with pytest.raises(KnowledgeConflictError, match="rejected"):
        store.create_version(
            second_edge,
            actor_id="curator-1",
            idempotency_key="edge-b",
            expected_version_id=None,
        )
    assert store.get_current("edge-b") is None

    with pytest.raises(KnowledgeStoreLimitError, match="transaction"):
        store.create_versions(
            (
                publisher_record("publisher-1", "publisher-v1"),
                publisher_record("publisher-2", "publisher-2-v1"),
            ),
            actor_id="curator-1",
            idempotency_key="too-many",
            expected_heads={"publisher-1": None, "publisher-2": None},
        )
    with pytest.raises(KnowledgeStoreLimitError, match="read limit"):
        store.list_current(32)


def test_validated_import_materializes_content_addressed_blob_and_audit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    record = asset_record()
    links = asset_link_records()
    digest = hashlib.sha256(PNG).hexdigest()
    asset = ValidatedAsset(
        bundle_path="assets/example.png",
        sha256=digest,
        content_type="image/png",
        data=PNG,
    )
    batch = ValidatedKnowledgeImport(
        records=(*links, record),
        assets=MappingProxyType({asset.bundle_path: asset}),
        jsonl_sha256="d" * 64,
        archive_sha256="e" * 64,
    )

    result = store.import_validated(
        batch,
        actor_id="curator-1",
        idempotency_key="import-1",
        expected_heads={item.record_id: None for item in (*links, record)},
    )

    assert result.created
    assert (store.blob_root / digest[:2] / digest).read_bytes() == PNG
    assert tuple(event.action for event in store.list_audit_events(10)) == (
        AuditAction.CREATE,
        AuditAction.CREATE,
        AuditAction.CREATE,
        AuditAction.CREATE,
        AuditAction.IMPORT,
    )
    replay = store.import_validated(
        batch,
        actor_id="curator-1",
        idempotency_key="import-1",
        expected_heads={item.record_id: None for item in (*links, record)},
    )
    assert not replay.created


def test_store_paths_reject_outside_and_symlink_escape(project_tmp: Path) -> None:
    root = project_tmp / "root"
    local = root / ".tmp"
    local.mkdir(parents=True)
    outside = project_tmp / "outside"
    outside.mkdir()

    with pytest.raises(KnowledgeStoreError, match="inside the project"):
        KnowledgeStore(root, outside / "db.sqlite3", local / "blobs", store_limits())

    link = local / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("directory symlinks are unavailable on this host")
    with pytest.raises(KnowledgeStoreError, match="inside the project"):
        KnowledgeStore(root, link / "db.sqlite3", local / "blobs", store_limits())


@pytest.mark.parametrize(
    "field",
    [
        "busy_timeout_ms",
        "max_records_per_transaction",
        "max_read_records",
        "max_read_connections",
        "max_write_connections",
    ],
)
def test_store_operational_bounds_reject_zero(field: str) -> None:
    with pytest.raises(ValidationError):
        store_limits(**{field: 0})


def test_failed_import_blob_lifecycle_policy_is_explicit_and_fail_closed() -> None:
    with pytest.raises(ValidationError):
        store_limits(failed_import_blob_policy="delete")  # type: ignore[arg-type]


def test_read_concurrency_limit_uses_injected_busy_timeout(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(
        project_root,
        project_tmp,
        busy_timeout_ms=11,
        max_read_connections=1,
    )
    with (
        store.read_snapshot(),
        pytest.raises(KnowledgeStoreLimitError, match="read concurrency"),
    ):
        store.list_current(1)
