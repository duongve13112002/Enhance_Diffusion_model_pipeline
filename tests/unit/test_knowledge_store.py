"""Focused SQLite WAL, revision, audit, and snapshot tests."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction.knowledge_store as knowledge_store_module
import image_correction.safe_artifact_io as safe_artifact_io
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
from tests.sqlite_support import TEST_SQLITE_POLICY

NOW = datetime(2026, 9, 19, 10, 0, tzinfo=UTC)
PNG = b"\x89PNG\r\n\x1a\nstore-test"


def store_limits(**overrides: int | float) -> KnowledgeStoreLimits:
    values = {
        "sqlite_policy": TEST_SQLITE_POLICY,
        "busy_timeout_ms": 2_321,
        "max_records_per_transaction": 7,
        "max_read_records": 31,
        "scan_page_rows": 64,
        "scan_page_bytes": 1048576,
        "scan_timeout_seconds": 30.0,
        "max_read_connections": 3,
        "max_write_connections": 2,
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

    with closing(sqlite3.connect(store.database_path)) as connection, connection:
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


@pytest.mark.parametrize("value", ["retain_content_addressed", "delete"])
def test_removed_failed_import_blob_policy_is_refused_by_name(value: str) -> None:
    # Safety-bound since R3 Batch 6: retention is not a choice, so the key is gone.
    with pytest.raises(ValidationError, match="failed_import_blob_policy"):
        store_limits(failed_import_blob_policy=value)  # type: ignore[arg-type]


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


def test_store_atomic_database_replacement_and_rollback_poison_instance(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    record = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        record,
        actor_id="curator-1",
        idempotency_key="original-store-record",
        expected_version_id=None,
    )
    replacement_path = project_tmp / "replacement.sqlite3"
    KnowledgeStore(
        project_root,
        replacement_path,
        project_tmp / "replacement-blobs",
        store_limits(),
    )
    original_backup = project_tmp / "original.sqlite3"
    store.database_path.replace(original_backup)
    replacement_path.replace(store.database_path)
    try:
        with pytest.raises(KnowledgeStoreError, match="file identity changed"):
            store.get_current(record.record_id)
    finally:
        store.database_path.replace(replacement_path)
        original_backup.replace(store.database_path)

    with pytest.raises(KnowledgeStoreError, match="file identity changed"):
        store.get_current(record.record_id)
    restarted = make_store(project_root, project_tmp)
    assert restarted.get_current(record.record_id) == record


def test_store_persistent_identity_rejects_replacement_even_if_file_identity_matches(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = make_store(project_root, project_tmp)
    replacement_path = project_tmp / "replacement.sqlite3"
    KnowledgeStore(
        project_root,
        replacement_path,
        project_tmp / "replacement-blobs",
        store_limits(),
    )
    original_backup = project_tmp / "original.sqlite3"
    store.database_path.replace(original_backup)
    replacement_path.replace(store.database_path)
    monkeypatch.setattr(knowledge_store_module.os.path, "samestat", lambda _a, _b: True)
    try:
        with pytest.raises(KnowledgeStoreError, match="persistent identity changed"):
            store.list_current(1)
    finally:
        store.database_path.replace(replacement_path)
        original_backup.replace(store.database_path)


def test_store_rejects_same_inode_same_instance_snapshot_rollback(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="generation-one",
        expected_version_id=None,
    )
    old_snapshot = project_tmp / "old-snapshot.sqlite3"
    with (
        closing(sqlite3.connect(store.database_path)) as source_connection,
        source_connection,
        closing(sqlite3.connect(old_snapshot)) as destination_connection,
        destination_connection,
    ):
        source_connection.backup(destination_connection)
    second = publisher_record("publisher-2", "publisher-2-v1")
    store.create_version(
        second,
        actor_id="curator-1",
        idempotency_key="generation-two",
        expected_version_id=None,
    )
    before_overwrite = store.database_path.lstat()
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        live_identity = connection.execute(
            "SELECT store_instance_id, commit_generation "
            "FROM knowledge_store_identity WHERE singleton = 1"
        ).fetchone()
    with closing(sqlite3.connect(old_snapshot)) as connection, connection:
        old_identity = connection.execute(
            "SELECT store_instance_id, commit_generation "
            "FROM knowledge_store_identity WHERE singleton = 1"
        ).fetchone()
    assert live_identity is not None and old_identity is not None
    assert live_identity[0] == old_identity[0]
    assert live_identity[1] > old_identity[1]
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()

    with (
        old_snapshot.open("rb") as source,
        store.database_path.open("r+b") as destination,
    ):
        destination.seek(0)
        destination.write(source.read())
        destination.truncate()
        destination.flush()
        os.fsync(destination.fileno())
    assert os.path.samestat(before_overwrite, store.database_path.lstat())
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        rolled_back_identity = connection.execute(
            "SELECT store_instance_id, commit_generation "
            "FROM knowledge_store_identity WHERE singleton = 1"
        ).fetchone()
    assert rolled_back_identity == old_identity

    with pytest.raises(KnowledgeStoreError, match="generation rolled back"):
        store.list_current(10)


class _IdentityReadPausingConnection:
    """Test-only proxy that pauses after the identity read, before the rollback check."""

    def __init__(self, connection: sqlite3.Connection, pause: Callable[[], None]) -> None:
        self._connection = connection
        self._pause = pause

    def execute(self, sql: str, *args: Any) -> Any:
        cursor = self._connection.execute(sql, *args)
        if "FROM knowledge_store_identity" not in sql:
            return cursor
        rows = cursor.fetchall()
        self._pause()
        return SimpleNamespace(fetchall=lambda: rows)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


def test_opening_read_older_than_a_concurrent_commit_does_not_poison_store(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Regression for the R2 sibling-store race (P1-B). A reader opened a connection
    # and read the generation, another thread committed and recorded a newer one, and
    # the reader's check then reported a rollback and poisoned the store instance.
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="generation-reader-first",
        expected_version_id=None,
    )
    reader_fetched = threading.Event()
    commit_recorded = threading.Event()
    paused: list[bool] = []
    original_connect = sqlite3.connect

    def pause_first_reader_identity_read() -> None:
        if not paused:
            paused.append(True)
            reader_fetched.set()
            assert commit_recorded.wait(timeout=5)

    def connect(*args: Any, **kwargs: Any) -> Any:
        connection = original_connect(*args, **kwargs)
        if threading.current_thread().name != "knowledge-reader":
            return connection
        return _IdentityReadPausingConnection(connection, pause_first_reader_identity_read)

    monkeypatch.setattr(sqlite3, "connect", connect)
    generation_before = store._max_seen_generation
    outcome: list[object] = []

    def read() -> None:
        try:
            outcome.append(store.get_current(first.record_id))
        except BaseException as error:
            outcome.append(error)

    reader = threading.Thread(target=read, name="knowledge-reader")
    reader.start()
    try:
        assert reader_fetched.wait(timeout=5)
        second = publisher_record("publisher-2", "publisher-2-v1")
        store.create_version(
            second,
            actor_id="curator-1",
            idempotency_key="generation-reader-second",
            expected_version_id=None,
        )
        assert generation_before is not None
        assert store._max_seen_generation is not None
        assert store._max_seen_generation > generation_before
    finally:
        commit_recorded.set()
        reader.join(timeout=5)
    assert not reader.is_alive()
    assert outcome == [first]
    assert store.list_current(10) == (first, second)


def test_store_accepts_monotonic_generation_from_concurrent_instances(
    project_root: Path,
    project_tmp: Path,
) -> None:
    first_store = make_store(project_root, project_tmp)
    second_store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    first_store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="first-process-write",
        expected_version_id=None,
    )
    assert second_store.get_current(first.record_id) == first

    second = publisher_record("publisher-2", "publisher-2-v1")
    second_store.create_version(
        second,
        actor_id="curator-2",
        idempotency_key="second-process-write",
        expected_version_id=None,
    )
    assert first_store.list_current(10) == (first, second)


def test_store_migrates_v1_identity_once_and_rejects_newer_schema(
    project_root: Path,
    project_tmp: Path,
) -> None:
    legacy_path = project_tmp / "legacy.sqlite3"
    with closing(sqlite3.connect(legacy_path)) as connection, connection:
        connection.execute("CREATE TABLE knowledge_store_meta (schema_version INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO knowledge_store_meta (schema_version) VALUES (1)")
    KnowledgeStore(
        project_root,
        legacy_path,
        project_tmp / "legacy-blobs",
        store_limits(),
    )
    with closing(sqlite3.connect(legacy_path)) as connection, connection:
        assert connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchall() == [
            (4,)
        ]
        identity_rows = connection.execute(
            "SELECT store_instance_id, commit_generation "
            "FROM knowledge_store_identity WHERE singleton = 1"
        ).fetchall()
    assert len(identity_rows) == 1
    assert len(str(identity_rows[0][0])) == 32
    assert identity_rows[0][1] == 0

    missing_identity_path = project_tmp / "missing-identity.sqlite3"
    with closing(sqlite3.connect(missing_identity_path)) as connection, connection:
        connection.execute("CREATE TABLE knowledge_store_meta (schema_version INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO knowledge_store_meta (schema_version) VALUES (2)")
    with pytest.raises(KnowledgeStoreError, match="persistent identity is unavailable"):
        KnowledgeStore(
            project_root,
            missing_identity_path,
            project_tmp / "missing-identity-blobs",
            store_limits(),
        )
    with closing(sqlite3.connect(missing_identity_path)) as connection, connection:
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'knowledge_store_identity'"
            ).fetchall()
            == []
        )

    newer_path = project_tmp / "newer.sqlite3"
    with closing(sqlite3.connect(newer_path)) as connection, connection:
        connection.execute("CREATE TABLE knowledge_store_meta (schema_version INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO knowledge_store_meta (schema_version) VALUES (5)")
    with pytest.raises(KnowledgeStoreError, match="schema is incompatible"):
        KnowledgeStore(
            project_root,
            newer_path,
            project_tmp / "newer-blobs",
            store_limits(),
        )
    with closing(sqlite3.connect(newer_path)) as connection, connection:
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'knowledge_store_identity'"
            ).fetchall()
            == []
        )


def _drop_knowledge_commit_tokens(connection: sqlite3.Connection) -> None:
    """Return a current store to the schema-2 layout, as an old file would have."""

    connection.execute("DROP TRIGGER knowledge_commit_tokens_no_update")
    connection.execute("DROP TRIGGER knowledge_commit_tokens_no_delete")
    connection.execute("DROP TABLE knowledge_commit_tokens")
    connection.execute("UPDATE knowledge_store_meta SET schema_version = 2")


def test_store_migrates_schema_two_additively_and_keeps_its_records(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="schema-two-record",
        expected_version_id=None,
    )
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        _drop_knowledge_commit_tokens(connection)
        identity_before = connection.execute(
            "SELECT store_instance_id, commit_generation FROM knowledge_store_identity"
        ).fetchone()
        audit_before = connection.execute("SELECT COUNT(*) FROM knowledge_audit_events").fetchone()

    migrated = make_store(project_root, project_tmp)
    assert migrated.list_current(10) == (first,)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchall() == [
            (4,)
        ]
        assert (
            connection.execute(
                "SELECT store_instance_id, commit_generation FROM knowledge_store_identity"
            ).fetchone()
            == identity_before
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM knowledge_audit_events").fetchone()
            == audit_before
        )
        assert connection.execute("SELECT generation FROM knowledge_commit_tokens").fetchall() == [
            (identity_before[1],)
        ]


def test_concurrent_openers_migrate_a_schema_two_store_exactly_once(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both openers read schema 2 before either may migrate; only one migrates (QA P2-1)."""

    store = make_store(project_root, project_tmp)
    first = publisher_record("publisher-1", "publisher-v1")
    store.create_version(
        first,
        actor_id="curator-1",
        idempotency_key="schema-two-race",
        expected_version_id=None,
    )
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        _drop_knowledge_commit_tokens(connection)
    connection.close()

    past_schema_read: set[int] = set()
    past_schema_read_lock = threading.Lock()
    both_past_schema_read = threading.Event()
    original_connect = KnowledgeStore._connect

    def traced_connect(self: KnowledgeStore) -> sqlite3.Connection:
        connection = original_connect(self)

        def trace(statement: str) -> None:
            # The WAL pragma runs after the fail-fast schema read and before any write.
            if statement.startswith("PRAGMA journal_mode"):
                with past_schema_read_lock:
                    past_schema_read.add(threading.get_ident())
                    if len(past_schema_read) == 2:
                        both_past_schema_read.set()

        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(KnowledgeStore, "_connect", traced_connect)
    blocker = sqlite3.connect(store.database_path, isolation_level=None)
    outcomes: list[str] = []
    try:
        blocker.execute("BEGIN IMMEDIATE")

        def open_store() -> None:
            try:
                make_store(project_root, project_tmp, busy_timeout_ms=20_000)
                outcomes.append("opened")
            except Exception as error:  # the test asserts every outcome
                outcomes.append(f"{type(error).__name__}: {error}")

        threads = [threading.Thread(target=open_store) for _ in range(2)]
        for thread in threads:
            thread.start()
        assert both_past_schema_read.wait(timeout=10)
        blocker.execute("ROLLBACK")
    finally:
        blocker.close()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()

    assert outcomes == ["opened", "opened"]
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchall() == [
            (4,)
        ]
        generation = connection.execute(
            "SELECT commit_generation FROM knowledge_store_identity"
        ).fetchone()[0]
        assert connection.execute("SELECT generation FROM knowledge_commit_tokens").fetchall() == [
            (generation,)
        ]
    connection.close()
    assert make_store(project_root, project_tmp).list_current(10) == (first,)


def test_older_build_write_without_a_token_is_named_by_generation(
    project_root: Path,
    project_tmp: Path,
) -> None:
    """QA P3-2: a build without tokens writing after the upgrade is reported precisely."""

    store = make_store(project_root, project_tmp)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        # What a schema-2 process still running after the upgrade does on each commit.
        generation = connection.execute(
            "UPDATE knowledge_store_identity SET commit_generation = commit_generation + 1 "
            "RETURNING commit_generation"
        ).fetchone()[0]
    connection.close()

    expected = rf"commit token is missing at generation {generation};.*older build"
    with pytest.raises(KnowledgeStoreError, match=expected):
        store.list_current(10)
    with pytest.raises(KnowledgeStoreError, match=expected):
        make_store(project_root, project_tmp)


def test_store_schema_three_without_its_token_table_fails_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        _drop_knowledge_commit_tokens(connection)
        connection.execute("UPDATE knowledge_store_meta SET schema_version = 3")

    with pytest.raises(KnowledgeStoreError, match="commit token is missing"):
        make_store(project_root, project_tmp)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'knowledge_commit_tokens'"
            ).fetchall()
            == []
        )


def test_store_pre_token_schema_with_a_token_row_is_not_rewritten(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        connection.execute("UPDATE knowledge_store_meta SET schema_version = 2")

    with pytest.raises(KnowledgeStoreError, match="conflict with its schema version"):
        make_store(project_root, project_tmp)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchall() == [
            (2,)
        ]


def test_store_commit_tokens_are_immutable(project_root: Path, project_tmp: Path) -> None:
    store = make_store(project_root, project_tmp)
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        for statement in (
            "UPDATE knowledge_commit_tokens SET token = token",
            "DELETE FROM knowledge_commit_tokens",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(statement)


def _copy_knowledge_database(source_path: Path, destination_path: Path) -> None:
    with (
        closing(sqlite3.connect(source_path)) as source,
        closing(sqlite3.connect(destination_path)) as destination,
    ):
        source.backup(destination)


@pytest.mark.parametrize("lost_commits", [1, 2])
def test_store_detects_a_restored_generation_reached_again_by_another_instance(
    project_root: Path,
    project_tmp: Path,
    lost_commits: int,
) -> None:
    # Regression for R2 WP12-A0 P3-1 (ABA). The file is restored to a snapshot and
    # another store instance commits until the lost generation number is reached
    # again. The counter alone cannot see the lost commits; the token at the
    # generation this process already observed differs, so the store fails closed.
    store = make_store(project_root, project_tmp)
    store.create_version(
        publisher_record("publisher-0", "publisher-0-v1"),
        actor_id="curator-1",
        idempotency_key="aba-baseline",
        expected_version_id=None,
    )
    snapshot = project_tmp / f"knowledge-aba-{lost_commits}.sqlite3"
    _copy_knowledge_database(store.database_path, snapshot)
    for index in range(lost_commits):
        store.create_version(
            publisher_record(f"publisher-lost-{index}", f"publisher-lost-{index}-v1"),
            actor_id="curator-1",
            idempotency_key=f"aba-lost-{index}",
            expected_version_id=None,
        )
    seen = store._max_seen_generation

    _copy_knowledge_database(snapshot, store.database_path)
    other = make_store(project_root, project_tmp)
    for index in range(lost_commits):
        other.create_version(
            publisher_record(f"publisher-other-{index}", f"publisher-other-{index}-v1"),
            actor_id="curator-2",
            idempotency_key=f"aba-other-{index}",
            expected_version_id=None,
        )
    assert other._max_seen_generation == seen

    # WP12-A1 carried P3: the message names the reused generation like the other ledgers.
    with pytest.raises(
        KnowledgeStoreError, match=rf"commit generation was reused \(generation {seen}\)"
    ):
        store.list_current(10)


def test_store_database_creation_race_is_a_typed_failure(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raced_open(*_args: object, **_kwargs: object) -> int:
        raise FileExistsError("test-owned creation race")

    monkeypatch.setattr(knowledge_store_module.os, "open", raced_open)

    with pytest.raises(KnowledgeStoreError, match="regular no-link"):
        KnowledgeStore(
            project_root,
            project_tmp / "raced.sqlite3",
            project_tmp / "raced-blobs",
            store_limits(),
        )


def test_store_database_path_must_be_a_regular_file(
    project_root: Path,
    project_tmp: Path,
) -> None:
    database_directory = project_tmp / "database-directory"
    database_directory.mkdir()

    with pytest.raises(KnowledgeStoreError, match="regular no-link"):
        KnowledgeStore(
            project_root,
            database_directory,
            project_tmp / "directory-blobs",
            store_limits(),
        )


def test_blob_root_replacement_and_rollback_poison_store(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    original_root = store.blob_root.with_name("blobs-original")
    store.blob_root.rename(original_root)
    store.blob_root.mkdir()
    digest = hashlib.sha256(PNG).hexdigest()
    asset = ValidatedAsset(
        bundle_path="assets/example.png",
        sha256=digest,
        content_type="image/png",
        data=PNG,
    )
    try:
        with pytest.raises(KnowledgeStoreError, match="blob root identity changed"):
            store._materialize_blob(asset)
        assert not (store.blob_root / digest[:2] / digest).exists()
    finally:
        store.blob_root.rmdir()
        original_root.rename(store.blob_root)

    with pytest.raises(KnowledgeStoreError, match="blob root identity changed"):
        store._materialize_blob(asset)


def test_blob_root_symlink_swap_is_rejected(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    original_root = store.blob_root.with_name("blobs-original")
    replacement_root = store.blob_root.with_name("blobs-replacement")
    replacement_root.mkdir()
    store.blob_root.rename(original_root)
    try:
        try:
            store.blob_root.symlink_to(replacement_root, target_is_directory=True)
        except OSError as error:
            pytest.skip(f"directory symlink creation unavailable on this host: {error}")
        asset = ValidatedAsset(
            bundle_path="assets/example.png",
            sha256=hashlib.sha256(PNG).hexdigest(),
            content_type="image/png",
            data=PNG,
        )
        with pytest.raises(KnowledgeStoreError, match="blob root path or identity changed"):
            store._materialize_blob(asset)
    finally:
        if store.blob_root.is_symlink():
            store.blob_root.unlink()
        if original_root.exists():
            original_root.rename(store.blob_root)
        replacement_root.rmdir()


def test_blob_root_junction_metadata_is_rejected(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = make_store(project_root, project_tmp)
    original_is_junction = getattr(Path, "is_junction", None)

    def is_junction(path: Path) -> bool:
        if path == store.blob_root:
            return True
        return bool(original_is_junction is not None and original_is_junction(path))

    monkeypatch.setattr(Path, "is_junction", is_junction, raising=False)
    asset = ValidatedAsset(
        bundle_path="assets/example.png",
        sha256=hashlib.sha256(PNG).hexdigest(),
        content_type="image/png",
        data=PNG,
    )

    with pytest.raises(KnowledgeStoreError, match="blob root path or identity changed"):
        store._materialize_blob(asset)


def test_blob_shard_replacement_and_rollback_poison_store(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = make_store(project_root, project_tmp)
    digest = hashlib.sha256(PNG).hexdigest()
    asset = ValidatedAsset(
        bundle_path="assets/example.png",
        sha256=digest,
        content_type="image/png",
        data=PNG,
    )
    destination, created = store._materialize_blob(asset)
    assert created is True
    shard = destination.parent
    original_shard = shard.with_name(f"{shard.name}-original")
    shard.rename(original_shard)
    shard.mkdir()
    try:
        with pytest.raises(KnowledgeStoreError, match="blob shard identity changed"):
            store._materialize_blob(asset)
    finally:
        shard.rmdir()
        original_shard.rename(shard)

    with pytest.raises(KnowledgeStoreError, match="blob shard identity changed"):
        store._materialize_blob(asset)


def test_blob_existing_file_replacement_during_open_is_rejected(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = make_store(project_root, project_tmp)
    digest = hashlib.sha256(PNG).hexdigest()
    asset = ValidatedAsset(
        bundle_path="assets/example.png",
        sha256=digest,
        content_type="image/png",
        data=PNG,
    )
    destination, created = store._materialize_blob(asset)
    assert created is True
    replacement = project_tmp / "replacement-blob"
    replacement.write_bytes(PNG)
    real_open = safe_artifact_io.os.open
    replaced = False

    def replace_then_open(
        path: str | Path,
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        nonlocal replaced
        if not replaced and Path(path) == destination:
            replacement.replace(destination)
            replaced = True
        if dir_fd is None:
            return real_open(path, flags, mode)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(safe_artifact_io.os, "open", replace_then_open)

    with pytest.raises(KnowledgeStoreError, match="unsafe or different content"):
        store._materialize_blob(asset)
    assert replaced is True


def test_schema_three_migration_preserves_legacy_golden_records_etags_audit_and_tokens(
    project_root: Path, project_tmp: Path
) -> None:
    # Generated using the unmodified base knowledge_contracts.py at 30ff5cb.
    raw = (project_root / "tests/fixtures/knowledge-legacy-golden.json").read_text(encoding="utf-8")
    record = KnowledgeRecord.model_validate_json(raw)
    assert record.etag == "30cf277176010c45323d4a75eeb0adfbdd00eddd9f4e04d5bd3005ab9bd7fdda"
    assert (
        record.payload_sha256 == "36f265627fc038544423d5659ecbee50cc05a0f4326453db4ab641d1b1ed1155"
    )
    store = make_store(project_root, project_tmp)
    store.create_version(
        record, actor_id="curator-1", idempotency_key="legacy-golden", expected_version_id=None
    )
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        connection.execute("UPDATE knowledge_store_meta SET schema_version = 3")
        records_before = connection.execute("SELECT * FROM knowledge_records").fetchall()
        audit_before = connection.execute("SELECT * FROM knowledge_audit_events").fetchall()
        tokens_before = connection.execute("SELECT * FROM knowledge_commit_tokens").fetchall()
        idempotency_before = connection.execute("SELECT * FROM knowledge_idempotency").fetchall()
        assert idempotency_before[0][1] == (
            "439c61d790c29897fadfc4d62c42a3ef1cce939642f4ee286378cd942211fd9e"
        )
    migrated = make_store(project_root, project_tmp)
    stored = migrated.get_current(record.record_id)
    assert stored == record
    assert stored.etag == record.etag and stored.payload_sha256 == record.payload_sha256
    with closing(sqlite3.connect(store.database_path)) as connection, connection:
        assert connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchall() == [
            (4,)
        ]
        assert connection.execute("SELECT * FROM knowledge_records").fetchall() == records_before
        assert connection.execute("SELECT * FROM knowledge_audit_events").fetchall() == audit_before
        assert (
            connection.execute("SELECT * FROM knowledge_commit_tokens").fetchall() == tokens_before
        )
        assert (
            connection.execute("SELECT * FROM knowledge_idempotency").fetchall()
            == idempotency_before
        )
    replay = migrated.create_versions(
        (record,),
        actor_id="curator-1",
        idempotency_key="legacy-golden",
        expected_heads={record.record_id: None},
        guard_heads={},
    )
    assert replay.created is False and replay.records == (record,)


def test_guard_heads_check_unwritten_winner_inside_transaction(
    project_root: Path, project_tmp: Path
) -> None:
    store = make_store(project_root, project_tmp)
    winner = publisher_record("winner", "winner-v1")
    loser = publisher_record("loser", "loser-v1")
    store.create_versions(
        (winner, loser),
        actor_id="curator-1",
        idempotency_key="seed-pair",
        expected_heads={"winner": None, "loser": None},
    )
    revised = publisher_record("loser", "loser-v2", revision_number=2, revision_of="loser-v1")
    with pytest.raises(KnowledgeConflictError, match="guard"):
        store.create_versions(
            (revised,),
            actor_id="curator-1",
            idempotency_key="guarded",
            expected_heads={"loser": "loser-v1"},
            guard_heads={"winner": "stale-v1"},
        )
    assert store.get_current("loser") == loser
    assert store.get_version("loser-v2") is None
    assert len(store.list_audit_events(10)) == 2
    committed = store.create_versions(
        (revised,),
        actor_id="curator-1",
        idempotency_key="guarded",
        expected_heads={"loser": "loser-v1"},
        guard_heads={"winner": "winner-v1"},
    )
    assert committed.created is True
    with pytest.raises(KnowledgeConflictError, match="idempotency"):
        store.create_versions(
            (revised,),
            actor_id="curator-1",
            idempotency_key="guarded",
            expected_heads={"loser": "loser-v1"},
            guard_heads={"winner": "different-v1"},
        )


@pytest.mark.parametrize("corruption", ["sha", "version"])
def test_region_store_refuses_forged_asset_pin(
    project_root: Path, project_tmp: Path, corruption: str
) -> None:
    from image_correction.knowledge_contracts import AssetRegionPayload, NormalizedRegionBox

    store = make_store(project_root, project_tmp)
    asset = asset_record()
    records = (*asset_link_records(), asset)
    store.create_versions(
        records,
        actor_id="curator-1",
        idempotency_key="seed-asset",
        expected_heads={r.record_id: None for r in records},
    )
    box = NormalizedRegionBox(x0=0.0, y0=0.0, x1=0.5, y1=0.5)
    payload = AssetRegionPayload(
        region_id="region-1",
        asset_id=asset.record_id,
        asset_version_id="absent-version" if corruption == "version" else asset.version_id,
        asset_sha256="f" * 64 if corruption == "sha" else asset.payload.asset.sha256,
        label="badge",
        role="component_evidence",
        geometry=box,
        selector=box.selector,
    )
    region = KnowledgeRecord.model_validate(
        {
            **asset.model_dump(mode="python"),
            "record_id": "region-1",
            "version_id": "region-v1",
            "payload": payload,
            "payload_sha256": knowledge_payload_sha256(payload),
        }
    )
    with pytest.raises(KnowledgeConflictError):
        store.create_version(
            region, actor_id="curator-1", idempotency_key="forged-region", expected_version_id=None
        )
    assert store.get_current("region-1") is None
    assert store.get_version("region-v1") is None


def test_complete_curation_scan_refuses_truncation(project_root: Path, project_tmp: Path) -> None:
    store = make_store(project_root, project_tmp)
    records = (publisher_record("a", "a-v1"), publisher_record("z", "z-v1"))
    store.create_versions(
        records,
        actor_id="curator-1",
        idempotency_key="complete-scan",
        expected_heads={r.record_id: None for r in records},
    )
    assert store.list_current(1) == records[:1]
    with pytest.raises(KnowledgeStoreLimitError, match="complete scan"):
        store.list_current(1, require_complete=True)
    assert store.list_current(2, require_complete=True) == records
