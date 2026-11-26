"""Immutable FTS5 and exact-cosine retrieval snapshots for reference bindings."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import stat
import threading
import time
import unicodedata
import uuid
from collections.abc import Mapping, Set
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.knowledge_text_projection import (
    LEXICAL_FORM_COLUMNS,
    LexicalColumn,
    LexicalForm,
    TextProjection,
    fold_lexical_text,
    validate_lexical_column_weights,
)
from image_correction.method_registry import DenseBackend, FusionAlgorithm, LexicalBackend
from image_correction.openai_transport_safety import validate_openai_model_identifier
from image_correction.references import (
    ApplicabilityGate,
    GateName,
    GateState,
    ReferenceBinding,
    ReferenceBindingCandidate,
    RightsPolicy,
    evaluate_reference_binding,
)
from image_correction.requirement_ledger import LedgerRequirement
from image_correction.rights_classes import (
    RightsClassUse,
    RightsClassUses,
    canonical_rights_class_uses,
    parse_rights_class_uses,
)
from image_correction.sqlite_driver import (
    SqliteConnection,
    SqliteDriver,
    SqliteIdentity,
    SqlitePolicy,
)
from image_correction.wait_limits import SQLITE_COUNT_LIMIT_MAX, bounded_wait

# Artifact-bound: the one implementation of each method axis in this build (SQLite FTS5 bm25,
# exact cosine, the v1 weighted sum). A profile may name any key registered in ``method_registry``;
# the retriever refuses a registered key that has no code here, so no profile value is ignored.
IMPLEMENTED_LEXICAL_BACKEND = "sqlite_fts5"
IMPLEMENTED_DENSE_BACKEND = "exact_cosine"
IMPLEMENTED_FUSION_ALGORITHM = "weighted_sum_v1"

_SQLITE_PROGRESS_OPCODES = 1_000
_SNAPSHOT_VERIFY_CHUNK_BYTES = 1_048_576

# Protocol-bound FTS5 table per lexical form (see ``knowledge_text_projection.LexicalForm``).
_LEXICAL_FORM_DDL: Mapping[str, str] = MappingProxyType(
    {
        "unicode61_v1": (
            "CREATE VIRTUAL TABLE search_index USING fts5("
            "record_id UNINDEXED, searchable_text, tokenize='unicode61')"
        ),
        "exact_folded_unicode_v2": (
            "CREATE VIRTUAL TABLE search_index USING fts5("
            "record_id UNINDEXED, searchable_text, searchable_folded, "
            "tokenize='unicode61 remove_diacritics 0')"
        ),
    }
)
_LEXICAL_COLUMN_NAMES: Mapping[LexicalColumn, str] = MappingProxyType(
    {"exact": "searchable_text", "folded": "searchable_folded"}
)


def rights_class_uses_sha256(uses: RightsClassUses) -> str:
    """Digest of the canonical rights-class map a snapshot was projected under."""

    encoded = json.dumps(
        canonical_rights_class_uses(uses), sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class HybridRetrievalError(RuntimeError):
    """A bounded snapshot creation or query failure."""


class HybridRetrievalTimeoutError(HybridRetrievalError):
    """Retrieval exhausted its configured absolute deadline."""


class HybridRetrievalSettings(BaseModel):
    """Injected exact-retrieval and snapshot limits."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    sqlite_policy: SqlitePolicy
    project_root: Path
    snapshot_path: Path
    embedding_model: str
    embedding_revision: str
    dimensions: StrictInt = Field(ge=1)
    lexical_backend: LexicalBackend
    text_projection: TextProjection
    lexical_form: LexicalForm
    # bm25 weight per lexical column; the keys are exactly the form's columns.
    lexical_column_weights: dict[LexicalColumn, StrictFloat]
    # Uses each rights class permits (``rights_classes``); a snapshot is projected under it.
    rights_class_uses: dict[str, frozenset[RightsClassUse]]
    dense_backend: DenseBackend
    fusion_algorithm: FusionAlgorithm
    # Relative weights: the fusion divides by their sum (``validate_settings`` requires it
    # finite and positive), so no value above one is out of domain (decision 315).
    lexical_weight: StrictFloat = Field(ge=0.0)
    dense_weight: StrictFloat = Field(ge=0.0)
    candidate_limit: StrictInt = Field(ge=1, le=SQLITE_COUNT_LIMIT_MAX)
    per_requirement_limit: StrictInt = Field(ge=1)
    max_query_characters: StrictInt = Field(ge=1)
    sqlite_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)

    @field_validator("embedding_model")
    @classmethod
    def validate_embedding_model(cls, value: str) -> str:
        return validate_openai_model_identifier(value)

    @field_validator("embedding_revision")
    @classmethod
    def validate_embedding_revision(cls, value: str) -> str:
        return _validate_revision(value)

    @field_validator("rights_class_uses", mode="before")
    @classmethod
    def validate_rights_class_uses(cls, value: object) -> dict[str, frozenset[RightsClassUse]]:
        return dict(parse_rights_class_uses(value))

    @model_validator(mode="after")
    def validate_settings(self) -> HybridRetrievalSettings:
        validate_lexical_column_weights(self.lexical_form, self.lexical_column_weights)
        root = self.project_root.resolve()
        if not root.is_dir():
            raise ValueError("project_root must identify an existing directory")
        if not self.snapshot_path.resolve().is_relative_to(root):
            raise ValueError("snapshot_path must remain inside project_root")
        if not math.isfinite(self.lexical_weight + self.dense_weight):
            raise ValueError("fusion weights must be finite")
        if self.lexical_weight + self.dense_weight <= 0.0:
            raise ValueError("at least one fusion weight must be positive")
        if self.per_requirement_limit > self.candidate_limit:
            raise ValueError("per_requirement_limit cannot exceed candidate_limit")
        if not math.isfinite(self.sqlite_timeout_seconds):
            raise ValueError("sqlite_timeout_seconds must be finite")
        return self


class RetrievalRecord(BaseModel):
    """One immutable dense/lexical record and its authoritative gate inputs."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    record_id: str = Field(min_length=1, max_length=256)
    # Dense and lexical text; its form is the snapshot's ``text_projection``.
    # No source width on the two documents or the vectors: the embedding profile bounds the
    # text (``knowledge_production`` checks it before a snapshot is built), ``dimensions``
    # fixes the vector length (``validate_snapshot``), and old snapshots read unchanged.
    searchable_text: str = Field(min_length=1)
    # Canonical JSON of the joined authoritative records this document was indexed with
    # (asset, rights, transfer, assertions). It is never embedded or searched; bundle
    # freezing reads it, and ``records_sha256`` binds it to the snapshot.
    evidence_document: str = Field(min_length=1)
    vector: tuple[StrictFloat, ...] = Field(min_length=1)
    candidate: ReferenceBindingCandidate
    rights_policy: RightsPolicy
    # The embedding of the asset's own pixels (decision 558), present only when the image
    # channel built it. Absent and outside the record digest when None, so a text-only
    # snapshot keeps its record and snapshot digests.
    image_vector: tuple[StrictFloat, ...] | None = Field(
        default=None,
        min_length=1,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def validate_record(self) -> RetrievalRecord:
        if self.candidate.rights_policy_id != self.rights_policy.policy_id:
            raise ValueError("record rights policy does not match its binding candidate")
        if any(not math.isfinite(item) for item in self.vector):
            raise ValueError("record vector values must be finite")
        if math.sqrt(sum(item * item for item in self.vector)) == 0.0:
            raise ValueError("record vector must have non-zero magnitude")
        if self.image_vector is not None:
            if len(self.image_vector) != len(self.vector):
                raise ValueError("record image vector must share the text vector dimension")
            if any(not math.isfinite(item) for item in self.image_vector):
                raise ValueError("record image vector values must be finite")
            if math.sqrt(sum(item * item for item in self.image_vector)) == 0.0:
                raise ValueError("record image vector must have non-zero magnitude")
        return self


class RetrievalSnapshotDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    snapshot_id: str = Field(min_length=1, max_length=128)
    database_path: Path
    database_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    records_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    embedding_model: str
    embedding_revision: str
    dimensions: StrictInt
    record_count: StrictInt
    text_projection: TextProjection
    lexical_form: LexicalForm
    rights_class_uses_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    # Digest of what the image vectors were built from (``image_channel_digest``); absent and
    # outside the persisted descriptor for a snapshot without image vectors.
    image_channel_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
        exclude_if=lambda value: value is None,
    )

    @field_validator("embedding_model")
    @classmethod
    def validate_embedding_model(cls, value: str) -> str:
        return validate_openai_model_identifier(value)

    @field_validator("embedding_revision")
    @classmethod
    def validate_embedding_revision(cls, value: str) -> str:
        return _validate_revision(value)


class RetrievalSnapshot(BaseModel):
    """Frozen query state; database bytes prevent later file mutation from changing reads."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        arbitrary_types_allowed=True,
    )

    descriptor: RetrievalSnapshotDescriptor
    records: tuple[RetrievalRecord, ...]
    database_bytes: bytes = Field(repr=False)


class RetrievedReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    record_id: str
    candidate: ReferenceBindingCandidate
    rights_policy: RightsPolicy
    binding: ReferenceBinding
    lexical_score: StrictFloat = Field(ge=0.0, le=1.0)
    dense_score: StrictFloat = Field(ge=0.0, le=1.0)
    fusion_score: StrictFloat = Field(ge=0.0, le=1.0)


class RequirementRetrievalResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    snapshot_id: str
    requirement_id: str
    query_text: str
    candidates: tuple[RetrievedReference, ...]


@dataclass(frozen=True, slots=True)
class ScoredRetrievalRecord:
    """One record's ungated scores for one query on one pinned snapshot.

    ``raw_cosine`` is the clamped cosine in [-1, 1] that absolute thresholds compare
    against; ``dense_score`` is its [0, 1] rescaling used only inside the fusion.
    """

    record: RetrievalRecord
    lexical_score: float
    raw_cosine: float
    dense_score: float
    fusion_score: float
    # Set only by the image channel (``reference_image_channel.apply_image_channel``): the
    # cosine of the query against the record's image vector, its rank among image hits, and
    # whether that hit alone clears the channel's floor. None / False when the channel is off.
    image_cosine: float | None = None
    image_rank: int | None = None
    image_eligible: bool = False


@dataclass(frozen=True, slots=True)
class ScoredQueryResult:
    """Every snapshot record scored for one query, in deterministic rank order."""

    snapshot_id: str
    records: tuple[ScoredRetrievalRecord, ...]


class RequirementCandidateEvaluator(Protocol):
    """Application-owned derivation of gates for one exact requirement and record."""

    def __call__(
        self,
        requirement: LedgerRequirement,
        record: RetrievalRecord,
    ) -> ReferenceBindingCandidate: ...


def build_retrieval_snapshot(
    settings: HybridRetrievalSettings,
    records: tuple[RetrievalRecord, ...],
    *,
    image_channel_sha256: str | None = None,
) -> RetrievalSnapshot:
    """Create and atomically publish a complete bounded SQLite FTS5 snapshot.

    ``image_channel_sha256`` binds the image vectors the records carry; it is required exactly
    when at least one record has an image vector.
    """

    driver = SqliteDriver(settings.sqlite_policy)
    if not records:
        raise HybridRetrievalError("a retrieval snapshot requires at least one record")
    if any(record.image_vector is not None for record in records) != (
        image_channel_sha256 is not None
    ):
        raise HybridRetrievalError("image vectors and their channel digest must come together")
    record_ids = [record.record_id for record in records]
    if len(record_ids) != len(set(record_ids)):
        raise HybridRetrievalError("retrieval record IDs must be unique")
    if any(len(record.vector) != settings.dimensions for record in records):
        raise HybridRetrievalError("retrieval record dimensions do not match settings")

    destination = settings.snapshot_path.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    connection: SqliteConnection | None = None
    try:
        connection = driver.connect(
            temporary, timeout=bounded_wait(settings.sqlite_timeout_seconds)
        )
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE record_manifest ("
            "record_id TEXT PRIMARY KEY NOT NULL, manifest_sha256 TEXT NOT NULL)"
        )
        connection.execute(_LEXICAL_FORM_DDL[settings.lexical_form])
        manifests = tuple((record.record_id, _record_sha256(record)) for record in records)
        records_sha256 = _records_sha256(manifests)
        uses_sha256 = rights_class_uses_sha256(settings.rights_class_uses)
        metadata = {
            "embedding_model": settings.embedding_model,
            "embedding_revision": settings.embedding_revision,
            "dimensions": str(settings.dimensions),
            "record_count": str(len(records)),
            "records_sha256": records_sha256,
            "text_projection": settings.text_projection,
            "lexical_form": settings.lexical_form,
            "rights_class_uses_sha256": uses_sha256,
        }
        if image_channel_sha256 is not None:
            # Only an image snapshot carries the row, so a text-only database is unchanged.
            metadata["image_channel_sha256"] = image_channel_sha256
        connection.executemany(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            tuple(sorted(metadata.items())),
        )
        connection.executemany(
            "INSERT INTO record_manifest(record_id, manifest_sha256) VALUES (?, ?)",
            manifests,
        )
        columns = ", ".join(
            _LEXICAL_COLUMN_NAMES[column] for column in LEXICAL_FORM_COLUMNS[settings.lexical_form]
        )
        rows = tuple(_lexical_row(record, settings.lexical_form) for record in records)
        connection.executemany(
            f"INSERT INTO search_index(record_id, {columns}) "
            f"VALUES ({', '.join('?' for _ in rows[0])})",
            rows,
        )
        connection.commit()
        connection.close()
        connection = None
        database_bytes = temporary.read_bytes()
        database_sha256 = hashlib.sha256(database_bytes).hexdigest()
        os.replace(temporary, destination)
    except Exception as error:
        if connection is not None:
            connection.close()
        with suppress(FileNotFoundError):
            temporary.unlink()
        if isinstance(error, HybridRetrievalError):
            raise
        raise HybridRetrievalError("retrieval snapshot could not be created") from None

    descriptor = RetrievalSnapshotDescriptor(
        snapshot_id=f"snapshot-{database_sha256[:24]}",
        database_path=destination,
        database_sha256=database_sha256,
        records_sha256=records_sha256,
        embedding_model=settings.embedding_model,
        embedding_revision=settings.embedding_revision,
        dimensions=settings.dimensions,
        record_count=len(records),
        text_projection=settings.text_projection,
        lexical_form=settings.lexical_form,
        rights_class_uses_sha256=uses_sha256,
        image_channel_sha256=image_channel_sha256,
    )
    return RetrievalSnapshot(
        descriptor=descriptor,
        records=records,
        database_bytes=database_bytes,
    )


class HybridReferenceRetriever:
    """Atomically swap immutable snapshots and return requirement-level decisions."""

    def __init__(
        self,
        settings: HybridRetrievalSettings,
        candidate_evaluator: RequirementCandidateEvaluator | None = None,
    ) -> None:
        implemented = (
            ("lexical_backend", settings.lexical_backend, IMPLEMENTED_LEXICAL_BACKEND),
            ("dense_backend", settings.dense_backend, IMPLEMENTED_DENSE_BACKEND),
            ("fusion_algorithm", settings.fusion_algorithm, IMPLEMENTED_FUSION_ALGORITHM),
        )
        for field_name, key, implementation in implemented:
            if key != implementation:
                raise HybridRetrievalError(
                    f"{field_name} {key!r} is registered but has no implementation in this build"
                )
        self._sqlite = SqliteDriver(settings.sqlite_policy)
        self._settings = settings
        self._candidate_evaluator = candidate_evaluator
        self._lock = threading.Lock()
        self._snapshot: RetrievalSnapshot | None = None

    @property
    def sqlite_identity(self) -> SqliteIdentity:
        return self._sqlite.identity

    def activate(self, snapshot: RetrievalSnapshot) -> None:
        descriptor = snapshot.descriptor
        if descriptor.embedding_model != self._settings.embedding_model:
            raise HybridRetrievalError("snapshot embedding model does not match settings")
        if descriptor.embedding_revision != self._settings.embedding_revision:
            raise HybridRetrievalError("snapshot embedding revision does not match settings")
        if descriptor.dimensions != self._settings.dimensions:
            raise HybridRetrievalError("snapshot dimensions do not match settings")
        # An index embeds one text form; scoring it under another would mix the two.
        if descriptor.text_projection != self._settings.text_projection:
            raise HybridRetrievalError("snapshot text projection does not match settings")
        # The lexical columns and the rights-class map decide what the snapshot holds.
        if descriptor.lexical_form != self._settings.lexical_form:
            raise HybridRetrievalError("snapshot lexical form does not match settings")
        if descriptor.rights_class_uses_sha256 != rights_class_uses_sha256(
            self._settings.rights_class_uses
        ):
            raise HybridRetrievalError("snapshot rights-class uses do not match settings")
        if descriptor.record_count != len(snapshot.records):
            raise HybridRetrievalError("snapshot record count is inconsistent")
        if any(record.image_vector is not None for record in snapshot.records) != (
            descriptor.image_channel_sha256 is not None
        ):
            raise HybridRetrievalError("snapshot image vectors and their digest are inconsistent")
        manifests = tuple((record.record_id, _record_sha256(record)) for record in snapshot.records)
        if _records_sha256(manifests) != descriptor.records_sha256:
            raise HybridRetrievalError("snapshot record manifest is invalid")
        if hashlib.sha256(snapshot.database_bytes).hexdigest() != descriptor.database_sha256:
            raise HybridRetrievalError("snapshot database digest is invalid")
        with self._lock:
            self._snapshot = snapshot

    def active_snapshot_id(self) -> str | None:
        with self._lock:
            snapshot = self._snapshot
        return None if snapshot is None else snapshot.descriptor.snapshot_id

    def retrieve(
        self,
        requirement: LedgerRequirement,
        query_vector: tuple[float, ...],
    ) -> RequirementRetrievalResult:
        with self._lock:
            snapshot = self._snapshot
        if snapshot is None:
            raise HybridRetrievalError("no retrieval snapshot is active")
        if len(requirement.text) > self._settings.max_query_characters:
            raise HybridRetrievalError("retrieval query exceeds its configured character bound")
        vector = _validated_query_vector(query_vector, self._settings.dimensions)

        lexical_scores = self._lexical_scores(snapshot, requirement.text)
        dense_scores = {
            record.record_id: _normalized_cosine(vector, record.vector)
            for record in snapshot.records
        }
        weights = self._settings.lexical_weight + self._settings.dense_weight
        record_by_id = {record.record_id: record for record in snapshot.records}
        ranked = sorted(
            record_by_id,
            key=lambda record_id: (
                -(
                    self._settings.lexical_weight * lexical_scores.get(record_id, 0.0)
                    + self._settings.dense_weight * dense_scores[record_id]
                )
                / weights,
                record_id,
            ),
        )[: self._settings.candidate_limit]

        retrieved: list[RetrievedReference] = []
        for record_id in ranked[: self._settings.per_requirement_limit]:
            record = record_by_id[record_id]
            lexical = lexical_scores.get(record_id, 0.0)
            dense = dense_scores[record_id]
            fusion = (
                self._settings.lexical_weight * lexical + self._settings.dense_weight * dense
            ) / weights
            if self._candidate_evaluator is None:
                candidate = _fail_closed_candidate(requirement, record)
            else:
                try:
                    candidate = self._candidate_evaluator(requirement, record)
                except Exception:
                    raise HybridRetrievalError(
                        "requirement-specific candidate evaluation failed"
                    ) from None
                _validate_evaluated_candidate(requirement, record, candidate)
            candidate_payload = candidate.model_dump(mode="python")
            candidate_payload["retrieval_scores"] = {
                "lexical": lexical,
                "dense": dense,
                "fusion": fusion,
            }
            candidate = ReferenceBindingCandidate.model_validate(candidate_payload)
            binding = evaluate_reference_binding(candidate, record.rights_policy)
            retrieved.append(
                RetrievedReference(
                    record_id=record_id,
                    candidate=candidate,
                    rights_policy=record.rights_policy,
                    binding=binding,
                    lexical_score=lexical,
                    dense_score=dense,
                    fusion_score=fusion,
                )
            )
        return RequirementRetrievalResult(
            snapshot_id=snapshot.descriptor.snapshot_id,
            requirement_id=requirement.id,
            query_text=requirement.text,
            candidates=tuple(retrieved),
        )

    async def retrieve_async(
        self,
        requirement: LedgerRequirement,
        query_vector: tuple[float, ...],
        *,
        deadline_monotonic: float,
    ) -> RequirementRetrievalResult:
        """Retrieve cooperatively without abandoning SQLite work on cancellation."""

        with self._lock:
            snapshot = self._snapshot
        if snapshot is None:
            raise HybridRetrievalError("no retrieval snapshot is active")
        if len(requirement.text) > self._settings.max_query_characters:
            raise HybridRetrievalError("retrieval query exceeds its configured character bound")
        vector = _validated_query_vector(query_vector, self._settings.dimensions)
        lexical_scores = await self._lexical_scores_async(
            snapshot,
            requirement.text,
            deadline_monotonic,
        )

        dense_scores: dict[str, float] = {}
        for record in snapshot.records:
            if time.monotonic() >= deadline_monotonic:
                raise HybridRetrievalTimeoutError("retrieval reached its configured deadline")
            dense_scores[record.record_id] = _normalized_cosine(vector, record.vector)
            await asyncio.sleep(0)
        weights = self._settings.lexical_weight + self._settings.dense_weight
        record_by_id = {record.record_id: record for record in snapshot.records}
        ranked = sorted(
            record_by_id,
            key=lambda record_id: (
                -(
                    self._settings.lexical_weight * lexical_scores.get(record_id, 0.0)
                    + self._settings.dense_weight * dense_scores[record_id]
                )
                / weights,
                record_id,
            ),
        )[: self._settings.candidate_limit]

        retrieved: list[RetrievedReference] = []
        for record_id in ranked[: self._settings.per_requirement_limit]:
            if time.monotonic() >= deadline_monotonic:
                raise HybridRetrievalTimeoutError("retrieval reached its configured deadline")
            record = record_by_id[record_id]
            lexical = lexical_scores.get(record_id, 0.0)
            dense = dense_scores[record_id]
            fusion = (
                self._settings.lexical_weight * lexical + self._settings.dense_weight * dense
            ) / weights
            if self._candidate_evaluator is None:
                candidate = _fail_closed_candidate(requirement, record)
            else:
                try:
                    candidate = self._candidate_evaluator(requirement, record)
                except Exception:
                    raise HybridRetrievalError(
                        "requirement-specific candidate evaluation failed"
                    ) from None
                _validate_evaluated_candidate(requirement, record, candidate)
            candidate_payload = candidate.model_dump(mode="python")
            candidate_payload["retrieval_scores"] = {
                "lexical": lexical,
                "dense": dense,
                "fusion": fusion,
            }
            candidate = ReferenceBindingCandidate.model_validate(candidate_payload)
            binding = evaluate_reference_binding(candidate, record.rights_policy)
            retrieved.append(
                RetrievedReference(
                    record_id=record_id,
                    candidate=candidate,
                    rights_policy=record.rights_policy,
                    binding=binding,
                    lexical_score=lexical,
                    dense_score=dense,
                    fusion_score=fusion,
                )
            )
            await asyncio.sleep(0)
        return RequirementRetrievalResult(
            snapshot_id=snapshot.descriptor.snapshot_id,
            requirement_id=requirement.id,
            query_text=requirement.text,
            candidates=tuple(retrieved),
        )

    async def score_records_async(
        self,
        query_text: str,
        query_vector: tuple[float, ...],
        *,
        deadline_monotonic: float,
    ) -> ScoredQueryResult:
        """Score every record of the active snapshot without gating or truncation.

        The order is fused score descending, then raw cosine descending, then record
        id ascending, so ties never depend on insertion or dictionary order. Callers
        apply absolute thresholds to ``raw_cosine`` and their own window and limits.
        """

        with self._lock:
            snapshot = self._snapshot
        if snapshot is None:
            raise HybridRetrievalError("no retrieval snapshot is active")
        if len(query_text) > self._settings.max_query_characters:
            raise HybridRetrievalError("retrieval query exceeds its configured character bound")
        vector = _validated_query_vector(query_vector, self._settings.dimensions)
        lexical_scores = await self._lexical_scores_async(
            snapshot,
            query_text,
            deadline_monotonic,
        )
        weights = self._settings.lexical_weight + self._settings.dense_weight
        scored: list[ScoredRetrievalRecord] = []
        for record in snapshot.records:
            if time.monotonic() >= deadline_monotonic:
                raise HybridRetrievalTimeoutError("retrieval reached its configured deadline")
            raw = _raw_cosine(vector, record.vector)
            dense = (raw + 1.0) / 2.0
            lexical = lexical_scores.get(record.record_id, 0.0)
            fusion = (
                self._settings.lexical_weight * lexical + self._settings.dense_weight * dense
            ) / weights
            scored.append(
                ScoredRetrievalRecord(
                    record=record,
                    lexical_score=lexical,
                    raw_cosine=raw,
                    dense_score=dense,
                    fusion_score=fusion,
                )
            )
            await asyncio.sleep(0)
        scored.sort(key=lambda item: (-item.fusion_score, -item.raw_cosine, item.record.record_id))
        return ScoredQueryResult(
            snapshot_id=snapshot.descriptor.snapshot_id,
            records=tuple(scored),
        )

    async def _lexical_scores_async(
        self,
        snapshot: RetrievalSnapshot,
        query_text: str,
        deadline_monotonic: float,
    ) -> dict[str, float]:
        """Run the SQLite lexical query in a thread without abandoning it on cancel."""

        cancellation = threading.Event()
        lexical_worker = asyncio.create_task(
            asyncio.to_thread(
                self._lexical_scores_cancellable,
                snapshot,
                query_text,
                cancellation,
                deadline_monotonic,
            )
        )
        try:
            return await asyncio.shield(lexical_worker)
        except asyncio.CancelledError:
            cancellation.set()
            current = asyncio.current_task()
            while not lexical_worker.done():
                if current is not None:
                    current.uncancel()
                try:
                    await asyncio.shield(lexical_worker)
                except asyncio.CancelledError:
                    cancellation.set()
                    continue
                except Exception:
                    break
            with suppress(asyncio.CancelledError, Exception):
                lexical_worker.result()
            raise

    def _lexical_scores(
        self,
        snapshot: RetrievalSnapshot,
        query_text: str,
    ) -> dict[str, float]:
        return self._lexical_scores_cancellable(
            snapshot,
            query_text,
            threading.Event(),
            math.inf,
        )

    def _lexical_scores_cancellable(
        self,
        snapshot: RetrievalSnapshot,
        query_text: str,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> dict[str, float]:
        form = self._settings.lexical_form
        expression = lexical_match_expression(query_text, form)
        if expression is None:
            return {}
        weights = ", ".join(
            repr(float(self._settings.lexical_column_weights[column]))
            for column in LEXICAL_FORM_COLUMNS[form]
        )
        rank = f"bm25(search_index, 0.0, {weights})"
        database_matches = self._verify_snapshot_file_cancellable(
            snapshot,
            cancellation,
            deadline_monotonic,
        )
        temporary_database: Path | None = None
        database_path = snapshot.descriptor.database_path
        if not database_matches:
            temporary_database = self._materialize_snapshot_database_cancellable(
                snapshot,
                cancellation,
                deadline_monotonic,
            )
            database_path = temporary_database
        database_uri = database_path.resolve().as_uri()
        connection: SqliteConnection | None = None
        try:
            connection = self._sqlite.connect(
                f"{database_uri}?mode=ro&immutable=1",
                uri=True,
                timeout=bounded_wait(self._settings.sqlite_timeout_seconds),
            )
            connection.set_progress_handler(
                lambda: int(cancellation.is_set() or time.monotonic() >= deadline_monotonic),
                _SQLITE_PROGRESS_OPCODES,
            )
            columns = ", ".join(
                _LEXICAL_COLUMN_NAMES[column] for column in LEXICAL_FORM_COLUMNS[form]
            )
            actual_records = tuple(
                tuple(str(value) for value in row)
                for row in connection.execute(
                    f"SELECT record_id, {columns} FROM search_index ORDER BY record_id"
                ).fetchall()
            )
            expected_records = tuple(
                sorted(_lexical_row(record, form) for record in snapshot.records)
            )
            if actual_records != expected_records:
                raise HybridRetrievalError("lexical snapshot records are inconsistent")
            rows = connection.execute(
                f"SELECT record_id FROM search_index WHERE search_index MATCH ? "
                f"ORDER BY {rank}, record_id LIMIT ?",
                (expression, self._settings.candidate_limit),
            ).fetchall()
        except self._sqlite.Error:
            if cancellation.is_set():
                raise HybridRetrievalError("retrieval was cancelled") from None
            if time.monotonic() >= deadline_monotonic:
                raise HybridRetrievalTimeoutError(
                    "retrieval reached its configured deadline"
                ) from None
            raise HybridRetrievalError("lexical snapshot query failed") from None
        finally:
            if connection is not None:
                connection.close()
            if temporary_database is not None:
                with suppress(FileNotFoundError):
                    temporary_database.unlink()
        return {str(row[0]): 1.0 / rank for rank, row in enumerate(rows, start=1)}

    def _verify_snapshot_file_cancellable(
        self,
        snapshot: RetrievalSnapshot,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> bool:
        expected_size = len(snapshot.database_bytes)
        digest = hashlib.sha256()
        read_size = 0
        descriptor = -1
        try:
            path = self._validated_snapshot_path(snapshot.descriptor.database_path)
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(path, flags)
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, path.lstat()):
                raise HybridRetrievalError("lexical snapshot path changed during open")
            while True:
                if cancellation.is_set():
                    raise HybridRetrievalError("retrieval was cancelled")
                if time.monotonic() >= deadline_monotonic:
                    raise HybridRetrievalTimeoutError("retrieval reached its configured deadline")
                chunk = os.read(
                    descriptor,
                    min(_SNAPSHOT_VERIFY_CHUNK_BYTES, expected_size - read_size + 1),
                )
                if not chunk:
                    break
                read_size += len(chunk)
                if read_size > expected_size:
                    return False
                digest.update(chunk)
        except OSError:
            raise HybridRetrievalError("lexical snapshot could not be verified") from None
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        return (
            read_size == expected_size and digest.hexdigest() == snapshot.descriptor.database_sha256
        )

    def _materialize_snapshot_database_cancellable(
        self,
        snapshot: RetrievalSnapshot,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> Path:
        parent = self._validated_snapshot_path(
            snapshot.descriptor.database_path.parent,
            require_file=False,
        )
        temporary = parent / f".{snapshot.descriptor.database_path.name}.{uuid.uuid4().hex}.query"
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(temporary, flags, 0o600)
        try:
            view = memoryview(snapshot.database_bytes)
            offset = 0
            while offset < len(view):
                if cancellation.is_set():
                    raise HybridRetrievalError("retrieval was cancelled")
                if time.monotonic() >= deadline_monotonic:
                    raise HybridRetrievalTimeoutError("retrieval reached its configured deadline")
                written = os.write(
                    descriptor,
                    view[offset : offset + _SNAPSHOT_VERIFY_CHUNK_BYTES],
                )
                if written <= 0:
                    raise HybridRetrievalError("lexical snapshot copy could not be written")
                offset += written
            os.fsync(descriptor)
        except BaseException:
            os.close(descriptor)
            with suppress(FileNotFoundError):
                temporary.unlink()
            raise
        os.close(descriptor)
        try:
            return self._validated_snapshot_path(temporary)
        except BaseException:
            with suppress(FileNotFoundError):
                temporary.unlink()
            raise

    def _validated_snapshot_path(
        self,
        path: Path,
        *,
        require_file: bool = True,
    ) -> Path:
        root = self._settings.project_root.resolve(strict=True)
        candidate = Path(os.path.abspath(path))
        try:
            relative = candidate.relative_to(root)
        except ValueError as error:
            raise HybridRetrievalError("lexical snapshot escaped the project root") from error
        current = root
        for part in relative.parts:
            current /= part
            try:
                current.lstat()
            except OSError as error:
                raise HybridRetrievalError("lexical snapshot path is unavailable") from error
            is_junction = getattr(current, "is_junction", lambda: False)
            if current.is_symlink() or is_junction():
                raise HybridRetrievalError("lexical snapshot path contains a link or junction")
        if not candidate.resolve(strict=True).is_relative_to(root):
            raise HybridRetrievalError("lexical snapshot escaped the project root")
        if require_file and not candidate.is_file():
            raise HybridRetrievalError("lexical snapshot is not a regular file")
        if not require_file and not candidate.is_dir():
            raise HybridRetrievalError("lexical snapshot parent is not a directory")
        return candidate


def lexical_match_expression(query_text: str, form: str) -> str | None:
    """Execute one model-derived query as an opaque FTS phrase, never as prose tokens.

    Quote escaping is query-language serialization, not a linguistic decision. Candidate
    retrieval does not attest intent or reference identity.
    """

    text = unicodedata.normalize("NFC", query_text)
    if not text.strip():
        return None
    if form not in LEXICAL_FORM_COLUMNS:
        raise ValueError("unknown lexical snapshot form")
    exact = '"' + text.replace('"', '""') + '"'
    if form == "unicode61_v1":
        return exact
    # Both configured snapshot columns remain queryable, using the same intact model field.
    # The stored shadow format is an artifact compatibility detail; the prompt is never folded.
    return f"{{searchable_text searchable_folded}} : ({exact})"


def _lexical_row(record: RetrievalRecord, form: str) -> tuple[str, ...]:
    if form == "unicode61_v1":
        return (record.record_id, record.searchable_text)
    return (record.record_id, record.searchable_text, fold_lexical_text(record.searchable_text))


def _validated_query_vector(vector: tuple[float, ...], dimensions: int) -> tuple[float, ...]:
    if len(vector) != dimensions or any(not math.isfinite(item) for item in vector):
        raise HybridRetrievalError("query vector is invalid")
    magnitude = math.sqrt(sum(item * item for item in vector))
    if magnitude == 0.0:
        raise HybridRetrievalError("query vector must have non-zero magnitude")
    return vector


def _raw_cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """Return the cosine of two finite, non-zero vectors, or fail closed.

    Each vector is first scaled by an exact power of two (``frexp``/``ldexp``) so its
    largest component lies in [0.5, 1): huge provider vectors cannot overflow the dot
    product or the norms, and for ordinary vectors the result is bit-identical to the
    unscaled formula. A non-finite input or result raises instead of being clamped,
    because ``min(1.0, nan)`` is 1.0 (R3-A2 T5).
    """

    scaled_left = _power_of_two_scaled(left)
    scaled_right = _power_of_two_scaled(right)
    numerator = sum(a * b for a, b in zip(scaled_left, scaled_right, strict=True))
    left_norm = math.sqrt(sum(item * item for item in scaled_left))
    right_norm = math.sqrt(sum(item * item for item in scaled_right))
    denominator = left_norm * right_norm
    if not (math.isfinite(numerator) and math.isfinite(denominator)) or denominator == 0.0:
        raise HybridRetrievalError("cosine similarity is undefined for these vectors")
    cosine = numerator / denominator
    if not math.isfinite(cosine):
        raise HybridRetrievalError("cosine similarity is undefined for these vectors")
    return max(-1.0, min(1.0, cosine))


def _power_of_two_scaled(vector: tuple[float, ...]) -> tuple[float, ...]:
    if any(not math.isfinite(item) for item in vector):
        raise HybridRetrievalError("cosine similarity needs finite vectors")
    largest = max((abs(item) for item in vector), default=0.0)
    if largest == 0.0:
        raise HybridRetrievalError("cosine similarity needs non-zero vectors")
    _, exponent = math.frexp(largest)
    return tuple(math.ldexp(item, -exponent) for item in vector)


def _normalized_cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return (_raw_cosine(left, right) + 1.0) / 2.0


def _record_sha256(record: RetrievalRecord) -> str:
    payload = _canonical_value(record.model_dump(mode="python"))
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _records_sha256(manifests: tuple[tuple[str, str], ...]) -> str:
    encoded = json.dumps(
        sorted(manifests),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _canonical_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, Set) and not isinstance(value, (str, bytes, bytearray)):
        normalized = [_canonical_value(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")),
        )
    if isinstance(value, (tuple, list)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _validate_revision(value: str) -> str:
    if (
        not value
        or len(value) > 256
        or any(character.isspace() or not character.isprintable() for character in value)
    ):
        raise ValueError("embedding revision must be an explicit bounded identifier")
    return value


def _fail_closed_candidate(
    requirement: LedgerRequirement,
    record: RetrievalRecord,
) -> ReferenceBindingCandidate:
    payload = record.candidate.model_dump(mode="python")
    payload["requirement_id"] = requirement.id
    payload["applicability_gates"] = tuple(
        ApplicabilityGate(
            name=name,
            state=GateState.UNKNOWN,
            reason_code="requirement_specific_evaluation_missing",
        )
        for name in GateName
    )
    payload["unknown_facts"] = tuple(
        dict.fromkeys((*record.candidate.unknown_facts, "requirement_specific_applicability"))
    )
    return ReferenceBindingCandidate.model_validate(payload)


def _validate_evaluated_candidate(
    requirement: LedgerRequirement,
    record: RetrievalRecord,
    candidate: ReferenceBindingCandidate,
) -> None:
    expected = (
        requirement.id,
        record.candidate.reference_asset_id,
        record.candidate.reference_version_id,
        record.candidate.reference_sha256,
        record.candidate.rights_policy_id,
    )
    observed = (
        candidate.requirement_id,
        candidate.reference_asset_id,
        candidate.reference_version_id,
        candidate.reference_sha256,
        candidate.rights_policy_id,
    )
    if observed != expected:
        raise HybridRetrievalError(
            "requirement-specific evaluation changed immutable record identity"
        )
