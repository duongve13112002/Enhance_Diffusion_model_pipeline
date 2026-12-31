"""R-206 and R-258 complete reads, graph authorization and pagination."""

from __future__ import annotations

import hashlib
from contextlib import closing
from itertools import chain, repeat
from pathlib import Path

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.knowledge_store as store_module
from image_correction.config import KnowledgeIndexSettings, KnowledgeStoreSettings
from image_correction.knowledge_contracts import KnowledgeRecordKind, canonical_json_bytes
from image_correction.knowledge_import import ValidatedKnowledgeImport
from image_correction.knowledge_store import (
    KnowledgeStore,
    KnowledgeStoredJsonError,
    KnowledgeStoreLimitError,
)
from tests.unit.test_knowledge_store import make_store, publisher_record, store_limits


@pytest.fixture
def seeded(project_root: Path, project_tmp: Path) -> KnowledgeStore:
    store = make_store(project_root, project_tmp)
    records = tuple(publisher_record(key, f"{key}-v1", name="Phở bò") for key in ("z", "a2", "a1"))
    store.create_versions(
        records,
        actor_id="curator",
        idempotency_key="seed",
        expected_heads={record.record_id: None for record in records},
    )
    return store


def _metadata_queries(statements: list[str]) -> list[str]:
    return [statement for statement in statements if "length(CAST(records.record_json" in statement]


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@example(rows=2**70)
@given(rows=st.integers(1, 8))
def test_keyset_page_size_preserves_records_order_and_legacy_digest(
    seeded: KnowledgeStore, project_root: Path, rows: int
) -> None:
    bounded = seeded.list_current(31)
    with seeded._connection() as connection:
        legacy_rows = connection.execute(
            "SELECT records.record_json, records.record_etag, records.version_id "
            "FROM knowledge_heads JOIN knowledge_records AS records USING (version_id)"
        ).fetchall()
    hashes = sorted(
        (version, hashlib.sha256(canonical_json_bytes((record, etag))).hexdigest())
        for record, etag, version in legacy_rows
    )
    legacy_digest = hashlib.sha256(canonical_json_bytes(hashes)).hexdigest()
    store = KnowledgeStore(
        project_root, seeded.database_path, seeded.blob_root, store_limits(scan_page_rows=rows)
    )
    statements: list[str] = []
    with store.read_snapshot() as snapshot:
        snapshot._connection.set_trace_callback(statements.append)
        assert snapshot.list_current() == bounded
        metadata = _metadata_queries(statements)
        assert len(metadata) == (len(bounded) + rows - 1) // rows + 1
        plan = snapshot._connection.execute("EXPLAIN QUERY PLAN " + metadata[1]).fetchall()
        assert any("SEARCH heads USING" in detail for *_, detail in plan)
        assert all("TEMP B-TREE" not in detail for *_, detail in plan)
        assert tuple(snapshot.iter_current(kind=KnowledgeRecordKind.PUBLISHER)) == bounded
    with store._authorization_scope() as authorization:
        heads, _, digest = authorization.read_heads()
        assert tuple(heads.values()) == bounded
        assert digest == legacy_digest


def test_page_bytes_split_and_refuse_an_oversized_utf8_head(
    seeded: KnowledgeStore, project_root: Path
) -> None:
    with seeded._connection() as connection:
        row_bytes = connection.execute(
            "SELECT length(CAST(record_json AS BLOB)) + length(CAST(record_etag AS BLOB)) "
            "+ length(CAST(record_id AS BLOB)) + length(CAST(version_id AS BLOB)) "
            "FROM knowledge_records WHERE record_id = 'a1'"
        ).fetchone()[0]
    for budget in (row_bytes + 4, row_bytes - 1):
        store = KnowledgeStore(
            project_root,
            seeded.database_path,
            seeded.blob_root,
            store_limits(scan_page_bytes=budget),
        )
        with store.read_snapshot() as snapshot:
            statements: list[str] = []
            snapshot._connection.set_trace_callback(statements.append)
            if budget >= row_bytes:
                assert snapshot.list_current() == seeded.list_current(31)
                assert len(_metadata_queries(statements)) == 4
            else:
                with pytest.raises(KnowledgeStoreLimitError, match="page byte budget"):
                    snapshot.list_current()


def test_scan_deadline_is_checked_between_pages(
    seeded: KnowledgeStore, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = chain(repeat(100.0, 5), repeat(102.0))
    monkeypatch.setattr(store_module, "monotonic", lambda: next(clock))
    store = KnowledgeStore(
        project_root,
        seeded.database_path,
        seeded.blob_root,
        store_limits(scan_page_rows=1, scan_timeout_seconds=1.5),
    )
    with pytest.raises(KnowledgeStoreLimitError, match="deadline exhausted"):
        store.list_current()


def test_later_page_keeps_initial_wal_snapshot_during_insert_and_update(
    seeded: KnowledgeStore, project_root: Path
) -> None:
    store = KnowledgeStore(
        project_root, seeded.database_path, seeded.blob_root, store_limits(scan_page_rows=1)
    )
    updated = publisher_record("z", "z-v2", revision_number=2, revision_of="z-v1")
    added = publisher_record("b", "b-v1")
    with store.read_snapshot() as snapshot, closing(snapshot.iter_current()) as records:
        generation = snapshot.commit_generation()
        assert next(records).record_id == "a1"
        seeded.create_versions(
            (updated, added),
            actor_id="curator",
            idempotency_key="concurrent",
            expected_heads={"z": "z-v1", "b": None},
        )
        assert next(records).version_id == "a2-v1"
        assert next(records).version_id == "z-v1"
        assert next(records, None) is None
        assert snapshot.commit_generation() == generation
    assert [record.version_id for record in store.list_current()] == [
        "a1-v1",
        "a2-v1",
        "b-v1",
        "z-v2",
    ]


def test_complete_scan_rejects_a_later_head_bound_to_foreign_bytes(
    seeded: KnowledgeStore, project_root: Path
) -> None:
    with seeded._connection() as connection:
        connection.execute("UPDATE knowledge_heads SET record_id = 'zz' WHERE record_id = 'z'")
    store = KnowledgeStore(
        project_root, seeded.database_path, seeded.blob_root, store_limits(scan_page_rows=1)
    )
    with pytest.raises(KnowledgeStoredJsonError, match="do not match their head"):
        store.list_current()


def test_authorized_import_and_complete_read_cross_10000_current_heads(
    project_root: Path, project_tmp: Path
) -> None:
    store = make_store(
        project_root, project_tmp, max_read_records=10_000, max_records_per_transaction=1_000
    )
    with store._authorization_scope() as authorization:
        for start in range(0, 10_001, 1_000):
            authorization.read_heads()
            records = tuple(
                publisher_record(f"id-{index:05}", f"id-{index:05}-v1")
                for index in range(start, min(start + 1_000, 10_001))
            )
            store.import_validated(
                ValidatedKnowledgeImport(records, {}, "a" * 64, None),
                actor_id="curator",
                idempotency_key=f"batch-{start}",
                expected_heads=dict.fromkeys(record.record_id for record in records),
                _authorization=authorization,
            )
    assert len(store.list_current(10_000, require_complete=False)) == 10_000
    with pytest.raises(KnowledgeStoreLimitError, match="complete scan bound"):
        store.list_current(10_000, require_complete=True)
    all_records = store.list_current()
    assert len(all_records) == 10_001
    assert all_records[-1].record_id == "id-10000"
    revision = publisher_record(
        "id-10000", "plain-v2", revision_number=2, revision_of="id-10000-v1"
    )
    store.create_versions(
        (revision,),
        actor_id="curator",
        idempotency_key="plain-write",
        expected_heads={"id-10000": "id-10000-v1"},
    )
    assert store.list_current()[-1] == revision


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("scan_page_rows", 0),
        ("scan_page_rows", True),
        ("scan_page_bytes", "100"),
        ("scan_timeout_seconds", float("inf")),
        ("max_snapshot_file_bytes", False),
    ],
)
def test_scan_settings_refuse_missing_or_invalid_values(key: str, invalid: object) -> None:
    schema = KnowledgeIndexSettings if key == "max_snapshot_file_bytes" else KnowledgeStoreSettings
    for provided in ({}, {key: invalid}):
        with pytest.raises(ValidationError) as error:
            schema.model_validate(provided)
        assert (key,) in {detail["loc"] for detail in error.value.errors()}
