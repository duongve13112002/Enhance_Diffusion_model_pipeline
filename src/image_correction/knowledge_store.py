"""Project-local SQLite WAL persistence for immutable knowledge revisions."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType
from typing import Literal, NoReturn
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from image_correction.knowledge_contracts import (
    AuditAction,
    KnowledgeAuditEvent,
    KnowledgeContractError,
    KnowledgeRecord,
    canonical_json_bytes,
    validate_hierarchy_acyclic,
    validate_knowledge_links,
    validate_revision_transition,
)
from image_correction.knowledge_import import ValidatedAsset, ValidatedKnowledgeImport
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)

_SAFE_OPERATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_BLOB_SHARD_HEX_CHARS = 2
_STORE_INSTANCE_ID = re.compile(r"^[0-9a-f]{32}$")


class KnowledgeStoreError(RuntimeError):
    """Base failure for durable knowledge persistence."""


class KnowledgeConflictError(KnowledgeStoreError):
    """Raised for duplicate identities, stale heads, or idempotency conflicts."""


class KnowledgeStoreLimitError(KnowledgeStoreError):
    """Raised before work that exceeds an injected store bound."""


class KnowledgeStoreLimits(BaseModel):
    """Injected SQLite transaction, read, and in-process concurrency bounds."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    busy_timeout_ms: StrictInt = Field(gt=0)
    max_records_per_transaction: StrictInt = Field(gt=0)
    max_read_records: StrictInt = Field(gt=0)
    max_read_connections: StrictInt = Field(gt=0)
    max_write_connections: StrictInt = Field(gt=0)
    failed_import_blob_policy: Literal["retain_content_addressed"]


@dataclass(frozen=True, slots=True)
class KnowledgeWriteResult:
    """Committed versions returned by a new or idempotently replayed write."""

    records: tuple[KnowledgeRecord, ...]
    audit_event_ids: tuple[str, ...]
    created: bool


class KnowledgeSnapshot:
    """Read helpers bound to one already-open SQLite snapshot transaction."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        max_read_records: int,
        validate_connection: Callable[[], None],
    ) -> None:
        self._connection = connection
        self._max_read_records = max_read_records
        self._validate_connection = validate_connection

    def get_current(self, record_id: str) -> KnowledgeRecord | None:
        _validate_operation_id(record_id, "record_id")
        self._validate_connection()
        try:
            row = self._connection.execute(
                """
                SELECT records.record_json, records.record_etag
                FROM knowledge_heads AS heads
                JOIN knowledge_records AS records ON records.version_id = heads.version_id
                WHERE heads.record_id = ?
                """,
                (record_id,),
            ).fetchone()
        finally:
            self._validate_connection()
        return None if row is None else _verified_record(row)

    def get_version(self, version_id: str) -> KnowledgeRecord | None:
        _validate_operation_id(version_id, "version_id")
        self._validate_connection()
        try:
            row = self._connection.execute(
                "SELECT record_json, record_etag FROM knowledge_records WHERE version_id = ?",
                (version_id,),
            ).fetchone()
        finally:
            self._validate_connection()
        return None if row is None else _verified_record(row)

    def list_current(self, limit: int) -> tuple[KnowledgeRecord, ...]:
        validated_limit = _validate_read_limit(limit, self._max_read_records)
        self._validate_connection()
        try:
            rows = self._connection.execute(
                """
                SELECT records.record_json, records.record_etag
                FROM knowledge_heads AS heads
                JOIN knowledge_records AS records ON records.version_id = heads.version_id
                ORDER BY heads.record_id
                LIMIT ?
                """,
                (validated_limit,),
            ).fetchall()
        finally:
            self._validate_connection()
        return tuple(_verified_record(row) for row in rows)


class KnowledgeStore:
    """Append-only record store with optimistic heads and a durable audit trail."""

    _SCHEMA_VERSION = 2
    _MIGRATABLE_SCHEMA_VERSION = 1

    def __init__(
        self,
        project_root: str | Path,
        database_path: str | Path,
        blob_root: str | Path,
        limits: KnowledgeStoreLimits,
    ) -> None:
        self._project_root = resolve_project_root(project_root)
        self._limits = limits
        supplied_database_path = Path(database_path).expanduser()
        lexical_database_path = (
            supplied_database_path
            if supplied_database_path.is_absolute()
            else self._project_root / supplied_database_path
        )
        lexical_database_path = Path(os.path.abspath(lexical_database_path))
        supplied_blob_root = Path(blob_root).expanduser()
        lexical_blob_root = (
            supplied_blob_root
            if supplied_blob_root.is_absolute()
            else self._project_root / supplied_blob_root
        )
        lexical_blob_root = Path(os.path.abspath(lexical_blob_root))
        try:
            resolve_project_path(
                self._project_root,
                database_path,
                approved_directories=None,
            )
            self._database_path = lexical_database_path
            resolve_project_path(
                self._project_root,
                blob_root,
                approved_directories=None,
            )
            self._blob_root = lexical_blob_root
        except ProjectPathError as error:
            raise KnowledgeStoreError(
                "knowledge storage paths must remain inside the project"
            ) from error
        if self._database_path == self._blob_root:
            raise KnowledgeStoreError("knowledge database and blob root must be distinct")
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._blob_root.mkdir(parents=True, exist_ok=True)
        try:
            resolve_project_path(
                self._project_root,
                self._database_path,
                approved_directories=None,
            )
            resolve_project_path(
                self._project_root,
                self._blob_root,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise KnowledgeStoreError(
                "knowledge storage path changed outside the project"
            ) from error
        if not self._blob_root.is_dir():
            raise KnowledgeStoreError("knowledge blob root must be a directory")
        self._read_slots = threading.BoundedSemaphore(limits.max_read_connections)
        self._write_slots = threading.BoundedSemaphore(limits.max_write_connections)
        self._identity_lock = threading.Lock()
        self._database_identity: os.stat_result | None = None
        self._store_instance_id: str | None = None
        self._max_seen_generation: int | None = None
        self._connection_generations: dict[int, int] = {}
        self._identity_failure: str | None = None
        self._blob_root_identity: os.stat_result | None = None
        self._blob_shard_identities: dict[str, os.stat_result] = {}
        self._blob_identity_failure: str | None = None
        self._prepare_database_file()
        self._prepare_blob_root()
        self._initialize()

    @property
    def database_path(self) -> Path:
        return self._database_path

    @property
    def blob_root(self) -> Path:
        return self._blob_root

    @property
    def journal_mode(self) -> str:
        with self._connection_slot(self._read_slots, "read"), self._connection() as connection:
            row = connection.execute("PRAGMA journal_mode").fetchone()
        if row is None:
            raise KnowledgeStoreError("SQLite journal mode is unavailable")
        return str(row[0]).lower()

    def create_version(
        self,
        record: KnowledgeRecord,
        *,
        actor_id: str,
        idempotency_key: str,
        expected_version_id: str | None,
    ) -> KnowledgeWriteResult:
        """Atomically create one initial or successor version."""

        return self.create_versions(
            (record,),
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            expected_heads={record.record_id: expected_version_id},
        )

    def create_versions(
        self,
        records: Sequence[KnowledgeRecord],
        *,
        actor_id: str,
        idempotency_key: str,
        expected_heads: Mapping[str, str | None],
        import_event: bool = False,
    ) -> KnowledgeWriteResult:
        """Atomically append bounded revision chains under explicit expected heads."""

        validated_records = tuple(records)
        if not validated_records:
            raise KnowledgeStoreLimitError("a knowledge transaction must contain records")
        if len(validated_records) > self._limits.max_records_per_transaction:
            raise KnowledgeStoreLimitError("knowledge transaction exceeds its record bound")
        _validate_operation_id(actor_id, "actor_id")
        _validate_operation_id(idempotency_key, "idempotency_key")
        record_ids = {record.record_id for record in validated_records}
        if set(expected_heads) != record_ids:
            raise KnowledgeConflictError("expected heads must cover exactly the written records")
        for value in expected_heads.values():
            if value is not None:
                _validate_operation_id(value, "expected_version_id")
        operation_sha256 = _operation_sha256(
            validated_records,
            expected_heads,
            actor_id,
            import_event,
        )
        idempotency_sha256 = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()

        with (
            self._connection_slot(self._write_slots, "write"),
            self._connection() as connection,
        ):
            try:
                connection.execute("BEGIN IMMEDIATE")
                replay = self._load_idempotent_result(
                    connection,
                    idempotency_key,
                    operation_sha256,
                )
                if replay is not None:
                    connection.execute("COMMIT")
                    return replay

                chains = _group_chains(validated_records)
                prior_by_id: dict[str, KnowledgeRecord | None] = {}
                for record_id, chain in chains.items():
                    previous = self._load_current(connection, record_id)
                    prior_by_id[record_id] = previous
                    actual_head = None if previous is None else previous.version_id
                    if expected_heads[record_id] != actual_head:
                        raise KnowledgeConflictError("knowledge write has a stale expected head")
                    self._validate_chain_against_head(previous, chain)

                self._validate_graph_after_write(connection, chains)
                audit_events: list[KnowledgeAuditEvent] = []
                now = datetime.now(UTC)
                for record_id in sorted(chains):
                    previous = prior_by_id[record_id]
                    for record in chains[record_id]:
                        action = AuditAction.CREATE if previous is None else AuditAction.REVISE
                        connection.execute(
                            """
                                INSERT INTO knowledge_records
                                    (version_id, record_id, revision_number, record_kind,
                                     record_json, record_etag, created_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?)
                                """,
                            (
                                record.version_id,
                                record.record_id,
                                record.revision_number,
                                record.kind.value,
                                record.model_dump_json(),
                                record.etag,
                                record.created_at.isoformat(),
                            ),
                        )
                        event = _audit_event(
                            actor_id=actor_id,
                            action=action,
                            record=record,
                            idempotency_sha256=idempotency_sha256,
                            occurred_at=now,
                        )
                        self._insert_audit(connection, event)
                        audit_events.append(event)
                        previous = record
                    head = chains[record_id][-1]
                    connection.execute(
                        """
                            INSERT INTO knowledge_heads (record_id, version_id, revision_number)
                            VALUES (?, ?, ?)
                            ON CONFLICT(record_id) DO UPDATE SET
                                version_id = excluded.version_id,
                                revision_number = excluded.revision_number
                            """,
                        (head.record_id, head.version_id, head.revision_number),
                    )
                if import_event:
                    import_audit = KnowledgeAuditEvent(
                        event_id=f"audit-{uuid4().hex}",
                        occurred_at=now,
                        actor_id=actor_id,
                        action=AuditAction.IMPORT,
                        idempotency_key_sha256=idempotency_sha256,
                    )
                    self._insert_audit(connection, import_audit)
                    audit_events.append(import_audit)

                version_ids = [record.version_id for record in validated_records]
                event_ids = [event.event_id for event in audit_events]
                connection.execute(
                    """
                        INSERT INTO knowledge_idempotency
                            (idempotency_key, operation_sha256, version_ids_json,
                             audit_event_ids_json)
                        VALUES (?, ?, ?, ?)
                        """,
                    (
                        idempotency_key,
                        operation_sha256,
                        json.dumps(version_ids, separators=(",", ":")),
                        json.dumps(event_ids, separators=(",", ":")),
                    ),
                )
                updated = connection.execute(
                    "UPDATE knowledge_store_identity "
                    "SET commit_generation = commit_generation + 1 "
                    "WHERE singleton = 1 AND store_instance_id = ?",
                    (self._store_instance_id,),
                )
                if updated.rowcount != 1:
                    raise KnowledgeStoreError("knowledge database persistent identity changed")
                connection.execute("COMMIT")
                return KnowledgeWriteResult(
                    records=validated_records,
                    audit_event_ids=tuple(event_ids),
                    created=True,
                )
            except (sqlite3.IntegrityError, KnowledgeContractError) as error:
                _rollback(connection)
                raise KnowledgeConflictError(
                    "knowledge revision transaction was rejected"
                ) from error
            except BaseException:
                _rollback(connection)
                raise

    def import_validated(
        self,
        batch: ValidatedKnowledgeImport,
        *,
        actor_id: str,
        idempotency_key: str,
        expected_heads: Mapping[str, str | None],
    ) -> KnowledgeWriteResult:
        """Materialize verified blobs and atomically append their validated metadata."""

        if not isinstance(batch, ValidatedKnowledgeImport):
            raise TypeError("batch must be a ValidatedKnowledgeImport")
        for asset in batch.assets.values():
            self._materialize_blob(asset)
        return self.create_versions(
            batch.records,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            expected_heads=expected_heads,
            import_event=True,
        )

    def get_current(self, record_id: str) -> KnowledgeRecord | None:
        with self.read_snapshot() as snapshot:
            return snapshot.get_current(record_id)

    def get_version(self, version_id: str) -> KnowledgeRecord | None:
        with self.read_snapshot() as snapshot:
            return snapshot.get_version(version_id)

    def list_current(self, limit: int) -> tuple[KnowledgeRecord, ...]:
        with self.read_snapshot() as snapshot:
            return snapshot.list_current(limit)

    def list_audit_events(self, limit: int) -> tuple[KnowledgeAuditEvent, ...]:
        validated_limit = _validate_read_limit(limit, self._limits.max_read_records)
        with self._connection_slot(self._read_slots, "read"), self._connection() as connection:
            self._validate_database_binding(connection)
            rows = connection.execute(
                """
                SELECT event_json FROM knowledge_audit_events
                ORDER BY sequence_number
                LIMIT ?
                """,
                (validated_limit,),
            ).fetchall()
            self._validate_database_binding(connection)
        return tuple(KnowledgeAuditEvent.model_validate_json(str(row[0])) for row in rows)

    @contextmanager
    def read_snapshot(self) -> Iterator[KnowledgeSnapshot]:
        """Hold a WAL read snapshot so later commits cannot change repeated reads."""

        with (
            self._connection_slot(self._read_slots, "read"),
            self._connection() as connection,
        ):
            try:
                connection.execute("BEGIN")
                connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchone()
                yield KnowledgeSnapshot(
                    connection,
                    self._limits.max_read_records,
                    lambda: self._validate_database_binding(connection),
                )
                connection.execute("COMMIT")
            except BaseException:
                _rollback(connection)
                raise

    @contextmanager
    def _connection_slot(
        self,
        semaphore: threading.BoundedSemaphore,
        label: str,
    ) -> Iterator[None]:
        acquired = semaphore.acquire(timeout=self._limits.busy_timeout_ms / 1000.0)
        if not acquired:
            raise KnowledgeStoreLimitError(f"knowledge {label} concurrency is saturated")
        try:
            yield
        finally:
            semaphore.release()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
        finally:
            try:
                self._validate_database_binding(connection)
            finally:
                with self._identity_lock:
                    self._connection_generations.pop(id(connection), None)
                connection.close()

    def _connect(self) -> sqlite3.Connection:
        self._validate_database_path_identity()
        uri = f"{self._database_path.as_uri()}?mode=rw&nofollow=1"
        try:
            connection = sqlite3.connect(
                uri,
                timeout=self._limits.busy_timeout_ms / 1000.0,
                isolation_level=None,
                uri=True,
            )
        except sqlite3.Error:
            self._poison_database_identity("knowledge database could not be opened safely")
        try:
            connection.execute(f"PRAGMA busy_timeout = {self._limits.busy_timeout_ms}")
            connection.execute("PRAGMA foreign_keys = ON")
            self._validate_database_binding(connection, opening=True)
        except BaseException:
            connection.close()
            raise
        return connection

    def _prepare_database_file(self) -> None:
        try:
            require_safe_project_artifact_path(
                self._database_path,
                project_root=self._project_root,
                must_exist=False,
            )
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0)
            )
            try:
                descriptor = os.open(self._database_path, flags, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(descriptor)
            safe_path = require_safe_project_artifact_path(
                self._database_path,
                project_root=self._project_root,
                must_exist=True,
            )
            identity = safe_path.lstat()
        except (OSError, ValueError) as error:
            raise KnowledgeStoreError(
                "knowledge database must be one regular no-link project file"
            ) from error
        with self._identity_lock:
            self._database_identity = identity

    def _prepare_blob_root(self) -> None:
        try:
            safe_root = require_safe_project_artifact_path(
                self._blob_root,
                project_root=self._project_root,
                must_exist=True,
                require_file=False,
            )
            identity = safe_root.lstat()
            if not safe_root.is_dir():
                raise ValueError("knowledge blob root is not a directory")
        except (OSError, ValueError) as error:
            raise KnowledgeStoreError(
                "knowledge blob root must be one regular no-link project directory"
            ) from error
        with self._identity_lock:
            self._blob_root_identity = identity

    def _validate_blob_root_identity(self) -> None:
        with self._identity_lock:
            failure = self._blob_identity_failure
            expected = self._blob_root_identity
        if failure is not None:
            raise KnowledgeStoreError(failure)
        if expected is None:
            self._poison_blob_identity("knowledge blob root identity is unavailable")
        try:
            safe_root = require_safe_project_artifact_path(
                self._blob_root,
                project_root=self._project_root,
                must_exist=True,
                require_file=False,
            )
            current = safe_root.lstat()
            if not safe_root.is_dir():
                raise ValueError("knowledge blob root is not a directory")
        except (OSError, ValueError):
            self._poison_blob_identity("knowledge blob root path or identity changed")
        if not os.path.samestat(expected, current):
            self._poison_blob_identity("knowledge blob root identity changed")

    def _ensure_blob_shard(self, shard: str) -> Path:
        self._validate_blob_root_identity()
        directory = self._blob_root / shard
        try:
            directory.mkdir()
        except FileExistsError:
            pass
        except OSError:
            self._poison_blob_identity("knowledge blob shard could not be created safely")
        self._validate_blob_root_identity()
        try:
            safe_directory = require_safe_project_artifact_path(
                directory,
                project_root=self._project_root,
                must_exist=True,
                require_file=False,
            )
            current = safe_directory.lstat()
            if not safe_directory.is_dir():
                raise ValueError("knowledge blob shard is not a directory")
        except (OSError, ValueError):
            self._poison_blob_identity("knowledge blob shard path or identity changed")
        with self._identity_lock:
            expected = self._blob_shard_identities.get(shard)
            if expected is None:
                self._blob_shard_identities[shard] = current
                identity_changed = False
            else:
                identity_changed = not os.path.samestat(expected, current)
        if identity_changed:
            self._poison_blob_identity("knowledge blob shard identity changed")
        self._validate_blob_root_identity()
        return safe_directory

    def _validate_blob_shard_identity(self, shard: str, directory: Path) -> None:
        self._validate_blob_root_identity()
        with self._identity_lock:
            expected = self._blob_shard_identities.get(shard)
        if expected is None:
            self._poison_blob_identity("knowledge blob shard identity is unavailable")
        try:
            safe_directory = require_safe_project_artifact_path(
                directory,
                project_root=self._project_root,
                must_exist=True,
                require_file=False,
            )
            current = safe_directory.lstat()
            if not safe_directory.is_dir():
                raise ValueError("knowledge blob shard is not a directory")
        except (OSError, ValueError):
            self._poison_blob_identity("knowledge blob shard path or identity changed")
        if not os.path.samestat(expected, current):
            self._poison_blob_identity("knowledge blob shard identity changed")
        self._validate_blob_root_identity()

    def _poison_blob_identity(self, message: str) -> NoReturn:
        with self._identity_lock:
            if self._blob_identity_failure is None:
                self._blob_identity_failure = message
            failure = self._blob_identity_failure
        raise KnowledgeStoreError(failure)

    def _validate_database_path_identity(self) -> None:
        with self._identity_lock:
            failure = self._identity_failure
            expected = self._database_identity
        if failure is not None:
            raise KnowledgeStoreError(failure)
        if expected is None:
            self._poison_database_identity("knowledge database identity is unavailable")
        try:
            safe_path = require_safe_project_artifact_path(
                self._database_path,
                project_root=self._project_root,
                must_exist=True,
            )
            current = safe_path.lstat()
        except (OSError, ValueError):
            self._poison_database_identity("knowledge database path or file identity changed")
        if not os.path.samestat(expected, current):
            self._poison_database_identity("knowledge database file identity changed")

    def _validate_database_binding(
        self,
        connection: sqlite3.Connection,
        *,
        opening: bool = False,
    ) -> None:
        """Bind a connection to the store identity and reject a rolled-back generation.

        A newly opened connection must not read below the process high-water floor
        captured before its identity read; an open connection must not read below its
        own previous generation.

        Known limitation: the check compares a counter, not a per-commit identity. If
        the file is restored to a snapshot whose generation is not below the floor (for
        example one generation back while another thread is still recording a newer
        read) and a later write reaches the lost generation number again, the lost
        commit is not detected.
        """

        self._validate_database_path_identity()
        expected_instance = self._store_instance_id
        if expected_instance is not None:
            # Capture the process-wide floor before the identity read starts. Another
            # thread may observe and record a newer generation after this point, which can
            # be newer than this statement's snapshot and must not count as a rollback.
            with self._identity_lock:
                floor = self._max_seen_generation
            try:
                schema_rows = connection.execute(
                    "SELECT schema_version FROM knowledge_store_meta"
                ).fetchall()
                identity_rows = connection.execute(
                    "SELECT store_instance_id, commit_generation "
                    "FROM knowledge_store_identity WHERE singleton = 1"
                ).fetchall()
            except sqlite3.Error:
                self._poison_database_identity(
                    "knowledge database persistent identity is unavailable"
                )
            if (
                schema_rows != [(self._SCHEMA_VERSION,)]
                or len(identity_rows) != 1
                or identity_rows[0][0] != expected_instance
                or not isinstance(identity_rows[0][1], int)
                or identity_rows[0][1] < 0
            ):
                self._poison_database_identity("knowledge database persistent identity changed")
            generation = int(identity_rows[0][1])
            connection_key = id(connection)
            with self._identity_lock:
                # Only the thread that owns this connection writes its baseline, so reading
                # it after the identity read is not racy.
                baseline = self._connection_generations.get(connection_key)
                if opening or baseline is None:
                    if floor is not None and generation < floor:
                        rollback_detected = True
                    else:
                        rollback_detected = False
                        self._connection_generations[connection_key] = generation
                elif generation < baseline:
                    rollback_detected = True
                else:
                    rollback_detected = False
                    self._connection_generations[connection_key] = generation
                if not rollback_detected and (
                    self._max_seen_generation is None or generation > self._max_seen_generation
                ):
                    self._max_seen_generation = generation
            if rollback_detected:
                self._poison_database_identity("knowledge database commit generation rolled back")
        self._validate_database_path_identity()

    def _poison_database_identity(self, message: str) -> NoReturn:
        with self._identity_lock:
            if self._identity_failure is None:
                self._identity_failure = message
            failure = self._identity_failure
        raise KnowledgeStoreError(failure)

    def _initialize(self) -> None:
        with (
            self._connection_slot(self._write_slots, "write"),
            self._connection() as connection,
        ):
            try:
                meta_exists = connection.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'knowledge_store_meta'"
                ).fetchone()
                existing_schema_rows = (
                    connection.execute("SELECT schema_version FROM knowledge_store_meta").fetchall()
                    if meta_exists is not None
                    else []
                )
                if existing_schema_rows not in (
                    [],
                    [(self._MIGRATABLE_SCHEMA_VERSION,)],
                    [(self._SCHEMA_VERSION,)],
                ):
                    raise KnowledgeStoreError("knowledge database schema is incompatible")
                identity_exists = connection.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'knowledge_store_identity'"
                ).fetchone()
                if existing_schema_rows == [(self._SCHEMA_VERSION,)] and identity_exists is None:
                    raise KnowledgeStoreError(
                        "knowledge database persistent identity is unavailable"
                    )
                mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
                if mode is None or str(mode[0]).lower() != "wal":
                    raise KnowledgeStoreError("knowledge database could not enable WAL mode")
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS knowledge_store_meta (
                        schema_version INTEGER PRIMARY KEY
                    );
                    CREATE TABLE IF NOT EXISTS knowledge_store_identity (
                        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                        store_instance_id TEXT NOT NULL UNIQUE,
                        commit_generation INTEGER NOT NULL CHECK (commit_generation >= 0)
                    );
                    CREATE TABLE IF NOT EXISTS knowledge_records (
                        version_id TEXT PRIMARY KEY,
                        record_id TEXT NOT NULL,
                        revision_number INTEGER NOT NULL,
                        record_kind TEXT NOT NULL,
                        record_json TEXT NOT NULL,
                        record_etag TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        UNIQUE (record_id, revision_number)
                    );
                    CREATE TABLE IF NOT EXISTS knowledge_heads (
                        record_id TEXT PRIMARY KEY,
                        version_id TEXT NOT NULL UNIQUE,
                        revision_number INTEGER NOT NULL,
                        FOREIGN KEY (version_id) REFERENCES knowledge_records(version_id)
                    );
                    CREATE TABLE IF NOT EXISTS knowledge_audit_events (
                        sequence_number INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id TEXT NOT NULL UNIQUE,
                        event_json TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS knowledge_idempotency (
                        idempotency_key TEXT PRIMARY KEY,
                        operation_sha256 TEXT NOT NULL,
                        version_ids_json TEXT NOT NULL,
                        audit_event_ids_json TEXT NOT NULL
                    );
                    CREATE TRIGGER IF NOT EXISTS knowledge_records_no_update
                    BEFORE UPDATE ON knowledge_records
                    BEGIN
                        SELECT RAISE(ABORT, 'knowledge records are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS knowledge_records_no_delete
                    BEFORE DELETE ON knowledge_records
                    BEGIN
                        SELECT RAISE(ABORT, 'knowledge records are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS knowledge_audit_no_update
                    BEFORE UPDATE ON knowledge_audit_events
                    BEGIN
                        SELECT RAISE(ABORT, 'knowledge audit events are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS knowledge_audit_no_delete
                    BEFORE DELETE ON knowledge_audit_events
                    BEGIN
                        SELECT RAISE(ABORT, 'knowledge audit events are immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS knowledge_identity_no_update
                    BEFORE UPDATE ON knowledge_store_identity
                    WHEN NEW.singleton != OLD.singleton
                         OR NEW.store_instance_id != OLD.store_instance_id
                    BEGIN
                        SELECT RAISE(ABORT, 'knowledge store identity is immutable');
                    END;
                    CREATE TRIGGER IF NOT EXISTS knowledge_identity_no_delete
                    BEFORE DELETE ON knowledge_store_identity
                    BEGIN
                        SELECT RAISE(ABORT, 'knowledge store identity is immutable');
                    END;
                    """
                )
                connection.execute("BEGIN IMMEDIATE")
                if not existing_schema_rows:
                    connection.execute(
                        "INSERT INTO knowledge_store_meta (schema_version) VALUES (?)",
                        (self._SCHEMA_VERSION,),
                    )
                elif existing_schema_rows == [(self._MIGRATABLE_SCHEMA_VERSION,)]:
                    connection.execute(
                        "UPDATE knowledge_store_meta SET schema_version = ?",
                        (self._SCHEMA_VERSION,),
                    )
                identity_rows = connection.execute(
                    "SELECT store_instance_id, commit_generation "
                    "FROM knowledge_store_identity WHERE singleton = 1"
                ).fetchall()
                if not identity_rows:
                    store_instance_id = uuid4().hex
                    commit_generation = 0
                    connection.execute(
                        "INSERT INTO knowledge_store_identity "
                        "(singleton, store_instance_id, commit_generation) VALUES (1, ?, ?)",
                        (store_instance_id, commit_generation),
                    )
                elif (
                    len(identity_rows) == 1
                    and _STORE_INSTANCE_ID.fullmatch(str(identity_rows[0][0]))
                    and isinstance(identity_rows[0][1], int)
                    and identity_rows[0][1] >= 0
                ):
                    store_instance_id = str(identity_rows[0][0])
                    commit_generation = int(identity_rows[0][1])
                else:
                    raise KnowledgeStoreError("knowledge database persistent identity is invalid")
                self._store_instance_id = store_instance_id
                self._max_seen_generation = commit_generation
                connection.execute("COMMIT")
            except BaseException:
                _rollback(connection)
                raise

    @staticmethod
    def _load_current(
        connection: sqlite3.Connection,
        record_id: str,
    ) -> KnowledgeRecord | None:
        row = connection.execute(
            """
            SELECT records.record_json, records.record_etag
            FROM knowledge_heads AS heads
            JOIN knowledge_records AS records ON records.version_id = heads.version_id
            WHERE heads.record_id = ?
            """,
            (record_id,),
        ).fetchone()
        return None if row is None else _verified_record(row)

    @staticmethod
    def _validate_chain_against_head(
        previous: KnowledgeRecord | None,
        chain: tuple[KnowledgeRecord, ...],
    ) -> None:
        if previous is None:
            if chain[0].revision_number != 1 or chain[0].revision_of is not None:
                raise KnowledgeConflictError("new knowledge identities must start at revision one")
        else:
            validate_revision_transition(previous, chain[0])
        for prior, current in pairwise(chain):
            validate_revision_transition(prior, current)

    def _validate_graph_after_write(
        self,
        connection: sqlite3.Connection,
        chains: Mapping[str, tuple[KnowledgeRecord, ...]],
    ) -> None:
        rows = connection.execute(
            """
            SELECT records.record_json, records.record_etag
            FROM knowledge_heads AS heads
            JOIN knowledge_records AS records ON records.version_id = heads.version_id
            """
        ).fetchall()
        if len(rows) + len(chains) > self._limits.max_read_records:
            raise KnowledgeStoreLimitError("knowledge graph validation exceeds its read bound")
        current = {record.record_id: record for record in (_verified_record(row) for row in rows)}
        for record_id, chain in chains.items():
            current[record_id] = chain[-1]
        current_records = tuple(current.values())
        validate_hierarchy_acyclic(current_records)
        validate_knowledge_links(current_records)

    @staticmethod
    def _insert_audit(
        connection: sqlite3.Connection,
        event: KnowledgeAuditEvent,
    ) -> None:
        connection.execute(
            "INSERT INTO knowledge_audit_events (event_id, event_json) VALUES (?, ?)",
            (event.event_id, event.model_dump_json()),
        )

    def _load_idempotent_result(
        self,
        connection: sqlite3.Connection,
        idempotency_key: str,
        operation_sha256: str,
    ) -> KnowledgeWriteResult | None:
        row = connection.execute(
            """
            SELECT operation_sha256, version_ids_json, audit_event_ids_json
            FROM knowledge_idempotency WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        if not hmac_compare(str(row[0]), operation_sha256):
            raise KnowledgeConflictError("idempotency key was already used for another operation")
        version_ids = json.loads(str(row[1]))
        event_ids = json.loads(str(row[2]))
        if not isinstance(version_ids, list) or not isinstance(event_ids, list):
            raise KnowledgeStoreError("stored idempotency result is invalid")
        records: list[KnowledgeRecord] = []
        for version_id in version_ids:
            stored = connection.execute(
                "SELECT record_json, record_etag FROM knowledge_records WHERE version_id = ?",
                (version_id,),
            ).fetchone()
            if stored is None:
                raise KnowledgeStoreError("stored idempotency record is missing")
            records.append(_verified_record(stored))
        return KnowledgeWriteResult(
            records=tuple(records),
            audit_event_ids=tuple(str(item) for item in event_ids),
            created=False,
        )

    def _materialize_blob(self, asset: ValidatedAsset) -> tuple[Path, bool]:
        if not isinstance(asset, ValidatedAsset):
            raise TypeError("asset must be a ValidatedAsset")
        digest = hashlib.sha256(asset.data).hexdigest()
        if digest != asset.sha256:
            raise KnowledgeStoreError("validated asset content changed before persistence")
        shard = digest[:_BLOB_SHARD_HEX_CHARS]
        directory = self._ensure_blob_shard(shard)
        destination = directory / digest
        if self._verified_blob_exists(
            destination,
            shard=shard,
            directory=directory,
            expected_bytes=len(asset.data),
            expected_sha256=digest,
        ):
            return destination, False
        temporary = directory / f".{digest}.{uuid4().hex}.tmp"
        descriptor: int | None = None
        temporary_identity: os.stat_result | None = None
        try:
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0)
            )
            descriptor = os.open(temporary, flags, 0o600)
            temporary_identity = os.fstat(descriptor)
            if not stat.S_ISREG(temporary_identity.st_mode):
                self._poison_blob_identity(
                    "knowledge blob temporary artifact is not a regular file"
                )
            self._validate_blob_temporary_path(
                temporary,
                temporary_identity,
                shard=shard,
                directory=directory,
            )
            remaining = memoryview(asset.data)
            while remaining:
                written = os.write(descriptor, remaining)
                if written <= 0:
                    raise KnowledgeStoreError("knowledge blob temporary write was incomplete")
                remaining = remaining[written:]
            os.fsync(descriptor)
            finished = os.fstat(descriptor)
            if not os.path.samestat(temporary_identity, finished) or finished.st_size != len(
                asset.data
            ):
                self._poison_blob_identity("knowledge blob temporary artifact changed during write")
            os.close(descriptor)
            descriptor = None
            self._validate_blob_temporary_path(
                temporary,
                temporary_identity,
                shard=shard,
                directory=directory,
            )
            try:
                os.link(temporary, destination, follow_symlinks=False)
            except FileExistsError as error:
                if not self._verified_blob_exists(
                    destination,
                    shard=shard,
                    directory=directory,
                    expected_bytes=len(asset.data),
                    expected_sha256=digest,
                ):
                    raise KnowledgeStoreError(
                        "knowledge blob hash path contains different content"
                    ) from error
                return destination, False
            self._validate_blob_temporary_path(
                temporary,
                temporary_identity,
                shard=shard,
                directory=directory,
            )
            if not self._verified_blob_exists(
                destination,
                shard=shard,
                directory=directory,
                expected_bytes=len(asset.data),
                expected_sha256=digest,
            ):
                raise KnowledgeStoreError("knowledge blob publication is incomplete")
        finally:
            if descriptor is not None:
                os.close(descriptor)
            self._cleanup_blob_temporary(
                temporary,
                temporary_identity,
                shard=shard,
                directory=directory,
            )
        return destination, True

    def _verified_blob_exists(
        self,
        path: Path,
        *,
        shard: str,
        directory: Path,
        expected_bytes: int,
        expected_sha256: str,
    ) -> bool:
        self._validate_blob_shard_identity(shard, directory)
        try:
            read_bounded_project_file(
                path,
                max_bytes=expected_bytes,
                expected_bytes=expected_bytes,
                expected_sha256=expected_sha256,
                project_root=self._project_root,
            )
        except FileNotFoundError:
            self._validate_blob_shard_identity(shard, directory)
            return False
        except (OSError, ValueError):
            self._poison_blob_identity(
                "knowledge blob hash path contains unsafe or different content"
            )
        self._validate_blob_shard_identity(shard, directory)
        return True

    def _validate_blob_temporary_path(
        self,
        path: Path,
        expected: os.stat_result,
        *,
        shard: str,
        directory: Path,
    ) -> None:
        self._validate_blob_shard_identity(shard, directory)
        try:
            safe_path = require_safe_project_artifact_path(
                path,
                project_root=self._project_root,
                must_exist=True,
            )
            current = safe_path.lstat()
        except (OSError, ValueError):
            self._poison_blob_identity("knowledge blob temporary artifact path or identity changed")
        if not os.path.samestat(expected, current):
            self._poison_blob_identity("knowledge blob temporary artifact path or identity changed")
        self._validate_blob_shard_identity(shard, directory)

    def _cleanup_blob_temporary(
        self,
        path: Path,
        expected: os.stat_result | None,
        *,
        shard: str,
        directory: Path,
    ) -> None:
        if expected is None:
            return
        self._validate_blob_temporary_path(
            path,
            expected,
            shard=shard,
            directory=directory,
        )
        try:
            path.unlink()
        except FileNotFoundError:
            self._poison_blob_identity("knowledge blob temporary artifact changed before cleanup")
        self._validate_blob_shard_identity(shard, directory)


def _group_chains(
    records: tuple[KnowledgeRecord, ...],
) -> Mapping[str, tuple[KnowledgeRecord, ...]]:
    by_record: dict[str, list[KnowledgeRecord]] = {}
    version_ids: set[str] = set()
    for record in records:
        if record.version_id in version_ids:
            raise KnowledgeConflictError("knowledge transaction repeats a version identity")
        version_ids.add(record.version_id)
        by_record.setdefault(record.record_id, []).append(record)
    return MappingProxyType(
        {
            record_id: tuple(sorted(chain, key=lambda item: item.revision_number))
            for record_id, chain in by_record.items()
        }
    )


def _operation_sha256(
    records: tuple[KnowledgeRecord, ...],
    expected_heads: Mapping[str, str | None],
    actor_id: str,
    import_event: bool,
) -> str:
    content = {
        "actor_id": actor_id,
        "expected_heads": dict(sorted(expected_heads.items())),
        "import_event": import_event,
        "records": [record.model_dump(mode="python") for record in records],
    }
    return hashlib.sha256(canonical_json_bytes(content)).hexdigest()


def _audit_event(
    *,
    actor_id: str,
    action: AuditAction,
    record: KnowledgeRecord,
    idempotency_sha256: str,
    occurred_at: datetime,
) -> KnowledgeAuditEvent:
    return KnowledgeAuditEvent(
        event_id=f"audit-{uuid4().hex}",
        occurred_at=occurred_at,
        actor_id=actor_id,
        action=action,
        record_id=record.record_id,
        version_id=record.version_id,
        idempotency_key_sha256=idempotency_sha256,
        record_etag=record.etag,
    )


def _validate_operation_id(value: str, label: str) -> None:
    if not isinstance(value, str) or _SAFE_OPERATION_ID.fullmatch(value) is None:
        raise ValueError(f"{label} must be a bounded registry-style identifier")


def _validate_read_limit(value: int, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise KnowledgeStoreLimitError("knowledge read limit is outside its configured bound")
    return value


def _verified_record(row: Sequence[object]) -> KnowledgeRecord:
    record = KnowledgeRecord.model_validate_json(str(row[0]))
    if len(row) < 2 or not hmac_compare(record.etag, str(row[1])):
        raise KnowledgeStoreError("stored knowledge record integrity check failed")
    return record


def _rollback(connection: sqlite3.Connection) -> None:
    if connection.in_transaction:
        connection.execute("ROLLBACK")


def hmac_compare(left: str, right: str) -> bool:
    """Compare fixed-shape operation digests without exposing early mismatch position."""

    import hmac

    return hmac.compare_digest(left, right)


__all__ = [
    "KnowledgeConflictError",
    "KnowledgeSnapshot",
    "KnowledgeStore",
    "KnowledgeStoreError",
    "KnowledgeStoreLimitError",
    "KnowledgeStoreLimits",
    "KnowledgeWriteResult",
]
