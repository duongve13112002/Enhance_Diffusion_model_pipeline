"""Durable SQLite WAL state for asynchronous correction jobs.

The store owns application state and immutable evidence only. Provider calls,
model lifecycle, and candidate execution remain outside the database lock.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import stat
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, NoReturn, Protocol, SupportsIndex, cast
from uuid import uuid4
from weakref import ref

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictFloat, StrictInt

from image_correction.admitted_threads import AUTHORITY_LOCK
from image_correction.commit_identity import (
    CommitCheck,
    CommitHighWater,
    CommitMark,
    commit_token_table_sql,
    is_commit_token,
    new_commit_token,
)
from image_correction.contracts import LEGACY_PLACEMENT_PROPOSAL_MAX_BYTES
from image_correction.deliverable_label import (
    BEST_EFFORT_TOKENS,
    MAX_UNMET_REQUIREMENTS,
    REASON_OUT_OF_REGION_DROPPED,
    REASON_TOKEN,
    REASON_USER_MASK_SOFT_GUIDE,
    SHA256_HEX,
    UNPLANNED_DISPATCH_TOKENS,
    DeliverableLabel,
    EditLabelState,
    edit_label_for,
)
from image_correction.gpu_lease import _lock_file, _unlock_file
from image_correction.job_queue import (
    DurableJobQueue,
    QueueClaim,
    QueueStates,
    initialize_queue,
    receipt_agrees,
    require_legacy_submission_available,
)
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.safe_artifact_io import NoClobberPublishUnsupportedError, publish_no_clobber
from image_correction.vlm_backends import SharingRecord
from image_correction.wait_limits import (
    SQLITE_COUNT_LIMIT_MAX,
    bounded_int32,
    bounded_offset,
    bounded_wait,
    milliseconds_to_seconds,
)

if TYPE_CHECKING:
    from image_correction.audit_receipt import GeneratedSourceDispatch
    from image_correction.config import QueueSettings
    from image_correction.keep_unchanged import KeepUnchangedEvidence
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry

# Construction is necessary but insufficient: the live issuer must also register identity.
_AUTO_REFERENCE_MINT = object()
_AUTO_REFERENCE_DISPATCH: ContextVar[object | None] = ContextVar(
    "automatic_reference_dispatch_owner", default=None
)


@dataclass(frozen=True, slots=True, eq=False)
class AutoReferenceLease:
    """Store-owned dispatch capability; identity membership is checked on every read."""

    job_id: str
    bundle_id: str
    blob_sha256s: frozenset[str]
    consumer: Callable[..., object]
    route: str
    authorization_id: str
    deadline: datetime
    now: Callable[[], datetime]
    recheck: Callable[[], object]
    use: AutoReferenceUse
    origin_pid: int = field(default_factory=os.getpid)


_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_REASON = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_LOGGER = logging.getLogger(__name__)


class CorrectionJobStoreError(RuntimeError):
    """Base failure for durable correction state."""


class EditReferenceStoreBusyError(CorrectionJobStoreError):
    """The correction writer could not be reserved within its dispatch wait."""


# The database driver's own error classes, exported so that callers of the store can
# catch a raw driver failure without importing the driver module themselves.
CorrectionJobDriverError = sqlite3.Error
CorrectionJobDriverOperationalError = sqlite3.OperationalError


class CorrectionJobIntegrityError(CorrectionJobStoreError):
    """Stored evidence failed integrity validation; retrying cannot repair it."""


class CorrectionJobConflictError(CorrectionJobStoreError):
    """An idempotency key, ETag, or state transition conflicts with stored state."""


class CorrectionJobLimitError(CorrectionJobStoreError):
    """A configured store concurrency or transaction bound was reached."""


class AutoReferencePurgeError(CorrectionJobStoreError):
    """An automatic reference image purge did not complete (R3-A3 T11).

    The started marker stays durable and the job stays a purge target until a later
    purge completes; the material reload already fails closed.
    """

    reason_code = "revoked_drain_incomplete"


class AutoReferencePurgeNotCommittedError(CorrectionJobStoreError):
    """Revocation failed before a durable started marker was established."""

    reason_code = "not_committed"


class AutoReferencePurgeStateUnknownError(CorrectionJobStoreError):
    """The requested marker cannot be inspected, so its durable phase is unknown.

    Restore readable marker storage and retry the same reason. Never infer that
    revocation did not commit, or that draining completed, from this refusal.
    """

    reason_code = "commit_state_unknown"


class _AutoReferencePurgeInspectionError(CorrectionJobStoreError):
    """A later unreadable marker cannot erase reasons already durably observed."""

    def __init__(self, message: str, observed_reasons: frozenset[str]) -> None:
        super().__init__(message)
        self.observed_reasons = observed_reasons


class AutoReferenceRevokedError(CorrectionJobStoreError):
    """An attempt lost its automatic-reference authority and cannot be accepted."""


class AutoReferenceHandoffBusyError(AutoReferenceRevokedError):
    """The single nonblocking reservation attempt found an active writer."""

    reason_code = "handoff_busy"


class AutoReferenceUseNestedError(CorrectionJobStoreError):
    """A consumer tried to dispatch automatic references from inside another dispatch.

    Use leases are exclusive and never nest; the inner call is refused instead.
    """


def _missing_commit_token(generation: int) -> CorrectionJobStoreError:
    # A build without commit tokens (schema 5) still writing after an upgrade advances
    # the generation without a token row; the error names that generation.
    return CorrectionJobStoreError(
        f"correction database commit token is missing at generation {generation}; "
        "a process from an older build may still be writing to this database. Stop "
        "every older process before upgrading, then restore or re-create the database"
    )


class CorrectionJobState(StrEnum):
    """Durable lifecycle states, including resumable human-review pauses."""

    SUBMITTED = "submitted"
    QUEUED = "queued"
    PLANNING = "planning"
    AWAITING_PLAN_REVIEW = "awaiting_plan_review"
    AWAITING_ROUTE_AUTHORIZATION = "awaiting_route_authorization"
    CANDIDATE_QUEUED = "candidate_queued"
    CANDIDATE_RUNNING = "candidate_running"
    AWAITING_CANDIDATE_REVIEW = "awaiting_candidate_review"
    COMPLETED = "completed"
    COMPLETED_UNVERIFIED = "completed_unverified"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"

    @property
    def is_terminal(self) -> bool:
        return self in {
            CorrectionJobState.COMPLETED,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            CorrectionJobState.NEEDS_REVIEW,
            CorrectionJobState.FAILED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.TIMED_OUT,
        }

    @property
    def is_review_pause(self) -> bool:
        return self in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
        }


def correction_receipt_agrees(queue: object, state: str, version: int) -> bool:
    """Whether the queue block of a correction receipt can be true with its state and version."""

    return receipt_agrees(
        queue,
        version=version,
        waiting=state == CorrectionJobState.QUEUED,
        unstarted_end=state
        in {CorrectionJobState.CANCELLED, CorrectionJobState.TIMED_OUT, CorrectionJobState.FAILED},
        terminal=CorrectionJobState(state).is_terminal,
    )


class CorrectionArtifactKind(StrEnum):
    """Immutable artifact roles retained by a correction job."""

    REQUEST = "request"
    NAMED_EDIT_ADMISSION = "named_edit_admission"
    SOURCE_IMAGE = "source_image"
    REFERENCE_BUNDLE = "reference_bundle"
    PLANNING_EVIDENCE = "planning_evidence"
    PLACEMENT_PROPOSAL = "placement_proposal"
    PLACEMENT_RESPONSE = "placement_response"
    # R3: the human SOURCE-count and clause attestation of one F4 accept (parent job),
    # and the human final-count attestation of one displayed candidate (placement child).
    # Both are non-executable evidence; only the registry mints placement authority.
    PLACEMENT_ATTESTATION = "placement_attestation"
    PLACEMENT_FINAL_ATTESTATION = "placement_final_attestation"
    PLAN_REVIEW_BUNDLE = "plan_review_bundle"
    REVIEWED_PLAN = "reviewed_plan"
    REVIEWED_AUTHORIZATION = "reviewed_authorization"
    RAW_CANDIDATE = "raw_candidate"
    RESTORED_CANDIDATE = "restored_candidate"
    # A deterministic composite final kept beside, never instead of, its raw candidate.
    COMPOSITE_CANDIDATE = "composite_candidate"
    # The exact reviewed support mask a composite final was built through.
    SUPPORT_MASK = "support_mask"
    SUPPORT_PREVIEW = "support_preview"
    TECHNICAL_REPORT = "technical_report"
    VISUAL_REPORT = "visual_report"
    FINAL_REPORT = "final_report"
    # R3-A3: the exact frozen automatic bundle bytes and each content-addressed
    # member image, stored at planning so every route attempt rereads them.
    AUTO_REFERENCE_BUNDLE = "auto_reference_bundle"
    AUTO_REFERENCE_IMAGE = "auto_reference_image"
    # R3-A3 T9: every received automatic-reference Qwen reply (audit, placement,
    # identity), stored before the evidence that names its digest.
    AUTO_REFERENCE_REPLY = "auto_reference_reply"
    # R3-A3 T11: the durable started and completed markers of an image purge.
    AUTO_REFERENCE_PURGE = "auto_reference_purge"
    # R3-AUTO-MODE: the false-pass record of an automatic job (terminal state, pass flag,
    # reason codes, verifier relation, candidate hash). Evidence only; it grants nothing.
    AUTOMATIC_DISPOSITION = "automatic_disposition"
    # R-193..R-195: the automatic ADD selection (actor automatic-mode). Evidence only; it
    # is never a human placement attestation and is resolved only by the registry.
    AUTOMATIC_PLACEMENT = "automatic_placement"
    # Decision 287a ``replan``: the planning evidence, selection and bundle of one fallback
    # route k >= 1, bound to that route in their content. Separate kinds keep every route-0
    # "exactly one" reader unchanged.
    REPLAN_PLANNING_EVIDENCE = "replan_planning_evidence"
    REPLAN_AUTOMATIC_PLACEMENT = "replan_automatic_placement"
    REPLAN_PLAN_REVIEW_BUNDLE = "replan_plan_review_bundle"
    # R3-ALWAYS-IMAGE: the image the job delivers (source, raw or composite candidate) with
    # its label, written in the same transaction as the state that makes it the deliverable.
    DELIVERABLE = "deliverable"
    # Decision 384: the optional user edit mask (the uploaded PNG bytes), a request input in
    # its own role beside SOURCE_IMAGE; never a reference. At most one per job.
    USER_MASK = "user_mask"
    # E1c (decision 497): one user-supplied reference image of a reference-guided edit, in its
    # own role (never a knowledge-base reference). The request metadata binds their digests and
    # order into the request digest; the bytes are rewritten only by the in-process submitter.
    USER_REFERENCE_IMAGE = "user_reference_image"
    # E1c: the route's record that an editor was NOT sent the generation job's user references
    # (a small JSON document with the reason); evidence only, it grants nothing.
    USER_REFERENCE_DISPOSITION = "user_reference_disposition"
    # R-260: the planner's advisory question (usable reading) or the result of a prompt with no
    # usable reading, written once when planning settles. Evidence only; it grants nothing.
    CLARIFICATION = "clarification"
    # Decision 1050 path B: the frozen record of the one plan-less editor request of an
    # automatic job, written before the job is queued and re-verified before the send.
    UNPLANNED_DISPATCH = "unplanned_dispatch"


# Protocol-bound DELIVERABLE artifact identity and the three image roles it may name.
DELIVERABLE_MEDIA_TYPE: Final = "application/vnd.image-correction.deliverable+json;version=1"
_DELIVERABLE_SCHEMA: Final = "image-correction-deliverable-v1"
DELIVERABLE_KIND_SOURCE: Final = "source"
DELIVERABLE_KIND_RAW: Final = "raw_candidate"
DELIVERABLE_KIND_RESTORED: Final = "restored_candidate"
DELIVERABLE_KIND_COMPOSITE: Final = "composite_candidate"
_DELIVERABLE_KINDS: Final = frozenset(
    {
        DELIVERABLE_KIND_SOURCE,
        DELIVERABLE_KIND_RAW,
        DELIVERABLE_KIND_COMPOSITE,
        DELIVERABLE_KIND_RESTORED,
    }
)
# Protocol-bound bound of one DELIVERABLE record, read back before it is trusted.
_DELIVERABLE_MAX_BYTES: Final = 65_536


def _queued_key_sha256(actor_id: str, idempotency_key: str) -> str:
    """The stored key of a queued job: the column is globally unique, queue keys are per actor."""

    return hashlib.sha256(f"queue\0{actor_id}\0{idempotency_key}".encode()).hexdigest()


def correction_request_digest(
    request_bytes: bytes,
    source_bytes: bytes,
    bundle_bytes: bytes,
    mask_bytes: bytes = b"",
) -> str:
    """The durable request digest; the one protocol implementation, shared with the runtime.

    The user mask is appended, behind its own domain separator, only when one exists, so the
    digest of every request without a mask is byte-identical to the pre-mask digest.
    """

    # Protocol-bound domain separators of the durable request digest.
    material = (
        b"correction-request-v1\0"
        + request_bytes
        + b"\0"
        + hashlib.sha256(source_bytes).digest()
        + b"\0"
        + hashlib.sha256(bundle_bytes).digest()
    )
    if mask_bytes:
        material += b"\0user-mask\0" + hashlib.sha256(mask_bytes).digest()
    return hashlib.sha256(material).hexdigest()


class _ArtifactReader(Protocol):
    def artifacts_for_job(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]: ...

    def read_artifact(self, artifact_id: str) -> bytes: ...


def stored_request_digest(store: _ArtifactReader, job_id: str) -> str:
    """The request digest of the inputs a job stores (request, source, bundle, user mask).

    The one caller-facing way to recompute a job's digest from its artifacts, so no site can
    rebuild it without an input (the operator once omitted the mask). One request and one
    source are required; a bundle and a mask are optional, at most one each.
    """

    records = store.artifacts_for_job(job_id)
    grouped = {
        kind: [item for item in records if item.kind is kind] for kind in _REQUEST_INPUT_KINDS
    }
    requests = grouped[CorrectionArtifactKind.REQUEST]
    sources = grouped[CorrectionArtifactKind.SOURCE_IMAGE]
    bundles = grouped[CorrectionArtifactKind.REFERENCE_BUNDLE]
    masks = grouped[CorrectionArtifactKind.USER_MASK]
    if len(requests) != 1 or len(sources) != 1 or len(bundles) > 1 or len(masks) > 1:
        raise CorrectionJobConflictError("durable request evidence is ambiguous")
    return correction_request_digest(
        store.read_artifact(requests[0].artifact_id),
        store.read_artifact(sources[0].artifact_id),
        store.read_artifact(bundles[0].artifact_id) if bundles else b"",
        store.read_artifact(masks[0].artifact_id) if masks else b"",
    )


# Safety-bound: outputs derived from revoked reference bytes cannot remain available.
_AUTO_REFERENCE_DERIVED_KINDS = frozenset(
    {
        CorrectionArtifactKind.RAW_CANDIDATE,
        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
        CorrectionArtifactKind.RESTORED_CANDIDATE,
        CorrectionArtifactKind.SUPPORT_MASK,
        CorrectionArtifactKind.TECHNICAL_REPORT,
        CorrectionArtifactKind.VISUAL_REPORT,
        CorrectionArtifactKind.FINAL_REPORT,
    }
)

# Protocol-bound purge marker identities (R3-A3 T11, decision 161e).
AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE = (
    "application/vnd.image-correction.auto-reference-purge-started+json"
)
AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE = (
    "application/vnd.image-correction.auto-reference-purge-completed+json"
)
_AUTO_REFERENCE_PURGE_VERSION = "auto-reference-purge-v1"
AUTO_REFERENCE_PURGE_REASONS = frozenset(
    {"job_ended", "rights_expired", "rights_revoked", "rights_unverifiable"}
)


@dataclass(frozen=True, slots=True)
class AutoReferencePurgeResult:
    """What one purge did; ``already_complete`` means an earlier purge finished it."""

    job_id: str
    reason: str
    removed: int
    already_absent: int
    already_complete: bool


class CorrectionStoreLimits(BaseModel):
    """Validated operational bounds injected from ``correction.store``."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    busy_timeout_ms: StrictInt = Field(gt=0)
    # Required: the deployment profile declares both (no source default, decision 315).
    handoff_max_attempts: StrictInt = Field(ge=1)
    handoff_retry_backoff_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_transaction_records: StrictInt = Field(gt=0)
    max_recovery_jobs: StrictInt = Field(gt=0, le=SQLITE_COUNT_LIMIT_MAX)
    retention_seconds: StrictInt = Field(ge=0)


AutoReferenceRecordsFormat = Literal["legacy", "call-v1"]
# Protocol-bound: the record format this code writes (per-call records bound by a digest in the
# evidence), and the format the migration stamps on jobs created before the column existed.
AUTO_REFERENCE_RECORDS_CURRENT: Final[AutoReferenceRecordsFormat] = "call-v1"
AUTO_REFERENCE_RECORDS_LEGACY: Final[AutoReferenceRecordsFormat] = "legacy"


class _StoredSharing(RootModel[tuple[SharingRecord, ...]]):
    """Read-only diagnostic snapshot. No role is authorized by a stored record."""


@dataclass(frozen=True, slots=True)
class DurableCorrectionJob:
    """One optimistic-concurrency snapshot read from the durable store."""

    job_id: str
    actor_id: str
    request_sha256: str
    state: CorrectionJobState
    reason_code: str | None
    candidate_index: int
    cancel_requested: bool
    version: int
    etag: str
    created_at: datetime
    updated_at: datetime
    deadline_at: datetime
    effective_preservation_mode: Literal["semantic", "pixel_exact"] | None = None
    preservation_mode_source: Literal["request", "deployment_default"] | None = None
    candidate_review_mode: Literal["automatic", "always_review", "policy_selectable"] | None = None
    # C11 round 4 (F2): which stored auto-reference record reader applies. Written only by the
    # store: ``call-v1`` at job creation, ``legacy`` once by the migration for rows that existed
    # before the column; ``None`` (a row written without it) is refused by the replay.
    auto_reference_records: AutoReferenceRecordsFormat | None = None
    vlm_backend_sharing: tuple[SharingRecord, ...] | None = None

    @property
    def deadline_expired(self) -> bool:
        return datetime.now(UTC) >= self.deadline_at


@dataclass(frozen=True, slots=True)
class CorrectionArtifactRecord:
    """Content-addressed immutable artifact metadata."""

    artifact_id: str
    job_id: str
    kind: CorrectionArtifactKind
    media_type: str
    sha256: str
    size_bytes: int
    relative_path: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DurableDeliverable:
    """The image a job delivers and its label, as bound by one store transition.

    ``kind`` names the role of the image artifact (``source``, ``raw_candidate`` or
    ``composite_candidate``); ``sha256`` is its content digest and the only authority a
    reader checks served bytes against. ``transition_version`` is the job version that
    wrote it, so a record from an earlier state is never mistaken for the current one.
    """

    job_id: str
    kind: str
    artifact_id: str
    sha256: str
    label: DeliverableLabel
    state: CorrectionJobState
    candidate_index: int
    transition_version: int
    record_artifact_id: str

    def document(self) -> dict[str, object]:
        """The receipt form: role, digest and label, never an artifact path.

        Clients accept exactly these five keys. The restoration skip reason stays in the stored
        record and in the ``X-Image-Restoration-Skip-Reason`` header of the image response.
        """

        return {
            "kind": self.kind,
            "sha256": self.sha256,
            "label": self.label.label,
            "reason_codes": list(self.label.reason_codes),
            "unmet_requirement_ids": list(self.label.unmet_requirement_ids),
        }


@dataclass(frozen=True, slots=True)
class _DeliverablePlan:
    """A deliverable derived before the write transaction and re-checked inside it.

    ``proof_rows`` are the ``(kind, sha256)`` request inputs a source deliverable was
    proven against; empty for a candidate deliverable. ``require_reviewable`` is False only
    for an uncertified-composite raw delivery of a candidate the human path never reviews.
    """

    kind: str
    artifact_id: str
    sha256: str
    label: DeliverableLabel
    candidate_index: int
    proof_rows: frozenset[tuple[str, str]] = frozenset()
    require_reviewable: bool = True


@dataclass(frozen=True, slots=True)
class _StagedArtifact:
    """A content-addressed blob published on disk whose metadata row is not yet inserted."""

    artifact_id: str
    digest: str
    relative_path: str
    target: Path
    target_created: bool
    staging_identity: os.stat_result


@dataclass(frozen=True, slots=True)
class _CompositeLink:
    """Composite artifact identities and digests named by one final report."""

    final_artifact_id: str
    mask_artifact_id: str
    final_sha256: str
    mask_sha256: str
    raw_sha256: str


@dataclass(frozen=True, slots=True)
class CandidateAttemptRecord:
    """Immutable summary for one atomic editor-pipeline attempt."""

    job_id: str
    ordinal: int
    service_id: str
    pipeline_status: str
    result_sha256: str
    result_artifact_id: str
    raw_candidate_artifact_id: str | None
    reason_codes: tuple[str, ...]
    production_eligible: bool
    evaluation_only: bool
    reviewable: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CorrectionAuthorizationRecord:
    """Immutable index for one trusted reviewed-execution authorization."""

    authorization_id: str
    job_id: str
    actor_id: str
    service_id: str
    capability_id: str
    request_sha256: str
    review_bundle_sha256: str
    config_sha256: str
    payload_artifact_id: str
    etag: str
    expires_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PlacementPublicationRecord:
    """Immutable index of a stopped parent's exact placement proposal."""

    proposal_id: str
    parent_job_id: str
    parent_actor_id: str
    parent_etag: str
    proposal_artifact_id: str
    proposal_sha256: str
    planning_evidence_sha256: str
    child_job_id: str
    child_request_sha256: str
    config_sha256: str
    deadline_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PlacementDecisionRecord:
    """One immutable human decision, never an editable replacement proposal."""

    proposal_id: str
    proposal_sha256: str
    decision_id: str
    reviewer_id: str
    decision: Literal["accept", "reject"]
    decided_at: datetime


@dataclass(frozen=True, slots=True)
class PlacementClaimRecord:
    """A permanently consumed acceptance bound to exactly one child."""

    proposal_id: str
    child_job_id: str
    decision_id: str


@dataclass(frozen=True, slots=True)
class PlacementDispatchRecord:
    """One dispatch, retained even when its external outcome is ambiguous."""

    proposal_id: str
    child_job_id: str
    authorization_id: str
    candidate_index: int
    dispatched_at: datetime


_ALLOWED_TRANSITIONS: dict[CorrectionJobState, frozenset[CorrectionJobState]] = {
    CorrectionJobState.SUBMITTED: frozenset(
        {
            CorrectionJobState.QUEUED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.FAILED,
        }
    ),
    CorrectionJobState.QUEUED: frozenset(
        {
            CorrectionJobState.PLANNING,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.TIMED_OUT,
            CorrectionJobState.FAILED,
        }
    ),
    CorrectionJobState.PLANNING: frozenset(
        {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.COMPLETED,
            CorrectionJobState.NEEDS_REVIEW,
            CorrectionJobState.FAILED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.TIMED_OUT,
        }
    ),
    CorrectionJobState.AWAITING_PLAN_REVIEW: frozenset(
        {
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.FAILED,
            CorrectionJobState.TIMED_OUT,
        }
    ),
    CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION: frozenset(
        {
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.FAILED,
            CorrectionJobState.TIMED_OUT,
        }
    ),
    CorrectionJobState.CANDIDATE_QUEUED: frozenset(
        {
            CorrectionJobState.CANDIDATE_RUNNING,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.NEEDS_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            CorrectionJobState.FAILED,
            CorrectionJobState.TIMED_OUT,
        }
    ),
    CorrectionJobState.CANDIDATE_RUNNING: frozenset(
        {
            CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
            CorrectionJobState.COMPLETED,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.NEEDS_REVIEW,
            CorrectionJobState.FAILED,
            CorrectionJobState.TIMED_OUT,
        }
    ),
    CorrectionJobState.AWAITING_CANDIDATE_REVIEW: frozenset(
        {
            CorrectionJobState.COMPLETED,
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.NEEDS_REVIEW,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.TIMED_OUT,
        }
    ),
}

# Safety-bound (R3-AUTO-MODE rule 1): an automatic job never rests in, or ends in, a
# human-exit state. Its extra edges below let the former human exits settle directly.
_AUTOMATIC_FORBIDDEN_TARGETS = frozenset(
    {
        CorrectionJobState.NEEDS_REVIEW,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
    }
)
# Protocol-bound reason of the one machine-owned rest an automatic job may take (decision
# 287a): a re-planning ADD job waits there, at fallback route k >= 1, only until the runtime
# mints route k's own re-planned selection; no human action is ever requested.
PLACEMENT_REPLAN_REQUIRED: Final = "placement_replan_required"
# Protocol-bound reason of an automatic job queued for its one plan-less editor request
# (decision 1050 path B). It goes together with exactly one ``UNPLANNED_DISPATCH`` record.
UNPLANNED_DISPATCH_QUEUED: Final = "planning_dispatch_unplanned_queued"


def _unplanned_queue_mismatch(
    from_state: CorrectionJobState,
    to_state: CorrectionJobState,
    reason_code: str | None,
    record_count: int,
) -> bool:
    """Whether leaving PLANNING for the candidate queue breaks the path B pairing.

    Safety-bound: the path B reason needs exactly one stored record, and a job that holds a
    record leaves PLANNING for the queue only with that reason.
    """

    if (
        from_state is not CorrectionJobState.PLANNING
        or to_state is not CorrectionJobState.CANDIDATE_QUEUED
    ):
        return reason_code == UNPLANNED_DISPATCH_QUEUED
    if reason_code == UNPLANNED_DISPATCH_QUEUED:
        return record_count != 1
    return record_count != 0


def _is_placement_replan_rest(
    from_state: CorrectionJobState,
    to_state: CorrectionJobState,
    reason_code: str | None,
    candidate_index: int | None,
) -> bool:
    """The exact allowlisted exception to the automatic forbidden targets (287a)."""

    return (
        from_state is CorrectionJobState.CANDIDATE_QUEUED
        and to_state is CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION
        and reason_code == PLACEMENT_REPLAN_REQUIRED
        and type(candidate_index) is int
        and candidate_index >= 1
    )


_AUTOMATIC_EXTRA_TRANSITIONS: dict[CorrectionJobState, frozenset[CorrectionJobState]] = {
    CorrectionJobState.CANDIDATE_QUEUED: frozenset({CorrectionJobState.COMPLETED_UNVERIFIED}),
    CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION: frozenset(
        {CorrectionJobState.COMPLETED_UNVERIFIED}
    ),
    CorrectionJobState.AWAITING_CANDIDATE_REVIEW: frozenset(
        {CorrectionJobState.COMPLETED_UNVERIFIED, CorrectionJobState.FAILED}
    ),
}

# B3b-2: an automatic job with no trusted plan queues the plan-less best-effort edit directly.
_AUTOMATIC_QUEUE_TRANSITIONS: dict[CorrectionJobState, frozenset[CorrectionJobState]] = {
    CorrectionJobState.PLANNING: frozenset({CorrectionJobState.CANDIDATE_QUEUED}),
}


# Safety-bound: the only states that may carry a deliverable. A cancelled, failed, timed-out or
# plan-parked job never delivers an image through this path.
_LABEL_STATES: Final[dict[CorrectionJobState, EditLabelState]] = {
    CorrectionJobState.COMPLETED: "completed",
    CorrectionJobState.COMPLETED_UNVERIFIED: "completed_unverified",
    CorrectionJobState.AWAITING_CANDIDATE_REVIEW: "awaiting_candidate_review",
}
# Safety-bound: the states from which the unedited source may be delivered. Candidate states
# are listed because a job may still hold no candidate there; ``_plan_source_deliverable`` and
# ``_verify_deliverable_plan`` refuse once one is retained, and a later state already has its
# own candidate deliverable.
_SOURCE_DELIVERABLE_FROM = frozenset(
    {
        CorrectionJobState.PLANNING,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        CorrectionJobState.CANDIDATE_RUNNING,
    }
)
_DELIVERABLE_IMAGE_KINDS: Final = {
    DELIVERABLE_KIND_SOURCE: CorrectionArtifactKind.SOURCE_IMAGE,
    DELIVERABLE_KIND_RAW: CorrectionArtifactKind.RAW_CANDIDATE,
    DELIVERABLE_KIND_RESTORED: CorrectionArtifactKind.RESTORED_CANDIDATE,
    DELIVERABLE_KIND_COMPOSITE: CorrectionArtifactKind.COMPOSITE_CANDIDATE,
}
_REQUEST_INPUT_KINDS = (
    CorrectionArtifactKind.REQUEST,
    CorrectionArtifactKind.SOURCE_IMAGE,
    CorrectionArtifactKind.REFERENCE_BUNDLE,
    CorrectionArtifactKind.USER_MASK,
)


class CorrectionJobStore:
    """Append-only evidence plus optimistic mutable job heads in SQLite WAL."""

    # Protocol-bound: quiescent migration fences binaries without B-bracket handoff.
    _SCHEMA_VERSION = 10
    _PRE_QUEUE_SCHEMA_VERSION = 9
    _PRE_POLICY_SCHEMA_VERSION = 8
    _PRE_HANDOFF_SCHEMA_VERSION = 7
    _PRE_PLACEMENT_SCHEMA_VERSION = 6
    _PRE_TOKEN_SCHEMA_VERSION = 5
    # Schema 4 predates the persistent identity columns.
    _LEGACY_SCHEMA_VERSION = 4
    _COMMIT_TOKEN_TABLE = "correction_commit_tokens"

    def __init__(
        self,
        project_root: str | Path,
        database_path: str | Path,
        artifact_root: str | Path,
        limits: CorrectionStoreLimits,
        *,
        max_placement_proposal_bytes: int = LEGACY_PLACEMENT_PROPOSAL_MAX_BYTES,
        max_stopped_placement_evidence_bytes: int = LEGACY_PLACEMENT_PROPOSAL_MAX_BYTES,
        vlm_backend_sharing: tuple[dict[str, Any], ...] | None = None,
    ) -> None:
        if not isinstance(limits, CorrectionStoreLimits):
            raise TypeError("limits must be CorrectionStoreLimits")
        if type(max_placement_proposal_bytes) is not int or max_placement_proposal_bytes < 1:
            raise ValueError("placement proposal byte limit must be positive")
        if (
            type(max_stopped_placement_evidence_bytes) is not int
            or max_stopped_placement_evidence_bytes < 1
        ):
            raise ValueError("stopped placement evidence byte limit must be positive")
        self._project_root = resolve_project_root(project_root)
        self._limits = limits
        # Standalone replay stores use historical bounds. Runtime composition supplies both
        # required service profile values.
        self._max_placement_proposal_bytes = max_placement_proposal_bytes
        self._max_stopped_placement_evidence_bytes = max_stopped_placement_evidence_bytes
        self._sharing_json = (
            None
            if vlm_backend_sharing is None
            else json.dumps(vlm_backend_sharing, allow_nan=False)
        )
        self._auto_reference_leases: set[AutoReferenceLease] = set()
        self._origin_pid = os.getpid()
        self._handoff_busy_count = 0
        try:
            self._database_path = resolve_project_path(
                self._project_root,
                database_path,
                approved_directories=None,
            )
            self._artifact_root = resolve_project_path(
                self._project_root,
                artifact_root,
                approved_directories=None,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction storage paths must remain inside the project"
            ) from error
        if self._database_path == self._artifact_root:
            raise CorrectionJobStoreError("correction database and artifact root must differ")
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._artifact_root.mkdir(parents=True, exist_ok=True)
        try:
            self._database_path = resolve_project_path(
                self._project_root,
                self._database_path,
                approved_directories=None,
            )
            self._artifact_root = resolve_project_path(
                self._project_root,
                self._artifact_root,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction storage path changed outside the project"
            ) from error
        if not self._artifact_root.is_dir():
            raise CorrectionJobStoreError("correction artifact root must be a directory")
        database_parent_stat = self._database_path.parent.stat()
        artifact_root_stat = self._artifact_root.stat()
        self._database_parent_identity = (
            database_parent_stat.st_dev,
            database_parent_stat.st_ino,
        )
        self._artifact_root_identity = (
            artifact_root_stat.st_dev,
            artifact_root_stat.st_ino,
        )
        self._database_identity: tuple[int, int] | None = None
        self._store_instance_id: str | None = None
        self._commit_marks = CommitHighWater()
        self._store_instance_id = self._initialize()
        database_stat = self._database_path.lstat()
        if not stat.S_ISREG(database_stat.st_mode):
            raise CorrectionJobStoreError("correction database must be a regular file")
        self._database_identity = (database_stat.st_dev, database_stat.st_ino)

    @property
    def database_path(self) -> Path:
        return self._database_path

    @property
    def busy_timeout_ms(self) -> int:
        return self._limits.busy_timeout_ms

    @property
    def artifact_root(self) -> Path:
        return self._artifact_root

    @property
    def journal_mode(self) -> str:
        with self._connection() as connection:
            row = connection.execute("PRAGMA journal_mode").fetchone()
        if row is None:
            raise CorrectionJobStoreError("correction journal mode is unavailable")
        return str(row[0]).lower()

    def create_job(
        self,
        job_id: str,
        *,
        actor_id: str,
        idempotency_key: str,
        request_sha256: str,
        deadline_at: datetime,
        reviewed_parent: tuple[str, str, CorrectionArtifactKind, str] | None = None,
        effective_preservation_mode: str | None = None,
        preservation_mode_source: str | None = None,
        candidate_review_mode: str | None = None,
        queue_claim: tuple[DurableJobQueue, QueueClaim] | None = None,
    ) -> tuple[DurableCorrectionJob, bool]:
        """Create a job or return the exact prior idempotent submission."""

        _validate_identifier(job_id, "job_id")
        _validate_identifier(actor_id, "actor_id")
        _validate_identifier(idempotency_key, "idempotency_key")
        _validate_sha256(request_sha256, "request_sha256")
        if (effective_preservation_mode, preservation_mode_source) != (None, None) and (
            effective_preservation_mode not in ("semantic", "pixel_exact")
            or preservation_mode_source not in ("request", "deployment_default")
        ):
            raise ValueError("effective preservation mode/source is invalid")
        if candidate_review_mode not in (None, "automatic", "always_review", "policy_selectable"):
            raise ValueError("candidate review mode is invalid")
        deadline = _validate_time(deadline_at, "deadline_at")
        self._require_transaction_capacity(2)
        key_sha256 = hashlib.sha256(idempotency_key.encode()).hexdigest()
        now = datetime.now(UTC)
        accepted = now
        transaction = self._write_transaction()
        if queue_claim is not None:
            queue, claim = queue_claim
            if (
                queue.database_path != self.database_path
                or claim.receipt.job_id != job_id
                or claim.receipt.deadline_at != deadline
                or claim.receipt.started_at is None
            ):
                raise CorrectionJobConflictError("queue_claim_mismatch")
            transaction = queue.register_inputs(
                claim,
                actor_id=actor_id,
                idempotency_key=idempotency_key,
                request_sha256=request_sha256,
            )
            key_sha256 = _queued_key_sha256(actor_id, idempotency_key)
            now = claim.receipt.started_at
            accepted = claim.receipt.accepted_at
        with transaction as connection:
            if queue_claim is None:
                require_legacy_submission_available(
                    connection,
                    job_id=job_id,
                    actor_id=actor_id,
                    idempotency_key=idempotency_key,
                    now=now,
                )
            if reviewed_parent is not None:
                parent_id, parent_etag, evidence_kind, evidence_sha256 = reviewed_parent
                _validate_identifier(parent_id, "parent_job_id")
                _validate_sha256(parent_etag, "parent_expected_etag")
                _validate_sha256(evidence_sha256, "parent_evidence_sha256")
                parent = self._load_job(connection, parent_id)
                if (
                    parent.etag != parent_etag
                    or parent.actor_id != actor_id
                    or parent.state
                    not in {
                        CorrectionJobState.NEEDS_REVIEW,
                        CorrectionJobState.AWAITING_PLAN_REVIEW,
                    }
                    or parent.cancel_requested
                ):
                    raise CorrectionJobConflictError(
                        "fork parent is not at the reviewed state and ETag"
                    )
                # Protocol-bound two-row sentinel proves that exactly one reviewed
                # artifact still exists while holding the child-creation write lock.
                evidence = connection.execute(
                    "SELECT sha256 FROM correction_artifacts WHERE job_id = ? AND kind = ? LIMIT 2",
                    (parent_id, evidence_kind.value),
                ).fetchall()
                if (
                    len(evidence) != 1
                    or str(evidence[0][0]) != evidence_sha256
                    or (
                        parent.state is CorrectionJobState.NEEDS_REVIEW
                        and connection.execute(
                            "SELECT 1 FROM correction_artifacts "
                            "WHERE job_id = ? AND kind = ? LIMIT 1",
                            (parent_id, CorrectionArtifactKind.PLAN_REVIEW_BUNDLE.value),
                        ).fetchone()
                        is not None
                    )
                ):
                    raise CorrectionJobConflictError(
                        "fork parent evidence changed before child creation"
                    )
            prior = connection.execute(
                "SELECT job_id, actor_id, request_sha256 FROM correction_jobs "
                "WHERE idempotency_key_sha256 = ?",
                (key_sha256,),
            ).fetchone()
            if prior is not None:
                if (
                    str(prior[0]) != job_id
                    or str(prior[1]) != actor_id
                    or str(prior[2]) != request_sha256
                ):
                    raise CorrectionJobConflictError(
                        "idempotency key was used for another correction request"
                    )
                existing = self._load_job(connection, job_id)
                if queue_claim is not None and existing.deadline_at != deadline:
                    raise CorrectionJobConflictError("queue_claim_mismatch")
                if (
                    existing.effective_preservation_mode,
                    existing.preservation_mode_source,
                    existing.candidate_review_mode,
                ) != (effective_preservation_mode, preservation_mode_source, candidate_review_mode):
                    raise CorrectionJobConflictError("idempotent preservation choice changed")
                return existing, False
            if connection.execute(
                "SELECT 1 FROM correction_jobs WHERE job_id = ?", (job_id,)
            ).fetchone():
                raise CorrectionJobConflictError("correction job_id already exists")
            initial = _job_etag(
                job_id=job_id,
                actor_id=actor_id,
                request_sha256=request_sha256,
                state=CorrectionJobState.SUBMITTED,
                effective_preservation_mode=effective_preservation_mode,
                preservation_mode_source=preservation_mode_source,
                candidate_review_mode=candidate_review_mode,
                reason_code=None,
                candidate_index=0,
                cancel_requested=False,
                version=1,
                updated_at=now,
                deadline_at=deadline,
            )
            connection.execute(
                """
                INSERT INTO correction_jobs
                    (job_id, actor_id, idempotency_key_sha256, request_sha256, state, reason_code,
                     candidate_index, cancel_requested, version, etag, created_at,
                     updated_at, deadline_at, effective_preservation_mode,
                     preservation_mode_source, candidate_review_mode, auto_reference_records,
                     vlm_backend_sharing)
                VALUES (?, ?, ?, ?, ?, NULL, 0, 0, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    actor_id,
                    key_sha256,
                    request_sha256,
                    CorrectionJobState.SUBMITTED.value,
                    initial,
                    accepted.isoformat(),
                    now.isoformat(),
                    deadline.isoformat(),
                    effective_preservation_mode,
                    preservation_mode_source,
                    candidate_review_mode,
                    AUTO_REFERENCE_RECORDS_CURRENT,
                    self._sharing_json,
                ),
            )
            self._insert_event(
                connection,
                job_id=job_id,
                from_state=None,
                to_state=CorrectionJobState.SUBMITTED,
                reason_code=None,
                occurred_at=now,
                version=1,
            )
            return self._load_job(connection, job_id), True

    def waiting_queue(
        self,
        settings: QueueSettings,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> DurableJobQueue:
        return DurableJobQueue(
            project_root=self._project_root,
            database=self._database_path,
            connection=self._connection,
            write=self._write_transaction,
            states=QueueStates(
                CorrectionJobState.QUEUED,
                CorrectionJobState.SUBMITTED,
                CorrectionJobState.CANCELLED,
                CorrectionJobState.TIMED_OUT,
                CorrectionJobState.FAILED,
                frozenset(state for state in CorrectionJobState if state.is_terminal),
            ),
            settings=settings,
            clock=clock,
            legacy_conflict=self._queue_legacy_conflict,
            job_registered=self._queue_job_registered,
        )

    @staticmethod
    def _queue_job_registered(connection: sqlite3.Connection, job_id: str) -> bool:
        return (
            connection.execute("SELECT 1 FROM correction_jobs WHERE job_id=?", (job_id,)).fetchone()
            is not None
        )

    @staticmethod
    def _queue_legacy_conflict(
        connection: sqlite3.Connection, job_id: str, actor: str, key: str, _now: datetime
    ) -> bool:
        key_hash = hashlib.sha256(key.encode()).hexdigest()
        return (
            connection.execute(
                "SELECT 1 FROM correction_jobs WHERE job_id=? "
                "OR (idempotency_key_sha256=? AND actor_id=?)",
                (job_id, key_hash, actor),
            ).fetchone()
            is not None
        )

    def get_job(self, job_id: str) -> DurableCorrectionJob | None:
        _validate_identifier(job_id, "job_id")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM correction_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            return None if row is None else self._load_job(connection, job_id)

    def bind_multipass_vlm_budget(self, job_id: str, *, extra_calls: int | None) -> None:
        """Bind once to the planning remainder; never replenish on route continuation.

        ``None`` binds an unlimited allowance (decision 457): its calls are counted, never refused.
        """
        _validate_identifier(job_id, "job_id")
        if extra_calls is not None and (type(extra_calls) is not int or extra_calls < 0):
            raise ValueError("multipass extra-call allowance must be non-negative or None")
        self._require_transaction_capacity(1)
        with self._write_transaction() as connection:
            self._load_job(connection, job_id)
            row = connection.execute(
                "SELECT initial_calls FROM correction_multipass_vlm_budgets WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            unlimited = connection.execute(
                "SELECT 1 FROM correction_multipass_vlm_unlimited WHERE job_id = ?", (job_id,)
            ).fetchone()
            if (
                (row is not None and row[0] != extra_calls)
                or (unlimited is not None and extra_calls is not None)
                or (row is not None and extra_calls is None)
            ):
                raise CorrectionJobConflictError("multipass planning budget binding differs")
            if extra_calls is None:
                connection.execute(
                    "INSERT OR IGNORE INTO correction_multipass_vlm_unlimited VALUES (?, 0)",
                    (job_id,),
                )
                return
            connection.execute(
                "INSERT OR IGNORE INTO correction_multipass_vlm_budgets VALUES (?, ?, ?)",
                (job_id, extra_calls, extra_calls),
            )

    def claim_multipass_vlm_call(self, job_id: str, normal_call_id: str) -> None:
        """Atomically spend before dispatch; repeated/extra calls and failures stay spent."""
        _validate_identifier(job_id, "job_id")
        _validate_identifier(normal_call_id, "normal_call_id")
        # A call either inserts its normal marker or debits the counter, never both.
        self._require_transaction_capacity(1)
        exhausted = False
        with self._write_transaction() as connection:
            self._load_job(connection, job_id)
            row = connection.execute(
                "SELECT remaining_calls FROM correction_multipass_vlm_budgets WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            unlimited = connection.execute(
                "SELECT 1 FROM correction_multipass_vlm_unlimited WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None and unlimited is None:
                raise CorrectionJobConflictError("multipass execution budget is unbound")
            claimed = connection.execute(
                "SELECT 1 FROM correction_multipass_vlm_calls WHERE job_id = ? AND call_id = ?",
                (job_id, normal_call_id),
            ).fetchone()
            if claimed is None:
                connection.execute(
                    "INSERT INTO correction_multipass_vlm_calls VALUES (?, ?)",
                    (job_id, normal_call_id),
                )
            elif unlimited is not None:
                connection.execute(
                    "UPDATE correction_multipass_vlm_unlimited "
                    "SET spent_calls = spent_calls + 1 WHERE job_id = ?",
                    (job_id,),
                )
            elif row[0] <= 0:
                exhausted = True
            else:
                connection.execute(
                    "UPDATE correction_multipass_vlm_budgets "
                    "SET remaining_calls = remaining_calls - 1 WHERE job_id = ?",
                    (job_id,),
                )
        if exhausted:
            raise TimeoutError("multipass shared VLM budget exhausted")

    def publish_placement_proposal(self, record: PlacementPublicationRecord) -> None:
        """Publish once per stopped parent, independently of proposal names/nonces."""

        _validate_placement_publication(record)
        self._require_transaction_capacity(1)
        with self._write_transaction() as connection:
            self._placement_parent(connection, record, evaluated_at=datetime.now(UTC))
            if connection.execute(
                "SELECT 1 FROM correction_placement_publications "
                "WHERE proposal_id = ? OR parent_job_id = ? OR child_job_id = ?",
                (record.proposal_id, record.parent_job_id, record.child_job_id),
            ).fetchone():
                raise CorrectionJobConflictError("placement proposal was already published")
            if connection.execute(
                "SELECT 1 FROM correction_jobs WHERE job_id = ?", (record.child_job_id,)
            ).fetchone():
                raise CorrectionJobConflictError("placement child already exists")
            connection.execute(
                "INSERT INTO correction_placement_publications "
                "(proposal_id, parent_job_id, parent_actor_id, parent_etag, "
                "proposal_artifact_id, proposal_sha256, planning_evidence_sha256, "
                "child_job_id, child_request_sha256, config_sha256, deadline_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.proposal_id,
                    record.parent_job_id,
                    record.parent_actor_id,
                    record.parent_etag,
                    record.proposal_artifact_id,
                    record.proposal_sha256,
                    record.planning_evidence_sha256,
                    record.child_job_id,
                    record.child_request_sha256,
                    record.config_sha256,
                    record.deadline_at.isoformat(),
                    record.created_at.isoformat(),
                ),
            )

    def get_placement_publication(self, proposal_id: str) -> PlacementPublicationRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        with self._connection() as connection:
            return self._load_placement_publication(connection, proposal_id)

    def placement_for_child(self, child_job_id: str) -> PlacementPublicationRecord | None:
        _validate_identifier(child_job_id, "child_job_id")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT proposal_id FROM correction_placement_publications WHERE child_job_id = ?",
                (child_job_id,),
            ).fetchone()
            return (
                None if row is None else self._load_placement_publication(connection, str(row[0]))
            )

    def placement_for_parent(self, parent_job_id: str) -> PlacementPublicationRecord | None:
        _validate_identifier(parent_job_id, "parent_job_id")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT proposal_id FROM correction_placement_publications WHERE parent_job_id = ?",
                (parent_job_id,),
            ).fetchone()
            return (
                None if row is None else self._load_placement_publication(connection, str(row[0]))
            )

    def record_placement_decision(
        self,
        record: PlacementDecisionRecord,
        *,
        expected_parent_etag: str,
        evaluated_at: datetime,
    ) -> None:
        """Append one decision under the same lock used by competing operators."""

        _validate_placement_decision(record)
        _validate_sha256(expected_parent_etag, "expected_parent_etag")
        now = _validate_time(evaluated_at, "evaluated_at")
        self._require_transaction_capacity(1)
        with self._write_transaction() as connection:
            publication = self._require_placement_publication(connection, record.proposal_id)
            self._placement_parent(connection, publication, evaluated_at=now)
            if (
                publication.parent_etag != expected_parent_etag
                or publication.proposal_sha256 != record.proposal_sha256
                or not publication.created_at <= record.decided_at <= now
                or record.decided_at >= publication.deadline_at
            ):
                raise CorrectionJobConflictError("placement decision binding or chronology differs")
            if connection.execute(
                "SELECT 1 FROM correction_placement_decisions "
                "WHERE proposal_id = ? OR decision_id = ?",
                (record.proposal_id, record.decision_id),
            ).fetchone():
                raise CorrectionJobConflictError("placement decision is already immutable")
            connection.execute(
                "INSERT INTO correction_placement_decisions "
                "(proposal_id, proposal_sha256, decision_id, reviewer_id, decision, decided_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record.proposal_id,
                    record.proposal_sha256,
                    record.decision_id,
                    record.reviewer_id,
                    record.decision,
                    record.decided_at.isoformat(),
                ),
            )

    def placement_decision(self, proposal_id: str) -> PlacementDecisionRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        with self._connection() as connection:
            return self._load_placement_decision(connection, proposal_id)

    def placement_claim(self, proposal_id: str) -> PlacementClaimRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT proposal_id, child_job_id, decision_id FROM correction_placement_claims "
                "WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
            return None if row is None else PlacementClaimRecord(*(str(item) for item in row))

    def placement_dispatch(self, proposal_id: str) -> PlacementDispatchRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT proposal_id, child_job_id, authorization_id, "
                "candidate_index, dispatched_at "
                "FROM correction_placement_dispatches WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
            if row is None:
                return None
            return PlacementDispatchRecord(
                str(row[0]),
                str(row[1]),
                str(row[2]),
                int(row[3]),
                _validate_time(datetime.fromisoformat(str(row[4])), "dispatched_at"),
            )

    def claim_reviewed_placement_fork(
        self,
        proposal_id: str,
        *,
        proposal_sha256: str,
        config_sha256: str,
        child_idempotency_key: str,
        evaluated_at: datetime,
    ) -> tuple[DurableCorrectionJob, bool]:
        """Atomically consume acceptance and create only its prebound child."""

        _validate_identifier(proposal_id, "proposal_id")
        _validate_identifier(child_idempotency_key, "child_idempotency_key")
        _validate_sha256(proposal_sha256, "proposal_sha256")
        _validate_sha256(config_sha256, "config_sha256")
        now = _validate_time(evaluated_at, "evaluated_at")
        # The child head, its event and immutable claim are one indivisible write.
        self._require_transaction_capacity(3)
        with self._write_transaction() as connection:
            publication = self._require_placement_publication(connection, proposal_id)
            parent = self._placement_parent(connection, publication, evaluated_at=now)
            decision = self._load_placement_decision(connection, proposal_id)
            if (
                publication.proposal_sha256 != proposal_sha256
                or publication.config_sha256 != config_sha256
                or decision is None
                or decision.decision != "accept"
                or decision.proposal_sha256 != publication.proposal_sha256
                or not publication.created_at <= decision.decided_at <= now
            ):
                raise CorrectionJobConflictError("placement acceptance does not bind this fork")
            if connection.execute(
                "SELECT 1 FROM correction_placement_claims WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone():
                raise CorrectionJobConflictError("placement acceptance is already consumed")
            key_sha256 = hashlib.sha256(child_idempotency_key.encode()).hexdigest()
            if connection.execute(
                "SELECT 1 FROM correction_jobs WHERE job_id = ? OR idempotency_key_sha256 = ?",
                (publication.child_job_id, key_sha256),
            ).fetchone():
                raise CorrectionJobConflictError("placement child or submission key already exists")
            deadline = min(publication.deadline_at, parent.deadline_at)
            etag = _job_etag(
                job_id=publication.child_job_id,
                actor_id=publication.parent_actor_id,
                request_sha256=publication.child_request_sha256,
                effective_preservation_mode=parent.effective_preservation_mode,
                preservation_mode_source=parent.preservation_mode_source,
                candidate_review_mode=parent.candidate_review_mode,
                state=CorrectionJobState.SUBMITTED,
                reason_code=None,
                candidate_index=0,
                cancel_requested=False,
                version=1,
                updated_at=now,
                deadline_at=deadline,
            )
            connection.execute(
                "INSERT INTO correction_jobs "
                "(job_id, actor_id, idempotency_key_sha256, request_sha256, state, reason_code, "
                "candidate_index, cancel_requested, version, etag, created_at, "
                "updated_at, deadline_at, effective_preservation_mode, "
                "preservation_mode_source, candidate_review_mode, auto_reference_records, "
                "vlm_backend_sharing) "
                "VALUES (?, ?, ?, ?, ?, NULL, 0, 0, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    publication.child_job_id,
                    publication.parent_actor_id,
                    key_sha256,
                    publication.child_request_sha256,
                    CorrectionJobState.SUBMITTED.value,
                    etag,
                    now.isoformat(),
                    now.isoformat(),
                    deadline.isoformat(),
                    parent.effective_preservation_mode,
                    parent.preservation_mode_source,
                    parent.candidate_review_mode,
                    AUTO_REFERENCE_RECORDS_CURRENT,
                    self._sharing_json,
                ),
            )
            connection.execute(
                "INSERT INTO correction_placement_claims (proposal_id, child_job_id, decision_id) "
                "VALUES (?, ?, ?)",
                (proposal_id, publication.child_job_id, decision.decision_id),
            )
            self._insert_event(
                connection,
                job_id=publication.child_job_id,
                from_state=None,
                to_state=CorrectionJobState.SUBMITTED,
                reason_code=None,
                occurred_at=now,
                version=1,
            )
            return self._load_job(connection, publication.child_job_id), True

    @staticmethod
    def _load_placement_publication(
        connection: sqlite3.Connection,
        proposal_id: str,
    ) -> PlacementPublicationRecord | None:
        row = connection.execute(
            "SELECT proposal_id, parent_job_id, parent_actor_id, parent_etag, "
            "proposal_artifact_id, "
            "proposal_sha256, planning_evidence_sha256, child_job_id, child_request_sha256, "
            "config_sha256, deadline_at, created_at FROM correction_placement_publications "
            "WHERE proposal_id = ?",
            (proposal_id,),
        ).fetchone()
        if row is None:
            return None
        record = PlacementPublicationRecord(
            proposal_id=str(row[0]),
            parent_job_id=str(row[1]),
            parent_actor_id=str(row[2]),
            parent_etag=str(row[3]),
            proposal_artifact_id=str(row[4]),
            proposal_sha256=str(row[5]),
            planning_evidence_sha256=str(row[6]),
            child_job_id=str(row[7]),
            child_request_sha256=str(row[8]),
            config_sha256=str(row[9]),
            deadline_at=datetime.fromisoformat(str(row[10])),
            created_at=datetime.fromisoformat(str(row[11])),
        )
        _validate_placement_publication(record)
        return record

    def _require_placement_publication(
        self,
        connection: sqlite3.Connection,
        proposal_id: str,
    ) -> PlacementPublicationRecord:
        record = self._load_placement_publication(connection, proposal_id)
        if record is None:
            raise CorrectionJobConflictError("placement proposal is not published")
        return record

    @staticmethod
    def _load_placement_decision(
        connection: sqlite3.Connection,
        proposal_id: str,
    ) -> PlacementDecisionRecord | None:
        row = connection.execute(
            "SELECT proposal_id, proposal_sha256, decision_id, reviewer_id, decision, decided_at "
            "FROM correction_placement_decisions WHERE proposal_id = ?",
            (proposal_id,),
        ).fetchone()
        if row is None:
            return None
        record = PlacementDecisionRecord(
            str(row[0]),
            str(row[1]),
            str(row[2]),
            str(row[3]),
            cast(Literal["accept", "reject"], str(row[4])),
            datetime.fromisoformat(str(row[5])),
        )
        _validate_placement_decision(record)
        return record

    def _placement_parent(
        self,
        connection: sqlite3.Connection,
        publication: PlacementPublicationRecord,
        *,
        evaluated_at: datetime,
    ) -> DurableCorrectionJob:
        # Data decoding is deliberately local and never creates execution authority.
        from image_correction.reviewed_placement import (
            PLACEMENT_PROPOSAL_MEDIA_TYPE,
            decode_proposal,
            proposal_sha256,
        )

        evaluated_at = max(evaluated_at, datetime.now(UTC))
        parent = self._load_job(connection, publication.parent_job_id)
        if (
            parent.state is not CorrectionJobState.NEEDS_REVIEW
            or parent.cancel_requested
            or parent.etag != publication.parent_etag
            or parent.actor_id != publication.parent_actor_id
            or not parent.created_at <= publication.created_at <= evaluated_at
            or not evaluated_at < publication.deadline_at <= parent.deadline_at
        ):
            raise CorrectionJobConflictError("placement parent is stale, cancelled or expired")
        row = connection.execute(
            "SELECT job_id, kind, media_type FROM correction_artifacts WHERE artifact_id = ?",
            (publication.proposal_artifact_id,),
        ).fetchone()
        if row is None or tuple(row) != (
            parent.job_id,
            CorrectionArtifactKind.PLACEMENT_PROPOSAL.value,
            PLACEMENT_PROPOSAL_MEDIA_TYPE,
        ):
            raise CorrectionJobConflictError("placement proposal artifact role or owner differs")
        payload = self._read_artifact(
            connection,
            publication.proposal_artifact_id,
            max_bytes=self.max_placement_proposal_bytes,
        )
        proposal = decode_proposal(payload, max_bytes=self.max_placement_proposal_bytes)
        if (
            proposal_sha256(proposal) != publication.proposal_sha256
            or proposal.proposal_id != publication.proposal_id
            or proposal.parent_job_id != publication.parent_job_id
            or proposal.parent_actor_id != publication.parent_actor_id
            or proposal.parent_request_sha256 != parent.request_sha256
            or proposal.planning_evidence_sha256 != publication.planning_evidence_sha256
            or proposal.child_request.request_id != publication.child_job_id
            or proposal.child_request_sha256 != publication.child_request_sha256
            or proposal.config_sha256 != publication.config_sha256
            or proposal.deadline_at != publication.deadline_at
            or proposal.created_at != publication.created_at
        ):
            raise CorrectionJobConflictError("placement publication differs from proposal payload")
        evidence = connection.execute(
            "SELECT artifact_id FROM correction_artifacts WHERE job_id = ? AND kind = ? "
            "AND sha256 = ?",
            (
                parent.job_id,
                CorrectionArtifactKind.PLANNING_EVIDENCE.value,
                publication.planning_evidence_sha256,
            ),
        ).fetchall()
        if len(evidence) != 1:
            raise CorrectionJobConflictError("placement stopped planning evidence differs")
        self.read_artifact(str(evidence[0][0]))
        return parent

    def _require_completion_proof(
        self,
        connection: sqlite3.Connection,
        publication: PlacementPublicationRecord,
        decision: PlacementDecisionRecord,
    ) -> None:
        """R3 invariant I3: either durable completion state needs the decision-bound proof.

        The exact SOURCE attestation the accept decision binds and the child lineage are
        re-resolved read-only through this transaction's own connection (no nested
        transaction), so evidence lost or corrupted after the final count can never be
        persisted as a success. Stopping states never reach this check.
        """

        from image_correction.reviewed_placement import (
            decode_proposal,
            resolve_attested_decision,
            validate_placement_child_lineage,
        )

        reader = _TransactionPlacementReader(self, connection)
        try:
            proposal = decode_proposal(
                self._read_artifact(
                    connection,
                    publication.proposal_artifact_id,
                    max_bytes=self.max_placement_proposal_bytes,
                ),
                max_bytes=self.max_placement_proposal_bytes,
            )
            validate_placement_child_lineage(reader, proposal)
            resolve_attested_decision(reader, proposal, decision)
        except (CorrectionJobStoreError, ValueError, TypeError) as error:
            raise CorrectionJobConflictError(
                "placement completion lacks its bound SOURCE attestation or lineage"
            ) from error

    def _placement_transition(
        self,
        connection: sqlite3.Connection,
        current: DurableCorrectionJob,
        to_state: CorrectionJobState,
        candidate_index: int,
        now: datetime,
    ) -> None:
        row = connection.execute(
            "SELECT proposal_id FROM correction_placement_publications WHERE child_job_id = ?",
            (current.job_id,),
        ).fetchone()
        if row is None:
            return
        publication = self._require_placement_publication(connection, str(row[0]))
        if candidate_index != 0:
            raise CorrectionJobConflictError("placement acceptance permits only candidate zero")
        # Stopping a stale or partially populated child must always remain possible.
        if to_state in {
            CorrectionJobState.FAILED,
            CorrectionJobState.CANCELLED,
            CorrectionJobState.TIMED_OUT,
            CorrectionJobState.NEEDS_REVIEW,
        }:
            return
        if current.cancel_requested or now >= current.deadline_at:
            raise CorrectionJobConflictError("placement child is cancelled or expired")
        self._placement_parent(connection, publication, evaluated_at=now)
        decision = self._load_placement_decision(connection, publication.proposal_id)
        claim = connection.execute(
            "SELECT child_job_id, decision_id FROM correction_placement_claims "
            "WHERE proposal_id = ?",
            (publication.proposal_id,),
        ).fetchone()
        if (
            decision is None
            or decision.decision != "accept"
            or decision.proposal_sha256 != publication.proposal_sha256
            or not publication.created_at <= decision.decided_at <= now
            or claim is None
            or tuple(claim) != (current.job_id, decision.decision_id)
            or current.request_sha256 != publication.child_request_sha256
            or current.actor_id != publication.parent_actor_id
            or current.deadline_at > publication.deadline_at
        ):
            raise CorrectionJobConflictError("placement child has no matching acceptance claim")
        spent = connection.execute(
            "SELECT 1 FROM correction_placement_dispatches WHERE proposal_id = ?",
            (publication.proposal_id,),
        ).fetchone()
        if spent and to_state in {
            CorrectionJobState.QUEUED,
            CorrectionJobState.PLANNING,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.CANDIDATE_RUNNING,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }:
            raise CorrectionJobConflictError("placement dispatch is spent; fallback is forbidden")
        if to_state in {CorrectionJobState.COMPLETED, CorrectionJobState.COMPLETED_UNVERIFIED}:
            self._require_completion_proof(connection, publication, decision)
            return
        if to_state is not CorrectionJobState.CANDIDATE_RUNNING:
            return
        self._require_transaction_capacity(3)
        authorizations = connection.execute(
            "SELECT authorization_id, actor_id, request_sha256, config_sha256, expires_at "
            "FROM correction_authorizations WHERE job_id = ?",
            (current.job_id,),
        ).fetchall()
        if len(authorizations) != 1:
            raise CorrectionJobConflictError(
                "placement dispatch requires one registered authorization"
            )
        authorization = authorizations[0]
        if tuple(authorization[1:4]) != (
            publication.parent_actor_id,
            publication.child_request_sha256,
            publication.config_sha256,
        ) or (
            authorization[4] is not None and now >= datetime.fromisoformat(str(authorization[4]))
        ):
            raise CorrectionJobConflictError("placement dispatch authorization is stale")
        connection.execute(
            "INSERT INTO correction_placement_dispatches "
            "(proposal_id, child_job_id, authorization_id, candidate_index, dispatched_at) "
            "VALUES (?, ?, ?, 0, ?)",
            (publication.proposal_id, current.job_id, str(authorization[0]), now.isoformat()),
        )

    def transition(
        self,
        job_id: str,
        to_state: CorrectionJobState,
        *,
        expected_etag: str,
        reason_code: str | None = None,
        candidate_index: int | None = None,
        source_deliverable_reasons: tuple[str, ...] | None = None,
        uncertified_composite: bool = False,
        best_effort: bool = False,
    ) -> DurableCorrectionJob:
        """Advance one state with ETag protection and an append-only event.

        A transition into ``completed``, ``completed_unverified`` or
        ``awaiting_candidate_review`` also binds the image the job delivers: its
        ``DELIVERABLE`` record is written in this same transaction, so a state and its
        deliverable are visible together or not at all. ``source_deliverable_reasons``
        settles a ``completed_unverified`` job with the unedited source (label
        ``not_edited``) and is legal only with the proof that the stored source is the
        one the request digest names. ``uncertified_composite`` says the caller could not
        certify the candidate's composite: the deliverable is then always the retained raw
        editor candidate (never the composite), labelled ``composite_not_certified``. A
        ``completed_unverified`` transition with it is refused unless that raw candidate is
        servable, so the job never completes without its image. ``best_effort`` settles a
        ``completed_unverified`` job with the raw candidate of a plan-less best-effort edit
        (B3b-2): it is legal only for a retained candidate whose own record names exactly one
        best-effort token, carries no composite and no ranking, and is never a pass.
        """

        _validate_identifier(job_id, "job_id")
        if not isinstance(to_state, CorrectionJobState):
            raise TypeError("to_state must be CorrectionJobState")
        _validate_sha256(expected_etag, "expected_etag")
        _validate_reason(reason_code)
        if candidate_index is not None and (
            type(candidate_index) is not int or candidate_index < 0
        ):
            raise ValueError("candidate_index must be a non-negative integer")
        if source_deliverable_reasons is not None and (
            to_state is not CorrectionJobState.COMPLETED_UNVERIFIED
            or type(source_deliverable_reasons) is not tuple
            or not source_deliverable_reasons
        ):
            raise ValueError("a source deliverable settles completed_unverified with reasons")
        if type(uncertified_composite) is not bool or (
            uncertified_composite
            and (
                source_deliverable_reasons is not None
                or to_state
                not in {
                    CorrectionJobState.COMPLETED_UNVERIFIED,
                    CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
                }
            )
        ):
            raise ValueError("an uncertified composite settles a candidate delivery or review")
        if type(best_effort) is not bool or (
            best_effort
            and (
                source_deliverable_reasons is not None
                or uncertified_composite
                or to_state is not CorrectionJobState.COMPLETED_UNVERIFIED
            )
        ):
            raise ValueError("a best-effort delivery settles completed_unverified on its own")
        self._require_transaction_capacity(2)
        plan, staged, blob = self._stage_deliverable(
            job_id,
            to_state,
            expected_etag=expected_etag,
            reason_code=reason_code,
            candidate_index=candidate_index,
            source_reasons=source_deliverable_reasons,
            uncertified_composite=uncertified_composite,
            best_effort=best_effort,
        )
        if (
            plan is None
            and (uncertified_composite or best_effort)
            and to_state is CorrectionJobState.COMPLETED_UNVERIFIED
        ):
            # Fail closed: an unverified completion that names no image is never written.
            raise CorrectionJobConflictError(
                "no servable raw candidate for an uncertified or best-effort delivery"
            )
        try:
            return self._transition_locked(
                job_id,
                to_state,
                expected_etag=expected_etag,
                reason_code=reason_code,
                candidate_index=candidate_index,
                source_deliverable=source_deliverable_reasons is not None,
                raw_unreviewed=uncertified_composite or best_effort,
                plan=plan,
                staged=staged,
                blob=blob,
            )
        except BaseException:
            if staged is not None and staged.target_created:
                # A refused or rolled-back transition leaves no unreferenced deliverable blob.
                with suppress(CorrectionJobStoreError):
                    self._unlink_artifact_if_owned(staged.target, staged.staging_identity)
            raise

    def finalize_submission(
        self, submitted: DurableCorrectionJob, *, idempotency_key: str, from_queue: bool = False
    ) -> DurableCorrectionJob:
        """Queue a fully stored submission or return the same job after another caller queued it.

        ``from_queue``: the job was created with a queue claim, so its key is actor-scoped."""

        _validate_identifier(submitted.job_id, "job_id")
        _validate_sha256(submitted.etag, "expected_etag")
        _validate_identifier(idempotency_key, "idempotency_key")
        if submitted.state is not CorrectionJobState.SUBMITTED:
            raise CorrectionJobConflictError("submission was not pending")
        self._require_transaction_capacity(2)
        key_sha256 = (
            _queued_key_sha256(submitted.actor_id, idempotency_key)
            if from_queue
            else hashlib.sha256(idempotency_key.encode()).hexdigest()
        )
        return self._transition_locked(
            submitted.job_id,
            CorrectionJobState.QUEUED,
            expected_etag=submitted.etag,
            submission=(submitted, key_sha256),
        )

    def _transition_locked(
        self,
        job_id: str,
        to_state: CorrectionJobState,
        *,
        expected_etag: str,
        reason_code: str | None = None,
        candidate_index: int | None = None,
        source_deliverable: bool = False,
        raw_unreviewed: bool = False,
        plan: _DeliverablePlan | None = None,
        staged: _StagedArtifact | None = None,
        blob: bytes | None = None,
        submission: tuple[DurableCorrectionJob, str] | None = None,
        recover_submission: bool = False,
    ) -> DurableCorrectionJob:
        with self._write_transaction() as connection:
            current = self._load_job(connection, job_id)
            if submission is not None and self._submission_already_queued(
                connection, current, *submission
            ):
                return current
            if current.etag != expected_etag:
                raise CorrectionJobConflictError("correction job ETag is stale")
            if recover_submission:
                try:
                    complete = self._submitted_inputs_complete(connection, current)
                except CorrectionJobIntegrityError:
                    to_state = CorrectionJobState.FAILED
                    reason_code = "submission_integrity_invalid"
                else:
                    to_state = CorrectionJobState.QUEUED if complete else CorrectionJobState.FAILED
                    reason_code = (
                        "submission_recovered" if complete else "incomplete_submission_recovered"
                    )
            if to_state in {
                CorrectionJobState.COMPLETED,
                CorrectionJobState.COMPLETED_UNVERIFIED,
            } and self._auto_reference_purge_marked(connection, job_id):
                # Acceptance and revocation serialize in the same write transaction.
                to_state = CorrectionJobState.FAILED
                reason_code = "auto_reference_authority_revoked"
                plan = None
            automatic = current.candidate_review_mode == "automatic"
            if (
                automatic
                and to_state in _AUTOMATIC_FORBIDDEN_TARGETS
                and not (
                    _is_placement_replan_rest(current.state, to_state, reason_code, candidate_index)
                )
            ):
                raise CorrectionJobConflictError(
                    f"an automatic job cannot enter {to_state.value}; it settles directly"
                )
            allowed = _ALLOWED_TRANSITIONS.get(current.state, frozenset())
            if automatic:
                allowed = allowed | _AUTOMATIC_EXTRA_TRANSITIONS.get(current.state, frozenset())
                allowed = allowed | _AUTOMATIC_QUEUE_TRANSITIONS.get(current.state, frozenset())
            if source_deliverable and current.state in _SOURCE_DELIVERABLE_FROM:
                # The unedited source ends the job from any state that has no candidate yet.
                allowed = allowed | {CorrectionJobState.COMPLETED_UNVERIFIED}
            if to_state not in allowed:
                raise CorrectionJobConflictError(
                    f"cannot transition correction job from {current.state.value} "
                    f"to {to_state.value}"
                )
            if to_state is CorrectionJobState.CANDIDATE_QUEUED:
                records = connection.execute(
                    "SELECT COUNT(*) FROM correction_artifacts WHERE job_id = ? AND kind = ?",
                    (job_id, CorrectionArtifactKind.UNPLANNED_DISPATCH.value),
                ).fetchone()[0]
                if _unplanned_queue_mismatch(current.state, to_state, reason_code, int(records)):
                    raise CorrectionJobConflictError(
                        "a plan-less dispatch is queued only from planning with its one record"
                    )
            next_index = current.candidate_index if candidate_index is None else candidate_index
            if (
                automatic
                and to_state is CorrectionJobState.COMPLETED_UNVERIFIED
                and not source_deliverable
            ):
                # Safety-bound: an unverified delivery needs a retained, reviewable candidate
                # from a production-eligible route; otherwise the settler ends the job failed.
                # An uncertified-composite raw delivery is not reviewable by design (its
                # composite failed), so only its route eligibility is required here; the
                # deliverable plan already proved the raw candidate and its unfailed technical
                # report.
                retained = connection.execute(
                    "SELECT reviewable, production_eligible, evaluation_only "
                    "FROM correction_candidates WHERE job_id = ? AND ordinal = ?",
                    (job_id, next_index),
                ).fetchone()
                if (
                    retained is None
                    or tuple(retained)[1:] != (1, 0)
                    or (not retained[0] and not raw_unreviewed)
                ):
                    raise CorrectionJobConflictError(
                        "completed_unverified needs a retained reviewable production candidate"
                    )
            now = datetime.now(UTC)
            self._placement_transition(connection, current, to_state, next_index, now)
            version = current.version + 1
            etag = _job_etag(
                job_id=job_id,
                actor_id=current.actor_id,
                request_sha256=current.request_sha256,
                effective_preservation_mode=current.effective_preservation_mode,
                preservation_mode_source=current.preservation_mode_source,
                candidate_review_mode=current.candidate_review_mode,
                state=to_state,
                reason_code=reason_code,
                candidate_index=next_index,
                cancel_requested=current.cancel_requested,
                version=version,
                updated_at=now,
                deadline_at=current.deadline_at,
            )
            changed = connection.execute(
                """
                UPDATE correction_jobs
                SET state = ?, reason_code = ?, candidate_index = ?, version = ?,
                    etag = ?, updated_at = ?
                WHERE job_id = ? AND etag = ?
                """,
                (
                    to_state.value,
                    reason_code,
                    next_index,
                    version,
                    etag,
                    now.isoformat(),
                    job_id,
                    expected_etag,
                ),
            ).rowcount
            if changed != 1:
                raise CorrectionJobConflictError("correction job changed concurrently")
            self._insert_event(
                connection,
                job_id=job_id,
                from_state=current.state,
                to_state=to_state,
                reason_code=reason_code,
                occurred_at=now,
                version=version,
            )
            if plan is not None:
                if staged is None or blob is None:
                    raise CorrectionJobStoreError("deliverable plan lacks its staged record")
                self._verify_deliverable_plan(connection, job_id, plan)
                self._insert_staged_artifact(
                    connection,
                    job_id,
                    CorrectionArtifactKind.DELIVERABLE,
                    DELIVERABLE_MEDIA_TYPE,
                    blob,
                    staged,
                )
            updated = self._load_job(connection, job_id)
        if to_state.is_terminal:
            # T11: the job ended, so its automatic reference images go now. The
            # committed transition stands whatever the purge outcome.
            self._purge_auto_references_at_job_end(job_id)
        return updated

    def _stage_deliverable(
        self,
        job_id: str,
        to_state: CorrectionJobState,
        *,
        expected_etag: str,
        reason_code: str | None,
        candidate_index: int | None,
        source_reasons: tuple[str, ...] | None,
        uncertified_composite: bool,
        best_effort: bool = False,
    ) -> tuple[_DeliverablePlan | None, _StagedArtifact | None, bytes | None]:
        """Derive and stage the deliverable of one transition before its write transaction.

        The ETag the caller holds fixes the job version and candidate cursor, and every input
        read here is immutable evidence, so the plan stays valid for the transaction that
        re-checks that ETag. A state with no derivable image gets no record.
        """

        if to_state not in _LABEL_STATES:
            return None, None, None
        current = self.get_job(job_id)
        if current is None:
            return None, None, None
        if current.etag != expected_etag:
            raise CorrectionJobConflictError("correction job ETag is stale")
        next_index = current.candidate_index if candidate_index is None else candidate_index
        plan = self._plan_deliverable(
            current,
            to_state,
            reason_code,
            next_index,
            source_reasons,
            uncertified_composite=uncertified_composite,
            best_effort=best_effort,
        )
        if plan is None:
            return None, None, None
        self._require_transaction_capacity(3)
        blob = json.dumps(
            {
                "schema": _DELIVERABLE_SCHEMA,
                "job_id": job_id,
                "state": to_state.value,
                "transition_version": current.version + 1,
                "candidate_index": plan.candidate_index,
                "kind": plan.kind,
                "artifact_id": plan.artifact_id,
                "sha256": plan.sha256,
                **plan.label.record(),
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return plan, self._stage_artifact(job_id, CorrectionArtifactKind.DELIVERABLE, blob), blob

    def _plan_deliverable(
        self,
        current: DurableCorrectionJob,
        to_state: CorrectionJobState,
        reason_code: str | None,
        next_index: int,
        source_reasons: tuple[str, ...] | None,
        *,
        uncertified_composite: bool = False,
        best_effort: bool = False,
    ) -> _DeliverablePlan | None:
        explicit = source_reasons is not None
        if current.cancel_requested:
            # A cancelled job never delivers an image; an explicit source delivery refuses.
            if explicit:
                raise CorrectionJobConflictError("a cancelled job delivers no image")
            return None
        if explicit or (
            current.state is CorrectionJobState.PLANNING
            and to_state is CorrectionJobState.COMPLETED
        ):
            # Planning concluded without an edit: the source is the deliverable.
            try:
                return self._plan_source_deliverable(current, to_state, reason_code, source_reasons)
            except CorrectionJobConflictError:
                if explicit:
                    raise
                return None
        return self._plan_candidate_deliverable(
            current,
            to_state,
            reason_code,
            next_index,
            uncertified_composite=uncertified_composite,
            best_effort=best_effort,
        )

    def _plan_source_deliverable(
        self,
        current: DurableCorrectionJob,
        to_state: CorrectionJobState,
        reason_code: str | None,
        source_reasons: tuple[str, ...] | None,
    ) -> _DeliverablePlan:
        """Prove the stored source is the one the request digest names, then plan it."""

        if self.candidates_for_job(current.job_id):
            # A retained candidate (also after a rejected review) has its own deliverable.
            raise CorrectionJobConflictError(
                "a job with a retained candidate cannot deliver its source"
            )
        artifacts = self.artifacts_for_job(current.job_id)
        inputs = {
            kind: [item for item in artifacts if item.kind is kind] for kind in _REQUEST_INPUT_KINDS
        }
        requests = inputs[CorrectionArtifactKind.REQUEST]
        sources = inputs[CorrectionArtifactKind.SOURCE_IMAGE]
        bundles = inputs[CorrectionArtifactKind.REFERENCE_BUNDLE]
        masks = inputs[CorrectionArtifactKind.USER_MASK]
        if len(requests) != 1 or len(sources) != 1 or len(bundles) > 1 or len(masks) > 1:
            raise CorrectionJobConflictError("source deliverable lacks its request inputs")
        source_bytes = self.read_artifact(sources[0].artifact_id)
        digest = correction_request_digest(
            self.read_artifact(requests[0].artifact_id),
            source_bytes,
            self.read_artifact(bundles[0].artifact_id) if bundles else b"",
            self.read_artifact(masks[0].artifact_id) if masks else b"",
        )
        source_sha256 = hashlib.sha256(source_bytes).hexdigest()
        if digest != current.request_sha256 or source_sha256 != sources[0].sha256:
            raise CorrectionJobConflictError("stored source does not match the request digest")
        label = edit_label_for(
            _LABEL_STATES[to_state],
            reason_code=reason_code,
            defect_reasons=() if source_reasons is None else source_reasons,
            source_unedited=source_reasons is not None,
        )
        return _DeliverablePlan(
            kind=DELIVERABLE_KIND_SOURCE,
            artifact_id=sources[0].artifact_id,
            sha256=source_sha256,
            label=label,
            candidate_index=current.candidate_index,
            proof_rows=frozenset(
                (item.kind.value, item.sha256) for items in inputs.values() for item in items
            ),
        )

    def _plan_candidate_deliverable(
        self,
        current: DurableCorrectionJob,
        to_state: CorrectionJobState,
        reason_code: str | None,
        next_index: int,
        *,
        uncertified_composite: bool = False,
        best_effort: bool = False,
    ) -> _DeliverablePlan | None:
        """Plan the retained candidate at the cursor; None when it has no servable image.

        With ``uncertified_composite`` the raw editor candidate is delivered and never the
        composite. A ``completed_unverified`` delivery of this kind may name a candidate that
        was never human-reviewable (its composite failed), so it instead needs a hash-bound
        report whose raw technical verification did not fail for exactly the raw bytes served.
        ``best_effort`` is the same raw delivery for a plan-less edit: the candidate's own record
        must name exactly one best-effort token, which is the label's defect reason (no ranking
        exists, and the technical report proves only the decoded bytes, so it is never a pass).
        """

        from image_correction.automatic_review import AutomaticReviewError, read_ranking

        record = next(
            (
                item
                for item in self.candidates_for_job(current.job_id)
                if item.ordinal == next_index
            ),
            None,
        )
        raw_unreviewed = (
            uncertified_composite or best_effort
        ) and to_state is CorrectionJobState.COMPLETED_UNVERIFIED
        effort_tokens = tuple(
            item
            for item in (() if record is None else record.reason_codes)
            if item in BEST_EFFORT_TOKENS
        )
        if effort_tokens and not best_effort:
            # Safety-bound, fail closed: a record that names a best-effort token is a plan-less
            # result that no plan, ranking or human accept ever checked. Its only legal delivery
            # is the best-effort transition below, so any other label state refuses (refusing
            # beats demoting: no ordinary path can then serve it under a label that assumes a
            # plan, and a refused automatic settle ends the job failed with no image).
            raise CorrectionJobConflictError(
                "a best-effort candidate is delivered only by a best-effort transition"
            )
        if best_effort and (
            len(effort_tokens) != 1 or current.candidate_review_mode != "automatic"
        ):
            # A plan-less result is delivered only by an automatic job, and only when its own
            # candidate record names exactly one best-effort token.
            return None
        unplanned_tokens = tuple(
            item
            for item in (() if record is None else record.reason_codes)
            if item in UNPLANNED_DISPATCH_TOKENS
        )
        if unplanned_tokens and (
            unplanned_tokens != (reason_code,)
            or raw_unreviewed
            or to_state is not CorrectionJobState.COMPLETED_UNVERIFIED
            or current.candidate_review_mode != "automatic"
        ):
            # Safety-bound (decision 1050 path B), fail closed as above: a plan-less dispatch is
            # delivered only as unverified, by its own gate reason, and never raw in place of a
            # composite.
            raise CorrectionJobConflictError(
                "a plan-less dispatch candidate is delivered only by its own unverified exit"
            )
        if record is None or not (
            (record.reviewable or raw_unreviewed)
            and record.production_eligible
            and not record.evaluation_only
        ):
            return None
        try:
            report = self.read_artifact(record.result_artifact_id)
            if hashlib.sha256(report).hexdigest() != record.result_sha256:
                return None
            summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
        except (CorrectionJobStoreError, OSError, ValueError, TypeError):
            return None
        if not isinstance(summary, dict) or summary.get("job_id") != current.job_id:
            return None
        artifacts = {item.artifact_id: item for item in self.artifacts_for_job(current.job_id)}
        restoration_defects: tuple[str, ...] = ()
        restoration_skip_reason = None
        replay = summary.get("replay_key")
        if (
            isinstance(replay, dict)
            and replay.get("keep_unchanged") is not None
            and summary.get("keep_unchanged") is None
            and not uncertified_composite
        ):
            return None
        # The composite final is delivered only when the stored report proves zero outside
        # mismatch; otherwise the raw editor candidate is, never the composite.
        composite = (
            None
            if uncertified_composite or best_effort
            else _certified_composite(summary, artifacts)
        )
        certified = not uncertified_composite and (
            composite is not None or not isinstance(summary.get("composite"), dict)
        )
        if unplanned_tokens and not certified:
            # The raw candidate of a composite route may change pixels outside the user's mask.
            return None
        raw = artifacts.get(record.raw_candidate_artifact_id or "")
        bound = self._bound_delivery(summary, raw, artifacts, composite)
        if bound is None:
            return None
        artifact, restoration = bound
        if composite is not None:
            kind = DELIVERABLE_KIND_COMPOSITE
        elif raw is None or raw.kind is not CorrectionArtifactKind.RAW_CANDIDATE:
            return None
        elif restoration is not None:
            restoration_defects = restoration.blocking_reasons
            restoration_skip_reason = restoration.delivery_skip_reason
            kind = DELIVERABLE_KIND_RAW if artifact is raw else DELIVERABLE_KIND_RESTORED
        else:
            if raw_unreviewed and not _raw_candidate_structurally_verified(
                summary, raw, _stored_source_sha256(artifacts.values())
            ):
                return None
            kind = DELIVERABLE_KIND_RAW
        violated: tuple[str, ...] = ()
        defects: tuple[str, ...] = ()
        ranked = False
        if best_effort:
            # No plan means no ranking: the token is the whole defect record, and no unmet
            # list exists to be missing, so none is claimed as unavailable.
            defects = effort_tokens
            ranked = True
        elif to_state is not CorrectionJobState.AWAITING_CANDIDATE_REVIEW:
            try:
                ranking = read_ranking(self, record)
            except (AutomaticReviewError, CorrectionJobStoreError, OSError, ValueError, TypeError):
                pass
            else:
                ranked = True
                violated = ranking.violated_requirement_ids
                defects = tuple(
                    item for item in ranking.defect_reasons if REASON_TOKEN.fullmatch(item)
                )
        if REASON_OUT_OF_REGION_DROPPED in record.reason_codes and (
            REASON_OUT_OF_REGION_DROPPED not in defects
        ):
            # B4a: a reviewed edit was left out as outside the mask, so the result is never a
            # pass, whatever a later review or verifier says. The dropped requirement itself
            # stays in the ranking's violated list.
            defects = (*defects, REASON_OUT_OF_REGION_DROPPED)
        # A pass needs no list; an unverified delivery without a readable report cannot name
        # what is unmet, and says so instead of implying nothing is.
        unmet_available = ranked or to_state is not CorrectionJobState.COMPLETED_UNVERIFIED
        if len(violated) > MAX_UNMET_REQUIREMENTS:
            violated, unmet_available = (), False
        # Safety-bound: a report written with frozen registries (always in automatic mode) must
        # rank. If it does not, the completed job keeps its state but is never a pass. A
        # human-gated report carries no registries by design, so the human decision stands.
        ranking_expected = (
            current.candidate_review_mode == "automatic"
            or summary.get("frozen_registries") is not None
        )
        label = edit_label_for(
            _LABEL_STATES[to_state],
            reason_code=reason_code,
            defect_reasons=tuple(dict.fromkeys((*defects, *restoration_defects))),
            violated_requirement_ids=violated,
            unmet_list_available=unmet_available,
            composite_certified=certified,
            report_readable=ranked
            or not (to_state is CorrectionJobState.COMPLETED and ranking_expected),
            # Decisions 384, 397: provenance recorded with the candidate when it was stored,
            # so no terminal path (automatic, review accept, legacy mode) can turn a soft
            # guide into a pass.
            soft_guide_mask=REASON_USER_MASK_SOFT_GUIDE in record.reason_codes,
        )
        if restoration_skip_reason is not None:
            label = replace(label, restoration_skip_reason=restoration_skip_reason)
        return _DeliverablePlan(
            kind=kind,
            artifact_id=artifact.artifact_id,
            sha256=artifact.sha256,
            label=label,
            candidate_index=record.ordinal,
            require_reviewable=not raw_unreviewed,
        )

    def _verify_deliverable_plan(
        self, connection: sqlite3.Connection, job_id: str, plan: _DeliverablePlan
    ) -> None:
        """Re-check, inside the write transaction, the rows the plan was derived from."""

        image = connection.execute(
            "SELECT job_id, kind, sha256 FROM correction_artifacts WHERE artifact_id = ?",
            (plan.artifact_id,),
        ).fetchone()
        if image is None or tuple(image) != (
            job_id,
            _DELIVERABLE_IMAGE_KINDS[plan.kind].value,
            plan.sha256,
        ):
            raise CorrectionJobConflictError("deliverable image artifact changed before commit")
        if plan.kind == DELIVERABLE_KIND_SOURCE:
            marks = ", ".join("?" for _ in _REQUEST_INPUT_KINDS)
            rows = connection.execute(
                "SELECT kind, sha256 FROM correction_artifacts "
                f"WHERE job_id = ? AND kind IN ({marks})",
                (job_id, *(kind.value for kind in _REQUEST_INPUT_KINDS)),
            ).fetchall()
            if frozenset((str(kind), str(sha)) for kind, sha in rows) != plan.proof_rows or len(
                rows
            ) != len(plan.proof_rows):
                raise CorrectionJobConflictError("source deliverable proof changed before commit")
            if connection.execute(
                "SELECT 1 FROM correction_candidates WHERE job_id = ? LIMIT 1", (job_id,)
            ).fetchone():
                raise CorrectionJobConflictError("a candidate was retained before commit")
            return
        retained = connection.execute(
            "SELECT reviewable, production_eligible, evaluation_only "
            "FROM correction_candidates WHERE job_id = ? AND ordinal = ?",
            (job_id, plan.candidate_index),
        ).fetchone()
        if (
            retained is None
            or tuple(retained)[1:] != (1, 0)
            or (plan.require_reviewable and not retained[0])
        ):
            raise CorrectionJobConflictError("deliverable candidate changed before commit")

    def current_deliverable(self, job_id: str) -> DurableDeliverable | None:
        """The deliverable the job's current state wrote, or None when it has none.

        A record counts only if it was written by the latest state-changing transition and
        still names the job's state and candidate, so a record of an earlier state (a parked
        candidate that was later rejected) is never served for a job that has since moved on.
        """

        _validate_identifier(job_id, "job_id")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM correction_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            job = self._load_job(connection, job_id)
            if job.state not in _LABEL_STATES:
                return None
            latest = connection.execute(
                "SELECT MAX(job_version) FROM correction_events "
                "WHERE job_id = ? AND (from_state IS NULL OR from_state != to_state)",
                (job_id,),
            ).fetchone()
            records = [
                item
                for item in self._artifacts_for_job(connection, job_id)
                if item.kind is CorrectionArtifactKind.DELIVERABLE
            ]
        found: list[DurableDeliverable] = []
        for record in records:
            if record.size_bytes > _DELIVERABLE_MAX_BYTES:
                raise CorrectionJobIntegrityError("deliverable record exceeds its bound")
            parsed = _parse_deliverable(record, self._read_artifact_record(record))
            if (
                parsed.job_id == job_id
                and parsed.state is job.state
                and parsed.candidate_index == job.candidate_index
                and latest is not None
                and parsed.transition_version == latest[0]
            ):
                found.append(parsed)
        if len(found) > 1:
            raise CorrectionJobIntegrityError("deliverable record is ambiguous")
        return found[0] if found else None

    def _stored_restore_choice(self, artifacts: Mapping[str, CorrectionArtifactRecord]) -> object:
        """The restore choice of the job's stored request, None when it made none."""

        request = next(
            (item for item in artifacts.values() if item.kind is CorrectionArtifactKind.REQUEST),
            None,
        )
        if request is None:
            return None
        submitted = loads_bounded(
            self.read_artifact(request.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
        return submitted["policy"].get("keep_unchanged")

    def _bound_delivery(
        self,
        summary: dict[str, Any],
        raw: CorrectionArtifactRecord | None,
        artifacts: dict[str, CorrectionArtifactRecord],
        composite: CorrectionArtifactRecord | None,
    ) -> tuple[CorrectionArtifactRecord, KeepUnchangedEvidence | None] | None:
        """The one picture a report delivers, with its restore record; None if parts disagree.

        Store write, store read, details and candidate integrity all use this binding.
        ``composite`` is the composite to deliver, None for the raw or the restored picture. A
        choice the edit's route refuses (``edit_delivery``) has no delivery, so a composite is
        never served for a request, a replay or a record that says Off.
        """

        from image_correction.deterministic_composite import PreservationStrategyName
        from image_correction.keep_unchanged import edit_delivery

        recorded, key = summary.get("keep_unchanged"), summary.get("replay_key")
        composited = summary.get("composite") is not None
        try:
            choices = (
                self._stored_restore_choice(artifacts),
                key.get("keep_unchanged_requested") if isinstance(key, dict) else None,
                recorded.get("requested") if isinstance(recorded, dict) else None,
            )
        except (CorrectionJobStoreError, OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
        refusal = edit_delivery(
            composite_route=composited
            or summary.get("preservation_strategy")
            == PreservationStrategyName.DETERMINISTIC_COMPOSITE.value,
            has_user_mask=any(
                item.kind is CorrectionArtifactKind.USER_MASK for item in artifacts.values()
            ),
            # A composite route composites every edit but a whole-picture one.
            whole_picture=not composited,
            requested=False if any(item is False for item in choices) else None,
        ).refusal
        if refusal is not None:
            return None
        if recorded is not None and (composite is not None or not composited):
            if raw is None:
                return None
            return self._bound_restoration(summary, raw, artifacts, composite)
        picture = raw if composite is None else composite
        return None if picture is None else (picture, None)

    def _bound_restoration(
        self,
        summary: dict[str, Any],
        raw: CorrectionArtifactRecord,
        artifacts: dict[str, CorrectionArtifactRecord],
        composite: CorrectionArtifactRecord | None,
    ) -> tuple[CorrectionArtifactRecord, KeepUnchangedEvidence] | None:
        """The delivered picture of a report with a restore record, bound to that record."""

        from image_correction.keep_unchanged import SKIP_COMPOSITE, KeepUnchangedEvidence

        try:
            evidence = KeepUnchangedEvidence.model_validate(summary["keep_unchanged"])
            key = summary["replay_key"]
            technical = summary["technical_report"]
            if (
                raw.kind is not CorrectionArtifactKind.RAW_CANDIDATE
                or summary.get("job_id") != raw.job_id
                or evidence.settings.model_dump(mode="json") != key.get("keep_unchanged")
                or evidence.global_edit is not key.get("keep_unchanged_global_edit")
                or evidence.requested is not key.get("keep_unchanged_requested")
                or (
                    evidence.delivery_skip_reason is not None
                    and REASON_TOKEN.fullmatch(evidence.delivery_skip_reason) is None
                )
                or evidence.raw_sha256 != raw.sha256
                or evidence.raw_technical_report.candidate_sha256 != raw.sha256
                or evidence.raw_technical_report.outcome.value == "failed"
                or summary["candidate"]["sha256"] != raw.sha256
                or technical["candidate_sha256"] != evidence.final_sha256
                or technical["outcome"] not in {"passed", "needs_review", "not_completed"}
            ):
                return None
            if composite is not None:
                # The technical source may be the previous pass or a resized canvas, which the
                # composite provenance binds.
                provenance = summary["composite"]["provenance"]
                if (
                    evidence.skip_reason != SKIP_COMPOSITE
                    or evidence.final_sha256 != composite.sha256
                    or evidence.final_sha256 != provenance["final_sha256"]
                    or evidence.raw_sha256 != provenance["raw_candidate_sha256"]
                    or evidence.source_sha256 != provenance["source_sha256"]
                ):
                    return None
            elif (
                # A record that names a composite needs one. Older records (no ``effective``)
                # named it for a whole-picture edit too.
                (evidence.effective is not None and evidence.skip_reason == SKIP_COMPOSITE)
                or technical["source_sha256"] != _stored_source_sha256(artifacts.values())
                or evidence.raw_technical_report.source_sha256
                not in {evidence.source_sha256, technical["source_sha256"]}
            ):
                return None
            source = next(
                item
                for item in artifacts.values()
                if item.sha256 == evidence.source_sha256
                and item.kind
                in {
                    CorrectionArtifactKind.SOURCE_IMAGE,
                    CorrectionArtifactKind.RAW_CANDIDATE,
                    CorrectionArtifactKind.RESTORED_CANDIDATE,
                    # A whole-picture round that follows a composited one starts from it.
                    CorrectionArtifactKind.COMPOSITE_CANDIDATE,
                }
            )
            masks = tuple(
                item for item in artifacts.values() if item.kind is CorrectionArtifactKind.USER_MASK
            )
            if tuple(item.sha256 for item in masks) != (
                () if evidence.user_mask_sha256 is None else (evidence.user_mask_sha256,)
            ):
                return None
            if masks:
                self.read_artifact(masks[0].artifact_id)
            self.read_artifact(source.artifact_id)
            self.read_artifact(raw.artifact_id)
            if (
                evidence.effective is not None
                and self._stored_restore_choice(artifacts) is not evidence.requested
            ):
                return None
            if composite is not None:
                self.read_artifact(composite.artifact_id)
                return composite, evidence
            if evidence.final_sha256 == raw.sha256:
                return raw, evidence
            if evidence.skip_reason is not None:
                return None
            final = next(
                item
                for item in artifacts.values()
                if item.kind is CorrectionArtifactKind.RESTORED_CANDIDATE
                and item.sha256 == evidence.final_sha256
            )
            self.read_artifact(final.artifact_id)
            return final, evidence
        except (
            CorrectionJobStoreError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            StopIteration,
        ):
            return None

    def _served_restoration(self, deliverable: DurableDeliverable) -> KeepUnchangedEvidence | None:
        """The restore record of a deliverable, None without one; a broken binding raises."""

        if deliverable.kind == DELIVERABLE_KIND_SOURCE:
            return None
        job_id = deliverable.job_id
        record = next(
            (
                item
                for item in self.candidates_for_job(job_id)
                if item.ordinal == deliverable.candidate_index
            ),
            None,
        )
        if record is None:
            raise CorrectionJobIntegrityError("deliverable lacks its candidate record")
        report = self.read_artifact(record.result_artifact_id)
        if hashlib.sha256(report).hexdigest() != record.result_sha256:
            raise CorrectionJobIntegrityError("deliverable report digest differs")
        summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(summary, dict) or summary.get("job_id") != job_id:
            raise CorrectionJobIntegrityError("deliverable report job differs")
        artifacts = {item.artifact_id: item for item in self.artifacts_for_job(job_id)}
        composite = None
        if deliverable.kind == DELIVERABLE_KIND_COMPOSITE:
            composite = _certified_composite(summary, artifacts)
            if composite is None:
                raise CorrectionJobIntegrityError("composite deliverable evidence differs")
        bound = self._bound_delivery(
            summary, artifacts.get(record.raw_candidate_artifact_id or ""), artifacts, composite
        )
        if bound is None or bound[0].artifact_id != deliverable.artifact_id:
            raise CorrectionJobIntegrityError("deliverable evidence differs")
        evidence = bound[1]
        skip = None if evidence is None or composite is not None else evidence.delivery_skip_reason
        if skip != deliverable.label.restoration_skip_reason or (
            evidence is not None and deliverable.label.is_pass and evidence.blocking_reasons
        ):
            raise CorrectionJobIntegrityError("restored deliverable evidence differs")
        return evidence

    def delivered_restoration(self, job_id: str) -> KeepUnchangedEvidence | None:
        """What the restore step did to the picture served now, by the binding that serves it."""

        deliverable = self.current_deliverable(job_id)
        return None if deliverable is None else self._served_restoration(deliverable)

    def read_deliverable(self, job_id: str) -> tuple[DurableDeliverable, bytes] | None:
        """The current deliverable with its bytes, re-hashed against the recorded sha256."""

        deliverable = self.current_deliverable(job_id)
        if deliverable is None:
            return None
        data = self.read_artifact(deliverable.artifact_id)
        if hashlib.sha256(data).hexdigest() != deliverable.sha256:
            raise CorrectionJobIntegrityError("deliverable bytes do not match the recorded sha256")
        self._served_restoration(deliverable)
        return deliverable, data

    def request_cancel(
        self,
        job_id: str,
        *,
        expected_etag: str,
    ) -> DurableCorrectionJob:
        """Durably request cancellation without claiming physical work already stopped."""

        _validate_identifier(job_id, "job_id")
        _validate_sha256(expected_etag, "expected_etag")
        self._require_transaction_capacity(2)
        with self._write_transaction() as connection:
            current = self._load_job(connection, job_id)
            if current.etag != expected_etag:
                raise CorrectionJobConflictError("correction job ETag is stale")
            if current.state.is_terminal and not (
                current.state is CorrectionJobState.NEEDS_REVIEW
                and connection.execute(
                    "SELECT 1 FROM correction_placement_publications WHERE parent_job_id = ?",
                    (job_id,),
                ).fetchone()
            ):
                return current
            if current.cancel_requested:
                return current
            now = datetime.now(UTC)
            version = current.version + 1
            etag = _job_etag(
                job_id=job_id,
                actor_id=current.actor_id,
                request_sha256=current.request_sha256,
                effective_preservation_mode=current.effective_preservation_mode,
                preservation_mode_source=current.preservation_mode_source,
                candidate_review_mode=current.candidate_review_mode,
                state=current.state,
                reason_code=current.reason_code,
                candidate_index=current.candidate_index,
                cancel_requested=True,
                version=version,
                updated_at=now,
                deadline_at=current.deadline_at,
            )
            connection.execute(
                """
                UPDATE correction_jobs
                SET cancel_requested = 1, version = ?, etag = ?, updated_at = ?
                WHERE job_id = ? AND etag = ?
                """,
                (version, etag, now.isoformat(), job_id, expected_etag),
            )
            self._insert_event(
                connection,
                job_id=job_id,
                from_state=current.state,
                to_state=current.state,
                reason_code="cancellation_requested",
                occurred_at=now,
                version=version,
            )
            return self._load_job(connection, job_id)

    def add_artifact(
        self,
        job_id: str,
        kind: CorrectionArtifactKind,
        media_type: str,
        data: bytes,
    ) -> tuple[CorrectionArtifactRecord, bool]:
        """Write one content-addressed artifact and register immutable metadata."""

        _validate_identifier(job_id, "job_id")
        if not isinstance(kind, CorrectionArtifactKind):
            raise TypeError("artifact kind is invalid")
        if not isinstance(media_type, str) or not 1 <= len(media_type) <= 256:
            raise ValueError("artifact media type is invalid")
        if type(data) is not bytes or not data:
            raise ValueError("artifact data must be non-empty immutable bytes")
        if kind is CorrectionArtifactKind.PLACEMENT_PROPOSAL:
            from image_correction.reviewed_placement import (
                PLACEMENT_PROPOSAL_MEDIA_TYPE,
                decode_proposal,
            )

            if media_type != PLACEMENT_PROPOSAL_MEDIA_TYPE:
                raise CorrectionJobConflictError("placement proposal media type differs")
            decode_proposal(data, max_bytes=self.max_placement_proposal_bytes)
        elif kind in {
            CorrectionArtifactKind.PLACEMENT_ATTESTATION,
            CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION,
        }:
            from image_correction.reviewed_placement import decode_attestation_record

            # Strict canonical decoding only; binding is checked by its consumers.
            decode_attestation_record(kind.value, media_type, data)
        self._require_transaction_capacity(1)
        staged = self._stage_artifact(job_id, kind, data)
        with self._write_transaction() as connection:
            return self._insert_staged_artifact(connection, job_id, kind, media_type, data, staged)

    def _stage_artifact(
        self, job_id: str, kind: CorrectionArtifactKind, data: bytes
    ) -> _StagedArtifact:
        """Publish one content-addressed blob without replacing a name; no metadata row yet."""

        digest = hashlib.sha256(data).hexdigest()
        identity_digest = hashlib.sha256(f"{job_id}\0{kind.value}\0{digest}".encode()).hexdigest()
        artifact_id = f"artifact-{identity_digest[:24]}"
        relative_path = f"{job_id}/{kind.value}-{digest}.blob"
        artifact_directory = self._validated_artifact_directory(job_id, create=True)
        target = artifact_directory / f"{kind.value}-{digest}.blob"
        staging = self._artifact_root / f".{artifact_id}.{uuid4().hex}.tmp"
        staging_identity: os.stat_result | None = None
        target_created = False
        try:
            self._validate_artifact_root()
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0)
            )
            descriptor = os.open(staging, flags, 0o600)
            try:
                opened = os.fstat(descriptor)
                self._validate_artifact_root()
                if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(
                    opened,
                    staging.lstat(),
                ):
                    raise CorrectionJobStoreError(
                        "correction artifact staging path changed during its write"
                    )
                with os.fdopen(descriptor, "wb", closefd=False) as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(descriptor)
                finished = os.fstat(descriptor)
                if (
                    not stat.S_ISREG(finished.st_mode)
                    or finished.st_size != len(data)
                    or not os.path.samestat(opened, finished)
                ):
                    raise CorrectionJobStoreError(
                        "correction artifact staging identity changed during its write"
                    )
                staging_identity = finished
            finally:
                os.close(descriptor)
            assert staging_identity is not None
            # Publication never replaces a name (R3-STORE-1). A concurrent writer of the
            # same job, kind and digest may publish first; this writer then treats the
            # name as existing and verifies the winner's contained bytes instead.
            self._validated_artifact_directory(job_id, create=False)
            self._validate_owned_artifact_path(
                staging,
                expected_identity=staging_identity,
                expected_size=len(data),
                label="staging",
            )
            try:
                target_created = publish_no_clobber(staging, target)
            except NoClobberPublishUnsupportedError as error:
                raise CorrectionJobStoreError(
                    "correction artifact filesystem cannot publish without replacing a name"
                ) from error
            except OSError as error:
                raise CorrectionJobStoreError(
                    "correction artifact could not be published"
                ) from error
            self._validate_artifact_destination(job_id, target, artifact_directory)
            published = self._read_stable_artifact(
                target,
                expected_size=len(data),
                # Only the writer that created the name can bind it to its own inode.
                expected_identity=staging_identity if target_created else None,
            )
            if hashlib.sha256(published).hexdigest() != digest:
                raise CorrectionJobStoreError(
                    "published correction artifact content does not match its identity"
                    if target_created
                    else "existing correction artifact content does not match its identity"
                )
        finally:
            if staging_identity is not None:
                self._unlink_artifact_if_owned(staging, staging_identity)
        assert staging_identity is not None
        return _StagedArtifact(
            artifact_id=artifact_id,
            digest=digest,
            relative_path=relative_path,
            target=target,
            target_created=target_created,
            staging_identity=staging_identity,
        )

    def _insert_staged_artifact(
        self,
        connection: sqlite3.Connection,
        job_id: str,
        kind: CorrectionArtifactKind,
        media_type: str,
        data: bytes,
        staged: _StagedArtifact,
    ) -> tuple[CorrectionArtifactRecord, bool]:
        """Register the metadata row of a staged blob inside the caller's write transaction."""

        artifact_id = staged.artifact_id
        digest = staged.digest
        relative_path = staged.relative_path
        target = staged.target
        target_created = staged.target_created
        staging_identity = staged.staging_identity
        created_at = datetime.now(UTC)
        owner = self._load_job(connection, job_id)
        if kind in _AUTO_REFERENCE_DERIVED_KINDS and self._auto_reference_purge_marked(
            connection, job_id
        ):
            if target_created:
                self._unlink_artifact_if_owned(target, staging_identity)
            raise AutoReferenceRevokedError("automatic reference authority revoked")
        if kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE and (
            owner.state.is_terminal or self._auto_reference_purge_marked(connection, job_id)
        ):
            # T11: once the job ended or its purge started, the purged image set is
            # final; a late write is removed again and refused.
            if target_created:
                self._unlink_artifact_if_owned(target, staging_identity)
            raise CorrectionJobConflictError(
                "automatic reference images are purged or their job has ended"
            )
        if kind is CorrectionArtifactKind.SUPPORT_PREVIEW:
            sealed = connection.execute(
                "SELECT artifact_id FROM correction_artifacts WHERE job_id = ? AND kind = ?",
                (job_id, kind.value),
            ).fetchall()
            if sealed and (len(sealed) != 1 or sealed[0][0] != artifact_id):
                if target_created:
                    self._unlink_artifact_if_owned(target, staging_identity)
                raise CorrectionJobConflictError("support preview is already sealed differently")
        prior = connection.execute(
            """
            SELECT artifact_id, job_id, kind, media_type, sha256, size_bytes,
                   relative_path, created_at
            FROM correction_artifacts WHERE artifact_id = ?
            """,
            (artifact_id,),
        ).fetchone()
        if prior is not None:
            record = _artifact_from_row(prior)
            if (
                record.job_id != job_id
                or record.kind is not kind
                or record.media_type != media_type
                or record.size_bytes != len(data)
                or record.relative_path != relative_path
            ):
                raise CorrectionJobConflictError(
                    "artifact content identity is already bound to different metadata"
                )
            return record, False
        connection.execute(
            """
            INSERT INTO correction_artifacts
                (artifact_id, job_id, kind, media_type, sha256, size_bytes,
                 relative_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                artifact_id,
                job_id,
                kind.value,
                media_type,
                digest,
                len(data),
                relative_path,
                created_at.isoformat(),
            ),
        )
        return (
            CorrectionArtifactRecord(
                artifact_id=artifact_id,
                job_id=job_id,
                kind=kind,
                media_type=media_type,
                sha256=digest,
                size_bytes=len(data),
                relative_path=relative_path,
                created_at=created_at,
            ),
            True,
        )

    def artifacts_for_job(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]:
        _validate_identifier(job_id, "job_id")
        with self._connection() as connection:
            return self._artifacts_for_job(connection, job_id)

    @staticmethod
    def _artifacts_for_job(
        connection: sqlite3.Connection, job_id: str
    ) -> tuple[CorrectionArtifactRecord, ...]:
        rows = connection.execute(
            """
            SELECT artifact_id, job_id, kind, media_type, sha256, size_bytes,
                   relative_path, created_at
            FROM correction_artifacts WHERE job_id = ? ORDER BY created_at, artifact_id
            """,
            (job_id,),
        ).fetchall()
        return tuple(_artifact_from_row(row) for row in rows)

    def read_artifact(self, artifact_id: str) -> bytes:
        """Read and hash-verify one immutable project-local artifact."""

        _validate_identifier(artifact_id, "artifact_id")
        with self._connection() as connection:
            return self._read_artifact(connection, artifact_id)

    @property
    def max_placement_proposal_bytes(self) -> int:
        return self._max_placement_proposal_bytes

    @property
    def max_stopped_placement_evidence_bytes(self) -> int:
        return self._max_stopped_placement_evidence_bytes

    def read_placement_proposal_artifact(self, artifact_id: str) -> bytes:
        _validate_identifier(artifact_id, "artifact_id")
        with self._connection() as connection:
            return self._read_artifact(
                connection, artifact_id, max_bytes=self.max_placement_proposal_bytes
            )

    def _read_artifact(
        self, connection: sqlite3.Connection, artifact_id: str, *, max_bytes: int | None = None
    ) -> bytes:
        row = connection.execute(
            """
            SELECT artifact_id, job_id, kind, media_type, sha256, size_bytes,
                   relative_path, created_at
            FROM correction_artifacts WHERE artifact_id = ?
            """,
            (artifact_id,),
        ).fetchone()
        if row is None:
            raise CorrectionJobConflictError("correction artifact does not exist")
        record = _artifact_from_row(row)
        if max_bytes is not None and record.size_bytes > max_bytes:
            raise CorrectionJobConflictError("placement artifact exceeds its configured byte limit")
        if record.kind in _AUTO_REFERENCE_DERIVED_KINDS:
            started, _ = self._auto_reference_purge_reasons(record.job_id)
            if started - {"job_ended"} or self.placement_parent_reference_revoked(record.job_id):
                raise AutoReferenceRevokedError(
                    "automatic reference derived artifacts were revoked"
                )
        if record.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE:
            if self.auto_reference_purge_state(record.job_id) != "none":
                raise AutoReferenceRevokedError("automatic reference images were purged")
            raise AutoReferenceRevokedError("automatic reference read requires a bound lease")
        return self._read_artifact_record(record)

    def _read_artifact_record(self, record: CorrectionArtifactRecord) -> bytes:
        self._validate_artifact_root()
        try:
            path = resolve_project_path(
                self._project_root,
                self._artifact_root / record.relative_path,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction artifact path changed outside the project"
            ) from error
        data = self._read_stable_artifact(path, expected_size=record.size_bytes)
        if len(data) != record.size_bytes or hashlib.sha256(data).hexdigest() != record.sha256:
            raise CorrectionJobIntegrityError("correction artifact integrity validation failed")
        return data

    def read_auto_reference_image(
        self,
        artifact_id: str,
        *,
        lease: AutoReferenceLease,
        job_id: str,
        bundle_id: str,
        blob_sha256: str,
        consumer: Callable[..., object],
        route: str,
        authorization_id: str,
    ) -> bytes:
        """One door for automatic bytes: exact capability, subject and fresh authority."""
        if (
            type(lease) is not AutoReferenceLease
            or lease.origin_pid != os.getpid()
            or lease not in self._auto_reference_leases
            or lease.job_id != job_id
            or lease.bundle_id != bundle_id
            or blob_sha256 not in lease.blob_sha256s
            or lease.consumer is not consumer
            or lease.route != route
            or lease.authorization_id != authorization_id
            or lease.now() >= lease.deadline
        ):
            raise AutoReferenceRevokedError("automatic reference lease binding differs or expired")
        # The callback is not authority. Resolve the issuer and durable grant afresh
        # at the store boundary as well, including for callers of the lease API.
        self._validate_auto_reference_storage_owner(lease.use, job_id)
        issuer = AutoReferenceUse._registry(lease.use)
        grant = issuer._auto_reference_grant(lease.use)
        if (
            grant.authorization.authorization_id != authorization_id
            or grant.authorization.service_id != route
            or grant.material.bundle is None
            or grant.material.bundle.bundle_id != bundle_id
            or blob_sha256 not in grant.material.blobs
        ):
            raise AutoReferenceRevokedError("automatic reference lease authority differs")
        lease.recheck()
        if self.auto_reference_purge_state(job_id) != "none":
            raise AutoReferenceRevokedError("automatic reference authority revoked")
        records = [
            item for item in self.artifacts_for_job(job_id) if item.artifact_id == artifact_id
        ]
        if len(records) != 1 or (
            records[0].kind is not CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
            or records[0].sha256 != blob_sha256
        ):
            raise AutoReferenceRevokedError("automatic reference artifact binding differs")
        try:
            data = self._read_artifact_record(records[0])
        except CorrectionJobStoreError as error:
            raise AutoReferenceRevokedError(
                "automatic reference artifact integrity changed"
            ) from error
        lease.recheck()
        if lease.now() >= lease.deadline:
            raise AutoReferenceRevokedError("automatic reference lease expired during read")
        return data

    @contextmanager
    def bound_auto_reference_lease(
        self,
        *,
        job_id: str,
        bundle_id: str,
        bundle_artifact_sha256: str,
        blob_sha256s: frozenset[str],
        consumer: Callable[..., object],
        route: str,
        authorization_id: str,
        deadline: datetime,
        use: AutoReferenceUse,
    ) -> Iterator[AutoReferenceLease]:
        self._validate_auto_reference_storage_owner(use, job_id)
        issuer = AutoReferenceUse._registry(use)
        grant = issuer._auto_reference_grant(use)
        current_expiry = issuer._check_auto_reference_grant(use)
        if (
            not grant.active.locked()
            or grant.dispatch_owner != [_AUTO_REFERENCE_DISPATCH.get()]
            or grant.material.bundle is None
            or grant.material.bundle.bundle_id != bundle_id
            or grant.bundle_sha256 != bundle_artifact_sha256
            or frozenset(grant.material.blobs) != blob_sha256s
            or grant.authorization.authorization_id != authorization_id
            or grant.authorization.service_id != route
            or deadline > current_expiry
            or deadline
            > issuer.auto_reference_now()
            + timedelta(
                seconds=bounded_offset(
                    grant.settings.use_lease_ttl_seconds
                    - grant.settings.expiry_safety_margin_seconds
                )
            )
        ):
            raise AutoReferenceRevokedError("automatic reference lease mint binding differs")
        # Neither the clock nor the resolver is supplied by the lease requester.
        now = issuer.auto_reference_now

        def recheck() -> object:
            return issuer._check_auto_reference_grant(use)

        with self.auto_reference_use(
            job_id,
            consumer_job_id=grant.authorization.job_id,
            bundle_artifact_sha256=bundle_artifact_sha256,
            expires_at=deadline,
            now=now,
            recheck=recheck,
        ):
            lease = AutoReferenceLease(
                job_id,
                bundle_id,
                blob_sha256s,
                consumer,
                route,
                authorization_id,
                deadline,
                now,
                recheck,
                use,
            )
            with AUTHORITY_LOCK:
                self._auto_reference_leases.add(lease)
            try:
                yield lease
            finally:
                with AUTHORITY_LOCK:
                    self._auto_reference_leases.discard(lease)

    def _validate_auto_reference_storage_owner(self, use: AutoReferenceUse, job_id: str) -> None:
        """Parent storage never changes the use's independently checked child subject."""
        issuer = AutoReferenceUse._registry(use)
        grant = issuer._auto_reference_grant(use)
        if issuer.store is not self or grant.reference_job_id != job_id:
            raise AutoReferenceRevokedError("automatic reference storage owner differs")
        AutoReferenceUse.require_current(use)

    def artifact_path(self, artifact_id: str) -> Path:
        """Return a contained artifact path after rechecking immutable bytes."""

        _validate_identifier(artifact_id, "artifact_id")
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT artifact_id, job_id, kind, media_type, sha256, size_bytes,
                       relative_path, created_at
                FROM correction_artifacts WHERE artifact_id = ?
                """,
                (artifact_id,),
            ).fetchone()
        if row is None:
            raise CorrectionJobConflictError("correction artifact does not exist")
        record = _artifact_from_row(row)
        self._validate_artifact_root()
        self.read_artifact(artifact_id)
        try:
            return resolve_project_path(
                self._project_root,
                self._artifact_root / record.relative_path,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction artifact path changed outside the project"
            ) from error

    def auto_reference_purge_state(self, job_id: str) -> Literal["none", "started", "completed"]:
        """Whether a purge of the job's automatic images never ran, started or completed."""

        started, completed = self._auto_reference_purge_reasons(job_id)
        if completed - {"job_ended"}:
            # Every rights reason drains the same closed set of images and outputs.
            return "completed"
        if started - completed:
            return "started"
        return "completed" if completed else "none"

    def pending_auto_reference_purge_reason(self, job_id: str) -> str | None:
        """Resume only committed work, preferring the wider pending rights drain."""
        started, completed = self._auto_reference_purge_reasons(job_id)
        if completed - {"job_ended"}:
            return None
        pending = started - completed
        rights = pending - {"job_ended"}
        return min(rights or pending) if pending else None

    def _auto_reference_purge_reasons(self, job_id: str) -> tuple[set[str], set[str]]:
        """A later rights revocation must drain outputs kept by normal job cleanup."""
        started: set[str] = set()
        completed: set[str] = set()
        for record in self.artifacts_for_job(job_id):
            if record.kind is not CorrectionArtifactKind.AUTO_REFERENCE_PURGE:
                continue
            try:
                payload = loads_bounded(
                    self.read_artifact(record.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
                )
                reason = payload["reason"]
                if reason not in AUTO_REFERENCE_PURGE_REASONS or payload["job_id"] != job_id:
                    raise ValueError("invalid marker subject or reason")
                if record.media_type == AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE:
                    started.add(reason)
                elif record.media_type == AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE:
                    completed.add(reason)
                else:
                    raise ValueError("invalid marker media type")
            except Exception as error:
                raise _AutoReferencePurgeInspectionError(
                    "automatic reference purge marker is invalid or unreadable",
                    frozenset(started | completed),
                ) from error
        return started, completed

    def auto_reference_purge_targets(
        self, *, after_job_id: str = "", include_retained_outputs: bool = False
    ) -> tuple[str, ...]:
        """Pending drains, plus normally cleaned jobs when applying a rights notice.

        Keyset pagination prevents active, unexpired jobs from starving later jobs.
        Each page is bounded by ``max_recovery_jobs``.
        """

        targets: list[str] = []
        cursor = after_job_id
        while len(targets) < self._limits.max_recovery_jobs:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT DISTINCT job_id FROM correction_artifacts "
                    "WHERE kind = ? AND job_id > ? ORDER BY job_id LIMIT ?",
                    (
                        CorrectionArtifactKind.AUTO_REFERENCE_IMAGE.value,
                        cursor,
                        self._limits.max_recovery_jobs,
                    ),
                ).fetchall()
            if not rows:
                break
            for row in rows:
                cursor = str(row[0])
                started, completed = self._auto_reference_purge_reasons(cursor)
                rights_completed = bool(completed - {"job_ended"})
                if not rights_completed and (
                    include_retained_outputs or not completed or bool(started - completed)
                ):
                    targets.append(cursor)
                    if len(targets) == self._limits.max_recovery_jobs:
                        break
        return tuple(targets)

    @contextmanager
    def _auto_reference_lease(self, job_id: str) -> Iterator[None]:
        """Exclude simultaneous use/purge across threads and processes, without waiting.

        The persistent lock inode is never unlinked: separate opens must always lock
        the same object. No model call holds a database transaction or another job's
        lease. Reuse the existing Windows/Linux descriptor-lock adapter.
        """
        origin_pid = os.getpid()
        _validate_identifier(job_id, "job_id")
        directory = self._validated_artifact_directory(job_id, create=False)
        path = directory / "auto-reference-use.lock"  # Protocol-bound storage name.
        if path.is_symlink() or path.is_junction():
            raise CorrectionJobStoreError("automatic reference lease cannot be a link")
        try:
            # Restrictive POSIX mode; Windows inherits project ACLs. No payload is stored.
            descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                identity = os.fstat(descriptor)
                self._validate_owned_artifact_path(
                    path, expected_identity=identity, expected_size=0, label="reference lease"
                )
                locked = _lock_file(descriptor)
                if not locked:
                    raise AutoReferencePurgeError("automatic reference use is still active; retry")
                self._validated_artifact_directory(job_id, create=False)
                self._validate_owned_artifact_path(
                    path, expected_identity=identity, expected_size=0, label="reference lease"
                )
            except BaseException:
                os.close(descriptor)
                raise
        except OSError as error:
            raise CorrectionJobStoreError("automatic reference lease is unavailable") from error
        try:
            yield
        finally:
            try:
                try:
                    if os.getpid() == origin_pid:
                        _unlock_file(descriptor)
                finally:
                    os.close(descriptor)
            except OSError as error:
                raise CorrectionJobStoreError("automatic reference lease release failed") from error

    def check_auto_reference_use(
        self,
        job_id: str,
        *,
        bundle_artifact_sha256: str,
        expires_at: datetime,
        now: Callable[[], datetime],
    ) -> None:
        """Raise unless the purge token, the exact bundle binding and expiry are current."""

        if self.auto_reference_purge_state(job_id) != "none" or expires_at <= now():
            raise AutoReferenceRevokedError("automatic reference authority revoked or expired")
        bundles = [
            item.sha256
            for item in self.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
        ]
        if bundles != [bundle_artifact_sha256]:
            raise AutoReferenceRevokedError("automatic reference bundle binding changed")

    @contextmanager
    def auto_reference_use(
        self,
        job_id: str,
        *,
        bundle_artifact_sha256: str,
        expires_at: datetime,
        now: Callable[[], datetime],
        recheck: Callable[[], object] | None = None,
        consumer_job_id: str | None = None,
    ) -> Iterator[None]:
        """Hold the job's use lease around one consumer call (``AutoReferenceUse``).

        Purge-start is the irreversible generation change (no regrant/reset exists).
        Authority is checked once the lease is held and again when the call returns or
        fails, so a revocation committed during the call invalidates its return (even
        after provider success) or its error. Purge cannot complete its drain until the
        lease exits. The lease never waits: a lease held elsewhere (a draining purge or
        another use of the job) refuses this use instead of blocking or nesting.
        The lease and purge checks bind the storage owner; failure evidence binds the
        independently authorized consumer, which can be an attested placement child.
        """

        def check() -> None:
            if recheck is not None:
                recheck()
            self.check_auto_reference_use(
                job_id,
                bundle_artifact_sha256=bundle_artifact_sha256,
                expires_at=expires_at,
                now=now,
            )

        interrupt: BaseException | None = None
        try:
            with ExitStack() as stack:
                try:
                    stack.enter_context(self._auto_reference_lease(job_id))
                except AutoReferencePurgeError as error:
                    raise AutoReferenceRevokedError(
                        "automatic reference use is unavailable"
                    ) from error
                check()
                try:
                    yield
                except BaseException as error:
                    if isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                        interrupt = error
                    try:
                        check()
                    except AutoReferenceRevokedError as revoked:
                        # A child's own cancellation is resolved by its coordinator.
                        # Interrupts still need durable refusal because they propagate
                        # without reaching the coordinator's ordered outcome handling.
                        if interrupt is not None or consumer_job_id in (None, job_id):
                            self.record_auto_reference_revocation(
                                job_id if consumer_job_id is None else consumer_job_id
                            )
                        if interrupt is not None:
                            raise interrupt from revoked
                        raise revoked from error
                    raise
                check()
        except BaseException as cleanup_error:
            # Descriptor/database cleanup failures must not swallow process interrupts.
            if interrupt is not None and cleanup_error is not interrupt:
                raise interrupt from cleanup_error
            raise

    def record_auto_reference_revocation(self, job_id: str) -> None:
        """Record revocation even when cancellation or an interrupt must propagate."""
        self._require_transaction_capacity(2)
        with self._write_transaction() as connection:
            current = self._load_job(connection, job_id)
            now = datetime.now(UTC)
            version = current.version + 1
            reason = "auto_reference_authority_revoked"  # Protocol-bound outcome.
            state = current.state if current.state.is_terminal else CorrectionJobState.FAILED
            etag = _job_etag(
                job_id=job_id,
                actor_id=current.actor_id,
                request_sha256=current.request_sha256,
                effective_preservation_mode=current.effective_preservation_mode,
                preservation_mode_source=current.preservation_mode_source,
                candidate_review_mode=current.candidate_review_mode,
                state=state,
                reason_code=reason,
                candidate_index=current.candidate_index,
                cancel_requested=current.cancel_requested,
                version=version,
                updated_at=now,
                deadline_at=current.deadline_at,
            )
            connection.execute(
                "UPDATE correction_jobs SET state = ?, reason_code = ?, version = ?, "
                "etag = ?, updated_at = ? WHERE job_id = ?",
                (state.value, reason, version, etag, now.isoformat(), job_id),
            )
            self._insert_event(
                connection,
                job_id=job_id,
                from_state=current.state,
                to_state=state,
                reason_code=reason,
                occurred_at=now,
                version=version,
            )

    def purge_auto_reference_images(self, job_id: str, *, reason: str) -> AutoReferencePurgeResult:
        """Invalidate immediately; complete deletion only after admitted uses drain."""
        _validate_identifier(job_id, "job_id")
        if reason not in AUTO_REFERENCE_PURGE_REASONS:
            raise ValueError("automatic reference purge reason is invalid")
        self._mark_auto_reference_purge(job_id, reason)
        if reason != "job_ended":
            # T11 follows the reference owner into the exact F4 child. Establish its
            # durable refusal and drain derived outputs before completing the parent.
            try:
                child_id = self._placement_reference_child(job_id)
                if child_id is not None:
                    self.purge_auto_reference_images(child_id, reason=reason)
            except (CorrectionJobStoreError, ValueError) as error:
                raise AutoReferencePurgeError(
                    "parent reference child drain is incomplete"
                ) from error
        interrupt: BaseException | None = None
        try:
            with self._revoked_auto_reference_drain(), self._auto_reference_lease(job_id):
                try:
                    return self._purge_auto_reference_images_locked(job_id, reason=reason)
                except (asyncio.CancelledError, KeyboardInterrupt, SystemExit) as error:
                    interrupt = error
                    raise
        except BaseException as error:
            if interrupt is not None and error is not interrupt:
                raise interrupt from error
            raise

    def placement_parent_reference_revoked(self, child_job_id: str) -> bool:
        """Both an explicit revocation event and durable purge D invalidate the child."""
        publication = self.placement_for_child(child_job_id)
        if publication is None:
            return False
        try:
            parent = self.get_job(publication.parent_job_id)
            started, _ = self._auto_reference_purge_reasons(publication.parent_job_id)
            if parent is not None and (
                parent.reason_code == "auto_reference_authority_revoked" or started - {"job_ended"}
            ):
                return self._placement_reference_child(publication.parent_job_id) == child_job_id
            return False
        except (CorrectionJobStoreError, ValueError) as error:
            raise AutoReferenceRevokedError(
                "parent automatic reference ownership is unverifiable"
            ) from error

    def _placement_reference_child(self, parent_job_id: str) -> str | None:
        """Resolve cleanup ownership from frozen F4 data, never mutable caller input."""
        from image_correction.reviewed_placement import (
            decode_proposal,
            proposal_sha256,
        )

        publication = self.placement_for_parent(parent_job_id)
        if publication is None:
            return None
        records = [
            item
            for item in self.artifacts_for_job(parent_job_id)
            if item.artifact_id == publication.proposal_artifact_id
            and item.kind is CorrectionArtifactKind.PLACEMENT_PROPOSAL
            and item.size_bytes <= self.max_placement_proposal_bytes
        ]
        if len(records) != 1:
            raise AutoReferencePurgeError("parent reference proposal ownership is unverifiable")
        proposal = decode_proposal(
            self.read_placement_proposal_artifact(records[0].artifact_id),
            max_bytes=self.max_placement_proposal_bytes,
        )
        if (
            proposal_sha256(proposal) != publication.proposal_sha256
            or proposal.proposal_id != publication.proposal_id
            or proposal.parent_job_id != parent_job_id
            or proposal.parent_actor_id != publication.parent_actor_id
            or proposal.child_request.request_id != publication.child_job_id
            or publication.child_job_id == parent_job_id
        ):
            raise AutoReferencePurgeError("parent reference child ownership changed")
        if proposal.auto_references is None:
            return None
        parent = self.get_job(parent_job_id)
        child = self.get_job(publication.child_job_id)
        if child is None:
            return None
        if (
            parent is None
            or parent.actor_id != publication.parent_actor_id
            or child.actor_id != publication.parent_actor_id
            or child.request_sha256 != publication.child_request_sha256
        ):
            raise AutoReferencePurgeError("parent reference child subject changed")
        return child.job_id

    @contextmanager
    def _revoked_auto_reference_drain(self) -> Iterator[None]:
        """Once D is established, no ordinary drain failure can undo that outcome."""
        try:
            yield
        except AutoReferencePurgeError:
            raise
        except Exception as error:
            raise AutoReferencePurgeError("automatic reference drain is incomplete") from error

    def _purge_auto_reference_images_locked(
        self,
        job_id: str,
        *,
        reason: str,
    ) -> AutoReferencePurgeResult:
        """Unlink every automatic reference image file of one job (T11, decision 161e).

        Every artifact row (digest, size and media type) and the bundle bytes stay.
        Rights purges also drain derived outputs; normal job cleanup keeps them.
        The started marker commits before any unlink, and from
        then on ``add_artifact`` refuses a new automatic image for the job, so the
        purged set is final. A target must be a regular file at its content-addressed
        path; a link, a junction or a changed file is never followed or removed and
        leaves the purge incomplete. An incomplete purge raises
        ``AutoReferencePurgeError`` and writes no completed marker.
        """

        _validate_identifier(job_id, "job_id")
        if reason not in AUTO_REFERENCE_PURGE_REASONS:
            raise ValueError("automatic reference purge reason is invalid")
        self._mark_auto_reference_purge(job_id, reason)
        with self._revoked_auto_reference_drain():
            return self._drain_auto_reference_images(job_id, reason=reason)

    def _drain_auto_reference_images(self, job_id: str, *, reason: str) -> AutoReferencePurgeResult:
        started, completed = self._auto_reference_purge_reasons(job_id)
        pending_rights = (started - completed) - {"job_ended"}
        if reason == "job_ended" and pending_rights:
            # Resume the outstanding rights drain, never downgrade it to image-only cleanup.
            reason = sorted(pending_rights)[0]
        if reason in completed or completed - {"job_ended"}:
            return AutoReferencePurgeResult(
                job_id=job_id, reason=reason, removed=0, already_absent=0, already_complete=True
            )
        images = tuple(
            item
            for item in self.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
            or (reason != "job_ended" and item.kind in _AUTO_REFERENCE_DERIVED_KINDS)
        )
        try:
            directory = self._validated_artifact_directory(job_id, create=False)
        except CorrectionJobStoreError as error:
            raise AutoReferencePurgeError(
                "automatic reference purge cannot validate the job directory"
            ) from error
        removed = absent = failed = 0
        for record in images:
            name = f"{record.kind.value}-{record.sha256}.blob"
            if record.relative_path != f"{job_id}/{name}":
                failed += 1
                continue
            path = directory / name
            try:
                current = path.lstat()
            except FileNotFoundError:
                absent += 1
                continue
            except OSError:
                failed += 1
                continue
            if not stat.S_ISREG(current.st_mode) or current.st_size != record.size_bytes:
                failed += 1
                continue
            try:
                data = self._read_stable_artifact(
                    path, expected_size=record.size_bytes, expected_identity=current
                )
                if hashlib.sha256(data).hexdigest() != record.sha256:
                    failed += 1
                    continue
                self._validated_artifact_directory(job_id, create=False)
                self._validate_owned_artifact_path(
                    path, expected_identity=current, expected_size=record.size_bytes, label="purge"
                )
                path.unlink()
            except FileNotFoundError:
                absent += 1
                continue
            except (OSError, CorrectionJobStoreError):
                failed += 1
                continue
            removed += 1
        if failed:
            raise AutoReferencePurgeError(
                f"automatic reference purge left {failed} image file(s) in place"
            )
        self.add_artifact(
            job_id,
            CorrectionArtifactKind.AUTO_REFERENCE_PURGE,
            AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE,
            _purge_marker(
                job_id, reason, "completed", tuple(sorted(item.sha256 for item in images))
            ),
        )
        return AutoReferencePurgeResult(
            job_id=job_id,
            reason=reason,
            removed=removed,
            already_absent=absent,
            already_complete=False,
        )

    def _mark_auto_reference_purge(self, job_id: str, reason: str) -> None:
        """Idempotent D: immutable marker identity, ordinary store timeout, no L."""
        durable = False
        inspected = False
        try:
            started, completed = self._auto_reference_purge_reasons(job_id)
            inspected = True
            durable = reason in started or reason in completed
            if durable:
                return
            # Capacity and subject validation precede publication, so failure here
            # never needs to guess whether add_artifact reached COMMIT.
            self._require_transaction_capacity(1)
            if self.get_job(job_id) is None:
                raise CorrectionJobConflictError("correction job does not exist")
            self.add_artifact(
                job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_PURGE,
                AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
                _purge_marker(job_id, reason, "started", ()),
            )
        except Exception as error:
            if isinstance(error, _AutoReferencePurgeInspectionError):
                durable = durable or reason in error.observed_reasons
            if not inspected and not durable:
                raise AutoReferencePurgeStateUnknownError(
                    "automatic reference marker state is unreadable; restore storage and retry"
                ) from error
            if not durable and inspected:
                # add_artifact can raise during cleanup after COMMIT. Reconcile
                # from durable state rather than classifying its failing statement.
                try:
                    started, completed = self._auto_reference_purge_reasons(job_id)
                    durable = reason in started or reason in completed
                except Exception as observation:
                    if (
                        isinstance(observation, _AutoReferencePurgeInspectionError)
                        and reason in observation.observed_reasons
                    ):
                        durable = True
                    else:
                        raise AutoReferencePurgeStateUnknownError(
                            "automatic reference marker commit state is unreadable"
                        ) from observation
            failure = AutoReferencePurgeError if durable else AutoReferencePurgeNotCommittedError
            raise failure(failure.reason_code) from error

    @staticmethod
    def _auto_reference_purge_marked(connection: sqlite3.Connection, job_id: str) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM correction_artifacts WHERE job_id = ? AND kind = ? LIMIT 1",
                (job_id, CorrectionArtifactKind.AUTO_REFERENCE_PURGE.value),
            ).fetchone()
            is not None
        )

    def retain_placement_parent_references(self, job_id: str, *, now: datetime) -> bool:
        """Bounded F4 parent lifetime; metadata only, never a grant or byte copy.

        Planning evidence precedes the terminal transition, covering the small gap
        before proposal publication. Rejection, child termination, cancellation and
        the existing job/proposal deadline end retention. Rights purges are unaffected.
        """
        from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
        from image_correction.requirement_ledger import RequirementLedger
        from image_correction.reviewed_placement import PendingPlacementEvidence

        job = self.get_job(job_id)
        if (
            job is None
            or job.state is not CorrectionJobState.NEEDS_REVIEW
            or job.cancel_requested
            or now >= job.deadline_at
        ):
            return False
        records = [
            item
            for item in self.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        if len(records) != 1 or records[0].size_bytes > self.max_stopped_placement_evidence_bytes:
            return False
        try:
            payload = loads_bounded(
                self.read_artifact(records[0].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
            )
            if not isinstance(payload, dict) or payload.get("placement_proposal") is None:
                return False
            # The outcome deliberately skips in-process ledger validation. Rebuild it
            # explicitly, and decode strict tuple-based proposal data as JSON.
            payload["ledger"] = RequirementLedger.model_validate(payload.get("ledger"))
            payload["placement_proposal"] = validate_json_bounded(
                PendingPlacementEvidence,
                json.dumps(payload["placement_proposal"]),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            pending = PreEditorOutcome.model_validate(payload)
        except (ValueError, CorrectionJobStoreError):
            return False
        if (
            pending.status is not PreEditorStatus.NEEDS_REVIEW
            or pending.request_id != job_id
            or pending.placement_proposal is None
            or pending.auto_references is None
            or pending.auto_references.bundle_sha256 is None
        ):
            return False
        publication = self.placement_for_parent(job_id)
        if publication is None:
            return True
        if publication.parent_etag != job.etag or now >= publication.deadline_at:
            return False
        decision = self.placement_decision(publication.proposal_id)
        if decision is not None and decision.decision != "accept":
            return False
        child = self.get_job(publication.child_job_id)
        return child is None or (
            not child.state.is_terminal and not child.cancel_requested and now < child.deadline_at
        )

    def _purge_auto_references_at_job_end(self, job_id: str) -> None:
        """Purge after a committed terminal transition; report, never swallow, a failure.

        The transition already stands, so a failure is logged at error level instead of
        raised to a caller that would treat the transition as failed. The started marker
        stays durable, the material reload fails closed, and the job stays in
        ``auto_reference_purge_targets`` until a later purge (the recovery sweep)
        completes.
        """

        try:
            if self.retain_placement_parent_references(job_id, now=datetime.now(UTC)):
                return
            with self._connection() as connection:
                pending = connection.execute(
                    """
                    SELECT 1 FROM correction_artifacts AS image
                    WHERE image.job_id = ? AND image.kind = ? AND NOT EXISTS (
                        SELECT 1 FROM correction_artifacts AS marker
                        WHERE marker.job_id = image.job_id AND marker.kind = ?
                          AND marker.media_type = ?
                    ) LIMIT 1
                    """,
                    (
                        job_id,
                        CorrectionArtifactKind.AUTO_REFERENCE_IMAGE.value,
                        CorrectionArtifactKind.AUTO_REFERENCE_PURGE.value,
                        AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE,
                    ),
                ).fetchone()
            if pending is not None:
                self.purge_auto_reference_images(job_id, reason="job_ended")
        except CorrectionJobStoreError as error:
            _LOGGER.error(
                "auto_reference_purge_incomplete",
                extra={
                    "job_id": job_id,
                    "purge_reason": "job_ended",
                    "error_type": type(error).__name__,
                },
            )

    def _composite_link(self, record: CandidateAttemptRecord) -> _CompositeLink | None:
        """Read the composite binding named by the hash-bound final report, if any."""

        try:
            report = self.read_artifact(record.result_artifact_id)
        except CorrectionJobConflictError:
            # A missing result artifact is rejected by the transactional check below.
            return None
        if hashlib.sha256(report).hexdigest() != record.result_sha256:
            raise CorrectionJobConflictError(
                "candidate result artifact does not match its immutable summary"
            )
        try:
            summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
        except JsonDepthError:
            raise CorrectionJobIntegrityError(
                "candidate result artifact nesting is invalid"
            ) from None
        except JsonEncodingError:
            raise CorrectionJobIntegrityError(
                "candidate result artifact encoding is invalid"
            ) from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        composite = summary.get("composite") if isinstance(summary, dict) else None
        if composite is None:
            return None
        provenance = composite.get("provenance") if isinstance(composite, dict) else None
        values = (
            None if not isinstance(composite, dict) else composite.get("artifact_id"),
            None if not isinstance(composite, dict) else composite.get("support_mask_artifact_id"),
            None if not isinstance(provenance, dict) else provenance.get("final_sha256"),
            None if not isinstance(provenance, dict) else provenance.get("support_mask_sha256"),
            None if not isinstance(provenance, dict) else provenance.get("raw_candidate_sha256"),
        )
        if any(not isinstance(item, str) for item in values):
            raise CorrectionJobConflictError(
                "candidate composite artifacts do not match the final report"
            )
        final_id, mask_id, final_sha, mask_sha, raw_sha = cast(tuple[str, ...], values)
        if record.raw_candidate_artifact_id is None:
            raise CorrectionJobConflictError(
                "candidate composite artifacts do not match the final report"
            )
        return _CompositeLink(
            final_artifact_id=final_id,
            mask_artifact_id=mask_id,
            final_sha256=final_sha,
            mask_sha256=mask_sha,
            raw_sha256=raw_sha,
        )

    def record_candidate(
        self,
        record: CandidateAttemptRecord,
    ) -> tuple[CandidateAttemptRecord, bool]:
        """Append one candidate summary; exact repeated writes are idempotent."""

        _validate_candidate(record)
        self._require_transaction_capacity(1)
        composite_link = self._composite_link(record)
        with self._write_transaction() as connection:
            self._load_job(connection, record.job_id)
            if self._auto_reference_purge_marked(connection, record.job_id):
                raise AutoReferenceRevokedError("automatic reference authority revoked")
            result_artifact = connection.execute(
                """
                SELECT job_id, kind, sha256 FROM correction_artifacts
                WHERE artifact_id = ?
                """,
                (record.result_artifact_id,),
            ).fetchone()
            if result_artifact is None or (
                str(result_artifact[0]) != record.job_id
                or str(result_artifact[1]) != CorrectionArtifactKind.FINAL_REPORT.value
                or str(result_artifact[2]) != record.result_sha256
            ):
                raise CorrectionJobConflictError(
                    "candidate result artifact does not match its immutable summary"
                )
            if record.raw_candidate_artifact_id is not None:
                raw_artifact = connection.execute(
                    """
                    SELECT job_id, kind FROM correction_artifacts
                    WHERE artifact_id = ?
                    """,
                    (record.raw_candidate_artifact_id,),
                ).fetchone()
                if raw_artifact is None or (
                    str(raw_artifact[0]) != record.job_id
                    or str(raw_artifact[1]) != CorrectionArtifactKind.RAW_CANDIDATE.value
                ):
                    raise CorrectionJobConflictError(
                        "candidate raw artifact does not match its immutable summary"
                    )
            if composite_link is not None:
                # A composite final and its mask must be this job's artifacts of the right
                # kind whose digests equal the hash-bound provenance, beside the raw.
                expected = (
                    (
                        record.raw_candidate_artifact_id,
                        CorrectionArtifactKind.RAW_CANDIDATE,
                        composite_link.raw_sha256,
                    ),
                    (
                        composite_link.final_artifact_id,
                        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
                        composite_link.final_sha256,
                    ),
                    (
                        composite_link.mask_artifact_id,
                        CorrectionArtifactKind.SUPPORT_MASK,
                        composite_link.mask_sha256,
                    ),
                )
                for artifact_id, kind, sha256 in expected:
                    row = (
                        None
                        if artifact_id is None
                        else connection.execute(
                            """
                            SELECT job_id, kind, sha256 FROM correction_artifacts
                            WHERE artifact_id = ?
                            """,
                            (artifact_id,),
                        ).fetchone()
                    )
                    if row is None or (
                        str(row[0]) != record.job_id
                        or str(row[1]) != kind.value
                        or str(row[2]) != sha256
                    ):
                        raise CorrectionJobConflictError(
                            "candidate composite artifacts do not match the final report"
                        )
            prior = connection.execute(
                """
                SELECT job_id, ordinal, service_id, pipeline_status, result_sha256,
                       result_artifact_id, raw_candidate_artifact_id, reason_codes_json,
                       production_eligible, evaluation_only, reviewable, created_at
                FROM correction_candidates WHERE job_id = ? AND ordinal = ?
                """,
                (record.job_id, record.ordinal),
            ).fetchone()
            if prior is not None:
                stored = _candidate_from_row(prior)
                if stored != record:
                    raise CorrectionJobConflictError(
                        "candidate ordinal is already bound to different evidence"
                    )
                return stored, False
            connection.execute(
                """
                INSERT INTO correction_candidates
                    (job_id, ordinal, service_id, pipeline_status, result_sha256,
                     result_artifact_id, raw_candidate_artifact_id, reason_codes_json,
                     production_eligible, evaluation_only, reviewable, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.job_id,
                    record.ordinal,
                    record.service_id,
                    record.pipeline_status,
                    record.result_sha256,
                    record.result_artifact_id,
                    record.raw_candidate_artifact_id,
                    json.dumps(record.reason_codes, separators=(",", ":")),
                    int(record.production_eligible),
                    int(record.evaluation_only),
                    int(record.reviewable),
                    record.created_at.isoformat(),
                ),
            )
            return record, True

    def candidates_for_job(self, job_id: str) -> tuple[CandidateAttemptRecord, ...]:
        _validate_identifier(job_id, "job_id")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT job_id, ordinal, service_id, pipeline_status, result_sha256,
                       result_artifact_id, raw_candidate_artifact_id, reason_codes_json,
                       production_eligible, evaluation_only, reviewable, created_at
                FROM correction_candidates WHERE job_id = ? ORDER BY ordinal
                """,
                (job_id,),
            ).fetchall()
        return tuple(_candidate_from_row(row) for row in rows)

    def register_authorization(
        self,
        record: CorrectionAuthorizationRecord,
        *,
        idempotency_key: str,
    ) -> tuple[CorrectionAuthorizationRecord, bool]:
        """Index one immutable trusted authorization with actor-scoped idempotency."""

        _validate_authorization(record)
        _validate_identifier(idempotency_key, "authorization idempotency_key")
        key_sha256 = hashlib.sha256(idempotency_key.encode()).hexdigest()
        self._require_transaction_capacity(1)
        with self._write_transaction() as connection:
            job = self._load_job(connection, record.job_id)
            if job.actor_id != record.actor_id or job.request_sha256 != record.request_sha256:
                raise CorrectionJobConflictError(
                    "authorization does not match the correction job owner and request"
                )
            artifact = connection.execute(
                """
                SELECT job_id, kind FROM correction_artifacts WHERE artifact_id = ?
                """,
                (record.payload_artifact_id,),
            ).fetchone()
            if artifact is None or (
                str(artifact[0]) != record.job_id
                or str(artifact[1]) != CorrectionArtifactKind.REVIEWED_AUTHORIZATION.value
            ):
                raise CorrectionJobConflictError(
                    "authorization payload artifact does not match its job"
                )
            prior = connection.execute(
                """
                SELECT authorization_id, job_id, actor_id, service_id, capability_id,
                       request_sha256, review_bundle_sha256, config_sha256,
                       payload_artifact_id, etag, expires_at, created_at
                FROM correction_authorizations WHERE idempotency_key_sha256 = ?
                """,
                (key_sha256,),
            ).fetchone()
            if prior is not None:
                stored = _authorization_from_row(prior)
                if _authorization_identity(stored) != _authorization_identity(record):
                    raise CorrectionJobConflictError(
                        "authorization idempotency key is bound to different evidence"
                    )
                return stored, False
            if connection.execute(
                "SELECT 1 FROM correction_authorizations WHERE authorization_id = ?",
                (record.authorization_id,),
            ).fetchone():
                raise CorrectionJobConflictError("authorization ID already exists")
            if connection.execute(
                """
                SELECT 1 FROM correction_authorizations
                WHERE job_id = ? AND service_id = ?
                """,
                (record.job_id, record.service_id),
            ).fetchone():
                raise CorrectionJobConflictError(
                    "correction route already has an immutable authorization"
                )
            connection.execute(
                """
                INSERT INTO correction_authorizations
                    (authorization_id, job_id, actor_id, service_id, capability_id,
                     request_sha256, review_bundle_sha256, config_sha256,
                     payload_artifact_id, idempotency_key_sha256, etag, expires_at,
                     created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.authorization_id,
                    record.job_id,
                    record.actor_id,
                    record.service_id,
                    record.capability_id,
                    record.request_sha256,
                    record.review_bundle_sha256,
                    record.config_sha256,
                    record.payload_artifact_id,
                    key_sha256,
                    record.etag,
                    None if record.expires_at is None else record.expires_at.isoformat(),
                    record.created_at.isoformat(),
                ),
            )
            return record, True

    def get_authorization(self, authorization_id: str) -> CorrectionAuthorizationRecord | None:
        _validate_identifier(authorization_id, "authorization_id")
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT authorization_id, job_id, actor_id, service_id, capability_id,
                       request_sha256, review_bundle_sha256, config_sha256,
                       payload_artifact_id, etag, expires_at, created_at
                FROM correction_authorizations WHERE authorization_id = ?
                """,
                (authorization_id,),
            ).fetchone()
        return None if row is None else _authorization_from_row(row)

    def authorization_for_idempotency_key(
        self,
        idempotency_key: str,
    ) -> CorrectionAuthorizationRecord | None:
        """Return the immutable authorization already bound to an import key."""

        _validate_identifier(idempotency_key, "authorization idempotency_key")
        key_sha256 = hashlib.sha256(idempotency_key.encode()).hexdigest()
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT authorization_id, job_id, actor_id, service_id, capability_id,
                       request_sha256, review_bundle_sha256, config_sha256,
                       payload_artifact_id, etag, expires_at, created_at
                FROM correction_authorizations WHERE idempotency_key_sha256 = ?
                """,
                (key_sha256,),
            ).fetchone()
        return None if row is None else _authorization_from_row(row)

    def authorization_for_job_route(
        self,
        job_id: str,
        service_id: str,
    ) -> CorrectionAuthorizationRecord | None:
        _validate_identifier(job_id, "job_id")
        _validate_identifier(service_id, "service_id")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT authorization_id, job_id, actor_id, service_id, capability_id,
                       request_sha256, review_bundle_sha256, config_sha256,
                       payload_artifact_id, etag, expires_at, created_at
                FROM correction_authorizations
                WHERE job_id = ? AND service_id = ? ORDER BY created_at DESC LIMIT 2
                """,
                (job_id, service_id),
            ).fetchall()
        if len(rows) > 1:
            raise CorrectionJobConflictError(
                "multiple authorizations exist for one correction route"
            )
        return None if not rows else _authorization_from_row(rows[0])

    def automatic_resting_jobs(
        self, *, after_job_id: str | None = None
    ) -> tuple[DurableCorrectionJob, ...]:
        """One bounded batch of automatic jobs left resting at a review pause.

        Cancellation-requested jobs are included: they settle as cancelled. A batch holds
        at most ``max_recovery_jobs`` jobs, oldest first; a caller that settles a batch
        continues after its last job (``after_job_id``) until the result is empty, so a
        large backlog is recovered in bounded steps and never refused as a whole.
        """

        if after_job_id is not None:
            _validate_identifier(after_job_id, "after_job_id")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT job_id FROM correction_jobs
                WHERE candidate_review_mode = 'automatic' AND state IN (?, ?, ?)
                  AND (? IS NULL OR (created_at, job_id) > (
                      SELECT created_at, job_id FROM correction_jobs WHERE job_id = ?
                  ))
                ORDER BY created_at, job_id LIMIT ?
                """,
                (
                    CorrectionJobState.AWAITING_PLAN_REVIEW.value,
                    CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION.value,
                    CorrectionJobState.AWAITING_CANDIDATE_REVIEW.value,
                    after_job_id,
                    after_job_id,
                    self._limits.max_recovery_jobs,
                ),
            ).fetchall()
            return tuple(self._load_job(connection, str(row[0])) for row in rows)

    def recover_interrupted(
        self,
        *,
        automatic_settler: Callable[[DurableCorrectionJob], DurableCorrectionJob] | None = None,
        not_begun: frozenset[str] = frozenset(),
    ) -> tuple[DurableCorrectionJob, ...]:
        """Fail closed after restart when provider dispatch may have occurred.

        ``not_begun`` names jobs whose inputs the waiting queue still holds: no work of theirs
        ran, the queue starts them again, so they are not touched here.

        An automatic job never rests in ``needs_review``: ``automatic_settler`` (the
        runtime's ranking exit) returns it as ``completed_unverified`` with its best
        retained candidate, and without one it ends ``failed``. Neither re-dispatches.
        """

        ambiguous = {
            CorrectionJobState.PLANNING,
            CorrectionJobState.CANDIDATE_RUNNING,
        }
        # Automatic jobs first, in bounded batches: the whole-recovery bound below must
        # never strand them (R-070); the remaining scan then covers the other modes.
        recovered: list[DurableCorrectionJob] = list(
            self._recover_automatic_ambiguous(automatic_settler)
        )
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT job_id FROM correction_jobs
                WHERE state IN (?, ?, ?) OR (state = ? AND job_id IN (
                    SELECT child_job_id FROM correction_placement_claims
                )) ORDER BY created_at LIMIT ?
                """,
                (
                    CorrectionJobState.SUBMITTED.value,
                    CorrectionJobState.PLANNING.value,
                    CorrectionJobState.CANDIDATE_RUNNING.value,
                    CorrectionJobState.QUEUED.value,
                    self._limits.max_recovery_jobs + 1,
                ),
            ).fetchall()
        if len(rows) > self._limits.max_recovery_jobs:
            raise CorrectionJobLimitError("interrupted correction recovery exceeds its bound")
        for row in rows:
            job = self.get_job(str(row[0]))
            if job is None or job.job_id in not_begun:
                continue
            try:
                if self.placement_for_child(job.job_id) is not None:
                    stopped = job.cancel_requested and job.state in ambiguous
                    recovered.append(
                        self.transition(
                            job.job_id,
                            (
                                CorrectionJobState.CANCELLED
                                if stopped
                                else CorrectionJobState.FAILED
                            ),
                            expected_etag=job.etag,
                            reason_code=(
                                "cancellation_acknowledged"
                                if stopped
                                else "interrupted_placement_fork"
                            ),
                        )
                    )
                    continue
                if job.state is CorrectionJobState.SUBMITTED:
                    self._require_transaction_capacity(2)
                    recovered.append(
                        self._transition_locked(
                            job.job_id,
                            CorrectionJobState.QUEUED,
                            expected_etag=job.etag,
                            recover_submission=True,
                        )
                    )
                    continue
                if job.state not in ambiguous:
                    continue
                if job.candidate_review_mode == "automatic":
                    recovered.append(self._settle_ambiguous_automatic(job, automatic_settler))
                    continue
                recovered.append(
                    self.transition(
                        job.job_id,
                        CorrectionJobState.NEEDS_REVIEW,
                        expected_etag=job.etag,
                        reason_code="restart_after_ambiguous_work",
                    )
                )
            except CorrectionJobConflictError:
                if job.candidate_review_mode == "automatic":
                    _LOGGER.error(
                        "automatic_recovery_conflict_unsettled",
                        extra={"job_id": job.job_id, "state": job.state.value},
                    )
                continue
        return tuple(recovered)

    def _settle_ambiguous_automatic(
        self,
        job: DurableCorrectionJob,
        settler: Callable[[DurableCorrectionJob], DurableCorrectionJob] | None,
    ) -> DurableCorrectionJob:
        """Never re-dispatch: cancelled stays cancelled, anything else fails closed."""

        if settler is not None:
            return settler(job)
        if job.cancel_requested:
            return self.transition(
                job.job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=job.etag,
                reason_code="cancellation_acknowledged",
            )
        return self.transition(
            job.job_id,
            CorrectionJobState.FAILED,
            expected_etag=job.etag,
            reason_code="restart_after_ambiguous_work",
        )

    def _recover_automatic_ambiguous(
        self,
        settler: Callable[[DurableCorrectionJob], DurableCorrectionJob] | None,
    ) -> tuple[DurableCorrectionJob, ...]:
        """Settle automatic jobs interrupted mid-work, one bounded batch at a time."""

        settled: list[DurableCorrectionJob] = []
        cursor: str | None = None
        while True:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT job_id FROM correction_jobs
                    WHERE candidate_review_mode = 'automatic' AND state IN (?, ?)
                      AND (? IS NULL OR (created_at, job_id) > (
                          SELECT created_at, job_id FROM correction_jobs WHERE job_id = ?
                      ))
                    ORDER BY created_at, job_id LIMIT ?
                    """,
                    (
                        CorrectionJobState.PLANNING.value,
                        CorrectionJobState.CANDIDATE_RUNNING.value,
                        cursor,
                        cursor,
                        self._limits.max_recovery_jobs,
                    ),
                ).fetchall()
            if not rows:
                return tuple(settled)
            for row in rows:
                cursor = str(row[0])
                job = self.get_job(cursor)
                if (
                    job is None
                    or job.state.is_terminal
                    or self.placement_for_child(cursor) is not None
                ):
                    continue
                try:
                    settled.append(self._settle_ambiguous_automatic(job, settler))
                except CorrectionJobConflictError:
                    # A concurrent writer won every bounded re-read: the job stays in its
                    # ambiguous state for the next recovery pass. Never skip it silently.
                    _LOGGER.error(
                        "automatic_recovery_conflict_unsettled",
                        extra={"job_id": cursor, "state": job.state.value},
                    )
                    continue

    def _submission_already_queued(
        self,
        connection: sqlite3.Connection,
        current: DurableCorrectionJob,
        submitted: DurableCorrectionJob,
        key_sha256: str,
    ) -> bool:
        """Verify the replay and let only a recorded submission transition satisfy it."""

        bound = connection.execute(
            "SELECT 1 FROM correction_jobs WHERE job_id = ? AND actor_id = ? "
            "AND request_sha256 = ? AND idempotency_key_sha256 = ?",
            (current.job_id, submitted.actor_id, submitted.request_sha256, key_sha256),
        ).fetchone()
        if bound is None:
            raise CorrectionJobConflictError("submission binding differs")
        if not self._submitted_inputs_complete(connection, current):
            raise CorrectionJobIntegrityError("stored submission does not match the request digest")
        if current.state is CorrectionJobState.SUBMITTED:
            return False
        return (
            connection.execute(
                "SELECT 1 FROM correction_events WHERE job_id = ? AND from_state = ? "
                "AND to_state = ? LIMIT 1",
                (
                    current.job_id,
                    CorrectionJobState.SUBMITTED.value,
                    CorrectionJobState.QUEUED.value,
                ),
            ).fetchone()
            is not None
        )

    def _submitted_inputs_complete(
        self, connection: sqlite3.Connection, job: DurableCorrectionJob
    ) -> bool:
        artifacts = self._artifacts_for_job(connection, job.job_id)
        inputs = {
            kind: tuple(item for item in artifacts if item.kind is kind)
            for kind in _REQUEST_INPUT_KINDS
        }
        if (
            len(inputs[CorrectionArtifactKind.REQUEST]) != 1
            or len(inputs[CorrectionArtifactKind.SOURCE_IMAGE]) != 1
        ):
            return False
        if (
            len(inputs[CorrectionArtifactKind.REFERENCE_BUNDLE]) > 1
            or len(inputs[CorrectionArtifactKind.USER_MASK]) > 1
        ):
            return False

        def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
            value: dict[str, object] = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate request key")
                value[key] = item
            return value

        try:
            request_bytes = self._read_artifact_record(inputs[CorrectionArtifactKind.REQUEST][0])
            request = loads_bounded(
                request_bytes,
                parse_constant=lambda _: (_ for _ in ()).throw(
                    ValueError("non-finite request value")
                ),
                object_pairs_hook=unique_object,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            if not isinstance(request, dict):
                return False
            source = inputs[CorrectionArtifactKind.SOURCE_IMAGE][0]
            bundles = inputs[CorrectionArtifactKind.REFERENCE_BUNDLE]
            masks = inputs[CorrectionArtifactKind.USER_MASK]
            bundle_required = (
                request.get("schema_version") == "0.6"
                and request.get("reference_bundle") is not None
            )
            if bundle_required and not bundles:
                return False
            return (
                correction_request_digest(
                    request_bytes,
                    self._read_artifact_record(source),
                    self._read_artifact_record(bundles[0]) if bundles else b"",
                    self._read_artifact_record(masks[0]) if masks else b"",
                )
                == job.request_sha256
            )
        except JsonDepthError:
            raise CorrectionJobIntegrityError("stored request nesting is invalid") from None
        except JsonEncodingError:
            raise CorrectionJobIntegrityError("stored request encoding is invalid") from None
        except CorrectionJobIntegrityError:
            raise
        except (CorrectionJobStoreError, TypeError, ValueError):
            return False

    def runnable_jobs(self) -> tuple[DurableCorrectionJob, ...]:
        """Return bounded queued work that may safely resume after restart."""

        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT job_id FROM correction_jobs
                WHERE state IN (?, ?) AND cancel_requested = 0
                  AND NOT (state = 'queued' AND job_id IN (
                      SELECT child_job_id FROM correction_placement_claims
                  ))
                ORDER BY created_at LIMIT ?
                """,
                (
                    CorrectionJobState.QUEUED.value,
                    CorrectionJobState.CANDIDATE_QUEUED.value,
                    self._limits.max_recovery_jobs + 1,
                ),
            ).fetchall()
            if len(rows) > self._limits.max_recovery_jobs:
                raise CorrectionJobLimitError(
                    "runnable correction recovery exceeds its configured bound"
                )
            return tuple(self._load_job(connection, str(row[0])) for row in rows)

    def retention_candidates(self, *, now: datetime | None = None) -> tuple[str, ...]:
        """List terminal jobs eligible for an explicit higher-level retention action."""

        evaluated_at = datetime.now(UTC) if now is None else _validate_time(now, "now")
        if self._limits.retention_seconds == 0:
            return ()
        cutoff = evaluated_at - timedelta(seconds=bounded_offset(self._limits.retention_seconds))
        terminal = tuple(state.value for state in CorrectionJobState if state.is_terminal)
        placeholders = ",".join("?" for _ in terminal)
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT job_id FROM correction_jobs
                WHERE state IN ({placeholders}) AND updated_at < ?
                  AND job_id NOT IN (
                      SELECT parent_job_id FROM correction_placement_publications
                      UNION SELECT child_job_id FROM correction_placement_publications
                  )
                ORDER BY updated_at LIMIT ?
                """,
                (*terminal, cutoff.isoformat(), self._limits.max_recovery_jobs),
            ).fetchall()
        return tuple(str(row[0]) for row in rows)

    @contextmanager
    def _connection(
        self, *, nonblocking: bool = False, busy_timeout_ms: int | None = None
    ) -> Iterator[sqlite3.Connection]:
        timeout_ms = 0 if nonblocking else self._limits.busy_timeout_ms
        if busy_timeout_ms is not None:
            timeout_ms = busy_timeout_ms
        database_path = self._validated_database_path()
        try:
            pre_connect = database_path.lstat()
        except FileNotFoundError as error:
            if self._database_identity is not None:
                raise CorrectionJobStoreError(
                    "correction database changed after startup"
                ) from error
            pre_connect = None
        except OSError as error:
            raise CorrectionJobStoreError("correction database identity is unavailable") from error
        try:
            connection = sqlite3.connect(
                database_path,
                timeout=bounded_wait(milliseconds_to_seconds(timeout_ms)),
                isolation_level=None,
            )
        except (OSError, sqlite3.Error) as error:
            raise CorrectionJobStoreError(
                "correction database could not be opened safely"
            ) from error
        try:
            self._validate_open_database(connection, pre_connect=pre_connect)
            connection.execute(f"PRAGMA busy_timeout = {bounded_int32(timeout_ms)}")
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            self._validate_open_database(connection, pre_connect=None)
        finally:
            connection.close()

    @contextmanager
    def guard_edit_reference_dispatch(
        self,
        job_id: str,
        request_sha256: str,
        dispatch: GeneratedSourceDispatch,
        check_media: Callable[[], bool],
    ) -> Iterator[bool]:
        """Hold the correction writer through one exact verifier admission decision."""

        dispatch.require_active()
        # The paid writer may already be held. Only wait for a separate correction database.
        if self._origin_pid != os.getpid() or self.database_path.samefile(dispatch.ledger_path):
            yield False
            return
        self._validate_handoff_files()
        wait = min(
            self._limits.busy_timeout_ms,
            int(max(0.0, dispatch.deadline - time.monotonic()) * 1_000),
        )
        with self._connection(busy_timeout_ms=wait) as connection:
            try:
                mode = connection.execute("PRAGMA journal_mode").fetchone()
                if mode == ("wal",):
                    connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                if getattr(error, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_BUSY:
                    raise EditReferenceStoreBusyError("correction store is busy") from error
                raise
            if mode != ("wal",):
                yield False
                return
            try:
                job = self._load_job(connection, job_id)
                current = (
                    job.state is CorrectionJobState.CANDIDATE_RUNNING
                    and not job.cancel_requested
                    and not job.deadline_expired
                    and job.request_sha256 == request_sha256
                    and check_media() is True
                )
                dispatch.require_active()
                yield current
            finally:
                connection.execute("ROLLBACK")

    @contextmanager
    def _handoff_reservation(self) -> Iterator[None]:
        """Private B; one nonblocking try, fresh WAL readers, rollback before invoke.

        The connection never escapes. No generation or token is committed. The zero
        wait per attempt is safety-bound; the release gate owns bounded retries.
        """
        if self._origin_pid != os.getpid():
            raise AutoReferenceRevokedError("automatic reference store belongs to another process")
        owner = (os.getpid(), threading.get_ident())
        failure: BaseException | None = None
        cleanup_failed = False
        reserved = False
        try:
            self._validate_handoff_files()
            with self._connection(nonblocking=True) as connection:
                mode = connection.execute("PRAGMA journal_mode").fetchone()
                if mode != ("wal",):
                    raise AutoReferenceRevokedError("automatic reference store requires WAL")
                connection.execute("BEGIN IMMEDIATE")
                reserved = True
                try:
                    yield
                except BaseException as error:
                    failure = error
                finally:
                    # Never operate on inherited SQLite handles after fork.
                    if owner != (os.getpid(), threading.get_ident()):
                        raise AutoReferenceRevokedError(
                            "automatic reference reservation owner changed"
                        )
                    self._validate_handoff_files()
                    connection.execute("ROLLBACK")
        except BaseException as error:
            if failure is None:
                failure = error
            else:
                cleanup_failed = True
        if failure is not None:
            if isinstance(failure, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                raise failure from None
            if not reserved:
                cause: BaseException | None = failure
                while cause is not None:
                    if (
                        isinstance(cause, sqlite3.Error)
                        and getattr(cause, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_BUSY
                    ):
                        with AUTHORITY_LOCK:
                            self._handoff_busy_count += 1
                        raise AutoReferenceHandoffBusyError("handoff_busy") from failure
                    cause = cause.__cause__
            if cleanup_failed or not isinstance(failure, AutoReferenceRevokedError):
                raise AutoReferenceRevokedError(
                    "automatic reference reservation failed"
                ) from failure
            raise failure

    def _validate_handoff_files(self) -> None:
        """Refuse aliases that could split SQLite's pathname-derived WAL authority."""
        database = self._validated_database_path()
        # Protocol-bound SQLite sidecar names; one link is a safety invariant.
        for suffix in ("", "-wal", "-shm"):
            path = database.with_name(database.name + suffix)
            try:
                identity = path.lstat()
            except FileNotFoundError:
                if suffix:
                    continue
                raise AutoReferenceRevokedError(
                    "automatic reference database is unavailable"
                ) from None
            if (
                path.is_symlink()
                or path.is_junction()
                or not stat.S_ISREG(identity.st_mode)
                or identity.st_nlink != 1
            ):
                raise AutoReferenceRevokedError(
                    "automatic reference database aliases are unsupported"
                )

    def _validate_open_database(
        self,
        connection: sqlite3.Connection,
        *,
        pre_connect: os.stat_result | None,
    ) -> None:
        path = self._validated_database_path()
        try:
            current = path.lstat()
        except OSError as error:
            raise CorrectionJobStoreError("correction database identity is unavailable") from error
        if not stat.S_ISREG(current.st_mode):
            raise CorrectionJobStoreError("correction database must be a regular file")
        if pre_connect is not None and not os.path.samestat(pre_connect, current):
            raise CorrectionJobStoreError("correction database changed while opening")
        if self._database_identity is None or self._store_instance_id is None:
            return
        if (current.st_dev, current.st_ino) != self._database_identity:
            raise CorrectionJobStoreError("correction database changed after startup")
        # Capture the floor before the read starts. A generation that another thread
        # commits and records after this point may be newer than this statement's
        # snapshot, so it must not count as a rollback.
        floor = self._generation_floor()
        try:
            # One statement, so the generation and both tokens come from one snapshot.
            row = connection.execute(
                "SELECT meta.schema_version, meta.store_instance_id, meta.commit_generation, "
                f"(SELECT token FROM {self._COMMIT_TOKEN_TABLE} "
                "WHERE generation = meta.commit_generation), "
                f"(SELECT token FROM {self._COMMIT_TOKEN_TABLE} WHERE generation = ?) "
                "FROM correction_store_meta AS meta",
                (-1 if floor is None else floor.generation,),
            ).fetchone()
        except sqlite3.Error as error:
            raise CorrectionJobStoreError("correction database identity is invalid") from error
        if (
            row is None
            or row[0] != self._SCHEMA_VERSION
            or row[1] != self._store_instance_id
            or type(row[2]) is not int
            or row[2] < 0
        ):
            raise CorrectionJobStoreError("correction database instance changed after startup")
        self._observe_generation(int(row[2]), floor=floor, token=row[3], token_at_floor=row[4])

    @property
    def _max_seen_generation(self) -> int:
        generation = self._commit_marks.generation
        return 0 if generation is None else generation

    def _generation_floor(self) -> CommitMark | None:
        return self._commit_marks.floor()

    def _observe_generation(
        self,
        generation: int,
        *,
        floor: CommitMark | None,
        token: object,
        token_at_floor: object,
    ) -> None:
        """Reject a rolled-back snapshot or a reused generation.

        A commit is recorded only after SQLite reports it durable, so any generation
        at or below the floor is visible to a statement that starts afterwards. A lower
        value therefore proves a rollback, not a concurrent commit. Each commit also
        stores a random token (``commit_identity``): a different or missing token at the
        floor generation proves that the file was restored and a later write reached a
        generation this process had already seen, so the lost commit is detected.
        """

        check = self._commit_marks.observe(
            floor=floor,
            generation=generation,
            token=token,
            token_at_floor=token_at_floor,
        )
        self._raise_for_commit_check(check, generation)

    def _record_committed_generation(self, generation: int, *, token: str) -> None:
        self._raise_for_commit_check(
            self._commit_marks.record_committed(generation, token),
            generation,
        )

    @staticmethod
    def _raise_for_commit_check(check: CommitCheck, generation: int) -> None:
        if check is CommitCheck.ROLLED_BACK:
            raise CorrectionJobStoreError("correction database generation moved backwards")
        if check is CommitCheck.REUSED:
            raise CorrectionJobStoreError(
                f"correction database commit generation was reused (generation {generation})"
            )
        if check is CommitCheck.TOKEN_INVALID:
            raise _missing_commit_token(generation)

    def _commit_write(self, connection: sqlite3.Connection) -> None:
        generation_row = connection.execute(
            "UPDATE correction_store_meta "
            "SET commit_generation = commit_generation + 1 "
            "RETURNING commit_generation"
        ).fetchone()
        if generation_row is None or type(generation_row[0]) is not int:
            raise CorrectionJobStoreError("correction database generation is unavailable")
        generation = int(generation_row[0])
        token = new_commit_token()
        try:
            connection.execute(
                f"INSERT INTO {self._COMMIT_TOKEN_TABLE} (generation, token) VALUES (?, ?)",
                (generation, token),
            )
        except sqlite3.IntegrityError as error:
            # Token rows are immutable, so an existing row means the counter went back.
            raise CorrectionJobStoreError(
                f"correction database commit generation was reused (generation {generation})"
            ) from error
        connection.execute("COMMIT")
        self._record_committed_generation(generation, token=token)

    def _validated_database_path(self) -> Path:
        parent = self._database_path.parent
        try:
            current_parent = resolve_project_path(
                self._project_root,
                parent,
                approved_directories=None,
                require_exists=True,
            )
            parent_stat = current_parent.stat()
            current = resolve_project_path(
                self._project_root,
                self._database_path,
                approved_directories=None,
            )
        except (OSError, ProjectPathError) as error:
            raise CorrectionJobStoreError(
                "correction database path changed outside the project"
            ) from error
        if (
            current_parent != parent
            or current != self._database_path
            or (parent_stat.st_dev, parent_stat.st_ino) != self._database_parent_identity
        ):
            raise CorrectionJobStoreError("correction database parent changed after startup")
        is_junction = getattr(self._database_path, "is_junction", lambda: False)
        if self._database_path.is_symlink() or is_junction():
            raise CorrectionJobStoreError("correction database path cannot be a link")
        try:
            database_stat = self._database_path.lstat()
        except FileNotFoundError as error:
            if self._database_identity is not None:
                raise CorrectionJobStoreError(
                    "correction database changed after startup"
                ) from error
        except OSError as error:
            raise CorrectionJobStoreError("correction database identity is unavailable") from error
        else:
            if not stat.S_ISREG(database_stat.st_mode):
                raise CorrectionJobStoreError("correction database must be a regular file")
        return current

    def _require_transaction_capacity(self, records: int) -> None:
        if records > self._limits.max_transaction_records:
            raise CorrectionJobLimitError(
                "correction transaction exceeds its configured record bound"
            )

    def _validate_artifact_root(self) -> None:
        is_junction = getattr(self._artifact_root, "is_junction", lambda: False)
        if self._artifact_root.is_symlink() or is_junction() or not self._artifact_root.is_dir():
            raise CorrectionJobStoreError("correction artifact root is not a safe directory")
        try:
            resolved = resolve_project_path(
                self._project_root,
                self._artifact_root,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction artifact root changed outside the project"
            ) from error
        root_stat = resolved.stat()
        if (
            resolved != self._artifact_root
            or (root_stat.st_dev, root_stat.st_ino) != self._artifact_root_identity
        ):
            raise CorrectionJobStoreError("correction artifact root changed after startup")

    def _validate_owned_artifact_path(
        self,
        path: Path,
        *,
        expected_identity: os.stat_result,
        expected_size: int,
        label: str,
    ) -> None:
        self._validate_artifact_root()
        try:
            current = path.lstat()
        except OSError as error:
            raise CorrectionJobStoreError(
                f"correction artifact {label} identity is unavailable"
            ) from error
        if (
            not stat.S_ISREG(current.st_mode)
            or current.st_size != expected_size
            or not os.path.samestat(expected_identity, current)
        ):
            raise CorrectionJobStoreError(
                f"correction artifact {label} path changed after its write"
            )

    def _unlink_artifact_if_owned(
        self,
        path: Path,
        expected_identity: os.stat_result,
    ) -> None:
        try:
            current = path.lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise CorrectionJobStoreError(
                "correction artifact staging cleanup could not validate ownership"
            ) from error
        if stat.S_ISREG(current.st_mode) and os.path.samestat(expected_identity, current):
            try:
                path.unlink()
            except OSError as error:
                raise CorrectionJobStoreError(
                    "correction artifact staging cleanup failed"
                ) from error

    def _read_stable_artifact(
        self,
        path: Path,
        *,
        expected_size: int,
        expected_identity: os.stat_result | None = None,
    ) -> bytes:
        self._validate_artifact_root()
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags)
            try:
                opened = os.fstat(descriptor)
                self._validate_artifact_root()
                current = resolve_project_path(
                    self._project_root,
                    path,
                    approved_directories=None,
                    require_exists=True,
                )
                if (
                    not stat.S_ISREG(opened.st_mode)
                    or opened.st_size != expected_size
                    or not os.path.samestat(opened, current.lstat())
                    or (
                        expected_identity is not None
                        and not os.path.samestat(expected_identity, opened)
                    )
                ):
                    raise CorrectionJobIntegrityError(
                        "correction artifact integrity validation failed"
                    )
                chunks: list[bytes] = []
                remaining = expected_size + 1
                while remaining > 0:
                    chunk = os.read(descriptor, min(remaining, 1_048_576))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                data = b"".join(chunks)
                finished = os.fstat(descriptor)
                if (
                    len(data) != expected_size
                    or not os.path.samestat(opened, finished)
                    or finished.st_size != expected_size
                ):
                    raise CorrectionJobIntegrityError(
                        "correction artifact integrity validation failed"
                    )
            finally:
                os.close(descriptor)
        except OSError as error:
            raise CorrectionJobStoreError("correction artifact could not be read") from error
        return data

    def _validated_artifact_directory(self, job_id: str, *, create: bool) -> Path:
        self._validate_artifact_root()
        directory = self._artifact_root / job_id
        is_junction = getattr(directory, "is_junction", lambda: False)
        if directory.is_symlink() or is_junction():
            raise CorrectionJobStoreError("correction artifact directory cannot be a link")
        if create:
            directory.mkdir(exist_ok=True)
        if not directory.is_dir():
            raise CorrectionJobStoreError("correction artifact directory is unavailable")
        try:
            resolved = resolve_project_path(
                self._project_root,
                directory,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction artifact directory changed outside the project"
            ) from error
        if resolved != directory:
            raise CorrectionJobStoreError("correction artifact directory changed after startup")
        return resolved

    def _validate_artifact_destination(
        self,
        job_id: str,
        target: Path,
        artifact_directory: Path,
    ) -> None:
        """Bind a published or already existing name to its own contained entry.

        ``target`` is built from the resolved job directory, so it resolves to itself
        unless the name is a link or junction, which is refused on every platform.
        """

        self._validated_artifact_directory(job_id, create=False)
        try:
            resolved_target = resolve_project_path(
                self._project_root,
                target,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise CorrectionJobStoreError(
                "correction artifact destination changed during its write"
            ) from error
        if resolved_target != target or resolved_target.parent != artifact_directory:
            raise CorrectionJobStoreError(
                "correction artifact destination changed during its write"
            )

    @contextmanager
    def _write_transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                self._commit_write(connection)
            except BaseException:
                _rollback(connection)
                raise

    def _reject_unknown_schema_before_ddl(self, connection: sqlite3.Connection) -> None:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'correction_store_meta'"
        ).fetchone()
        if exists is None:
            return
        versions = [
            row[0] for row in connection.execute("SELECT schema_version FROM correction_store_meta")
        ]
        if not versions:
            return
        known = (
            self._LEGACY_SCHEMA_VERSION,
            self._PRE_TOKEN_SCHEMA_VERSION,
            self._PRE_PLACEMENT_SCHEMA_VERSION,
            self._PRE_HANDOFF_SCHEMA_VERSION,
            self._PRE_POLICY_SCHEMA_VERSION,
            self._PRE_QUEUE_SCHEMA_VERSION,
            self._SCHEMA_VERSION,
        )
        if len(versions) != 1 or type(versions[0]) is not int or versions[0] not in known:
            raise CorrectionJobStoreError("correction database schema is incompatible")
        if versions[0] in (
            self._PRE_PLACEMENT_SCHEMA_VERSION,
            self._PRE_HANDOFF_SCHEMA_VERSION,
            self._PRE_POLICY_SCHEMA_VERSION,
            self._PRE_QUEUE_SCHEMA_VERSION,
            self._SCHEMA_VERSION,
        ):
            token_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (self._COMMIT_TOKEN_TABLE,),
            ).fetchone()
            if token_table is None:
                raise CorrectionJobStoreError("correction database commit token is missing")

    def _initialize(self) -> str:
        with self._connection() as connection:
            # The DDL below autocommits, so an unknown or newer schema is refused before
            # it can add tables to the file (WP12-A0 QA P3-1). The authoritative decision
            # is still taken again under ``BEGIN IMMEDIATE``.
            self._reject_unknown_schema_before_ddl(connection)
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
            if mode is None or str(mode[0]).lower() != "wal":
                raise CorrectionJobStoreError("correction database could not enable WAL mode")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS correction_store_meta (
                    schema_version INTEGER PRIMARY KEY,
                    store_instance_id TEXT,
                    commit_generation INTEGER
                );
                CREATE TABLE IF NOT EXISTS correction_jobs (
                    job_id TEXT PRIMARY KEY,
                    actor_id TEXT NOT NULL,
                    idempotency_key_sha256 TEXT NOT NULL UNIQUE,
                    request_sha256 TEXT NOT NULL,
                    state TEXT NOT NULL,
                    reason_code TEXT,
                    candidate_index INTEGER NOT NULL,
                    cancel_requested INTEGER NOT NULL,
                    version INTEGER NOT NULL,
                    etag TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deadline_at TEXT NOT NULL,
                    effective_preservation_mode TEXT,
                    preservation_mode_source TEXT,
                    candidate_review_mode TEXT,
                    auto_reference_records TEXT,
                    vlm_backend_sharing TEXT
                );
                CREATE TABLE IF NOT EXISTS correction_multipass_vlm_budgets (
                    job_id TEXT PRIMARY KEY REFERENCES correction_jobs(job_id),
                    initial_calls INTEGER NOT NULL CHECK(initial_calls >= 0),
                    remaining_calls INTEGER NOT NULL CHECK(remaining_calls >= 0)
                );
                CREATE TABLE IF NOT EXISTS correction_multipass_vlm_unlimited (
                    job_id TEXT PRIMARY KEY REFERENCES correction_jobs(job_id),
                    spent_calls INTEGER NOT NULL CHECK(spent_calls >= 0)
                );
                CREATE TABLE IF NOT EXISTS correction_multipass_vlm_calls (
                    job_id TEXT NOT NULL REFERENCES correction_jobs(job_id),
                    call_id TEXT NOT NULL,
                    PRIMARY KEY(job_id, call_id)
                );
                CREATE TABLE IF NOT EXISTS correction_events (
                    sequence_number INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    job_id TEXT NOT NULL,
                    from_state TEXT,
                    to_state TEXT NOT NULL,
                    reason_code TEXT,
                    occurred_at TEXT NOT NULL,
                    job_version INTEGER NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES correction_jobs(job_id)
                );
                CREATE TABLE IF NOT EXISTS correction_artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    relative_path TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES correction_jobs(job_id)
                );
                CREATE TABLE IF NOT EXISTS correction_candidates (
                    job_id TEXT NOT NULL,
                    ordinal INTEGER NOT NULL,
                    service_id TEXT NOT NULL,
                    pipeline_status TEXT NOT NULL,
                    result_sha256 TEXT NOT NULL,
                    result_artifact_id TEXT NOT NULL,
                    raw_candidate_artifact_id TEXT,
                    reason_codes_json TEXT NOT NULL,
                    production_eligible INTEGER NOT NULL,
                    evaluation_only INTEGER NOT NULL,
                    reviewable INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (job_id, ordinal),
                    FOREIGN KEY (job_id) REFERENCES correction_jobs(job_id),
                    FOREIGN KEY (result_artifact_id)
                        REFERENCES correction_artifacts(artifact_id),
                    FOREIGN KEY (raw_candidate_artifact_id)
                        REFERENCES correction_artifacts(artifact_id)
                );
                CREATE TABLE IF NOT EXISTS correction_authorizations (
                    authorization_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    service_id TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    review_bundle_sha256 TEXT NOT NULL,
                    config_sha256 TEXT NOT NULL,
                    payload_artifact_id TEXT NOT NULL UNIQUE,
                    idempotency_key_sha256 TEXT NOT NULL UNIQUE,
                    etag TEXT NOT NULL,
                    expires_at TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE (job_id, service_id),
                    FOREIGN KEY (job_id) REFERENCES correction_jobs(job_id),
                    FOREIGN KEY (payload_artifact_id)
                        REFERENCES correction_artifacts(artifact_id)
                );
                CREATE TABLE IF NOT EXISTS correction_placement_publications (
                    proposal_id TEXT PRIMARY KEY,
                    parent_job_id TEXT NOT NULL UNIQUE REFERENCES correction_jobs(job_id),
                    parent_actor_id TEXT NOT NULL,
                    parent_etag TEXT NOT NULL,
                    proposal_artifact_id TEXT NOT NULL UNIQUE
                        REFERENCES correction_artifacts(artifact_id),
                    proposal_sha256 TEXT NOT NULL,
                    planning_evidence_sha256 TEXT NOT NULL,
                    child_job_id TEXT NOT NULL UNIQUE,
                    child_request_sha256 TEXT NOT NULL,
                    config_sha256 TEXT NOT NULL,
                    deadline_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS correction_placement_decisions (
                    proposal_id TEXT PRIMARY KEY
                        REFERENCES correction_placement_publications(proposal_id),
                    proposal_sha256 TEXT NOT NULL,
                    decision_id TEXT NOT NULL UNIQUE,
                    reviewer_id TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK (decision IN ('accept', 'reject')),
                    decided_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS correction_placement_claims (
                    proposal_id TEXT PRIMARY KEY
                        REFERENCES correction_placement_publications(proposal_id),
                    child_job_id TEXT NOT NULL UNIQUE REFERENCES correction_jobs(job_id),
                    decision_id TEXT NOT NULL UNIQUE
                        REFERENCES correction_placement_decisions(decision_id)
                );
                CREATE TABLE IF NOT EXISTS correction_placement_dispatches (
                    proposal_id TEXT PRIMARY KEY
                        REFERENCES correction_placement_claims(proposal_id),
                    child_job_id TEXT NOT NULL UNIQUE REFERENCES correction_jobs(job_id),
                    authorization_id TEXT NOT NULL UNIQUE
                        REFERENCES correction_authorizations(authorization_id),
                    candidate_index INTEGER NOT NULL CHECK (candidate_index = 0),
                    dispatched_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS correction_placement_publications_no_update
                BEFORE UPDATE ON correction_placement_publications BEGIN
                    SELECT RAISE(ABORT, 'placement publications are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_publications_no_delete
                BEFORE DELETE ON correction_placement_publications BEGIN
                    SELECT RAISE(ABORT, 'placement publications are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_decisions_no_update
                BEFORE UPDATE ON correction_placement_decisions BEGIN
                    SELECT RAISE(ABORT, 'placement decisions are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_decisions_no_delete
                BEFORE DELETE ON correction_placement_decisions BEGIN
                    SELECT RAISE(ABORT, 'placement decisions are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_claims_no_update
                BEFORE UPDATE ON correction_placement_claims BEGIN
                    SELECT RAISE(ABORT, 'placement claims are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_claims_no_delete
                BEFORE DELETE ON correction_placement_claims BEGIN
                    SELECT RAISE(ABORT, 'placement claims are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_dispatches_no_update
                BEFORE UPDATE ON correction_placement_dispatches BEGIN
                    SELECT RAISE(ABORT, 'placement dispatches are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_placement_dispatches_no_delete
                BEFORE DELETE ON correction_placement_dispatches BEGIN
                    SELECT RAISE(ABORT, 'placement dispatches are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_events_no_update
                BEFORE UPDATE ON correction_events BEGIN
                    SELECT RAISE(ABORT, 'correction events are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_events_no_delete
                BEFORE DELETE ON correction_events BEGIN
                    SELECT RAISE(ABORT, 'correction events are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_artifacts_no_update
                BEFORE UPDATE ON correction_artifacts BEGIN
                    SELECT RAISE(ABORT, 'correction artifacts are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_artifacts_no_delete
                BEFORE DELETE ON correction_artifacts BEGIN
                    SELECT RAISE(ABORT, 'correction artifacts are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_candidates_no_update
                BEFORE UPDATE ON correction_candidates BEGIN
                    SELECT RAISE(ABORT, 'correction candidates are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_candidates_no_delete
                BEFORE DELETE ON correction_candidates BEGIN
                    SELECT RAISE(ABORT, 'correction candidates are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_authorizations_no_update
                BEFORE UPDATE ON correction_authorizations BEGIN
                    SELECT RAISE(ABORT, 'correction authorizations are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS correction_authorizations_no_delete
                BEFORE DELETE ON correction_authorizations BEGIN
                    SELECT RAISE(ABORT, 'correction authorizations are immutable');
                END;
                """
                + commit_token_table_sql(self._COMMIT_TOKEN_TABLE)
            )
            connection.execute("BEGIN IMMEDIATE")
            try:
                columns = {
                    str(row[1])
                    for row in connection.execute(
                        "PRAGMA table_info(correction_store_meta)"
                    ).fetchall()
                }
                if "store_instance_id" not in columns:
                    connection.execute(
                        "ALTER TABLE correction_store_meta ADD COLUMN store_instance_id TEXT"
                    )
                if "commit_generation" not in columns:
                    connection.execute(
                        "ALTER TABLE correction_store_meta ADD COLUMN commit_generation INTEGER"
                    )
                job_columns = {
                    str(row[1]) for row in connection.execute("PRAGMA table_info(correction_jobs)")
                }
                # Legacy jobs remain null; never fabricate historical policy provenance.
                for column in (
                    "effective_preservation_mode",
                    "preservation_mode_source",
                    "candidate_review_mode",
                    "vlm_backend_sharing",
                ):
                    if column not in job_columns:
                        connection.execute(f"ALTER TABLE correction_jobs ADD COLUMN {column} TEXT")
                if "auto_reference_records" not in job_columns:
                    # C11 round 4 (F2): every row present before this column was created by an
                    # older binary, so it is stamped legacy here, once, in this transaction; a
                    # row written later without the field stays NULL and its replay refuses.
                    connection.execute(
                        "ALTER TABLE correction_jobs ADD COLUMN auto_reference_records TEXT"
                    )
                    connection.execute(
                        "UPDATE correction_jobs SET auto_reference_records = ?",
                        (AUTO_REFERENCE_RECORDS_LEGACY,),
                    )
                rows = connection.execute(
                    "SELECT schema_version, store_instance_id, commit_generation "
                    "FROM correction_store_meta"
                ).fetchall()
                if not rows:
                    instance_id = uuid4().hex
                    connection.execute(
                        "INSERT INTO correction_store_meta "
                        "(schema_version, store_instance_id, commit_generation) "
                        "VALUES (?, ?, 0)",
                        (self._SCHEMA_VERSION, instance_id),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0] == self._LEGACY_SCHEMA_VERSION
                    and rows[0][1] is None
                    and rows[0][2] is None
                ):
                    instance_id = uuid4().hex
                    connection.execute(
                        "UPDATE correction_store_meta "
                        "SET schema_version = ?, store_instance_id = ?, "
                        "commit_generation = 0",
                        (self._SCHEMA_VERSION, instance_id),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0] == self._PRE_TOKEN_SCHEMA_VERSION
                    and isinstance(rows[0][1], str)
                    and re.fullmatch(r"[0-9a-f]{32}", rows[0][1]) is not None
                    and rows[0][2] is None
                ):
                    instance_id = str(rows[0][1])
                    connection.execute(
                        "UPDATE correction_store_meta "
                        "SET schema_version = ?, commit_generation = 0",
                        (self._SCHEMA_VERSION,),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0] == self._PRE_TOKEN_SCHEMA_VERSION
                    and isinstance(rows[0][1], str)
                    and re.fullmatch(r"[0-9a-f]{32}", rows[0][1]) is not None
                    and type(rows[0][2]) is int
                    and rows[0][2] >= 0
                ):
                    # Additive migration: existing rows are untouched; the token of the
                    # next commit becomes the first one a reader can compare.
                    instance_id = str(rows[0][1])
                    connection.execute(
                        "UPDATE correction_store_meta SET schema_version = ?",
                        (self._SCHEMA_VERSION,),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0]
                    in (
                        self._PRE_PLACEMENT_SCHEMA_VERSION,
                        self._PRE_HANDOFF_SCHEMA_VERSION,
                        self._PRE_POLICY_SCHEMA_VERSION,
                        self._PRE_QUEUE_SCHEMA_VERSION,
                        self._SCHEMA_VERSION,
                    )
                    and isinstance(rows[0][1], str)
                    and re.fullmatch(r"[0-9a-f]{32}", rows[0][1]) is not None
                    and type(rows[0][2]) is int
                    and rows[0][2] >= 0
                ):
                    instance_id = str(rows[0][1])
                    current_token = connection.execute(
                        f"SELECT token FROM {self._COMMIT_TOKEN_TABLE} WHERE generation = ?",
                        (rows[0][2],),
                    ).fetchone()
                    if current_token is None or not is_commit_token(current_token[0]):
                        raise _missing_commit_token(rows[0][2])
                    if rows[0][0] in (
                        self._PRE_PLACEMENT_SCHEMA_VERSION,
                        self._PRE_HANDOFF_SCHEMA_VERSION,
                        self._PRE_POLICY_SCHEMA_VERSION,
                        self._PRE_QUEUE_SCHEMA_VERSION,
                    ):
                        connection.execute(
                            "UPDATE correction_store_meta SET schema_version = ?",
                            (self._SCHEMA_VERSION,),
                        )
                else:
                    raise CorrectionJobStoreError("correction database schema is incompatible")
                initialize_queue(connection)
                self._commit_write(connection)
            except BaseException:
                _rollback(connection)
                raise
        return instance_id

    @staticmethod
    def _insert_event(
        connection: sqlite3.Connection,
        *,
        job_id: str,
        from_state: CorrectionJobState | None,
        to_state: CorrectionJobState,
        reason_code: str | None,
        occurred_at: datetime,
        version: int,
    ) -> None:
        connection.execute(
            """
            INSERT INTO correction_events
                (event_id, job_id, from_state, to_state, reason_code,
                 occurred_at, job_version)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"event-{uuid4().hex}",
                job_id,
                None if from_state is None else from_state.value,
                to_state.value,
                reason_code,
                occurred_at.isoformat(),
                version,
            ),
        )

    @staticmethod
    def _load_job(
        connection: sqlite3.Connection,
        job_id: str,
    ) -> DurableCorrectionJob:
        row = connection.execute(
            """
            SELECT job_id, actor_id, request_sha256, state, reason_code, candidate_index,
                   cancel_requested, version, etag, created_at, updated_at, deadline_at,
                   effective_preservation_mode, preservation_mode_source, candidate_review_mode,
                   auto_reference_records, vlm_backend_sharing
            FROM correction_jobs WHERE job_id = ?
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise CorrectionJobConflictError("correction job does not exist")
        return _job_from_row(row)


class _TransactionPlacementReader:
    """Read-only view of the store bound to one open write transaction (R3 I3).

    It offers exactly the read methods the placement evidence validators use, answered
    through the transaction's own connection, so a terminal transition re-resolves its
    proof against the same snapshot it is about to commit, without a nested
    transaction. It has no write method.
    """

    __slots__ = ("_connection", "_store")

    def __init__(self, store: CorrectionJobStore, connection: sqlite3.Connection) -> None:
        self._store = store
        self._connection = connection

    @property
    def max_stopped_placement_evidence_bytes(self) -> int:
        return self._store.max_stopped_placement_evidence_bytes

    def get_job(self, job_id: str) -> DurableCorrectionJob | None:
        _validate_identifier(job_id, "job_id")
        row = self._connection.execute(
            "SELECT 1 FROM correction_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        return None if row is None else self._store._load_job(self._connection, job_id)

    def artifacts_for_job(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]:
        _validate_identifier(job_id, "job_id")
        return self._store._artifacts_for_job(self._connection, job_id)

    def read_artifact(self, artifact_id: str) -> bytes:
        _validate_identifier(artifact_id, "artifact_id")
        return self._store._read_artifact(self._connection, artifact_id)

    def placement_decision(self, proposal_id: str) -> PlacementDecisionRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        return self._store._load_placement_decision(self._connection, proposal_id)

    def get_placement_publication(self, proposal_id: str) -> PlacementPublicationRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        return self._store._load_placement_publication(self._connection, proposal_id)


class AutoReferenceUse:
    """Registry-minted authority to hand one job's automatic reference bytes to consumers.

    It binds one job, its exact stored bundle digest and the bundle expiry. It is never
    serialized: only ``ReviewedExecutionRegistry`` mints it, and a pipeline input rebuilt
    from public fields has none. Every consumer of automatic reference bytes (editor,
    compiler, preflight, reference cap, sent-edit planning, technical and visual
    verification, the composite final check and the identity judgement) runs through
    ``dispatch``, which checks authority, holds the job's use lease for the whole call
    and rechecks afterwards. Between dispatches no lease is held, so a purge can complete
    there and the next dispatch is refused. One accessor admits one call at a time; a
    call from inside another is refused, so exclusive leases never nest.
    """

    __slots__ = ("__weakref__", "_issuer")

    def __init__(
        self,
        issuer: ReviewedExecutionRegistry,
        *,
        _key: object,
    ) -> None:
        if _key is not _AUTO_REFERENCE_MINT or type(self) is not AutoReferenceUse:
            raise AutoReferenceRevokedError("automatic reference use is not registry minted")
        self._issuer = ref(issuer)

    def _registry(self) -> ReviewedExecutionRegistry:
        from image_correction.reviewed_authorizations import ReviewedExecutionRegistry

        # Never invoke an override supplied by an unregistered subclass.
        if type(self) is not AutoReferenceUse:
            raise AutoReferenceRevokedError("automatic reference use type is invalid")
        issuer_ref = getattr(self, "_issuer", None)
        issuer = issuer_ref() if type(issuer_ref) is ref else None
        if type(issuer) is not ReviewedExecutionRegistry:
            raise AutoReferenceRevokedError("automatic reference issuer is no longer live")
        issuer._auto_reference_grant(self)
        return issuer

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> NoReturn:
        raise TypeError("automatic reference use cannot be serialized or copied")

    @property
    def job_id(self) -> str:
        return self._registry()._auto_reference_grant(self).authorization.job_id

    def require_current(self) -> None:
        """Fail fast between split subcalls of one dispatched consumer (no lease)."""

        self._registry()._check_auto_reference_grant(self)

    def dispatch[**P, T](self, consumer: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> T:
        """Run ``consumer`` under the use lease; its return stands only if still current."""

        issuer = AutoReferenceUse._registry(self)
        grant = issuer._auto_reference_grant(self)
        if not grant.active.acquire(blocking=False):
            raise AutoReferenceUseNestedError("automatic reference use cannot nest")
        owner = object()
        context_token = _AUTO_REFERENCE_DISPATCH.set(owner)
        with AUTHORITY_LOCK:
            grant.dispatch_owner.append(owner)
        try:
            with issuer._dispatch_auto_reference_grant(self, consumer):
                return consumer(*args, **kwargs)
        finally:
            with AUTHORITY_LOCK:
                grant.dispatch_owner.clear()
            _AUTO_REFERENCE_DISPATCH.reset(context_token)
            grant.active.release()


def validate_auto_reference_subject(
    use: AutoReferenceUse | None, job_id: str, store: CorrectionJobStore | None
) -> None:
    """Compare the carrying input's subject independently of the supplied authority."""
    if type(use) is not AutoReferenceUse:
        raise AutoReferenceRevokedError("automatic reference use authority is missing or invalid")
    issuer = AutoReferenceUse._registry(use)
    grant = issuer._auto_reference_grant(use)
    if grant.authorization.job_id != job_id or issuer.store is not store:
        raise AutoReferenceRevokedError("automatic reference use subject differs")
    AutoReferenceUse.require_current(use)


def dispatch_auto_reference_use[**P, T](
    use: AutoReferenceUse | None,
    carries_automatic_references: bool,
    consumer: Callable[P, T],
    /,
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """The single accessor through which automatic reference bytes reach any consumer.

    Without automatic references and without authority the consumer runs unchanged, so
    references-off requests, prompts and results stay byte-identical. Automatic
    references without registry-minted authority are refused before any call.
    """

    if use is None:
        if carries_automatic_references:
            raise AutoReferenceRevokedError("automatic reference use authority is missing")
        return consumer(*args, **kwargs)
    if type(use) is not AutoReferenceUse:
        raise AutoReferenceRevokedError("automatic reference use authority is invalid")
    return AutoReferenceUse.dispatch(use, consumer, *args, **kwargs)


def _job_from_row(row: tuple[object, ...]) -> DurableCorrectionJob:
    mode = None if row[12] is None else str(row[12])
    source = None if row[13] is None else str(row[13])
    review_mode = None if row[14] is None else str(row[14])
    if review_mode not in (None, "automatic", "always_review", "policy_selectable"):
        raise CorrectionJobIntegrityError("stored candidate review mode is invalid")
    records = None if row[15] is None else str(row[15])
    if records not in (None, AUTO_REFERENCE_RECORDS_LEGACY, AUTO_REFERENCE_RECORDS_CURRENT):
        raise CorrectionJobIntegrityError("stored auto-reference record format is invalid")
    sharing = None
    if row[16] is not None:
        try:
            sharing = validate_json_bounded(
                _StoredSharing, str(row[16]), max_depth=MAX_STORED_JSON_DEPTH, strict=True
            ).root
        except ValueError as error:
            raise CorrectionJobIntegrityError("stored VLM sharing record is invalid") from error
    if (mode, source) != (None, None) and (
        mode not in ("semantic", "pixel_exact") or source not in ("request", "deployment_default")
    ):
        raise CorrectionJobIntegrityError("stored preservation mode/source is invalid")
    return DurableCorrectionJob(
        job_id=str(row[0]),
        actor_id=str(row[1]),
        request_sha256=str(row[2]),
        state=CorrectionJobState(str(row[3])),
        reason_code=None if row[4] is None else str(row[4]),
        candidate_index=int(str(row[5])),
        cancel_requested=bool(row[6]),
        version=int(str(row[7])),
        etag=str(row[8]),
        created_at=datetime.fromisoformat(str(row[9])),
        updated_at=datetime.fromisoformat(str(row[10])),
        deadline_at=datetime.fromisoformat(str(row[11])),
        effective_preservation_mode=cast(Literal["semantic", "pixel_exact"] | None, mode),
        preservation_mode_source=cast(Literal["request", "deployment_default"] | None, source),
        candidate_review_mode=cast(
            Literal["automatic", "always_review", "policy_selectable"] | None, review_mode
        ),
        auto_reference_records=records,
        vlm_backend_sharing=sharing,
    )


def _artifact_from_row(row: tuple[object, ...]) -> CorrectionArtifactRecord:
    return CorrectionArtifactRecord(
        artifact_id=str(row[0]),
        job_id=str(row[1]),
        kind=CorrectionArtifactKind(str(row[2])),
        media_type=str(row[3]),
        sha256=str(row[4]),
        size_bytes=int(str(row[5])),
        relative_path=str(row[6]),
        created_at=datetime.fromisoformat(str(row[7])),
    )


def _certified_composite(
    summary: dict[str, Any], artifacts: Mapping[str, CorrectionArtifactRecord]
) -> CorrectionArtifactRecord | None:
    """The composite final artifact when the stored report proves zero outside mismatch.

    Safety-bound: anything less than a measured, zero-mismatch composited final (a missing
    field, a ``no_op``, a digest that names another artifact) is not certified, and the
    caller then delivers the raw candidate instead of the composite.
    """

    from image_correction.deterministic_composite import COMPOSITE_VERIFICATION_SCHEMA

    composite = summary.get("composite")
    technical = summary.get("technical_report")
    if not isinstance(composite, dict) or not isinstance(technical, dict):
        return None
    provenance = composite.get("provenance")
    metrics = technical.get("pixel_metrics")
    if not isinstance(provenance, dict) or not isinstance(metrics, dict):
        return None
    final_id = composite.get("artifact_id")
    artifact = artifacts.get(final_id) if isinstance(final_id, str) else None
    counts = (
        provenance.get("outside_mismatch_pixels"),
        provenance.get("core_mismatch_pixels"),
        provenance.get("band_out_of_range_pixels"),
        metrics.get("outside_support_changed_pixels"),
    )
    if (
        artifact is None
        or artifact.kind is not CorrectionArtifactKind.COMPOSITE_CANDIDATE
        or artifact.sha256 != provenance.get("final_sha256")
        or provenance.get("outcome") != "composited"
        or provenance.get("verification_schema") != COMPOSITE_VERIFICATION_SCHEMA
        or provenance.get("editor_outside_preservation_claimed") is not False
        or technical.get("outcome") != "passed"
        or any(type(count) is not int or count != 0 for count in counts)
    ):
        return None
    return artifact


def _stored_source_sha256(artifacts: Iterable[CorrectionArtifactRecord]) -> str | None:
    """The digest of the job's one stored source image; None unless there is exactly one."""

    digests = [
        item.sha256 for item in artifacts if item.kind is CorrectionArtifactKind.SOURCE_IMAGE
    ]
    return digests[0] if len(digests) == 1 else None


def _raw_report_source_bound(
    summary: dict[str, Any], composite: dict[str, Any], technical: dict[str, Any], stored: str
) -> bool:
    """Whether a composite's raw technical report names a source linked to the stored one.

    The raw report names the image the editor was sent: the downscaled source on a decision-35
    route, the previous pass's final on a decision-301d chain. Both are bound by the composite
    provenance, which records the sent digest beside its source (and its resize evidence,
    validated by the model). That source is the job's stored one directly, or through the
    stored chain back to the original. Any link that does not hold fails closed.
    """

    from image_correction.candidate_coordinator import _stored_chain_origin
    from image_correction.deterministic_composite import CompositeProvenance

    try:
        provenance = CompositeProvenance.model_validate(composite.get("provenance"))
    except ValueError:
        return False
    linked = (
        _stored_chain_origin(summary, provenance)
        if "chained_support" in summary
        else provenance.source_sha256
    )
    return linked == stored and technical.get("source_sha256") == (
        provenance.sent_source_sha256 or provenance.source_sha256
    )


def _raw_candidate_structurally_verified(
    summary: dict[str, Any], raw: CorrectionArtifactRecord, source_sha256: str | None
) -> bool:
    """Whether the hash-bound report says the raw bytes at ``raw`` are a sound image.

    Safety-bound: a raw candidate that was never human-reviewable (its composite failed) is
    delivered only when its raw technical report did not fail, for exactly the bytes served
    and against a source bound to the job's stored one (``source_sha256``; none stored fails
    closed): directly without a composite, through the composite provenance with one (a
    downscaled or chained route sends another image, see ``_raw_report_source_bound``).
    ``failed`` is the structural outcome (source identity, size, digest, decoding, invalid
    mask), so an undecodable or foreign image is never handed out as unverified. Quality drift
    (``not_completed``, ``needs_review``) is normal for a composite route, whose composite
    exists to repair it, and travels as the unverified label instead.
    """

    composite = summary.get("composite")
    # With a composite the stored ``technical_report`` describes the final, not the raw.
    technical = (
        composite.get("raw_technical_report")
        if isinstance(composite, dict)
        else summary.get("technical_report")
    )
    candidate = summary.get("candidate")
    if (
        source_sha256 is None
        or not isinstance(technical, dict)
        or technical.get("outcome") not in {"passed", "not_completed", "needs_review"}
        or technical.get("candidate_sha256") != raw.sha256
        or not isinstance(candidate, dict)
        or candidate.get("sha256") != raw.sha256
    ):
        return False
    if isinstance(composite, dict):
        return _raw_report_source_bound(summary, composite, technical, source_sha256)
    return technical.get("source_sha256") == source_sha256


def _parse_deliverable(record: CorrectionArtifactRecord, data: bytes) -> DurableDeliverable:
    """Decode one stored DELIVERABLE record; any malformed field is an integrity failure."""

    try:
        raw = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(raw, dict) or raw.get("schema") != _DELIVERABLE_SCHEMA:
            raise ValueError("deliverable schema is unknown")
        kind, sha256, artifact_id = raw["kind"], raw["sha256"], raw["artifact_id"]
        state = CorrectionJobState(raw["state"])
        version, index = raw["transition_version"], raw["candidate_index"]
        if (
            raw["job_id"] != record.job_id
            or kind not in _DELIVERABLE_KINDS
            or not isinstance(sha256, str)
            or SHA256_HEX.fullmatch(sha256) is None
            or not isinstance(artifact_id, str)
            or not _IDENTIFIER.fullmatch(artifact_id)
            or state not in _LABEL_STATES
            or type(version) is not int
            or version < 1
            or type(index) is not int
            or index < 0
        ):
            raise ValueError("deliverable fields are invalid")
        return DurableDeliverable(
            job_id=record.job_id,
            kind=kind,
            artifact_id=artifact_id,
            sha256=sha256,
            label=DeliverableLabel.from_record(raw),
            state=state,
            candidate_index=index,
            transition_version=version,
            record_artifact_id=record.artifact_id,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise CorrectionJobIntegrityError("deliverable record is malformed") from error


def _candidate_from_row(row: tuple[object, ...]) -> CandidateAttemptRecord:
    try:
        reasons = loads_bounded(str(row[7]), max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        raise CorrectionJobStoreError("stored candidate reason codes are invalid") from None
    if not isinstance(reasons, list) or any(not isinstance(item, str) for item in reasons):
        raise CorrectionJobStoreError("stored candidate reason codes are invalid")
    return CandidateAttemptRecord(
        job_id=str(row[0]),
        ordinal=int(str(row[1])),
        service_id=str(row[2]),
        pipeline_status=str(row[3]),
        result_sha256=str(row[4]),
        result_artifact_id=str(row[5]),
        raw_candidate_artifact_id=None if row[6] is None else str(row[6]),
        reason_codes=tuple(reasons),
        production_eligible=bool(row[8]),
        evaluation_only=bool(row[9]),
        reviewable=bool(row[10]),
        created_at=datetime.fromisoformat(str(row[11])),
    )


def _authorization_from_row(row: tuple[object, ...]) -> CorrectionAuthorizationRecord:
    return CorrectionAuthorizationRecord(
        authorization_id=str(row[0]),
        job_id=str(row[1]),
        actor_id=str(row[2]),
        service_id=str(row[3]),
        capability_id=str(row[4]),
        request_sha256=str(row[5]),
        review_bundle_sha256=str(row[6]),
        config_sha256=str(row[7]),
        payload_artifact_id=str(row[8]),
        etag=str(row[9]),
        expires_at=None if row[10] is None else datetime.fromisoformat(str(row[10])),
        created_at=datetime.fromisoformat(str(row[11])),
    )


def _validate_candidate(record: CandidateAttemptRecord) -> None:
    if not isinstance(record, CandidateAttemptRecord):
        raise TypeError("candidate record is invalid")
    _validate_identifier(record.job_id, "candidate job_id")
    _validate_identifier(record.service_id, "candidate service_id")
    _validate_identifier(record.pipeline_status, "candidate pipeline_status")
    _validate_sha256(record.result_sha256, "candidate result_sha256")
    _validate_identifier(record.result_artifact_id, "candidate result_artifact_id")
    if record.raw_candidate_artifact_id is not None:
        _validate_identifier(
            record.raw_candidate_artifact_id,
            "candidate raw_candidate_artifact_id",
        )
    if type(record.ordinal) is not int or record.ordinal < 0:
        raise ValueError("candidate ordinal is invalid")
    if len(record.reason_codes) > 32 or len(record.reason_codes) != len(set(record.reason_codes)):
        raise ValueError("candidate reason codes are invalid")
    for reason in record.reason_codes:
        _validate_reason(reason)
    if record.evaluation_only and record.production_eligible:
        raise ValueError("an evaluation-only candidate cannot be production eligible")
    _validate_time(record.created_at, "candidate created_at")


def _validate_authorization(record: CorrectionAuthorizationRecord) -> None:
    if not isinstance(record, CorrectionAuthorizationRecord):
        raise TypeError("authorization record is invalid")
    for label, value in (
        ("authorization_id", record.authorization_id),
        ("job_id", record.job_id),
        ("actor_id", record.actor_id),
        ("service_id", record.service_id),
        ("capability_id", record.capability_id),
        ("payload_artifact_id", record.payload_artifact_id),
    ):
        _validate_identifier(value, label)
    for label, value in (
        ("request_sha256", record.request_sha256),
        ("review_bundle_sha256", record.review_bundle_sha256),
        ("config_sha256", record.config_sha256),
        ("etag", record.etag),
    ):
        _validate_sha256(value, label)
    _validate_time(record.created_at, "authorization created_at")
    if record.expires_at is not None:
        _validate_time(record.expires_at, "authorization expires_at")
        if record.expires_at <= record.created_at:
            raise ValueError("authorization expiry must follow creation")


def _validate_placement_publication(record: PlacementPublicationRecord) -> None:
    if type(record) is not PlacementPublicationRecord:
        raise TypeError("placement publication record is invalid")
    for name in (
        "proposal_id",
        "parent_job_id",
        "parent_actor_id",
        "proposal_artifact_id",
        "child_job_id",
    ):
        _validate_identifier(getattr(record, name), name)
    for name in (
        "parent_etag",
        "proposal_sha256",
        "planning_evidence_sha256",
        "child_request_sha256",
        "config_sha256",
    ):
        _validate_sha256(getattr(record, name), name)
    _validate_time(record.created_at, "publication created_at")
    _validate_time(record.deadline_at, "publication deadline_at")
    if record.child_job_id == record.parent_job_id or record.deadline_at <= record.created_at:
        raise ValueError("placement publication child or deadline is invalid")


def _validate_placement_decision(record: PlacementDecisionRecord) -> None:
    if type(record) is not PlacementDecisionRecord:
        raise TypeError("placement decision record is invalid")
    for name in ("proposal_id", "decision_id", "reviewer_id"):
        _validate_identifier(getattr(record, name), name)
    _validate_sha256(record.proposal_sha256, "proposal_sha256")
    if type(record.decision) is not str or record.decision not in {"accept", "reject"}:
        raise ValueError("placement decision must be accept or reject")
    _validate_time(record.decided_at, "decided_at")


def _authorization_identity(record: CorrectionAuthorizationRecord) -> tuple[str, ...]:
    return (
        record.authorization_id,
        record.job_id,
        record.actor_id,
        record.service_id,
        record.capability_id,
        record.request_sha256,
        record.review_bundle_sha256,
        record.config_sha256,
        record.payload_artifact_id,
        record.etag,
        "" if record.expires_at is None else record.expires_at.isoformat(),
    )


def _job_etag(
    *,
    job_id: str,
    actor_id: str,
    request_sha256: str,
    state: CorrectionJobState,
    reason_code: str | None,
    candidate_index: int,
    cancel_requested: bool,
    version: int,
    updated_at: datetime,
    deadline_at: datetime,
    effective_preservation_mode: str | None = None,
    preservation_mode_source: str | None = None,
    candidate_review_mode: str | None = None,
) -> str:
    payload = json.dumps(
        {
            **(
                {
                    "effective_preservation_mode": effective_preservation_mode,
                    "preservation_mode_source": preservation_mode_source,
                }
                if effective_preservation_mode is not None
                else {}
            ),
            **(
                {"candidate_review_mode": candidate_review_mode}
                if candidate_review_mode is not None
                else {}
            ),
            "cancel_requested": cancel_requested,
            "candidate_index": candidate_index,
            "deadline_at": deadline_at.isoformat(),
            "job_id": job_id,
            "actor_id": actor_id,
            "reason_code": reason_code,
            "request_sha256": request_sha256,
            "state": state.value,
            "updated_at": updated_at.isoformat(),
            "version": version,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _purge_marker(job_id: str, reason: str, phase: str, image_sha256s: tuple[str, ...]) -> bytes:
    # Canonical marker bytes; the instant keeps two purges of one job distinct.
    return json.dumps(
        {
            "schema_version": _AUTO_REFERENCE_PURGE_VERSION,
            "job_id": job_id,
            "reason": reason,
            "phase": phase,
            "at": datetime.now(UTC).isoformat(),
            "image_sha256s": list(image_sha256s),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _validate_identifier(value: str, label: str) -> None:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} is invalid")


def _validate_reason(value: str | None) -> None:
    if value is not None and (not isinstance(value, str) or not _REASON.fullmatch(value)):
        raise ValueError("reason_code is invalid")


def _validate_sha256(value: str, label: str) -> None:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{label} is invalid")


def _validate_time(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone")
    if not math.isfinite(value.timestamp()):
        raise ValueError(f"{label} must be finite")
    return value.astimezone(UTC)


def _rollback(connection: sqlite3.Connection) -> None:
    with suppress(sqlite3.OperationalError):
        connection.execute("ROLLBACK")


__all__ = [
    "AutoReferenceUse",
    "CandidateAttemptRecord",
    "CorrectionArtifactKind",
    "CorrectionArtifactRecord",
    "CorrectionAuthorizationRecord",
    "CorrectionJobConflictError",
    "CorrectionJobIntegrityError",
    "CorrectionJobLimitError",
    "CorrectionJobState",
    "CorrectionJobStore",
    "CorrectionJobStoreError",
    "CorrectionStoreLimits",
    "DurableCorrectionJob",
    "PlacementClaimRecord",
    "PlacementDecisionRecord",
    "PlacementDispatchRecord",
    "PlacementPublicationRecord",
    "dispatch_auto_reference_use",
]
