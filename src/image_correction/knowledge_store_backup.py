"""Verified backup of the knowledge store and the before/after check of a label change.

``backup_store`` copies the SQLite database with the online backup API of the store's own
driver (a plain file copy would miss WAL pages and fail on Windows locks), copies the blob tree
and records digests, counts and an integrity check in ``manifest.json``. ``verify_label_change``
compares the live store with such a backup and proves that, for ``expect="changed"``, exactly the
approved concepts moved by one ACTIVE revision that changed only their labels, and that, for
``expect="unchanged"`` (after a rollback), nothing differs. Restoring is deliberately manual:
stop every process that opens the store, replace the database file, delete its ``-wal`` and
``-shm`` files and run ``verify_label_change(..., expect="unchanged")`` (a restore under a
running service would trip the store's rollback detection by design).
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.knowledge_concept_labels import (
    ConceptLabelEntry,
    ConceptLabelError,
    LabelInputs,
)
from image_correction.knowledge_contracts import (
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ReviewState,
)
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.safe_artifact_io import ProjectArtifactSizeError, read_bounded_project_file
from image_correction.sqlite_driver import SqliteConnection, SqliteDriver, SqlitePolicy

# Artifact-bound: names inside a backup directory and the manifest schema.
BACKUP_SCHEMA = "knowledge-store-backup-v1"
DATABASE_NAME = "knowledge.sqlite3"
BLOB_DIRECTORY = "blobs"
MANIFEST_NAME = "manifest.json"
# Safety-bound: the manifest holds counts, digests and the blob report of one backup (a few KiB);
# a larger file is not one this module wrote and is refused before parsing.
_MANIFEST_MAX_BYTES = 4 * 1024 * 1024
_SHA_CHUNK_BYTES = 1 << 20


class StoreBackupError(ConceptLabelError):
    """A backup cannot be made or does not verify."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_SHA_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _counts(connection: SqliteConnection) -> dict[str, Any]:
    def one(sql: str) -> int:
        row = connection.execute(sql).fetchone()
        return int(row[0]) if row is not None else 0

    by_kind = {
        str(kind): int(count)
        for kind, count in connection.execute(
            "SELECT record_kind, COUNT(*) FROM knowledge_heads h "
            "JOIN knowledge_records r ON r.version_id = h.version_id GROUP BY record_kind"
        ).fetchall()
    }
    return {
        "records": one("SELECT COUNT(*) FROM knowledge_records"),
        "heads": one("SELECT COUNT(*) FROM knowledge_heads"),
        "audit_events": one("SELECT COUNT(*) FROM knowledge_audit_events"),
        "heads_by_kind": dict(sorted(by_kind.items())),
    }


def _head_digest(connection: SqliteConnection) -> str:
    digest = hashlib.sha256()
    for record_id, version_id, revision in connection.execute(
        "SELECT record_id, version_id, revision_number FROM knowledge_heads ORDER BY record_id"
    ).fetchall():
        digest.update(f"{record_id}\0{version_id}\0{revision}\n".encode())
    return digest.hexdigest()


def _open_copy(driver: SqliteDriver, path: Path) -> SqliteConnection:
    """A read-only, immutable view of a finished backup file (no WAL or lock files)."""

    return driver.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)


def _blob_report(root: Path) -> dict[str, Any]:
    """Count, size and digest-name check of a blob tree (blobs are named by their SHA-256)."""

    count = size = bad = 0
    for path in sorted(root.rglob("*")):
        if path.is_file():
            count += 1
            size += path.stat().st_size
            if _sha256_file(path) != path.name:
                bad += 1
    return {"files": count, "bytes": size, "name_digest_mismatches": bad}


def backup_store(
    policy: SqlitePolicy,
    *,
    project_root: str | Path,
    database: str | Path,
    blob_root: str | Path,
    destination: str | Path,
) -> dict[str, Any]:
    """Copy the database and blob tree to a new project-local directory and verify the copy."""

    root = resolve_project_root(project_root)
    try:
        source_db = resolve_project_path(
            root, database, approved_directories=None, require_exists=True
        )
        source_blobs = resolve_project_path(
            root, blob_root, approved_directories=None, require_exists=True
        )
        target = resolve_project_path(root, destination, approved_directories=None)
    except ProjectPathError as error:
        raise StoreBackupError("backup_path", f"a backup path is unusable: {error}") from None
    if target.exists():
        raise StoreBackupError("backup_exists", "the backup directory already exists")
    target.mkdir(parents=True)
    # Only a verified backup stays: a failed or unverified one is removed, so the same --dest
    # can be used again, and an uncleaned remainder is named in the error.
    try:
        return _fill_backup(policy, source_db, source_blobs, target)
    except BaseException as error:
        if _discard(target) or not isinstance(error, Exception):
            raise
        raise StoreBackupError(
            "backup_not_cleaned",
            f"the backup failed ({type(error).__name__}) and {target.name} could not be removed; "
            "delete it before retrying",
        ) from error


def _discard(target: Path) -> bool:
    """Remove the directory this call created; True when it is gone."""

    shutil.rmtree(target, ignore_errors=True)
    return not target.exists()


def _fill_backup(
    policy: SqlitePolicy, source_db: Path, source_blobs: Path, target: Path
) -> dict[str, Any]:
    copy_db = target / DATABASE_NAME
    driver = SqliteDriver(policy)
    try:
        source = driver.connect(str(source_db))
        try:
            sink = driver.connect(str(copy_db))
            try:
                source.backup(sink)
                # A finished backup is one self-contained file: no WAL journal to lose or restore.
                sink.execute("PRAGMA journal_mode=DELETE")
            finally:
                sink.close()
            # Read after the copy: a writer that committed in between shows up as a difference.
            source_counts = _counts(source)
            source_heads = _head_digest(source)
        finally:
            source.close()
        shutil.copytree(source_blobs, target / BLOB_DIRECTORY)
        view = _open_copy(driver, copy_db)
        try:
            integrity = [str(row[0]) for row in view.execute("PRAGMA integrity_check").fetchall()]
            copy_counts = _counts(view)
            copy_heads = _head_digest(view)
        finally:
            view.close()
    except driver.Error as error:
        raise StoreBackupError("backup_failed", f"the database cannot be copied: {error}") from None
    blobs = _blob_report(target / BLOB_DIRECTORY)
    problems = []
    if integrity != ["ok"]:
        problems.append("integrity_check failed")
    if copy_counts != source_counts or copy_heads != source_heads:
        problems.append("the copy differs from the source (was a writer active?)")
    if blobs["name_digest_mismatches"]:
        problems.append("a copied blob does not match its digest name")
    if problems:
        raise StoreBackupError("backup_unverified", "; ".join(problems))
    manifest: dict[str, Any] = {
        "schema": BACKUP_SCHEMA,
        "created_at": datetime.now(UTC).isoformat(),
        "database_file": DATABASE_NAME,
        "database_sha256": _sha256_file(copy_db),
        "database_bytes": copy_db.stat().st_size,
        "sqlite": driver.identity.as_dict(),
        "integrity_check": integrity,
        "counts": copy_counts,
        "head_digest": copy_heads,
        "blobs": blobs,
        "verified": True,
        "problems": [],
    }
    (target / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


# ----------------------------------------------------------------------- change verification


@dataclass(frozen=True, slots=True)
class _Head:
    version_id: str
    revision_number: int
    record_json: str


def _read_heads(connection: SqliteConnection) -> dict[str, _Head]:
    rows = connection.execute(
        "SELECT h.record_id, h.version_id, h.revision_number, r.record_json "
        "FROM knowledge_heads h JOIN knowledge_records r ON r.version_id = h.version_id"
    ).fetchall()
    return {str(row[0]): _Head(str(row[1]), int(row[2]), str(row[3])) for row in rows}


def _without_labels(record: Mapping[str, Any]) -> dict[str, Any]:
    """The payload of a concept record minus the fields a label change may touch."""

    payload = copy.deepcopy(record["payload"])
    concept = payload["concept"]
    for key in ("version_id", "preferred_label", "labels"):
        concept.pop(key, None)
    return payload  # type: ignore[no-any-return]


def verify_label_change(
    policy: SqlitePolicy,
    *,
    project_root: str | Path,
    backup: str | Path,
    live_database: str | Path,
    expect: str,
    inputs: LabelInputs | None,
) -> dict[str, Any]:
    """Compare the live store with a backup; ``problems`` is empty exactly when it verifies."""

    if expect not in {"changed", "unchanged"}:
        raise StoreBackupError("expect_invalid", "expect must be changed or unchanged")
    if expect == "changed" and inputs is None:
        raise StoreBackupError("inputs_missing", "expect=changed needs the label table")
    root = resolve_project_root(project_root)
    try:
        folder = resolve_project_path(root, backup, approved_directories=None, require_exists=True)
        live = resolve_project_path(
            root, live_database, approved_directories=None, require_exists=True
        )
        manifest = loads_bounded(
            read_bounded_project_file(
                folder / MANIFEST_NAME, max_bytes=_MANIFEST_MAX_BYTES, project_root=root
            ),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (ProjectPathError, ProjectArtifactSizeError, OSError, ValueError) as error:
        raise StoreBackupError("backup_unreadable", f"the backup cannot be read: {error}") from None
    # The file name is fixed here, never read from the manifest: a tampered manifest cannot
    # point the comparison at another file.
    copy_db = folder / DATABASE_NAME
    problems: list[str] = []
    if not isinstance(manifest, dict) or manifest.get("schema") != BACKUP_SCHEMA:
        problems.append("the backup manifest is not a knowledge-store backup")
    elif manifest.get("verified") is not True:
        problems.append("the backup manifest says the backup was not verified")
    if not copy_db.is_file() or _sha256_file(copy_db) != (
        manifest.get("database_sha256") if isinstance(manifest, dict) else None
    ):
        problems.append("the backup database is missing or no longer matches its manifest digest")
    summary: dict[str, Any] = {"expect": expect, "backup": folder.relative_to(root).as_posix()}
    if problems:
        return {**summary, "status": "mismatch", "problems": problems}
    driver = SqliteDriver(policy)
    try:
        old_view = _open_copy(driver, copy_db)
        try:
            old_heads, old_counts = _read_heads(old_view), _counts(old_view)
        finally:
            old_view.close()
        live_connection = driver.connect(str(live))
        try:
            new_heads, new_counts = _read_heads(live_connection), _counts(live_connection)
        finally:
            live_connection.close()
    except driver.Error as error:
        raise StoreBackupError("store_unreadable", f"a database cannot be read: {error}") from None
    moved = sorted(
        record_id
        for record_id in old_heads.keys() | new_heads.keys()
        if old_heads.get(record_id) != new_heads.get(record_id)
    )
    if expect == "unchanged":
        if moved:
            problems.append(f"{len(moved)} record(s) differ from the backup")
        if new_counts != old_counts:
            problems.append("record, head or audit counts differ from the backup")
    else:
        if inputs is None:
            raise StoreBackupError("inputs_missing", "expect=changed needs the label table")
        problems.extend(_check_changed(inputs, old_heads, new_heads, moved, old_counts, new_counts))
    return {
        "status": "verified" if not problems else "mismatch",
        "expect": expect,
        "backup": folder.relative_to(root).as_posix(),
        "records_moved": moved,
        "counts_before": old_counts,
        "counts_after": new_counts,
        "problems": problems,
    }


def _check_changed(
    inputs: LabelInputs,
    old: Mapping[str, _Head],
    new: Mapping[str, _Head],
    moved: Sequence[str],
    old_counts: Mapping[str, Any],
    new_counts: Mapping[str, Any],
) -> list[str]:
    problems: list[str] = []
    expected = {entry.concept_id: entry for entry in inputs.entries}
    if set(moved) != set(expected):
        problems.append(
            f"moved records differ from the approved concepts: moved {len(moved)}, "
            f"approved {len(expected)}, unexpected {sorted(set(moved) - set(expected))}, "
            f"missing {sorted(set(expected) - set(moved))}"
        )
    for record_id in sorted(set(moved) & set(expected)):
        problems.extend(_check_one(expected[record_id], old[record_id], new[record_id], inputs))
    count = len(expected)
    if new_counts["records"] != old_counts["records"] + count:
        problems.append("the record count did not grow by one revision per concept")
    if new_counts["heads"] != old_counts["heads"]:
        problems.append("the head count changed")
    if new_counts["audit_events"] != old_counts["audit_events"] + count:
        problems.append("the audit event count did not grow by one per concept")
    if new_counts["heads_by_kind"] != old_counts["heads_by_kind"]:
        problems.append("the heads per kind changed")
    return problems


def _check_one(
    entry: ConceptLabelEntry, before: _Head, after: _Head, inputs: LabelInputs
) -> list[str]:
    name = entry.concept_id
    if after.revision_number != before.revision_number + 1:
        return [f"{name}: revision is not previous + 1"]
    try:
        old_json = loads_bounded(before.record_json, max_depth=MAX_STORED_JSON_DEPTH)
        new_json = loads_bounded(after.record_json, max_depth=MAX_STORED_JSON_DEPTH)
        record = validate_json_bounded(
            KnowledgeRecord, after.record_json, max_depth=MAX_STORED_JSON_DEPTH
        )
    except (JsonDepthError, JsonEncodingError):
        return [f"{name}: a stored record is nested too deeply or not valid JSON text"]
    problems: list[str] = []
    if new_json["revision_of"] != before.version_id:
        problems.append(f"{name}: revision_of does not name the previous version")
    if record.lifecycle_state is not KnowledgeLifecycleState.ACTIVE:
        problems.append(f"{name}: not ACTIVE")
    if record.review.state is not ReviewState.APPROVED or not record.review.reviewed_by:
        problems.append(f"{name}: not approved by a named reviewer")
    reason = record.review.reason or ""
    if inputs.table_sha256 not in reason or inputs.approval_sha256 not in reason:
        problems.append(f"{name}: the review reason does not bind the table and approval digests")
    if not isinstance(record.payload, ConceptPayload):
        return [*problems, f"{name}: not a concept"]
    concept = record.payload.concept
    if (
        concept.version_id != entry.version_id
        or concept.preferred_label != entry.preferred_label
        or dict(concept.labels) != entry.labels
    ):
        problems.append(f"{name}: labels differ from the approved table")
    if _without_labels(old_json) != _without_labels(new_json):
        problems.append(f"{name}: something besides version, label and aliases changed")
    for field in ("domain", "record_id"):
        if old_json[field] != new_json[field]:
            problems.append(f"{name}: {field} changed")
    return problems


__all__ = [
    "BACKUP_SCHEMA",
    "BLOB_DIRECTORY",
    "DATABASE_NAME",
    "MANIFEST_NAME",
    "StoreBackupError",
    "backup_store",
    "verify_label_change",
]
